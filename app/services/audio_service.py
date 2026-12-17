"""
Service de transcription audio / radio / TV locale sur CPU via faster-whisper int8 (T4.2 — OpenVeille V6.4).

Principes de conception & sécurité :
- 100 % CPU (`compute_type="int8"`, `vad_filter=True` Silero VAD, file strictement sérialisée `BoundedSemaphore(1)`).
- Mode natif intégré (`faster-whisper` dans `.venv`, idéal tour Windows sans Docker) OU micro-service isolé HTTP (`AUDIO_TRANSCRIBER_URL`).
- Matrice linguistique honnête & explicite :
  * FR / EN : Très bonne (`small` int8)
  * AR (MSA) : Correcte sur journaux TV/radio (`small`/`medium` int8)
  * AM / SO : Moyenne (`medium` int8 — relecture humaine obligatoire, balisé `[Transcription auto — à vérifier]`)
  * AA (Afar) : REJET EXPLICITE (HTTP 400) — Whisper ne prend pas en charge l'afar.
- Garde-fou critique Anti-SSRF FFmpeg : `-protocol_whitelist http,https,tcp,tls` + durée bornée `-t <= 900s` + `validate_external_url()`.
"""

from __future__ import annotations

import asyncio
import hashlib
import logging
import os
import shutil
import subprocess
import tempfile
import threading
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import httpx

from app.core.config import get_settings
from app.core.security import validate_external_url
from app.database import get_db_connection, utc_now_iso
from app.entity_engine import detect_article_entities
from app.services.geo_engine import detect_article_geolocations

logger = logging.getLogger("openveille.audio")

ALLOWED_AUDIO_EXTENSIONS = {".mp3", ".wav", ".m4a", ".ogg", ".webm", ".mp4", ".flac", ".aac"}
MAX_STREAM_CAPTURE_SEC = 900  # 15 min max par capture radio/TV

AUDIO_LANGUAGE_MATRIX: Dict[str, Dict[str, str]] = {
    "fr": {
        "label": "Français",
        "recommended_model": "small",
        "quality": "Très bonne",
        "warning": "",
    },
    "en": {
        "label": "Anglais",
        "recommended_model": "small",
        "quality": "Très bonne",
        "warning": "",
    },
    "ar": {
        "label": "Arabe (MSA)",
        "recommended_model": "small",
        "quality": "Correcte (journaux TV/radio)",
        "warning": "Correcte en arabe standard (JT/radio) ; qualité réduite sur dialectes rapides ou bruit de fond.",
    },
    "am": {
        "label": "Amharique",
        "recommended_model": "medium",
        "quality": "Moyenne",
        "warning": "[Transcription auto AM — à vérifier] Qualité moyenne sur CPU ; relecture humaine obligatoire (noms propres/lieux fragiles).",
    },
    "so": {
        "label": "Somali",
        "recommended_model": "medium",
        "quality": "Moyenne",
        "warning": "[Transcription auto SO — à vérifier] Qualité moyenne sur CPU ; relecture humaine obligatoire (noms propres/lieux fragiles).",
    },
}

UNSUPPORTED_AUDIO_LANGUAGES = {"aa", "aar", "afar"}

_WHISPER_LOCK = threading.Lock()
_TRANSCRIBE_SEM = threading.BoundedSemaphore(1)
_CACHED_MODEL_NAME: Optional[str] = None
_CACHED_WHISPER: Any = None


def validate_audio_language(lang: str) -> Dict[str, str]:
    """Valide le code langue demandé et rejette explicitement l'afar (`aa`) non pris en charge par Whisper."""
    code = (lang or "fr").strip().lower()
    if code in UNSUPPORTED_AUDIO_LANGUAGES:
        raise ValueError(
            "Langue non prise en charge : l'afar (aa) n'est pas supporté par Whisper. "
            "Langues prises en charge : fr, en, ar, am (moyen), so (moyen)."
        )
    if code not in AUDIO_LANGUAGE_MATRIX:
        raise ValueError(
            f"Code langue audio invalide : '{lang}'. Valeurs autorisées : {', '.join(AUDIO_LANGUAGE_MATRIX.keys())}."
        )
    return {"code": code, **AUDIO_LANGUAGE_MATRIX[code]}


def build_safe_ffmpeg_stream_args(stream_url: str, output_wav_path: str, duration_sec: int = 180) -> List[str]:
    """
    Construit la commande FFmpeg sécurisée Anti-SSRF :
    `-protocol_whitelist http,https,tcp,tls` interdit file://, concat:, crypto:, pipe:, etc.
    """
    bounded_sec = max(10, min(int(duration_sec or 180), MAX_STREAM_CAPTURE_SEC))
    return [
        "ffmpeg",
        "-y",
        "-nostdin",
        "-loglevel",
        "error",
        "-protocol_whitelist",
        "http,https,tcp,tls",
        "-t",
        str(bounded_sec),
        "-i",
        stream_url,
        "-vn",
        "-ac",
        "1",
        "-ar",
        "16000",
        output_wav_path,
    ]


def _is_faster_whisper_installed() -> bool:
    try:
        import faster_whisper  # noqa: F401
        return True
    except ImportError:
        return False


def get_audio_transcriber_status() -> Dict[str, Any]:
    settings = get_settings()
    fw_installed = _is_faster_whisper_installed()
    ffmpeg_ok = shutil.which("ffmpeg") is not None
    ytdlp_ok = shutil.which("yt-dlp") is not None
    http_url = (settings.audio_transcriber_url or "").strip()

    if http_url:
        mode = "http_service"
        ready = True
    elif fw_installed:
        mode = "embedded_cpu"
        ready = True
    else:
        mode = "not_installed"
        ready = False

    return {
        "enabled": settings.audio_transcriber_enabled or ready,
        "ready": ready,
        "mode": mode,
        "model": settings.audio_whisper_model,
        "max_upload_mb": settings.audio_max_upload_mb,
        "http_url": http_url,
        "faster_whisper_installed": fw_installed,
        "ffmpeg_installed": ffmpeg_ok,
        "ytdlp_installed": ytdlp_ok,
        "languages": AUDIO_LANGUAGE_MATRIX,
        "unsupported_languages": [
            {"code": "aa", "label": "Afar", "reason": "Non pris en charge par Whisper (rejet explicite)."}
        ],
    }


def _format_ts(seconds: float) -> str:
    total = max(0, int(seconds))
    mins, secs = divmod(total, 60)
    return f"[{mins:02d}:{secs:02d}]"


def _transcribe_file_embedded_sync(audio_path: str, language: str, model_name: str, cpu_threads: int) -> Tuple[str, float]:
    global _CACHED_MODEL_NAME, _CACHED_WHISPER

    from faster_whisper import WhisperModel

    with _WHISPER_LOCK:
        if _CACHED_WHISPER is None or _CACHED_MODEL_NAME != model_name:
            threads = max(1, min(int(cpu_threads or 4), os.cpu_count() or 4))
            logger.info(f"Chargement faster-whisper '{model_name}' int8 CPU ({threads} threads)...")
            _CACHED_WHISPER = WhisperModel(model_name, device="cpu", compute_type="int8", cpu_threads=threads)
            _CACHED_MODEL_NAME = model_name
        model = _CACHED_WHISPER

    with _TRANSCRIBE_SEM:
        segments, info = model.transcribe(
            audio_path,
            language=language,
            vad_filter=True,
            beam_size=3,
        )
        lines = []
        for seg in segments:
            txt = (seg.text or "").strip()
            if txt:
                lines.append(f"{_format_ts(seg.start)} {txt}")
        duration = float(getattr(info, "duration", 0.0) or 0.0)
        return "\n".join(lines), duration


async def _run_transcription_backend(audio_path: str, language: str) -> Tuple[str, float]:
    """Exécute la transcription via micro-service HTTP isolé OU moteur embarqué faster-whisper CPU."""
    settings = get_settings()
    http_url = (settings.audio_transcriber_url or "").strip()

    if http_url:
        endpoint = f"{http_url.rstrip('/')}/transcribe"
        with open(audio_path, "rb") as fh:
            raw = fh.read()
        files = {"file": (os.path.basename(audio_path), raw, "application/octet-stream")}
        data = {"language": language, "model": settings.audio_whisper_model}
        async with httpx.AsyncClient(timeout=600.0) as client:
            resp = await client.post(endpoint, files=files, data=data)
        if resp.status_code != 200:
            raise RuntimeError(f"Micro-service audio HTTP {resp.status_code}: {resp.text[:200]}")
        body = resp.json()
        return str(body.get("transcript") or ""), float(body.get("duration_sec") or 0.0)

    if not _is_faster_whisper_installed():
        raise RuntimeError(
            "Le module local `faster-whisper` n'est pas installé dans .venv "
            "(installez `pip install faster-whisper` sur la tour Windows ou configurez AUDIO_TRANSCRIBER_URL)."
        )

    return await asyncio.to_thread(
        _transcribe_file_embedded_sync,
        audio_path,
        language,
        settings.audio_whisper_model,
        settings.audio_cpu_threads,
    )


def _ingest_transcript_article_sync(
    *,
    title: str,
    transcript: str,
    language: str,
    quality_warning: str,
    source_name: str,
    category: str,
    source_url: str,
) -> int:
    """Crée une dépêche `engine='audio_transcript'` et l'enrichit (NER, Géoloc, Règles SDAT, FTS5)."""
    now = utc_now_iso()
    header_parts = [f"[Transcription audio Whisper CPU — Langue : {language.upper()}]"]
    if quality_warning:
        header_parts.append(quality_warning)
    full_text = "\n".join(header_parts) + "\n\n" + transcript.strip()
    summary = full_text[:360]
    guid_hash = hashlib.sha256(f"audio|{title}|{now}|{transcript[:120]}".encode("utf-8")).hexdigest()
    entities_json = detect_article_entities(title, full_text)
    geo_json = detect_article_geolocations(title, full_text)
    read_min = max(1, len(full_text.split()) // 180)

    with get_db_connection() as conn:
        cur = conn.execute(
            """
            INSERT INTO articles (
                guid_hash, title, url, source_name, published_at, summary, content_clean,
                reading_time_min, keyword_term, engine, translation_status,
                detected_entities_json, geo_mentions_json, created_at
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 'audio_transcript', ?, ?, ?, ?)
            """,
            (
                guid_hash,
                title.strip()[:280],
                source_url or "https://openveille.local/audio-transcript",
                source_name,
                now,
                summary,
                full_text,
                read_min,
                category or "Djibouti",
                "french_native" if language == "fr" else "none",
                entities_json,
                geo_json,
                now,
            ),
        )
        article_id = int(cur.lastrowid)
        try:
            from app.collector import apply_rules_to_article

            apply_rules_to_article(
                conn,
                article_id=article_id,
                title=title,
                summary=summary,
                content_clean=full_text,
                source_name=source_name,
            )
        except Exception as exc_rule:
            logger.debug(f"Application règles sur transcription audio #{article_id} ignorée: {exc_rule}")
        conn.commit()
    return article_id


async def process_audio_file_job(
    *,
    audio_path: str,
    title: str,
    language: str,
    source_mode: str = "upload",
    source_name: str = "Audio / Radio SDAT",
    category: str = "Djibouti",
    source_url: str = "",
) -> Dict[str, Any]:
    lang_info = validate_audio_language(language)
    code = lang_info["code"]
    warning = lang_info["warning"]

    with get_db_connection() as conn:
        job_id = int(
            conn.execute(
                """
                INSERT INTO audio_transcription_jobs (source_mode, title, language, quality_warning, status, created_at)
                VALUES (?, ?, ?, ?, 'processing', ?)
                """,
                (source_mode, title.strip()[:240], code, warning, utc_now_iso()),
            ).lastrowid
        )
        conn.commit()

    try:
        transcript, duration_sec = await _run_transcription_backend(audio_path, code)
        if not transcript.strip():
            raise RuntimeError("Aucune parole détectée dans l'enregistrement audio.")

        article_id = await asyncio.to_thread(
            _ingest_transcript_article_sync,
            title=title,
            transcript=transcript,
            language=code,
            quality_warning=warning,
            source_name=source_name,
            category=category,
            source_url=source_url,
        )

        with get_db_connection() as conn:
            conn.execute(
                """
                UPDATE audio_transcription_jobs
                SET status = 'completed', duration_sec = ?, transcript_text = ?,
                    article_id = ?, completed_at = ?
                WHERE id = ?
                """,
                (duration_sec, transcript, article_id, utc_now_iso(), job_id),
            )
            conn.commit()

        return {
            "job_id": job_id,
            "status": "completed",
            "article_id": article_id,
            "language": code,
            "quality_warning": warning,
            "duration_sec": round(duration_sec, 1),
            "transcript_preview": transcript[:400],
        }
    except Exception as exc:
        with get_db_connection() as conn:
            conn.execute(
                """
                UPDATE audio_transcription_jobs
                SET status = 'failed', error_msg = ?, completed_at = ?
                WHERE id = ?
                """,
                (str(exc)[:400], utc_now_iso(), job_id),
            )
            conn.commit()
        raise


async def transcribe_youtube_article_audio(article_id: int, language: str = "fr") -> Dict[str, Any]:
    """Mode 2 (Complément YouTube) : transcrit l'audio d'une dépêche YouTube sans sous-titres."""
    lang_info = validate_audio_language(language)
    code = lang_info["code"]
    warning = lang_info["warning"]

    with get_db_connection() as conn:
        art = conn.execute(
            "SELECT id, title, url, engine, summary, content_clean, source_name FROM articles WHERE id = ?",
            (article_id,),
        ).fetchone()
    if not art:
        raise LookupError("Article introuvable.")

    url = (art["url"] or "").strip()
    if art["engine"] != "youtube" and "youtube.com/watch" not in url and "youtu.be/" not in url:
        raise ValueError("Cette dépêche n'est pas une vidéo YouTube.")

    existing_body = (art["content_clean"] or art["summary"] or "")
    if "[Transcription vidéo YouTube" in existing_body:
        return {"already_captioned": True, "article_id": article_id, "message": "Sous-titres YouTube déjà présents."}

    await validate_external_url(url)
    if shutil.which("yt-dlp") is None:
        raise RuntimeError(
            "L'utilitaire `yt-dlp` n'est pas installé sur cette machine (installez `pip install yt-dlp` pour transcrire YouTube sans sous-titres)."
        )

    with tempfile.TemporaryDirectory(prefix="ov_yt_") as tmp:
        out_tpl = os.path.join(tmp, "audio.%(ext)s")
        cmd = [
            "yt-dlp",
            "-f",
            "bestaudio[filesize<40M]/worstaudio",
            "--no-playlist",
            "--max-filesize",
            "45M",
            "-o",
            out_tpl,
            url,
        ]
        proc = await asyncio.to_thread(
            subprocess.run, cmd, capture_output=True, text=True, timeout=120, check=False
        )
        if proc.returncode != 0:
            raise RuntimeError(f"Extraction audio YouTube échouée : {(proc.stderr or proc.stdout)[:240]}")

        files = [os.path.join(tmp, f) for f in os.listdir(tmp) if os.path.isfile(os.path.join(tmp, f))]
        if not files:
            raise RuntimeError("Aucun fichier audio extrait de la vidéo YouTube.")

        transcript, duration_sec = await _run_transcription_backend(files[0], code)

    prefix = f"[Transcription audio Whisper CPU ({code.upper()})]"
    if warning:
        prefix += f"\n{warning}"
    new_content = f"{prefix}\n\n{transcript}\n\n---\n{existing_body}".strip()

    with get_db_connection() as conn:
        ents = detect_article_entities(art["title"] or "", new_content)
        geos = detect_article_geolocations(art["title"] or "", new_content)
        conn.execute(
            """
            UPDATE articles
            SET content_clean = ?, detected_entities_json = ?, geo_mentions_json = ?
            WHERE id = ?
            """,
            (new_content, ents, geos, article_id),
        )
        conn.execute(
            """
            INSERT INTO audio_transcription_jobs (
                source_mode, title, language, quality_warning, status, duration_sec,
                transcript_text, article_id, created_at, completed_at
            )
            VALUES ('youtube', ?, ?, ?, 'completed', ?, ?, ?, ?, ?)
            """,
            (art["title"] or "Vidéo YouTube", code, warning, duration_sec, transcript, article_id, utc_now_iso(), utc_now_iso()),
        )
        conn.commit()

    return {
        "article_id": article_id,
        "status": "completed",
        "language": code,
        "quality_warning": warning,
        "duration_sec": round(duration_sec, 1),
    }


async def capture_and_transcribe_stream(stream_id: int) -> Dict[str, Any]:
    """Mode 3 : capture bornée d'un flux radio/TV configuré avec garde-fou Anti-SSRF FFmpeg strict."""
    with get_db_connection() as conn:
        row = conn.execute("SELECT * FROM audio_streams WHERE id = ?", (stream_id,)).fetchone()
    if not row:
        raise LookupError("Flux radio/TV introuvable.")

    stream = dict(row)
    await validate_external_url(stream["stream_url"])
    if shutil.which("ffmpeg") is None:
        raise RuntimeError("FFmpeg introuvable sur cette machine (requis pour capturer les flux radio/TV).")

    with tempfile.TemporaryDirectory(prefix="ov_stream_") as tmp:
        out_wav = os.path.join(tmp, "capture.wav")
        cmd = build_safe_ffmpeg_stream_args(stream["stream_url"], out_wav, int(stream.get("duration_sec") or 180))
        proc = await asyncio.to_thread(
            subprocess.run,
            cmd,
            capture_output=True,
            text=True,
            timeout=MAX_STREAM_CAPTURE_SEC + 30,
            check=False,
        )
        if proc.returncode != 0 or not os.path.isfile(out_wav):
            err = (proc.stderr or "Échec capture FFmpeg")[:240]
            with get_db_connection() as conn:
                conn.execute("UPDATE audio_streams SET last_error = ? WHERE id = ?", (err, stream_id))
                conn.commit()
            raise RuntimeError(err)

        res = await process_audio_file_job(
            audio_path=out_wav,
            title=f"[Radio/TV] {stream['name']}",
            language=stream.get("language") or "fr",
            source_mode="stream",
            source_name=stream["name"],
            category=stream.get("category") or "Djibouti",
            source_url=stream["stream_url"],
        )

    with get_db_connection() as conn:
        conn.execute(
            "UPDATE audio_streams SET last_captured_at = ?, last_error = NULL WHERE id = ?",
            (utc_now_iso(), stream_id),
        )
        conn.commit()
    return res


def list_audio_jobs_sync(limit: int = 30) -> List[Dict[str, Any]]:
    with get_db_connection() as conn:
        rows = conn.execute(
            """
            SELECT id, source_mode, title, language, quality_warning, status,
                   duration_sec, substr(transcript_text, 1, 240) AS transcript_preview,
                   article_id, error_msg, created_at, completed_at
            FROM audio_transcription_jobs
            ORDER BY id DESC
            LIMIT ?
            """,
            (limit,),
        ).fetchall()
    return [dict(r) for r in rows]


def list_audio_streams_sync() -> List[Dict[str, Any]]:
    with get_db_connection() as conn:
        rows = conn.execute("SELECT * FROM audio_streams ORDER BY name ASC").fetchall()
    return [dict(r) for r in rows]
