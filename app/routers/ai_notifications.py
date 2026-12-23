"""Routeur IA Hybride Souveraine (Ollama / Gemini / OpenAI-compat) & Notifications / Diffusion Proactive."""

import asyncio
import json
import logging
import re
from typing import Any, Dict, List, Literal

import httpx
from fastapi import APIRouter, Body, Depends, HTTPException, Query, Request
from pydantic import ValidationError

from app.bulletin_engine import get_starred_articles_for_bulletin
from app.core.config import get_settings
from app.core.security import (
    SSRFError,
    get_request_actor,
    require_chief_role,
    validate_external_url,
)
from app.database import get_app_setting, get_db_connection, set_app_setting
from app.models.schemas import (
    AiArticleContextPayload,
    AiArticleContextResponse,
    AiClusterComparePayload,
    AiClusterCompareResponse,
    AiDraftChiefNotePayload,
    AiModuleCacheLookupResponse,
    AiSemanticGraphPayload,
    AiSemanticGraphResponse,
    AiSettingsUpdatePayload,
    AiSitrepNarrativesPayload,
    AiSitrepNarrativesResponse,
    AiTop10DecidePayload,
    AiTop10DecideResponse,
    AiTop10SuggestPayload,
    AiTop10SuggestResponse,
    DigestSettingsPayload,
    NotificationChannelCreate,
    NotificationChannelUpdate,
    TranslationSettingsUpdatePayload,
)
from app.routers.intelligence import _build_sitrep_sync
from app.services.ai_analysis_modules import (
    analyze_article_context_links,
    analyze_sitrep_narratives,
    compare_cluster_sources,
    decide_top10_suggestion,
    extract_semantic_entity_graph,
    get_cached_module_result,
    suggest_bulletin_top10,
)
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

logger = logging.getLogger("openveille.ai_notifications")

router = APIRouter(prefix="/api", tags=["IA Hybride & Diffusion Proactive"])

DIGEST_SETTINGS_KEY = "digest_schedule"
_SECRET_RE = re.compile(
    r"(Bearer\s+\S+|AIza[0-9A-Za-z_\-]{10,}|sk-[0-9A-Za-z_\-]{8,}|(?:api_?key|token|secret)=[^\s&]+)",
    re.IGNORECASE,
)


def _sanitize_error_text(exc: Exception) -> str:
    return _SECRET_RE.sub("[MASQUÉ]", str(exc or "").strip())


def _raise_ai_module_http_error(exc: Exception, context: str) -> None:
    """Convertit proprement les exceptions des modules IA en codes HTTP explicites en français."""
    if isinstance(exc, HTTPException):
        raise exc
    if isinstance(exc, LookupError):
        raise HTTPException(status_code=404, detail=str(exc) or f"Ressource introuvable ({context}).")
    if isinstance(exc, PermissionError):
        raise HTTPException(status_code=403, detail=str(exc) or f"Action non autorisée ({context}).")
    if isinstance(exc, (ValidationError, json.JSONDecodeError)):
        logger.warning("Réponse IA structurée invalide (%s) : %s", context, type(exc).__name__)
        raise HTTPException(
            status_code=502,
            detail=f"Réponse IA invalide ou mal structurée ({context}). Réessayez.",
        )
    if isinstance(exc, ValueError):
        raise HTTPException(status_code=400, detail=str(exc) or f"Paramètres invalides ({context}).")
    if isinstance(exc, RuntimeError):
        raise HTTPException(status_code=503, detail=str(exc) or f"Moteur IA indisponible ({context}).")
    if isinstance(exc, httpx.TimeoutException):
        logger.warning("Délai dépassé vers fournisseur IA (%s) : %s", context, type(exc).__name__)
        raise HTTPException(
            status_code=503,
            detail=f"Délai d'attente dépassé auprès du fournisseur IA ({context}).",
        )
    if isinstance(exc, httpx.RequestError):
        logger.warning("Erreur réseau vers fournisseur IA (%s) : %s", context, type(exc).__name__)
        raise HTTPException(
            status_code=503,
            detail=f"Fournisseur IA temporairement injoignable ({context}).",
        )
    if isinstance(exc, httpx.HTTPStatusError):
        status_code = exc.response.status_code if exc.response is not None else 502
        logger.warning("Erreur HTTP fournisseur IA (%s) : HTTP %s", context, status_code)
        if status_code in (401, 402, 403, 404, 429, 503, 504):
            raise HTTPException(
                status_code=503,
                detail=f"Fournisseur IA indisponible (HTTP {status_code}) lors de {context}.",
            )
        raise HTTPException(
            status_code=502,
            detail=f"Réponse erronée du fournisseur IA (HTTP {status_code}) lors de {context}.",
        )

    safe_msg = _sanitize_error_text(exc)
    logger.warning("Échec inattendu module IA (%s) [%s] : %s", context, type(exc).__name__, safe_msg)
    raise HTTPException(
        status_code=502,
        detail=f"Échec {context} : {safe_msg or 'erreur inattendue du fournisseur IA.'}",
    )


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
# MODULES D'ANALYSE IA À LA DEMANDE V9.5 (R1–R5 & CACHE PASSIF)
# -------------------------------------------------------------

@router.get("/ai/modules/cache", response_model=AiModuleCacheLookupResponse)
async def ai_modules_cache_lookup_route(
    module_name: Literal["r1_narratives", "r2_context", "r3_compare", "r4_top10", "r5_semantic"] = Query(...),
    cache_key: str = Query(...),
) -> Dict[str, Any]:
    """Lecture passive du cache SQLite d'un module IA sans jamais déclencher d'appel LLM ni de 503."""
    return await asyncio.to_thread(get_cached_module_result, module_name, cache_key)


@router.post("/ai/sitrep-narratives", response_model=AiSitrepNarrativesResponse)
async def ai_sitrep_narratives_route(payload: AiSitrepNarrativesPayload) -> Dict[str, Any]:
    """R1 : Détecteur de narratifs & liens de propagande (SITREP) sur 6h, 12h ou 24h."""
    try:
        return await analyze_sitrep_narratives(
            hours=payload.hours,
            force_refresh=payload.force_refresh,
        )
    except Exception as exc:
        _raise_ai_module_http_error(exc, "détection des narratifs SITREP")


@router.post("/ai/articles/{article_id}/context-links", response_model=AiArticleContextResponse)
async def ai_article_context_links_route(
    article_id: int,
    payload: AiArticleContextPayload = Body(default_factory=AiArticleContextPayload),
) -> Dict[str, Any]:
    """R2 : Mise en lien, filiation causale et suggestion de Dossier pour une dépêche Desk."""
    try:
        return await analyze_article_context_links(
            article_id=article_id,
            force_refresh=payload.force_refresh,
        )
    except Exception as exc:
        _raise_ai_module_http_error(exc, f"analyse contextuelle de l'article #{article_id}")


@router.post("/ai/clusters/compare", response_model=AiClusterCompareResponse)
async def ai_clusters_compare_route(payload: AiClusterComparePayload) -> Dict[str, Any]:
    """R3 : Synthèse comparée multi-sources (faits confirmés, divergences, angles/biais) par cluster."""
    try:
        return await compare_cluster_sources(
            cluster_key=payload.cluster_key,
            article_id=payload.article_id,
            force_refresh=payload.force_refresh,
        )
    except Exception as exc:
        _raise_ai_module_http_error(exc, "comparaison multi-sources du cluster")


@router.post("/ai/bulletin-top10", response_model=AiTop10SuggestResponse)
async def ai_bulletin_top10_route(payload: AiTop10SuggestPayload) -> Dict[str, Any]:
    """R4 : Pré-sélection intelligente « Top 10 Revue SDAT » à partir des titres et clusters."""
    try:
        return await suggest_bulletin_top10(
            hours=payload.hours,
            edition=payload.edition,
            force_refresh=payload.force_refresh,
        )
    except Exception as exc:
        _raise_ai_module_http_error(exc, "suggestion Top 10 Revue SDAT")


@router.post("/ai/bulletin-top10/{article_id}/decide", response_model=AiTop10DecideResponse)
async def ai_bulletin_top10_decide_route(
    article_id: int,
    payload: AiTop10DecidePayload,
    actor: Dict[str, Any] = Depends(get_request_actor),
) -> Dict[str, Any]:
    """R4 : Validation ou rejet en 1 clic d'une proposition du Top 10 Revue SDAT."""
    try:
        return await asyncio.to_thread(
            decide_top10_suggestion,
            article_id=article_id,
            decision=payload.decision,
            actor=actor,
            rubrique=payload.rubrique,
            cache_key=payload.cache_key,
        )
    except Exception as exc:
        _raise_ai_module_http_error(exc, f"décision Top 10 sur l'article #{article_id}")


@router.post("/ai/entities/semantic-graph", response_model=AiSemanticGraphResponse)
async def ai_entities_semantic_graph_route(payload: AiSemanticGraphPayload) -> Dict[str, Any]:
    """R5 : Extraction des relations sémantiques orientées et typées sur 6h, 12h ou 24h."""
    try:
        return await extract_semantic_entity_graph(
            hours=payload.hours,
            force_refresh=payload.force_refresh,
        )
    except Exception as exc:
        _raise_ai_module_http_error(exc, "extraction du graphe sémantique")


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
