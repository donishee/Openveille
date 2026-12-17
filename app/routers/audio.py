"""
Routeur Transcription Radio / TV / Audio locale sur CPU (T4.2 — OpenVeille V6.4).
- Upload multipart streamé par blocs de 1 Mo avec plafond strict AUDIO_MAX_UPLOAD_MB (HTTP 413)
- Rejet explicite de l'afar (`aa`) en HTTP 400
- Création/suppression/capture de flux radio/TV réservées au Chef de Service (`require_chief_role`) + Anti-SSRF
- Bouton YouTube sans sous-titres (`POST /api/articles/{article_id}/transcribe-youtube`)
"""

from __future__ import annotations

import asyncio
import os
import sqlite3
import tempfile
from pathlib import Path
from typing import Any, Dict, List

from fastapi import APIRouter, File, Form, HTTPException, Query, Request, UploadFile

from app.core.config import get_settings
from app.core.security import SSRFError, require_chief_role, validate_external_url
from app.database import get_db_connection
from app.models.schemas import AudioStreamCreatePayload
from app.services.audio_service import (
    ALLOWED_AUDIO_EXTENSIONS,
    capture_and_transcribe_stream,
    get_audio_transcriber_status,
    list_audio_jobs_sync,
    list_audio_streams_sync,
    process_audio_file_job,
    transcribe_youtube_article_audio,
    validate_audio_language,
)

router = APIRouter(prefix="/api", tags=["Transcription Audio / Radio / TV (Whisper CPU)"])


@router.get("/audio/status")
async def audio_status_route() -> Dict[str, Any]:
    return await asyncio.to_thread(get_audio_transcriber_status)


@router.post("/audio/upload")
async def upload_audio_for_transcription(
    file: UploadFile = File(...),
    title: str = Form(default=""),
    language: str = Form(default="fr"),
    category: str = Form(default="Djibouti"),
) -> Dict[str, Any]:
    """Transcrit un extrait audio/vidéo envoyé en streaming borné (<= 50 Mo, jamais chargé en entier en RAM)."""
    try:
        validate_audio_language(language)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))

    orig_name = os.path.basename(file.filename or "audio.mp3")
    ext = Path(orig_name).suffix.lower()
    if ext not in ALLOWED_AUDIO_EXTENSIONS:
        raise HTTPException(
            status_code=400,
            detail=f"Extension audio non autorisée ({ext or 'aucune'}). Autorisées : {', '.join(sorted(ALLOWED_AUDIO_EXTENSIONS))}",
        )

    settings = get_settings()
    max_bytes = int(settings.audio_max_upload_mb) * 1024 * 1024
    chunk_size = 1024 * 1024  # 1 Mo par bloc

    tmp_path = ""
    try:
        fd, tmp_path = tempfile.mkstemp(prefix="ov_upload_", suffix=ext)
        total = 0
        with os.fdopen(fd, "wb") as out_fh:
            while True:
                chunk = await file.read(chunk_size)
                if not chunk:
                    break
                total += len(chunk)
                if total > max_bytes:
                    raise HTTPException(
                        status_code=413,
                        detail=f"Fichier audio trop volumineux (> {settings.audio_max_upload_mb} Mo).",
                    )
                out_fh.write(chunk)

        if total < 256:
            raise HTTPException(status_code=400, detail="Fichier audio vide ou trop court.")

        final_title = title.strip() or f"Audio SDAT — {Path(orig_name).stem}"
        return await process_audio_file_job(
            audio_path=tmp_path,
            title=final_title,
            language=language,
            source_mode="upload",
            source_name="Audio / Radio SDAT",
            category=category.strip() or "Djibouti",
        )
    except HTTPException:
        raise
    except RuntimeError as exc:
        raise HTTPException(status_code=503, detail=str(exc))
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Erreur transcription audio : {exc}")
    finally:
        await file.close()
        if tmp_path and os.path.isfile(tmp_path):
            try:
                os.remove(tmp_path)
            except OSError:
                pass


@router.get("/audio/jobs")
async def list_audio_jobs_route(limit: int = Query(default=30, ge=1, le=100)) -> List[Dict[str, Any]]:
    return await asyncio.to_thread(list_audio_jobs_sync, limit)


@router.get("/audio/streams")
async def list_audio_streams_route() -> List[Dict[str, Any]]:
    return await asyncio.to_thread(list_audio_streams_sync)


@router.post("/audio/streams", status_code=201)
async def create_audio_stream_route(payload: AudioStreamCreatePayload, request: Request) -> Dict[str, Any]:
    require_chief_role(request, f"Ajout flux radio/TV '{payload.name}'")
    try:
        validate_audio_language(payload.language)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    try:
        clean_url = await validate_external_url(payload.stream_url)
    except SSRFError as exc:
        raise HTTPException(status_code=400, detail=f"URL de flux refusée (Anti-SSRF) : {exc}")

    def _ins() -> int:
        with get_db_connection() as conn:
            cur = conn.execute(
                """
                INSERT INTO audio_streams (name, stream_url, language, category, duration_sec, is_active)
                VALUES (?, ?, ?, ?, ?, 1)
                """,
                (payload.name.strip(), clean_url, payload.language.lower(), payload.category.strip(), payload.duration_sec),
            )
            conn.commit()
            return int(cur.lastrowid)

    try:
        sid = await asyncio.to_thread(_ins)
    except sqlite3.IntegrityError:
        raise HTTPException(status_code=409, detail="Un flux radio/TV portant ce nom existe déjà.")
    return {"id": sid, "name": payload.name.strip(), "stream_url": clean_url, "language": payload.language.lower()}


@router.delete("/audio/streams/{stream_id}")
async def delete_audio_stream_route(stream_id: int, request: Request) -> Dict[str, str]:
    require_chief_role(request, f"Suppression flux radio/TV #{stream_id}")

    def _del() -> bool:
        with get_db_connection() as conn:
            cur = conn.execute("DELETE FROM audio_streams WHERE id = ?", (stream_id,))
            conn.commit()
            return cur.rowcount > 0

    if not await asyncio.to_thread(_del):
        raise HTTPException(status_code=404, detail="Flux radio/TV introuvable.")
    return {"message": "Flux radio/TV supprimé."}


@router.post("/audio/streams/{stream_id}/capture")
async def capture_audio_stream_route(stream_id: int, request: Request) -> Dict[str, Any]:
    require_chief_role(request, f"Capture radio/TV flux #{stream_id}")
    try:
        return await capture_and_transcribe_stream(stream_id)
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    except SSRFError as exc:
        raise HTTPException(status_code=400, detail=f"Flux bloqué (Anti-SSRF) : {exc}")
    except RuntimeError as exc:
        raise HTTPException(status_code=503, detail=str(exc))


@router.post("/articles/{article_id}/transcribe-youtube")
async def transcribe_youtube_article_route(
    article_id: int,
    language: str = Query(default="fr"),
) -> Dict[str, Any]:
    try:
        return await transcribe_youtube_article_audio(article_id, language=language)
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    except SSRFError as exc:
        raise HTTPException(status_code=400, detail=f"URL refusée (Anti-SSRF) : {exc}")
    except RuntimeError as exc:
        raise HTTPException(status_code=503, detail=str(exc))
