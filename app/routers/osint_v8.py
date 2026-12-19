"""
Routeur Suite OSINT XXL & Capture Vidéo Probatoire — OpenVeille V8.0 :
- Capture Vidéo HD (Facebook, TikTok, YouTube, X, Instagram, Telegram...) : /api/videos/*
- Enrichisseur IOC 1-clic, Feeds Ransomware.live/URLhaus & Corrélation multi-dossiers : /api/cyber/enrich, /api/cyber/threat-feeds*, /api/cyber/correlation
- Criblage Sanctions ONU 100 % Offline & Atelier Pivot / Google Dorks SDAT : /api/sanctions*, /api/osint/pivot
- Chronolocalisation solaire mathématique (ombres) : /api/cyber/forensics/solar
"""

from __future__ import annotations

import asyncio
import logging
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, HTTPException, Query, Request
from fastapi.responses import FileResponse, HTMLResponse
from pydantic import BaseModel, Field

from app.core.security import SSRFError, get_request_actor
from app.services.cti_enrichment import (
    build_unified_correlation_sync,
    enrich_indicator,
    list_threat_feeds_sync,
    sync_threat_feeds,
)
from app.services.forensics_meta import compute_solar_chronolocation
from app.services.sanctions_osint import (
    build_osint_pivot_pack,
    screen_sdat_entities_sync,
    search_sanctions_sync,
    sync_un_sanctions_list,
)
from app.services.video_archiver import (
    delete_video_archive_sync,
    get_video_archiver_status,
    list_video_archives_sync,
    probe_video_url,
    render_video_certificate_html,
    resolve_video_file_sync,
    start_video_archive,
    verify_video_archive_sync,
)

logger = logging.getLogger("openveille.osint_v8")

router = APIRouter(prefix="/api", tags=["Suite OSINT XXL & Vidéo V8.0"])


# -------------------------------------------------------------
# SCHÉMAS PYDANTIC
# -------------------------------------------------------------

class VideoProbePayload(BaseModel):
    url: str = Field(..., min_length=8, max_length=2048)


class VideoDownloadPayload(BaseModel):
    url: str = Field(..., min_length=8, max_length=2048)
    quality_mode: str = Field(default="best_mp4", pattern="^(best_mp4|best_raw|1080p|720p|audio_mp3)$")
    case_id: Optional[int] = None


class EnrichIndicatorPayload(BaseModel):
    ioc_type: str = Field(default="auto", max_length=30)
    value: str = Field(..., min_length=2, max_length=512)
    force: bool = False


class OsintPivotPayload(BaseModel):
    query: str = Field(..., min_length=2, max_length=240)
    kind: str = Field(default="auto", max_length=30)
    check_wayback: bool = True


class SolarChronoPayload(BaseModel):
    lat: float = Field(..., ge=-90.0, le=90.0)
    lon: float = Field(..., ge=-180.0, le=180.0)
    datetime_iso: str = Field(..., min_length=10, max_length=40)


# =============================================================
# 1. CAPTURE & ARCHIVAGE VIDÉO HD PROBATOIRE (yt-dlp + ffmpeg)
# =============================================================

@router.get("/videos/status")
async def api_videos_status() -> Dict[str, Any]:
    return await asyncio.to_thread(get_video_archiver_status)


@router.post("/videos/probe")
async def api_probe_video(payload: VideoProbePayload) -> Dict[str, Any]:
    try:
        return await probe_video_url(payload.url)
    except SSRFError as exc:
        raise HTTPException(status_code=403, detail=str(exc))
    except Exception as exc:
        raise HTTPException(status_code=422, detail=f"Impossible d'analyser cette URL vidéo : {exc}")


@router.post("/videos/download", status_code=202)
async def api_start_video_download(payload: VideoDownloadPayload, request: Request) -> Dict[str, Any]:
    actor = get_request_actor(request)
    try:
        return await start_video_archive(
            url=payload.url,
            quality_mode=payload.quality_mode,
            case_id=payload.case_id,
            actor=actor["actor"],
            role=actor["role"],
        )
    except SSRFError as exc:
        raise HTTPException(status_code=403, detail=str(exc))
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc))


@router.get("/videos")
async def api_list_videos(
    case_id: Optional[int] = Query(default=None),
    limit: int = Query(default=80, ge=1, le=300),
) -> List[Dict[str, Any]]:
    return await asyncio.to_thread(list_video_archives_sync, case_id, limit)


@router.get("/videos/{archive_id}/stream")
async def api_stream_video(archive_id: int) -> FileResponse:
    try:
        fpath, _dl_name, mime = await asyncio.to_thread(resolve_video_file_sync, archive_id)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    return FileResponse(path=str(fpath), media_type=mime)


@router.get("/videos/{archive_id}/download")
async def api_download_video(archive_id: int) -> FileResponse:
    try:
        fpath, dl_name, mime = await asyncio.to_thread(resolve_video_file_sync, archive_id)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    return FileResponse(path=str(fpath), media_type=mime, filename=dl_name)


@router.post("/videos/{archive_id}/verify")
async def api_verify_video(archive_id: int) -> Dict[str, Any]:
    try:
        return await asyncio.to_thread(verify_video_archive_sync, archive_id)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc))


@router.get("/videos/{archive_id}/certificate")
async def api_video_certificate(archive_id: int) -> HTMLResponse:
    try:
        html_doc = await asyncio.to_thread(render_video_certificate_html, archive_id)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    return HTMLResponse(content=html_doc)


@router.delete("/videos/{archive_id}")
async def api_delete_video(archive_id: int, request: Request) -> Dict[str, Any]:
    actor = get_request_actor(request)
    ok = await asyncio.to_thread(delete_video_archive_sync, archive_id, actor["actor"], actor["role"])
    if not ok:
        raise HTTPException(status_code=404, detail="Archive vidéo introuvable.")
    return {"deleted": True, "id": archive_id}


# =============================================================
# 2. ENRICHISSEUR IOC 1-CLIC, THREAT FEEDS & CORRÉLATION
# =============================================================

@router.post("/cyber/enrich")
async def api_enrich_indicator(payload: EnrichIndicatorPayload) -> Dict[str, Any]:
    try:
        return await enrich_indicator(payload.ioc_type, payload.value, force=payload.force)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    except SSRFError as exc:
        raise HTTPException(status_code=403, detail=str(exc))


@router.get("/cyber/threat-feeds")
async def api_list_threat_feeds(
    feed_source: Optional[str] = Query(default=None),
    regional_only: bool = Query(default=False),
    limit: int = Query(default=100, ge=1, le=300),
) -> Dict[str, Any]:
    return await asyncio.to_thread(list_threat_feeds_sync, feed_source, regional_only, limit)


@router.post("/cyber/threat-feeds/sync")
async def api_sync_threat_feeds() -> Dict[str, Any]:
    return await sync_threat_feeds()


@router.get("/cyber/correlation")
async def api_cyber_correlation(limit: int = Query(default=40, ge=5, le=200)) -> Dict[str, Any]:
    return await asyncio.to_thread(build_unified_correlation_sync, limit)


# =============================================================
# 3. SANCTIONS ONU 100 % OFFLINE & ATELIER PIVOT / DORKS SDAT
# =============================================================

@router.get("/sanctions")
async def api_search_sanctions(
    q: str = Query(default=""),
    program: Optional[str] = Query(default=None),
    limit: int = Query(default=50, ge=1, le=200),
) -> Dict[str, Any]:
    return await asyncio.to_thread(search_sanctions_sync, q, program, limit)


@router.post("/sanctions/sync")
async def api_sync_sanctions() -> Dict[str, Any]:
    try:
        return await sync_un_sanctions_list()
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"Synchronisation liste ONU impossible : {exc}")


@router.get("/sanctions/screen-entities")
async def api_screen_sdat_entities() -> Dict[str, Any]:
    matches = await asyncio.to_thread(screen_sdat_entities_sync)
    return {"matches": matches, "count": len(matches)}


@router.post("/osint/pivot")
async def api_osint_pivot(payload: OsintPivotPayload) -> Dict[str, Any]:
    try:
        return await build_osint_pivot_pack(payload.query, payload.kind, payload.check_wayback)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


# =============================================================
# 4. CHRONOLOCALISATION SOLAIRE 100 % OFFLINE
# =============================================================

@router.post("/cyber/forensics/solar")
async def api_solar_chronolocation(payload: SolarChronoPayload) -> Dict[str, Any]:
    try:
        return await asyncio.to_thread(compute_solar_chronolocation, payload.lat, payload.lon, payload.datetime_iso)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
