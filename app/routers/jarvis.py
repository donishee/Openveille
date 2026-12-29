"""Routeur FastAPI — Copilote Opérationnel Proactif « Mode Jarvis » (OpenVeille V9.5)."""

from __future__ import annotations

import asyncio
from typing import Any, Dict

from fastapi import APIRouter, Body, Depends, HTTPException, Query, Request

from app.core.security import get_request_actor, require_chief_role
from app.models.schemas import (
    JarvisAnalyzeRequest,
    JarvisAnalyzeResponse,
    JarvisBriefingRequest,
    JarvisBriefingResponse,
    JarvisBudgetStatusResponse,
    JarvisCorrelateRequest,
    JarvisCorrelateResponse,
    JarvisOverviewResponse,
    JarvisQueryRequest,
    JarvisQueryResponse,
    JarvisSettingsSchema,
    JarvisSettingsUpdate,
    JarvisStatusPatchResponse,
    JarvisStatusUpdateRequest,
)
from app.services.jarvis_engine import (
    analyze_concordance,
    answer_copilot_query,
    generate_briefing,
    get_jarvis_budget_status,
    get_jarvis_settings,
    get_overview,
    run_correlation_cycle,
    update_concordance_status,
    update_jarvis_settings,
)

router = APIRouter(prefix="/api/jarvis", tags=["Jarvis Copilote SDAT"])


@router.get("/overview", response_model=JarvisOverviewResponse)
async def jarvis_overview_route(
    hours: int = Query(default=24, ge=1, le=48),
    zone: str = Query(default="all"),
    min_score: int = Query(default=0, ge=0, le=100),
) -> Dict[str, Any]:
    """Vue d'ensemble Cockpit Jarvis (zones, concordances, briefings, budget, réglages) — 0 appel LLM."""
    return await asyncio.to_thread(get_overview, hours=hours, zone=zone, min_score=min_score)


@router.post("/correlate", response_model=JarvisCorrelateResponse)
async def jarvis_correlate_route(
    payload: JarvisCorrelateRequest = Body(default_factory=JarvisCorrelateRequest),
) -> Dict[str, Any]:
    """Exécute Stage A (0 token) puis au plus 1 analyse critique Stage B si autorisée."""
    return await run_correlation_cycle(
        hours=payload.hours,
        allow_auto_llm=payload.allow_auto_llm,
    )


@router.post("/concordances/{concordance_key}/analyze", response_model=JarvisAnalyzeResponse)
async def jarvis_analyze_concordance_route(
    concordance_key: str,
    payload: JarvisAnalyzeRequest = Body(default_factory=JarvisAnalyzeRequest),
) -> Dict[str, Any]:
    """Analyse Stage B ciblée sur une concordance (avec cache `state_hash` et repli déterministe)."""
    try:
        return await analyze_concordance(
            concordance_key,
            force_refresh=payload.force_refresh,
            is_auto=False,
        )
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc))


@router.patch("/concordances/{concordance_key}/status", response_model=JarvisStatusPatchResponse)
async def jarvis_update_concordance_status_route(
    concordance_key: str,
    payload: JarvisStatusUpdateRequest,
    actor: Dict[str, Any] = Depends(get_request_actor),
) -> Dict[str, Any]:
    """Met à jour le statut (`active` | `acknowledged` | `dismissed`) avec journalisation audit."""
    try:
        return await asyncio.to_thread(
            update_concordance_status,
            concordance_key,
            payload.status,
            actor=actor["actor"],
            role=actor["role"],
        )
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.post("/briefings/generate", response_model=JarvisBriefingResponse)
async def jarvis_generate_briefing_route(
    payload: JarvisBriefingRequest = Body(default_factory=JarvisBriefingRequest),
) -> Dict[str, Any]:
    """Génère ou restitue un briefing pré-revue (`midday` | `evening` | `manual`)."""
    try:
        return await generate_briefing(
            slot=payload.slot,
            hours=payload.hours,
            force_refresh=payload.force_refresh,
            is_auto=False,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.post("/query", response_model=JarvisQueryResponse)
async def jarvis_query_route(payload: JarvisQueryRequest) -> Dict[str, Any]:
    """Réponse du Copilote Analyste SDAT sourcée et vérifiée post-LLM."""
    try:
        return await answer_copilot_query(
            payload.question,
            zone_id=payload.zone_id,
            hours=payload.hours,
            force_refresh=payload.force_refresh,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.get("/budget", response_model=JarvisBudgetStatusResponse)
async def jarvis_budget_route() -> Dict[str, Any]:
    """Télémétrie budgétaire mensuelle/journalière (rollups + ledger vivant) et circuit-breaker."""
    return await asyncio.to_thread(get_jarvis_budget_status)


@router.get("/settings", response_model=JarvisSettingsSchema)
async def jarvis_get_settings_route() -> Dict[str, Any]:
    """Lit les seuils, plafonds budgétaires et fenêtres EAT configurés pour Jarvis."""
    return await asyncio.to_thread(get_jarvis_settings)


@router.put("/settings", response_model=JarvisSettingsSchema)
async def jarvis_update_settings_route(
    payload: JarvisSettingsUpdate,
    request: Request,
) -> Dict[str, Any]:
    """Met à jour les paramètres Jarvis (protégé par `require_chief_role` si PIN actif)."""
    actor = require_chief_role(request, "Modification des paramètres Mode Jarvis")
    return await asyncio.to_thread(
        update_jarvis_settings,
        payload.model_dump(exclude_none=True),
        actor=actor["actor"],
        role=actor["role"],
    )
