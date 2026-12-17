"""
Routeur SITREP Automatique du Matin (T3.1) & Rapports Mensuels d'Activité Word/Excel (T3.2) — OpenVeille V6.3.
"""

from __future__ import annotations

import asyncio
import os
import re
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, HTTPException, Query
from fastapi.responses import HTMLResponse, Response

from app.models.schemas import MorningSitrepSettingsPayload
from app.services.activity_rollup import get_monthly_activity_summary
from app.services.geo_engine import get_tactical_map_data
from app.services.geo_map_render import render_tactical_map_png
from app.services.monthly_report import generate_monthly_report_docx, generate_monthly_report_xlsx
from app.services.sitrep_scheduler import (
    generate_and_dispatch_morning_sitrep,
    get_morning_sitrep_settings,
    get_sitrep_edition_sync,
    list_sitrep_editions_sync,
    update_morning_sitrep_settings,
)

router = APIRouter(prefix="/api", tags=["SITREP Matinal & Rapports Mensuels"])

_MONTH_RE = re.compile(r"^\d{4}-(0[1-9]|1[0-2])$")


def _validate_month(month: Optional[str]) -> Optional[str]:
    if not month:
        return None
    m = month.strip()
    if not _MONTH_RE.match(m):
        raise HTTPException(status_code=400, detail="Format de mois invalide (attendu YYYY-MM, ex: 2026-12).")
    return m


# -------------------------------------------------------------
# T3.1 — SITREP AUTOMATIQUE DU MATIN (07h00 EAT)
# -------------------------------------------------------------

@router.get("/sitrep/morning/settings")
async def get_morning_sitrep_settings_route() -> Dict[str, Any]:
    return await asyncio.to_thread(get_morning_sitrep_settings)


@router.put("/sitrep/morning/settings")
async def update_morning_sitrep_settings_route(payload: MorningSitrepSettingsPayload) -> Dict[str, Any]:
    updated = await asyncio.to_thread(update_morning_sitrep_settings, payload.model_dump())
    return {"updated": True, "settings": updated}


@router.post("/sitrep/morning/generate-now")
async def generate_morning_sitrep_now_route(
    force: bool = Query(default=True),
    dispatch: bool = Query(default=True),
    period_hours: int = Query(default=24, ge=6, le=72),
) -> Dict[str, Any]:
    return await generate_and_dispatch_morning_sitrep(force=force, period_hours=period_hours, dispatch=dispatch)


@router.get("/sitrep/morning/archives")
async def list_morning_sitrep_archives_route(limit: int = Query(default=30, ge=1, le=120)) -> List[Dict[str, Any]]:
    return await asyncio.to_thread(list_sitrep_editions_sync, limit)


@router.get("/sitrep/morning/{edition_id}/html", response_class=HTMLResponse)
async def get_morning_sitrep_html_route(edition_id: int) -> HTMLResponse:
    ed = await asyncio.to_thread(get_sitrep_edition_sync, edition_id)
    if not ed:
        raise HTTPException(status_code=404, detail="Édition SITREP introuvable.")
    return HTMLResponse(content=ed["html_snapshot"])


@router.get("/sitrep/morning/{edition_id}/map.png")
async def get_morning_sitrep_map_png_route(edition_id: int) -> Response:
    ed = await asyncio.to_thread(get_sitrep_edition_sync, edition_id)
    if not ed:
        raise HTTPException(status_code=404, detail="Édition SITREP introuvable.")
    png_path = ed.get("map_png_path")
    if png_path and os.path.isfile(png_path):
        png_bytes = await asyncio.to_thread(lambda: open(png_path, "rb").read())
    else:
        map_data = await asyncio.to_thread(get_tactical_map_data, int(ed.get("period_hours") or 24))
        png_bytes = await asyncio.to_thread(render_tactical_map_png, map_data, hours=int(ed.get("period_hours") or 24))
    return Response(content=png_bytes, media_type="image/png")


# -------------------------------------------------------------
# T3.2 — RAPPORT MENSUEL D'ACTIVITÉ OFFICIEL (WORD & EXCEL)
# -------------------------------------------------------------

@router.get("/reports/monthly/preview")
async def preview_monthly_report_route(month: Optional[str] = Query(default=None)) -> Dict[str, Any]:
    m = _validate_month(month)
    return await asyncio.to_thread(get_monthly_activity_summary, m)


@router.get("/reports/monthly/export/docx")
async def export_monthly_report_docx_route(month: Optional[str] = Query(default=None)) -> Response:
    m = _validate_month(month)
    summary = await asyncio.to_thread(get_monthly_activity_summary, m)
    docx_bytes = await asyncio.to_thread(generate_monthly_report_docx, summary["month"], summary)
    safe_month = summary["month"].replace("-", "_")
    filename = f"Rapport_Activite_SDAT_{safe_month}.docx"
    return Response(
        content=docx_bytes,
        media_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@router.get("/reports/monthly/export/xlsx")
async def export_monthly_report_xlsx_route(month: Optional[str] = Query(default=None)) -> Response:
    m = _validate_month(month)
    summary = await asyncio.to_thread(get_monthly_activity_summary, m)
    xlsx_bytes = await asyncio.to_thread(generate_monthly_report_xlsx, summary["month"], summary)
    safe_month = summary["month"].replace("-", "_")
    filename = f"Rapport_Activite_SDAT_{safe_month}.xlsx"
    return Response(
        content=xlsx_bytes,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )
