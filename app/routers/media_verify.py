"""
Routeur Autonome de Vérification Média & Labo Forensique OSINT — OpenVeille V8.2.
Complètement indépendant des dépêches : fonctionne sur n'importe quel lien externe (Facebook,
TikTok, YouTube, X, Instagram, Telegram, image web) ou fichier déposé (WhatsApp/MP4/JPG/PNG).
"""

from __future__ import annotations

import asyncio
import logging
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, File, Form, HTTPException, Query, Request, UploadFile
from fastapi.responses import FileResponse, HTMLResponse, Response
from pydantic import BaseModel, Field

from app.core.security import SSRFError, get_request_actor
from app.services.media_verifier import (
    analyze_media_file,
    analyze_media_url,
    archive_verification_wayback,
    attach_verification_to_case_sync,
    delete_verification_sync,
    get_verification_detail_sync,
    list_verifications_sync,
    render_custom_ela_png_sync,
    render_verification_report_html,
    resolve_verification_asset_sync,
    run_ocr_for_verification,
    run_reverse_search_for_verification,
    run_reverse_search_roi_for_verification,
    run_scan_top_keyframes_for_verification,
    run_weather_chrono_for_verification,
    seal_verification_evidence_sync,
    transcribe_verification_audio,
)

logger = logging.getLogger("openveille.media_verify_router")

router = APIRouter(prefix="/api", tags=["Vérification Média & Labo OSINT V8.2"])


class VerifyUrlPayload(BaseModel):
    url: str = Field(..., min_length=8, max_length=2048)
    auto_reverse_search: bool = True


class VerifyReversePayload(BaseModel):
    keyframe_index: int = Field(default=0, ge=0, le=20)


class VerifyRoiPayload(BaseModel):
    keyframe_index: int = Field(default=0, ge=0, le=20)
    x: float = Field(..., ge=0.0, le=0.98)
    y: float = Field(..., ge=0.0, le=0.98)
    w: float = Field(..., ge=0.03, le=1.0)
    h: float = Field(..., ge=0.03, le=1.0)
    label: str = Field(default="", max_length=60)


class VerifyOcrPayload(BaseModel):
    keyframe_index: int = Field(default=0, ge=0, le=20)
    all_keyframes: bool = False


class VerifyTranscribePayload(BaseModel):
    language: str = Field(default="fr", min_length=2, max_length=8)


class VerifyWeatherChronoPayload(BaseModel):
    city_query: str = Field(default="Djibouti", max_length=120)
    lat: Optional[float] = Field(default=None, ge=-90.0, le=90.0)
    lon: Optional[float] = Field(default=None, ge=-180.0, le=180.0)
    date: str = Field(..., min_length=10, max_length=10)
    hour_local: int = Field(default=12, ge=0, le=23)
    tz_offset_hours: int = Field(default=3, ge=-12, le=14)
    verify_id: Optional[int] = Field(default=None, ge=1)


class VerifyAttachCasePayload(BaseModel):
    case_id: int = Field(..., ge=1)
    note: str = Field(default="", max_length=800)


class VerifySealPayload(BaseModel):
    case_id: Optional[int] = Field(default=None, ge=1)
    note: str = Field(default="", max_length=800)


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


@router.post("/verify/weather-chrono")
async def api_verify_weather_chrono(payload: VerifyWeatherChronoPayload) -> Dict[str, Any]:
    try:
        return await run_weather_chrono_for_verification(
            city_query=payload.city_query,
            lat=payload.lat,
            lon=payload.lon,
            date_str=payload.date,
            hour_local=payload.hour_local,
            tz_offset_hours=payload.tz_offset_hours,
            verify_id=payload.verify_id,
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc))
    except Exception as exc:
        logger.warning(f"Erreur weather-chrono: {exc}")
        raise HTTPException(status_code=500, detail=f"Erreur météo historique : {exc}")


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


@router.post("/verify/{verify_id}/reverse-search-roi")
async def api_verify_reverse_search_roi(verify_id: int, payload: VerifyRoiPayload) -> Dict[str, Any]:
    try:
        return await run_reverse_search_roi_for_verification(
            verify_id,
            keyframe_index=payload.keyframe_index,
            x=payload.x,
            y=payload.y,
            w=payload.w,
            h=payload.h,
            label=payload.label,
        )
    except ValueError as exc:
        raise HTTPException(status_code=404 if "introuvable" in str(exc).lower() else 422, detail=str(exc))


@router.post("/verify/{verify_id}/scan-top-frames")
async def api_verify_scan_top_frames(verify_id: int) -> Dict[str, Any]:
    try:
        return await run_scan_top_keyframes_for_verification(verify_id)
    except ValueError as exc:
        raise HTTPException(status_code=404 if "introuvable" in str(exc).lower() else 422, detail=str(exc))


@router.get("/verify/{verify_id}/ela-custom")
async def api_verify_ela_custom(
    verify_id: int,
    quality: int = Query(default=90, ge=55, le=98),
    scale: int = Query(default=18, ge=4, le=45),
    keyframe_index: int = Query(default=0, ge=0, le=20),
) -> Response:
    try:
        png_bytes, stats = await asyncio.to_thread(render_custom_ela_png_sync, verify_id, quality, scale, keyframe_index)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    return Response(
        content=png_bytes,
        media_type="image/png",
        headers={
            "X-ELA-Anomaly-Score": str(stats.get("anomaly_score", 0)),
            "X-ELA-Ratio": str(stats.get("p98_median_ratio", 1.0)),
            "Cache-Control": "no-store",
        },
    )


@router.post("/verify/{verify_id}/ocr")
async def api_verify_ocr(verify_id: int, payload: VerifyOcrPayload) -> Dict[str, Any]:
    try:
        return await run_ocr_for_verification(verify_id, payload.keyframe_index, payload.all_keyframes)
    except ValueError as exc:
        raise HTTPException(status_code=404 if "introuvable" in str(exc).lower() else 422, detail=str(exc))


@router.post("/verify/{verify_id}/transcribe")
async def api_verify_transcribe(verify_id: int, payload: VerifyTranscribePayload) -> Dict[str, Any]:
    try:
        return await transcribe_verification_audio(verify_id, payload.language)
    except ValueError as exc:
        msg = str(exc)
        status = 400 if "afar" in msg.lower() or "invalide" in msg.lower() else (404 if "introuvable" in msg.lower() else 422)
        raise HTTPException(status_code=status, detail=msg)


@router.post("/verify/{verify_id}/attach-case")
async def api_verify_attach_case(verify_id: int, payload: VerifyAttachCasePayload, request: Request) -> Dict[str, Any]:
    actor = get_request_actor(request)
    try:
        return await asyncio.to_thread(
            attach_verification_to_case_sync,
            verify_id,
            payload.case_id,
            payload.note,
            actor["actor"],
            actor["role"],
        )
    except ValueError as exc:
        raise HTTPException(status_code=404 if "introuvable" in str(exc).lower() else 422, detail=str(exc))


@router.post("/verify/{verify_id}/seal-evidence", status_code=201)
async def api_verify_seal_evidence(verify_id: int, payload: VerifySealPayload, request: Request) -> Dict[str, Any]:
    actor = get_request_actor(request)
    try:
        return await asyncio.to_thread(
            seal_verification_evidence_sync,
            verify_id,
            payload.case_id,
            payload.note,
            actor["actor"],
            actor["role"],
        )
    except ValueError as exc:
        raise HTTPException(status_code=404 if "introuvable" in str(exc).lower() else 422, detail=str(exc))


@router.post("/verify/{verify_id}/archive-wayback")
async def api_verify_archive_wayback(verify_id: int, request: Request) -> Dict[str, Any]:
    actor = get_request_actor(request)
    try:
        return await archive_verification_wayback(verify_id, actor["actor"], actor["role"])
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
