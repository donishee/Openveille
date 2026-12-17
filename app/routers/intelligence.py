"""Routeur Intelligence : Cockpit SITREP, Tendances Multi-Jours, Clusters Persistants & Fiches Cibles/Entités."""

import asyncio
import json
from collections import Counter
from typing import Any, Dict, List

from fastapi import APIRouter, HTTPException, Query

from app.database import (
    add_entity_alias,
    delete_entity_alias,
    get_db_connection,
    get_entity_aliases,
    get_priority_tag_ids,
    utc_offset_iso,
)
from app.entity_engine import (
    detect_article_entities,
    get_entity_dossier,
    get_entity_matcher,
    list_canonical_entities_summary,
)
from app.models.schemas import CreateEntityAliasPayload, EntityWatchRuleUpsertPayload
from app.routers.keywords_theaters import _list_folders_sync
from app.services.clustering import (
    get_multiday_trends,
    get_recent_clusters,
    rebuild_recent_clusters,
)
from app.services.entity_alerts import (
    delete_entity_watch_rule_sync,
    evaluate_entity_watch_rules,
    list_entity_watch_rules_sync,
    upsert_entity_watch_rule_sync,
)

router = APIRouter(prefix="/api", tags=["Intelligence, SITREP & Entités"])


def _build_sitrep_sync(hours: int) -> Dict[str, Any]:
    cutoff = utc_offset_iso(hours=hours)
    with get_db_connection() as conn:
        kpis = conn.execute(
            """
            SELECT
                COUNT(*) AS total_period,
                SUM(CASE WHEN is_bookmarked = 1 THEN 1 ELSE 0 END) AS bookmarked_period,
                SUM(CASE WHEN reliability_score IS NOT NULL AND trim(reliability_score) != '' THEN 1 ELSE 0 END) AS graded_period,
                SUM(CASE WHEN engine = 'telegram' THEN 1 ELSE 0 END) AS telegram_period,
                SUM(CASE WHEN engine = 'web_feed' THEN 1 ELSE 0 END) AS web_feed_period
            FROM articles
            WHERE published_at >= ?
            """,
            (cutoff,),
        ).fetchone()

        prio_ids = get_priority_tag_ids(conn)
        prio_alerts: List[Dict[str, Any]] = []
        if prio_ids:
            ph = ",".join("?" for _ in prio_ids)
            a_rows = conn.execute(
                f"""
                SELECT a.id, a.title, a.title_fr, a.source_name, a.published_at, a.engine,
                       a.reliability_score, t.name AS tag_name, t.color AS tag_color, at.matched_term
                FROM articles a
                JOIN article_tags at ON a.id = at.article_id
                JOIN tags t ON at.tag_id = t.id
                WHERE a.published_at >= ? AND t.id IN ({ph})
                ORDER BY a.published_at DESC
                LIMIT 25
                """,
                [cutoff, *prio_ids],
            ).fetchall()
            prio_alerts = [
                {
                    "id": r["id"],
                    "title": r["title_fr"] or r["title"],
                    "source_name": r["source_name"],
                    "published_at": r["published_at"],
                    "engine": r["engine"],
                    "reliability_score": r["reliability_score"] or "",
                    "tag_name": r["tag_name"],
                    "tag_color": r["tag_color"],
                    "matched_term": r["matched_term"],
                }
                for r in a_rows
            ]

        ent_rows = conn.execute(
            """
            SELECT detected_entities_json
            FROM articles
            WHERE published_at >= ? AND detected_entities_json IS NOT NULL AND detected_entities_json != '[]'
            """,
            (cutoff,),
        ).fetchall()

    ent_counter: Counter = Counter()
    ent_meta: Dict[str, Dict[str, str]] = {}
    for er in ent_rows:
        try:
            ents = json.loads(er["detected_entities_json"] or "[]")
        except Exception:
            continue
        if not isinstance(ents, list):
            continue
        seen = set()
        for e in ents:
            if not isinstance(e, dict) or not e.get("name"):
                continue
            name = e["name"]
            if name in seen:
                continue
            seen.add(name)
            ent_counter[name] += 1
            ent_meta[name] = {"category": e.get("category", "Entité"), "color": e.get("color", "#3b82f6")}

    top_entities = [
        {
            "name": name,
            "count": cnt,
            "category": ent_meta[name]["category"],
            "color": ent_meta[name]["color"],
        }
        for name, cnt in ent_counter.most_common(16)
    ]

    folders = _list_folders_sync()
    theaters_pressure = [
        {
            "id": f["id"],
            "name": f["name"],
            "icon": f["icon"],
            "count_24h": f["count_24h"],
            "count_48h": f["count_48h"],
            "articles_count": f["articles_count"],
            "unread_count": f["unread_count"],
        }
        for f in folders
    ]
    theaters_pressure.sort(key=lambda x: (-x["count_24h"], -x["articles_count"]))

    clusters = get_recent_clusters(hours=hours, min_sources=2, limit=20)
    trends = get_multiday_trends(days=14)

    return {
        "period_hours": hours,
        "kpis": {
            "total_period": kpis["total_period"] or 0,
            "priority_alerts_count": len(prio_alerts),
            "clusters_count": len(clusters),
            "bookmarked_period": kpis["bookmarked_period"] or 0,
            "graded_period": kpis["graded_period"] or 0,
            "telegram_period": kpis["telegram_period"] or 0,
            "web_feed_period": kpis["web_feed_period"] or 0,
            "weak_signals_count": len(trends.get("weak_signals", [])),
        },
        "theaters_pressure": theaters_pressure,
        "top_entities": top_entities,
        "clusters": clusters,
        "priority_alerts": prio_alerts,
        "trends": trends,
    }


@router.get("/sitrep")
async def get_sitrep(hours: int = Query(default=24, ge=1, le=168)) -> Dict[str, Any]:
    return await asyncio.to_thread(_build_sitrep_sync, hours)


@router.get("/sitrep/trends")
async def get_trends(days: int = Query(default=14, ge=3, le=60)) -> Dict[str, Any]:
    return await asyncio.to_thread(get_multiday_trends, days)


@router.post("/clusters/rebuild")
async def trigger_cluster_rebuild(hours: int = Query(default=72, ge=12, le=240)) -> Dict[str, Any]:
    return await asyncio.to_thread(rebuild_recent_clusters, hours)


# -------------------------------------------------------------
# ENTITÉS STRATÉGIQUES & FICHES CIBLES (V6)
# -------------------------------------------------------------

@router.get("/entities/aliases")
async def list_entity_aliases_route() -> List[Dict[str, Any]]:
    return await asyncio.to_thread(get_entity_aliases)


@router.post("/entities/aliases", status_code=201)
async def create_entity_alias_route(payload: CreateEntityAliasPayload) -> Dict[str, Any]:
    item = await asyncio.to_thread(
        add_entity_alias,
        payload.canonical_name,
        payload.alias,
        payload.category,
        payload.color,
        payload.entity_role,
        payload.description,
    )
    get_entity_matcher().reload()
    return item


@router.delete("/entities/aliases/{alias_id}")
async def delete_entity_alias_route(alias_id: int) -> Dict[str, str]:
    ok = await asyncio.to_thread(delete_entity_alias, alias_id)
    if not ok:
        raise HTTPException(status_code=404, detail="Alias d'entité introuvable.")
    get_entity_matcher().reload()
    return {"message": "Alias supprimé."}


@router.post("/entities/reindex")
async def reindex_entities_route(limit: int = Query(default=1500, ge=1, le=5000)) -> Dict[str, Any]:
    """Réindexe les entités sur VO + VF sans bloquer la boucle événementielle."""
    def _reindex() -> int:
        get_entity_matcher().reload()
        with get_db_connection() as conn:
            rows = conn.execute(
                """
                SELECT id, title, summary, content_clean, title_fr, content_fr
                FROM articles
                ORDER BY published_at DESC
                LIMIT ?
                """,
                (limit,),
            ).fetchall()
            updated = 0
            for r in rows:
                ents_json = detect_article_entities(
                    r["title"] or "",
                    r["content_clean"] or r["summary"] or "",
                    title_fr=r["title_fr"],
                    content_fr=r["content_fr"],
                )
                conn.execute("UPDATE articles SET detected_entities_json = ? WHERE id = ?", (ents_json, r["id"]))
                updated += 1
            conn.commit()
            return updated

    count = await asyncio.to_thread(_reindex)
    return {"reindexed_count": count, "message": f"{count} dépêche(s) réindexée(s) avec le moteur NER Unicode."}


@router.get("/entities/directory")
async def list_entities_directory(days: int = Query(default=14, ge=1, le=90)) -> List[Dict[str, Any]]:
    return await asyncio.to_thread(list_canonical_entities_summary, days)


@router.get("/entities/watch-rules")
async def list_entity_watch_rules_route() -> List[Dict[str, Any]]:
    """Liste les règles de surveillance par cible enrichies des métriques 24h et vélocité 14j (T2.2)."""
    return await asyncio.to_thread(list_entity_watch_rules_sync)


@router.put("/entities/watch-rules")
async def upsert_entity_watch_rule_route(payload: EntityWatchRuleUpsertPayload) -> Dict[str, Any]:
    """Crée ou met à jour une règle de surveillance de pic par cible (corps JSON compatible avec '/')."""
    rule = await asyncio.to_thread(
        upsert_entity_watch_rule_sync,
        canonical_name=payload.canonical_name,
        is_active=payload.is_active,
        min_mentions_24h=payload.min_mentions_24h,
        min_velocity_ratio=payload.min_velocity_ratio,
        min_distinct_sources=payload.min_distinct_sources,
        cooldown_hours=payload.cooldown_hours,
        channel_ids=payload.channel_ids,
    )
    return {"saved": True, "rule": rule}


@router.delete("/entities/watch-rules/{rule_id}")
async def delete_entity_watch_rule_route(rule_id: int) -> Dict[str, str]:
    ok = await asyncio.to_thread(delete_entity_watch_rule_sync, rule_id)
    if not ok:
        raise HTTPException(status_code=404, detail="Règle de surveillance cible introuvable.")
    return {"message": "Règle de surveillance cible supprimée."}


@router.post("/entities/watch-rules/evaluate")
async def evaluate_entity_watch_rules_route(dry_run: bool = Query(default=False)) -> Dict[str, Any]:
    """Évalue immédiatement les pics sur les cibles surveillées (mode simulation `dry_run=true` supporté)."""
    return await evaluate_entity_watch_rules(dry_run=dry_run)


@router.get("/entities/dossier")
async def get_entity_dossier_query_route(
    name: str = Query(..., min_length=1, max_length=120),
    days: int = Query(default=14, ge=3, le=60),
) -> Dict[str, Any]:
    """Point d'entrée recommandé pour les fiches cibles (compatible avec les noms contenant '/')."""
    dossier = await asyncio.to_thread(get_entity_dossier, name.strip(), days)
    if not dossier:
        raise HTTPException(status_code=404, detail=f"Cible '{name}' introuvable.")
    return dossier


@router.get("/entities/{canonical_name:path}/dossier")
async def get_entity_dossier_route(
    canonical_name: str,
    days: int = Query(default=14, ge=3, le=60),
) -> Dict[str, Any]:
    dossier = await asyncio.to_thread(get_entity_dossier, canonical_name, days)
    if not dossier:
        raise HTTPException(status_code=404, detail=f"Cible '{canonical_name}' introuvable.")
    return dossier
