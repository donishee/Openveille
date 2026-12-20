"""
Poste Autonome de Vérification Média & Labo Forensique OSINT (Image & Vidéo Inversée) — OpenVeille V8.2.
Complètement indépendant des dépêches : collez un lien (Facebook, TikTok, YouTube, X, Instagram,
Telegram, image web) OU déposez un fichier (MP4, MOV, JPG, PNG, WebP reçu via WhatsApp/Telegram).

Fonctionnalités 100 % clés en main (ZÉRO clé API requise, 100 % CPU, prêt Docker Windows) :
1. Extraction automatique de plans clés (Keyframes FFmpeg) + score de netteté/entropie + Auto-Scan Top 3 plans.
2. Auto-Crop anti-bandeaux (TikTok/Facebook/WhatsApp) + Sélection de zone ROI interactive à la souris.
3. Recherche inversée multi-moteurs directe via `PicImageSearch` (TinEye "Plus ancien", Yandex Images,
   Google Lens pré-chargé en 1 clic, Baidu) sans clé API.
4. Mémoire interne anti-recyclage multi-invariante (`verify_fingerprints` : dHash + miroir + pHash DCT + crop central).
5. Labo Forensique Visuel Pro : ELA réglable + score d'anomalie, Carte de Bruit capteur (Noise Residual),
   Détecteur de Clones (Copy-Move), Tables JPEG (DQT) + FFT 2D, C2PA/IA, `ffprobe` profond & Spectrogramme Audio.
6. OCR Multilingue local CPU (Tesseract AR/FR/EN + RapidOCR ONNX) + Auto-FR + Extraction IOC/dates + Whisper Audio.
7. Météo Historique officielle heure par heure (Open-Meteo Archive, 0 clé API) + Ombres Solaires NOAA.
8. Passerelle Judiciaire 1-clic : Rattacher au Dossier SDAT, Scellé Probatoire SHA-256 & Wayback Machine.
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
import struct
import subprocess
import urllib.parse
import zlib
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import httpx
from PIL import Image, ImageChops, ImageOps

from app.core.config import get_settings
from app.core.security import SSRFError, safe_fetch, validate_external_url
from app.database import get_db_connection, record_audit_event, utc_now_iso
from app.services.cases_service import add_case_note
from app.services.forensics_meta import _ensure_evidence_dir, inspect_image_exif_bytes
from app.services.image_forensics import compute_fingerprints_from_bytes, hamming_distance_hex
from app.services.media_lab_pro import (
    analyze_jpeg_dqt_and_fft_sync,
    auto_crop_letterbox_bytes,
    build_wayback_links,
    check_verify_memory_sync,
    compute_multi_hashes_sync,
    compute_visual_sharpness_score,
    crop_normalized_roi_bytes,
    detect_copy_move_clones_sync,
    extract_deep_video_probe_sync,
    generate_audio_spectrogram_png_sync,
    generate_ela_with_score_sync,
    generate_noise_residual_png_sync,
    index_verify_fingerprints_sync,
    run_multilingual_ocr_sync,
    verify_historical_weather_and_sun,
)
from app.services.opsec import is_sovereign_strict_mode
from app.services.video_archiver import _detect_ffmpeg, _extract_info_sync, _normalize_platform

logger = logging.getLogger("openveille.media_verifier")

_IMAGE_EXTS = (".jpg", ".jpeg", ".png", ".webp", ".gif", ".bmp", ".tiff")
_VIDEO_EXTS = (".mp4", ".mov", ".webm", ".mkv", ".avi", ".m4v", ".3gp")

_C2PA_AI_SIGNATURES = [
    (b"c2pa", "C2PA Content Credentials (conteneur de provenance détecté)"),
    (b"jumb", "Conteneur JUMBF / C2PA présent"),
    (b"Midjourney", "Signature IA : Midjourney"),
    (b"DALL-E", "Signature IA : DALL-E (OpenAI)"),
    (b"OpenAI", "Signature IA : OpenAI / Sora"),
    (b"Stable Diffusion", "Signature IA : Stable Diffusion"),
    (b"SDXL", "Signature IA : Stable Diffusion XL"),
    (b"ComfyUI", "Signature IA : ComfyUI"),
    (b"Automatic1111", "Signature IA : Automatic1111"),
    (b"InvokeAI", "Signature IA : InvokeAI"),
    (b"NovelAI", "Signature IA : NovelAI"),
    (b"Black Forest Labs", "Signature IA : Flux (Black Forest Labs)"),
    (b"FLUX.1", "Signature IA : Flux.1"),
    (b"Ideogram", "Signature IA : Ideogram"),
    (b"Imagen", "Signature IA : Google Imagen"),
    (b"SynthID", "Signature IA : Google SynthID"),
    (b"Recraft", "Signature IA : Recraft"),
    (b"Grok", "Signature IA : xAI Grok"),
    (b"Kling", "Signature IA : Kling AI"),
    (b"Leonardo.Ai", "Signature IA : Leonardo AI"),
    (b"Adobe Firefly", "Signature IA : Adobe Firefly"),
    (b"Runway", "Signature IA : Runway ML"),
    (b"StyleGAN", "Signature IA : StyleGAN"),
    (b"ThisPersonDoesNotExist", "Signature IA : ThisPersonDoesNotExist"),
    (b"CapCut", "Logiciel de montage : CapCut"),
    (b"InShot", "Logiciel de montage : InShot"),
    (b"KineMaster", "Logiciel de montage : KineMaster"),
    (b"Adobe Premiere", "Logiciel de montage : Adobe Premiere"),
    (b"Photoshop", "Logiciel de retouche : Adobe Photoshop"),
    (b"TikTok", "Origine / ré-encodage : TikTok"),
]

_PNG_AI_KEYS = {
    "parameters", "prompt", "workflow", "sd-metadata", "dream", "negative_prompt",
    "generation_data", "invokeai_metadata", "comfyui", "ai_generator",
}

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


def _extract_png_text_chunks(raw_bytes: bytes) -> Dict[str, str]:
    """Décode les chunks PNG tEXt, zTXt (zlib) et iTXt pour révéler les workflows IA (ComfyUI/A1111/SD)."""
    if len(raw_bytes) < 24 or raw_bytes[:8] != b"\x89PNG\r\n\x1a\n":
        return {}
    out: Dict[str, str] = {}
    pos = 8
    n = len(raw_bytes)
    while pos + 12 <= n:
        length = struct.unpack(">I", raw_bytes[pos : pos + 4])[0]
        ctype = raw_bytes[pos + 4 : pos + 8]
        data_start = pos + 8
        data_end = data_start + length
        if data_end + 4 > n or length > 8 * 1024 * 1024:
            break
        chunk = raw_bytes[data_start:data_end]
        pos = data_end + 4
        if ctype == b"IEND":
            break
        try:
            if ctype == b"tEXt" and b"\x00" in chunk:
                k, v = chunk.split(b"\x00", 1)
                out[k.decode("latin-1", errors="ignore").strip()[:80]] = v.decode("utf-8", errors="ignore")[:8000]
            elif ctype == b"zTXt" and b"\x00" in chunk:
                k, rest = chunk.split(b"\x00", 1)
                if len(rest) >= 2 and rest[0] == 0:
                    val = zlib.decompress(rest[1:]).decode("utf-8", errors="ignore")
                    out[k.decode("latin-1", errors="ignore").strip()[:80]] = val[:8000]
            elif ctype == b"iTXt" and b"\x00" in chunk:
                k, rest = chunk.split(b"\x00", 1)
                if len(rest) >= 4:
                    comp_flag = rest[0]
                    # Sauter lang_tag\0 translated_key\0
                    parts = rest[2:].split(b"\x00", 2)
                    if len(parts) == 3:
                        raw_txt = parts[2]
                        val = (zlib.decompress(raw_txt) if comp_flag == 1 else raw_txt).decode("utf-8", errors="ignore")
                        out[k.decode("latin-1", errors="ignore").strip()[:80]] = val[:8000]
        except Exception:
            continue
    return out


def _parse_c2pa_jumbf_semantics(raw_bytes: bytes, extra_text: str = "") -> Dict[str, Any]:
    """
    Analyse sémantique JUMBF/C2PA/IPTC (pur Python + utilisation optionnelle de `c2pa` si installé).
    Distingue formellement :
    - `authentic_capture` (appareil photo/capture réelle : digitalCapture sans trainedAlgorithmicMedia)
    - `ai_generated` (trainedAlgorithmicMedia / compositeWithTrainedAlgorithmicMedia / générateur IA déclaré)
    - `present_unclassified` (conteneur JUMBF/C2PA détecté sans action lisible)
    - `none` (aucun conteneur C2PA)
    """
    info: Dict[str, Any] = {
        "has_c2pa": False,
        "c2pa_verdict": "none",
        "c2pa_actions": [],
        "c2pa_claim_generator": "",
        "iptc_digital_source_type": "",
    }

    # 1. Optionnel : lecteur officiel c2pa-python s'il est installé sur la machine
    try:
        import c2pa as _c2pa_lib  # type: ignore

        reader = _c2pa_lib.Reader.from_stream("image/jpeg", io.BytesIO(raw_bytes))
        manifest_json = json.loads(reader.json())
        active_id = manifest_json.get("active_manifest")
        active = (manifest_json.get("manifests") or {}).get(active_id or "") or {}
        if active:
            info["has_c2pa"] = True
            info["c2pa_claim_generator"] = str(active.get("claim_generator") or "")[:160]
            dump = json.dumps(active).lower()
            if "trainedalgorithmicmedia" in dump or "compositewithtrainedalgorithmicmedia" in dump:
                info["c2pa_verdict"] = "ai_generated"
                info["c2pa_actions"].append("trainedAlgorithmicMedia")
            elif "digitalcapture" in dump:
                info["c2pa_verdict"] = "authentic_capture"
                info["c2pa_actions"].append("digitalCapture")
            else:
                info["c2pa_verdict"] = "present_unclassified"
            return info
    except Exception:
        pass

    # 2. Analyseur binaire JUMBF / APP11 / XMP pur Python (100 % portable CPU)
    sample = raw_bytes[:768 * 1024] + raw_bytes[-256 * 1024 :] if len(raw_bytes) > 1024 * 1024 else raw_bytes
    low = sample.lower()
    extra_low = (extra_text or "").lower()
    combined = low + extra_low.encode("utf-8", errors="ignore")

    has_jumbf = (b"jumb" in low and (b"c2pa" in low or b"c2ma" in low or b"c2cl" in low)) or (b"c2pa.actions" in combined) or (b"urn:c2pa:" in combined)
    if has_jumbf:
        info["has_c2pa"] = True

    # Extraire claim_generator lisible si présent dans un bloc CBOR/JSON
    m_gen = re.search(rb"claim_generator[\x00-\x20\"':=]{1,8}([A-Za-z0-9_./ \-]{3,90})", sample)
    if m_gen:
        info["c2pa_claim_generator"] = m_gen.group(1).decode("utf-8", errors="ignore").strip()

    # Détecter DigitalSourceType (norme IPTC / C2PA)
    has_ai_dst = (
        b"trainedalgorithmicmedia" in combined
        or b"compositewithtrainedalgorithmicmedia" in combined
        or b"algorithmicmedia" in combined
        or b"c2pa.ai_generated" in combined
    )
    has_capture_dst = (
        b"digitalcapture" in combined
        or b"cv.iptc.org/newscodes/digitalsourcetype/digitalcapture" in combined
    )
    if has_ai_dst:
        info["iptc_digital_source_type"] = "trainedAlgorithmicMedia"
        info["c2pa_actions"].append("trainedAlgorithmicMedia")
    elif has_capture_dst:
        info["iptc_digital_source_type"] = "digitalCapture"
        info["c2pa_actions"].append("digitalCapture")

    if has_jumbf:
        if has_ai_dst:
            info["c2pa_verdict"] = "ai_generated"
        elif has_capture_dst:
            info["c2pa_verdict"] = "authentic_capture"
        else:
            info["c2pa_verdict"] = "present_unclassified"
    elif has_ai_dst:
        info["c2pa_verdict"] = "ai_generated"
    elif has_capture_dst:
        info["c2pa_verdict"] = "authentic_capture"

    return info


def scan_c2pa_and_ai_markers(raw_bytes: bytes) -> Dict[str, Any]:
    """
    Scanne un fichier image/vidéo :
    - Chunks PNG tEXt / zTXt (zlib) / iTXt (prompts ComfyUI / Automatic1111 / SDXL)
    - Sémantique C2PA / JUMBF / IPTC DigitalSourceType (`authentic_capture` vs `ai_generated`)
    - Signatures générateurs IA 2024–2026 & logiciels de montage.
    """
    png_chunks = _extract_png_text_chunks(raw_bytes)
    png_blob = "\n".join(f"{k}: {v}" for k, v in png_chunks.items())
    c2pa_sem = _parse_c2pa_jumbf_semantics(raw_bytes, extra_text=png_blob)

    sample = raw_bytes[:512 * 1024] + raw_bytes[-128 * 1024 :] if len(raw_bytes) > 640 * 1024 else raw_bytes
    low_sample = sample.lower() + b"\n" + png_blob.lower().encode("utf-8", errors="ignore")

    markers: List[str] = []
    has_c2pa = bool(c2pa_sem["has_c2pa"])
    has_ai_marker = False
    has_editor_marker = False
    png_ai_chunks: List[str] = []

    for k, v in png_chunks.items():
        kl = k.lower()
        vl = v.lower()
        if kl in _PNG_AI_KEYS or any(tok in vl for tok in ("steps:", "cfg scale:", "sampler:", "ksampler", "negative prompt:", "clip_text_encode")):
            png_ai_chunks.append(k)
            has_ai_marker = True
            lbl = f"Métadonnée PNG IA décodée ({k})"
            if lbl not in markers:
                markers.append(lbl)

    for needle, label in _C2PA_AI_SIGNATURES:
        if needle.lower() in low_sample:
            if needle in (b"c2pa", b"jumb"):
                has_c2pa = True
                continue
            if label not in markers:
                markers.append(label)
            if "Signature IA" in label:
                has_ai_marker = True
            elif "Logiciel" in label:
                has_editor_marker = True

    if c2pa_sem["c2pa_verdict"] == "ai_generated":
        has_ai_marker = True
        lbl = "C2PA / IPTC : origine IA prouvée (trainedAlgorithmicMedia)"
        if lbl not in markers:
            markers.insert(0, lbl)
    elif c2pa_sem["c2pa_verdict"] == "authentic_capture":
        lbl = "C2PA / IPTC : capture appareil photo authentifiée (digitalCapture)"
        if lbl not in markers:
            markers.insert(0, lbl)
    elif has_c2pa:
        lbl = "C2PA Content Credentials (conteneur présent, action non classifiée)"
        if lbl not in markers:
            markers.insert(0, lbl)

    return {
        "has_c2pa": has_c2pa,
        "c2pa_verdict": c2pa_sem["c2pa_verdict"],
        "c2pa_actions": c2pa_sem["c2pa_actions"],
        "c2pa_claim_generator": c2pa_sem["c2pa_claim_generator"],
        "iptc_digital_source_type": c2pa_sem["iptc_digital_source_type"],
        "png_ai_chunks": png_ai_chunks,
        "has_ai_marker": has_ai_marker,
        "has_editor_marker": has_editor_marker,
        "markers": markers,
    }


def generate_ela_image_bytes(raw_bytes: bytes, quality: int = 90, scale: int = 18) -> bytes:
    """Compatibilité V8.1 : génère une carte thermique ELA 100 % locale (Pillow)."""
    png_bytes, _stats = generate_ela_with_score_sync(raw_bytes, quality=quality, scale=scale)
    return png_bytes


def check_local_dhash_with_mirror_sync(
    raw_bytes: bytes,
    precomputed_hashes: Optional[Dict[str, str]] = None,
) -> Dict[str, Any]:
    """
    Compare une image contre :
    1) l'historique des dépêches (`media_fingerprints`, normal + miroir)
    2) la mémoire interne des vérifications SDAT (`verify_fingerprints`, 5 empreintes multi-invariantes).
    """
    hashes = precomputed_hashes or compute_multi_hashes_sync(raw_bytes)
    dhash_norm = hashes["dhash_hex"]
    dhash_mir = hashes["dhash_mirror_hex"]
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

    verify_mem = check_verify_memory_sync(hashes)

    return {
        "dhash_hex": dhash_norm,
        "dhash_mirror_hex": dhash_mir,
        "phash_hex": hashes["phash_hex"],
        "center_dhash_hex": hashes["center_dhash_hex"],
        "local_match": best,
        "verify_memory_match": verify_mem,
    }


def extract_video_container_metadata(video_path: Path) -> Dict[str, Any]:
    """Lit les métadonnées cachées d'un fichier vidéo via `ffprobe`/`ffmpeg -i` + scan binaire C2PA/IA."""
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

    # Audit profond V8.2 (`ffprobe` JSON si présent + streams + tags de montage)
    deep = extract_deep_video_probe_sync(video_path)
    meta["deep_probe"] = deep
    if not meta["encoder"] and deep.get("tags", {}).get("encoder"):
        meta["encoder"] = deep["tags"]["encoder"]
    if not meta["creation_time"] and deep.get("tags", {}).get("creation_time"):
        meta["creation_time"] = deep["tags"]["creation_time"]

    try:
        raw_head_tail = video_path.read_bytes()
        c2pa = scan_c2pa_and_ai_markers(raw_head_tail)
    except Exception:
        c2pa = {"has_c2pa": False, "has_ai_marker": False, "has_editor_marker": False, "markers": []}

    meta["c2pa"] = c2pa
    if meta["encoder"] and any(w in meta["encoder"].lower() for w in ("capcut", "premiere", "lavf", "inshot", "handbrake", "davinci", "kinemaster")):
        meta["anomalies"].append(f"Vidéo ré-encodée / montée (encodeur : {meta['encoder']}).")
    for ef in deep.get("editing_flags") or []:
        if ef not in meta["anomalies"]:
            meta["anomalies"].append(ef)
    for cm in c2pa["markers"]:
        if cm not in meta["anomalies"]:
            meta["anomalies"].append(cm)
    return meta


def _select_top_distinct_keyframes(keyframes: List[Dict[str, Any]], max_count: int = 3) -> List[int]:
    """Sélectionne jusqu'à `max_count` indices de plans clés distincts (distance dHash >= 8) les plus nets."""
    if not keyframes:
        return []
    ranked = sorted(keyframes, key=lambda k: float(k.get("sharpness_score") or 0.0), reverse=True)
    picked: List[Dict[str, Any]] = []
    for cand in ranked:
        ch = cand.get("dhash_hex") or ""
        too_close = False
        for prev in picked:
            ph = prev.get("dhash_hex") or ""
            if len(ch) == 16 and len(ph) == 16 and hamming_distance_hex(ch, ph) < 8:
                too_close = True
                break
        if not too_close:
            picked.append(cand)
        if len(picked) >= max_count:
            break
    if not picked:
        picked = [ranked[0]]
    return [int(k["index"]) for k in picked]


def extract_video_keyframes_ffmpeg(
    video_path: Path,
    out_dir: Path,
    duration_sec: Optional[float] = None,
    max_frames: int = 8,
) -> Tuple[List[Dict[str, Any]], List[Tuple[int, Dict[str, str]]]]:
    """
    Extrait 4 à 8 plans clés (Keyframes) haute netteté via FFmpeg (détection de changements de scène
    façon InVID, avec repli échantillonnage régulier pour les plans-séquences continus).
    Calcule le score de netteté/entropie + 5 empreintes perceptuelles multi-invariantes sur chaque plan.
    """
    ff_exe, _ = _detect_ffmpeg()
    if not ff_exe:
        raise RuntimeError("FFmpeg introuvable pour l'extraction des keyframes vidéo.")

    out_dir.mkdir(parents=True, exist_ok=True)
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

    keyframes: List[Dict[str, Any]] = []
    frames_hashes: List[Tuple[int, Dict[str, str]]] = []
    dur_est = float(duration_sec or 0.0)
    total = len(extracted)
    for idx, src_p in enumerate(extracted[:max_frames]):
        dst_name = f"keyframe_{idx:02d}.jpg"
        dst_p = out_dir / dst_name
        shutil.move(str(src_p), str(dst_p))
        raw = dst_p.read_bytes()
        with Image.open(io.BytesIO(raw)) as im:
            w, h = im.size
        mhashes = compute_multi_hashes_sync(raw)
        frames_hashes.append((idx, mhashes))
        dcheck = check_local_dhash_with_mirror_sync(raw, precomputed_hashes=mhashes)
        sharp = compute_visual_sharpness_score(raw)
        est_sec = round((dur_est * (idx + 0.5) / max(1, total)), 1) if dur_est > 0 else None
        keyframes.append({
            "index": idx,
            "filename": dst_name,
            "width": w,
            "height": h,
            "approx_sec": est_sec,
            "sharpness_score": sharp,
            "is_recommended": False,
            "dhash_hex": dcheck["dhash_hex"],
            "phash_hex": dcheck["phash_hex"],
            "local_match": dcheck["local_match"],
            "verify_memory_match": dcheck["verify_memory_match"],
        })

    top_indices = set(_select_top_distinct_keyframes(keyframes, max_count=3))
    for kf in keyframes:
        kf["is_recommended"] = int(kf["index"]) in top_indices

    return keyframes, frames_hashes


def _prepare_search_jpeg(image_path: Path, apply_auto_crop: bool = True) -> bytes:
    """Crée une version JPEG propre (auto-croppée des bandeaux si pertinent, max 960px, sans EXIF)."""
    raw = image_path.read_bytes()
    if apply_auto_crop:
        try:
            cropped, _cinfo, was_trimmed = auto_crop_letterbox_bytes(raw)
            if was_trimmed:
                raw = cropped
        except Exception:
            pass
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
    apply_auto_crop: bool = True,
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

    jpeg_bytes = await asyncio.to_thread(_prepare_search_jpeg, image_path, apply_auto_crop)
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
    sdat_mem_hit: Optional[Dict[str, Any]] = None

    # 1. Dates trouvées sur Internet (TinEye / Yandex sur plans clés OU zones ROI)
    for _k, rev in reverse_by_frame.items():
        if isinstance(rev, dict) and rev.get("earliest_web_date"):
            lbl = rev.get("roi_label")
            src = str(rev.get("earliest_web_source") or "Recherche Web")
            if lbl:
                src = f"{src} [ROI: {lbl}]"
            candidates.append((str(rev["earliest_web_date"])[:10], src))

    # 2. Dates EXIF / conteneur / archives internes (articles & mémoire SDAT V8.2)
    if media_type == "image":
        dt_orig = str((forensics.get("exif") or {}).get("datetime_original") or "")
        m = re.match(r"^(\d{4})[:\-](\d{2})[:\-](\d{2})", dt_orig)
        if m:
            candidates.append((f"{m.group(1)}-{m.group(2)}-{m.group(3)}", "Métadonnée EXIF originale"))
        ldh = forensics.get("local_dhash") or {}
        lm = ldh.get("local_match")
        if lm and lm.get("published_at"):
            candidates.append((str(lm["published_at"])[:10], f"Archive interne OpenVeille ({lm.get('source', '')})"))
        vm = ldh.get("verify_memory_match")
        if vm:
            sdat_mem_hit = vm
            vdate = vm.get("earliest_date_found") or vm.get("created_at") or ""
            if len(vdate) >= 10:
                candidates.append((vdate[:10], f"Mémoire SDAT ({vm['verify_code']} · {vm['match_kind']})"))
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
            vm = kf.get("verify_memory_match")
            if vm:
                if sdat_mem_hit is None:
                    sdat_mem_hit = vm
                vdate = vm.get("earliest_date_found") or vm.get("created_at") or ""
                if len(vdate) >= 10:
                    candidates.append((vdate[:10], f"Mémoire SDAT ({vm['verify_code']} · {vm['match_kind']})"))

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
    clone_susp = bool((forensics.get("clone_report") or {}).get("suspicious"))
    ela_high = int((forensics.get("ela_stats") or {}).get("anomaly_score") or 0) >= 65
    has_ai_or_edit = bool(
        c2pa.get("has_ai_marker")
        or (forensics.get("exif") or {}).get("software_edited_alert")
        or clone_susp
        or ela_high
    )

    if earliest_date and oldest_age >= 30:
        years = round(oldest_age / 365.25, 1)
        age_lbl = f"~{years} an(s)" if oldest_age >= 365 else f"{oldest_age} jour(s)"
        return (
            earliest_date,
            earliest_source,
            "recycled_old",
            f"ALERTE ANTÉRIORITÉ : média déjà détecté le {earliest_date} (il y a {age_lbl}) via {earliest_source}. Forte probabilité de contenu recyclé hors contexte.",
        )

    if sdat_mem_hit:
        return (
            earliest_date or str(sdat_mem_hit.get("created_at") or "")[:10],
            earliest_source or f"Mémoire SDAT ({sdat_mem_hit['verify_code']})",
            "recycled_old" if sdat_mem_hit.get("verdict_level") == "recycled_old" else "edited_or_ai",
            f"DOUBLON SDAT DÉTECTÉ ({sdat_mem_hit['match_kind']}) : média déjà vérifié par le service sous {sdat_mem_hit['verify_code']} le {str(sdat_mem_hit.get('created_at') or '')[:10]}.",
        )

    if has_ai_or_edit:
        reasons = []
        if c2pa.get("has_ai_marker"):
            reasons.append("signature IA/C2PA")
        if clone_susp:
            reasons.append("zones clonées (Copy-Move)")
        if ela_high:
            reasons.append(f"anomalie ELA ({(forensics.get('ela_stats') or {}).get('anomaly_score')}/100)")
        if (forensics.get("exif") or {}).get("software_edited_alert"):
            reasons.append("logiciel de retouche EXIF")
        return (
            earliest_date,
            earliest_source,
            "edited_or_ai",
            f"ATTENTION MANIPULATION / IA : {', '.join(reasons) or 'retouche détectée'} — examinez le Labo Forensique (ELA, Bruit, Clones).",
        )

    if earliest_date:
        return (
            earliest_date,
            earliest_source,
            "recent_or_new",
            f"Média apparemment récent : première trace détectée le {earliest_date} ({earliest_source}). Croisez avec la Météo Historique et la recherche par Zone ROI.",
        )

    return (
        "",
        "",
        "recent_or_new",
        "Aucune occurrence antérieure trouvée sur TinEye ni en base SDAT. Tracez une zone ROI sur un détail précis ou vérifiez la météo/ombres solaires.",
    )


async def _finalize_and_save_verification(
    *,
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
    frames_hashes: List[Tuple[int, Dict[str, str]]],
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

    # Auto-indexation dans la mémoire anti-recyclage multi-invariante SDAT (`verify_fingerprints`)
    try:
        await asyncio.to_thread(
            index_verify_fingerprints_sync,
            verify_id=vid,
            verify_code=verify_code,
            title=title,
            platform=platform,
            verdict_level=verdict_level,
            earliest_date_found=earliest_date,
            sha256=sha256,
            frames_hashes=frames_hashes,
        )
    except Exception as exc:
        logger.debug(f"Indexation verify_fingerprints ignorée : {exc}")

    record_audit_event(
        actor=actor,
        role=role,
        action="media_verification_created",
        target_type="media_verification",
        target_id=vid,
        detail=f"{verify_code} | {media_type} | verdict={verdict_level} | earliest={earliest_date or 'none'}",
    )
    return get_verification_detail_sync(vid)  # type: ignore[return-value]


async def _analyze_and_persist_image(
    *,
    verify_code: str,
    session_dir: Path,
    raw_bytes: bytes,
    ext: str,
    input_mode: str,
    source_url: str,
    title: str,
    platform: str,
    auto_reverse_search: bool,
    actor: str,
    role: str,
) -> Dict[str, Any]:
    main_asset = f"original{ext}"
    main_path = session_dir / main_asset
    main_path.write_bytes(raw_bytes)
    sha256 = hashlib.sha256(raw_bytes).hexdigest()

    def _run_image_cpu_lab() -> Dict[str, Any]:
        exif_rep = inspect_image_exif_bytes(raw_bytes, None)
        c2pa_rep = scan_c2pa_and_ai_markers(raw_bytes)
        mhashes = compute_multi_hashes_sync(raw_bytes)
        dhash_rep = check_local_dhash_with_mirror_sync(raw_bytes, precomputed_hashes=mhashes)
        dqt_fft = analyze_jpeg_dqt_and_fft_sync(raw_bytes)

        # Auto-Crop anti-bandeaux (TikTok/WhatsApp)
        cropped_bytes, crop_info, was_cropped = auto_crop_letterbox_bytes(raw_bytes)
        cropped_asset = ""
        search_target_path = main_path
        if was_cropped:
            cropped_asset = "cropped_auto.jpg"
            search_target_path = session_dir / cropped_asset
            search_target_path.write_bytes(cropped_bytes)

        # ELA + score quantitatif
        ela_asset = ""
        ela_stats: Dict[str, Any] = {}
        try:
            ela_png, ela_stats = generate_ela_with_score_sync(raw_bytes, quality=90, scale=18)
            ela_asset = "ela.png"
            (session_dir / ela_asset).write_bytes(ela_png)
        except Exception:
            pass

        # Carte de Bruit capteur (Noise Residual)
        noise_asset = ""
        try:
            noise_png = generate_noise_residual_png_sync(raw_bytes)
            noise_asset = "noise.png"
            (session_dir / noise_asset).write_bytes(noise_png)
        except Exception:
            pass

        # Détecteur de Clones Copy-Move
        clones_asset = ""
        clone_report: Dict[str, Any] = {"checked": False, "suspicious": False, "clusters_count": 0, "matched_pairs": 0}
        try:
            clones_png, clone_report = detect_copy_move_clones_sync(cropped_bytes if was_cropped else raw_bytes)
            if clones_png:
                clones_asset = "clones.png"
                (session_dir / clones_asset).write_bytes(clones_png)
        except Exception:
            pass

        # OCR Multilingue CPU
        ocr_rep = run_multilingual_ocr_sync(search_target_path)

        return {
            "mhashes": mhashes,
            "search_target_path": search_target_path,
            "ela_asset": ela_asset,
            "forensics": {
                "exif": exif_rep,
                "c2pa": c2pa_rep,
                "local_dhash": dhash_rep,
                "auto_crop": {**crop_info, "asset": cropped_asset},
                "ela_stats": ela_stats,
                "noise_asset": noise_asset,
                "clones_asset": clones_asset,
                "clone_report": clone_report,
                "dqt_fft": dqt_fft,
                "ocr": ocr_rep,
                "archive_links": build_wayback_links(source_url),
            },
        }

    lab = await asyncio.to_thread(_run_image_cpu_lab)
    reverse_by_frame: Dict[str, Any] = {}
    if auto_reverse_search:
        reverse_by_frame["0"] = await run_reverse_image_search(lab["search_target_path"], source_url)

    return await _finalize_and_save_verification(
        verify_code=verify_code,
        media_type="image",
        input_mode=input_mode,
        source_url=source_url,
        title=title,
        platform=platform,
        uploader="",
        upload_date="",
        session_dir=session_dir,
        main_asset=main_asset,
        ela_asset=lab["ela_asset"],
        sha256=sha256,
        file_size_bytes=len(raw_bytes),
        keyframes=[],
        forensics=lab["forensics"],
        reverse_by_frame=reverse_by_frame,
        frames_hashes=[(0, lab["mhashes"])],
        actor=actor,
        role=role,
    )


async def _analyze_and_persist_video(
    *,
    verify_code: str,
    session_dir: Path,
    video_path: Path,
    input_mode: str,
    source_url: str,
    title: str,
    platform: str,
    uploader: str,
    upload_date: str,
    platform_extras: Dict[str, Any],
    auto_reverse_search: bool,
    actor: str,
    role: str,
) -> Dict[str, Any]:
    sha256 = await asyncio.to_thread(_sha256_file, video_path)
    file_size = video_path.stat().st_size
    vmeta = await asyncio.to_thread(extract_video_container_metadata, video_path)
    duration = float(platform_extras["duration"]) if platform_extras.get("duration") is not None else vmeta.get("duration_sec")

    keyframes, frames_hashes = await asyncio.to_thread(
        extract_video_keyframes_ffmpeg, video_path, session_dir, duration, 8
    )
    if not keyframes:
        shutil.rmtree(session_dir, ignore_errors=True)
        raise ValueError("Impossible d'extraire des plans clés (keyframes) depuis cette vidéo.")

    # Spectrogramme audio anti-montage/splicing (si piste audio présente)
    spectrogram_asset = ""
    if (vmeta.get("deep_probe") or {}).get("has_audio", True):
        spec_path = session_dir / "spectrogram.png"
        ok_spec = await asyncio.to_thread(generate_audio_spectrogram_png_sync, video_path, spec_path)
        if ok_spec:
            spectrogram_asset = "spectrogram.png"

    # OCR automatique sur le plan clé le plus net (recommandé #1)
    top_indices = [int(k["index"]) for k in keyframes if k.get("is_recommended")] or [0]
    best_kf_path = session_dir / keyframes[top_indices[0]]["filename"]
    ocr_rep = await asyncio.to_thread(run_multilingual_ocr_sync, best_kf_path)

    forensics: Dict[str, Any] = {
        "video_container": vmeta,
        "video_asset": video_path.name,
        "spectrogram_asset": spectrogram_asset,
        "ocr": ocr_rep,
        "archive_links": build_wayback_links(source_url),
        **{k: v for k, v in platform_extras.items() if k != "duration"},
    }

    # Auto-scan parallèle des Top 3 plans clés les plus nets & distincts (façon InVID Pro)
    reverse_by_frame: Dict[str, Any] = {}
    if auto_reverse_search:
        pub_thumb = str(platform_extras.get("platform_thumbnail") or "")
        scan_idxs = top_indices[:3]

        async def _scan_one(idx: int) -> Tuple[str, Dict[str, Any]]:
            kf_p = session_dir / keyframes[idx]["filename"]
            res = await run_reverse_image_search(kf_p, pub_thumb if idx == 0 else "")
            return str(idx), res

        results = await asyncio.gather(*[_scan_one(i) for i in scan_idxs])
        for k_str, rev_data in results:
            reverse_by_frame[k_str] = rev_data

    return await _finalize_and_save_verification(
        verify_code=verify_code,
        media_type="video",
        input_mode=input_mode,
        source_url=source_url,
        title=title,
        platform=platform,
        uploader=uploader,
        upload_date=upload_date,
        session_dir=session_dir,
        main_asset=keyframes[top_indices[0]]["filename"],
        ela_asset="",
        sha256=sha256,
        file_size_bytes=file_size,
        keyframes=keyframes,
        forensics=forensics,
        reverse_by_frame=reverse_by_frame,
        frames_hashes=frames_hashes,
        actor=actor,
        role=role,
    )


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
        try:
            with Image.open(io.BytesIO(raw_bytes)) as im:
                im.verify()
        except Exception as exc:
            shutil.rmtree(session_dir, ignore_errors=True)
            raise ValueError(f"Format non reconnu (Image JPG/PNG/WebP ou Vidéo MP4/MOV/WebM requis) : {exc}")

        ext = Path(fname).suffix.lower()
        if ext not in _IMAGE_EXTS:
            ext = ".jpg"
        return await _analyze_and_persist_image(
            verify_code=verify_code,
            session_dir=session_dir,
            raw_bytes=raw_bytes,
            ext=ext,
            input_mode="upload",
            source_url="",
            title=fname[:200],
            platform="Fichier local",
            auto_reverse_search=auto_reverse_search,
            actor=actor,
            role=role,
        )

    ext = Path(fname).suffix.lower()
    if ext not in _VIDEO_EXTS:
        ext = ".mp4"
    video_path = session_dir / f"source{ext}"
    video_path.write_bytes(raw_bytes)
    return await _analyze_and_persist_video(
        verify_code=verify_code,
        session_dir=session_dir,
        video_path=video_path,
        input_mode="upload",
        source_url="",
        title=fname[:200],
        platform="Fichier vidéo local",
        uploader="",
        upload_date="",
        platform_extras={},
        auto_reverse_search=auto_reverse_search,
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
    Analyse complète d'une URL libre (vidéo Facebook, TikTok, YouTube, X, Instagram, Telegram OU image web).
    """
    clean_url = await validate_external_url(url)
    verify_code = f"VER-{datetime.now(timezone.utc).strftime('%Y%m%d')}-{secrets.token_hex(3).upper()}"
    session_dir = _ensure_verify_root() / verify_code
    session_dir.mkdir(parents=True, exist_ok=True)

    parsed_path = urllib.parse.urlparse(clean_url).path.lower()
    maybe_image = parsed_path.endswith(_IMAGE_EXTS)
    fetched_img_bytes: Optional[bytes] = None

    if not maybe_image:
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
                    fetched_img_bytes = probe.content
            except Exception:
                pass

    if maybe_image:
        if fetched_img_bytes is None:
            res = await safe_fetch(clean_url, timeout=12.0, max_bytes=15 * 1024 * 1024, use_curl_fallback=True)
            if res.status_code >= 400 or not res.content:
                shutil.rmtree(session_dir, ignore_errors=True)
                raise ValueError(f"Impossible de télécharger l'image distante (HTTP {res.status_code}).")
            fetched_img_bytes = res.content
        ext = Path(parsed_path).suffix.lower()
        if ext not in _IMAGE_EXTS:
            ext = ".jpg"
        return await _analyze_and_persist_image(
            verify_code=verify_code,
            session_dir=session_dir,
            raw_bytes=fetched_img_bytes,
            ext=ext,
            input_mode="url",
            source_url=clean_url,
            title=Path(parsed_path).name or clean_url[:100],
            platform="Image Web",
            auto_reverse_search=auto_reverse_search,
            actor=actor,
            role=role,
        )

    # Vidéo distante via yt-dlp (format rapide <= 720p)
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

    platform = _normalize_platform(str(info.get("extractor") or info.get("extractor_key") or ""), clean_url)
    title = str(info.get("title") or verify_code)[:240]
    uploader = str(info.get("uploader") or info.get("channel") or "")[:120]
    upload_date = str(info.get("upload_date") or "")[:16]

    return await _analyze_and_persist_video(
        verify_code=verify_code,
        session_dir=session_dir,
        video_path=vid_files[0],
        input_mode="url",
        source_url=clean_url,
        title=title,
        platform=platform,
        uploader=uploader,
        upload_date=upload_date,
        platform_extras={
            "duration": info.get("duration"),
            "platform_upload_date": upload_date,
            "platform_view_count": info.get("view_count"),
            "platform_thumbnail": str(info.get("thumbnail") or "")[:600],
            "platform_description": str(info.get("description") or "")[:600],
        },
        auto_reverse_search=auto_reverse_search,
        actor=actor,
        role=role,
    )


def _resolve_session_and_frame_sync(verify_id: int, keyframe_index: int = 0) -> Tuple[Dict[str, Any], Path, Path, str]:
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

    if detail["media_type"] == "video":
        kfs = detail.get("keyframes") or []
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
    return detail, sdir, img_path, pub_url


def _persist_verification_updates_sync(
    verify_id: int,
    *,
    forensics: Optional[Dict[str, Any]] = None,
    reverse_map: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    detail = get_verification_detail_sync(verify_id)
    if not detail:
        raise ValueError(f"Vérification #{verify_id} introuvable.")
    f_new = forensics if forensics is not None else (detail.get("forensics") or {})
    r_new = reverse_map if reverse_map is not None else (detail.get("reverse_results") or {})
    earliest_date, earliest_src, verdict_level, verdict_text = _compute_overall_verdict(
        detail["media_type"], f_new, r_new, detail.get("keyframes") or []
    )
    with get_db_connection() as conn:
        conn.execute(
            """
            UPDATE media_verifications
            SET forensics_json = ?, reverse_results_json = ?, earliest_date_found = ?,
                earliest_source = ?, verdict_level = ?, verdict_text = ?
            WHERE id = ?
            """,
            (
                json.dumps(f_new, ensure_ascii=False),
                json.dumps(r_new, ensure_ascii=False),
                earliest_date,
                earliest_src[:180],
                verdict_level,
                verdict_text[:500],
                verify_id,
            ),
        )
        conn.commit()
    return get_verification_detail_sync(verify_id)  # type: ignore[return-value]


async def run_reverse_search_for_verification(verify_id: int, keyframe_index: int = 0) -> Dict[str, Any]:
    """Lance la recherche inversée (TinEye + Yandex + Google Lens + Baidu) sur un plan clé précis ou l'image principale."""
    detail, _sdir, img_path, pub_url = await asyncio.to_thread(_resolve_session_and_frame_sync, verify_id, keyframe_index)
    rev = await run_reverse_image_search(img_path, pub_url)
    reverse_map = dict(detail.get("reverse_results") or {})
    reverse_map[str(keyframe_index)] = rev
    return await asyncio.to_thread(_persist_verification_updates_sync, verify_id, reverse_map=reverse_map)


async def run_reverse_search_roi_for_verification(
    verify_id: int,
    *,
    keyframe_index: int = 0,
    x: float,
    y: float,
    w: float,
    h: float,
    label: str = "",
) -> Dict[str, Any]:
    """Découpe une zone précise (ROI à la souris) puis lance TinEye + Yandex + Google Lens + Baidu + OCR dessus."""
    detail, sdir, img_path, _pub_url = await asyncio.to_thread(_resolve_session_and_frame_sync, verify_id, keyframe_index)
    crop_bytes, box_meta = await asyncio.to_thread(crop_normalized_roi_bytes, img_path, x, y, w, h)

    reverse_map = dict(detail.get("reverse_results") or {})
    existing_rois = [k for k in reverse_map.keys() if k.startswith("roi_")]
    roi_idx = len(existing_rois) + 1
    roi_key = f"roi_{roi_idx}"
    roi_asset = f"{roi_key}.jpg"
    roi_path = sdir / roi_asset
    roi_path.write_bytes(crop_bytes)

    rev = await run_reverse_image_search(roi_path, "")
    roi_ocr = await asyncio.to_thread(run_multilingual_ocr_sync, roi_path)
    clean_lbl = (label or f"Zone #{roi_idx}").strip()[:60]
    rev["roi_asset"] = roi_asset
    rev["roi_box"] = box_meta
    rev["roi_label"] = clean_lbl
    rev["roi_frame_index"] = int(keyframe_index)
    rev["roi_ocr"] = roi_ocr
    reverse_map[roi_key] = rev
    return await asyncio.to_thread(_persist_verification_updates_sync, verify_id, reverse_map=reverse_map)


async def run_scan_top_keyframes_for_verification(verify_id: int) -> Dict[str, Any]:
    """Scanne en parallèle jusqu'à 3 plans clés recommandés les plus nets d'une vidéo."""
    detail = await asyncio.to_thread(get_verification_detail_sync, verify_id)
    if not detail:
        raise ValueError(f"Vérification #{verify_id} introuvable.")
    if detail["media_type"] != "video":
        return await run_reverse_search_for_verification(verify_id, 0)

    kfs = detail.get("keyframes") or []
    rec_idxs = [int(k["index"]) for k in kfs if k.get("is_recommended")] or _select_top_distinct_keyframes(kfs, 3)
    reverse_map = dict(detail.get("reverse_results") or {})
    to_scan = [i for i in rec_idxs[:3] if str(i) not in reverse_map] or rec_idxs[:3]

    async def _do(idx: int) -> Tuple[str, Dict[str, Any]]:
        _d, _s, ip, _p = await asyncio.to_thread(_resolve_session_and_frame_sync, verify_id, idx)
        return str(idx), await run_reverse_image_search(ip, "")

    pairs = await asyncio.gather(*[_do(i) for i in to_scan])
    for k_str, rdata in pairs:
        reverse_map[k_str] = rdata
    return await asyncio.to_thread(_persist_verification_updates_sync, verify_id, reverse_map=reverse_map)


def render_custom_ela_png_sync(verify_id: int, quality: int = 90, scale: int = 18, keyframe_index: int = 0) -> Tuple[bytes, Dict[str, Any]]:
    """Génère à la volée une carte ELA interactive avec curseurs qualité/intensité."""
    _detail, _sdir, img_path, _pub = _resolve_session_and_frame_sync(verify_id, keyframe_index)
    return generate_ela_with_score_sync(img_path.read_bytes(), quality=quality, scale=scale)


async def run_ocr_for_verification(
    verify_id: int,
    keyframe_index: int = 0,
    all_keyframes: bool = False,
) -> Dict[str, Any]:
    """Exécute l'OCR multilingue CPU (Tesseract AR/FR/EN + RapidOCR) sur 1 plan ou tous les plans clés."""
    detail = await asyncio.to_thread(get_verification_detail_sync, verify_id)
    if not detail:
        raise ValueError(f"Vérification #{verify_id} introuvable.")

    if detail["media_type"] == "video" and all_keyframes:
        kfs = detail.get("keyframes") or []
        merged_lines: List[str] = []
        dates_set = set()
        handles_set = set()
        iocs_seen = set()
        iocs_all: List[Dict[str, str]] = []
        engines = set()
        for kf in kfs[:8]:
            _d, _s, ip, _p = await asyncio.to_thread(_resolve_session_and_frame_sync, verify_id, int(kf["index"]))
            rep = await asyncio.to_thread(run_multilingual_ocr_sync, ip)
            if rep.get("engine"):
                engines.add(rep["engine"])
            for ln in rep.get("lines") or []:
                if ln not in merged_lines:
                    merged_lines.append(ln)
            dates_set.update(rep.get("dates_found") or [])
            handles_set.update(rep.get("handles_found") or [])
            for ic in rep.get("iocs") or []:
                key = (ic["ioc_type"], ic["value_defanged"])
                if key not in iocs_seen:
                    iocs_seen.add(key)
                    iocs_all.append(ic)
        raw_text = "\n".join(merged_lines)[:4000]
        translated_fr = ""
        if raw_text.strip() and not is_sovereign_strict_mode():
            try:
                from app.translator import _clients5_translate_many

                src_lang = "ar" if re.search(r"[\u0600-\u06FF]", raw_text) else "auto"
                tr = await asyncio.to_thread(_clients5_translate_many, [raw_text[:1100]], src_lang)
                if tr and tr[0]:
                    translated_fr = tr[0].strip()
            except Exception:
                pass
        ocr_rep = {
            "engine": " / ".join(sorted(engines)) or "OCR Multi-Plans",
            "scope": f"Tous les plans clés ({len(kfs)})",
            "raw_text": raw_text,
            "lines": merged_lines[:60],
            "translated_fr": translated_fr,
            "dates_found": sorted(dates_set)[:15],
            "handles_found": sorted(handles_set)[:15],
            "iocs": iocs_all[:15],
            "ocr_at": utc_now_iso(),
        }
    else:
        _d, _s, ip, _p = await asyncio.to_thread(_resolve_session_and_frame_sync, verify_id, keyframe_index)
        ocr_rep = await asyncio.to_thread(run_multilingual_ocr_sync, ip)
        ocr_rep["scope"] = f"Plan #{keyframe_index + 1}" if detail["media_type"] == "video" else "Image principale"

    forensics = dict(detail.get("forensics") or {})
    forensics["ocr"] = ocr_rep
    return await asyncio.to_thread(_persist_verification_updates_sync, verify_id, forensics=forensics)


async def transcribe_verification_audio(verify_id: int, language: str = "fr") -> Dict[str, Any]:
    """
    Extrait la piste audio d'une vidéo vérifiée (`audio.wav` 16kHz mono via FFmpeg) puis lance
    la transcription locale Whisper CPU (avec traduction auto FR si langue étrangère).
    """
    from app.services.audio_service import _run_transcription_backend, validate_audio_language

    lang_info = validate_audio_language(language)
    detail = await asyncio.to_thread(get_verification_detail_sync, verify_id)
    if not detail:
        raise ValueError(f"Vérification #{verify_id} introuvable.")
    if detail["media_type"] != "video":
        raise ValueError("La transcription audio s'applique uniquement aux vérifications vidéo.")

    with get_db_connection() as conn:
        row = conn.execute("SELECT session_dir FROM media_verifications WHERE id = ?", (verify_id,)).fetchone()
    sdir = Path(row["session_dir"]).resolve()
    vid_candidates = [p for p in sdir.iterdir() if p.is_file() and p.name.startswith("source.")]
    if not vid_candidates:
        raise ValueError("Fichier vidéo source absent de la session.")
    video_path = vid_candidates[0]

    ff_exe, _ = _detect_ffmpeg()
    if not ff_exe:
        raise ValueError("FFmpeg introuvable pour extraire la piste audio.")

    wav_path = sdir / "audio.wav"
    proc = await asyncio.to_thread(
        subprocess.run,
        [ff_exe, "-hide_banner", "-loglevel", "error", "-y", "-i", str(video_path), "-vn", "-ac", "1", "-ar", "16000", "-t", "300", str(wav_path)],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        timeout=45,
    )
    if proc.returncode != 0 or not wav_path.is_file() or wav_path.stat().st_size < 1000:
        raise ValueError("Cette vidéo ne contient aucune piste audio exploitable.")

    transcript_report: Dict[str, Any] = {
        "language": lang_info["code"],
        "language_label": lang_info["label"],
        "quality_warning": lang_info["warning"],
        "audio_asset": "audio.wav",
        "status": "ok",
        "transcript": "",
        "translated_fr": "",
        "duration_sec": None,
        "transcribed_at": utc_now_iso(),
    }

    try:
        txt_raw, dur_sec = await _run_transcription_backend(str(wav_path), lang_info["code"])
        txt = (txt_raw or "").strip()
        transcript_report["transcript"] = txt
        transcript_report["duration_sec"] = round(float(dur_sec), 1) if dur_sec else None
        if txt and lang_info["code"] != "fr" and not is_sovereign_strict_mode():
            try:
                from app.translator import _clients5_translate_many

                tr = await asyncio.to_thread(_clients5_translate_many, [txt[:1150]], lang_info["code"])
                if tr and tr[0]:
                    transcript_report["translated_fr"] = tr[0].strip()
            except Exception:
                pass
    except Exception as exc:
        transcript_report["status"] = "whisper_unavailable"
        transcript_report["error"] = str(exc)

    forensics = dict(detail.get("forensics") or {})
    forensics["audio_transcript"] = transcript_report
    return await asyncio.to_thread(_persist_verification_updates_sync, verify_id, forensics=forensics)


async def run_weather_chrono_for_verification(
    *,
    city_query: str = "",
    lat: Optional[float] = None,
    lon: Optional[float] = None,
    date_str: str,
    hour_local: int = 12,
    tz_offset_hours: int = 3,
    verify_id: Optional[int] = None,
) -> Dict[str, Any]:
    """Exécute le contrôle Météo Historique (Open-Meteo Archive 0 clé API) + Ombres Solaires et l'attache si verify_id."""
    report = await verify_historical_weather_and_sun(
        city_query=city_query,
        lat=lat,
        lon=lon,
        date_str=date_str,
        hour_local=hour_local,
        tz_offset_hours=tz_offset_hours,
    )
    if verify_id is not None:
        detail = await asyncio.to_thread(get_verification_detail_sync, verify_id)
        if detail:
            forensics = dict(detail.get("forensics") or {})
            forensics["weather_chrono"] = report
            await asyncio.to_thread(_persist_verification_updates_sync, verify_id, forensics=forensics)
    return report


def attach_verification_to_case_sync(
    verify_id: int,
    case_id: int,
    note: str = "",
    actor: str = "Analyste SDAT",
    role: str = "analyst",
) -> Dict[str, Any]:
    """Rattache la vérification média à un Dossier d'Enquête SDAT et ajoute une synthèse dans la Timeline du dossier."""
    detail = get_verification_detail_sync(verify_id)
    if not detail:
        raise ValueError(f"Vérification #{verify_id} introuvable.")
    with get_db_connection() as conn:
        c_row = conn.execute("SELECT id, code_ref, title FROM case_files WHERE id = ?", (case_id,)).fetchone()
        if not c_row:
            raise ValueError(f"Dossier d'enquête #{case_id} introuvable.")
        conn.execute("UPDATE media_verifications SET case_id = ? WHERE id = ?", (case_id, verify_id))
        conn.commit()

    src_suffix = f" ({detail['earliest_source']})" if detail.get("earliest_source") else ""
    lines = [
        f"[VÉRIF MÉDIA {detail['verify_code']}] {detail['title']} ({detail['media_type'].upper()} · {detail['platform']})",
        f"Verdict : {detail['verdict_text']}",
        f"1ère trace détectée : {detail['earliest_date_found'] or 'Aucune'}{src_suffix}",
        f"SHA-256 : {detail['sha256']}",
    ]
    if detail.get("source_url"):
        lines.append(f"Lien source : {detail['source_url']}")
    ocr_txt = ((detail.get("forensics") or {}).get("ocr") or {}).get("raw_text") or ""
    if ocr_txt:
        lines.append(f"Texte OCR extrait : {ocr_txt[:220]}")
    if note.strip():
        lines.append(f"Note analyste : {note.strip()[:500]}")
    add_case_note(case_id, "\n".join(lines), author=actor)

    record_audit_event(
        actor=actor,
        role=role,
        action="media_verification_attached_case",
        target_type="media_verification",
        target_id=verify_id,
        detail=f"{detail['verify_code']} -> {c_row['code_ref']}",
    )
    return get_verification_detail_sync(verify_id)  # type: ignore[return-value]


def seal_verification_evidence_sync(
    verify_id: int,
    case_id: Optional[int] = None,
    note: str = "",
    actor: str = "Analyste SDAT",
    role: str = "analyst",
) -> Dict[str, Any]:
    """Scelle cryptographiquement la vérification média (SHA-256) dans le coffre `EVIDENCE_DIR` + `evidence_seals`."""
    detail = get_verification_detail_sync(verify_id)
    if not detail:
        raise ValueError(f"Vérification #{verify_id} introuvable.")

    eff_case_id = case_id if case_id is not None else detail.get("case_id")
    if eff_case_id is not None:
        with get_db_connection() as conn:
            if not conn.execute("SELECT 1 FROM case_files WHERE id = ?", (eff_case_id,)).fetchone():
                raise ValueError(f"Dossier #{eff_case_id} introuvable.")

    now_iso = utc_now_iso()
    seal_code = f"SDAT-EV-{datetime.now(timezone.utc).strftime('%Y%m%d')}-{secrets.token_hex(3).upper()}"
    ev_dir = _ensure_evidence_dir()
    bundle_path = (ev_dir / f"{seal_code}.json").resolve()

    bundle_payload = {
        "schema": "openveille.evidence_bundle.v8.2.media_verification",
        "seal_code": seal_code,
        "sealed_at_utc": now_iso,
        "sealed_by": actor,
        "seal_note": note.strip()[:1000],
        "case_id": eff_case_id,
        "verification": detail,
        "article": {
            "content_fr": (
                f"Vérification Média OSINT {detail['verify_code']} ({detail['media_type'].upper()})\n"
                f"Verdict : {detail['verdict_text']}\n"
                f"1ère apparition détectée : {detail['earliest_date_found'] or 'Aucune'} ({detail['earliest_source'] or '—'})\n"
                f"SHA-256 original : {detail['sha256']}"
            )
        },
        "iocs": ((detail.get("forensics") or {}).get("ocr") or {}).get("iocs") or [],
    }
    canonical = json.dumps(bundle_payload, ensure_ascii=False, sort_keys=True, indent=2).encode("utf-8")
    bundle_path.write_bytes(canonical)
    bundle_sha256 = hashlib.sha256(canonical).hexdigest()

    with get_db_connection() as conn:
        cur = conn.execute(
            """
            INSERT INTO evidence_seals (
                seal_code, article_id, case_id, title, source_name, source_url,
                captured_by, bundle_path, bundle_sha256, media_sha256,
                file_size_bytes, metadata_json, created_at
            )
            VALUES (?, NULL, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                seal_code,
                eff_case_id,
                f"[{detail['verify_code']}] {detail['title']}"[:240],
                f"Vérif Média · {detail['platform']}"[:120],
                detail.get("source_url") or "",
                actor[:80],
                str(bundle_path),
                bundle_sha256,
                detail["sha256"],
                len(canonical),
                json.dumps({"verify_id": verify_id, "verify_code": detail["verify_code"], "verdict": detail["verdict_level"]}),
                now_iso,
            ),
        )
        seal_id = int(cur.lastrowid)
        conn.execute(
            "UPDATE media_verifications SET seal_id = ?, seal_code = ?, case_id = COALESCE(?, case_id) WHERE id = ?",
            (seal_id, seal_code, eff_case_id, verify_id),
        )
        conn.commit()

    record_audit_event(
        actor=actor,
        role=role,
        action="media_verification_sealed",
        target_type="evidence_seal",
        target_id=seal_id,
        detail=f"{seal_code} <- {detail['verify_code']} | sha256={bundle_sha256[:16]}...",
    )
    return {
        "seal_id": seal_id,
        "seal_code": seal_code,
        "bundle_sha256": bundle_sha256,
        "media_sha256": detail["sha256"],
        "certificate_url": f"/api/evidence/{seal_id}/certificate",
        "verification": get_verification_detail_sync(verify_id),
    }


async def archive_verification_wayback(
    verify_id: int,
    actor: str = "Analyste SDAT",
    role: str = "analyst",
) -> Dict[str, Any]:
    """Tente de figer l'URL source sur Wayback Machine (avant suppression du post) + liens Archive.today."""
    detail = await asyncio.to_thread(get_verification_detail_sync, verify_id)
    if not detail:
        raise ValueError(f"Vérification #{verify_id} introuvable.")
    src_url = (detail.get("source_url") or "").strip()
    if not src_url.startswith(("http://", "https://")):
        raise ValueError("Aucune URL source publique à archiver pour cette vérification (fichier local).")

    links = build_wayback_links(src_url)
    wb_res: Dict[str, Any] = {
        "source_url": src_url,
        "status": "blocked_sovereign" if is_sovereign_strict_mode() else "manual_ready",
        "snapshot_url": "",
        "wayback_save_url": links.get("wayback_save", ""),
        "wayback_history_url": links.get("wayback_history", ""),
        "archive_today_url": links.get("archive_today", ""),
        "archived_at": utc_now_iso(),
    }

    if not is_sovereign_strict_mode():
        proxy = (get_settings().outbound_http_proxy or "").strip() or None
        try:
            async with httpx.AsyncClient(timeout=18.0, follow_redirects=True, proxy=proxy) as client:
                # 1. Vérifier s'il existe déjà un instantané Wayback
                avail = await client.get("https://archive.org/wayback/available", params={"url": src_url})
                if avail.status_code == 200:
                    closest = (avail.json().get("archived_snapshots") or {}).get("closest") or {}
                    if closest.get("available") and closest.get("url"):
                        wb_res["snapshot_url"] = str(closest["url"])
                        wb_res["status"] = "archived"
                # 2. Soumettre une nouvelle capture SavePageNow
                save_resp = await client.get(
                    f"https://web.archive.org/save/{src_url}",
                    headers={"User-Agent": "OpenVeille-SDAT/8.2"},
                )
                content_loc = save_resp.headers.get("content-location") or save_resp.headers.get("location") or ""
                if content_loc.startswith("/web/"):
                    wb_res["snapshot_url"] = f"https://web.archive.org{content_loc}"
                    wb_res["status"] = "archived"
                elif str(save_resp.url).startswith("https://web.archive.org/web/"):
                    wb_res["snapshot_url"] = str(save_resp.url)
                    wb_res["status"] = "archived"
        except Exception as exc:
            wb_res["note"] = f"Sauvegarde auto différée ({type(exc).__name__}) — utilisez les liens directs ci-dessous."

    forensics = dict(detail.get("forensics") or {})
    forensics["wayback_archive"] = wb_res
    updated = await asyncio.to_thread(_persist_verification_updates_sync, verify_id, forensics=forensics)
    record_audit_event(actor, role, "media_verification_wayback", "media_verification", verify_id, wb_res["status"])
    return updated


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
                   case_id, seal_id, seal_code, captured_by, created_at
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
    suf = target.suffix.lower()
    mime_map = {
        ".png": "image/png",
        ".jpg": "image/jpeg",
        ".jpeg": "image/jpeg",
        ".webp": "image/webp",
        ".wav": "audio/wav",
        ".mp4": "video/mp4",
    }
    return target, mime_map.get(suf, "application/octet-stream")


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
        if str(k_idx).isdigit():
            plan_lbl = f"Plan #{int(k_idx) + 1}"
        else:
            plan_lbl = f"Zone ROI ({(rev or {}).get('roi_label') or k_idx})"
        te_items = ((rev or {}).get("tineye") or {}).get("items") or []
        for it in te_items[:8]:
            rows_html += (
                f"<tr><td>{e(plan_lbl)}</td><td>TinEye</td>"
                f"<td><strong>{e(str(it.get('crawl_date') or '—'))}</strong></td>"
                f"<td>{e(str(it.get('domain') or ''))}</td>"
                f"<td style='word-break:break-all;'>{e(str(it.get('url') or ''))}</td></tr>"
            )
        yx_items = ((rev or {}).get("yandex") or {}).get("items") or []
        for it in yx_items[:6]:
            rows_html += (
                f"<tr><td>{e(plan_lbl)}</td><td>Yandex</td>"
                f"<td>{e(str(it.get('inferred_date') or '—'))}</td>"
                f"<td>{e(str(it.get('domain') or ''))}</td>"
                f"<td style='word-break:break-all;'>{e(str(it.get('title') or ''))} — {e(str(it.get('url') or ''))}</td></tr>"
            )
    if not rows_html:
        rows_html = "<tr><td colspan='5' style='color:#64748b;'>Aucune occurrence web enregistrée.</td></tr>"

    forensics = detail.get("forensics") or {}
    lab_rows = ""
    if forensics.get("ela_stats"):
        lab_rows += f"<tr><th>Analyse ELA</th><td>{e(str(forensics['ela_stats'].get('verdict') or '—'))}</td></tr>"
    if forensics.get("clone_report"):
        lab_rows += f"<tr><th>Détection Clones (Copy-Move)</th><td>{e(str(forensics['clone_report'].get('summary') or '—'))}</td></tr>"
    if forensics.get("dqt_fft"):
        dqt = forensics["dqt_fft"]
        lab_rows += f"<tr><th>Signature JPEG / FFT</th><td>{e(str(dqt.get('platform_signature') or ''))} · {e(str(dqt.get('fft_note') or ''))}</td></tr>"
    if (forensics.get("ocr") or {}).get("raw_text"):
        ocr = forensics["ocr"]
        ocr_snip = ocr["raw_text"][:400]
        if ocr.get("translated_fr"):
            ocr_snip += f" | FR : {ocr['translated_fr'][:300]}"
        lab_rows += f"<tr><th>Texte OCR détecté</th><td>{e(ocr_snip)}</td></tr>"
    if forensics.get("weather_chrono"):
        wc = forensics["weather_chrono"]
        lab_rows += f"<tr><th>Météo Historique &amp; Soleil</th><td>{e(str(wc.get('location_name')))} ({e(str(wc.get('date')))} {wc.get('hour_local')}h) : {e(' · '.join(wc.get('checklist') or []))}</td></tr>"
    if detail.get("seal_code"):
        lab_rows += f"<tr><th>Scellé Judiciaire SHA-256</th><td><strong>{e(str(detail['seal_code']))}</strong></td></tr>"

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
    <div style="font-size:11px;text-transform:uppercase;color:#475569;font-weight:700;">Police Nationale de Djibouti — SDAT · Labo Média OSINT V8.2</div>
    <h1 style="margin:4px 0 0;font-size:20px;">Fiche de Vérification d'Antériorité &amp; Forensique ({e(detail['media_type'].upper())})</h1>
    <div style="font-size:12px;color:#334155;">Référence : <strong>{e(detail['verify_code'])}</strong> · Analysé le {e(str(detail['created_at']))} par {e(str(detail['captured_by']))}</div>
  </div>
  <div class="verdict">{e(str(detail['verdict_text']))}</div>
  <div class="hash">SHA-256 : {e(str(detail['sha256']))}</div>
  <table>
    <tr><th style="width:26%;">Objet / Titre</th><td><strong>{e(str(detail['title']))}</strong></td></tr>
    <tr><th>Origine</th><td>{e(str(detail['platform']))} {f"· {e(str(detail['source_url']))}" if detail['source_url'] else ''}</td></tr>
    <tr><th>Plus ancienne date détectée</th><td><strong>{e(str(detail['earliest_date_found'] or 'Aucune'))}</strong> {f"({e(str(detail['earliest_source']))})" if detail['earliest_source'] else ''}</td></tr>
    {lab_rows}
  </table>
  <h3 style="margin:16px 0 6px;font-size:14px;">Occurrences Web détectées (TinEye / Yandex / Zones ROI)</h3>
  <table>
    <thead><tr><th>Plan / Zone</th><th>Moteur</th><th>Date</th><th>Domaine</th><th>URL / Titre</th></tr></thead>
    <tbody>{rows_html}</tbody>
  </table>
</body></html>"""
