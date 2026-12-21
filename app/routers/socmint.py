"""
Routeur SOCMINT & Démasquage de Comptes Avatars — OpenVeille V9.3.
Expose : Chasseur 62 plateformes multi-signaux + mutations, Autopsie Avatar YuNet/FFT/SRM/C2PA,
Scanner Telegram paginé + graphe transferts, Profileur URL sociale, Analyseur de fil AR/SO/AM,
Stylométrie Würzburg Cosine Delta + Impostors, Chronobiologie 24h×7j + Monte-Carlo,
Campagnes coordonnées CIB/DISARM, Dorks SOCMINT, Historique SQLite, Chaîne Probante SHA-256
(`/bundle.json`, `/verify`, `/report`) & Rattachement Dossier SDAT.
"""

from __future__ import annotations

import asyncio
import logging
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, File, Form, HTTPException, Query, Request, UploadFile
from fastapi.responses import FileResponse, HTMLResponse, Response
from pydantic import BaseModel, Field

from app.core.security import (
    PayloadTooLargeError,
    SSRFError,
    get_request_actor,
    require_chief_role,
    safe_ssrf_detail,
)
from app.services.attribution_forensics import analyze_chronobiology_sync, analyze_stylometry_sync
from app.services.facebook_monitor import (
    acknowledge_all_facebook_events_sync,
    acknowledge_facebook_event_sync,
    add_and_poll_facebook_page,
    analyze_vaulted_facebook_media,
    delete_facebook_page_sync,
    list_facebook_events_sync,
    list_facebook_pages_sync,
    list_facebook_posts_sync,
    list_facebook_snapshots_sync,
    poll_all_facebook_pages,
    poll_facebook_page,
    update_facebook_page_sync,
    verify_facebook_page_deletions,
    verify_facebook_post_status,
)
from app.services.socmint_engine import (
    _save_socmint_investigation_sync,
    analyze_avatar_forensics,
    analyze_social_thread_sync,
    attach_socmint_to_case_sync,
    build_socmint_dorks,
    delete_socmint_investigation_sync,
    detach_socmint_from_case_sync,
    detect_internal_cib_campaigns_sync,
    get_socmint_bundle_bytes_sync,
    get_socmint_investigation_sync,
    list_socmint_investigations_sync,
    profile_social_url_socmint,
    render_socmint_report_html,
    resolve_socmint_asset_sync,
    run_username_hunt,
    scan_telegram_channel_socmint,
    verify_socmint_bundle_sync,
)

logger = logging.getLogger("openveille.socmint_router")

router = APIRouter(prefix="/api", tags=["SOCMINT & Anti-Avatar V9.3"])


class UsernameHuntPayload(BaseModel):
    username: str = Field(..., min_length=2, max_length=120)
    include_mutations: bool = False
    save_investigation: bool = True


class AvatarUrlPayload(BaseModel):
    avatar_url: str = Field(..., min_length=8, max_length=2048)
    target_handle: str = Field(default="Avatar suspect", max_length=160)


class TelegramScanPayload(BaseModel):
    channel: str = Field(..., min_length=2, max_length=160)
    claimed_tz_offset: int = Field(default=3, ge=-12, le=14)
    max_pages: int = Field(default=5, ge=1, le=10)


class SocialUrlPayload(BaseModel):
    url: str = Field(..., min_length=8, max_length=2048)


class ThreadAnalyzePayload(BaseModel):
    raw_text: str = Field(..., min_length=20, max_length=120000)
    platform: str = Field(default="facebook", max_length=40)
    input_tz_offset: int = Field(default=3, ge=-12, le=14)
    save_investigation: bool = True


class StylometryCandidate(BaseModel):
    name: str = Field(..., min_length=1, max_length=80)
    text: str = Field(..., min_length=30, max_length=60000)


class StylometryPayload(BaseModel):
    unknown_label: str = Field(default="Compte Avatar Anonyme", max_length=80)
    unknown_text: str = Field(..., min_length=30, max_length=60000)
    candidates: List[StylometryCandidate] = Field(..., min_length=1, max_length=8)
    save_investigation: bool = True


class ChronobiologyPayload(BaseModel):
    label_a: str = Field(default="Compte Avatar", max_length=80)
    timestamps_a: str = Field(..., min_length=10, max_length=120000)
    claimed_tz_offset: int = Field(default=3, ge=-12, le=14)
    input_tz_offset: int = Field(default=3, ge=-12, le=14)
    label_b: str = Field(default="Compte Suspect B", max_length=80)
    timestamps_b: Optional[str] = Field(default=None, max_length=120000)
    save_investigation: bool = True


class SocmintDorksPayload(BaseModel):
    query: str = Field(..., min_length=2, max_length=160)
    city: str = Field(default="Djibouti", max_length=80)
    date_from: str = Field(default="", max_length=16)
    date_to: str = Field(default="", max_length=16)


class SocmintAttachCasePayload(BaseModel):
    case_id: int = Field(..., ge=1)
    note: str = Field(default="", max_length=800)


class FacebookPageCreatePayload(BaseModel):
    page_input: str = Field(..., min_length=2, max_length=400)
    category: str = Field(default="Veille SOCMINT", max_length=60)
    rss_url: str = Field(default="", max_length=500)
    sync_to_desk: bool = True


class FacebookPagePatchPayload(BaseModel):
    is_active: Optional[bool] = None
    sync_to_desk: Optional[bool] = None
    rss_url: Optional[str] = Field(default=None, max_length=500)
    category: Optional[str] = Field(default=None, max_length=60)


@router.post("/socmint/username-hunt")
async def api_socmint_username_hunt(payload: UsernameHuntPayload, request: Request) -> Dict[str, Any]:
    actor = get_request_actor(request)
    try:
        return await run_username_hunt(
            payload.username,
            include_mutations=payload.include_mutations,
            save_investigation=payload.save_investigation,
            actor=actor["actor"],
            role=actor["role"],
        )
    except SSRFError as exc:
        raise HTTPException(status_code=403, detail=safe_ssrf_detail(exc))
    except PayloadTooLargeError as exc:
        raise HTTPException(status_code=413, detail=str(exc))
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc))
    except Exception as exc:
        logger.warning(f"Erreur username-hunt: {exc}")
        raise HTTPException(status_code=502, detail="Erreur réseau lors de la chasse de pseudo.")


@router.post("/socmint/avatar-analyze-url", status_code=201)
async def api_socmint_avatar_url(payload: AvatarUrlPayload, request: Request) -> Dict[str, Any]:
    actor = get_request_actor(request)
    try:
        return await analyze_avatar_forensics(
            avatar_url=payload.avatar_url,
            target_handle=payload.target_handle,
            actor=actor["actor"],
            role=actor["role"],
        )
    except SSRFError as exc:
        raise HTTPException(status_code=403, detail=safe_ssrf_detail(exc))
    except PayloadTooLargeError as exc:
        raise HTTPException(status_code=413, detail=str(exc))
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc))
    except Exception as exc:
        logger.warning(f"Erreur avatar-analyze-url: {exc}")
        raise HTTPException(status_code=502, detail="Impossible de récupérer ou analyser l'avatar distant.")


@router.post("/socmint/avatar-analyze-file", status_code=201)
async def api_socmint_avatar_file(
    request: Request,
    file: UploadFile = File(...),
    target_handle: str = Form(default="Avatar uploadé"),
) -> Dict[str, Any]:
    actor = get_request_actor(request)
    max_bytes = 15 * 1024 * 1024
    raw = await file.read(max_bytes + 1)
    if len(raw) > max_bytes:
        raise HTTPException(status_code=413, detail="Avatar trop volumineux (max 15 Mo).")
    if not raw:
        raise HTTPException(status_code=400, detail="Fichier vide.")
    try:
        return await analyze_avatar_forensics(
            raw_bytes=raw,
            target_handle=(target_handle or file.filename or "Avatar uploadé")[:160],
            actor=actor["actor"],
            role=actor["role"],
        )
    except PayloadTooLargeError as exc:
        raise HTTPException(status_code=413, detail=str(exc))
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc))
    except Exception as exc:
        logger.warning(f"Erreur avatar-analyze-file: {exc}")
        raise HTTPException(status_code=500, detail="Erreur interne lors de l'autopsie de l'avatar.")


@router.post("/socmint/telegram-scan")
async def api_socmint_telegram_scan(payload: TelegramScanPayload, request: Request) -> Dict[str, Any]:
    actor = get_request_actor(request)
    try:
        return await scan_telegram_channel_socmint(
            payload.channel,
            claimed_tz_offset=payload.claimed_tz_offset,
            max_pages=payload.max_pages,
            actor=actor["actor"],
            role=actor["role"],
        )
    except SSRFError as exc:
        raise HTTPException(status_code=403, detail=safe_ssrf_detail(exc))
    except PayloadTooLargeError as exc:
        raise HTTPException(status_code=413, detail=str(exc))
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc))
    except Exception as exc:
        logger.warning(f"Erreur telegram-scan: {exc}")
        raise HTTPException(status_code=502, detail="Impossible de joindre le canal public Telegram.")


@router.post("/socmint/profile-url")
async def api_socmint_profile_url(payload: SocialUrlPayload, request: Request) -> Dict[str, Any]:
    actor = get_request_actor(request)
    try:
        return await profile_social_url_socmint(payload.url, actor=actor["actor"], role=actor["role"])
    except SSRFError as exc:
        raise HTTPException(status_code=403, detail=safe_ssrf_detail(exc))
    except PayloadTooLargeError as exc:
        raise HTTPException(status_code=413, detail=str(exc))
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc))
    except Exception as exc:
        logger.warning(f"Erreur profile-url: {exc}")
        raise HTTPException(status_code=502, detail="Impossible de profiler cette URL sociale.")


@router.post("/socmint/thread-analyze")
async def api_socmint_thread_analyze(payload: ThreadAnalyzePayload, request: Request) -> Dict[str, Any]:
    actor = get_request_actor(request)
    try:
        return await asyncio.to_thread(
            analyze_social_thread_sync,
            payload.raw_text,
            payload.platform,
            input_tz_offset=payload.input_tz_offset,
            save_investigation=payload.save_investigation,
            actor=actor["actor"],
            role=actor["role"],
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc))


@router.post("/socmint/stylometry")
async def api_socmint_stylometry(payload: StylometryPayload, request: Request) -> Dict[str, Any]:
    actor = get_request_actor(request)
    try:
        res = await asyncio.to_thread(
            analyze_stylometry_sync,
            unknown_label=payload.unknown_label,
            unknown_text=payload.unknown_text,
            candidates=[c.model_dump() for c in payload.candidates],
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc))

    if payload.save_investigation:
        top = res["top_match"]
        inv = await asyncio.to_thread(
            _save_socmint_investigation_sync,
            target_handle=payload.unknown_label,
            target_kind="stylometry",
            risk_score=int(top["score_pct"]),
            summary=f"Meilleure correspondance : {top['candidate_name']} ({top['score_pct']}%) — {top['verdict']}",
            data=res,
            actor=actor["actor"],
            role=actor["role"],
        )
        res["investigation"] = inv
    return res


@router.post("/socmint/chronobiology")
async def api_socmint_chronobiology(payload: ChronobiologyPayload, request: Request) -> Dict[str, Any]:
    actor = get_request_actor(request)
    try:
        res = await asyncio.to_thread(
            analyze_chronobiology_sync,
            timestamps_a=payload.timestamps_a,
            label_a=payload.label_a,
            claimed_tz_offset=payload.claimed_tz_offset,
            input_tz_offset=payload.input_tz_offset,
            timestamps_b=payload.timestamps_b,
            label_b=payload.label_b,
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc))

    if payload.save_investigation:
        pa = res["profile_a"]
        score = max(int(pa["bot_score"]), 75 if pa["tz_mismatch_alert"] else 20)
        inv = await asyncio.to_thread(
            _save_socmint_investigation_sync,
            target_handle=payload.label_a,
            target_kind="chronobiology",
            risk_score=score,
            summary=pa["verdict"],
            data=res,
            actor=actor["actor"],
            role=actor["role"],
        )
        res["investigation"] = inv
    return res


@router.get("/socmint/cib-campaigns")
async def api_socmint_cib_campaigns(
    hours: int = Query(default=72, ge=6, le=720),
    window_minutes: int = Query(default=35, ge=5, le=180),
) -> Dict[str, Any]:
    return await asyncio.to_thread(detect_internal_cib_campaigns_sync, hours, window_minutes)


@router.post("/socmint/dorks")
async def api_socmint_dorks(payload: SocmintDorksPayload) -> Dict[str, Any]:
    try:
        return build_socmint_dorks(payload.query, payload.city, payload.date_from, payload.date_to)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc))


@router.get("/socmint/facebook-pages")
async def api_socmint_list_facebook_pages() -> List[Dict[str, Any]]:
    return await asyncio.to_thread(list_facebook_pages_sync)


@router.post("/socmint/facebook-pages", status_code=201)
async def api_socmint_add_facebook_page(payload: FacebookPageCreatePayload, request: Request) -> Dict[str, Any]:
    actor = get_request_actor(request)
    try:
        return await add_and_poll_facebook_page(
            payload.page_input,
            category=payload.category,
            rss_url=payload.rss_url,
            sync_to_desk=payload.sync_to_desk,
            actor=actor["actor"],
            role=actor["role"],
        )
    except SSRFError as exc:
        raise HTTPException(status_code=403, detail=safe_ssrf_detail(exc))
    except PayloadTooLargeError as exc:
        raise HTTPException(status_code=413, detail=str(exc))
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc))
    except Exception as exc:
        logger.warning(f"Erreur ajout page Facebook : {exc}")
        raise HTTPException(status_code=502, detail="Impossible de contacter cette page publique Facebook.")


@router.post("/socmint/facebook-pages/poll-all")
async def api_socmint_poll_all_facebook_pages() -> Dict[str, Any]:
    return await poll_all_facebook_pages()


@router.post("/socmint/facebook-pages/{page_id}/poll")
async def api_socmint_poll_facebook_page(page_id: int) -> Dict[str, Any]:
    try:
        return await poll_facebook_page(page_id)
    except SSRFError as exc:
        raise HTTPException(status_code=403, detail=safe_ssrf_detail(exc))
    except PayloadTooLargeError as exc:
        raise HTTPException(status_code=413, detail=str(exc))
    except ValueError as exc:
        raise HTTPException(status_code=404 if "introuvable" in str(exc).lower() else 422, detail=str(exc))
    except Exception as exc:
        logger.warning(f"Erreur poll page Facebook #{page_id} : {exc}")
        raise HTTPException(status_code=502, detail="Impossible d'actualiser cette page publique Facebook.")


@router.patch("/socmint/facebook-pages/{page_id}")
async def api_socmint_patch_facebook_page(page_id: int, payload: FacebookPagePatchPayload) -> Dict[str, Any]:
    updated = await asyncio.to_thread(
        update_facebook_page_sync,
        page_id,
        is_active=payload.is_active,
        sync_to_desk=payload.sync_to_desk,
        rss_url=payload.rss_url,
        category=payload.category,
    )
    if not updated:
        raise HTTPException(status_code=404, detail="Page Facebook introuvable.")
    return updated


@router.delete("/socmint/facebook-pages/{page_id}")
async def api_socmint_delete_facebook_page(page_id: int, request: Request) -> Dict[str, Any]:
    actor = require_chief_role(request, f"la suppression de la page Facebook suivie #{page_id}")
    ok = await asyncio.to_thread(delete_facebook_page_sync, page_id, actor["actor"], actor["role"])
    if not ok:
        raise HTTPException(status_code=404, detail="Page Facebook introuvable.")
    return {"deleted": True, "id": page_id}


@router.get("/socmint/facebook-posts")
async def api_socmint_list_facebook_posts(
    page_id: Optional[int] = Query(default=None, ge=1),
    q: Optional[str] = Query(default=None, max_length=120),
    deleted_only: bool = Query(default=False),
    edited_only: bool = Query(default=False),
    limit: int = Query(default=80, ge=1, le=200),
) -> Dict[str, Any]:
    return await asyncio.to_thread(
        list_facebook_posts_sync,
        page_id=page_id,
        q=q,
        deleted_only=deleted_only,
        edited_only=edited_only,
        limit=limit,
    )


@router.post("/socmint/facebook-posts/{post_id}/check-status")
async def api_socmint_check_facebook_post_status(post_id: int) -> Dict[str, Any]:
    try:
        return await verify_facebook_post_status(post_id)
    except SSRFError as exc:
        raise HTTPException(status_code=403, detail=safe_ssrf_detail(exc))
    except ValueError as exc:
        raise HTTPException(status_code=404 if "introuvable" in str(exc).lower() else 422, detail=str(exc))


@router.post("/socmint/facebook-pages/{page_id}/check-deletions")
async def api_socmint_check_facebook_page_deletions(
    page_id: int,
    limit: int = Query(default=5, ge=1, le=10),
) -> Dict[str, Any]:
    try:
        return await verify_facebook_page_deletions(page_id, limit=limit)
    except SSRFError as exc:
        raise HTTPException(status_code=403, detail=safe_ssrf_detail(exc))
    except ValueError as exc:
        raise HTTPException(status_code=404 if "introuvable" in str(exc).lower() else 422, detail=str(exc))


@router.get("/socmint/facebook-pages/{page_id}/snapshots")
async def api_socmint_list_facebook_snapshots(
    page_id: int,
    limit: int = Query(default=40, ge=1, le=200),
) -> List[Dict[str, Any]]:
    return await asyncio.to_thread(list_facebook_snapshots_sync, page_id, limit=limit)


@router.get("/socmint/facebook-events")
async def api_socmint_list_facebook_events(
    page_id: Optional[int] = Query(default=None, ge=1),
    event_type: Optional[str] = Query(default=None, max_length=40),
    unacknowledged_only: bool = Query(default=False),
    limit: int = Query(default=60, ge=1, le=200),
) -> Dict[str, Any]:
    return await asyncio.to_thread(
        list_facebook_events_sync,
        page_id=page_id,
        event_type=event_type,
        unacknowledged_only=unacknowledged_only,
        limit=limit,
    )


@router.post("/socmint/facebook-events/ack-all")
async def api_socmint_ack_all_facebook_events(
    page_id: Optional[int] = Query(default=None, ge=1),
) -> Dict[str, Any]:
    count = await asyncio.to_thread(acknowledge_all_facebook_events_sync, page_id)
    return {"acknowledged": count}


@router.post("/socmint/facebook-events/{event_id}/ack")
async def api_socmint_ack_facebook_event(event_id: int) -> Dict[str, Any]:
    updated = await asyncio.to_thread(acknowledge_facebook_event_sync, event_id)
    if not updated:
        raise HTTPException(status_code=404, detail="Événement Identity Drift introuvable.")
    return updated


@router.post("/socmint/facebook-media/{sha256}/analyze-avatar")
async def api_socmint_analyze_vaulted_facebook_media(
    sha256: str,
    request: Request,
    label: str = Query(default="Avatar Facebook sanctuarisé", max_length=120),
) -> Dict[str, Any]:
    actor = get_request_actor(request)
    try:
        return await analyze_vaulted_facebook_media(
            sha256,
            label=label,
            actor=actor["actor"],
            role=actor["role"],
        )
    except ValueError as exc:
        raise HTTPException(status_code=404 if "introuvable" in str(exc).lower() else 422, detail=str(exc))


@router.get("/socmint/history")
async def api_socmint_history(limit: int = Query(default=40, ge=1, le=150)) -> List[Dict[str, Any]]:
    return await asyncio.to_thread(list_socmint_investigations_sync, limit)


@router.get("/socmint/{inv_id}")
async def api_socmint_detail(inv_id: int) -> Dict[str, Any]:
    inv = await asyncio.to_thread(get_socmint_investigation_sync, inv_id)
    if not inv:
        raise HTTPException(status_code=404, detail="Enquête SOCMINT introuvable.")
    return inv


@router.get("/socmint/{inv_id}/asset/{filename}")
async def api_socmint_asset(inv_id: int, filename: str) -> FileResponse:
    try:
        fpath, mime = await asyncio.to_thread(resolve_socmint_asset_sync, inv_id, filename)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    return FileResponse(path=str(fpath), media_type=mime)


@router.get("/socmint/{inv_id}/bundle.json")
async def api_socmint_bundle(inv_id: int) -> Response:
    try:
        raw, fname, sha = await asyncio.to_thread(get_socmint_bundle_bytes_sync, inv_id)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    return Response(
        content=raw,
        media_type="application/json; charset=utf-8",
        headers={
            "Content-Disposition": f'attachment; filename="{fname}"',
            "X-OpenVeille-SHA256": sha,
        },
    )


@router.get("/socmint/{inv_id}/verify")
async def api_socmint_verify(inv_id: int) -> Dict[str, Any]:
    try:
        return await asyncio.to_thread(verify_socmint_bundle_sync, inv_id)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc))


@router.post("/socmint/{inv_id}/attach-case")
async def api_socmint_attach_case(inv_id: int, payload: SocmintAttachCasePayload, request: Request) -> Dict[str, Any]:
    actor = get_request_actor(request)
    try:
        return await asyncio.to_thread(
            attach_socmint_to_case_sync,
            inv_id,
            payload.case_id,
            payload.note,
            actor["actor"],
            actor["role"],
        )
    except ValueError as exc:
        raise HTTPException(status_code=404 if "introuvable" in str(exc).lower() else 422, detail=str(exc))


@router.delete("/socmint/{inv_id}/attach-case")
async def api_socmint_detach_case(inv_id: int, request: Request) -> Dict[str, Any]:
    actor = get_request_actor(request)
    try:
        return await asyncio.to_thread(detach_socmint_from_case_sync, inv_id, actor["actor"], actor["role"])
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc))


@router.get("/socmint/{inv_id}/report")
async def api_socmint_report(inv_id: int) -> HTMLResponse:
    try:
        doc = await asyncio.to_thread(render_socmint_report_html, inv_id)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    return HTMLResponse(content=doc)


@router.delete("/socmint/{inv_id}")
async def api_socmint_delete(inv_id: int, request: Request) -> Dict[str, Any]:
    actor = require_chief_role(request, f"la suppression de l'enquête SOCMINT #{inv_id}")
    ok = await asyncio.to_thread(delete_socmint_investigation_sync, inv_id, actor["actor"], actor["role"])
    if not ok:
        raise HTTPException(status_code=404, detail="Enquête SOCMINT introuvable.")
    return {"deleted": True, "id": inv_id}
