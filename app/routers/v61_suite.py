"""
Routeur unifié OpenVeille V6.1 (« Suite Renseignement SDAT ») :
1. Carte Tactique Corne de l'Afrique / Mer Rouge (`/api/geo/*`)
2. Dossiers d'Enquête Persistants (« Affaires ») + Exports A4 / Word (`/api/cases/*`)
3. Graphe Relationnel des Cibles, « Patient Zéro » & Propagande (`/api/intelligence/graph`, `/api/intelligence/propagation`)
4. Interrogation en Langage Naturel des Archives — RAG Souverain (`/api/intelligence/rag`)
5. Collecte YouTube (+ sous-titres FR) (`/api/sources/youtube/*`)
6. Surveillance Pages Officielles & PDF Diff Tracker (`/api/monitors/*`)
7. Workflow Analyste → Chef de Service, Fiabilité Sources OTAN & Journal d'Audit (`/api/actor/whoami`, `/api/articles/{id}/workflow`, `/api/sources/{id}/reliability`, `/api/audit-logs`)
"""

from __future__ import annotations

import asyncio
import json
import sqlite3
import unicodedata
from typing import Any, Dict, List, Optional, Tuple

from fastapi import APIRouter, BackgroundTasks, HTTPException, Query, Request
from fastapi.responses import HTMLResponse, Response

from app.bulletin_engine import auto_classify_rubrique
from app.collector import poll_direct_source
from app.core.config import get_settings
from app.core.security import (
    CHIEF_SESSION_COOKIE_NAME,
    SSRFError,
    check_chief_pin_rate_limit,
    create_chief_session_token,
    get_request_actor,
    normalize_source_grade,
    record_chief_pin_attempt,
    require_chief_role,
    validate_external_url,
    verify_chief_pin,
)
from app.database import get_db_connection, get_recent_audit_logs, record_audit_event, utc_now_iso
from app.models.schemas import (
    ArchiveRagQueryPayload,
    ArticleWorkflowPayload,
    CaseAttachArticlePayload,
    CaseCreatePayload,
    CaseNotePayload,
    CaseUpdatePayload,
    ChiefPinUnlockPayload,
    PageMonitorCreatePayload,
    SourceReliabilityPayload,
    YouTubeAddPayload,
    YouTubePreviewPayload,
)
from app.services.archive_rag import query_archives_rag
from app.services.cases_service import (
    add_case_note,
    attach_article_to_case,
    create_case,
    delete_case,
    delete_case_note,
    detach_article_from_case,
    generate_case_dossier_docx,
    generate_case_executive_summary,
    get_case_detail,
    list_cases,
    render_case_dossier_html,
    update_case,
)
from app.services.geo_engine import backfill_geolocations, get_tactical_map_data
from app.services.graph_propaganda import analyze_patient_zero_and_propaganda, build_entity_relationship_graph
from app.services.page_monitor import check_single_page_monitor
from app.services.youtube_collector import fetch_youtube_channel_videos, resolve_youtube_channel

router = APIRouter(prefix="/api", tags=["Suite Renseignement SDAT V6.1"])


# =============================================================
# 1. CARTE TACTIQUE GÉOSPATIALE (CORNE DE L'AFRIQUE / MER ROUGE)
# =============================================================

@router.get("/geo/map")
async def get_geo_map(
    hours: int = Query(default=48, ge=1, le=720),
    country: Optional[str] = Query(default=None),
    urgent_only: bool = Query(default=False),
) -> Dict[str, Any]:
    return await asyncio.to_thread(get_tactical_map_data, hours, country, urgent_only)


@router.post("/geo/backfill")
async def trigger_geo_backfill() -> Dict[str, Any]:
    updated = await asyncio.to_thread(backfill_geolocations, 800)
    return {"updated": updated, "message": f"{updated} dépêche(s) géolocalisée(s)."}


# =============================================================
# 2. DOSSIERS D'ENQUÊTE PERSISTANTS (« AFFAIRES / CLASSEURS »)
# =============================================================

@router.get("/cases")
async def api_list_cases(status: Optional[str] = Query(default=None)) -> List[Dict[str, Any]]:
    return await asyncio.to_thread(list_cases, status)


@router.post("/cases", status_code=201)
async def api_create_case(payload: CaseCreatePayload, request: Request) -> Dict[str, Any]:
    actor = get_request_actor(request)
    lead = payload.lead_analyst.strip() or actor["actor"]
    created = await asyncio.to_thread(
        create_case,
        payload.title,
        payload.theater,
        payload.priority,
        payload.summary,
        lead,
    )
    await asyncio.to_thread(
        record_audit_event, actor["actor"], actor["role"], "case_created", "case", created["id"], created.get("title", "")
    )
    return created


@router.get("/cases/{case_id}")
async def api_get_case(case_id: int) -> Dict[str, Any]:
    detail = await asyncio.to_thread(get_case_detail, case_id)
    if not detail:
        raise HTTPException(status_code=404, detail="Dossier introuvable.")
    return detail


@router.patch("/cases/{case_id}")
async def api_update_case(case_id: int, payload: CaseUpdatePayload, request: Request) -> Dict[str, Any]:
    actor = get_request_actor(request)
    fields = payload.model_dump(exclude_unset=True)
    updated = await asyncio.to_thread(update_case, case_id, fields)
    if not updated:
        raise HTTPException(status_code=404, detail="Dossier introuvable.")
    await asyncio.to_thread(
        record_audit_event, actor["actor"], actor["role"], "case_updated", "case", case_id, json.dumps(fields, ensure_ascii=False)
    )
    return updated


@router.delete("/cases/{case_id}")
async def api_delete_case(case_id: int, request: Request) -> Dict[str, str]:
    actor = get_request_actor(request)
    ok = await asyncio.to_thread(delete_case, case_id)
    if not ok:
        raise HTTPException(status_code=404, detail="Dossier introuvable.")
    await asyncio.to_thread(record_audit_event, actor["actor"], actor["role"], "case_deleted", "case", case_id, "")
    return {"message": "Dossier supprimé."}


@router.post("/cases/{case_id}/articles")
async def api_attach_case_article(case_id: int, payload: CaseAttachArticlePayload, request: Request) -> Dict[str, Any]:
    actor = get_request_actor(request)
    ok = await asyncio.to_thread(attach_article_to_case, case_id, payload.article_id, actor["actor"], payload.analyst_comment)
    if not ok:
        raise HTTPException(status_code=404, detail="Dossier ou dépêche introuvable.")
    await asyncio.to_thread(
        record_audit_event, actor["actor"], actor["role"], "case_attach_article", "case", case_id, f"article #{payload.article_id}"
    )
    return {"attached": True, "case_id": case_id, "article_id": payload.article_id}


@router.delete("/cases/{case_id}/articles/{article_id}")
async def api_detach_case_article(case_id: int, article_id: int, request: Request) -> Dict[str, str]:
    actor = get_request_actor(request)
    ok = await asyncio.to_thread(detach_article_from_case, case_id, article_id)
    if not ok:
        raise HTTPException(status_code=404, detail="Liaison dossier/dépêche introuvable.")
    await asyncio.to_thread(
        record_audit_event, actor["actor"], actor["role"], "case_detach_article", "case", case_id, f"article #{article_id}"
    )
    return {"message": "Dépêche détachée du dossier."}


@router.post("/cases/{case_id}/notes", status_code=201)
async def api_add_case_note(case_id: int, payload: CaseNotePayload, request: Request) -> Dict[str, Any]:
    actor = get_request_actor(request)
    note = await asyncio.to_thread(add_case_note, case_id, payload.content, actor["actor"])
    if not note:
        raise HTTPException(status_code=404, detail="Dossier introuvable.")
    await asyncio.to_thread(record_audit_event, actor["actor"], actor["role"], "case_add_note", "case", case_id, payload.content[:120])
    return note


@router.delete("/cases/{case_id}/notes/{note_id}")
async def api_delete_case_note(case_id: int, note_id: int) -> Dict[str, str]:
    ok = await asyncio.to_thread(delete_case_note, case_id, note_id)
    if not ok:
        raise HTTPException(status_code=404, detail="Note introuvable.")
    return {"message": "Note supprimée."}


@router.post("/cases/{case_id}/ai-summary")
async def api_case_ai_summary(case_id: int, request: Request) -> Dict[str, Any]:
    actor = get_request_actor(request)
    res = await generate_case_executive_summary(case_id)
    if not res:
        raise HTTPException(status_code=404, detail="Dossier introuvable.")
    await asyncio.to_thread(
        record_audit_event, actor["actor"], actor["role"], "case_ai_summary", "case", case_id, f"mode={res['mode']}"
    )
    return res


@router.get("/cases/{case_id}/export/html", response_class=HTMLResponse)
async def api_export_case_html(case_id: int) -> HTMLResponse:
    html_doc = await asyncio.to_thread(render_case_dossier_html, case_id)
    if not html_doc:
        raise HTTPException(status_code=404, detail="Dossier introuvable.")
    return HTMLResponse(content=html_doc)


@router.get("/cases/{case_id}/export/docx")
async def api_export_case_docx(case_id: int) -> Response:
    detail = await asyncio.to_thread(get_case_detail, case_id)
    if not detail:
        raise HTTPException(status_code=404, detail="Dossier introuvable.")
    docx_bytes = await asyncio.to_thread(generate_case_dossier_docx, case_id)
    if not docx_bytes:
        raise HTTPException(status_code=500, detail="Échec de génération du document Word.")
    ascii_ref = unicodedata.normalize("NFKD", detail["code_ref"]).encode("ascii", "ignore").decode("ascii")
    safe_ref = "".join(c for c in ascii_ref if c.isalnum() or c in ("-", "_")) or f"DOSSIER_{case_id}"
    return Response(
        content=docx_bytes,
        media_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        headers={"Content-Disposition": f'attachment; filename="{safe_ref}.docx"'},
    )


# =============================================================
# 3. GRAPHE RELATIONNEL, PATIENT ZÉRO & CAMPAGNES COORDONNÉES
# =============================================================

@router.get("/intelligence/graph")
async def api_entity_graph(
    days: int = Query(default=14, ge=1, le=90),
    min_weight: int = Query(default=1, ge=1, le=20),
    limit_nodes: int = Query(default=32, ge=5, le=60),
) -> Dict[str, Any]:
    return await asyncio.to_thread(build_entity_relationship_graph, days, min_weight, limit_nodes)


@router.get("/intelligence/propagation")
async def api_propagation_analysis(hours: int = Query(default=72, ge=6, le=336)) -> Dict[str, Any]:
    return await asyncio.to_thread(analyze_patient_zero_and_propaganda, hours)


# =============================================================
# 4. RAG SOUVERAIN — INTERROGATION DES ARCHIVES EN LANGAGE NATUREL
# =============================================================

@router.post("/intelligence/rag")
async def api_archive_rag(payload: ArchiveRagQueryPayload) -> Dict[str, Any]:
    try:
        return await query_archives_rag(payload.question, days=payload.days, max_sources=payload.max_sources)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


# =============================================================
# 5. COLLECTE YOUTUBE (+ SOUS-TITRES FR)
# =============================================================

@router.post("/sources/youtube/preview")
async def api_youtube_preview(payload: YouTubePreviewPayload) -> Dict[str, Any]:
    try:
        resolved = await resolve_youtube_channel(payload.channel)
        preview = await fetch_youtube_channel_videos(resolved["feed_url"], limit=6, fetch_captions=False)
        return {**resolved, **preview}
    except (ValueError, SSRFError) as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.post("/sources/youtube/add", status_code=201)
async def api_youtube_add(payload: YouTubeAddPayload, background_tasks: BackgroundTasks, request: Request) -> Dict[str, Any]:
    actor = get_request_actor(request)
    try:
        resolved = await resolve_youtube_channel(payload.channel)
    except (ValueError, SSRFError) as exc:
        raise HTTPException(status_code=400, detail=str(exc))

    ch_name = (payload.name or resolved.get("channel_name") or f"YouTube • {resolved['channel_id']}").strip()[:120]

    def _insert() -> int:
        with get_db_connection() as conn:
            cur = conn.execute(
                """
                INSERT INTO sources (name, feed_url, site_url, category, color, source_type, reliability_grade, is_active)
                VALUES (?, ?, ?, ?, '#dc2626', 'youtube', 'B', 1)
                """,
                (ch_name, resolved["feed_url"], resolved["site_url"], payload.category),
            )
            sid = cur.lastrowid
            if payload.folder_id:
                conn.execute("INSERT OR IGNORE INTO source_folders (source_id, folder_id) VALUES (?, ?)", (sid, payload.folder_id))
            conn.commit()
            return sid

    try:
        src_id = await asyncio.to_thread(_insert)
    except sqlite3.IntegrityError:
        raise HTTPException(status_code=409, detail="Cette chaîne YouTube est déjà abonnée.")

    await asyncio.to_thread(record_audit_event, actor["actor"], actor["role"], "youtube_source_added", "source", src_id, ch_name)
    background_tasks.add_task(poll_direct_source, src_id)
    return {"id": src_id, "name": ch_name, "feed_url": resolved["feed_url"], "message": f"Chaîne YouTube « {ch_name} » ajoutée."}


# =============================================================
# 6. SURVEILLANCE PAGES OFFICIELLES & PDF (DIFF TRACKER)
# =============================================================

@router.get("/monitors")
async def api_list_monitors() -> List[Dict[str, Any]]:
    def _list() -> List[Dict[str, Any]]:
        with get_db_connection() as conn:
            rows = conn.execute(
                """
                SELECT m.id, m.name, m.url, m.css_selector, m.category, m.monitor_type, m.is_active,
                       m.last_diff_summary, m.last_changed_at, m.last_checked_at, m.last_error, m.created_at,
                       (SELECT COUNT(*) FROM page_monitor_events e WHERE e.monitor_id = m.id) AS events_count
                FROM page_monitors m
                ORDER BY m.id DESC
                """
            ).fetchall()
        out = []
        for r in rows:
            d = dict(r)
            d["is_active"] = bool(d["is_active"])
            out.append(d)
        return out

    return await asyncio.to_thread(_list)


@router.post("/monitors", status_code=201)
async def api_create_monitor(payload: PageMonitorCreatePayload, background_tasks: BackgroundTasks, request: Request) -> Dict[str, Any]:
    actor = get_request_actor(request)
    try:
        await validate_external_url(payload.url)
    except SSRFError as exc:
        raise HTTPException(status_code=400, detail=f"URL refusée par le pare-feu anti-SSRF : {exc}")

    def _insert() -> int:
        with get_db_connection() as conn:
            cur = conn.execute(
                """
                INSERT INTO page_monitors (name, url, css_selector, category, monitor_type, is_active)
                VALUES (?, ?, ?, ?, ?, 1)
                """,
                (payload.name.strip(), payload.url, (payload.css_selector or "").strip() or None, payload.category, payload.monitor_type),
            )
            mid = cur.lastrowid
            conn.commit()
            return mid

    try:
        mid = await asyncio.to_thread(_insert)
    except sqlite3.IntegrityError:
        raise HTTPException(status_code=409, detail="Cette URL est déjà sous surveillance.")

    await asyncio.to_thread(record_audit_event, actor["actor"], actor["role"], "monitor_created", "monitor", mid, payload.name)
    background_tasks.add_task(check_single_page_monitor, mid)
    return {"id": mid, "name": payload.name, "url": payload.url, "message": "Surveillance créée et instantané initial lancé."}


@router.post("/monitors/{monitor_id}/check")
async def api_check_monitor_now(monitor_id: int) -> Dict[str, Any]:
    res = await check_single_page_monitor(monitor_id)
    if not res.get("ok") and res.get("error") == "Moniteur introuvable":
        raise HTTPException(status_code=404, detail="Moniteur introuvable.")
    return res


@router.get("/monitors/{monitor_id}/events")
async def api_monitor_events(monitor_id: int, limit: int = Query(default=20, ge=1, le=100)) -> List[Dict[str, Any]]:
    def _fetch() -> List[Dict[str, Any]]:
        with get_db_connection() as conn:
            rows = conn.execute(
                "SELECT id, monitor_id, diff_text, detected_pdfs_json, created_at FROM page_monitor_events WHERE monitor_id = ? ORDER BY id DESC LIMIT ?",
                (monitor_id, limit),
            ).fetchall()
        out = []
        for r in rows:
            d = dict(r)
            try:
                d["detected_pdfs"] = json.loads(d.get("detected_pdfs_json") or "[]")
            except Exception:
                d["detected_pdfs"] = []
            out.append(d)
        return out

    return await asyncio.to_thread(_fetch)


@router.patch("/monitors/{monitor_id}/toggle")
async def api_toggle_monitor(monitor_id: int) -> Dict[str, Any]:
    def _toggle() -> Optional[bool]:
        with get_db_connection() as conn:
            row = conn.execute("SELECT is_active FROM page_monitors WHERE id = ?", (monitor_id,)).fetchone()
            if not row:
                return None
            nv = 0 if row["is_active"] else 1
            conn.execute("UPDATE page_monitors SET is_active = ? WHERE id = ?", (nv, monitor_id))
            conn.commit()
            return bool(nv)

    state = await asyncio.to_thread(_toggle)
    if state is None:
        raise HTTPException(status_code=404, detail="Moniteur introuvable.")
    return {"id": monitor_id, "is_active": state}


@router.delete("/monitors/{monitor_id}")
async def api_delete_monitor(monitor_id: int) -> Dict[str, str]:
    def _del() -> bool:
        with get_db_connection() as conn:
            cur = conn.execute("DELETE FROM page_monitors WHERE id = ?", (monitor_id,))
            conn.commit()
            return cur.rowcount > 0

    if not await asyncio.to_thread(_del):
        raise HTTPException(status_code=404, detail="Moniteur introuvable.")
    return {"message": "Surveillance supprimée."}


# =============================================================
# 7. WORKFLOW ANALYSTE -> CHEF DE SERVICE, FIABILITÉ SOURCES & AUDIT
# =============================================================

@router.get("/actor/whoami")
async def api_whoami(request: Request) -> Dict[str, Any]:
    actor = get_request_actor(request)
    return {
        "actor": actor["actor"],
        "role": actor["role"],
        "is_chief": bool(actor["is_chief"]),
        "chief_pin_required": bool(actor["chief_pin_required"]),
        "via_tailscale": actor["via_tailscale"] == "true",
    }


@router.post("/actor/chief-unlock")
async def api_chief_unlock(payload: ChiefPinUnlockPayload, request: Request, response: Response) -> Dict[str, Any]:
    """Déverrouille ponctuellement le mode Chef de Service via code PIN (cookie HttpOnly signé, sans login)."""
    settings = get_settings()
    if not (settings.sdat_chief_pin or "").strip():
        raise HTTPException(
            status_code=400,
            detail="Aucun code PIN Chef (SDAT_CHIEF_PIN) n'est configuré dans .env : le mode ouvert est actif.",
        )

    client_ip = request.client.host if request.client else "unknown"
    allowed, retry_after = check_chief_pin_rate_limit(client_ip)
    if not allowed:
        raise HTTPException(
            status_code=429,
            detail=f"Trop de tentatives PIN incorrectes. Réessayez dans {retry_after} s.",
        )

    actor_info = get_request_actor(request)
    actor_name = (payload.actor_name or "").strip() or actor_info["actor"]
    if not verify_chief_pin(payload.pin):
        record_chief_pin_attempt(client_ip, success=False)
        await asyncio.to_thread(
            record_audit_event,
            actor_name,
            "analyst",
            "chief_pin_failed",
            "security",
            None,
            f"Code PIN Chef invalide depuis {client_ip}",
        )
        raise HTTPException(status_code=403, detail="Code PIN Chef de Service invalide.")

    record_chief_pin_attempt(client_ip, success=True)
    token = create_chief_session_token(actor_name)
    response.set_cookie(
        key=CHIEF_SESSION_COOKIE_NAME,
        value=token,
        httponly=True,
        samesite="lax",
        secure=(request.url.scheme == "https"),
        max_age=settings.sdat_chief_session_hours * 3600,
        path="/",
    )
    await asyncio.to_thread(
        record_audit_event,
        actor_name,
        "chief",
        "chief_pin_unlocked",
        "security",
        None,
        f"Mode Chef déverrouillé ({settings.sdat_chief_session_hours}h) depuis {client_ip}",
    )
    return {
        "unlocked": True,
        "role": "chief",
        "actor": actor_name,
        "session_hours": settings.sdat_chief_session_hours,
    }


@router.post("/actor/chief-lock")
async def api_chief_lock(request: Request, response: Response) -> Dict[str, Any]:
    """Verrouille la session Chef de Service en 1 clic et revient au mode Analyste."""
    actor = get_request_actor(request)
    response.delete_cookie(key=CHIEF_SESSION_COOKIE_NAME, path="/")
    await asyncio.to_thread(
        record_audit_event,
        actor["actor"],
        actor["role"],
        "chief_pin_locked",
        "security",
        None,
        "Mode Chef verrouillé manuellement",
    )
    return {"unlocked": False, "role": "analyst", "actor": actor["actor"]}


@router.patch("/articles/{article_id}/workflow")
async def api_article_workflow(article_id: int, payload: ArticleWorkflowPayload, request: Request) -> Dict[str, Any]:
    actor = get_request_actor(request)
    now = utc_now_iso()
    st = payload.workflow_status

    if st in ("validated", "rejected"):
        actor = require_chief_role(request, f"Tentative de passer l'article #{article_id} en '{st}'")

    def _update() -> Tuple[str, Optional[Dict[str, Any]]]:
        with get_db_connection() as conn:
            row = conn.execute(
                """
                SELECT id, title, title_fr, summary, content_clean, keyword_term, sdat_rubrique,
                       COALESCE(workflow_status, 'raw') AS workflow_status
                FROM articles WHERE id = ?
                """,
                (article_id,),
            ).fetchone()
            if not row:
                return "not_found", None

            current_st = row["workflow_status"] or "raw"
            # Empêcher un analyste d'annuler ou rétrograder une décision déjà prise par le Chef de Service
            if current_st in ("validated", "rejected") and actor["chief_pin_required"] and not actor["is_chief"]:
                return "forbidden_downgrade", None

            if st == "proposed":
                rub = row["sdat_rubrique"] or auto_classify_rubrique(
                    row["title_fr"] or row["title"] or "",
                    row["content_clean"] or row["summary"] or "",
                    row["keyword_term"] or "",
                )
                if payload.also_bookmark:
                    conn.execute(
                        """
                        UPDATE articles
                        SET workflow_status = 'proposed', proposed_by = ?, is_bookmarked = 1,
                            sdat_rubrique = ?, bulletin_included = 1
                        WHERE id = ?
                        """,
                        (actor["actor"], rub, article_id),
                    )
                else:
                    conn.execute(
                        "UPDATE articles SET workflow_status = 'proposed', proposed_by = ? WHERE id = ?",
                        (actor["actor"], article_id),
                    )
            elif st == "validated":
                rub = row["sdat_rubrique"] or auto_classify_rubrique(
                    row["title_fr"] or row["title"] or "",
                    row["content_clean"] or row["summary"] or "",
                    row["keyword_term"] or "",
                )
                conn.execute(
                    """
                    UPDATE articles
                    SET workflow_status = 'validated', validated_by = ?, validated_at = ?,
                        is_bookmarked = 1, sdat_rubrique = ?, bulletin_included = 1
                    WHERE id = ?
                    """,
                    (actor["actor"], now, rub, article_id),
                )
            elif st == "rejected":
                conn.execute(
                    """
                    UPDATE articles
                    SET workflow_status = 'rejected', validated_by = ?, validated_at = ?,
                        is_bookmarked = 0, sdat_rubrique = NULL
                    WHERE id = ?
                    """,
                    (actor["actor"], now, article_id),
                )
            else:
                conn.execute(
                    """
                    UPDATE articles
                    SET workflow_status = 'raw', proposed_by = '', validated_by = '', validated_at = NULL,
                        is_bookmarked = 0, sdat_rubrique = NULL
                    WHERE id = ?
                    """,
                    (article_id,),
                )
            conn.commit()
            return "ok", {"id": article_id, "workflow_status": st, "actor": actor["actor"]}

    status_code, res = await asyncio.to_thread(_update)
    if status_code == "not_found":
        raise HTTPException(status_code=404, detail="Article introuvable.")
    if status_code == "forbidden_downgrade":
        await asyncio.to_thread(
            record_audit_event,
            actor["actor"],
            actor["role"],
            "access_denied_chief_only",
            "article",
            article_id,
            f"Tentative analyste de rétrograder un article déjà décidé vers '{st}'",
        )
        raise HTTPException(
            status_code=403,
            detail="Seul le Chef de Service peut modifier ou annuler une dépêche déjà validée ou écartée.",
        )

    await asyncio.to_thread(
        record_audit_event,
        actor["actor"],
        actor["role"],
        f"workflow_{st}",
        "article",
        article_id,
        payload.comment or f"Statut passé à {st}",
    )
    return res or {"id": article_id, "workflow_status": st, "actor": actor["actor"]}


@router.patch("/sources/{source_id}/reliability")
async def api_update_source_reliability(source_id: int, payload: SourceReliabilityPayload, request: Request) -> Dict[str, Any]:
    actor = get_request_actor(request)
    grade = normalize_source_grade(payload.reliability_grade)

    def _upd() -> bool:
        with get_db_connection() as conn:
            cur = conn.execute("UPDATE sources SET reliability_grade = ? WHERE id = ?", (grade, source_id))
            conn.commit()
            return cur.rowcount > 0

    if not await asyncio.to_thread(_upd):
        raise HTTPException(status_code=404, detail="Source introuvable.")

    await asyncio.to_thread(
        record_audit_event, actor["actor"], actor["role"], "source_reliability_updated", "source", source_id, f"Grade OTAN -> {grade or 'non défini'}"
    )
    return {"id": source_id, "reliability_grade": grade}


@router.get("/audit-logs")
async def api_audit_logs(limit: int = Query(default=80, ge=1, le=300)) -> List[Dict[str, Any]]:
    return await asyncio.to_thread(get_recent_audit_logs, limit)
