"""
Routeur unifié Pack Cyber SDAT — OpenVeille V7 (Lots 1, 2 & 3).
- Lot 1 (OPSEC)    : /api/media/proxy, /api/audit-logs/verify, /api/security/opsec-status, /api/security/opsec-settings
- Lot 2 (Cœur CTI) : /api/cyber/summary, /api/cyber/iocs*, /api/cyber/advisories*, /api/cyber/watch-stack*,
                     /api/cyber/brands*, /api/cyber/surface-alerts*
- Lot 3 (Preuves)  : /api/articles/{id}/forensics-exif, /api/cyber/forensics/inspect-file,
                     /api/articles/{id}/seal-evidence, /api/evidence*
"""

import asyncio
import json
import logging
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, File, HTTPException, Query, Request, UploadFile
from fastapi.responses import HTMLResponse, JSONResponse, Response
from pydantic import BaseModel, Field

from app.core.security import (
    PayloadTooLargeError,
    SSRFError,
    get_request_actor,
    require_chief_role,
)
from app.database import get_db_connection, verify_audit_chain_sync
from app.services.cti_engine import (
    backfill_recent_iocs_sync,
    export_iocs_csv,
    export_iocs_misp,
    export_iocs_stix21,
    list_cyber_iocs_sync,
)
from app.services.cti_radar import (
    add_brand_watch_sync,
    add_watch_stack_item_sync,
    delete_brand_watch_sync,
    delete_watch_stack_item_sync,
    list_brand_watch_sync,
    list_cyber_advisories_sync,
    list_surface_alerts_sync,
    list_watch_stack_sync,
    scan_brand_surface_alerts,
    sync_cyber_advisories,
    update_surface_alert_status_sync,
)
from app.services.forensics_meta import (
    inspect_article_image_exif,
    inspect_image_exif_bytes,
    inspect_office_bytes,
    inspect_pdf_bytes,
    list_evidence_seals_sync,
    render_evidence_certificate_html,
    seal_article_evidence,
    verify_evidence_seal_sync,
)
from app.services.opsec import (
    fetch_and_sanitize_proxied_image,
    get_opsec_status_sync,
    update_opsec_settings_sync,
)

logger = logging.getLogger("openveille.cyber")

router = APIRouter(prefix="/api", tags=["Pack Cyber SDAT V7"])


# -------------------------------------------------------------
# SCHÉMAS PYDANTIC
# -------------------------------------------------------------

class OpsecSettingsPatch(BaseModel):
    sovereign_strict_mode: Optional[bool] = None
    media_proxy_enabled: Optional[bool] = None


class WatchStackCreate(BaseModel):
    name: str = Field(..., min_length=2, max_length=100)
    vendor: str = Field(default="", max_length=80)
    category: str = Field(default="Infrastructure", max_length=60)
    keywords: List[str] = Field(default_factory=list)


class BrandWatchCreate(BaseModel):
    name: str = Field(..., min_length=2, max_length=100)
    keyword: str = Field(..., min_length=3, max_length=60)
    official_domains: List[str] = Field(default_factory=list)
    category: str = Field(default="Institution", max_length=60)


class SurfaceAlertStatusPatch(BaseModel):
    status: str = Field(..., pattern="^(open|confirmed|false_positive|dismissed)$")


class SealEvidencePayload(BaseModel):
    case_id: Optional[int] = None
    note: str = Field(default="", max_length=500)


# =============================================================
# LOT 1 : OPSEC, PROXY MÉDIA ANTI-FUITE IP & AUDIT SHA-256
# =============================================================

@router.get("/media/proxy")
async def proxy_remote_media(url: str = Query(..., min_length=8, max_length=2048)) -> Response:
    """
    Proxy média durci OPSEC :
    - Empêche le navigateur de contacter directement un serveur d'image tiers (anti-fuite IP / pixel traceur).
    - Protégé Anti-SSRF (`safe_fetch`), taille bornée, décodé & ré-encodé en JPEG sans EXIF via Pillow.
    """
    try:
        img_bytes, mime = await fetch_and_sanitize_proxied_image(url)
    except SSRFError as exc:
        raise HTTPException(status_code=403, detail=str(exc))
    except PayloadTooLargeError as exc:
        raise HTTPException(status_code=413, detail=str(exc))
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc))
    except Exception as exc:
        logger.debug(f"Proxy média erreur ({url[:80]}): {exc}")
        raise HTTPException(status_code=502, detail="Impossible de récupérer l'image distante.")

    return Response(
        content=img_bytes,
        media_type=mime,
        headers={
            "Content-Security-Policy": "default-src 'none'; img-src 'self'",
            "X-Content-Type-Options": "nosniff",
            "Cache-Control": "private, max-age=86400",
        },
    )


@router.get("/audit-logs/verify")
async def api_verify_audit_chain() -> Dict[str, Any]:
    """Vérifie l'intégrité cryptographique SHA-256 de la chaîne d'audit SDAT."""
    return await asyncio.to_thread(verify_audit_chain_sync)


@router.get("/security/opsec-status")
async def api_get_opsec_status() -> Dict[str, Any]:
    return await asyncio.to_thread(get_opsec_status_sync)


@router.put("/security/opsec-settings")
async def api_update_opsec_settings(payload: OpsecSettingsPatch, request: Request) -> Dict[str, Any]:
    actor = require_chief_role(request, "la modification de la posture OPSEC / Mode Souverain")
    return await asyncio.to_thread(
        update_opsec_settings_sync,
        payload.model_dump(exclude_none=True),
        actor["actor"],
        actor["role"],
    )


# =============================================================
# LOT 2 : CŒUR CTI — SYNTHÈSE, IOC, RADAR CVE & SURFACE .DJ
# =============================================================

@router.get("/cyber/summary")
async def api_cyber_summary() -> Dict[str, Any]:
    """Vue synthétique temps réel pour le tableau de bord Cyber SDAT V7."""
    def _build() -> Dict[str, Any]:
        with get_db_connection() as conn:
            iocs_total = conn.execute("SELECT COUNT(*) FROM cyber_iocs").fetchone()[0]
            adv_total = conn.execute("SELECT COUNT(*) FROM cyber_advisories").fetchone()[0]
            adv_kev = conn.execute("SELECT COUNT(*) FROM cyber_advisories WHERE is_kev = 1").fetchone()[0]
            adv_matched = conn.execute(
                "SELECT COUNT(*) FROM cyber_advisories WHERE matched_techs_json != '[]' AND matched_techs_json IS NOT NULL"
            ).fetchone()[0]
            surface_open = conn.execute(
                "SELECT COUNT(*) FROM cyber_surface_alerts WHERE status = 'open'"
            ).fetchone()[0]
            seals_total = conn.execute("SELECT COUNT(*) FROM evidence_seals").fetchone()[0]
            stack_count = conn.execute("SELECT COUNT(*) FROM cyber_watch_stack WHERE is_active = 1").fetchone()[0]
            brand_count = conn.execute("SELECT COUNT(*) FROM cyber_brand_watch WHERE is_active = 1").fetchone()[0]
            videos_total = conn.execute("SELECT COUNT(*) FROM video_archives WHERE status = 'completed'").fetchone()[0]
            threat_feeds_reg = conn.execute("SELECT COUNT(*) FROM cyber_threat_feeds WHERE is_regional = 1").fetchone()[0]
            sanctions_total = conn.execute("SELECT COUNT(*) FROM sanctions_entries").fetchone()[0]

        opsec = get_opsec_status_sync()
        return {
            "iocs_total": int(iocs_total),
            "advisories_total": int(adv_total),
            "advisories_kev": int(adv_kev),
            "advisories_matched": int(adv_matched),
            "surface_alerts_open": int(surface_open),
            "evidence_seals_total": int(seals_total),
            "watch_stack_count": int(stack_count),
            "brand_watch_count": int(brand_count),
            "videos_total": int(videos_total),
            "threat_feeds_regional": int(threat_feeds_reg),
            "sanctions_total": int(sanctions_total),
            "sovereign_strict_mode": bool(opsec.get("sovereign_strict_mode")),
            "media_proxy_enabled": bool(opsec.get("media_proxy_enabled")),
            "audit_chain_valid": bool((opsec.get("audit_chain") or {}).get("valid", True)),
        }

    return await asyncio.to_thread(_build)


@router.get("/cyber/iocs")
async def api_list_cyber_iocs(
    ioc_type: Optional[str] = Query(default=None),
    q: Optional[str] = Query(default=None),
    article_id: Optional[int] = Query(default=None),
    limit: int = Query(default=200, ge=1, le=1000),
) -> Dict[str, Any]:
    return await asyncio.to_thread(list_cyber_iocs_sync, ioc_type, q, article_id, limit)


@router.post("/cyber/iocs/backfill")
async def api_backfill_cyber_iocs(limit: int = Query(default=500, ge=1, le=2000)) -> Dict[str, Any]:
    return await asyncio.to_thread(backfill_recent_iocs_sync, limit)


@router.get("/cyber/iocs/export")
async def api_export_cyber_iocs(
    format: str = Query(default="csv", pattern="^(csv|stix|misp)$"),
    ioc_type: Optional[str] = Query(default=None),
    q: Optional[str] = Query(default=None),
    limit: int = Query(default=500, ge=1, le=2000),
) -> Response:
    data = await asyncio.to_thread(list_cyber_iocs_sync, ioc_type, q, None, limit)
    items = data.get("items") or []

    if format == "csv":
        csv_text = export_iocs_csv(items)
        return Response(
            content=csv_text.encode("utf-8-sig"),
            media_type="text/csv; charset=utf-8",
            headers={"Content-Disposition": 'attachment; filename="openveille_sdat_iocs.csv"'},
        )
    if format == "stix":
        bundle = export_iocs_stix21(items)
        return Response(
            content=json.dumps(bundle, ensure_ascii=False, indent=2).encode("utf-8"),
            media_type="application/stix+json; charset=utf-8",
            headers={"Content-Disposition": 'attachment; filename="openveille_sdat_stix21.json"'},
        )
    misp_event = export_iocs_misp(items)
    return Response(
        content=json.dumps(misp_event, ensure_ascii=False, indent=2).encode("utf-8"),
        media_type="application/json; charset=utf-8",
        headers={"Content-Disposition": 'attachment; filename="openveille_sdat_misp.json"'},
    )


@router.get("/cyber/advisories")
async def api_list_advisories(
    source: Optional[str] = Query(default=None),
    matched_only: bool = Query(default=False),
    kev_only: bool = Query(default=False),
    q: Optional[str] = Query(default=None),
    limit: int = Query(default=100, ge=1, le=400),
) -> Dict[str, Any]:
    return await asyncio.to_thread(list_cyber_advisories_sync, source, matched_only, kev_only, q, limit)


@router.post("/cyber/advisories/sync")
async def api_sync_advisories() -> Dict[str, Any]:
    return await sync_cyber_advisories()


@router.get("/cyber/watch-stack")
async def api_list_watch_stack() -> List[Dict[str, Any]]:
    return await asyncio.to_thread(list_watch_stack_sync)


@router.post("/cyber/watch-stack", status_code=201)
async def api_add_watch_stack(payload: WatchStackCreate, request: Request) -> Dict[str, Any]:
    actor = require_chief_role(request, "la modification du parc technologique surveillé")
    return await asyncio.to_thread(
        add_watch_stack_item_sync,
        payload.name,
        payload.vendor,
        payload.category,
        payload.keywords,
        actor["actor"],
        actor["role"],
    )


@router.delete("/cyber/watch-stack/{item_id}")
async def api_delete_watch_stack(item_id: int, request: Request) -> Dict[str, Any]:
    actor = require_chief_role(request, "la suppression d'une technologie du parc surveillé")
    ok = await asyncio.to_thread(delete_watch_stack_item_sync, item_id, actor["actor"], actor["role"])
    if not ok:
        raise HTTPException(status_code=404, detail="Élément de parc introuvable.")
    return {"deleted": True, "id": item_id}


@router.get("/cyber/brands")
async def api_list_brands() -> List[Dict[str, Any]]:
    return await asyncio.to_thread(list_brand_watch_sync)


@router.post("/cyber/brands", status_code=201)
async def api_add_brand(payload: BrandWatchCreate, request: Request) -> Dict[str, Any]:
    actor = require_chief_role(request, "l'ajout d'une institution surveillée (.dj / phishing)")
    return await asyncio.to_thread(
        add_brand_watch_sync,
        payload.name,
        payload.keyword,
        payload.official_domains,
        payload.category,
        actor["actor"],
        actor["role"],
    )


@router.delete("/cyber/brands/{brand_id}")
async def api_delete_brand(brand_id: int, request: Request) -> Dict[str, Any]:
    actor = require_chief_role(request, "la suppression d'une institution surveillée")
    ok = await asyncio.to_thread(delete_brand_watch_sync, brand_id, actor["actor"], actor["role"])
    if not ok:
        raise HTTPException(status_code=404, detail="Institution introuvable.")
    return {"deleted": True, "id": brand_id}


@router.get("/cyber/surface-alerts")
async def api_list_surface_alerts(
    status: Optional[str] = Query(default=None),
    alert_type: Optional[str] = Query(default=None),
    limit: int = Query(default=150, ge=1, le=500),
) -> Dict[str, Any]:
    return await asyncio.to_thread(list_surface_alerts_sync, status, alert_type, limit)


@router.post("/cyber/surface-alerts/scan")
async def api_scan_surface_alerts(run_crt_sh: bool = Query(default=True)) -> Dict[str, Any]:
    return await scan_brand_surface_alerts(run_crt_sh=run_crt_sh)


@router.patch("/cyber/surface-alerts/{alert_id}")
async def api_update_surface_alert(
    alert_id: int,
    payload: SurfaceAlertStatusPatch,
    request: Request,
) -> Dict[str, Any]:
    actor = get_request_actor(request)
    try:
        ok = await asyncio.to_thread(
            update_surface_alert_status_sync, alert_id, payload.status, actor["actor"], actor["role"]
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    if not ok:
        raise HTTPException(status_code=404, detail="Alerte de surface introuvable.")
    return {"id": alert_id, "status": payload.status}


# =============================================================
# LOT 3 : FORENSIQUE EXIF/PDF & SCELLEMENT PROBATOIRE SHA-256
# =============================================================

@router.post("/articles/{article_id}/forensics-exif")
async def api_inspect_article_exif(article_id: int) -> Dict[str, Any]:
    try:
        return await inspect_article_image_exif(article_id)
    except SSRFError as exc:
        raise HTTPException(status_code=403, detail=str(exc))
    except ValueError as exc:
        raise HTTPException(status_code=404 if "introuvable" in str(exc).lower() else 422, detail=str(exc))
    except Exception as exc:
        logger.debug(f"Erreur inspection EXIF article #{article_id}: {exc}")
        raise HTTPException(status_code=502, detail=f"Analyse EXIF impossible : {exc}")


@router.post("/cyber/forensics/inspect-file")
async def api_inspect_uploaded_file(file: UploadFile = File(...)) -> Dict[str, Any]:
    """Inspection forensique hors-ligne d'une image (EXIF/GPS/Software) ou d'un PDF (métadonnées + IOC)."""
    max_upload = 12 * 1024 * 1024
    raw = await file.read(max_upload + 1)
    if len(raw) > max_upload:
        raise HTTPException(status_code=413, detail="Fichier trop volumineux (max 12 Mo).")
    if not raw:
        raise HTTPException(status_code=400, detail="Fichier vide.")

    fname = (file.filename or "fichier").strip()
    low_name = fname.lower()
    ctype = (file.content_type or "").lower()

    if low_name.endswith(".pdf") or "pdf" in ctype or raw[:5] == b"%PDF-":
        try:
            return await asyncio.to_thread(inspect_pdf_bytes, raw, fname)
        except Exception as exc:
            raise HTTPException(status_code=422, detail=f"PDF illisible ou corrompu : {exc}")

    if low_name.endswith((".docx", ".xlsx")) or "wordprocessingml" in ctype or "spreadsheetml" in ctype:
        try:
            return await asyncio.to_thread(inspect_office_bytes, raw, fname)
        except Exception as exc:
            raise HTTPException(status_code=422, detail=f"Document Office (.docx/.xlsx) illisible : {exc}")

    try:
        res = await asyncio.to_thread(inspect_image_exif_bytes, raw, None)
        res["filename"] = fname[:140]
        return res
    except Exception as exc:
        raise HTTPException(status_code=422, detail=f"Format non supporté (Image, PDF, Word .docx ou Excel .xlsx requis) : {exc}")


@router.post("/articles/{article_id}/seal-evidence", status_code=201)
async def api_seal_article_evidence(
    article_id: int,
    payload: SealEvidencePayload,
    request: Request,
) -> Dict[str, Any]:
    actor = get_request_actor(request)
    try:
        return await seal_article_evidence(
            article_id=article_id,
            actor=actor["actor"],
            role=actor["role"],
            case_id=payload.case_id,
            note=payload.note,
        )
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc))


@router.get("/evidence")
async def api_list_evidence(
    case_id: Optional[int] = Query(default=None),
    limit: int = Query(default=100, ge=1, le=300),
) -> List[Dict[str, Any]]:
    return await asyncio.to_thread(list_evidence_seals_sync, case_id, limit)


@router.post("/evidence/{seal_id}/verify")
async def api_verify_evidence(seal_id: int) -> Dict[str, Any]:
    try:
        return await asyncio.to_thread(verify_evidence_seal_sync, seal_id)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc))


@router.get("/evidence/{seal_id}/certificate")
async def api_evidence_certificate(seal_id: int) -> HTMLResponse:
    try:
        html_doc = await asyncio.to_thread(render_evidence_certificate_html, seal_id)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    return HTMLResponse(content=html_doc)
