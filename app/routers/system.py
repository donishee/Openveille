"""Routeur Santé, Statistiques consolidées, Synchronisation & Maintenance."""

import asyncio
import os
from typing import Any, Dict, Optional

from fastapi import APIRouter, BackgroundTasks, Query, Request

from app.collector import (
    run_sync_all_active_keywords,
    sanctuary_french_articles_in_db,
    sanitize_existing_articles_in_db,
)
from app.core.config import get_settings
from app.core.security import require_chief_role
from app.database import (
    backup_database,
    get_db_connection,
    purge_old_articles,
    utc_now_iso,
    utc_offset_iso,
    vacuum_database,
)
from app.media_manager import cleanup_orphan_media
from app.translator import get_translation_stats_sync, reset_failed_translations_sync

router = APIRouter(prefix="/api", tags=["Système & Maintenance"])


@router.get("/health")
async def health_check() -> Dict[str, Any]:
    settings = get_settings()
    return {
        "status": "ok",
        "version": settings.app_version,
        "timestamp": utc_now_iso(),
    }


def _compute_stats_sync() -> Dict[str, Any]:
    """Calcule l'ensemble des statistiques en seulement 3 requêtes SQL agrégées (vs 19 en V5)."""
    c15m = utc_offset_iso(minutes=15)
    c1h = utc_offset_iso(hours=1)
    c8h = utc_offset_iso(hours=8)
    c24h = utc_offset_iso(hours=24)
    c48h = utc_offset_iso(hours=48)
    c7d = utc_offset_iso(days=7)
    c30d = utc_offset_iso(days=30)

    with get_db_connection() as conn:
        agg = conn.execute(
            """
            SELECT
                COUNT(*) AS total,
                SUM(CASE WHEN is_read = 0 THEN 1 ELSE 0 END) AS unread_total,
                SUM(CASE WHEN is_bookmarked = 1 THEN 1 ELSE 0 END) AS bookmarked_count,
                SUM(CASE WHEN published_at >= ? THEN 1 ELSE 0 END) AS a_15m,
                SUM(CASE WHEN published_at >= ? THEN 1 ELSE 0 END) AS a_1h,
                SUM(CASE WHEN published_at >= ? THEN 1 ELSE 0 END) AS a_8h,
                SUM(CASE WHEN published_at >= ? THEN 1 ELSE 0 END) AS a_24h,
                SUM(CASE WHEN published_at >= ? THEN 1 ELSE 0 END) AS a_48h,
                SUM(CASE WHEN published_at >= ? THEN 1 ELSE 0 END) AS a_7d,
                SUM(CASE WHEN published_at >= ? THEN 1 ELSE 0 END) AS a_30d,
                MAX(created_at) AS last_article_at
            FROM articles
            """,
            (c15m, c1h, c8h, c24h, c48h, c7d, c30d),
        ).fetchone()

        eng_rows = conn.execute(
            "SELECT COALESCE(engine, 'google') AS eng, COUNT(*) AS cnt FROM articles GROUP BY eng"
        ).fetchall()
        by_engine = {r["eng"]: r["cnt"] for r in eng_rows}

        meta = conn.execute("""
            SELECT
                (SELECT COUNT(*) FROM keywords WHERE is_active = 1) AS keywords_active,
                (SELECT COUNT(*) FROM sources WHERE is_active = 1) AS sources_active,
                (SELECT COUNT(*) FROM sources) AS sources_total,
                (SELECT COUNT(*) FROM sources WHERE is_active = 1 AND COALESCE(consecutive_errors, 0) >= 5) AS sources_failing_count,
                (SELECT COUNT(*) FROM sources WHERE is_active = 1 AND health_status = 'auto_healed') AS sources_auto_healed_count,
                (SELECT MAX(last_synced_at) FROM keywords) AS last_kw_sync,
                (SELECT MAX(last_polled_at) FROM sources) AS last_src_sync
        """).fetchone()

    last_sync = max(filter(None, [meta["last_kw_sync"], meta["last_src_sync"]]), default=None)
    return {
        "articles_15m": agg["a_15m"] or 0,
        "articles_1h": agg["a_1h"] or 0,
        "articles_8h": agg["a_8h"] or 0,
        "articles_24h": agg["a_24h"] or 0,
        "articles_48h": agg["a_48h"] or 0,
        "articles_7d": agg["a_7d"] or 0,
        "articles_30d": agg["a_30d"] or 0,
        "articles_total": agg["total"] or 0,
        "unread_count": agg["unread_total"] or 0,
        "bookmarked_count": agg["bookmarked_count"] or 0,
        "keywords_active": meta["keywords_active"] or 0,
        "sources_active": meta["sources_active"] or 0,
        "sources_total": meta["sources_total"] or 0,
        "sources_failing_count": meta["sources_failing_count"] or 0,
        "sources_auto_healed_count": meta["sources_auto_healed_count"] or 0,
        "last_sync": last_sync,
        "by_engine": {
            "google": by_engine.get("google", 0),
            "bing": by_engine.get("bing", 0),
            "yahoo": by_engine.get("yahoo", 0),
            "gdelt": by_engine.get("gdelt", 0),
            "telegram": by_engine.get("telegram", 0),
            "direct": by_engine.get("direct", 0),
            "web_feed": by_engine.get("web_feed", 0),
            "rss_regional": by_engine.get("rss_regional", 0),
            "youtube": by_engine.get("youtube", 0),
            "page_monitor": by_engine.get("page_monitor", 0),
            "audio_transcript": by_engine.get("audio_transcript", 0),
        },
        "translation": get_translation_stats_sync(),
    }


@router.get("/stats")
async def get_stats() -> Dict[str, Any]:
    return await asyncio.to_thread(_compute_stats_sync)


@router.post("/sync", status_code=202)
async def trigger_global_sync(background_tasks: BackgroundTasks) -> Dict[str, str]:
    background_tasks.add_task(run_sync_all_active_keywords)
    return {
        "message": "Synchronisation multi-sources (RSS, Web Feeds, Telegram, 4 moteurs) lancée en arrière-plan.",
        "status": "processing",
    }


@router.post("/backup")
async def trigger_manual_backup() -> Dict[str, Any]:
    backup_path = await asyncio.to_thread(backup_database, True)
    return {
        "message": "Sauvegarde SQLite à chaud réussie.",
        "backup_file": os.path.basename(backup_path),
    }


@router.post("/purge")
async def trigger_manual_purge(
    request: Request,
    hours: int = Query(default=48, ge=1, le=8760),
    qualified_days: Optional[int] = Query(default=None, ge=1, le=3650),
) -> Dict[str, Any]:
    require_chief_role(request, "Purge manuelle des articles")
    deleted = await asyncio.to_thread(purge_old_articles, hours, qualified_days)
    return {
        "message": f"Purge effectuée : {deleted} article(s) supprimé(s) (favoris préservés).",
        "deleted_count": deleted,
    }


@router.post("/admin/purge-retention")
async def trigger_retention_purge(request: Request) -> Dict[str, Any]:
    require_chief_role(request, "Exécution manuelle de la rétention")
    deleted = await asyncio.to_thread(purge_old_articles)
    return {"message": f"Rétention appliquée : {deleted} article(s) purgé(s).", "deleted_count": deleted}


@router.post("/admin/translation/retry-failed")
async def retry_failed_translations_route(request: Request) -> Dict[str, Any]:
    require_chief_role(request, "Réinitialisation des traductions en échec")
    reset_count = await asyncio.to_thread(reset_failed_translations_sync)
    return {
        "reset_count": reset_count,
        "message": f"{reset_count} dépêche(s) en échec remise(s) en file de traduction.",
    }


@router.post("/maintenance/clean-garbage")
async def clean_garbage_articles() -> Dict[str, Any]:
    def _clean() -> int:
        with get_db_connection() as conn:
            cur = conn.cursor()
            cur.execute("""
                DELETE FROM articles
                WHERE is_bookmarked = 0
                  AND (
                    title LIKE '%- - TF1%'
                    OR title LIKE '%TF1+%'
                    OR trim(title) IN ('-', '- -', '')
                    OR length(trim(title)) < 10
                  )
            """)
            cnt = cur.rowcount
            conn.commit()
            return cnt

    deleted = await asyncio.to_thread(_clean)
    return {"message": f"{deleted} fragment(s) ou faux article(s) supprimé(s).", "deleted": deleted}


@router.post("/maintenance/sanitize-consent")
async def sanitize_consent() -> Dict[str, Any]:
    cleaned = await asyncio.to_thread(sanitize_existing_articles_in_db)
    return {"message": f"{cleaned} article(s) assaini(s) (résidus Google Consent purgés).", "cleaned_count": cleaned}


@router.post("/admin/sanctuary-french")
async def sanctuary_french() -> Dict[str, Any]:
    return await asyncio.to_thread(sanctuary_french_articles_in_db)


@router.post("/maintenance/vacuum")
async def trigger_vacuum() -> Dict[str, Any]:
    ok = await asyncio.to_thread(vacuum_database)
    return {"success": ok, "message": "Défragmentation VACUUM terminée." if ok else "Échec du VACUUM."}


@router.post("/maintenance/cleanup-media")
async def trigger_media_cleanup() -> Dict[str, Any]:
    removed = await asyncio.to_thread(cleanup_orphan_media)
    return {"removed_files": removed, "message": f"{removed} fichier(s) média orphelin(s) supprimé(s)."}
