"""
Poste Autonome de Vérification Média OSINT (Image & Vidéo Inversée) — OpenVeille V8.1.
Complètement indépendant des dépêches : collez un lien (Facebook, TikTok, YouTube, X, Instagram,
Telegram, image web) OU déposez un fichier (MP4, MOV, JPG, PNG, WebP reçu via WhatsApp/Telegram).

Fonctionnalités 100 % clés en main (ZÉRO clé API requise) :
1. Extraction automatique de 4 à 8 plans clés (Keyframes) sur toute vidéo via `FFmpeg` (détection changements de scène).
2. Recherche inversée multi-moteurs directe via `PicImageSearch` (TinEye trié "Plus ancien en premier" avec dates exactes,
   Yandex Images, Google Lens pré-chargé en 1 clic, Baidu) directement sur fichier local ou URL.
3. Détection locale Anti-Recyclage (dHash 64-bit normal + miroir horizontal contre toute la base).
4. Forensique complète : EXIF/GPS, métadonnées conteneur vidéo `ffmpeg` (`creation_time`, CapCut/Premiere/iPhone, GPS QuickTime),
   carte thermique ELA (Error Level Analysis anti-photomontage) et scan binaire C2PA / marqueurs IA.
5. Verdict chronologique automatique + Fiche de Vérification A4 / PDF imprimable (SHA-256).
"""

from __future__ import annotations

import asyncio
import hashlib
import html
import io
import json
import logging
import re
import secrets
import shutil
import subprocess
import urllib.parse
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from PIL import Image, ImageChops, ImageOps

from app.core.config import get_settings
from app.core.security import SSRFError, safe_fetch, validate_external_url
from app.database import get_db_connection, record_audit_event, utc_now_iso
from app.services.forensics_meta import inspect_image_exif_bytes
from app.services.image_forensics import compute_fingerprints_from_bytes, hamming_distance_hex
from app.services.opsec import is_sovereign_strict_mode
from app.services.video_archiver import _detect_ffmpeg, _extract_info_sync, _normalize_platform

logger = logging.getLogger("openveille.media_verifier")

_IMAGE_EXTS = (".jpg", ".jpeg", ".png", ".webp", ".gif", ".bmp", ".tiff")
_VIDEO_EXTS = (".mp4", ".mov", ".webm", ".mkv", ".avi", ".m4v", ".3gp")

_C2PA_AI_SIGNATURES = [
    (b"c2pa", "C2PA Content Credentials (provenance cryptographique détectée)"),
    (b"jumb", "Conteneur JUMBF / C2PA présent"),
    (b"Midjourney", "Signature IA : Midjourney"),
    (b"DALL-E", "Signature IA : DALL-E (OpenAI)"),
    (b"OpenAI", "Signature IA : OpenAI / Sora"),
    (b"Stable Diffusion", "Signature IA : Stable Diffusion"),
    (b"ComfyUI", "Signature IA : ComfyUI"),
    (b"Adobe Firefly", "Signature IA : Adobe Firefly"),
    (b"Runway", "Signature IA : Runway ML"),
    (b"CapCut", "Logiciel de montage : CapCut"),
    (b"InShot", "Logiciel de montage : InShot"),
    (b"Adobe Premiere", "Logiciel de montage : Adobe Premiere"),
    (b"Photoshop", "Logiciel de retouche : Adobe Photoshop"),
    (b"TikTok", "Origine / ré-encodage : TikTok"),
]

_URL_DATE_RE = re.compile(r"(?:^|[/_\-.])(20(?:0\d|1\d|2[0-6]))[/\-](0[1-9]|1[0-2])(?:[/\-](0[1-9]|[12]\d|3[01]))?(?:$|[/_\-.])")
_TEXT_YEAR_RE = re.compile(r"\b(20(?:0[5-9]|1\d|2[0-6]))\b")


def _ensure_verify_root() -> Path:
    d = Path(get_settings().verify_dir).resolve()
    d.mkdir(parents=True, exist_ok=True)
    return d


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        while True:
            chunk = fh.read(1024 * 1024)
            if not chunk:
                break
            h.update(chunk)
    return h.hexdigest()


def scan_c2pa_and_ai_markers(raw_bytes: bytes) -> Dict[str, Any]:
    """Scanne les en-têtes et la fin d'un fichier image/vidéo pour détecter C2PA et signatures IA/montage."""
    sample = raw_bytes[:512 * 1024] + raw_bytes[-128 * 1024 :] if len(raw_bytes) > 640 * 1024 else raw_bytes
    low_sample = sample.lower()
    markers: List[str] = []
    has_c2pa = False
    has_ai_marker = False
    has_editor_marker = False

    for needle, label in _C2PA_AI_SIGNATURES:
        if needle.lower() in low_sample:
            if label not in markers:
                markers.append(label)
            if needle in (b"c2pa", b"jumb"):
                has_c2pa = True
            elif "Signature IA" in label:
                has_ai_marker = True
            elif "Logiciel" in label:
                has_editor_marker = True

    return {
        "has_c2pa": has_c2pa,
        "has_ai_marker": has_ai_marker,
        "has_editor_marker": has_editor_marker,
        "markers": markers,
    }


def generate_ela_image_bytes(raw_bytes: bytes, quality: int = 90, scale: int = 18) -> bytes:
    """
    Génère une carte thermique ELA (Error Level Analysis) 100 % locale (Pillow).
    Les zones retouchées / collées apparaissent nettement plus lumineuses que le reste de la photo.
    """
    with Image.open(io.BytesIO(raw_bytes)) as img:
        rgb = ImageOps.exif_transpose(img).convert("RGB")
        if rgb.width > 1200:
            ratio = 1200.0 / float(rgb.width)
            rgb = rgb.resize((1200, max(1, int(rgb.height * ratio))), Image.Resampling.LANCZOS)

        resaved_buf = io.BytesIO()
        rgb.save(resaved_buf, format="JPEG", quality=quality)
        resaved_buf.seek(0)
        with Image.open(resaved_buf) as resaved:
            diff = ImageChops.difference(rgb, resaved.convert("RGB"))
            ela = diff.point(lambda v: min(255, int(v * scale)))
            out = io.BytesIO()
            ela.save(out, format="PNG", optimize=True)
            return out.getvalue()


def _compute_dhash_and_mirror(raw_bytes: bytes) -> Tuple[str, str]:
    dhash_normal, _ = compute_fingerprints_from_bytes(raw_bytes)
    with Image.open(io.BytesIO(raw_bytes)) as img:
        mirrored = ImageOps.mirror(ImageOps.exif_transpose(img).convert("RGB"))
        buf = io.BytesIO()
        mirrored.save(buf, format="JPEG", quality=88)
        dhash_mirror, _ = compute_fingerprints_from_bytes(buf.getvalue())
    return dhash_normal, dhash_mirror


def check_local_dhash_with_mirror_sync(raw_bytes: bytes) -> Dict[str, Any]:
    """Compare une image (normale ET inversée en miroir) contre l'historique interne `media_fingerprints`."""
    dhash_norm, dhash_mir = _compute_dhash_and_mirror(raw_bytes)
    best: Optional[Dict[str, Any]] = None
    best_dist = 99
    matched_mirrored = False

    with get_db_connection() as conn:
        rows = conn.execute(
            """
            SELECT id, dhash_hex, article_id, article_title, source_name,
                   article_url, published_at, is_generic_logo
            FROM media_fingerprints
            WHERE COALESCE(is_generic_logo, 0) = 0
            ORDER BY published_at ASC
            LIMIT 3000
            """
        ).fetchall()

    for r in rows:
        rh = r["dhash_hex"] or ""
        if len(rh) != 16:
            continue
        dn = hamming_distance_hex(dhash_norm, rh)
        dm = hamming_distance_hex(dhash_mir, rh)
        d_min = min(dn, dm)
        if d_min <= 6 and d_min < best_dist:
            best_dist = d_min
            matched_mirrored = dm < dn
            best = {
                "fingerprint_id": int(r["id"]),
                "article_id": r["article_id"],
                "title": r["article_title"] or "",
                "source": r["source_name"] or "",
                "url": r["article_url"] or "",
                "published_at": r["published_at"] or "",
                "distance": d_min,
                "mirrored": matched_mirrored,
            }

    return {
        "dhash_hex": dhash_norm,
        "dhash_mirror_hex": dhash_mir,
        "local_match": best,
    }


def extract_video_container_metadata(video_path: Path) -> Dict[str, Any]:
    """Lit les métadonnées cachées d'un fichier vidéo via `ffmpeg -i` + scan binaire C2PA/IA."""
    ff_exe, _ = _detect_ffmpeg()
    meta: Dict[str, Any] = {
        "creation_time": "",
        "encoder": "",
        "major_brand": "",
        "duration_sec": None,
        "resolution": "",
        "gps_iso6709": "",
        "anomalies": [],
    }
    if ff_exe and video_path.is_file():
        try:
            proc = subprocess.run(
                [ff_exe, "-hide_banner", "-i", str(video_path)],
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                timeout=15,
            )
            stderr = proc.stderr or ""
            m_ct = re.search(r"creation_time\s*:\s*([^\r\n]+)", stderr)
            if m_ct:
                meta["creation_time"] = m_ct.group(1).strip()
            m_enc = re.search(r"encoder\s*:\s*([^\r\n]+)", stderr)
            if m_enc:
                meta["encoder"] = m_enc.group(1).strip()
            m_br = re.search(r"major_brand\s*:\s*([^\r\n]+)", stderr)
            if m_br:
                meta["major_brand"] = m_br.group(1).strip()
            m_gps = re.search(r"location(?:-eng)?\s*:\s*([+-]\d+\.\d+[+-]\d+\.\d+[^\r\n]*)", stderr)
            if m_gps:
                meta["gps_iso6709"] = m_gps.group(1).strip()
                meta["anomalies"].append(f"Coordonnées GPS QuickTime détectées dans la vidéo : {meta['gps_iso6709']}")
            m_dur = re.search(r"Duration:\s*(\d{2}):(\d{2}):(\d{2}(?:\.\d+)?)", stderr)
            if m_dur:
                meta["duration_sec"] = round(
                    int(m_dur.group(1)) * 3600 + int(m_dur.group(2)) * 60 + float(m_dur.group(3)), 1
                )
            m_res = re.search(r"Video:.*?,\s*(\d{3,4}x\d{3,4})\b", stderr)
            if m_res:
                meta["resolution"] = m_res.group(1)
        except Exception as exc:
            logger.debug(f"Probe ffmpeg -i échoué : {exc}")

    try:
        raw_head_tail = video_path.read_bytes()
        c2pa = scan_c2pa_and_ai_markers(raw_head_tail)
    except Exception:
        c2pa = {"has_c2pa": False, "has_ai_marker": False, "has_editor_marker": False, "markers": []}

    meta["c2pa"] = c2pa
    if meta["encoder"] and any(w in meta["encoder"].lower() for w in ("capcut", "premiere", "lavf", "inshot", "handbrake", "davinci")):
        meta["anomalies"].append(f"Vidéo ré-encodée / montée (encodeur : {meta['encoder']}).")
    if c2pa["markers"]:
        meta["anomalies"].extend(c2pa["markers"])
    return meta


def extract_video_keyframes_ffmpeg(
    video_path: Path,
    out_dir: Path,
    duration_sec: Optional[float] = None,
    max_frames: int = 8,
) -> List[Dict[str, Any]]:
    """
    Extrait 4 à 8 plans clés (Keyframes) haute netteté via FFmpeg (détection de changements de scène
    façon InVID, avec repli échantillonnage régulier pour les plans-séquences continus).
    """
    ff_exe, _ = _detect_ffmpeg()
    if not ff_exe:
        raise RuntimeError("FFmpeg introuvable pour l'extraction des keyframes vidéo.")

    out_dir.mkdir(parents=True, exist_ok=True)
    # 1. Passe détection de scènes (gt(scene,0.30))
    scene_pattern = str(out_dir / "kf_scene_%02d.jpg")
    subprocess.run(
        [
            ff_exe,
            "-hide_banner",
            "-loglevel",
            "error",
            "-y",
            "-i",
            str(video_path),
            "-vf",
            "select='gt(scene,0.30)',scale='min(960,iw)':-2",
            "-vsync",
            "vfr",
            "-frames:v",
            str(max_frames),
            "-q:v",
            "3",
            scene_pattern,
        ],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        timeout=60,
    )
    extracted = sorted(out_dir.glob("kf_scene_*.jpg"))

    # 2. Si moins de 4 plans (plan fixe / vidéo courte), échantillonnage régulier garanti
    if len(extracted) < 4:
        for old in extracted:
            try:
                old.unlink()
            except OSError:
                pass
        dur = max(3.0, float(duration_sec or 18.0))
        target_n = min(max_frames, 6)
        fps_expr = max(0.05, min(2.0, target_n / dur))
        reg_pattern = str(out_dir / "kf_reg_%02d.jpg")
        subprocess.run(
            [
                ff_exe,
                "-hide_banner",
                "-loglevel",
                "error",
                "-y",
                "-i",
                str(video_path),
                "-vf",
                f"fps={fps_expr:.4f},scale='min(960,iw)':-2",
                "-frames:v",
                str(target_n),
                "-q:v",
                "3",
                reg_pattern,
            ],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            timeout=60,
        )
        extracted = sorted(out_dir.glob("kf_reg_*.jpg"))

    # Renommer proprement en keyframe_00.jpg .. keyframe_07.jpg + calculer dHash/miroir
    keyframes: List[Dict[str, Any]] = []
    dur_est = float(duration_sec or 0.0)
    total = len(extracted)
    for idx, src_p in enumerate(extracted[:max_frames]):
        dst_name = f"keyframe_{idx:02d}.jpg"
        dst_p = out_dir / dst_name
        shutil.move(str(src_p), str(dst_p))
        raw = dst_p.read_bytes()
        with Image.open(io.BytesIO(raw)) as im:
            w, h = im.size
        dcheck = check_local_dhash_with_mirror_sync(raw)
        est_sec = round((dur_est * (idx + 0.5) / max(1, total)), 1) if dur_est > 0 else None
        keyframes.append({
            "index": idx,
            "filename": dst_name,
            "width": w,
            "height": h,
            "approx_sec": est_sec,
            "dhash_hex": dcheck["dhash_hex"],
            "local_match": dcheck["local_match"],
        })

    return keyframes


def _prepare_search_jpeg(image_path: Path) -> bytes:
    """Crée une version JPEG propre (max 960px, sans EXIF) optimisée pour la recherche inversée."""
    raw = image_path.read_bytes()
    with Image.open(io.BytesIO(raw)) as img:
        rgb = ImageOps.exif_transpose(img).convert("RGB")
        if rgb.width > 960:
            ratio = 960.0 / float(rgb.width)
            rgb = rgb.resize((960, max(1, int(rgb.height * ratio))), Image.Resampling.LANCZOS)
        clean = Image.new("RGB", rgb.size)
        clean.paste(rgb)
        buf = io.BytesIO()
        clean.save(buf, format="JPEG", quality=85, optimize=True)
        return buf.getvalue()


def _extract_date_from_url_or_text(url: str, title: str = "") -> str:
    m = _URL_DATE_RE.search(url or "")
    if m:
        yr, mo, dy = m.group(1), m.group(2), m.group(3) or "01"
        return f"{yr}-{mo}-{dy}"
    m2 = _TEXT_YEAR_RE.search(title or "")
    if m2:
        return f"{m2.group(1)}-01-01"
    return ""


async def run_reverse_image_search(
    image_path: Path,
    public_image_url: str = "",
) -> Dict[str, Any]:
    """
    Exécute une recherche d'image inversée multi-moteurs SANS CLÉ API via `PicImageSearch` :
    - TinEye (`sort='crawl_date', order='asc'`) -> premières dates exactes d'apparition sur le Web
    - Yandex Images -> correspondances visuelles (lieux, visages, recadrages) + lien direct
    - Google Lens -> lien direct déjà pré-chargé avec l'image locale + résultats
    - Baidu -> résultats complémentaires
    """
    manual_links: Dict[str, str] = {
        "tineye": (
            f"https://tineye.com/search?url={urllib.parse.quote(public_image_url, safe='')}&sort=crawl_date&order=asc"
            if public_image_url.startswith(("http://", "https://"))
            else "https://tineye.com/"
        ),
        "yandex": (
            f"https://yandex.com/images/search?rpt=imageview&url={urllib.parse.quote(public_image_url, safe='')}"
            if public_image_url.startswith(("http://", "https://"))
            else "https://yandex.com/images/"
        ),
        "google_lens": (
            f"https://lens.google.com/uploadbyurl?url={urllib.parse.quote(public_image_url, safe='')}"
            if public_image_url.startswith(("http://", "https://"))
            else "https://lens.google.com/"
        ),
        "bing": (
            f"https://www.bing.com/images/search?view=detailv2&iss=sbi&form=SBIIRP&q=imgurl:{urllib.parse.quote(public_image_url, safe='')}"
            if public_image_url.startswith(("http://", "https://"))
            else "https://www.bing.com/visualsearch"
        ),
    }

    if is_sovereign_strict_mode():
        return {
            "blocked_by_sovereign_mode": True,
            "searched_at": utc_now_iso(),
            "earliest_web_date": "",
            "earliest_web_source": "",
            "tineye": {"status": "blocked_sovereign", "count": 0, "items": [], "search_url": manual_links["tineye"]},
            "yandex": {"status": "blocked_sovereign", "count": 0, "items": [], "search_url": manual_links["yandex"]},
            "google_lens": {"status": "blocked_sovereign", "count": 0, "items": [], "search_url": manual_links["google_lens"]},
            "baidu": {"status": "blocked_sovereign", "count": 0, "items": [], "search_url": ""},
            "manual_links": manual_links,
        }

    from PicImageSearch import BaiDu, GoogleLens, Network, Tineye, Yandex

    jpeg_bytes = await asyncio.to_thread(_prepare_search_jpeg, image_path)
    proxy = (get_settings().outbound_http_proxy or "").strip() or None
    net_kwargs: Dict[str, Any] = {"timeout": 18.0}
    if proxy:
        net_kwargs["proxies"] = proxy

    async def _query_tineye(net: Any) -> Dict[str, Any]:
        try:
            te = Tineye(client=net)
            res = await te.search(file=jpeg_bytes, sort="crawl_date", order="asc")
            items = []
            for r in (getattr(res, "raw", []) or [])[:15]:
                cdate = str(getattr(r, "crawl_date", "") or "")
                dom = str(getattr(r, "domain", "") or "")
                u = str(getattr(r, "url", "") or "")
                sz = getattr(r, "size", None)
                items.append({
                    "crawl_date": cdate,
                    "domain": dom,
                    "url": u,
                    "title": str(getattr(r, "image_name", "") or dom),
                    "size": f"{sz[0]}×{sz[1]}" if isinstance(sz, (list, tuple)) and len(sz) == 2 else "",
                })
            return {
                "status": "ok",
                "count": len(items),
                "items": items,
                "search_url": str(getattr(res, "url", "") or manual_links["tineye"]),
            }
        except Exception as exc:
            return {"status": f"error: {type(exc).__name__}", "count": 0, "items": [], "search_url": manual_links["tineye"]}

    async def _query_yandex(net: Any) -> Dict[str, Any]:
        try:
            yx = Yandex(client=net)
            res = await yx.search(file=jpeg_bytes)
            items = []
            seen = set()
            for r in (getattr(res, "raw", []) or [])[:30]:
                u = str(getattr(r, "url", "") or "")
                if not u or u in seen:
                    continue
                seen.add(u)
                title = str(getattr(r, "title", "") or "")
                src = str(getattr(r, "source", "") or urllib.parse.urlparse(u).netloc)
                items.append({
                    "title": title[:180],
                    "url": u,
                    "domain": src,
                    "size": str(getattr(r, "size", "") or ""),
                    "inferred_date": _extract_date_from_url_or_text(u, title),
                })
                if len(items) >= 15:
                    break
            s_url = str(getattr(res, "url", "") or manual_links["yandex"])
            return {"status": "ok", "count": len(items), "total_raw": len(getattr(res, "raw", []) or []), "items": items, "search_url": s_url}
        except Exception as exc:
            return {"status": f"error: {type(exc).__name__}", "count": 0, "items": [], "search_url": manual_links["yandex"]}

    async def _query_google_lens(net: Any) -> Dict[str, Any]:
        try:
            gl = GoogleLens(client=net, search_type="visual_matches")
            res = await gl.search(file=jpeg_bytes)
            items = []
            for r in (getattr(res, "raw", []) or [])[:12]:
                u = str(getattr(r, "url", "") or "")
                title = str(getattr(r, "title", "") or "")
                items.append({
                    "title": title[:180],
                    "url": u,
                    "domain": str(getattr(r, "source", "") or urllib.parse.urlparse(u).netloc),
                    "inferred_date": _extract_date_from_url_or_text(u, title),
                })
            s_url = str(getattr(res, "url", "") or manual_links["google_lens"])
            return {"status": "ok", "count": len(items), "items": items, "search_url": s_url}
        except Exception as exc:
            return {"status": f"error: {type(exc).__name__}", "count": 0, "items": [], "search_url": manual_links["google_lens"]}

    async def _query_baidu(net: Any) -> Dict[str, Any]:
        try:
            bd = BaiDu(client=net)
            res = await bd.search(file=jpeg_bytes)
            items = []
            for r in (getattr(res, "raw", []) or [])[:10]:
                u = str(getattr(r, "url", "") or "")
                if not u:
                    continue
                items.append({
                    "title": str(getattr(r, "title", "") or urllib.parse.urlparse(u).netloc)[:160],
                    "url": u,
                    "domain": urllib.parse.urlparse(u).netloc,
                })
            return {"status": "ok", "count": len(items), "items": items, "search_url": str(getattr(res, "url", "") or "")}
        except Exception as exc:
            return {"status": f"error: {type(exc).__name__}", "count": 0, "items": [], "search_url": ""}

    async with Network(**net_kwargs) as net:
        te_res, yx_res, gl_res, bd_res = await asyncio.gather(
            _query_tineye(net),
            _query_yandex(net),
            _query_google_lens(net),
            _query_baidu(net),
        )

    # Extraire la date la plus ancienne sur Internet (TinEye crawl_date prioritaire, sinon dates URL Yandex/Google)
    dated_candidates: List[Tuple[str, str]] = []
    for it in te_res.get("items") or []:
        if re.match(r"^\d{4}-\d{2}-\d{2}", it.get("crawl_date", "")):
            dated_candidates.append((it["crawl_date"][:10], f"TinEye — {it.get('domain') or 'web'}"))
    for it in (yx_res.get("items") or []) + (gl_res.get("items") or []):
        d = it.get("inferred_date") or ""
        if re.match(r"^\d{4}-\d{2}-\d{2}", d):
            dated_candidates.append((d[:10], f"URL — {it.get('domain') or 'web'}"))

    dated_candidates.sort(key=lambda pair: pair[0])
    earliest_date, earliest_src = dated_candidates[0] if dated_candidates else ("", "")

    if gl_res.get("search_url"):
        manual_links["google_lens"] = gl_res["search_url"]
    if yx_res.get("search_url") and yx_res["search_url"].startswith("http"):
        manual_links["yandex"] = yx_res["search_url"]

    return {
        "blocked_by_sovereign_mode": False,
        "searched_at": utc_now_iso(),
        "earliest_web_date": earliest_date,
        "earliest_web_source": earliest_src,
        "tineye": te_res,
        "yandex": yx_res,
        "google_lens": gl_res,
        "baidu": bd_res,
        "manual_links": manual_links,
    }


def _compute_overall_verdict(
    media_type: str,
    forensics: Dict[str, Any],
    reverse_by_frame: Dict[str, Any],
    keyframes: List[Dict[str, Any]],
) -> Tuple[str, str, str, str]:
    """Synthétise (earliest_date, earliest_source, verdict_level, verdict_text)."""
    candidates: List[Tuple[str, str]] = []

    # 1. Dates trouvées sur Internet (TinEye / Yandex)
    for _k, rev in reverse_by_frame.items():
        if isinstance(rev, dict) and rev.get("earliest_web_date"):
            candidates.append((str(rev["earliest_web_date"])[:10], str(rev.get("earliest_web_source") or "Recherche Web")))

    # 2. Date EXIF ou creation_time vidéo
    if media_type == "image":
        dt_orig = str((forensics.get("exif") or {}).get("datetime_original") or "")
        m = re.match(r"^(\d{4})[:\-](\d{2})[:\-](\d{2})", dt_orig)
        if m:
            candidates.append((f"{m.group(1)}-{m.group(2)}-{m.group(3)}", "Métadonnée EXIF originale"))
        lm = (forensics.get("local_dhash") or {}).get("local_match")
        if lm and lm.get("published_at"):
            candidates.append((str(lm["published_at"])[:10], f"Archive interne OpenVeille ({lm.get('source', '')})"))
    else:
        ct = str((forensics.get("video_container") or {}).get("creation_time") or "")
        if re.match(r"^\d{4}-\d{2}-\d{2}", ct):
            candidates.append((ct[:10], "Métadonnée conteneur vidéo (creation_time)"))
        ud = str(forensics.get("platform_upload_date") or "")
        if re.match(r"^\d{8}$", ud):
            candidates.append((f"{ud[:4]}-{ud[4:6]}-{ud[6:8]}", "Date de publication plateforme"))
        for kf in keyframes:
            lm = kf.get("local_match")
            if lm and lm.get("published_at"):
                candidates.append((str(lm["published_at"])[:10], f"Archive interne OpenVeille (plan #{kf['index'] + 1})"))

    # Filtrer les dates plausibles (entre 2000 et aujourd'hui)
    today = datetime.now(timezone.utc).date()
    valid_cands: List[Tuple[str, str, int]] = []
    for dstr, src in candidates:
        try:
            dt_obj = datetime.strptime(dstr[:10], "%Y-%m-%d").date()
            if 2000 <= dt_obj.year <= today.year + 1:
                age_days = (today - dt_obj).days
                valid_cands.append((dstr[:10], src, age_days))
        except ValueError:
            continue

    valid_cands.sort(key=lambda x: x[0])
    earliest_date = valid_cands[0][0] if valid_cands else ""
    earliest_source = valid_cands[0][1] if valid_cands else ""
    oldest_age = valid_cands[0][2] if valid_cands else 0

    c2pa = forensics.get("c2pa") or (forensics.get("video_container") or {}).get("c2pa") or {}
    has_ai_or_edit = bool(c2pa.get("has_ai_marker") or (forensics.get("exif") or {}).get("software_edited_alert"))

    if earliest_date and oldest_age >= 30:
        years = round(oldest_age / 365.25, 1)
        age_lbl = f"~{years} an(s)" if oldest_age >= 365 else f"{oldest_age} jour(s)"
        return (
            earliest_date,
            earliest_source,
            "recycled_old",
            f"ALERTE ANTÉRIORITÉ : média déjà détecté le {earliest_date} (il y a {age_lbl}) via {earliest_source}. Forte probabilité de contenu recyclé hors contexte.",
        )

    if has_ai_or_edit:
        return (
            earliest_date,
            earliest_source,
            "edited_or_ai",
            "ATTENTION : signature de retouche ou de génération IA détectée dans les métadonnées (vérifiez la carte ELA et les marqueurs C2PA).",
        )

    if earliest_date:
        return (
            earliest_date,
            earliest_source,
            "recent_or_new",
            f"Média apparemment récent : première trace détectée le {earliest_date} ({earliest_source}). Vérifiez aussi le lien Google Lens / Yandex pré-chargé.",
        )

    return (
        "",
        "",
        "recent_or_new",
        "Aucune occurrence antérieure trouvée sur TinEye ni en base interne. Utilisez le bouton Google Lens pré-chargé ou testez un autre plan clé.",
    )


async def _finalize_and_save_verification(
    verify_code: str,
    media_type: str,
    input_mode: str,
    source_url: str,
    title: str,
    platform: str,
    uploader: str,
    upload_date: str,
    session_dir: Path,
    main_asset: str,
    ela_asset: str,
    sha256: str,
    file_size_bytes: int,
    keyframes: List[Dict[str, Any]],
    forensics: Dict[str, Any],
    reverse_by_frame: Dict[str, Any],
    actor: str,
    role: str,
) -> Dict[str, Any]:
    earliest_date, earliest_src, verdict_level, verdict_text = _compute_overall_verdict(
        media_type, forensics, reverse_by_frame, keyframes
    )
    now_iso = utc_now_iso()

    with get_db_connection() as conn:
        cur = conn.execute(
            """
            INSERT INTO media_verifications (
                verify_code, media_type, input_mode, source_url, title, platform, uploader, upload_date,
                session_dir, main_asset, ela_asset, sha256, file_size_bytes,
                earliest_date_found, earliest_source, verdict_level, verdict_text,
                keyframes_json, forensics_json, reverse_results_json, captured_by, created_at
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                verify_code,
                media_type,
                input_mode,
                source_url[:1000],
                title[:240],
                platform[:60],
                uploader[:120],
                upload_date[:24],
                str(session_dir),
                main_asset,
                ela_asset,
                sha256,
                file_size_bytes,
                earliest_date,
                earliest_src[:180],
                verdict_level,
                verdict_text[:500],
                json.dumps(keyframes, ensure_ascii=False),
                json.dumps(forensics, ensure_ascii=False),
                json.dumps(reverse_by_frame, ensure_ascii=False),
                actor[:80],
                now_iso,
            ),
        )
        vid = int(cur.lastrowid)
        conn.commit()

    record_audit_event(
        actor=actor,
        role=role,
        action="media_verification_created",
        target_type="media_verification",
        target_id=vid,
        detail=f"{verify_code} | {media_type} | verdict={verdict_level} | earliest={earliest_date or 'none'}",
    )
    return get_verification_detail_sync(vid)  # type: ignore[return-value]


async def analyze_media_file(
    raw_bytes: bytes,
    filename: str,
    content_type: str = "",
    auto_reverse_search: bool = True,
    actor: str = "Analyste SDAT",
    role: str = "analyst",
) -> Dict[str, Any]:
    """Analyse complète d'un fichier image ou vidéo local uploadé (WhatsApp, Telegram, disque)."""
    if not raw_bytes:
        raise ValueError("Fichier vide.")

    verify_code = f"VER-{datetime.now(timezone.utc).strftime('%Y%m%d')}-{secrets.token_hex(3).upper()}"
    session_dir = _ensure_verify_root() / verify_code
    session_dir.mkdir(parents=True, exist_ok=True)

    fname = (filename or "media").strip()
    low_name = fname.lower()
    ctype = (content_type or "").lower()
    is_video = low_name.endswith(_VIDEO_EXTS) or ctype.startswith("video/")

    if not is_video:
        # Vérifier si c'est une image valide via Pillow
        try:
            with Image.open(io.BytesIO(raw_bytes)) as im:
                im.verify()
        except Exception as exc:
            shutil.rmtree(session_dir, ignore_errors=True)
            raise ValueError(f"Format non reconnu (Image JPG/PNG/WebP ou Vidéo MP4/MOV/WebM requis) : {exc}")

        ext = Path(fname).suffix.lower()
        if ext not in _IMAGE_EXTS:
            ext = ".jpg"
        main_asset = f"original{ext}"
        main_path = session_dir / main_asset
        main_path.write_bytes(raw_bytes)
        sha256 = hashlib.sha256(raw_bytes).hexdigest()

        exif_rep = await asyncio.to_thread(inspect_image_exif_bytes, raw_bytes, None)
        c2pa_rep = await asyncio.to_thread(scan_c2pa_and_ai_markers, raw_bytes)
        dhash_rep = await asyncio.to_thread(check_local_dhash_with_mirror_sync, raw_bytes)
        ela_asset = ""
        try:
            ela_bytes = await asyncio.to_thread(generate_ela_image_bytes, raw_bytes)
            ela_asset = "ela.png"
            (session_dir / ela_asset).write_bytes(ela_bytes)
        except Exception:
            pass

        forensics = {"exif": exif_rep, "c2pa": c2pa_rep, "local_dhash": dhash_rep}
        reverse_by_frame: Dict[str, Any] = {}
        if auto_reverse_search:
            reverse_by_frame["0"] = await run_reverse_image_search(main_path, "")

        return await _finalize_and_save_verification(
            verify_code=verify_code,
            media_type="image",
            input_mode="upload",
            source_url="",
            title=fname[:200],
            platform="Fichier local",
            uploader="",
            upload_date="",
            session_dir=session_dir,
            main_asset=main_asset,
            ela_asset=ela_asset,
            sha256=sha256,
            file_size_bytes=len(raw_bytes),
            keyframes=[],
            forensics=forensics,
            reverse_by_frame=reverse_by_frame,
            actor=actor,
            role=role,
        )

    # --- VIDÉO LOCALE ---
    ext = Path(fname).suffix.lower()
    if ext not in _VIDEO_EXTS:
        ext = ".mp4"
    video_path = session_dir / f"source{ext}"
    video_path.write_bytes(raw_bytes)
    sha256 = hashlib.sha256(raw_bytes).hexdigest()

    vmeta = await asyncio.to_thread(extract_video_container_metadata, video_path)
    keyframes = await asyncio.to_thread(
        extract_video_keyframes_ffmpeg, video_path, session_dir, vmeta.get("duration_sec"), 8
    )
    if not keyframes:
        shutil.rmtree(session_dir, ignore_errors=True)
        raise ValueError("Impossible d'extraire des plans clés (keyframes) de cette vidéo.")

    forensics = {"video_container": vmeta}
    reverse_by_frame = {}
    if auto_reverse_search:
        # Lancer automatiquement la recherche inversée sur le plan clé central (le plus représentatif, évite l'intro noire)
        mid_idx = min(len(keyframes) - 1, max(0, len(keyframes) // 3))
        kf_path = session_dir / keyframes[mid_idx]["filename"]
        reverse_by_frame[str(mid_idx)] = await run_reverse_image_search(kf_path, "")

    return await _finalize_and_save_verification(
        verify_code=verify_code,
        media_type="video",
        input_mode="upload",
        source_url="",
        title=fname[:200],
        platform="Fichier vidéo local",
        uploader="",
        upload_date="",
        session_dir=session_dir,
        main_asset=keyframes[0]["filename"],
        ela_asset="",
        sha256=sha256,
        file_size_bytes=len(raw_bytes),
        keyframes=keyframes,
        forensics=forensics,
        reverse_by_frame=reverse_by_frame,
        actor=actor,
        role=role,
    )


async def analyze_media_url(
    url: str,
    auto_reverse_search: bool = True,
    actor: str = "Analyste SDAT",
    role: str = "analyst",
) -> Dict[str, Any]:
    """
    Analyse complète d'une URL libre (vidéo Facebook, TikTok, YouTube, X, Instagram, Telegram OU image web) :
    télécharge temporairement en sécurité (Anti-SSRF), extrait keyframes / EXIF / ELA / C2PA et cherche
    les premières occurrences chronologiques sur TinEye + Yandex + Google Lens + Baidu.
    """
    clean_url = await validate_external_url(url)
    verify_code = f"VER-{datetime.now(timezone.utc).strftime('%Y%m%d')}-{secrets.token_hex(3).upper()}"
    session_dir = _ensure_verify_root() / verify_code
    session_dir.mkdir(parents=True, exist_ok=True)

    # 1. Tenter de détecter si c'est une image directe
    parsed_path = urllib.parse.urlparse(clean_url).path.lower()
    maybe_image = parsed_path.endswith(_IMAGE_EXTS)

    if not maybe_image:
        # Probe rapide HEAD/GET léger uniquement si ce n'est pas clairement une plateforme vidéo connue
        low_u = clean_url.lower()
        known_video_host = any(
            h in low_u
            for h in ("facebook.com", "fb.watch", "tiktok.com", "youtube.com", "youtu.be", "x.com", "twitter.com", "instagram.com", "vimeo.com", "dailymotion.com", "t.me")
        )
        if not known_video_host:
            try:
                probe = await safe_fetch(clean_url, timeout=10.0, max_bytes=12 * 1024 * 1024, use_curl_fallback=True)
                if probe.status_code == 200 and (probe.content_type or "").lower().startswith("image/"):
                    maybe_image = True
                    raw_img = probe.content
                    main_asset = "original.jpg"
                    main_path = session_dir / main_asset
                    main_path.write_bytes(raw_img)
                    sha256 = hashlib.sha256(raw_img).hexdigest()
                    exif_rep = await asyncio.to_thread(inspect_image_exif_bytes, raw_img, None)
                    c2pa_rep = await asyncio.to_thread(scan_c2pa_and_ai_markers, raw_img)
                    dhash_rep = await asyncio.to_thread(check_local_dhash_with_mirror_sync, raw_img)
                    ela_asset = ""
                    try:
                        (session_dir / "ela.png").write_bytes(await asyncio.to_thread(generate_ela_image_bytes, raw_img))
                        ela_asset = "ela.png"
                    except Exception:
                        pass
                    reverse_by_frame = {}
                    if auto_reverse_search:
                        reverse_by_frame["0"] = await run_reverse_image_search(main_path, clean_url)
                    return await _finalize_and_save_verification(
                        verify_code=verify_code,
                        media_type="image",
                        input_mode="url",
                        source_url=clean_url,
                        title=Path(parsed_path).name or clean_url[:100],
                        platform="Image Web",
                        uploader="",
                        upload_date="",
                        session_dir=session_dir,
                        main_asset=main_asset,
                        ela_asset=ela_asset,
                        sha256=sha256,
                        file_size_bytes=len(raw_img),
                        keyframes=[],
                        forensics={"exif": exif_rep, "c2pa": c2pa_rep, "local_dhash": dhash_rep},
                        reverse_by_frame=reverse_by_frame,
                        actor=actor,
                        role=role,
                    )
            except Exception:
                pass

    if maybe_image:
        res = await safe_fetch(clean_url, timeout=12.0, max_bytes=15 * 1024 * 1024, use_curl_fallback=True)
        if res.status_code >= 400 or not res.content:
            shutil.rmtree(session_dir, ignore_errors=True)
            raise ValueError(f"Impossible de télécharger l'image distante (HTTP {res.status_code}).")
        raw_img = res.content
        main_asset = "original.jpg"
        main_path = session_dir / main_asset
        main_path.write_bytes(raw_img)
        sha256 = hashlib.sha256(raw_img).hexdigest()
        exif_rep = await asyncio.to_thread(inspect_image_exif_bytes, raw_img, None)
        c2pa_rep = await asyncio.to_thread(scan_c2pa_and_ai_markers, raw_img)
        dhash_rep = await asyncio.to_thread(check_local_dhash_with_mirror_sync, raw_img)
        ela_asset = ""
        try:
            (session_dir / "ela.png").write_bytes(await asyncio.to_thread(generate_ela_image_bytes, raw_img))
            ela_asset = "ela.png"
        except Exception:
            pass
        reverse_by_frame = {}
        if auto_reverse_search:
            reverse_by_frame["0"] = await run_reverse_image_search(main_path, clean_url)
        return await _finalize_and_save_verification(
            verify_code=verify_code,
            media_type="image",
            input_mode="url",
            source_url=clean_url,
            title=Path(parsed_path).name or clean_url[:100],
            platform="Image Web",
            uploader="",
            upload_date="",
            session_dir=session_dir,
            main_asset=main_asset,
            ela_asset=ela_asset,
            sha256=sha256,
            file_size_bytes=len(raw_img),
            keyframes=[],
            forensics={"exif": exif_rep, "c2pa": c2pa_rep, "local_dhash": dhash_rep},
            reverse_by_frame=reverse_by_frame,
            actor=actor,
            role=role,
        )

    # 2. Vidéo (Facebook, TikTok, YouTube, X, Instagram, Telegram...) via yt-dlp (format rapide <=720p pour extraction keyframes)
    extra_opts: Dict[str, Any] = {
        "format": "best[height<=720][ext=mp4]/best[height<=720]/best[ext=mp4]/best",
        "outtmpl": str(session_dir / "source.%(ext)s"),
        "max_filesize": 180 * 1024 * 1024,
        "restrictfilenames": True,
        "overwrites": True,
    }
    try:
        info = await asyncio.to_thread(_extract_info_sync, clean_url, True, extra_opts)
    except Exception as exc:
        shutil.rmtree(session_dir, ignore_errors=True)
        raise ValueError(f"Extraction vidéo impossible sur ce lien : {exc}")

    vid_files = sorted(
        [p for p in session_dir.iterdir() if p.is_file() and p.name.startswith("source.") and not p.name.endswith((".part", ".ytdl"))],
        key=lambda p: p.stat().st_size,
        reverse=True,
    )
    if not vid_files:
        shutil.rmtree(session_dir, ignore_errors=True)
        raise ValueError("Aucune vidéo téléchargée pour l'extraction de plans clés (contenu privé ou trop volumineux).")

    video_path = vid_files[0]
    sha256 = await asyncio.to_thread(_sha256_file, video_path)
    file_size = video_path.stat().st_size
    vmeta = await asyncio.to_thread(extract_video_container_metadata, video_path)
    duration = float(info["duration"]) if info.get("duration") is not None else vmeta.get("duration_sec")
    keyframes = await asyncio.to_thread(extract_video_keyframes_ffmpeg, video_path, session_dir, duration, 8)
    if not keyframes:
        shutil.rmtree(session_dir, ignore_errors=True)
        raise ValueError("Impossible d'extraire des plans clés (keyframes) depuis cette vidéo.")

    platform = _normalize_platform(str(info.get("extractor") or info.get("extractor_key") or ""), clean_url)
    title = str(info.get("title") or verify_code)[:240]
    uploader = str(info.get("uploader") or info.get("channel") or "")[:120]
    upload_date = str(info.get("upload_date") or "")[:16]
    pub_thumb = str(info.get("thumbnail") or "")[:600]

    forensics = {
        "video_container": vmeta,
        "platform_upload_date": upload_date,
        "platform_view_count": info.get("view_count"),
        "platform_thumbnail": pub_thumb,
    }
    reverse_by_frame = {}
    if auto_reverse_search:
        mid_idx = min(len(keyframes) - 1, max(0, len(keyframes) // 3))
        kf_path = session_dir / keyframes[mid_idx]["filename"]
        reverse_by_frame[str(mid_idx)] = await run_reverse_image_search(kf_path, pub_thumb if mid_idx == 0 else "")

    return await _finalize_and_save_verification(
        verify_code=verify_code,
        media_type="video",
        input_mode="url",
        source_url=clean_url,
        title=title,
        platform=platform,
        uploader=uploader,
        upload_date=upload_date,
        session_dir=session_dir,
        main_asset=keyframes[0]["filename"],
        ela_asset="",
        sha256=sha256,
        file_size_bytes=file_size,
        keyframes=keyframes,
        forensics=forensics,
        reverse_by_frame=reverse_by_frame,
        actor=actor,
        role=role,
    )


async def run_reverse_search_for_verification(verify_id: int, keyframe_index: int = 0) -> Dict[str, Any]:
    """Lance la recherche inversée (TinEye + Yandex + Google Lens + Baidu) sur un plan clé précis ou l'image principale."""
    detail = get_verification_detail_sync(verify_id)
    if not detail:
        raise ValueError(f"Vérification #{verify_id} introuvable.")

    with get_db_connection() as conn:
        row = conn.execute("SELECT session_dir, main_asset, source_url FROM media_verifications WHERE id = ?", (verify_id,)).fetchone()
    if not row:
        raise ValueError(f"Vérification #{verify_id} introuvable.")

    sdir = Path(row["session_dir"]).resolve()
    root = _ensure_verify_root()
    if not str(sdir).startswith(str(root)):
        raise ValueError("Session hors du répertoire VERIFY_DIR.")

    kfs = detail.get("keyframes") or []
    if detail["media_type"] == "video":
        target_kf = next((k for k in kfs if int(k["index"]) == int(keyframe_index)), None)
        if not target_kf:
            raise ValueError(f"Plan clé #{keyframe_index} introuvable.")
        img_path = (sdir / target_kf["filename"]).resolve()
        pub_url = ""
    else:
        img_path = (sdir / row["main_asset"]).resolve()
        pub_url = row["source_url"] or ""

    if not img_path.is_file():
        raise ValueError("Image cible introuvable sur le disque.")

    rev = await run_reverse_image_search(img_path, pub_url)
    reverse_map = dict(detail.get("reverse_results") or {})
    reverse_map[str(keyframe_index)] = rev

    earliest_date, earliest_src, verdict_level, verdict_text = _compute_overall_verdict(
        detail["media_type"], detail.get("forensics") or {}, reverse_map, kfs
    )

    with get_db_connection() as conn:
        conn.execute(
            """
            UPDATE media_verifications
            SET reverse_results_json = ?, earliest_date_found = ?, earliest_source = ?,
                verdict_level = ?, verdict_text = ?
            WHERE id = ?
            """,
            (
                json.dumps(reverse_map, ensure_ascii=False),
                earliest_date,
                earliest_src[:180],
                verdict_level,
                verdict_text[:500],
                verify_id,
            ),
        )
        conn.commit()

    return get_verification_detail_sync(verify_id)  # type: ignore[return-value]


def _hydrate_verification_row(row: Any) -> Dict[str, Any]:
    d = dict(row)
    for jcol, out_key, default in (
        ("keyframes_json", "keyframes", []),
        ("forensics_json", "forensics", {}),
        ("reverse_results_json", "reverse_results", {}),
    ):
        try:
            d[out_key] = json.loads(d.get(jcol) or json.dumps(default))
        except Exception:
            d[out_key] = default
        d.pop(jcol, None)
    d.pop("session_dir", None)
    return d


def list_verifications_sync(limit: int = 40) -> List[Dict[str, Any]]:
    lim = max(1, min(limit, 150))
    with get_db_connection() as conn:
        rows = conn.execute(
            """
            SELECT id, verify_code, media_type, input_mode, source_url, title, platform, uploader,
                   upload_date, main_asset, ela_asset, sha256, file_size_bytes,
                   earliest_date_found, earliest_source, verdict_level, verdict_text,
                   captured_by, created_at
            FROM media_verifications
            ORDER BY created_at DESC, id DESC
            LIMIT ?
            """,
            (lim,),
        ).fetchall()
    return [dict(r) for r in rows]


def get_verification_detail_sync(verify_id: int) -> Optional[Dict[str, Any]]:
    with get_db_connection() as conn:
        row = conn.execute("SELECT * FROM media_verifications WHERE id = ?", (verify_id,)).fetchone()
    if not row:
        return None
    return _hydrate_verification_row(row)


def resolve_verification_asset_sync(verify_id: int, filename: str) -> Tuple[Path, str]:
    clean_name = Path(filename).name
    if not clean_name or clean_name != filename or ".." in clean_name:
        raise ValueError("Nom de fichier asset invalide.")
    with get_db_connection() as conn:
        row = conn.execute("SELECT session_dir FROM media_verifications WHERE id = ?", (verify_id,)).fetchone()
    if not row:
        raise ValueError("Vérification introuvable.")

    root = _ensure_verify_root()
    sdir = Path(row["session_dir"]).resolve()
    target = (sdir / clean_name).resolve()
    if not str(sdir).startswith(str(root)) or not str(target).startswith(str(sdir)) or not target.is_file():
        raise ValueError("Asset introuvable.")
    mime = "image/png" if target.suffix.lower() == ".png" else "image/jpeg"
    return target, mime


def delete_verification_sync(verify_id: int, actor: str = "Analyste SDAT", role: str = "analyst") -> bool:
    with get_db_connection() as conn:
        row = conn.execute("SELECT verify_code, session_dir FROM media_verifications WHERE id = ?", (verify_id,)).fetchone()
        if not row:
            return False
        conn.execute("DELETE FROM media_verifications WHERE id = ?", (verify_id,))
        conn.commit()
    try:
        root = _ensure_verify_root()
        sdir = Path(row["session_dir"]).resolve()
        if str(sdir).startswith(str(root)) and sdir.is_dir():
            shutil.rmtree(sdir, ignore_errors=True)
    except OSError:
        pass
    record_audit_event(actor, role, "media_verification_deleted", "media_verification", verify_id, row["verify_code"])
    return True


def render_verification_report_html(verify_id: int) -> str:
    detail = get_verification_detail_sync(verify_id)
    if not detail:
        raise ValueError("Vérification introuvable.")
    e = html.escape
    v_color = "#991b1b" if detail["verdict_level"] == "recycled_old" else ("#92400e" if detail["verdict_level"] == "edited_or_ai" else "#065f46")

    rows_html = ""
    for k_idx, rev in (detail.get("reverse_results") or {}).items():
        te_items = ((rev or {}).get("tineye") or {}).get("items") or []
        for it in te_items[:8]:
            rows_html += (
                f"<tr><td>Plan #{int(k_idx) + 1}</td><td>TinEye</td>"
                f"<td><strong>{e(str(it.get('crawl_date') or '—'))}</strong></td>"
                f"<td>{e(str(it.get('domain') or ''))}</td>"
                f"<td style='word-break:break-all;'>{e(str(it.get('url') or ''))}</td></tr>"
            )
        yx_items = ((rev or {}).get("yandex") or {}).get("items") or []
        for it in yx_items[:6]:
            rows_html += (
                f"<tr><td>Plan #{int(k_idx) + 1}</td><td>Yandex</td>"
                f"<td>{e(str(it.get('inferred_date') or '—'))}</td>"
                f"<td>{e(str(it.get('domain') or ''))}</td>"
                f"<td style='word-break:break-all;'>{e(str(it.get('title') or ''))} — {e(str(it.get('url') or ''))}</td></tr>"
            )
    if not rows_html:
        rows_html = "<tr><td colspan='5' style='color:#64748b;'>Aucune occurrence web enregistrée.</td></tr>"

    return f"""<!DOCTYPE html>
<html lang="fr"><head><meta charset="utf-8" />
<title>Fiche de Vérification Média OSINT — {e(detail['verify_code'])}</title>
<style>
  @page {{ size: A4; margin: 16mm; }}
  body {{ font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif; color: #0f172a; padding: 24px; }}
  .hdr {{ border-bottom: 3px solid #0f172a; padding-bottom: 12px; margin-bottom: 16px; }}
  .verdict {{ background: {v_color}; color: #fff; padding: 12px 14px; border-radius: 6px; margin-bottom: 14px; font-weight: 700; font-size: 13px; }}
  .hash {{ font-family: ui-monospace, Menlo, monospace; font-size: 11px; word-break: break-all; background: #0f172a; color: #38bdf8; padding: 8px 10px; border-radius: 4px; }}
  table {{ width: 100%; border-collapse: collapse; font-size: 11.5px; margin-top: 10px; }}
  th, td {{ border: 1px solid #cbd5e1; padding: 6px 8px; text-align: left; vertical-align: top; }}
  th {{ background: #e2e8f0; }}
  @media print {{ .no-print {{ display: none; }} body {{ padding: 0; }} }}
</style></head><body>
  <div class="no-print" style="text-align:right;margin-bottom:10px;">
    <button onclick="window.print()" style="background:#0f172a;color:#fff;border:none;padding:8px 14px;border-radius:6px;cursor:pointer;font-weight:600;">Imprimer / Enregistrer en PDF</button>
  </div>
  <div class="hdr">
    <div style="font-size:11px;text-transform:uppercase;color:#475569;font-weight:700;">Police Nationale de Djibouti — SDAT · Vérification Média OSINT</div>
    <h1 style="margin:4px 0 0;font-size:20px;">Fiche de Vérification d'Antériorité ({e(detail['media_type'].upper())})</h1>
    <div style="font-size:12px;color:#334155;">Référence : <strong>{e(detail['verify_code'])}</strong> · Analysé le {e(str(detail['created_at']))} par {e(str(detail['captured_by']))}</div>
  </div>
  <div class="verdict">{e(str(detail['verdict_text']))}</div>
  <div class="hash">SHA-256 : {e(str(detail['sha256']))}</div>
  <table>
    <tr><th style="width:24%;">Objet / Titre</th><td><strong>{e(str(detail['title']))}</strong></td></tr>
    <tr><th>Origine</th><td>{e(str(detail['platform']))} {f"· {e(str(detail['source_url']))}" if detail['source_url'] else ''}</td></tr>
    <tr><th>Plus ancienne date détectée</th><td><strong>{e(str(detail['earliest_date_found'] or 'Aucune'))}</strong> {f"({e(str(detail['earliest_source']))})" if detail['earliest_source'] else ''}</td></tr>
  </table>
  <h3 style="margin:16px 0 6px;font-size:14px;">Occurrences Web détectées (TinEye / Yandex)</h3>
  <table>
    <thead><tr><th>Plan</th><th>Moteur</th><th>Date</th><th>Domaine</th><th>URL / Titre</th></tr></thead>
    <tbody>{rows_html}</tbody>
  </table>
</body></html>"""
