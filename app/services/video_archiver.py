"""
Capture & Archivage Vidéo OSINT Probatoire — OpenVeille V8.0 (Lot A).
- Moteur de référence GitHub : `yt-dlp` + impersonation Chrome via `curl_cffi` (TikTok sans filigrane,
  Facebook Reels/Watch, YouTube 4K/1080p, X/Twitter, Instagram, Telegram, +1 800 plateformes) + `ffmpeg`.
- Protection Anti-SSRF stricte (`validate_external_url`), respect de `OUTBOUND_HTTP_PROXY`, support
  optionnel `data/cookies.txt`, plafond anti-DoS (`VIDEO_MAX_MB`), suivi de progression temps réel.
- Calcul automatique SHA-256 probatoire du fichier archivé + vérification disque + Certificat A4 imprimable.
"""

from __future__ import annotations

import asyncio
import hashlib
import hmac
import html
import json
import logging
import os
import re
import secrets
import shutil
import urllib.parse
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from app.core.config import get_settings
from app.core.security import SSRFError, validate_external_url
from app.database import get_db_connection, record_audit_event, utc_now_iso

logger = logging.getLogger("openveille.video_archiver")

QUALITY_MODES = ("best_mp4", "best_raw", "1080p", "720p", "audio_mp3")


def _detect_ffmpeg() -> Tuple[Optional[str], str]:
    """Détecte `ffmpeg` système (Docker/Linux/Windows) ou repli automatique `imageio-ffmpeg`."""
    sys_ff = shutil.which("ffmpeg")
    if sys_ff:
        return sys_ff, "system"
    try:
        import imageio_ffmpeg

        exe = imageio_ffmpeg.get_ffmpeg_exe()
        if exe and os.path.isfile(exe):
            return exe, "imageio_ffmpeg"
    except Exception:
        pass
    return None, "none"


def _cookies_file_path() -> Optional[Path]:
    settings = get_settings()
    cand = Path(settings.database_path).resolve().parent / "cookies.txt"
    return cand if cand.is_file() else None


def _ensure_videos_dir() -> Path:
    d = Path(get_settings().videos_dir).resolve()
    d.mkdir(parents=True, exist_ok=True)
    return d


def get_video_archiver_status() -> Dict[str, Any]:
    settings = get_settings()
    yt_ok = False
    yt_ver = ""
    try:
        import yt_dlp

        yt_ok = True
        yt_ver = getattr(yt_dlp.version, "__version__", "")
    except Exception:
        pass

    cffi_ok = False
    try:
        import curl_cffi  # noqa: F401

        cffi_ok = True
    except Exception:
        pass

    ff_path, ff_src = _detect_ffmpeg()
    with get_db_connection() as conn:
        archived_count = conn.execute("SELECT COUNT(*) FROM video_archives").fetchone()[0]

    return {
        "ready": yt_ok,
        "yt_dlp_installed": yt_ok,
        "yt_dlp_version": yt_ver,
        "ffmpeg_available": bool(ff_path),
        "ffmpeg_source": ff_src,
        "curl_cffi_available": cffi_ok,
        "cookies_file_present": _cookies_file_path() is not None,
        "max_mb": settings.video_max_mb,
        "archived_count": int(archived_count),
    }


def _build_yt_dlp_base_opts(url: str, allow_impersonate: bool = True, use_cookies: bool = True) -> Dict[str, Any]:
    settings = get_settings()
    opts: Dict[str, Any] = {
        "quiet": True,
        "no_warnings": True,
        "noplaylist": True,
        "nocheckcertificate": bool(settings.allow_insecure_tls),
        "socket_timeout": 20,
        "retries": 2,
        "fragment_retries": 2,
        "http_headers": {
            "User-Agent": (
                "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
            )
        },
    }

    ff_path, _ = _detect_ffmpeg()
    if ff_path:
        opts["ffmpeg_location"] = ff_path

    proxy = (settings.outbound_http_proxy or "").strip()
    if proxy:
        opts["proxy"] = proxy

    if use_cookies:
        cookies = _cookies_file_path()
        if cookies:
            opts["cookiefile"] = str(cookies)

    if allow_impersonate:
        try:
            from yt_dlp.networking.impersonate import ImpersonateTarget

            opts["impersonate"] = ImpersonateTarget("chrome")
        except Exception:
            pass

    return opts


def _select_format_spec(url: str, quality_mode: str, has_ffmpeg: bool) -> Tuple[str, Optional[str]]:
    """Retourne (format_selector, merge_output_format) optimisé par plateforme et qualité."""
    low = (url or "").lower()
    is_tiktok = "tiktok.com" in low

    if quality_mode == "audio_mp3":
        return "bestaudio/best", None

    if not has_ffmpeg:
        # Sans ffmpeg, sélectionner le meilleur flux déjà fusionné
        if quality_mode == "720p":
            return "best[height<=720][ext=mp4]/best[height<=720]/best", None
        if quality_mode == "1080p":
            return "best[height<=1080][ext=mp4]/best[height<=1080]/best", None
        return "best[ext=mp4]/best", None

    if is_tiktok and quality_mode in ("best_mp4", "best_raw"):
        # TikTok : privilégier le flux natif sans filigrane haute qualité
        return "best[ext=mp4]/bestvideo+bestaudio/best", "mp4"

    if quality_mode == "720p":
        return "bestvideo[height<=720][ext=mp4]+bestaudio[ext=m4a]/bestvideo[height<=720]+bestaudio/best[height<=720]/best", "mp4"
    if quality_mode == "1080p":
        return "bestvideo[height<=1080][ext=mp4]+bestaudio[ext=m4a]/bestvideo[height<=1080]+bestaudio/best[height<=1080]/best", "mp4"
    if quality_mode == "best_raw":
        return "bestvideo+bestaudio/best", "mp4"

    # Par défaut `best_mp4` : meilleure qualité vidéo + audio compatible universellement MP4 (H.264 prioritaire si égalité)
    return (
        "bestvideo[ext=mp4]+bestaudio[ext=m4a]/"
        "bestvideo+bestaudio/"
        "best[ext=mp4]/best"
    ), "mp4"


def _extract_info_sync(
    url: str,
    download: bool = False,
    extra_opts: Optional[Dict[str, Any]] = None,
    use_cookies: bool = True,
) -> Dict[str, Any]:
    import yt_dlp

    opts = _build_yt_dlp_base_opts(url, allow_impersonate=True, use_cookies=use_cookies)
    if extra_opts:
        opts.update(extra_opts)

    try:
        with yt_dlp.YoutubeDL(opts) as ydl:
            info = ydl.extract_info(url, download=download)
            return info or {}
    except Exception as exc:
        # Si l'impersonation pose souci sur une plateforme spécifique, retenter sans impersonation
        if "impersonate" in opts:
            logger.debug(f"yt-dlp repli sans impersonation pour {url[:80]}: {exc}")
            opts_fallback = _build_yt_dlp_base_opts(url, allow_impersonate=False, use_cookies=use_cookies)
            if extra_opts:
                opts_fallback.update(extra_opts)
            with yt_dlp.YoutubeDL(opts_fallback) as ydl:
                info = ydl.extract_info(url, download=download)
                return info or {}
        raise


def _normalize_platform(extractor: str, url: str) -> str:
    ex = (extractor or "").lower().strip()
    host = ""
    try:
        host = (urllib.parse.urlparse(url or "").hostname or "").lower().rstrip(".")
    except Exception:
        host = ""

    def _host_matches(domains: Tuple[str, ...]) -> bool:
        return any(host == d or host.endswith(f".{d}") for d in domains)

    for name, ex_toks, host_domains in (
        ("TikTok", ("tiktok",), ("tiktok.com", "vm.tiktok.com", "vt.tiktok.com")),
        ("Facebook", ("facebook",), ("facebook.com", "fb.watch", "fb.com", "m.facebook.com")),
        ("YouTube", ("youtube",), ("youtube.com", "youtu.be")),
        ("X / Twitter", ("twitter",), ("x.com", "twitter.com")),
        ("Instagram", ("instagram",), ("instagram.com",)),
        ("Telegram", ("telegram",), ("t.me", "telegram.me")),
        ("Bluesky", ("bluesky", "bsky"), ("bsky.app",)),
        ("GitHub", ("github",), ("github.com",)),
        ("Vimeo", ("vimeo",), ("vimeo.com",)),
        ("Dailymotion", ("dailymotion",), ("dailymotion.com", "dai.ly")),
        ("Reddit", ("reddit",), ("reddit.com", "redd.it")),
    ):
        if any(ex.startswith(t) or f":{t}" in ex for t in ex_toks) or _host_matches(host_domains):
            return name
    return (extractor or "Web").split(":")[0].capitalize()[:40]


async def probe_video_url(url: str) -> Dict[str, Any]:
    """Interroge les métadonnées et qualités disponibles d'une vidéo sans encore la télécharger."""
    clean_url = await validate_external_url(url)
    info = await asyncio.to_thread(_extract_info_sync, clean_url, False, None)

    formats = info.get("formats") or []
    resolutions = sorted(
        {
            int(f["height"])
            for f in formats
            if isinstance(f.get("height"), (int, float)) and int(f["height"]) >= 144
        },
        reverse=True,
    )
    best_h = resolutions[0] if resolutions else (int(info["height"]) if info.get("height") else None)
    best_res = f"{best_h}p" if best_h else "Meilleure source"

    return {
        "url": clean_url,
        "platform": _normalize_platform(str(info.get("extractor") or info.get("extractor_key") or ""), clean_url),
        "title": str(info.get("title") or "Vidéo OSINT")[:240],
        "uploader": str(info.get("uploader") or info.get("channel") or info.get("creator") or "")[:120],
        "upload_date": str(info.get("upload_date") or "")[:16],
        "duration_sec": float(info["duration"]) if info.get("duration") is not None else None,
        "thumbnail_url": str(info.get("thumbnail") or "")[:600],
        "view_count": int(info["view_count"]) if info.get("view_count") is not None else None,
        "description": str(info.get("description") or "")[:800],
        "best_resolution": best_res,
        "available_heights": resolutions[:8],
    }


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        while True:
            chunk = fh.read(1024 * 1024)
            if not chunk:
                break
            h.update(chunk)
    return h.hexdigest()


def _run_download_job_sync(
    archive_id: int,
    seal_code: str,
    url: str,
    quality_mode: str,
    actor: str,
    role: str,
) -> None:
    """Exécute le téléchargement yt-dlp + fusion FFmpeg + calcul SHA-256 dans un thread dédié."""
    settings = get_settings()
    videos_dir = _ensure_videos_dir()
    ff_path, _ = _detect_ffmpeg()
    fmt_spec, merge_fmt = _select_format_spec(url, quality_mode, bool(ff_path))
    max_bytes = int(settings.video_max_mb) * 1024 * 1024

    last_pct_written = {"pct": 0}

    def _progress_hook(d: Dict[str, Any]) -> None:
        status = d.get("status")
        if status == "downloading":
            total = d.get("total_bytes") or d.get("total_bytes_estimate") or 0
            downloaded = d.get("downloaded_bytes") or 0
            if total > 0:
                pct = min(92, max(2, int((downloaded / total) * 90)))
                if pct >= last_pct_written["pct"] + 8:
                    last_pct_written["pct"] = pct
                    try:
                        with get_db_connection() as conn:
                            conn.execute(
                                "UPDATE video_archives SET progress_pct = ?, status = 'downloading' WHERE id = ?",
                                (pct, archive_id),
                            )
                            conn.commit()
                    except Exception:
                        pass
        elif status == "finished":
            try:
                with get_db_connection() as conn:
                    conn.execute(
                        "UPDATE video_archives SET progress_pct = 95, status = 'processing' WHERE id = ?",
                        (archive_id,),
                    )
                    conn.commit()
            except Exception:
                pass

    out_tmpl = str(videos_dir / f"{seal_code}.%(ext)s")
    extra_opts: Dict[str, Any] = {
        "format": fmt_spec,
        "outtmpl": out_tmpl,
        "max_filesize": max_bytes,
        "progress_hooks": [_progress_hook],
        "restrictfilenames": True,
        "overwrites": True,
    }
    if merge_fmt:
        extra_opts["merge_output_format"] = merge_fmt
    if quality_mode == "audio_mp3" and ff_path:
        extra_opts["postprocessors"] = [
            {
                "key": "FFmpegExtractAudio",
                "preferredcodec": "mp3",
                "preferredquality": "192",
            }
        ]

    try:
        info = _extract_info_sync(url, download=True, extra_opts=extra_opts)

        # Résoudre le fichier final écrit dans videos_dir (préfixé par seal_code)
        candidates = sorted(
            [
                p
                for p in videos_dir.iterdir()
                if p.is_file()
                and p.name.startswith(seal_code)
                and not p.name.endswith((".part", ".ytdl", ".tmp"))
            ],
            key=lambda p: p.stat().st_size,
            reverse=True,
        )
        if not candidates:
            raise RuntimeError("Aucun fichier vidéo généré après téléchargement (taille > limite ou flux protégé).")

        final_file = candidates[0].resolve()
        if not str(final_file).startswith(str(videos_dir)):
            raise RuntimeError("Chemin de sortie hors du répertoire VIDEOS_DIR.")

        file_size = final_file.stat().st_size
        if file_size <= 0:
            raise RuntimeError("Fichier vidéo téléchargé vide.")

        digest = _sha256_file(final_file)
        platform = _normalize_platform(str(info.get("extractor") or info.get("extractor_key") or ""), url)
        title = str(info.get("title") or seal_code)[:260]
        uploader = str(info.get("uploader") or info.get("channel") or "")[:120]
        upload_date = str(info.get("upload_date") or "")[:16]
        duration = float(info["duration"]) if info.get("duration") is not None else None
        width = int(info["width"]) if info.get("width") else None
        height = int(info["height"]) if info.get("height") else None
        res_label = (
            "Audio MP3 192k"
            if quality_mode == "audio_mp3"
            else (f"{width}×{height} ({height}p)" if width and height else (f"{height}p" if height else final_file.suffix.lstrip(".").upper()))
        )
        thumb = str(info.get("thumbnail") or "")[:600]
        meta = {
            "extractor": str(info.get("extractor") or ""),
            "webpage_url": str(info.get("webpage_url") or url),
            "view_count": info.get("view_count"),
            "like_count": info.get("like_count"),
            "description": str(info.get("description") or "")[:1000],
            "vcodec": str(info.get("vcodec") or ""),
            "acodec": str(info.get("acodec") or ""),
            "ext": final_file.suffix.lstrip(".").lower(),
        }
        completed_at = utc_now_iso()

        with get_db_connection() as conn:
            conn.execute(
                """
                UPDATE video_archives
                SET platform = ?, title = ?, uploader = ?, upload_date = ?, duration_sec = ?,
                    width = ?, height = ?, resolution_label = ?, file_path = ?, filename = ?,
                    file_size_bytes = ?, sha256 = ?, thumbnail_url = ?, status = 'completed',
                    progress_pct = 100, error_msg = '', metadata_json = ?, completed_at = ?
                WHERE id = ?
                """,
                (
                    platform,
                    title,
                    uploader,
                    upload_date,
                    duration,
                    width,
                    height,
                    res_label,
                    str(final_file),
                    final_file.name,
                    file_size,
                    digest,
                    thumb,
                    json.dumps(meta, ensure_ascii=False),
                    completed_at,
                    archive_id,
                ),
            )
            conn.commit()

        record_audit_event(
            actor=actor,
            role=role,
            action="video_archived",
            target_type="video_archive",
            target_id=archive_id,
            detail=f"{seal_code} | {platform} | {res_label} | sha256={digest[:16]}",
        )
    except Exception as exc:
        err_clean = re.sub(r"\x1b\[[0-9;]*m", "", str(exc)).strip()[:480]
        logger.warning(f"Capture vidéo #{archive_id} ({seal_code}) échouée : {err_clean}")
        with get_db_connection() as conn:
            conn.execute(
                "UPDATE video_archives SET status = 'failed', error_msg = ?, completed_at = ? WHERE id = ?",
                (err_clean, utc_now_iso(), archive_id),
            )
            conn.commit()


async def start_video_archive(
    url: str,
    quality_mode: str = "best_mp4",
    case_id: Optional[int] = None,
    actor: str = "Analyste SDAT",
    role: str = "analyst",
) -> Dict[str, Any]:
    """Valide l'URL (Anti-SSRF), crée le scellé vidéo et lance le téléchargement HD en arrière-plan."""
    clean_url = await validate_external_url(url)
    qmode = quality_mode if quality_mode in QUALITY_MODES else "best_mp4"
    seal_code = f"VID-{datetime.now(timezone.utc).strftime('%Y%m%d')}-{secrets.token_hex(3).upper()}"
    platform = _normalize_platform("", clean_url)
    now_iso = utc_now_iso()

    with get_db_connection() as conn:
        if case_id is not None:
            c_ok = conn.execute("SELECT 1 FROM case_files WHERE id = ?", (case_id,)).fetchone()
            if not c_ok:
                raise ValueError(f"Dossier #{case_id} introuvable.")
        cur = conn.execute(
            """
            INSERT INTO video_archives (
                seal_code, source_url, platform, title, quality_mode,
                status, progress_pct, case_id, captured_by, created_at
            )
            VALUES (?, ?, ?, ?, ?, 'downloading', 5, ?, ?, ?)
            """,
            (seal_code, clean_url, platform, f"Capture {platform} en cours...", qmode, case_id, actor[:80], now_iso),
        )
        archive_id = int(cur.lastrowid)
        conn.commit()

    # Lancer le téléchargement bloquant dans un thread background non-bloquant
    asyncio.create_task(
        asyncio.to_thread(_run_download_job_sync, archive_id, seal_code, clean_url, qmode, actor, role)
    )

    return {
        "id": archive_id,
        "seal_code": seal_code,
        "source_url": clean_url,
        "platform": platform,
        "quality_mode": qmode,
        "status": "downloading",
        "progress_pct": 5,
        "case_id": case_id,
        "created_at": now_iso,
    }


def list_video_archives_sync(case_id: Optional[int] = None, limit: int = 80) -> List[Dict[str, Any]]:
    lim = max(1, min(limit, 300))
    with get_db_connection() as conn:
        if case_id is not None:
            rows = conn.execute(
                """
                SELECT id, seal_code, source_url, platform, title, uploader, upload_date,
                       duration_sec, width, height, resolution_label, filename, file_size_bytes,
                       sha256, thumbnail_url, quality_mode, status, progress_pct, error_msg,
                       case_id, captured_by, metadata_json, created_at, completed_at
                FROM video_archives
                WHERE case_id = ?
                ORDER BY created_at DESC, id DESC
                LIMIT ?
                """,
                (case_id, lim),
            ).fetchall()
        else:
            rows = conn.execute(
                """
                SELECT id, seal_code, source_url, platform, title, uploader, upload_date,
                       duration_sec, width, height, resolution_label, filename, file_size_bytes,
                       sha256, thumbnail_url, quality_mode, status, progress_pct, error_msg,
                       case_id, captured_by, metadata_json, created_at, completed_at
                FROM video_archives
                ORDER BY created_at DESC, id DESC
                LIMIT ?
                """,
                (lim,),
            ).fetchall()

    out: List[Dict[str, Any]] = []
    for r in rows:
        it = dict(r)
        try:
            it["metadata"] = json.loads(it.get("metadata_json") or "{}")
        except Exception:
            it["metadata"] = {}
        it.pop("metadata_json", None)
        out.append(it)
    return out


def resolve_video_file_sync(archive_id: int) -> Tuple[Path, str, str]:
    """Résout le fichier vidéo de manière sûre (anti path-traversal)."""
    with get_db_connection() as conn:
        row = conn.execute(
            "SELECT id, seal_code, title, file_path, filename, status FROM video_archives WHERE id = ?",
            (archive_id,),
        ).fetchone()
    if not row:
        raise ValueError(f"Archive vidéo #{archive_id} introuvable.")
    if row["status"] != "completed" or not row["file_path"]:
        raise ValueError("Cette vidéo n'est pas encore prête ou a échoué.")

    root = _ensure_videos_dir()
    fpath = Path(row["file_path"]).resolve()
    if not str(fpath).startswith(str(root)) or not fpath.is_file():
        raise ValueError("Fichier vidéo introuvable sur le disque.")

    ext = fpath.suffix.lower()
    mime_map = {
        ".mp4": "video/mp4",
        ".webm": "video/webm",
        ".mkv": "video/x-matroska",
        ".mov": "video/quicktime",
        ".mp3": "audio/mpeg",
        ".m4a": "audio/mp4",
    }
    safe_title = re.sub(r"[^a-zA-Z0-9_-]+", "_", (row["title"] or row["seal_code"]))[:60].strip("_")
    dl_name = f"{row['seal_code']}_{safe_title}{ext}" if safe_title else fpath.name
    return fpath, dl_name, mime_map.get(ext, "application/octet-stream")


def verify_video_archive_sync(archive_id: int) -> Dict[str, Any]:
    with get_db_connection() as conn:
        row = conn.execute(
            "SELECT id, seal_code, file_path, sha256, file_size_bytes FROM video_archives WHERE id = ?",
            (archive_id,),
        ).fetchone()
    if not row:
        raise ValueError(f"Archive vidéo #{archive_id} introuvable.")

    root = _ensure_videos_dir()
    expected = str(row["sha256"] or "")
    now_iso = utc_now_iso()
    fpath = Path(row["file_path"]).resolve() if row["file_path"] else Path("")

    if not row["file_path"] or not str(fpath).startswith(str(root)) or not fpath.is_file():
        return {
            "valid": False,
            "archive_id": archive_id,
            "seal_code": row["seal_code"],
            "expected_sha256": expected,
            "actual_sha256": "",
            "verified_at": now_iso,
            "reason": "Fichier vidéo introuvable sur le disque.",
        }

    actual = _sha256_file(fpath)
    ok = bool(expected) and hmac.compare_digest(actual, expected)
    return {
        "valid": ok,
        "archive_id": archive_id,
        "seal_code": row["seal_code"],
        "expected_sha256": expected,
        "actual_sha256": actual,
        "verified_at": now_iso,
        "reason": "Intégrité vidéo SHA-256 confirmée." if ok else "ALERTE : le fichier vidéo a été altéré !",
    }


def delete_video_archive_sync(archive_id: int, actor: str = "Analyste SDAT", role: str = "analyst") -> bool:
    with get_db_connection() as conn:
        row = conn.execute("SELECT id, seal_code, file_path FROM video_archives WHERE id = ?", (archive_id,)).fetchone()
        if not row:
            return False
        conn.execute("DELETE FROM video_archives WHERE id = ?", (archive_id,))
        conn.commit()

    if row["file_path"]:
        try:
            root = _ensure_videos_dir()
            fpath = Path(row["file_path"]).resolve()
            if str(fpath).startswith(str(root)) and fpath.is_file():
                fpath.unlink()
        except OSError:
            pass

    record_audit_event(actor, role, "video_archive_deleted", "video_archive", archive_id, row["seal_code"])
    return True


def render_video_certificate_html(archive_id: int) -> str:
    verif = verify_video_archive_sync(archive_id)
    with get_db_connection() as conn:
        row = conn.execute("SELECT * FROM video_archives WHERE id = ?", (archive_id,)).fetchone()
    if not row:
        raise ValueError(f"Archive vidéo #{archive_id} introuvable.")

    e = html.escape
    status_badge = (
        '<span style="background:#065f46;color:#ecfdf5;padding:4px 10px;border-radius:4px;font-weight:700;">INTÈGRE (SHA-256 VALIDE)</span>'
        if verif["valid"]
        else '<span style="background:#991b1b;color:#fef2f2;padding:4px 10px;border-radius:4px;font-weight:700;">ALTÉRATION DÉTECTÉE</span>'
    )
    size_mb = round((row["file_size_bytes"] or 0) / (1024 * 1024), 2)
    return f"""<!DOCTYPE html>
<html lang="fr"><head><meta charset="utf-8" />
<title>Certificat de Capture Vidéo Probatoire — {e(row['seal_code'])}</title>
<style>
  @page {{ size: A4; margin: 16mm; }}
  body {{ font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif; color: #0f172a; padding: 24px; }}
  .hdr {{ border-bottom: 3px solid #0f172a; padding-bottom: 12px; margin-bottom: 16px; display: flex; justify-content: space-between; }}
  .hash {{ font-family: ui-monospace, Menlo, monospace; font-size: 11.5px; word-break: break-all; background: #0f172a; color: #38bdf8; padding: 8px 10px; border-radius: 4px; }}
  table {{ width: 100%; border-collapse: collapse; font-size: 12px; margin-top: 12px; }}
  th, td {{ border: 1px solid #cbd5e1; padding: 7px 9px; text-align: left; }}
  th {{ background: #e2e8f0; width: 26%; }}
  @media print {{ .no-print {{ display: none; }} body {{ padding: 0; }} }}
</style></head><body>
  <div class="no-print" style="text-align:right;margin-bottom:12px;">
    <button onclick="window.print()" style="background:#0f172a;color:#fff;border:none;padding:8px 14px;border-radius:6px;cursor:pointer;font-weight:600;">Imprimer / PDF</button>
  </div>
  <div class="hdr">
    <div>
      <div style="font-size:11px;text-transform:uppercase;color:#475569;font-weight:700;">Police Nationale de Djibouti — SDAT · Cellule Cyber &amp; OSINT</div>
      <h1 style="margin:4px 0 0;font-size:20px;">Certificat de Capture Vidéo Probatoire</h1>
      <div style="font-size:12px;color:#334155;">Référence : <strong>{e(row['seal_code'])}</strong> · Capturé le {e(str(row['completed_at'] or row['created_at']))}</div>
    </div>
    <div>{status_badge}</div>
  </div>
  <div style="font-size:10px;text-transform:uppercase;color:#64748b;font-weight:700;margin-bottom:4px;">Empreinte SHA-256 du fichier média ({size_mb} Mo)</div>
  <div class="hash">{e(str(row['sha256'] or ''))}</div>
  <table>
    <tr><th>Titre</th><td><strong>{e(str(row['title'] or ''))}</strong></td></tr>
    <tr><th>Plateforme / Auteur</th><td>{e(str(row['platform'] or ''))} · {e(str(row['uploader'] or 'Non renseigné'))}</td></tr>
    <tr><th>URL source</th><td style="word-break:break-all;">{e(str(row['source_url'] or ''))}</td></tr>
    <tr><th>Qualité / Durée</th><td>{e(str(row['resolution_label'] or ''))} · {int(row['duration_sec'] or 0)} s</td></tr>
    <tr><th>Fichier archivé</th><td><code>{e(str(row['filename'] or ''))}</code></td></tr>
    <tr><th>Opérateur SDAT</th><td>{e(str(row['captured_by'] or ''))}</td></tr>
    <tr><th>Vérification</th><td>{e(verif['reason'])} ({e(verif['verified_at'])})</td></tr>
  </table>
</body></html>"""
