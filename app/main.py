"""
Point d'entrée principal d'OpenVeille V6 (FastAPI + APScheduler).
Architecture modulaire :
- `app/core/`     : configuration typée, sécurité SSRF/TLS/headers, CORS strict
- `app/models/`   : schémas Pydantic V2 stricts
- `app/services/` : déduplication, Web Feeds, IA hybride, clustering persistant, notifications/digest
- `app/routers/`  : 8 routeurs métier découplés
- SPA Frontend    : sert `frontend/dist` (React 19 + TypeScript + Vite) avec fallback `app/static`
"""

import asyncio
import logging
import os
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Set

from apscheduler.schedulers.asyncio import AsyncIOScheduler
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from app.collector import (
    run_sync_all_active_keywords,
    sanctuary_french_articles_in_db,
    sanitize_existing_articles_in_db,
)
from app.core.config import get_settings
from app.core.security import SecurityHeadersMiddleware
from app.database import (
    backup_database,
    get_app_setting,
    get_db_connection,
    init_db,
    purge_old_articles,
    vacuum_database,
)
from app.media_manager import ensure_media_dir
from app.routers import (
    ai_notifications,
    articles,
    audio,
    bulletin,
    cyber,
    intelligence,
    jarvis,
    keywords_theaters,
    media_verify,
    osint_v8,
    reports,
    socmint,
    sources,
    system,
    tags_rules,
    v61_suite,
)
from app.services.clustering import rebuild_recent_clusters
from app.services.cti_enrichment import sync_threat_feeds
from app.services.cti_radar import scan_local_threat_claims_sync, sync_cyber_advisories
from app.services.facebook_monitor import poll_all_facebook_pages
from app.services.geo_engine import backfill_geolocations
from app.services.sanctions_osint import ensure_baseline_sanctions_sync
from app.services.image_forensics import fingerprint_recent_media_batch
from app.services.jarvis_scheduler import run_jarvis_background_cycle
from app.services.notifier import broadcast_bulletin_digest
from app.services.page_monitor import run_all_page_monitors
from app.services.sitrep_scheduler import scheduled_morning_sitrep_check
from app.translator import auto_translate_pending_batch

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
logger = logging.getLogger("openveille.main")

PROJECT_ROOT = Path(__file__).resolve().parent.parent
FRONTEND_DIST_DIR = PROJECT_ROOT / "frontend" / "dist"
LEGACY_STATIC_DIR = Path(__file__).resolve().parent / "static"

scheduler = AsyncIOScheduler(timezone="UTC")
_background_tasks: Set[asyncio.Task] = set()


def _track_task(coro) -> asyncio.Task:
    """Conserve une référence forte sur les tâches de fond pour éviter leur GC prématuré."""
    task = asyncio.create_task(coro)
    _background_tasks.add(task)
    task.add_done_callback(_background_tasks.discard)
    return task


async def _scheduled_digest_check() -> None:
    """Vérifie chaque heure si le digest matinal planifié doit être diffusé (heure Djibouti EAT = UTC+3)."""
    from datetime import datetime, timedelta, timezone

    settings = get_settings()
    cfg = get_app_setting(
        "digest_schedule",
        {"enabled": settings.digest_enabled, "hour_eat": settings.digest_hour_eat, "edition": "Matinée", "period_filter": "24h", "include_docx": True},
    )
    if not cfg or not cfg.get("enabled"):
        return
    now_eat = datetime.now(timezone(timedelta(hours=3)))
    if now_eat.hour == int(cfg.get("hour_eat", 7)):
        logger.info("Déclenchement du digest matinal SDAT planifié...")
        await broadcast_bulletin_digest(
            edition=cfg.get("edition", "Matinée"),
            period_filter=cfg.get("period_filter", "24h"),
            include_docx=bool(cfg.get("include_docx", True)),
        )


@asynccontextmanager
async def lifespan(app: FastAPI):
    settings = get_settings()
    settings.ensure_directories()
    ensure_media_dir()

    # Initialisation SQLite & migrations versionnées (non-bloquant via thread)
    await asyncio.to_thread(init_db)
    await asyncio.to_thread(ensure_baseline_sanctions_sync)
    await asyncio.to_thread(sanitize_existing_articles_in_db)
    await asyncio.to_thread(sanctuary_french_articles_in_db)
    await asyncio.to_thread(purge_old_articles, settings.retention_raw_hours, settings.retention_qualified_days)
    await asyncio.to_thread(backup_database, False)

    if not settings.disable_scheduler:
        job_defaults = {"coalesce": True, "max_instances": 1, "misfire_grace_time": 300}

        # IMPORTANT : AsyncIOScheduler exige de vraies fonctions `async def` (un lambda retournant
        # une coroutine n'est jamais `await`é par APScheduler).
        async def _job_retention_purge() -> None:
            await asyncio.to_thread(purge_old_articles, settings.retention_raw_hours, settings.retention_qualified_days)

        async def _job_daily_backup() -> None:
            await asyncio.to_thread(backup_database, False)

        async def _job_weekly_vacuum() -> None:
            await asyncio.to_thread(vacuum_database)

        async def _job_auto_translate() -> None:
            await asyncio.to_thread(auto_translate_pending_batch, settings.translation_batch_size)

        async def _job_clustering() -> None:
            await asyncio.to_thread(rebuild_recent_clusters, 72)

        async def _job_entity_spike_alerts() -> None:
            from app.services.entity_alerts import evaluate_entity_watch_rules

            await evaluate_entity_watch_rules(dry_run=False)

        scheduler.add_job(
            _job_retention_purge,
            "interval",
            hours=1,
            id="retention_purge_job",
            replace_existing=True,
            **job_defaults,
        )
        scheduler.add_job(
            _job_daily_backup,
            "interval",
            hours=24,
            id="daily_backup_job",
            replace_existing=True,
            **job_defaults,
        )
        scheduler.add_job(
            run_sync_all_active_keywords,
            "interval",
            minutes=45,
            id="news_sync_job",
            replace_existing=True,
            **job_defaults,
        )
        scheduler.add_job(
            _job_weekly_vacuum,
            "cron",
            day_of_week="sun",
            hour=3,
            minute=0,
            id="weekly_vacuum_job",
            replace_existing=True,
            **job_defaults,
        )
        scheduler.add_job(
            _job_auto_translate,
            "interval",
            minutes=2,
            id="auto_translate_job",
            replace_existing=True,
            **job_defaults,
        )
        scheduler.add_job(
            articles.process_background_fulltext_batch,
            "interval",
            minutes=10,
            id="background_fulltext_job",
            replace_existing=True,
            **job_defaults,
        )
        scheduler.add_job(
            _job_clustering,
            "interval",
            minutes=20,
            id="clustering_job",
            replace_existing=True,
            **job_defaults,
        )
        scheduler.add_job(
            _job_entity_spike_alerts,
            "interval",
            minutes=20,
            id="entity_spike_alerts_job",
            replace_existing=True,
            **job_defaults,
        )
        scheduler.add_job(
            _scheduled_digest_check,
            "cron",
            minute=0,
            id="scheduled_digest_job",
            replace_existing=True,
            **job_defaults,
        )
        scheduler.add_job(
            scheduled_morning_sitrep_check,
            "cron",
            minute=0,
            id="morning_sitrep_job",
            replace_existing=True,
            **job_defaults,
        )
        scheduler.add_job(
            run_all_page_monitors,
            "interval",
            minutes=60,
            id="page_monitors_job",
            replace_existing=True,
            **job_defaults,
        )
        async def _job_cyber_radar() -> None:
            await sync_cyber_advisories()
            await sync_threat_feeds()
            await asyncio.to_thread(scan_local_threat_claims_sync, 14)

        scheduler.add_job(
            fingerprint_recent_media_batch,
            "interval",
            minutes=30,
            id="media_fingerprint_job",
            replace_existing=True,
            **job_defaults,
        )
        scheduler.add_job(
            _job_cyber_radar,
            "interval",
            minutes=120,
            id="cyber_advisories_job",
            replace_existing=True,
            **job_defaults,
        )
        async def _job_jarvis_cycle() -> None:
            await run_jarvis_background_cycle()

        scheduler.add_job(
            poll_all_facebook_pages,
            "interval",
            minutes=25,
            id="facebook_pages_monitor_job",
            replace_existing=True,
            **job_defaults,
        )
        scheduler.add_job(
            _job_jarvis_cycle,
            "interval",
            minutes=25,
            id="jarvis_cycle_job",
            replace_existing=True,
            **job_defaults,
        )
        scheduler.start()
        logger.info("Ordonnanceur APScheduler OpenVeille V9.5 démarré (15 tâches async vérifiées).")
        _track_task(asyncio.to_thread(backfill_geolocations, 1500))

        # Amorçage initial uniquement si la base est vide
        with get_db_connection() as conn:
            art_cnt = conn.execute("SELECT COUNT(*) FROM articles").fetchone()[0]
        if art_cnt == 0:
            logger.info("Base vide détectée au démarrage : déclenchement de la première collecte OSINT.")
            _track_task(run_sync_all_active_keywords())

    try:
        yield
    finally:
        if scheduler.running:
            scheduler.shutdown(wait=False)
        for task in list(_background_tasks):
            task.cancel()


def create_app() -> FastAPI:
    settings = get_settings()
    settings.ensure_directories()

    application = FastAPI(
        title=settings.app_name,
        version=settings.app_version,
        description="Plateforme souveraine de veille stratégique, OSINT multilingue, IA hybride et Revue de Presse SDAT.",
        lifespan=lifespan,
    )

    # 1. Middleware en-têtes de sécurité HTTP
    application.add_middleware(SecurityHeadersMiddleware)

    # 2. CORS strict (incluant PUT + plage Tailscale CGNAT exacte 100.64.0.0/10)
    application.add_middleware(
        CORSMiddleware,
        allow_origin_regex=settings.cors_origin_regex,
        allow_credentials=False,
        allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
        allow_headers=["Content-Type", "Accept", "X-Requested-With", "X-SDAT-Analyst", "X-SDAT-Role"],
    )

    # 3. Enregistrement des 12 routeurs modulaires (V6 + V6.1 + V6.2 + V6.3 + V6.4 + V7 Pack Cyber)
    application.include_router(system.router)
    application.include_router(keywords_theaters.router)
    application.include_router(sources.router)
    application.include_router(tags_rules.router)
    application.include_router(articles.router)
    application.include_router(intelligence.router)
    application.include_router(bulletin.router)
    application.include_router(ai_notifications.router)
    application.include_router(v61_suite.router)
    application.include_router(reports.router)
    application.include_router(audio.router)
    application.include_router(cyber.router)
    application.include_router(osint_v8.router)
    application.include_router(media_verify.router)
    application.include_router(socmint.router)
    application.include_router(jarvis.router)

    # 4. Montage médias locaux sanctuarisés
    os.makedirs(settings.media_dir, exist_ok=True)
    application.mount("/media", StaticFiles(directory=settings.media_dir), name="media")

    # 5. Montage Frontend (bundle React 19 + TypeScript + Vite `frontend/dist`)
    if FRONTEND_DIST_DIR.is_dir() and (FRONTEND_DIST_DIR / "index.html").is_file():
        dist_root = FRONTEND_DIST_DIR.resolve()
        assets_dir = FRONTEND_DIST_DIR / "assets"
        if assets_dir.is_dir():
            application.mount("/assets", StaticFiles(directory=str(assets_dir)), name="assets")

        @application.get("/manifest.webmanifest", include_in_schema=False)
        async def serve_pwa_manifest():
            mf = FRONTEND_DIST_DIR / "manifest.webmanifest"
            if mf.is_file():
                return FileResponse(
                    str(mf),
                    media_type="application/manifest+json",
                    headers={"Cache-Control": "no-cache"},
                )
            from fastapi import HTTPException
            raise HTTPException(status_code=404, detail="Manifest introuvable")

        @application.get("/sw.js", include_in_schema=False)
        async def serve_pwa_sw():
            sw = FRONTEND_DIST_DIR / "sw.js"
            if sw.is_file():
                return FileResponse(
                    str(sw),
                    media_type="application/javascript",
                    headers={"Cache-Control": "no-cache", "Service-Worker-Allowed": "/"},
                )
            from fastapi import HTTPException
            raise HTTPException(status_code=404, detail="Service worker introuvable")

        @application.get("/", include_in_schema=False)
        async def serve_spa_root():
            return FileResponse(str(FRONTEND_DIST_DIR / "index.html"))

        @application.get("/{full_path:path}", include_in_schema=False)
        async def serve_spa_fallback(full_path: str):
            if full_path.startswith(("api/", "media/", "docs", "redoc", "openapi.json")):
                from fastapi import HTTPException
                raise HTTPException(status_code=404, detail="Not Found")
            try:
                cand = (dist_root / full_path).resolve()
                if cand.is_relative_to(dist_root) and cand.is_file():
                    return FileResponse(str(cand))
            except (OSError, ValueError):
                pass
            return FileResponse(str(FRONTEND_DIST_DIR / "index.html"))
    elif LEGACY_STATIC_DIR.is_dir():
        application.mount("/static", StaticFiles(directory=str(LEGACY_STATIC_DIR)), name="static")

        @application.get("/", include_in_schema=False)
        async def serve_legacy_root():
            return FileResponse(str(LEGACY_STATIC_DIR / "index.html"))

    return application


app = create_app()
