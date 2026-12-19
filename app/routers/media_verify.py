"""
Routeur Autonome de Vérification Média OSINT (Image & Vidéo Inversée) — OpenVeille V8.1.
Complètement indépendant des dépêches : fonctionne sur n'importe quel lien externe (Facebook,
TikTok, YouTube, X, Instagram, Telegram, image web) ou fichier déposé (WhatsApp/MP4/JPG/PNG).
"""

from __future__ import annotations

import asyncio
import logging
from typing import Any, Dict, List

from fastapi import APIRouter, File, Form, HTTPException, Query, Request, UploadFile
from fastapi.responses import FileResponse, HTMLResponse
from pydantic import BaseModel, Field

from app.core.security import SSRFError, get_request_actor
from app.services.media_verifier import (
    analyze_media_file,
    analyze_media_url,
    delete_verification_sync,
    get_verification_detail_sync,
    list_verifications_sync,
    render_verification_report_html,
    resolve_verification_asset_sync,
    run_reverse_search_for_verification,
)

logger = logging.getLogger("openveille.media_verify_router")

router = APIRouter(prefix="/api", tags=["Vérification Média OSINT V8.1"])


class VerifyUrlPayload(BaseModel):
    url: str = Field(..., min_length=8, max_length=2048)
    auto_reverse_search: bool = True


class VerifyReversePayload(BaseModel):
    keyframe_index: int = Field(default=0, ge=0, le=20)


@router.post("/verify/analyze-url", status_code=201)
async def api_verify_analyze_url(payload: VerifyUrlPayload, request: Request) -> Dict[str, Any]:
    actor = get_request_actor(request)
    try:
        return await analyze_media_url(
            url=payload.url,
            auto_reverse_search=payload.auto_reverse_search,
            actor=actor["actor"],
            role=actor["role"],
        )
    except SSRFError as exc:
        raise HTTPException(status_code=403, detail=str(exc))
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc))
    except Exception as exc:
        logger.warning(f"Erreur verify/analyze-url: {exc}")
        raise HTTPException(status_code=500, detail=f"Erreur lors de l'analyse : {exc}")


@router.post("/verify/analyze-file", status_code=201)
async def api_verify_analyze_file(
    request: Request,
    file: UploadFile = File(...),
    auto_reverse_search: bool = Form(default=True),
) -> Dict[str, Any]:
    actor = get_request_actor(request)
    max_upload = 150 * 1024 * 1024
    raw = await file.read(max_upload + 1)
    if len(raw) > max_upload:
        raise HTTPException(status_code=413, detail="Fichier trop volumineux (max 150 Mo).")
    if not raw:
        raise HTTPException(status_code=400, detail="Fichier vide.")
    try:
        return await analyze_media_file(
            raw_bytes=raw,
            filename=file.filename or "media",
            content_type=file.content_type or "",
            auto_reverse_search=auto_reverse_search,
            actor=actor["actor"],
            role=actor["role"],
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc))
    except Exception as exc:
        logger.warning(f"Erreur verify/analyze-file: {exc}")
        raise HTTPException(status_code=500, detail=f"Erreur lors de l'analyse : {exc}")


@router.get("/verify/history")
async def api_verify_history(limit: int = Query(default=40, ge=1, le=150)) -> List[Dict[str, Any]]:
    return await asyncio.to_thread(list_verifications_sync, limit)


@router.get("/verify/{verify_id}")
async def api_verify_detail(verify_id: int) -> Dict[str, Any]:
    detail = await asyncio.to_thread(get_verification_detail_sync, verify_id)
    if not detail:
        raise HTTPException(status_code=404, detail="Vérification introuvable.")
    return detail


@router.post("/verify/{verify_id}/reverse-search")
async def api_verify_reverse_search(verify_id: int, payload: VerifyReversePayload) -> Dict[str, Any]:
    try:
        return await run_reverse_search_for_verification(verify_id, payload.keyframe_index)
    except ValueError as exc:
        raise HTTPException(status_code=404 if "introuvable" in str(exc).lower() else 422, detail=str(exc))


@router.get("/verify/{verify_id}/asset/{filename}")
async def api_verify_asset(verify_id: int, filename: str) -> FileResponse:
    try:
        fpath, mime = await asyncio.to_thread(resolve_verification_asset_sync, verify_id, filename)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    return FileResponse(path=str(fpath), media_type=mime)


@router.get("/verify/{verify_id}/report")
async def api_verify_report(verify_id: int) -> HTMLResponse:
    try:
        doc = await asyncio.to_thread(render_verification_report_html, verify_id)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    return HTMLResponse(content=doc)


@router.delete("/verify/{verify_id}")
async def api_verify_delete(verify_id: int, request: Request) -> Dict[str, Any]:
    actor = get_request_actor(request)
    ok = await asyncio.to_thread(delete_verification_sync, verify_id, actor["actor"], actor["role"])
    if not ok:
        raise HTTPException(status_code=404, detail="Vérification introuvable.")
    return {"deleted": True, "id": verify_id}
