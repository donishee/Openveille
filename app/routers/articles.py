"""
Routeur Articles, Recherche FTS5 BM25 réelle, Traduction, Notes SDAT, Cotation OTAN & Enrichissement Plein Texte.
Correctifs V6 :
- Vrai tri de pertinence BM25 FTS5 (`JOIN articles_fts ... ORDER BY bm25(articles_fts)`)
- Protection `sqlite3.OperationalError` -> fallback gracieux ou HTTP 400 propre
- Filtrage `source_id` compatible avec `engine=telegram` et `engine=web_feed`
- Désétoilage réinitialisant `sdat_rubrique = NULL` (les dépêches quittent bien le bulletin)
- Mises à jour partielles `PUT /bulletin-meta` et `PATCH /note` sans écraser les champs omis
- Worker fulltext avec `import httpx` corrigé et `safe_fetch()` anti-SSRF
"""

import asyncio
import json
import logging
import math
import sqlite3
from typing import Any, Dict, List, Optional

import httpx
from fastapi import APIRouter, BackgroundTasks, HTTPException, Query, Request
from fastapi.responses import HTMLResponse

from app.bulletin_engine import auto_classify_rubrique, render_single_article_fiche_html
from app.collector import enrich_article
from app.core.security import get_request_actor, normalize_nato_score, sanitize_safe_href
from app.database import (
    get_db_connection,
    get_priority_tag_ids,
    record_audit_event,
    sanitize_fts_query,
    utc_now_iso,
    utc_offset_iso,
)
from app.entity_engine import detect_article_entities
from app.media_manager import sanctuarize_article_media
from app.models.schemas import (
    AnalystNotePayload,
    BulletinMetaPayload,
    ReadStatePayload,
    TranslateBatchPayload,
)
from app.services.clustering import get_cluster_articles
from app.services.image_forensics import check_article_image_reuse, mark_fingerprint_generic_sync
from app.translator import translate_article_to_french, translate_articles_preview_batch_sync

logger = logging.getLogger("openveille.articles")
router = APIRouter(prefix="/api", tags=["Articles & Lecture"])


def _period_cutoff_iso(period: str, start_date: Optional[str]) -> Optional[str]:
    p = (period or "all").strip().lower()
    if p == "15m":
        return utc_offset_iso(minutes=15)
    if p == "1h":
        return utc_offset_iso(hours=1)
    if p == "8h":
        return utc_offset_iso(hours=8)
    if p == "12h":
        return utc_offset_iso(hours=12)
    if p == "24h":
        return utc_offset_iso(hours=24)
    if p == "48h":
        return utc_offset_iso(hours=48)
    if p == "7d":
        return utc_offset_iso(days=7)
    if p == "30d":
        return utc_offset_iso(days=30)
    if p.endswith("m") and p[:-1].isdigit():
        return utc_offset_iso(minutes=min(int(p[:-1]), 2880))
    if p.endswith("h") and p[:-1].isdigit():
        return utc_offset_iso(hours=min(int(p[:-1]), 720))
    if p == "custom" and start_date:
        return f"{start_date.strip()[:10]}T00:00:00+00:00"
    return None


def _query_articles_sync(
    *,
    period: str,
    start_date: Optional[str],
    end_date: Optional[str],
    keyword_id: Optional[int],
    source_id: Optional[int],
    source: Optional[str],
    folder_id: Optional[int],
    tag_id: Optional[int],
    engine: Optional[str],
    search: Optional[str],
    bookmarked_only: bool,
    unread_only: bool,
    reliability: Optional[str],
    has_note: Optional[bool],
    entity: Optional[str],
    corroborated_only: bool,
    cluster_id: Optional[str],
    page: int,
    limit: int,
) -> Dict[str, Any]:
    with get_db_connection() as conn:
        joins: List[str] = []
        where_clauses: List[str] = ["1 = 1"]
        params: List[Any] = []

        # 1. Fenêtre temporelle homogène ISO-8601 UTC
        cutoff = _period_cutoff_iso(period, start_date)
        if cutoff:
            where_clauses.append("a.published_at >= ?")
            params.append(cutoff)
        if period == "custom" and end_date:
            where_clauses.append("a.published_at <= ?")
            params.append(f"{end_date.strip()[:10]}T23:59:59+00:00")

        # 2. Mot-clé
        if keyword_id is not None:
            where_clauses.append("a.keyword_id = ?")
            params.append(keyword_id)

        # 3. Source abonnée (compatible direct, telegram ET web_feed)
        if source_id is not None:
            where_clauses.append("a.source_id = ?")
            params.append(source_id)

        # 4. Nom d'éditeur cliqué
        if source and source.strip():
            where_clauses.append("lower(a.source_name) = lower(?)")
            params.append(source.strip())

        # 5. Théâtre / Dossier
        if folder_id is not None:
            src_ids = [r[0] for r in conn.execute("SELECT source_id FROM source_folders WHERE folder_id = ?", (folder_id,)).fetchall()]
            kw_ids = [r[0] for r in conn.execute("SELECT id FROM keywords WHERE folder_id = ?", (folder_id,)).fetchall()]
            sub_or = []
            if src_ids:
                sub_or.append(f"a.source_id IN ({','.join('?' for _ in src_ids)})")
                params.extend(src_ids)
            if kw_ids:
                sub_or.append(f"a.keyword_id IN ({','.join('?' for _ in kw_ids)})")
                params.extend(kw_ids)
            if sub_or:
                where_clauses.append("(" + " OR ".join(sub_or) + ")")
            else:
                where_clauses.append("1 = 0")

        # 6. Tag
        if tag_id is not None:
            where_clauses.append("EXISTS (SELECT 1 FROM article_tags at WHERE at.article_id = a.id AND at.tag_id = ?)")
            params.append(tag_id)

        # 7. Moteur
        if engine and engine.strip():
            where_clauses.append("COALESCE(a.engine, 'google') = ?")
            params.append(engine.strip().lower())

        # 8. Favoris / Non lus
        if bookmarked_only:
            where_clauses.append("a.is_bookmarked = 1")
        if unread_only:
            where_clauses.append("a.is_read = 0")

        # 9. Cotation OTAN unifiée
        if reliability and reliability.strip():
            rel = reliability.strip().upper()
            if rel in ("GRADED", "ALL", "TRUE"):
                where_clauses.append("a.reliability_score IS NOT NULL AND trim(a.reliability_score) != ''")
            else:
                norm_rel = normalize_nato_score(rel) or rel
                where_clauses.append("upper(trim(a.reliability_score)) = ?")
                params.append(norm_rel)

        # 10. Présence note d'analyste
        if has_note is True:
            where_clauses.append("a.analyst_note IS NOT NULL AND trim(a.analyst_note) != ''")
        elif has_note is False:
            where_clauses.append("(a.analyst_note IS NULL OR trim(a.analyst_note) = '')")

        # 11. Entité stratégique
        if entity and entity.strip():
            where_clauses.append("a.detected_entities_json LIKE ?")
            params.append(f'%"{entity.strip()}"%')

        # 12. Corroboration multi-sources (via clusters persistants O(1) !)
        if corroborated_only:
            where_clauses.append(
                "a.ai_cluster_id IS NOT NULL AND EXISTS ("
                "SELECT 1 FROM event_clusters ec WHERE ec.cluster_key = a.ai_cluster_id AND ec.sources_count >= 2)"
            )
        if cluster_id and cluster_id.strip():
            where_clauses.append("a.ai_cluster_id = ?")
            params.append(cluster_id.strip())

        # 13. Recherche Plein Texte SQLite FTS5 avec vrai tri BM25
        use_fts = False
        if search and search.strip():
            fts_q = sanitize_fts_query(search.strip())
            if fts_q:
                joins.append("JOIN articles_fts ON articles_fts.rowid = a.id")
                where_clauses.append("articles_fts MATCH ?")
                params.append(fts_q)
                use_fts = True
            else:
                like_pat = f"%{search.strip()}%"
                where_clauses.append(
                    "(a.title LIKE ? OR a.summary LIKE ? OR a.content_clean LIKE ? OR a.title_fr LIKE ? OR a.content_fr LIKE ?)"
                )
                params.extend([like_pat] * 5)

        join_sql = " ".join(joins)
        where_sql = " AND ".join(where_clauses)
        order_sql = "ORDER BY bm25(articles_fts) ASC, a.published_at DESC" if use_fts else "ORDER BY a.published_at DESC"

        try:
            total_items = conn.execute(
                f"SELECT COUNT(*) FROM articles a {join_sql} WHERE {where_sql}",
                params,
            ).fetchone()[0]

            offset = (page - 1) * limit
            rows = conn.execute(
                f"""
                SELECT a.id, a.guid_hash, a.title, a.url, a.source_name, a.source_favicon,
                       a.published_at, a.summary, a.content_clean, a.image_url, a.local_image_path,
                       a.reading_time_min, a.keyword_id, a.keyword_term, a.source_id,
                       a.is_read, a.is_bookmarked, COALESCE(a.engine, 'google') AS engine,
                       a.title_fr, a.content_fr, a.translation_status, a.is_sanctuarized,
                       a.detected_entities_json, a.geo_mentions_json, a.sdat_rubrique, a.analyst_note, a.reliability_score,
                       a.workflow_status, a.proposed_by, a.validated_by, a.nato_rated_by,
                       COALESCE(a.image_recycled_flag, 0) AS image_recycled_flag,
                       COALESCE(a.ioc_count, 0) AS ioc_count,
                       a.ai_summary, a.ai_cluster_id, a.ai_rubrique_suggested, a.ai_nato_suggested,
                       COALESCE(src_meta.reliability_grade, '') AS source_reliability_grade,
                       ec.sources_count AS cluster_sources_count,
                       ec.article_count AS cluster_articles_count,
                       ec.is_weak_signal AS cluster_is_weak_signal
                FROM articles a
                {join_sql}
                LEFT JOIN sources src_meta ON src_meta.id = a.source_id
                LEFT JOIN event_clusters ec ON ec.cluster_key = a.ai_cluster_id
                WHERE {where_sql}
                {order_sql}
                LIMIT ? OFFSET ?
                """,
                [*params, limit, offset],
            ).fetchall()
        except sqlite3.OperationalError as exc:
            logger.warning(f"Requête FTS5 rejetée ({exc}), bascule LIKE.")
            raise HTTPException(status_code=400, detail=f"Syntaxe de recherche invalide : {exc}")

        art_ids = [r["id"] for r in rows]
        tags_map: Dict[int, List[Dict[str, Any]]] = {}
        if art_ids:
            ph = ",".join("?" for _ in art_ids)
            t_rows = conn.execute(
                f"""
                SELECT at.article_id, t.id, t.name, t.color, at.matched_term
                FROM article_tags at
                JOIN tags t ON at.tag_id = t.id
                WHERE at.article_id IN ({ph})
                """,
                art_ids,
            ).fetchall()
            for tr in t_rows:
                tags_map.setdefault(tr["article_id"], []).append({
                    "id": tr["id"],
                    "name": tr["name"],
                    "color": tr["color"],
                    "matched_term": tr["matched_term"],
                })

    items = []
    for r in rows:
        d = dict(r)
        d["is_read"] = bool(d["is_read"])
        d["is_bookmarked"] = bool(d["is_bookmarked"])
        d["is_sanctuarized"] = bool(d["is_sanctuarized"])
        d["image_recycled_flag"] = bool(d.get("image_recycled_flag"))
        d["url"] = sanitize_safe_href(d.get("url"))
        d["reliability_score"] = normalize_nato_score(d.get("reliability_score"))
        d["tags"] = tags_map.get(d["id"], [])
        try:
            d["entities"] = json.loads(d.get("detected_entities_json") or "[]")
        except Exception:
            d["entities"] = []
        try:
            d["geo_mentions"] = json.loads(d.get("geo_mentions_json") or "[]")
        except Exception:
            d["geo_mentions"] = []
        d["workflow_status"] = d.get("workflow_status") or "raw"
        d["corroboration_count"] = max(0, (d.get("cluster_sources_count") or 1) - 1)
        items.append(d)

    return {
        "total": total_items,
        "page": page,
        "limit": limit,
        "pages_count": max(1, math.ceil(total_items / limit)) if total_items else 1,
        "items": items,
    }


@router.get("/articles")
async def list_articles(
    period: str = Query(default="48h"),
    start_date: Optional[str] = None,
    end_date: Optional[str] = None,
    keyword_id: Optional[int] = None,
    source_id: Optional[int] = None,
    source: Optional[str] = None,
    folder_id: Optional[int] = None,
    tag_id: Optional[int] = None,
    engine: Optional[str] = None,
    search: Optional[str] = None,
    bookmarked_only: bool = False,
    unread_only: bool = False,
    reliability: Optional[str] = None,
    has_note: Optional[bool] = None,
    entity: Optional[str] = None,
    corroborated_only: bool = False,
    cluster_id: Optional[str] = None,
    page: int = Query(default=1, ge=1),
    limit: int = Query(default=48, ge=1, le=500),
) -> Dict[str, Any]:
    return await asyncio.to_thread(
        _query_articles_sync,
        period=period,
        start_date=start_date,
        end_date=end_date,
        keyword_id=keyword_id,
        source_id=source_id,
        source=source,
        folder_id=folder_id,
        tag_id=tag_id,
        engine=engine,
        search=search,
        bookmarked_only=bookmarked_only,
        unread_only=unread_only,
        reliability=reliability,
        has_note=has_note,
        entity=entity,
        corroborated_only=corroborated_only,
        cluster_id=cluster_id,
        page=page,
        limit=limit,
    )


@router.get("/articles/{article_id}")
async def get_article_detail(article_id: int, mark_read: bool = Query(default=False)) -> Dict[str, Any]:
    def _fetch() -> Optional[Dict[str, Any]]:
        with get_db_connection() as conn:
            row = conn.execute("SELECT * FROM articles WHERE id = ?", (article_id,)).fetchone()
            if not row:
                return None
            if mark_read and not row["is_read"]:
                conn.execute("UPDATE articles SET is_read = 1 WHERE id = ?", (article_id,))
                conn.commit()
            d = dict(row)
            d["is_read"] = True if mark_read else bool(d["is_read"])
            d["is_bookmarked"] = bool(d["is_bookmarked"])
            d["is_sanctuarized"] = bool(d["is_sanctuarized"])
            d["image_recycled_flag"] = bool(d.get("image_recycled_flag"))
            try:
                d["image_recycled_match"] = (
                    json.loads(d.get("image_recycled_match_json") or "null")
                    if d.get("image_recycled_match_json")
                    else None
                )
            except Exception:
                d["image_recycled_match"] = None
            d["url"] = sanitize_safe_href(d.get("url"))
            d["reliability_score"] = normalize_nato_score(d.get("reliability_score"))
            t_rows = conn.execute(
                """
                SELECT t.id, t.name, t.color, at.matched_term
                FROM article_tags at JOIN tags t ON at.tag_id = t.id
                WHERE at.article_id = ?
                """,
                (article_id,),
            ).fetchall()
            d["tags"] = [dict(tr) for tr in t_rows]
            try:
                d["entities"] = json.loads(d.get("detected_entities_json") or "[]")
            except Exception:
                d["entities"] = []
            try:
                d["geo_mentions"] = json.loads(d.get("geo_mentions_json") or "[]")
            except Exception:
                d["geo_mentions"] = []
            d["workflow_status"] = d.get("workflow_status") or "raw"
            if d.get("source_id"):
                srow = conn.execute("SELECT reliability_grade FROM sources WHERE id = ?", (d["source_id"],)).fetchone()
                d["source_reliability_grade"] = (srow["reliability_grade"] or "") if srow else ""
            else:
                srow = conn.execute("SELECT reliability_grade FROM sources WHERE name = ? LIMIT 1", (d.get("source_name") or "",)).fetchone()
                d["source_reliability_grade"] = (srow["reliability_grade"] or "") if srow else ""
            c_rows = conn.execute(
                "SELECT c.id, c.code_ref, c.title FROM case_articles ca JOIN case_files c ON c.id = ca.case_id WHERE ca.article_id = ?",
                (article_id,),
            ).fetchall()
            d["cases"] = [dict(cr) for cr in c_rows]
            ioc_rows = conn.execute(
                """
                SELECT id, ioc_type, value_raw, value_defanged, context_snippet, confidence, first_seen_at
                FROM cyber_iocs
                WHERE article_id = ?
                ORDER BY CASE confidence WHEN 'high' THEN 0 ELSE 1 END, id ASC
                """,
                (article_id,),
            ).fetchall()
            d["iocs"] = [dict(ir) for ir in ioc_rows]
            d["ioc_count"] = len(d["iocs"])
            try:
                d["exif_metadata"] = (
                    json.loads(d.get("exif_metadata_json") or "null")
                    if d.get("exif_metadata_json")
                    else None
                )
            except Exception:
                d["exif_metadata"] = None
            seal_rows = conn.execute(
                """
                SELECT id, seal_code, case_id, captured_by, bundle_sha256, media_sha256, file_size_bytes, created_at
                FROM evidence_seals
                WHERE article_id = ?
                ORDER BY created_at DESC
                """,
                (article_id,),
            ).fetchall()
            d["evidence_seals"] = [dict(sr) for sr in seal_rows]
        d["corroborated_articles"] = get_cluster_articles(d.get("ai_cluster_id") or "", exclude_article_id=article_id)
        return d

    res = await asyncio.to_thread(_fetch)
    if not res:
        raise HTTPException(status_code=404, detail="Article introuvable.")
    return res


@router.patch("/articles/{article_id}/read")
async def set_article_read(article_id: int, payload: ReadStatePayload) -> Dict[str, Any]:
    with get_db_connection() as conn:
        cur = conn.cursor()
        cur.execute("UPDATE articles SET is_read = ? WHERE id = ?", (1 if payload.is_read else 0, article_id))
        if cur.rowcount == 0:
            raise HTTPException(status_code=404, detail="Article introuvable.")
        conn.commit()
    return {"id": article_id, "is_read": payload.is_read}


@router.post("/articles/{article_id}/bookmark")
async def toggle_bookmark(
    article_id: int,
    background_tasks: BackgroundTasks,
    request: Request,
) -> Dict[str, Any]:
    """
    Action unique unifiée « Revue SDAT » :
    - Retenir (`is_bookmarked = 1`) : classe en rubrique, sanctuarise le média et synchronise
      automatiquement le Circuit SDAT vers `workflow_status = 'proposed'` (en préservant `'validated'`).
    - Retirer (`is_bookmarked = 0`) : remet `sdat_rubrique = NULL` et `workflow_status = 'raw'`
      (protégé par le verrou Chef de Service si déjà validé avec PIN actif).
    """
    actor = get_request_actor(request)
    with get_db_connection() as conn:
        row = conn.execute(
            """
            SELECT id, title, title_fr, summary, content_clean, keyword_term, image_url,
                   is_bookmarked, sdat_rubrique, COALESCE(workflow_status, 'raw') AS workflow_status
            FROM articles WHERE id = ?
            """,
            (article_id,),
        ).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Article introuvable.")

        current_wf = row["workflow_status"] or "raw"
        new_state = 0 if row["is_bookmarked"] else 1
        if new_state == 1:
            if current_wf == "rejected" and actor["chief_pin_required"] and not actor["is_chief"]:
                raise HTTPException(
                    status_code=403,
                    detail="Seul le Chef de Service peut réintégrer une dépêche préalablement écartée.",
                )
            rub = row["sdat_rubrique"] or auto_classify_rubrique(
                row["title_fr"] or row["title"] or "",
                row["content_clean"] or row["summary"] or "",
                row["keyword_term"] or "",
            )
            # En mode Administrateur complet (ou Chef déverrouillé), retenir une dépêche
            # la valide directement pour la Revue SDAT en 1 clic (zéro double validation).
            # En mode multi-rôles (Analyste), elle passe en 'proposed' en attente du Chef.
            now_iso = utc_now_iso()
            if actor["is_chief"]:
                next_wf = "validated"
                conn.execute(
                    """
                    UPDATE articles
                    SET is_bookmarked = 1, sdat_rubrique = ?, bulletin_included = 1,
                        workflow_status = 'validated',
                        proposed_by = CASE WHEN COALESCE(proposed_by, '') = '' THEN ? ELSE proposed_by END,
                        validated_by = ?, validated_at = ?
                    WHERE id = ?
                    """,
                    (rub, actor["actor"], actor["actor"], now_iso, article_id),
                )
            else:
                next_wf = "validated" if current_wf == "validated" else "proposed"
                if next_wf == "validated":
                    conn.execute(
                        "UPDATE articles SET is_bookmarked = 1, sdat_rubrique = ?, bulletin_included = 1 WHERE id = ?",
                        (rub, article_id),
                    )
                else:
                    conn.execute(
                        """
                        UPDATE articles
                        SET is_bookmarked = 1, sdat_rubrique = ?, bulletin_included = 1,
                            workflow_status = 'proposed', proposed_by = ?,
                            validated_by = CASE WHEN workflow_status = 'rejected' THEN '' ELSE validated_by END,
                            validated_at = CASE WHEN workflow_status = 'rejected' THEN NULL ELSE validated_at END
                        WHERE id = ?
                        """,
                        (rub, actor["actor"], article_id),
                    )
            conn.commit()
            background_tasks.add_task(sanctuarize_article_media, article_id, row["image_url"])
        else:
            if current_wf == "validated" and actor["chief_pin_required"] and not actor["is_chief"]:
                raise HTTPException(
                    status_code=403,
                    detail="Seul le Chef de Service peut retirer de la Revue une dépêche déjà validée.",
                )
            next_wf = "raw"
            conn.execute(
                """
                UPDATE articles
                SET is_bookmarked = 0, sdat_rubrique = NULL,
                    workflow_status = 'raw', proposed_by = '', validated_by = '', validated_at = NULL
                WHERE id = ?
                """,
                (article_id,),
            )
            conn.commit()

    audit_action = (
        "workflow_validated" if (new_state == 1 and next_wf == "validated")
        else "workflow_proposed" if new_state == 1
        else "workflow_raw"
    )
    await asyncio.to_thread(
        record_audit_event,
        actor["actor"],
        actor["role"],
        audit_action,
        "article",
        article_id,
        f"Revue SDAT ({'retenu' if new_state else 'retiré'})",
    )

    return {
        "id": article_id,
        "is_bookmarked": bool(new_state),
        "workflow_status": next_wf,
        "message": (
            "Retenu pour la Revue de Presse SDAT."
            if (new_state and next_wf == "validated")
            else "Retenu et proposé à la Revue de Presse SDAT."
            if new_state
            else "Retiré de la Revue de Presse SDAT."
        ),
    }


@router.post("/articles/mark-all-read")
async def mark_all_read(
    keyword_id: Optional[int] = None,
    folder_id: Optional[int] = None,
    source_id: Optional[int] = None,
) -> Dict[str, Any]:
    def _mark() -> int:
        with get_db_connection() as conn:
            cur = conn.cursor()
            if source_id is not None:
                cur.execute("UPDATE articles SET is_read = 1 WHERE is_read = 0 AND source_id = ?", (source_id,))
            elif keyword_id is not None:
                cur.execute("UPDATE articles SET is_read = 1 WHERE is_read = 0 AND keyword_id = ?", (keyword_id,))
            elif folder_id is not None:
                cur.execute(
                    """
                    UPDATE articles SET is_read = 1
                    WHERE is_read = 0 AND (
                        source_id IN (SELECT source_id FROM source_folders WHERE folder_id = ?)
                        OR keyword_id IN (SELECT id FROM keywords WHERE folder_id = ?)
                    )
                    """,
                    (folder_id, folder_id),
                )
            else:
                cur.execute("UPDATE articles SET is_read = 1 WHERE is_read = 0")
            cnt = cur.rowcount
            conn.commit()
            return cnt

    updated = await asyncio.to_thread(_mark)
    return {"updated_count": updated, "message": f"{updated} dépêche(s) marquée(s) comme lue(s)."}


@router.post("/articles/translate-batch")
async def translate_batch(
    payload: TranslateBatchPayload,
    title_only: bool = Query(default=True),
) -> Dict[str, Any]:
    """
    Traduit un lot d'aperçus visibles sur le Desk (titre + chapô 300 car. par défaut, `title_only=True`)
    via un appel HTTP multi-q groupé par langue (jusqu'à 12 cartes en ~2-3s sans HTTP 429).
    """
    if title_only:
        translated = await asyncio.to_thread(translate_articles_preview_batch_sync, payload.article_ids)
        return {"count": len(translated), "items": translated}

    sem = asyncio.Semaphore(2)

    async def _one(aid: int) -> Dict[str, Any]:
        async with sem:
            return await asyncio.to_thread(translate_article_to_french, aid, False, False)

    results = await asyncio.gather(*(_one(aid) for aid in payload.article_ids), return_exceptions=True)
    translated = [
        r
        for r in results
        if isinstance(r, dict)
        and not r.get("error")
        and r.get("status") in ("completed", "title_only", "french_native")
    ]
    return {"count": len(translated), "items": translated}


@router.post("/articles/{article_id}/translate")
async def translate_single_article(article_id: int, force: bool = Query(default=False)) -> Dict[str, Any]:
    res = await asyncio.to_thread(translate_article_to_french, article_id, force)
    if res.get("error"):
        raise HTTPException(status_code=404, detail=res["error"])
    return res


@router.post("/articles/{article_id}/sanctuarize")
async def sanctuarize_single(article_id: int) -> Dict[str, Any]:
    local_url = await sanctuarize_article_media(article_id)
    return {"article_id": article_id, "local_image_path": local_url, "sanctuarized": True}


@router.put("/articles/{article_id}/bulletin-meta")
async def update_article_bulletin_meta(article_id: int, payload: BulletinMetaPayload) -> Dict[str, Any]:
    """Mise à jour partielle sûre : n'écrase jamais les champs non fournis dans la requête."""
    updates = []
    params: List[Any] = []
    for col in (
        "sdat_rubrique",
        "bulletin_order",
        "bulletin_title_override",
        "bulletin_summary_override",
        "bulletin_included",
        "analyst_note",
        "reliability_score",
    ):
        if col in payload.model_fields_set:
            val = getattr(payload, col)
            updates.append(f"{col} = ?")
            params.append(val)

    if not updates:
        return {"id": article_id, "updated": False}

    with get_db_connection() as conn:
        cur = conn.cursor()
        cur.execute(f"UPDATE articles SET {', '.join(updates)} WHERE id = ?", [*params, article_id])
        if cur.rowcount == 0:
            raise HTTPException(status_code=404, detail="Article introuvable.")
        conn.commit()
    return {"id": article_id, "updated": True}


@router.patch("/articles/{article_id}/note")
async def update_analyst_note(article_id: int, payload: AnalystNotePayload, request: Request) -> Dict[str, Any]:
    """Mise à jour partielle sûre de la note SDAT et/ou de la cotation OTAN (STANAG 2022)."""
    actor = get_request_actor(request)
    updates = []
    params: List[Any] = []
    if "analyst_note" in payload.model_fields_set and payload.analyst_note is not None:
        updates.append("analyst_note = ?")
        params.append(payload.analyst_note.strip())
    if "reliability_score" in payload.model_fields_set and payload.reliability_score is not None:
        updates.append("reliability_score = ?")
        params.append(payload.reliability_score)
        updates.append("nato_rated_by = ?")
        params.append(actor["actor"])

    if not updates:
        return {"id": article_id, "updated": False}

    with get_db_connection() as conn:
        cur = conn.cursor()
        cur.execute(f"UPDATE articles SET {', '.join(updates)} WHERE id = ?", [*params, article_id])
        if cur.rowcount == 0:
            raise HTTPException(status_code=404, detail="Article introuvable.")
        conn.commit()
    await asyncio.to_thread(
        record_audit_event,
        actor["actor"],
        actor["role"],
        "article_qualified",
        "article",
        article_id,
        f"OTAN={payload.reliability_score or '-'}",
    )
    return {"id": article_id, "updated": True, "reliability_score": payload.reliability_score, "rated_by": actor["actor"]}


@router.get("/articles/{article_id}/fiche", response_class=HTMLResponse)
async def get_article_fiche(article_id: int) -> HTMLResponse:
    html_doc = await asyncio.to_thread(render_single_article_fiche_html, article_id)
    if html_doc is None:
        raise HTTPException(status_code=404, detail="Fiche introuvable : article inexistant.")
    return HTMLResponse(content=html_doc)


@router.post("/articles/{article_id}/extract-fulltext")
async def extract_article_fulltext(article_id: int) -> Dict[str, Any]:
    with get_db_connection() as conn:
        row = conn.execute(
            "SELECT id, title, url, summary, content_clean, image_url FROM articles WHERE id = ?",
            (article_id,),
        ).fetchone()
    if not row:
        raise HTTPException(status_code=404, detail="Article introuvable.")

    content_clean, image_url, final_url, read_min = await enrich_article(
        row["url"], row["summary"] or "", row["image_url"] or ""
    )
    from app.services.geo_engine import detect_article_geolocations

    has_better = len(content_clean or "") > len(row["content_clean"] or "") + 40
    entities_json = detect_article_entities(row["title"] or "", content_clean or row["content_clean"] or "")
    geo_json = detect_article_geolocations(row["title"] or "", content_clean or row["content_clean"] or "")

    with get_db_connection() as conn:
        conn.execute(
            """
            UPDATE articles
            SET content_clean = CASE WHEN ? THEN ? ELSE content_clean END,
                image_url = COALESCE(NULLIF(?, ''), image_url),
                original_resolved_url = COALESCE(NULLIF(?, ''), original_resolved_url),
                reading_time_min = ?,
                detected_entities_json = ?,
                geo_mentions_json = ?,
                fulltext_attempts = COALESCE(fulltext_attempts, 0) + 1,
                fulltext_resolved_at = ?
            WHERE id = ?
            """,
            (
                1 if has_better else 0,
                content_clean,
                image_url or "",
                final_url or "",
                read_min,
                entities_json,
                geo_json,
                utc_now_iso(),
                article_id,
            ),
        )
        conn.commit()

    # Retraduire si le texte intégral vient d'être enrichi
    tr = await asyncio.to_thread(translate_article_to_french, article_id, has_better)
    return {
        "id": article_id,
        "enriched": has_better,
        "content_clean": content_clean if has_better else row["content_clean"],
        "title_fr": tr.get("title_fr"),
        "content_fr": tr.get("content_fr"),
        "image_url": image_url or row["image_url"],
        "original_resolved_url": final_url,
    }


async def process_background_fulltext_batch(limit: int = 12) -> Dict[str, Any]:
    """
    Worker de fond pour résoudre les articles Google News / résumés tronqués.
    CORRECTION V6 : `httpx` importé proprement + tags prioritaires résolus dynamiquement (fin du `506`).
    """
    cutoff = utc_offset_iso(hours=48)
    with get_db_connection() as conn:
        prio_ids = get_priority_tag_ids(conn)
        prio_sql = ",".join(str(i) for i in prio_ids) if prio_ids else "-1"
        rows = conn.execute(
            f"""
            SELECT id, title, url, summary, content_clean, image_url, COALESCE(fulltext_attempts, 0) AS attempts
            FROM articles
            WHERE published_at >= ?
              AND COALESCE(fulltext_attempts, 0) < 2
              AND (content_clean IS NULL OR length(content_clean) < 260)
            ORDER BY
              is_bookmarked DESC,
              EXISTS (SELECT 1 FROM article_tags at WHERE at.article_id = articles.id AND at.tag_id IN ({prio_sql})) DESC,
              published_at DESC
            LIMIT ?
            """,
            (cutoff, limit),
        ).fetchall()

    processed = 0
    enriched_cnt = 0
    for r in rows:
        art_id = r["id"]
        attempts = int(r["attempts"]) + 1
        try:
            content_clean, image_url, final_url, read_min = await enrich_article(
                r["url"], r["summary"] or "", r["image_url"] or ""
            )
            has_better = len(content_clean or "") > len(r["content_clean"] or "") + 50
            entities_json = detect_article_entities(r["title"] or "", content_clean or "")
            with get_db_connection() as db:
                db.execute(
                    """
                    UPDATE articles
                    SET content_clean = CASE WHEN ? THEN ? ELSE content_clean END,
                        image_url = COALESCE(NULLIF(?, ''), image_url),
                        original_resolved_url = COALESCE(NULLIF(?, ''), original_resolved_url),
                        reading_time_min = ?,
                        detected_entities_json = ?,
                        fulltext_attempts = ?,
                        fulltext_resolved_at = ?
                    WHERE id = ?
                    """,
                    (
                        1 if has_better else 0,
                        content_clean,
                        image_url or "",
                        final_url or "",
                        read_min,
                        entities_json,
                        attempts,
                        utc_now_iso() if has_better else None,
                        art_id,
                    ),
                )
                db.commit()
            processed += 1
            if has_better:
                enriched_cnt += 1
                await asyncio.to_thread(translate_article_to_french, art_id, True)
            await asyncio.sleep(1.0)
        except httpx.HTTPStatusError as e_http:
            if e_http.response.status_code == 429:
                logger.warning("Fulltext batch : HTTP 429 détecté, pause du lot.")
                break
        except Exception as exc:
            logger.debug(f"Erreur fulltext batch #{art_id}: {exc}")
            with get_db_connection() as db:
                db.execute("UPDATE articles SET fulltext_attempts = ? WHERE id = ?", (attempts, art_id))
                db.commit()
            processed += 1

    return {"processed": processed, "enriched": enriched_cnt}


@router.post("/admin/resolve-fulltext-batch")
async def trigger_fulltext_batch(limit: int = Query(default=12, ge=1, le=40)) -> Dict[str, Any]:
    return await process_background_fulltext_batch(limit=limit)


@router.post("/articles/{article_id}/check-image-reuse")
async def check_article_image_reuse_route(article_id: int) -> Dict[str, Any]:
    """Analyse l'image d'une dépêche (dHash 64-bit) pour détecter un recyclage ancien >= 7 jours (T4.1)."""
    res = await check_article_image_reuse(article_id)
    if not res.get("ok"):
        raise HTTPException(status_code=400, detail=res.get("error") or "Analyse dHash impossible.")
    return res


@router.post("/media/fingerprints/{fingerprint_id}/mark-generic")
async def mark_fingerprint_generic_route(fingerprint_id: int) -> Dict[str, Any]:
    """Marque une empreinte photo comme logo générique d'agence/site afin d'éliminer tout faux positif."""
    res = await asyncio.to_thread(mark_fingerprint_generic_sync, fingerprint_id)
    if not res.get("found"):
        raise HTTPException(status_code=404, detail="Empreinte média introuvable.")
    return res
