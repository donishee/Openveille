"""Routeur IA Hybride Souveraine (Ollama / Gemini / OpenAI-compat) & Notifications / Diffusion Proactive."""

import asyncio
import json
from typing import Any, Dict, List

from fastapi import APIRouter, HTTPException, Query, Request

from app.bulletin_engine import get_starred_articles_for_bulletin
from app.core.config import get_settings
from app.core.security import SSRFError, require_chief_role, validate_external_url
from app.database import get_app_setting, get_db_connection, set_app_setting
from app.models.schemas import (
    AiDraftChiefNotePayload,
    AiSettingsUpdatePayload,
    DigestSettingsPayload,
    NotificationChannelCreate,
    NotificationChannelUpdate,
    TranslationSettingsUpdatePayload,
)
from app.routers.intelligence import _build_sitrep_sync
from app.services.ai_engine import (
    analyze_article_with_ai,
    draft_chief_note_with_ai,
    generate_sitrep_brief_with_ai,
    get_ai_status,
    update_ai_config,
)
from app.services.notifier import (
    broadcast_bulletin_digest,
    dispatch_channel,
    get_notification_logs,
    list_notification_channels,
)
from app.translator import get_translation_stats_sync, update_translation_config

router = APIRouter(prefix="/api", tags=["IA Hybride & Diffusion Proactive"])

DIGEST_SETTINGS_KEY = "digest_schedule"


# -------------------------------------------------------------
# MOTEUR IA HYBRIDE SOUVERAIN
# -------------------------------------------------------------

@router.get("/ai/status")
async def ai_status_route() -> Dict[str, Any]:
    return await get_ai_status()


@router.put("/ai/settings")
async def ai_update_settings_route(payload: AiSettingsUpdatePayload, request: Request) -> Dict[str, Any]:
    require_chief_role(request, "Modification des paramètres moteur IA")
    updated = await asyncio.to_thread(update_ai_config, payload.model_dump(exclude_none=True))
    status = await get_ai_status()
    return {"updated": True, "config": updated, "status": status}


@router.get("/translation/status")
async def translation_status_route() -> Dict[str, Any]:
    """État du moteur de traduction souverain local CPU (NLLB-200 / Ollama) et statistiques DB (T2.1)."""
    return await asyncio.to_thread(get_translation_stats_sync)


@router.put("/translation/settings")
async def translation_update_settings_route(
    payload: TranslationSettingsUpdatePayload,
    request: Request,
) -> Dict[str, Any]:
    """Met à jour la politique de traduction souveraine (réservé Chef de Service si PIN actif)."""
    require_chief_role(request, "Modification du moteur de traduction souverain")
    updated = await asyncio.to_thread(update_translation_config, payload.model_dump(exclude_none=True))
    status = await asyncio.to_thread(get_translation_stats_sync)
    return {"updated": True, "config": updated, "status": status}


@router.post("/ai/analyze-article/{article_id}")
async def ai_analyze_article_route(article_id: int) -> Dict[str, Any]:
    try:
        return await analyze_article_with_ai(article_id)
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    except RuntimeError as exc:
        raise HTTPException(status_code=503, detail=str(exc))
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"Échec analyse IA : {exc}")


@router.post("/ai/draft-chief-note")
async def ai_draft_chief_note_route(payload: AiDraftChiefNotePayload) -> Dict[str, Any]:
    articles = await asyncio.to_thread(get_starred_articles_for_bulletin, payload.period_filter, True)
    try:
        return await draft_chief_note_with_ai(articles, edition=payload.edition)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    except RuntimeError as exc:
        raise HTTPException(status_code=503, detail=str(exc))
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"Échec rédaction IA : {exc}")


@router.post("/ai/sitrep-brief")
async def ai_sitrep_brief_route(hours: int = Query(default=24, ge=1, le=168)) -> Dict[str, Any]:
    sitrep_data = await asyncio.to_thread(_build_sitrep_sync, hours)
    try:
        return await generate_sitrep_brief_with_ai(sitrep_data)
    except RuntimeError as exc:
        raise HTTPException(status_code=503, detail=str(exc))
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"Échec synthèse SITREP IA : {exc}")


# -------------------------------------------------------------
# CANAUX D'ALERTE & DIFFUSION PROACTIVE (TELEGRAM / SMTP / WEBHOOK)
# -------------------------------------------------------------

@router.get("/notifications/channels")
async def list_channels_route() -> List[Dict[str, Any]]:
    return await asyncio.to_thread(list_notification_channels)


@router.post("/notifications/channels", status_code=201)
async def create_channel_route(payload: NotificationChannelCreate) -> Dict[str, Any]:
    if payload.channel_type == "webhook":
        url = (payload.config.get("url") or payload.config.get("webhook_url") or "").strip()
        try:
            await validate_external_url(url)
        except SSRFError as exc:
            raise HTTPException(status_code=400, detail=f"URL Webhook refusée (Anti-SSRF) : {exc}")

    cfg_json = json.dumps(payload.config, ensure_ascii=False)
    with get_db_connection() as conn:
        cur = conn.cursor()
        cur.execute(
            """
            INSERT INTO notification_channels (
                name, channel_type, config_json, is_active, trigger_priority, trigger_digest, trigger_sitrep
            )
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (
                payload.name.strip(),
                payload.channel_type,
                cfg_json,
                1 if payload.is_active else 0,
                1 if payload.trigger_priority else 0,
                1 if payload.trigger_digest else 0,
                1 if payload.trigger_sitrep else 0,
            ),
        )
        cid = cur.lastrowid
        conn.commit()
    return {"id": cid, "name": payload.name.strip(), "channel_type": payload.channel_type}


@router.put("/notifications/channels/{channel_id}")
async def update_channel_route(channel_id: int, payload: NotificationChannelUpdate) -> Dict[str, Any]:
    with get_db_connection() as conn:
        row = conn.execute("SELECT * FROM notification_channels WHERE id = ?", (channel_id,)).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Canal introuvable.")
        cur_cfg = json.loads(row["config_json"] or "{}")

    updates = []
    params: List[Any] = []
    if payload.name is not None:
        updates.append("name = ?")
        params.append(payload.name.strip())
    if payload.is_active is not None:
        updates.append("is_active = ?")
        params.append(1 if payload.is_active else 0)
    if payload.trigger_priority is not None:
        updates.append("trigger_priority = ?")
        params.append(1 if payload.trigger_priority else 0)
    if payload.trigger_digest is not None:
        updates.append("trigger_digest = ?")
        params.append(1 if payload.trigger_digest else 0)
    if payload.trigger_sitrep is not None:
        updates.append("trigger_sitrep = ?")
        params.append(1 if payload.trigger_sitrep else 0)
    if payload.config is not None:
        merged = dict(cur_cfg)
        for k, v in payload.config.items():
            if isinstance(v, str) and "••••" in v:
                continue
            merged[k] = v
        if row["channel_type"] == "webhook":
            wurl = (merged.get("url") or merged.get("webhook_url") or "").strip()
            if wurl:
                try:
                    await validate_external_url(wurl)
                except SSRFError as exc:
                    raise HTTPException(status_code=400, detail=f"URL Webhook refusée (Anti-SSRF) : {exc}")
        updates.append("config_json = ?")
        params.append(json.dumps(merged, ensure_ascii=False))

    if updates:
        with get_db_connection() as conn:
            conn.execute(f"UPDATE notification_channels SET {', '.join(updates)} WHERE id = ?", [*params, channel_id])
            conn.commit()
    return {"id": channel_id, "updated": True}


@router.delete("/notifications/channels/{channel_id}")
async def delete_channel_route(channel_id: int) -> Dict[str, str]:
    with get_db_connection() as conn:
        cur = conn.cursor()
        cur.execute("DELETE FROM notification_channels WHERE id = ?", (channel_id,))
        if cur.rowcount == 0:
            raise HTTPException(status_code=404, detail="Canal introuvable.")
        conn.commit()
    return {"message": "Canal supprimé."}


@router.post("/notifications/channels/{channel_id}/test")
async def test_channel_route(channel_id: int) -> Dict[str, Any]:
    with get_db_connection() as conn:
        row = conn.execute("SELECT * FROM notification_channels WHERE id = ?", (channel_id,)).fetchone()
    if not row:
        raise HTTPException(status_code=404, detail="Canal introuvable.")

    ok, detail = await dispatch_channel(
        dict(row),
        subject="✅ Test de connexion OpenVeille V6 — Cellule SDAT",
        text_body="Ceci est un message de test confirmant le bon fonctionnement du canal OpenVeille V6.",
        html_body="✅ <b>Test OpenVeille V6 — Cellule SDAT</b>\nCe canal d'alerte est opérationnel.",
        webhook_payload={"event": "OPENVEILLE_TEST", "status": "ok", "channel": row["name"]},
    )
    return {"success": ok, "detail": detail}


@router.get("/notifications/logs")
async def notification_logs_route(limit: int = Query(default=40, ge=1, le=200)) -> List[Dict[str, Any]]:
    return await asyncio.to_thread(get_notification_logs, limit)


@router.get("/notifications/digest-settings")
async def get_digest_settings_route() -> Dict[str, Any]:
    settings = get_settings()
    default_cfg = {
        "enabled": settings.digest_enabled,
        "hour_eat": settings.digest_hour_eat,
        "edition": "Matinée",
        "period_filter": "24h",
        "include_docx": True,
    }
    saved = await asyncio.to_thread(get_app_setting, DIGEST_SETTINGS_KEY, default_cfg)
    return {**default_cfg, **(saved or {})}


@router.put("/notifications/digest-settings")
async def update_digest_settings_route(payload: DigestSettingsPayload) -> Dict[str, Any]:
    data = payload.model_dump()
    await asyncio.to_thread(set_app_setting, DIGEST_SETTINGS_KEY, data)
    return {"updated": True, **data}


@router.post("/notifications/digest/send")
async def send_digest_now_route(
    edition: str = Query(default="Matinée"),
    period: str = Query(default="24h"),
    include_docx: bool = Query(default=True),
) -> Dict[str, Any]:
    return await broadcast_bulletin_digest(edition=edition, period_filter=period, include_docx=include_docx)
