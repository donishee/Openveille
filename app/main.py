"""
Application principale FastAPI pour OpenVeille Strategic Intelligence Desk.
Expose l'API REST, gère les filtres temporels combinables, l'ordonnanceur APScheduler,
la purge automatique 48h et les sauvegardes quotidiennes.
"""

import asyncio
import logging
import os
import re
import json
from contextlib import asynccontextmanager
from datetime import datetime, timezone, timedelta
from typing import Optional, List, Dict, Any

from apscheduler.schedulers.asyncio import AsyncIOScheduler
from fastapi import FastAPI, HTTPException, Query, BackgroundTasks, status, UploadFile, File
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field, field_validator

from app.database import (
    init_db,
    get_db_connection,
    purge_old_articles,
    backup_database,
    vacuum_database,
    get_entity_aliases,
    add_entity_alias,
    delete_entity_alias,
    sanitize_fts_query,
    save_bulletin_draft,
    get_bulletin_draft,
    archive_bulletin_edition,
    get_archived_bulletins,
    get_archived_bulletin_by_id,
    delete_archived_bulletin
)
from app.collector import (
    sync_keyword,
    run_sync_all_active_keywords,
    preview_keyword_stream,
    sanitize_existing_articles_in_db,
    sanctuary_french_articles_in_db,
    poll_direct_source,
    poll_all_active_sources,
    enrich_article,
    decode_google_news_url,
    is_garbage_content
)
from app.feed_engine import (
    discover_feeds,
    parse_opml_content,
    generate_opml_content,
    CURATED_SOURCES_CATALOG
)
from app.media_manager import sanctuarize_article_media, MEDIA_DIR
from app.translator import translate_article_to_french, auto_translate_pending_batch
from app.bulletin_engine import (
    generate_sdat_bulletin_docx,
    render_sdat_bulletin_html,
    render_single_article_fiche_html,
    get_starred_articles_for_bulletin,
    generate_bulletin_messaging_summary,
    render_archived_bulletin_html,
    SDAT_RUBRIQUES,
    normalize_rubrique
)
from app.entity_engine import get_entity_matcher, detect_article_entities

# Configuration des logs
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s"
)
logger = logging.getLogger("openveille.main")

scheduler = AsyncIOScheduler()


# Cycle de vie de l'application (Lifespan)
@asynccontextmanager
async def lifespan(app: FastAPI):
    # 1. Démarrage : Initialiser la base et les 6 mots-clés initiaux
    logger.info("Démarrage du Desk de Veille...")
    init_db()

    # Assainissement automatique immédiat des articles pollués par le bandeau Google Consent
    sanitize_existing_articles_in_db()

    # Sanctuarisation inconditionnelle de tous les articles en langue française
    sanctuary_french_articles_in_db()

    # Purge automatique 48h immédiate au démarrage pour garantir la rétention stricte
    purged_init = purge_old_articles(hours=48)
    logger.info(f"Purge automatique 48h au démarrage : {purged_init} anciens articles expirés supprimés.")

    # 2. Sauvegarde de sécurité initiale
    backup_database()

    # 3. Configuration du planificateur de tâches périodiques
    # - Purge automatique 48h (Spécification 1) toutes les 6 heures
    scheduler.add_job(
        purge_old_articles,
        trigger="interval",
        hours=6,
        kwargs={"hours": 48},
        id="purge_48h_job",
        replace_existing=True
    )
    # - Sauvegarde SQLite quotidienne (Spécification 4) toutes les 24 heures
    scheduler.add_job(
        backup_database,
        trigger="interval",
        hours=24,
        id="daily_backup_job",
        replace_existing=True
    )
    # - Collecte automatique d'actualités toutes les 45 minutes
    scheduler.add_job(
        run_sync_all_active_keywords,
        trigger="interval",
        minutes=45,
        id="news_sync_job",
        replace_existing=True
    )
    # - Optimisation SQLite (Axe 5 / Correction 3) le dimanche à 03h00 (autocommit connection)
    scheduler.add_job(
        vacuum_database,
        trigger="cron",
        day_of_week="sun",
        hour=3,
        minute=0,
        id="weekly_vacuum_job",
        replace_existing=True
    )
    # - Auto-traduction multilingue continue des dépêches étrangères en arrière-plan (Axe 4)
    scheduler.add_job(
        auto_translate_pending_batch,
        trigger="interval",
        minutes=2,
        id="auto_translate_job",
        replace_existing=True
    )
    # - Résolution du texte intégral en tâche de fond (Google News / résumés courts - V4)
    scheduler.add_job(
        process_background_fulltext_batch,
        trigger="interval",
        minutes=10,
        id="background_fulltext_job",
        replace_existing=True
    )

    scheduler.start()
    logger.info("Planificateur APScheduler actif (Collecte 45min, Purge 6h, Backup 24h, Vacuum Dimanche 03h00, Auto-Traduction 2min, Texte Intégral 10min).")

    # Lancement d'une première collecte en tâche de fond au démarrage si la base est vide
    asyncio.create_task(run_sync_all_active_keywords())
    # Lancement d'une première passe d'auto-traduction des dépêches en tâche de fond
    asyncio.create_task(asyncio.to_thread(auto_translate_pending_batch, 50))

    yield

    # Arrêt propre
    scheduler.shutdown(wait=False)
    logger.info("Arrêt du Desk de Veille.")


app = FastAPI(
    title="OpenVeille — Strategic Intelligence Desk",
    description="Plateforme souveraine de veille géopolitique et stratégique automatisée.",
    version="1.0.0",
    lifespan=lifespan
)

# Sécurité & CORS : autorise uniquement Localhost, réseau privé Tailscale et sous-réseaux locaux
CORS_ORIGIN_REGEX = r"^https?://(localhost|127\.0\.0\.1|100\.\d{1,3}\.\d{1,3}\.\d{1,3}|192\.168\.\d{1,3}\.\d{1,3}|10\.\d{1,3}\.\d{1,3}|172\.(1[6-9]|2\d|3[0-1])\.\d{1,3}\.\d{1,3})(:\d+)?$"
extra_cors_origins = [o.strip() for o in os.environ.get("ALLOWED_ORIGINS", "").split(",") if o.strip()]

app.add_middleware(
    CORSMiddleware,
    allow_origins=extra_cors_origins if extra_cors_origins else [],
    allow_origin_regex=CORS_ORIGIN_REGEX,
    allow_credentials=True,
    allow_methods=["GET", "POST", "PATCH", "DELETE", "OPTIONS"],
    allow_headers=["*"],
)

# Montage du dossier static pour l'interface web
STATIC_DIR = os.path.join(os.path.dirname(__file__), "static")
os.makedirs(STATIC_DIR, exist_ok=True)
app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")

# Montage du dossier media pour les preuves sanctuarisées (Axe 6)
os.makedirs(MEDIA_DIR, exist_ok=True)
app.mount("/media", StaticFiles(directory=MEDIA_DIR), name="media")


# Modèles de validation des données entrantes (Sécurité OWASP)
class KeywordCreate(BaseModel):
    term: str = Field(..., min_length=2, max_length=100)
    category: Optional[str] = Field("Géopolitique", max_length=50)
    color: Optional[str] = Field("#3b82f6", max_length=10)
    language: Optional[str] = Field("all", max_length=20)

    @field_validator("term")
    @classmethod
    def clean_term(cls, v: str) -> str:
        cleaned = re.sub(r"[<>\"\'%;]", "", v).strip()
        if len(cleaned) < 2:
            raise ValueError("Le terme doit comporter au moins 2 caractères valides.")
        return cleaned


class CreateSourcePayload(BaseModel):
    name: str = Field(..., min_length=2, max_length=100)
    feed_url: str = Field(..., min_length=5)
    site_url: Optional[str] = None
    favicon_url: Optional[str] = None
    category: Optional[str] = Field("Général", max_length=50)
    color: Optional[str] = Field("#3b82f6", max_length=10)
    folder_id: Optional[int] = None


class DiscoverFeedPayload(BaseModel):
    url: str = Field(..., min_length=3)


class InstallCatalogPayload(BaseModel):
    feed_urls: Optional[List[str]] = None


# Modèles Inoreader : Dossiers, Tags et Règles
class FolderCreate(BaseModel):
    name: str = Field(..., min_length=1, max_length=100)
    icon: Optional[str] = Field("folder", max_length=50)
    position: Optional[int] = Field(0)
    keywords: Optional[List[str]] = Field(default_factory=list)
    sources: Optional[List[int]] = Field(default_factory=list)
    source_url: Optional[str] = None


class FolderUpdate(BaseModel):
    name: Optional[str] = Field(None, min_length=1, max_length=100)
    icon: Optional[str] = Field(None, max_length=50)
    position: Optional[int] = Field(None)


class FolderSourcesPayload(BaseModel):
    source_ids: List[int]


class AddFolderKeywordPayload(BaseModel):
    term: str = Field(..., min_length=2, max_length=100)
    language: Optional[str] = Field("all", max_length=20)


class UpdateSourceFolderPayload(BaseModel):
    folder_id: Optional[int] = None


class TagCreate(BaseModel):
    name: str = Field(..., min_length=1, max_length=50)
    color: Optional[str] = Field("#3b82f6", max_length=10)


class ArticleTagPayload(BaseModel):
    tag_id: int


class RuleCreate(BaseModel):
    name: str = Field(..., min_length=1, max_length=100)
    conditions_json: str
    actions_json: str
    is_active: Optional[int] = Field(1)


class RuleUpdate(BaseModel):
    name: Optional[str] = None
    conditions_json: Optional[str] = None
    actions_json: Optional[str] = None
    is_active: Optional[int] = None


class UpdateSourcePayload(BaseModel):
    name: Optional[str] = Field(None, min_length=1, max_length=100)
    feed_url: Optional[str] = Field(None, min_length=5)
    site_url: Optional[str] = None
    favicon_url: Optional[str] = None
    category: Optional[str] = Field(None, max_length=50)
    color: Optional[str] = Field(None, max_length=10)
    folder_id: Optional[int] = None
    is_active: Optional[int] = None


class SavedViewCreate(BaseModel):
    name: str = Field(..., min_length=1, max_length=100)
    icon: Optional[str] = Field("🔖", max_length=30)
    filters_json: str
    position: Optional[int] = Field(0)


class SavedViewUpdate(BaseModel):
    name: Optional[str] = None
    icon: Optional[str] = None
    filters_json: Optional[str] = None
    position: Optional[int] = None


def format_relative_date(iso_date_str: str) -> str:
    """Transforme une date ISO UTC en chaîne relative française ('il y a 2h', 'hier')."""
    try:
        dt = datetime.fromisoformat(iso_date_str.replace("Z", "+00:00"))
        now = datetime.now(timezone.utc)
        diff = now - dt

        seconds = int(diff.total_seconds())
        if seconds < 60:
            return "À l'instant"
        elif seconds < 3600:
            m = seconds // 60
            return f"Il y a {m} min"
        elif seconds < 86400:
            h = seconds // 3600
            return f"Il y a {h} h"
        elif seconds < 172800:
            return "Hier"
        else:
            days = seconds // 86400
            if days < 30:
                return f"Il y a {days} jours"
            return dt.strftime("%d/%m/%Y")
    except Exception:
        return iso_date_str[:10] if iso_date_str else "Date inconnue"


# -------------------------------------------------------------
# ROUTES API REST
# -------------------------------------------------------------

@app.get("/")
async def serve_index():
    """Sert l'interface web principale (Vue Magazine)."""
    index_path = os.path.join(STATIC_DIR, "index.html")
    if os.path.exists(index_path):
        return FileResponse(index_path)
    return {"message": "OpenVeille API active. Placez index.html dans app/static/"}


@app.get("/api/health")
async def health_check():
    """Bilan de santé du service."""
    return {"status": "healthy", "service": "openveille-desk", "timestamp": datetime.now(timezone.utc).isoformat()}


@app.get("/api/debug/ping")
async def debug_ping():
    return {"pong": "version_test_1"}


@app.get("/api/stats")
async def get_stats():
    """Statistiques rapides pour le tableau de bord de l'analyste."""
    conn = get_db_connection()
    try:
        now_utc = datetime.now(timezone.utc)
        t_5m = (now_utc - timedelta(minutes=5)).isoformat()
        t_15m = (now_utc - timedelta(minutes=15)).isoformat()
        t_30m = (now_utc - timedelta(minutes=30)).isoformat()
        t_1h = (now_utc - timedelta(hours=1)).isoformat()
        t_3h = (now_utc - timedelta(hours=3)).isoformat()
        t_8h = (now_utc - timedelta(hours=8)).isoformat()
        t_24h = (now_utc - timedelta(hours=24)).isoformat()
        t_48h = (now_utc - timedelta(hours=48)).isoformat()

        art_5m = conn.execute("SELECT COUNT(*) FROM articles WHERE published_at >= ?", (t_5m,)).fetchone()[0]
        art_15m = conn.execute("SELECT COUNT(*) FROM articles WHERE published_at >= ?", (t_15m,)).fetchone()[0]
        art_30m = conn.execute("SELECT COUNT(*) FROM articles WHERE published_at >= ?", (t_30m,)).fetchone()[0]
        art_1h = conn.execute("SELECT COUNT(*) FROM articles WHERE published_at >= ?", (t_1h,)).fetchone()[0]
        art_3h = conn.execute("SELECT COUNT(*) FROM articles WHERE published_at >= ?", (t_3h,)).fetchone()[0]
        art_8h = conn.execute("SELECT COUNT(*) FROM articles WHERE published_at >= ?", (t_8h,)).fetchone()[0]
        art_24h = conn.execute("SELECT COUNT(*) FROM articles WHERE published_at >= ?", (t_24h,)).fetchone()[0]
        art_48h = conn.execute("SELECT COUNT(*) FROM articles WHERE published_at >= ?", (t_48h,)).fetchone()[0]
        art_total = conn.execute("SELECT COUNT(*) FROM articles").fetchone()[0]
        kw_active = conn.execute("SELECT COUNT(*) FROM keywords WHERE is_active = 1").fetchone()[0]
        sources_total = conn.execute("SELECT COUNT(*) FROM sources").fetchone()[0]
        sources_active = conn.execute("SELECT COUNT(*) FROM sources WHERE is_active = 1").fetchone()[0]
        bookmarked = conn.execute("SELECT COUNT(*) FROM articles WHERE is_bookmarked = 1").fetchone()[0]
        unread_total = conn.execute("SELECT COUNT(*) FROM articles WHERE is_read = 0").fetchone()[0]
        folders_count = conn.execute("SELECT COUNT(*) FROM folders").fetchone()[0]
        tags_count = conn.execute("SELECT COUNT(*) FROM tags").fetchone()[0]
        rules_count = conn.execute("SELECT COUNT(*) FROM rules WHERE is_active = 1").fetchone()[0]
        last_sync = conn.execute("SELECT MAX(last_synced_at) FROM keywords").fetchone()[0]

        # Répartition des dépêches par moteur d'acquisition
        engine_rows = conn.execute(
            "SELECT COALESCE(engine, 'google'), COUNT(*) FROM articles GROUP BY COALESCE(engine, 'google')"
        ).fetchall()
        by_engine = {r[0]: r[1] for r in engine_rows}

        return {
            "articles_5m": art_5m,
            "articles_15m": art_15m,
            "articles_30m": art_30m,
            "articles_1h": art_1h,
            "articles_3h": art_3h,
            "articles_8h": art_8h,
            "articles_24h": art_24h,
            "articles_48h": art_48h,
            "articles_total": art_total,
            "unread_total": unread_total,
            "keywords_active": kw_active,
            "sources_total": sources_total,
            "sources_active": sources_active,
            "folders_count": folders_count,
            "tags_count": tags_count,
            "rules_count": rules_count,
            "bookmarked_count": bookmarked,
            "last_sync": last_sync,
            "by_engine": by_engine
        }
    finally:
        conn.close()


@app.get("/api/keywords")
async def list_keywords():
    """
    Liste tous les mots-clés avec compteurs par période (5m, 15m, 30m, 1h, 3h, 8h, 24h, 48h, total)
    pour que les badges de l'interface reflètent toujours fidèlement la période active.
    """
    conn = get_db_connection()
    try:
        now_utc = datetime.now(timezone.utc)
        t_5m = (now_utc - timedelta(minutes=5)).isoformat()
        t_15m = (now_utc - timedelta(minutes=15)).isoformat()
        t_30m = (now_utc - timedelta(minutes=30)).isoformat()
        t_1h = (now_utc - timedelta(hours=1)).isoformat()
        t_3h = (now_utc - timedelta(hours=3)).isoformat()
        t_8h = (now_utc - timedelta(hours=8)).isoformat()
        t_24h = (now_utc - timedelta(hours=24)).isoformat()
        t_48h = (now_utc - timedelta(hours=48)).isoformat()

        rows = conn.execute("""
            SELECT 
                k.id, k.term, k.category, k.color, k.language, k.is_active, 
                k.created_at, k.last_synced_at,
                COUNT(a.id) as articles_count,
                SUM(CASE WHEN a.published_at >= ? THEN 1 ELSE 0 END) as articles_5m,
                SUM(CASE WHEN a.published_at >= ? THEN 1 ELSE 0 END) as articles_15m,
                SUM(CASE WHEN a.published_at >= ? THEN 1 ELSE 0 END) as articles_30m,
                SUM(CASE WHEN a.published_at >= ? THEN 1 ELSE 0 END) as articles_1h,
                SUM(CASE WHEN a.published_at >= ? THEN 1 ELSE 0 END) as articles_3h,
                SUM(CASE WHEN a.published_at >= ? THEN 1 ELSE 0 END) as articles_8h,
                SUM(CASE WHEN a.published_at >= ? THEN 1 ELSE 0 END) as articles_24h,
                SUM(CASE WHEN a.published_at >= ? THEN 1 ELSE 0 END) as articles_48h,
                MAX(a.published_at) as last_article_at
            FROM keywords k
            LEFT JOIN articles a ON (a.keyword_id = k.id OR a.title LIKE ('%' || k.term || '%'))
            GROUP BY k.id
            ORDER BY k.is_active DESC, k.term ASC
        """, (t_5m, t_15m, t_30m, t_1h, t_3h, t_8h, t_24h, t_48h)).fetchall()
        return [dict(r) for r in rows]
    finally:
        conn.close()


@app.get("/api/keywords/preview")
async def preview_keyword(
    term: str = Query(..., min_length=2),
    language: str = Query("all"),
    limit: int = Query(25, ge=1, le=50)
):
    """
    Rétroconception d'Inoreader Live Feed Preview :
    Interroge le flux en direct et renvoie un échantillon riche (jusqu'à 25 dépêches)
    avec le volume total d'articles disponibles pour valider la requête avant ajout.
    """
    result = await preview_keyword_stream(term, language=language, limit=limit)
    return {
        "term": term,
        "language": language,
        "count": result.get("count", 0),
        "total_available": result.get("total_available", 0),
        "items": result.get("items", [])
    }



@app.get("/api/publishers")
async def list_article_publishers():
    """
    Liste les principales agences et journaux extraits des dépêches
    avec leur volume d'articles.
    """
    conn = get_db_connection()
    try:
        rows = conn.execute("""
            SELECT source_name, COUNT(*) as count, MAX(source_favicon) as favicon, MAX(published_at) as last_published_at
            FROM articles
            WHERE source_name IS NOT NULL AND source_name != ''
            GROUP BY source_name
            ORDER BY count DESC
            LIMIT 40
        """).fetchall()
        return [dict(r) for r in rows]
    finally:
        conn.close()


@app.post("/api/keywords", status_code=status.HTTP_201_CREATED)
async def create_keyword(payload: KeywordCreate, background_tasks: BackgroundTasks):
    """
    Ajoute un nouveau mot-clé dans la cellule de veille.
    Déclenche immédiatement une synchronisation en tâche de fond pour rapatrier
    les actualités sans nécessiter de redémarrage.
    """
    conn = get_db_connection()
    try:
        # Vérification d'unicité
        existing = conn.execute("SELECT id FROM keywords WHERE lower(term) = lower(?)", (payload.term,)).fetchone()
        if existing:
            raise HTTPException(status_code=400, detail="Ce mot-clé fait déjà partie de votre cellule de veille.")

        cursor = conn.cursor()
        cursor.execute("""
            INSERT INTO keywords (term, category, color, language, is_active)
            VALUES (?, ?, ?, ?, 1)
        """, (payload.term, payload.category, payload.color, payload.language))
        new_id = cursor.lastrowid
        conn.commit()

        # Déclenchement de la collecte immédiate pour ce mot-clé en arrière-plan
        background_tasks.add_task(sync_keyword, new_id, payload.term, payload.category, payload.language)

        return {
            "id": new_id,
            "term": payload.term,
            "category": payload.category,
            "color": payload.color,
            "language": payload.language,
            "is_active": True,
            "message": f"Mot-clé '{payload.term}' ajouté avec succès. Ingestion des actualités initiée en arrière-plan."
        }
    finally:
        conn.close()


@app.patch("/api/keywords/{keyword_id}/toggle")
async def toggle_keyword(keyword_id: int):
    """Active ou désactive temporairement un mot-clé."""
    conn = get_db_connection()
    try:
        kw = conn.execute("SELECT id, is_active FROM keywords WHERE id = ?", (keyword_id,)).fetchone()
        if not kw:
            raise HTTPException(status_code=404, detail="Mot-clé introuvable.")
        
        new_state = 0 if kw["is_active"] else 1
        conn.execute("UPDATE keywords SET is_active = ? WHERE id = ?", (new_state, keyword_id))
        conn.commit()
        return {"id": keyword_id, "is_active": bool(new_state)}
    finally:
        conn.close()


@app.delete("/api/keywords/{keyword_id}")
async def delete_keyword(keyword_id: int):
    """Supprime un mot-clé de la cellule de veille."""
    conn = get_db_connection()
    try:
        kw = conn.execute("SELECT id, term FROM keywords WHERE id = ?", (keyword_id,)).fetchone()
        if not kw:
            raise HTTPException(status_code=404, detail="Mot-clé introuvable.")
        
        # Détacher les articles ou supprimer le mot-clé
        conn.execute("DELETE FROM keywords WHERE id = ?", (keyword_id,))
        conn.commit()
        return {"message": f"Mot-clé '{kw['term']}' supprimé avec succès."}
    finally:
        conn.close()


@app.post("/api/keywords/{keyword_id}/sync")
async def sync_single_keyword(keyword_id: int, background_tasks: BackgroundTasks):
    """Déclenche la synchronisation multi-sources immédiate d'un mot-clé spécifique."""
    conn = get_db_connection()
    try:
        kw = conn.execute("SELECT id, term, category, language FROM keywords WHERE id = ?", (keyword_id,)).fetchone()
        if not kw:
            raise HTTPException(status_code=404, detail="Mot-clé introuvable.")
        background_tasks.add_task(sync_keyword, kw["id"], kw["term"], kw["category"], kw["language"])
        return {"message": f"Collecte multi-sources lancée pour '{kw['term']}'.", "status": "processing"}
    finally:
        conn.close()


# -------------------------------------------------------------
# ROUTES SOURCES DIRECTES & OPML (CHANTIER 1)
# -------------------------------------------------------------

@app.get("/api/sources")
async def list_sources():
    """
    Retourne la liste de toutes les sources directes abonnées
    avec leurs métadonnées, état d'activité, statut de santé et nombre d'articles par période.
    """
    conn = get_db_connection()
    try:
        now_utc = datetime.now(timezone.utc)
        t_1h = (now_utc - timedelta(hours=1)).isoformat()
        t_3h = (now_utc - timedelta(hours=3)).isoformat()
        t_8h = (now_utc - timedelta(hours=8)).isoformat()
        t_24h = (now_utc - timedelta(hours=24)).isoformat()
        t_48h = (now_utc - timedelta(hours=48)).isoformat()
        t_7d = (now_utc - timedelta(days=7)).isoformat()
        t_30d = (now_utc - timedelta(days=30)).isoformat()

        rows = conn.execute("""
            SELECT 
                s.id, s.name, s.feed_url, s.site_url, s.favicon_url, s.category, s.color,
                s.is_active, s.last_polled_at, s.last_error, s.consecutive_errors, s.created_at,
                sf.folder_id as folder_id,
                f.name as folder_name,
                COUNT(a.id) as articles_count,
                SUM(CASE WHEN a.is_bookmarked = 1 THEN 1 ELSE 0 END) as bookmarks_count,
                SUM(CASE WHEN a.published_at >= ? THEN 1 ELSE 0 END) as articles_1h,
                SUM(CASE WHEN a.published_at >= ? THEN 1 ELSE 0 END) as articles_3h,
                SUM(CASE WHEN a.published_at >= ? THEN 1 ELSE 0 END) as articles_8h,
                SUM(CASE WHEN a.published_at >= ? THEN 1 ELSE 0 END) as articles_24h,
                SUM(CASE WHEN a.published_at >= ? THEN 1 ELSE 0 END) as articles_48h,
                SUM(CASE WHEN a.published_at >= ? THEN 1 ELSE 0 END) as articles_7d,
                SUM(CASE WHEN a.published_at >= ? THEN 1 ELSE 0 END) as articles_30d
            FROM sources s
            LEFT JOIN source_folders sf ON sf.source_id = s.id
            LEFT JOIN folders f ON f.id = sf.folder_id
            LEFT JOIN articles a ON a.source_id = s.id
            GROUP BY s.id
            ORDER BY s.is_active DESC, s.name ASC
        """, (t_1h, t_3h, t_8h, t_24h, t_48h, t_7d, t_30d)).fetchall()
        return [dict(r) for r in rows]
    finally:
        conn.close()


@app.post("/api/sources/discover")
async def api_discover_feeds(payload: DiscoverFeedPayload):
    """
    Découvre automatiquement les flux RSS/Atom à partir d'une URL de site quelconque
    et extrait un échantillon des 5 derniers articles pour prévisualisation immédiate.
    """
    res = await discover_feeds(payload.url)
    return res


@app.post("/api/sources")
async def create_source(payload: CreateSourcePayload, background_tasks: BackgroundTasks):
    """
    Abonne le desk à un flux média direct.
    Déclenche immédiatement une synchronisation initiale en arrière-plan.
    """
    conn = get_db_connection()
    try:
        existing = conn.execute("SELECT id FROM sources WHERE feed_url = ?", (payload.feed_url,)).fetchone()
        if existing:
            raise HTTPException(status_code=400, detail="Ce flux RSS est déjà enregistré.")

        cursor = conn.cursor()
        cursor.execute("""
            INSERT INTO sources (name, feed_url, site_url, favicon_url, category, color, is_active)
            VALUES (?, ?, ?, ?, ?, ?, 1)
        """, (payload.name, payload.feed_url, payload.site_url, payload.favicon_url, payload.category, payload.color))
        new_id = cursor.lastrowid

        if payload.folder_id and payload.folder_id > 0:
            cursor.execute("INSERT OR IGNORE INTO source_folders (source_id, folder_id) VALUES (?, ?)", (new_id, payload.folder_id))

        conn.commit()

        background_tasks.add_task(poll_direct_source, new_id)
        return {
            "id": new_id,
            "name": payload.name,
            "feed_url": payload.feed_url,
            "message": f"Source '{payload.name}' enregistrée avec succès. Première collecte lancée."
        }
    finally:
        conn.close()


@app.put("/api/sources/{source_id}")
async def update_source(source_id: int, payload: UpdateSourcePayload):
    """
    Modifie en direct une source existante :
    - Nom affiché
    - URL du flux RSS / Atom
    - URL du site web
    - Catégorie
    - Couleur
    - Affectation de dossier (folder_id)
    - Statut d'activation
    """
    conn = get_db_connection()
    try:
        source = conn.execute("SELECT id, name, feed_url FROM sources WHERE id = ?", (source_id,)).fetchone()
        if not source:
            raise HTTPException(status_code=404, detail="Source introuvable.")

        updates = []
        params = []
        if payload.name is not None:
            updates.append("name = ?")
            params.append(payload.name.strip())
        if payload.feed_url is not None:
            updates.append("feed_url = ?")
            params.append(payload.feed_url.strip())
        if payload.site_url is not None:
            updates.append("site_url = ?")
            params.append(payload.site_url.strip() if payload.site_url else None)
        if payload.favicon_url is not None:
            updates.append("favicon_url = ?")
            params.append(payload.favicon_url.strip() if payload.favicon_url else None)
        if payload.category is not None:
            updates.append("category = ?")
            params.append(payload.category.strip())
        if payload.color is not None:
            updates.append("color = ?")
            params.append(payload.color.strip())
        if payload.is_active is not None:
            updates.append("is_active = ?")
            params.append(payload.is_active)

        if updates:
            params.append(source_id)
            conn.execute(f"UPDATE sources SET {', '.join(updates)} WHERE id = ?", params)

        # Gestion de l'affectation au dossier
        if payload.folder_id is not None:
            conn.execute("DELETE FROM source_folders WHERE source_id = ?", (source_id,))
            if payload.folder_id > 0:
                conn.execute("INSERT OR IGNORE INTO source_folders (source_id, folder_id) VALUES (?, ?)", (source_id, payload.folder_id))

        conn.commit()
        return {
            "id": source_id,
            "status": "updated",
            "message": f"Source '{payload.name or source['name']}' mise à jour avec succès."
        }
    finally:
        conn.close()


@app.patch("/api/sources/{source_id}/toggle")
async def toggle_source(source_id: int):
    """Active ou désactive temporairement une source."""
    conn = get_db_connection()
    try:
        s = conn.execute("SELECT id, is_active FROM sources WHERE id = ?", (source_id,)).fetchone()
        if not s:
            raise HTTPException(status_code=404, detail="Source introuvable.")
        new_state = 0 if s["is_active"] else 1
        conn.execute("UPDATE sources SET is_active = ? WHERE id = ?", (new_state, source_id))
        conn.commit()
        return {"id": source_id, "is_active": bool(new_state)}
    finally:
        conn.close()


@app.delete("/api/sources/{source_id}")
async def delete_source(
    source_id: int,
    delete_articles: bool = Query(False, description="Supprimer également tous les articles associés"),
    keep_bookmarked: bool = Query(True, description="Conserver les articles en favoris lors de la suppression")
):
    """
    Supprime une source directe.
    - Si delete_articles est False : la source est supprimée, les articles archivés restent conservés.
    - Si delete_articles est True : les articles associés sont également supprimés (avec option de préserver les favoris).
    """
    conn = get_db_connection()
    try:
        s = conn.execute("SELECT id, name FROM sources WHERE id = ?", (source_id,)).fetchone()
        if not s:
            raise HTTPException(status_code=404, detail="Source introuvable.")

        deleted_articles_count = 0
        if delete_articles:
            if keep_bookmarked:
                cur = conn.execute(
                    "DELETE FROM articles WHERE (source_id = ? OR (source_name = ? AND source_id IS NULL)) AND is_bookmarked = 0",
                    (source_id, s["name"])
                )
            else:
                cur = conn.execute(
                    "DELETE FROM articles WHERE source_id = ? OR (source_name = ? AND source_id IS NULL)",
                    (source_id, s["name"])
                )
            deleted_articles_count = cur.rowcount

        # Nettoyage des dossiers associés
        conn.execute("DELETE FROM source_folders WHERE source_id = ?", (source_id,))
        # Suppression de la source
        conn.execute("DELETE FROM sources WHERE id = ?", (source_id,))
        conn.commit()

        return {
            "message": f"Source '{s['name']}' supprimée avec succès.",
            "source_id": source_id,
            "source_name": s["name"],
            "deleted_articles": deleted_articles_count
        }
    finally:
        conn.close()


@app.delete("/api/sources/{source_id}/articles")
async def delete_source_articles(
    source_id: int,
    keep_bookmarked: bool = Query(True, description="Conserver les articles en favoris")
):
    """
    Purge les articles recueillis d'une source sans supprimer le flux lui-même.
    """
    conn = get_db_connection()
    try:
        s = conn.execute("SELECT id, name FROM sources WHERE id = ?", (source_id,)).fetchone()
        if not s:
            raise HTTPException(status_code=404, detail="Source introuvable.")

        if keep_bookmarked:
            cur = conn.execute(
                "DELETE FROM articles WHERE (source_id = ? OR (source_name = ? AND source_id IS NULL)) AND is_bookmarked = 0",
                (source_id, s["name"])
            )
        else:
            cur = conn.execute(
                "DELETE FROM articles WHERE source_id = ? OR (source_name = ? AND source_id IS NULL)",
                (source_id, s["name"])
            )
        deleted_articles_count = cur.rowcount

        # Mettre à jour le compteur d'articles sur la source
        conn.execute(
            "UPDATE sources SET articles_count = (SELECT COUNT(*) FROM articles WHERE source_id = sources.id) WHERE id = ?",
            (source_id,)
        )
        conn.commit()

        return {
            "message": f"{deleted_articles_count} dépêche(s) de '{s['name']}' purgée(s) avec succès.",
            "source_id": source_id,
            "source_name": s["name"],
            "deleted_articles": deleted_articles_count
        }
    finally:
        conn.close()


@app.post("/api/sources/{source_id}/sync")
async def sync_single_source(source_id: int, background_tasks: BackgroundTasks):
    """Force la synchronisation immédiate d'une source directe."""
    conn = get_db_connection()
    try:
        s = conn.execute("SELECT id, name FROM sources WHERE id = ?", (source_id,)).fetchone()
        if not s:
            raise HTTPException(status_code=404, detail="Source introuvable.")
        background_tasks.add_task(poll_direct_source, source_id)
        return {"message": f"Synchronisation lancée pour la source '{s['name']}'.", "status": "processing"}
    finally:
        conn.close()


@app.get("/api/sources/catalog")
async def get_sources_catalog():
    """
    Retourne le catalogue officiel des sources stratégiques de la Corne & Mer Rouge
    avec indication si chaque source est déjà abonnée ou non.
    """
    conn = get_db_connection()
    try:
        existing_urls = {r[0] for r in conn.execute("SELECT feed_url FROM sources").fetchall()}
        result = []
        for item in CURATED_SOURCES_CATALOG:
            copy_item = dict(item)
            copy_item["is_installed"] = item["feed_url"] in existing_urls
            result.append(copy_item)
        return result
    finally:
        conn.close()


@app.post("/api/sources/catalog/install")
async def install_catalog_sources(payload: InstallCatalogPayload, background_tasks: BackgroundTasks):
    """Installe les sources du catalogue sélectionnées ou toutes les sources recommandées."""
    conn = get_db_connection()
    try:
        installed = 0
        target_urls = set(payload.feed_urls) if payload.feed_urls else {item["feed_url"] for item in CURATED_SOURCES_CATALOG}
        for item in CURATED_SOURCES_CATALOG:
            if item["feed_url"] in target_urls:
                cursor = conn.cursor()
                cursor.execute("""
                    INSERT OR IGNORE INTO sources (name, feed_url, site_url, category, color, is_active)
                    VALUES (?, ?, ?, ?, ?, 1)
                """, (item["name"], item["feed_url"], item["site_url"], item["category"], item["color"]))
                if cursor.rowcount > 0:
                    installed += 1

        conn.commit()
        if installed > 0:
            background_tasks.add_task(poll_all_active_sources)
        return {
            "installed_count": installed,
            "message": f"{installed} source(s) installée(s) depuis le catalogue officiel."
        }
    finally:
        conn.close()


@app.post("/api/sources/opml-import")
async def import_opml(file: UploadFile = File(...), background_tasks: BackgroundTasks = BackgroundTasks()):
    """Importe une liste d'abonnements depuis un fichier OPML 2.0 (Inoreader, Feedly)."""
    content = await file.read()
    xml_text = content.decode("utf-8", errors="replace")
    feeds = parse_opml_content(xml_text)
    if not feeds:
        raise HTTPException(status_code=400, detail="Aucun flux valide trouvé dans ce fichier OPML.")

    conn = get_db_connection()
    try:
        imported = 0
        for f in feeds:
            cursor = conn.cursor()
            cursor.execute("""
                INSERT OR IGNORE INTO sources (name, feed_url, site_url, category, is_active)
                VALUES (?, ?, ?, ?, 1)
            """, (f["name"], f["feed_url"], f.get("site_url"), f.get("category", "Général")))
            if cursor.rowcount > 0:
                imported += 1
        conn.commit()
        if imported > 0:
            background_tasks.add_task(poll_all_active_sources)
        return {
            "total_found": len(feeds),
            "imported_count": imported,
            "message": f"{imported} nouveau(x) flux importé(s) avec succès depuis le fichier OPML."
        }
    finally:
        conn.close()


@app.get("/api/sources/opml-export")
async def export_opml():
    """Exporte l'ensemble des sources enregistrées au format standard XML OPML 2.0."""
    conn = get_db_connection()
    try:
        rows = conn.execute("SELECT name, feed_url, site_url, category FROM sources").fetchall()
        sources = [dict(r) for r in rows]
        xml_opml = generate_opml_content(sources)
        return Response(
            content=xml_opml,
            media_type="application/xml",
            headers={"Content-Disposition": 'attachment; filename="openveille_subscriptions.opml"'}
        )
    finally:
        conn.close()


# -------------------------------------------------------------
# ROUTES DOSSIERS (FOLDERS INOREADER)
# -------------------------------------------------------------

@app.get("/api/folders")
async def list_folders():
    """
    Retourne la liste des dossiers / théâtres avec leurs sources associées,
    leurs mots-clés de veille mondiale rattachés et les compteurs temps réel unifiés.
    """
    conn = get_db_connection()
    try:
        folders_rows = conn.execute("SELECT id, name, icon, position, created_at FROM folders ORDER BY position ASC, name ASC").fetchall()
        result = []
        for f in folders_rows:
            f_dict = dict(f)
            fid = f["id"]

            # Sources rattachées
            sources_rows = conn.execute("""
                SELECT s.id, s.name, s.favicon_url, s.is_active
                FROM sources s
                JOIN source_folders sf ON sf.source_id = s.id
                WHERE sf.folder_id = ?
                ORDER BY s.name ASC
            """, (fid,)).fetchall()
            f_dict["sources"] = [dict(s) for s in sources_rows]
            f_dict["sources_count"] = len(sources_rows)

            # Mots-clés rattachés à ce théâtre
            kw_rows = conn.execute("""
                SELECT id, term, category, language, is_active
                FROM keywords
                WHERE folder_id = ?
                ORDER BY term ASC
            """, (fid,)).fetchall()
            f_dict["keywords"] = [dict(k) for k in kw_rows]

            # Compteurs unifiés pour ce dossier (sources directes + veille mondiale par mot-clé)
            f_name_clean = f["name"].strip()
            kw_terms = set(k["term"] for k in kw_rows)

            # Règles de correspondance historique si pas de mots-clés explicitement liés
            if "Corne" in f_name_clean:
                kw_terms.update(['Djibouti', 'Éthiopie', 'Érythrée', 'Eritrea', 'Somalie', 'Somaliland', "Corne de l'Afrique"])
            elif "Djibouti" in f_name_clean:
                kw_terms.add('Djibouti')
            elif "Éthiopie" in f_name_clean or "Ethiopie" in f_name_clean:
                kw_terms.update(['Éthiopie', 'Tigré', 'Amhara'])
            elif "Érythrée" in f_name_clean or "Erythree" in f_name_clean or "Eritrea" in f_name_clean:
                kw_terms.update(['Érythrée', 'Eritrea'])
            elif "Somaliland" in f_name_clean and "Somalie" not in f_name_clean:
                kw_terms.add('Somaliland')
            elif "Somalie" in f_name_clean or "Somalia" in f_name_clean:
                kw_terms.update(['Somalie', 'Somaliland'])
            elif "Yémen" in f_name_clean or "Yemen" in f_name_clean or "Mer Rouge" in f_name_clean:
                kw_terms.update(['Yémen', 'Houthis / Mer Rouge'])
            elif "Terrorisme" in f_name_clean or "Shabaab" in f_name_clean:
                kw_terms.update(['Terrorisme', 'Al-Shabaab / Terrorisme'])
            elif not kw_terms:
                k_fallback = conn.execute("SELECT term FROM keywords WHERE lower(term) = lower(?) OR lower(?) LIKE '%' || lower(term) || '%'", (f_name_clean, f_name_clean)).fetchall()
                for kr in k_fallback:
                    kw_terms.add(kr["term"])

            if kw_terms:
                placeholders = ", ".join("?" for _ in kw_terms)
                c_sql = f"""
                    SELECT 
                        COUNT(DISTINCT a.id) as total_articles,
                        SUM(CASE WHEN a.is_read = 0 THEN 1 ELSE 0 END) as unread_articles,
                        SUM(CASE WHEN a.published_at >= datetime('now', '-24 hours') THEN 1 ELSE 0 END) as count_24h,
                        SUM(CASE WHEN a.published_at >= datetime('now', '-48 hours') THEN 1 ELSE 0 END) as count_48h
                    FROM articles a
                    WHERE (
                        a.source_id IN (SELECT source_id FROM source_folders WHERE folder_id = ?)
                        OR a.keyword_id IN (SELECT id FROM keywords WHERE folder_id = ?)
                        OR a.keyword_term IN ({placeholders})
                    )
                """
                c_params = [fid, fid] + list(kw_terms)
            else:
                c_sql = """
                    SELECT 
                        COUNT(DISTINCT a.id) as total_articles,
                        SUM(CASE WHEN a.is_read = 0 THEN 1 ELSE 0 END) as unread_articles,
                        SUM(CASE WHEN a.published_at >= datetime('now', '-24 hours') THEN 1 ELSE 0 END) as count_24h,
                        SUM(CASE WHEN a.published_at >= datetime('now', '-48 hours') THEN 1 ELSE 0 END) as count_48h
                    FROM articles a
                    WHERE (
                        a.source_id IN (SELECT source_id FROM source_folders WHERE folder_id = ?)
                        OR a.keyword_id IN (SELECT id FROM keywords WHERE folder_id = ?)
                    )
                """
                c_params = [fid, fid]

            counts = conn.execute(c_sql, c_params).fetchone()

            f_dict["articles_count"] = counts["total_articles"] or 0
            f_dict["unread_count"] = counts["unread_articles"] or 0
            f_dict["count_24h"] = counts["count_24h"] or 0
            f_dict["count_48h"] = counts["count_48h"] or 0
            result.append(f_dict)
        return result
    finally:
        conn.close()


@app.post("/api/folders", status_code=status.HTTP_201_CREATED)
async def create_folder(payload: FolderCreate, background_tasks: BackgroundTasks):
    """
    Crée un nouveau théâtre de veille unifié (Dossier).
    Active automatiquement la veille mondiale multi-moteurs (Google, Bing, GDELT)
    et rattache les sources RSS sélectionnées.
    """
    conn = get_db_connection()
    try:
        clean_name = payload.name.strip()
        existing = conn.execute("SELECT id FROM folders WHERE lower(name) = lower(?)", (clean_name,)).fetchone()
        if existing:
            raise HTTPException(status_code=400, detail="Un théâtre ou dossier portant ce nom existe déjà.")
        
        cursor = conn.cursor()
        cursor.execute("INSERT INTO folders (name, icon, position) VALUES (?, ?, ?)",
                       (clean_name, payload.icon or "folder", payload.position or 0))
        folder_id = cursor.lastrowid

        # Mots-clés de veille mondiale associés au théâtre
        kw_terms = list(payload.keywords or [])
        if not kw_terms:
            # Auto-provisionner le nom du théâtre comme mot-clé mondial par défaut
            kw_terms.append(clean_name)

        created_keywords = []
        for term in kw_terms:
            clean_term = term.strip()
            if not clean_term or len(clean_term) < 2:
                continue
            
            existing_kw = conn.execute("SELECT id FROM keywords WHERE lower(term) = lower(?)", (clean_term,)).fetchone()
            if existing_kw:
                cursor.execute("UPDATE keywords SET folder_id = ?, is_active = 1 WHERE id = ?", (folder_id, existing_kw["id"]))
                kw_id = existing_kw["id"]
            else:
                cursor.execute("""
                    INSERT INTO keywords (term, category, color, language, is_active, folder_id)
                    VALUES (?, 'Géopolitique', '#3b82f6', 'all', 1, ?)
                """, (clean_term, folder_id))
                kw_id = cursor.lastrowid
            
            created_keywords.append({"id": kw_id, "term": clean_term})
            background_tasks.add_task(sync_keyword, kw_id, clean_term, 'Géopolitique', 'all')

        # Sources RSS rattachées immédiatement au théâtre
        if payload.sources:
            for sid in payload.sources:
                cursor.execute("INSERT OR IGNORE INTO source_folders (source_id, folder_id) VALUES (?, ?)", (sid, folder_id))

        # Source RSS locale optionnelle passée par URL
        if payload.source_url and payload.source_url.strip():
            url = payload.source_url.strip()
            try:
                disc = await discover_feeds(url)
                if disc and disc.get("feeds"):
                    first_feed = disc["feeds"][0]
                    feed_url = first_feed.get("feed_url")
                    feed_name = first_feed.get("name") or clean_name
                    existing_src = conn.execute("SELECT id FROM sources WHERE feed_url = ?", (feed_url,)).fetchone()
                    if existing_src:
                        src_id = existing_src["id"]
                    else:
                        cursor.execute("""
                            INSERT INTO sources (name, feed_url, site_url, favicon_url, category, color, is_active)
                            VALUES (?, ?, ?, ?, 'Presse Directe', '#10b981', 1)
                        """, (feed_name, feed_url, disc.get("site_url") or url, disc.get("favicon_url")))
                        src_id = cursor.lastrowid
                        background_tasks.add_task(sync_single_source, src_id)
                    cursor.execute("INSERT OR IGNORE INTO source_folders (source_id, folder_id) VALUES (?, ?)", (src_id, folder_id))
            except Exception as e:
                logger.warning(f"Auto-découverte impossible pour {url}: {e}")

        conn.commit()
        return {
            "id": folder_id,
            "name": clean_name,
            "icon": payload.icon,
            "position": payload.position,
            "keywords": created_keywords,
            "message": f"Théâtre « {clean_name} » créé avec succès. Veille mondiale lancée."
        }
    finally:
        conn.close()


@app.patch("/api/folders/{folder_id}")
async def update_folder(folder_id: int, payload: FolderUpdate):
    """Met à jour le nom, l'icône ou la position d'un dossier / théâtre."""
    conn = get_db_connection()
    try:
        folder = conn.execute("SELECT id FROM folders WHERE id = ?", (folder_id,)).fetchone()
        if not folder:
            raise HTTPException(status_code=404, detail="Dossier introuvable.")
        
        updates = []
        params = []
        if payload.name is not None:
            updates.append("name = ?")
            params.append(payload.name.strip())
        if payload.icon is not None:
            updates.append("icon = ?")
            params.append(payload.icon.strip())
        if payload.position is not None:
            updates.append("position = ?")
            params.append(payload.position)
        
        if updates:
            params.append(folder_id)
            conn.execute(f"UPDATE folders SET {', '.join(updates)} WHERE id = ?", params)
            conn.commit()
        return {"id": folder_id, "status": "updated"}
    finally:
        conn.close()


@app.delete("/api/folders/{folder_id}")
async def delete_folder(folder_id: int):
    """Supprime un dossier / théâtre (détache les sources et mots-clés sans les supprimer)."""
    conn = get_db_connection()
    try:
        conn.execute("UPDATE keywords SET folder_id = NULL WHERE folder_id = ?", (folder_id,))
        conn.execute("DELETE FROM source_folders WHERE folder_id = ?", (folder_id,))
        conn.execute("DELETE FROM folders WHERE id = ?", (folder_id,))
        conn.commit()
        return {"message": "Théâtre supprimé avec succès."}
    finally:
        conn.close()


@app.post("/api/folders/{folder_id}/sources")
async def add_sources_to_folder(folder_id: int, payload: FolderSourcesPayload):
    """Associe une ou plusieurs sources à un dossier."""
    conn = get_db_connection()
    try:
        for sid in payload.source_ids:
            conn.execute("INSERT OR IGNORE INTO source_folders (source_id, folder_id) VALUES (?, ?)", (sid, folder_id))
        conn.commit()
        return {"folder_id": folder_id, "added_sources": payload.source_ids}
    finally:
        conn.close()


@app.delete("/api/folders/{folder_id}/sources/{source_id}")
async def remove_source_from_folder(folder_id: int, source_id: int):
    """Retire une source d'un dossier."""
    conn = get_db_connection()
    try:
        conn.execute("DELETE FROM source_folders WHERE folder_id = ? AND source_id = ?", (folder_id, source_id))
        conn.commit()
        return {"message": "Source détachée du dossier avec succès."}
    finally:
        conn.close()


@app.patch("/api/sources/{source_id}/folder")
async def update_source_folder_direct(source_id: int, payload: UpdateSourceFolderPayload):
    """Déplace ou réaffecte directement une source vers un théâtre/dossier en 1 clic."""
    conn = get_db_connection()
    try:
        src = conn.execute("SELECT id, name FROM sources WHERE id = ?", (source_id,)).fetchone()
        if not src:
            raise HTTPException(status_code=404, detail="Source introuvable.")

        conn.execute("DELETE FROM source_folders WHERE source_id = ?", (source_id,))
        folder_name = None
        if payload.folder_id and payload.folder_id > 0:
            f = conn.execute("SELECT id, name FROM folders WHERE id = ?", (payload.folder_id,)).fetchone()
            if f:
                conn.execute("INSERT OR IGNORE INTO source_folders (source_id, folder_id) VALUES (?, ?)", (source_id, payload.folder_id))
                folder_name = f["name"]

        conn.commit()
        return {"source_id": source_id, "folder_id": payload.folder_id, "folder_name": folder_name}
    finally:
        conn.close()


@app.post("/api/folders/{folder_id}/keywords")
async def add_keyword_to_folder(folder_id: int, payload: AddFolderKeywordPayload, background_tasks: BackgroundTasks):
    """Ajoute un mot-clé de veille mondiale directement à un théâtre d'opérations."""
    conn = get_db_connection()
    try:
        folder = conn.execute("SELECT id, name FROM folders WHERE id = ?", (folder_id,)).fetchone()
        if not folder:
            raise HTTPException(status_code=404, detail="Théâtre introuvable.")

        clean_term = payload.term.strip()
        existing = conn.execute("SELECT id FROM keywords WHERE lower(term) = lower(?)", (clean_term,)).fetchone()
        if existing:
            conn.execute("UPDATE keywords SET folder_id = ?, is_active = 1 WHERE id = ?", (folder_id, existing["id"]))
            kw_id = existing["id"]
        else:
            cur = conn.cursor()
            cur.execute("""
                INSERT INTO keywords (term, category, color, language, is_active, folder_id)
                VALUES (?, 'Géopolitique', '#3b82f6', ?, 1, ?)
            """, (clean_term, payload.language or 'all', folder_id))
            kw_id = cur.lastrowid

        conn.commit()
        background_tasks.add_task(sync_keyword, kw_id, clean_term, 'Géopolitique', payload.language or 'all')
        return {"id": kw_id, "term": clean_term, "folder_id": folder_id}
    finally:
        conn.close()


@app.delete("/api/folders/{folder_id}/keywords/{keyword_id}")
async def remove_keyword_from_folder(folder_id: int, keyword_id: int):
    """Détache ou supprime un mot-clé d'un théâtre."""
    conn = get_db_connection()
    try:
        conn.execute("UPDATE keywords SET folder_id = NULL WHERE id = ? AND folder_id = ?", (keyword_id, folder_id))
        conn.commit()
        return {"message": "Mot-clé détaché du théâtre avec succès."}
    finally:
        conn.close()


# -------------------------------------------------------------
# ROUTES VUES SAUVEGARDÉES (SAVED VIEWS / INOREADER PRO)
# -------------------------------------------------------------

@app.get("/api/saved-views")
async def api_list_saved_views():
    """Retourne toutes les vues personnalisées sauvegardées."""
    from app.database import get_saved_views
    return get_saved_views()


@app.post("/api/saved-views", status_code=status.HTTP_201_CREATED)
async def api_create_saved_view(payload: SavedViewCreate):
    """Enregistre une nouvelle vue personnalisée avec sa configuration de filtres."""
    from app.database import create_saved_view
    return create_saved_view(payload.name, payload.icon or "🔖", payload.filters_json, payload.position or 0)


@app.patch("/api/saved-views/{view_id}")
async def api_update_saved_view(view_id: int, payload: SavedViewUpdate):
    """Modifie une vue sauvegardée existante."""
    from app.database import update_saved_view
    success = update_saved_view(view_id, payload.name, payload.icon, payload.filters_json, payload.position)
    if not success:
        raise HTTPException(status_code=404, detail="Vue sauvegardée introuvable.")
    return {"id": view_id, "status": "updated"}


@app.delete("/api/saved-views/{view_id}")
async def api_delete_saved_view(view_id: int):
    """Supprime une vue sauvegardée."""
    from app.database import delete_saved_view
    success = delete_saved_view(view_id)
    if not success:
        raise HTTPException(status_code=404, detail="Vue sauvegardée introuvable.")
    return {"message": "Vue sauvegardée supprimée avec succès."}


# -------------------------------------------------------------
# ROUTES TAGS (LABELS INOREADER)
# -------------------------------------------------------------

@app.get("/api/tags")
async def list_tags():
    """Liste tous les tags avec le volume d'articles associés."""
    conn = get_db_connection()
    try:
        rows = conn.execute("""
            SELECT t.id, t.name, t.color, t.created_at, COUNT(at.article_id) as articles_count
            FROM tags t
            LEFT JOIN article_tags at ON at.tag_id = t.id
            GROUP BY t.id
            ORDER BY t.name ASC
        """).fetchall()
        return [dict(r) for r in rows]
    finally:
        conn.close()


@app.post("/api/tags", status_code=status.HTTP_201_CREATED)
async def create_tag(payload: TagCreate):
    """Crée un nouveau tag."""
    conn = get_db_connection()
    try:
        existing = conn.execute("SELECT id FROM tags WHERE lower(name) = lower(?)", (payload.name.strip(),)).fetchone()
        if existing:
            raise HTTPException(status_code=400, detail="Ce tag existe déjà.")
        cursor = conn.cursor()
        cursor.execute("INSERT INTO tags (name, color) VALUES (?, ?)", (payload.name.strip(), payload.color or "#3b82f6"))
        tag_id = cursor.lastrowid
        conn.commit()
        return {"id": tag_id, "name": payload.name.strip(), "color": payload.color}
    finally:
        conn.close()


@app.delete("/api/tags/{tag_id}")
async def delete_tag(tag_id: int):
    """Supprime un tag."""
    conn = get_db_connection()
    try:
        conn.execute("DELETE FROM tags WHERE id = ?", (tag_id,))
        conn.commit()
        return {"message": "Tag supprimé avec succès."}
    finally:
        conn.close()


@app.post("/api/articles/{article_id}/tags")
async def add_tag_to_article(article_id: int, payload: ArticleTagPayload):
    """Associe un tag à un article."""
    conn = get_db_connection()
    try:
        conn.execute("INSERT OR IGNORE INTO article_tags (article_id, tag_id) VALUES (?, ?)", (article_id, payload.tag_id))
        conn.commit()
        tag = conn.execute("SELECT id, name, color FROM tags WHERE id = ?", (payload.tag_id,)).fetchone()
        return {"status": "tagged", "article_id": article_id, "tag": dict(tag) if tag else None}
    finally:
        conn.close()


@app.delete("/api/articles/{article_id}/tags/{tag_id}")
async def remove_tag_from_article(article_id: int, tag_id: int):
    """Retire un tag d'un article."""
    conn = get_db_connection()
    try:
        conn.execute("DELETE FROM article_tags WHERE article_id = ? AND tag_id = ?", (article_id, tag_id))
        conn.commit()
        return {"status": "untagged", "article_id": article_id, "tag_id": tag_id}
    finally:
        conn.close()


# -------------------------------------------------------------
# ROUTES RÈGLES D'AUTOMATISATION (RULES INOREADER)
# -------------------------------------------------------------

@app.get("/api/rules")
async def list_rules():
    """Liste toutes les règles d'automatisation."""
    conn = get_db_connection()
    try:
        rows = conn.execute("SELECT id, name, is_active, conditions_json, actions_json, hit_count, created_at FROM rules ORDER BY id DESC").fetchall()
        return [dict(r) for r in rows]
    finally:
        conn.close()


@app.post("/api/rules", status_code=status.HTTP_201_CREATED)
async def create_rule(payload: RuleCreate):
    """Crée une nouvelle règle d'automatisation."""
    conn = get_db_connection()
    try:
        cursor = conn.cursor()
        cursor.execute("""
            INSERT INTO rules (name, is_active, conditions_json, actions_json, hit_count)
            VALUES (?, ?, ?, ?, 0)
        """, (payload.name.strip(), payload.is_active if payload.is_active is not None else 1, payload.conditions_json, payload.actions_json))
        rule_id = cursor.lastrowid
        conn.commit()
        return {"id": rule_id, "name": payload.name, "is_active": payload.is_active}
    finally:
        conn.close()


@app.patch("/api/rules/{rule_id}/toggle")
async def toggle_rule(rule_id: int):
    """Active ou désactive une règle."""
    conn = get_db_connection()
    try:
        row = conn.execute("SELECT id, is_active FROM rules WHERE id = ?", (rule_id,)).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Règle introuvable.")
        new_state = 0 if row["is_active"] else 1
        conn.execute("UPDATE rules SET is_active = ? WHERE id = ?", (new_state, rule_id))
        conn.commit()
        return {"id": rule_id, "is_active": new_state}
    finally:
        conn.close()


@app.delete("/api/rules/{rule_id}")
async def delete_rule(rule_id: int):
    """Supprime une règle."""
    conn = get_db_connection()
    try:
        conn.execute("DELETE FROM rules WHERE id = ?", (rule_id,))
        conn.commit()
        return {"message": "Règle supprimée avec succès."}
    finally:
        conn.close()


@app.post("/api/admin/purge-retention")
async def trigger_purge_retention(hours: int = Query(48, ge=1, le=168)):
    """Purge immédiatement tous les articles antérieurs à 'hours' heures (hors favoris ⭐ protégés)."""
    purged_count = purge_old_articles(hours=hours)
    return {
        "status": "success",
        "retention_hours": hours,
        "purged_count": purged_count,
        "message": f"Purge effectuée : {purged_count} dépêche(s) expirée(s) supprimée(s)."
    }


# -------------------------------------------------------------
# ROUTES ARTICLES (FTS5 & FILTRAGE AVANCÉ)
# -------------------------------------------------------------

@app.get("/api/articles")
async def get_articles(
    period: str = Query("24h", description="Période : 24h, 48h, all, custom, ou durée relative (ex: 30m, 1h, 8h)"),
    start_date: Optional[str] = Query(None, description="Date de début ISO (si period=custom)"),
    end_date: Optional[str] = Query(None, description="Date de fin ISO (si period=custom)"),
    keyword_id: Optional[int] = Query(None, description="Filtrer par mot-clé ID"),
    source_id: Optional[int] = Query(None, description="Filtrer par source directe ID"),
    folder_id: Optional[int] = Query(None, description="Filtrer par dossier ID"),
    tag_id: Optional[int] = Query(None, description="Filtrer par tag ID"),
    search: Optional[str] = Query(None, description="Recherche booléenne FTS5 (AND, OR, NOT, guillemets)"),
    source: Optional[str] = Query(None, description="Filtrer par agence ou journal source"),
    engine: Optional[str] = Query(None, description="Filtrer par moteur d'acquisition : google, bing, yahoo, direct"),
    bookmarked_only: bool = Query(False, description="Afficher uniquement les articles retenus pour la revue"),
    unread_only: bool = Query(False, description="Afficher uniquement les articles non lus"),
    corroborated_only: bool = Query(False, description="Afficher uniquement les événements corroborés par >= 2 sources"),
    reliability: Optional[str] = Query(None, description="Filtrer par cotation OTAN (ex: A1, B2, ou 'graded' pour tout article coté)"),
    has_note: Optional[bool] = Query(None, description="Filtrer les articles avec note d'analyste"),
    entity: Optional[str] = Query(None, description="Filtrer par entité stratégique détectée"),
    page: int = Query(1, ge=1),
    limit: int = Query(48, ge=1, le=2000)
):
    """
    Endpoint principal : Moteur de filtrage temporel et booléen croisé ultra-performant.
    Supporte FTS5 SQLite, dossiers de flux, tags d'investigation et ranking BM25.
    """
    conn = get_db_connection()
    try:
        where_clauses = ["1=1"]
        params = []
        now_utc = datetime.now(timezone.utc)

        # 1. Filtre temporel (supporte 5m, 10m, 15m, 30m, 45m, 1h, 2h, 3h, 4h, 6h, 8h, 12h, 24h, 48h, 7d, 30d, all, custom)
        if period == "custom":
            if start_date:
                where_clauses.append("a.published_at >= ?")
                params.append(f"{start_date}T00:00:00Z")
            if end_date:
                where_clauses.append("a.published_at <= ?")
                params.append(f"{end_date}T23:59:59Z")
        elif period and period.strip().lower() != "all":
            clean_period = period.strip().lower()
            m = re.match(r"^(\d+)\s*(m|min|mins|minute|minutes|h|hr|hrs|hour|hours|heure|heures|d|j|day|days|jour|jours)$", clean_period)
            if m:
                val = int(m.group(1))
                unit = m.group(2)
                if unit in ("m", "min", "mins", "minute", "minutes"):
                    delta = timedelta(minutes=val)
                elif unit in ("h", "hr", "hrs", "hour", "hours", "heure", "heures"):
                    delta = timedelta(hours=val)
                elif unit in ("d", "j", "day", "days", "jour", "jours"):
                    delta = timedelta(days=val)
                else:
                    delta = timedelta(hours=24)
                cutoff = (now_utc - delta).isoformat()
                where_clauses.append("a.published_at >= ?")
                params.append(cutoff)
            elif clean_period == "24h":
                cutoff = (now_utc - timedelta(hours=24)).isoformat()
                where_clauses.append("a.published_at >= ?")
                params.append(cutoff)
            elif clean_period == "48h":
                cutoff = (now_utc - timedelta(hours=48)).isoformat()
                where_clauses.append("a.published_at >= ?")
                params.append(cutoff)
            elif clean_period in ("7d", "7j"):
                cutoff = (now_utc - timedelta(days=7)).isoformat()
                where_clauses.append("a.published_at >= ?")
                params.append(cutoff)
            elif clean_period in ("30d", "30j"):
                cutoff = (now_utc - timedelta(days=30)).isoformat()
                where_clauses.append("a.published_at >= ?")
                params.append(cutoff)

        # 2. Filtre par mot-clé (inclut les dépêches assignées et celles mentionnant le terme dans le titre)
        if keyword_id:
            kw_row = conn.execute("SELECT term FROM keywords WHERE id = ?", (keyword_id,)).fetchone()
            if kw_row:
                kw_term = kw_row["term"].strip()
                where_clauses.append("(a.keyword_id = ? OR a.title LIKE ?)")
                params.extend([keyword_id, f"%{kw_term}%"])
            else:
                where_clauses.append("a.keyword_id = ?")
                params.append(keyword_id)

        # 3. Filtre par source directe ID
        if source_id and (not engine or engine == "direct"):
            where_clauses.append("a.source_id = ?")
            params.append(source_id)

        # 4. Filtre par Catégorie Géopolitique (Théâtres d'opérations souverains & Vue Corne)
        if folder_id:
            folder_row = conn.execute("SELECT name FROM folders WHERE id = ?", (folder_id,)).fetchone()
            if folder_row:
                f_name_clean = folder_row["name"].strip()
                kw_terms = set()

                # Keywords explicitement rattachés à ce théâtre
                folder_kws = conn.execute("SELECT term FROM keywords WHERE folder_id = ?", (folder_id,)).fetchall()
                for kr in folder_kws:
                    kw_terms.add(kr["term"])

                if "Corne" in f_name_clean:
                    kw_terms.update(['Djibouti', 'Éthiopie', 'Érythrée', 'Eritrea', 'Somalie', 'Somaliland', "Corne de l'Afrique"])
                elif "Djibouti" in f_name_clean:
                    kw_terms.add('Djibouti')
                elif "Éthiopie" in f_name_clean or "Ethiopie" in f_name_clean:
                    kw_terms.update(['Éthiopie', 'Tigré', 'Amhara'])
                elif "Érythrée" in f_name_clean or "Erythree" in f_name_clean or "Eritrea" in f_name_clean:
                    kw_terms.update(['Érythrée', 'Eritrea'])
                elif "Somaliland" in f_name_clean and "Somalie" not in f_name_clean:
                    kw_terms.add('Somaliland')
                elif "Somalie" in f_name_clean or "Somalia" in f_name_clean:
                    kw_terms.update(['Somalie', 'Somaliland'])
                elif "Yémen" in f_name_clean or "Yemen" in f_name_clean or "Mer Rouge" in f_name_clean:
                    kw_terms.update(['Yémen', 'Houthis / Mer Rouge'])
                elif "Terrorisme" in f_name_clean or "Shabaab" in f_name_clean:
                    kw_terms.update(['Terrorisme', 'Al-Shabaab / Terrorisme'])
                elif not kw_terms:
                    kw_rows = conn.execute("SELECT term FROM keywords WHERE lower(term) = lower(?) OR lower(?) LIKE '%' || lower(term) || '%'", (f_name_clean, f_name_clean)).fetchall()
                    for kr in kw_rows:
                        kw_terms.add(kr["term"])

                if kw_terms:
                    placeholders = ", ".join("?" for _ in kw_terms)
                    where_clauses.append(f"""(
                        a.source_id IN (SELECT source_id FROM source_folders WHERE folder_id = ?)
                        OR a.keyword_id IN (SELECT id FROM keywords WHERE folder_id = ?)
                        OR a.keyword_term IN ({placeholders})
                    )""")
                    params.append(folder_id)
                    params.append(folder_id)
                    params.extend(list(kw_terms))
                else:
                    where_clauses.append("""(
                        a.source_id IN (SELECT source_id FROM source_folders WHERE folder_id = ?)
                        OR a.keyword_id IN (SELECT id FROM keywords WHERE folder_id = ?)
                    )""")
                    params.append(folder_id)
                    params.append(folder_id)

        # 5. Filtre par Tag (Inoreader Tags)
        if tag_id:
            where_clauses.append("a.id IN (SELECT article_id FROM article_tags WHERE tag_id = ?)")
            params.append(tag_id)

        # 6. Filtre par sélection revue de presse
        if bookmarked_only:
            where_clauses.append("a.is_bookmarked = 1")

        # 7. Filtre par statut non-lu
        if unread_only:
            where_clauses.append("a.is_read = 0")

        # 8. Filtre par source / journal
        if source and source.strip():
            where_clauses.append("a.source_name = ?")
            params.append(source.strip())

        # 9. Filtre par moteur d'acquisition (Google News, Bing News, Yahoo News, Direct)
        if engine and engine.strip():
            where_clauses.append("a.engine = ?")
            params.append(engine.strip())

        # 10. Recherche Plein Texte SQLite FTS5 booléenne (Axe 4 / Correction 4)
        fts_query_str = None
        if search and search.strip():
            fts_query_str = sanitize_fts_query(search.strip())
            if fts_query_str:
                where_clauses.append("a.id IN (SELECT rowid FROM articles_fts WHERE articles_fts MATCH ?)")
                params.append(fts_query_str)
            else:
                clean_search = f"%{search.strip()}%"
                where_clauses.append("(a.title LIKE ? OR a.summary LIKE ? OR a.content_clean LIKE ? OR a.title_fr LIKE ? OR a.content_fr LIKE ?)")
                params.extend([clean_search, clean_search, clean_search, clean_search, clean_search])

        # 11. Filtre par cotation OTAN (Chantier 5 V4)
        if reliability and reliability.strip():
            rel_clean = reliability.strip().upper()
            if rel_clean in ("GRADED", "ALL", "TRUE"):
                where_clauses.append("a.reliability_score IS NOT NULL AND trim(a.reliability_score) != ''")
            else:
                where_clauses.append("upper(trim(a.reliability_score)) = ?")
                params.append(rel_clean)

        # 12. Filtre par présence de note d'analyste (Chantier 5 V4)
        if has_note is True:
            where_clauses.append("a.analyst_note IS NOT NULL AND trim(a.analyst_note) != ''")
        elif has_note is False:
            where_clauses.append("(a.analyst_note IS NULL OR trim(a.analyst_note) = '')")

        # 13. Filtre par entité stratégique (Chantier 5 V4)
        if entity and entity.strip():
            where_clauses.append("a.detected_entities_json LIKE ?")
            params.append(f"%{entity.strip()}%")

        where_sql = " AND ".join(where_clauses)

        # Comptage total pour la pagination
        count_query = f"SELECT COUNT(*) FROM articles a WHERE {where_sql}"
        total_items = conn.execute(count_query, params).fetchone()[0]

        # Tri : par pertinence FTS5 BM25 si recherche active, sinon par date décroissante
        if fts_query_str:
            order_sql = "ORDER BY (SELECT rank FROM articles_fts WHERE rowid = a.id) ASC, a.published_at DESC"
        else:
            order_sql = "ORDER BY a.published_at DESC"

        # Récupération paginée des résultats
        fetch_limit = max(limit, 300) if corroborated_only else limit
        offset = 0 if corroborated_only else (page - 1) * limit
        articles_query = f"""
            SELECT 
                a.id, a.guid_hash, a.title, a.url, a.source_name, a.source_favicon,
                a.published_at, a.summary, a.content_clean, a.image_url, a.reading_time_min,
                a.keyword_id, a.keyword_term, a.source_id, a.is_read, a.is_bookmarked,
                COALESCE(a.engine, 'google') as engine,
                a.title_fr, a.content_fr, a.translation_status,
                a.local_image_path, a.is_sanctuarized, a.sanctuarized_at,
                a.author, a.detected_entities_json, a.sdat_rubrique, a.bulletin_order,
                COALESCE(a.analyst_note, '') as analyst_note,
                COALESCE(a.reliability_score, '') as reliability_score,
                COALESCE(s.source_type, 'presse_indep') as source_type,
                k.color as keyword_color, k.category as keyword_category,
                s.color as source_color
            FROM articles a
            LEFT JOIN keywords k ON a.keyword_id = k.id
            LEFT JOIN sources s ON a.source_id = s.id
            WHERE {where_sql}
            {order_sql}
            LIMIT ? OFFSET ?
        """
        articles_params = list(params) + [fetch_limit, offset]
        rows = conn.execute(articles_query, articles_params).fetchall()

        items = []
        for r in rows:
            item = dict(r)
            item["published_relative"] = format_relative_date(item.get("published_at", ""))
            items.append(item)

        # Enrichissement avec les tags attribués à chaque article
        article_ids = [it["id"] for it in items]
        if article_ids:
            placeholders = ",".join("?" for _ in article_ids)
            tag_rows = conn.execute(f"""
                SELECT at.article_id, t.id, t.name, t.color, at.rule_id, at.matched_term, r.name as rule_name
                FROM article_tags at
                JOIN tags t ON t.id = at.tag_id
                LEFT JOIN rules r ON r.id = at.rule_id
                WHERE at.article_id IN ({placeholders})
                ORDER BY t.name ASC
            """, article_ids).fetchall()
            tags_map = {}
            for tr in tag_rows:
                tags_map.setdefault(tr["article_id"], []).append({
                    "id": tr["id"],
                    "name": tr["name"],
                    "color": tr["color"],
                    "rule_id": tr["rule_id"],
                    "matched_term": tr["matched_term"],
                    "rule_name": tr["rule_name"]
                })
            for it in items:
                it["tags"] = tags_map.get(it["id"], [])
        else:
            for it in items:
                it["tags"] = []

        # Calcul de recoupement multi-sources (Story Clustering) au sein du lot retourné
        _stop_cluster = {"dans", "pour", "avec", "plus", "sont", "cette", "après", "contre", "entre", "vers", "from", "with", "that", "this", "have", "over", "after", "into", "their", "about"}
        item_token_sets = []
        for it in items:
            raw_t = (it.get("title_fr") or it.get("title") or "").lower()
            toks = {w for w in re.findall(r"[a-z\u00c0-\u017f]{4,}", raw_t) if w not in _stop_cluster}
            item_token_sets.append(toks)

        for idx_a, it_a in enumerate(items):
            toks_a = item_token_sets[idx_a]
            corroborated_sources = {it_a.get("source_name") or "Presse"}
            corroborated_articles = []
            if len(toks_a) >= 2:
                for idx_b, it_b in enumerate(items):
                    if idx_a == idx_b:
                        continue
                    toks_b = item_token_sets[idx_b]
                    if len(toks_a.intersection(toks_b)) >= 3:
                        s_name = it_b.get("source_name") or "Presse"
                        corroborated_sources.add(s_name)
                        corroborated_articles.append({
                            "id": it_b["id"],
                            "title": it_b.get("title_fr") or it_b.get("title"),
                            "source_name": s_name,
                            "published_at": it_b.get("published_at"),
                            "published_relative": it_b.get("published_relative") or format_relative_date(it_b.get("published_at", "")),
                            "url": it_b.get("url"),
                            "engine": it_b.get("engine", "google"),
                            "is_read": it_b.get("is_read", 0),
                            "is_bookmarked": it_b.get("is_bookmarked", 0)
                        })
            it_a["corroborated_count"] = len(corroborated_sources)
            it_a["corroborated_sources"] = sorted(list(corroborated_sources))
            it_a["corroborated_articles"] = corroborated_articles

        if corroborated_only:
            items = [it for it in items if it.get("corroborated_count", 1) >= 2]
            total_items = len(items)
            start_idx = (page - 1) * limit
            items = items[start_idx:start_idx + limit]

        total_pages = max(1, (total_items + limit - 1) // limit)

        return {
            "total": total_items,
            "page": page,
            "limit": limit,
            "total_pages": total_pages,
            "period": period,
            "items": items
        }
    finally:
        conn.close()


@app.get("/api/articles/{article_id}")
async def get_article_detail(article_id: int):
    """Retourne l'article complet avec son texte propre et ses tags pour le lecteur immersif."""
    conn = get_db_connection()
    try:
        row = conn.execute("""
            SELECT 
                a.*, k.color as keyword_color, k.category as keyword_category
            FROM articles a
            LEFT JOIN keywords k ON a.keyword_id = k.id
            WHERE a.id = ?
        """, (article_id,)).fetchone()

        if not row:
            raise HTTPException(status_code=404, detail="Article introuvable.")

        # Marquer comme lu
        conn.execute("UPDATE articles SET is_read = 1 WHERE id = ?", (article_id,))
        conn.commit()

        article = dict(row)
        article["published_relative"] = format_relative_date(article.get("published_at", ""))

        # Tags de l'article (avec traçabilité d'attribution V4)
        tags_rows = conn.execute("""
            SELECT t.id, t.name, t.color, at.rule_id, at.matched_term, r.name as rule_name
            FROM tags t
            JOIN article_tags at ON at.tag_id = t.id
            LEFT JOIN rules r ON r.id = at.rule_id
            WHERE at.article_id = ?
            ORDER BY t.name ASC
        """, (article_id,)).fetchall()
        article["tags"] = [dict(t) for t in tags_rows]

        # Recherche des articles recoupés (Story Clustering multi-sources dans la fenêtre +- 48h)
        _stop_cluster = {"dans", "pour", "avec", "plus", "sont", "cette", "après", "contre", "entre", "vers", "from", "with", "that", "this", "have", "over", "after", "into", "their", "about"}
        title_for_tokens = (article.get("title_fr") or article.get("title") or "").lower()
        lead_tokens = {w for w in re.findall(r"[a-z\u00c0-\u017f]{4,}", title_for_tokens) if w not in _stop_cluster}

        corroborated_list = []
        corroborated_sources_set = {article.get("source_name") or "Presse"}
        if len(lead_tokens) >= 2:
            art_pub = article.get("published_at") or datetime.now(timezone.utc).isoformat()
            cand_rows = conn.execute("""
                SELECT id, title, title_fr, source_name, published_at, url, engine, is_read, is_bookmarked
                FROM articles
                WHERE id != ?
                  AND published_at >= datetime(?, '-48 hours')
                  AND published_at <= datetime(?, '+48 hours')
                ORDER BY published_at DESC
                LIMIT 300
            """, (article_id, art_pub, art_pub)).fetchall()

            for c_row in cand_rows:
                c_title = (c_row["title_fr"] or c_row["title"] or "").lower()
                c_toks = {w for w in re.findall(r"[a-z\u00c0-\u017f]{4,}", c_title) if w not in _stop_cluster}
                if len(lead_tokens.intersection(c_toks)) >= 3:
                    s_name = c_row["source_name"] or "Presse"
                    corroborated_sources_set.add(s_name)
                    corroborated_list.append({
                        "id": c_row["id"],
                        "title": c_row["title_fr"] or c_row["title"],
                        "source_name": s_name,
                        "published_at": c_row["published_at"],
                        "published_relative": format_relative_date(c_row["published_at"] or ""),
                        "url": c_row["url"],
                        "engine": c_row["engine"] or "google",
                        "is_read": c_row["is_read"],
                        "is_bookmarked": c_row["is_bookmarked"]
                    })

        article["corroborated_count"] = len(corroborated_sources_set)
        article["corroborated_sources"] = sorted(list(corroborated_sources_set))
        article["corroborated_articles"] = corroborated_list

        return article
    finally:
        conn.close()


@app.post("/api/articles/{article_id}/bookmark")
async def toggle_article_bookmark(article_id: int, background_tasks: BackgroundTasks):
    """
    Bascule le statut favori / sélection pour la revue de presse (⭐).
    Déclenche automatiquement en tâche de fond la traduction française
    et la sanctuarisation de l'image locale en JPEG pur via Pillow (Axe 4, 6 & Correction 1).
    """
    conn = get_db_connection()
    try:
        row = conn.execute("SELECT id, is_bookmarked, keyword_term, sdat_rubrique FROM articles WHERE id = ?", (article_id,)).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Article introuvable.")
        
        new_val = 0 if row["is_bookmarked"] else 1
        if new_val == 1:
            rubrique = row["sdat_rubrique"] or normalize_rubrique(None, row["keyword_term"])
            conn.execute("""
                UPDATE articles 
                SET is_bookmarked = 1, sdat_rubrique = ?
                WHERE id = ?
            """, (rubrique, article_id))
            conn.commit()

            # Automatisation Axe 4 & 6 : traduction et sanctuarisation locale en arrière-plan
            background_tasks.add_task(translate_article_to_french, article_id)
            background_tasks.add_task(sanctuarize_article_media, article_id)
        else:
            conn.execute("UPDATE articles SET is_bookmarked = 0 WHERE id = ?", (article_id,))
            conn.commit()

        return {
            "id": article_id,
            "is_bookmarked": bool(new_val),
            "message": "Article retenu pour la revue de presse (traduction et sanctuarisation en cours)" if new_val else "Article retiré de la revue"
        }
    finally:
        conn.close()


@app.post("/api/articles/mark-all-read")
async def mark_all_articles_read(keyword_id: Optional[int] = None):
    """Marque tous les articles (ou ceux d'un mot-clé) comme lus (raccourci Shift+A)."""
    conn = get_db_connection()
    try:
        if keyword_id:
            conn.execute("UPDATE articles SET is_read = 1 WHERE keyword_id = ?", (keyword_id,))
        else:
            conn.execute("UPDATE articles SET is_read = 1")
        conn.commit()
        return {"message": "Tous les articles ont été marqués comme lus."}
    finally:
        conn.close()


@app.post("/api/sync")
async def trigger_sync(background_tasks: BackgroundTasks):
    """Déclenche manuellement une synchronisation globale de tous les mots-clés actifs."""
    background_tasks.add_task(run_sync_all_active_keywords)
    return {"message": "Synchronisation globale lancée en arrière-plan.", "status": "processing"}


@app.post("/api/backup")
async def trigger_backup():
    """Déclenche une sauvegarde SQLite immédiate."""
    backup_path = backup_database()
    return {"message": "Sauvegarde SQLite réussie.", "backup_file": os.path.basename(backup_path)}


@app.post("/api/purge")
async def trigger_purge(hours: int = 48):
    """Déclenche manuellement la purge 48h (protège les favoris)."""
    count = purge_old_articles(hours)
    return {"message": f"Purge effectuée : {count} article(s) supprimé(s).", "deleted_count": count}


@app.post("/api/maintenance/clean-garbage")
async def clean_garbage_articles():
    """Élimine tous les faux articles et segments vidéo tronqués (TF1+, tirets)."""
    conn = get_db_connection()
    try:
        res = conn.execute("""
            DELETE FROM articles
            WHERE title LIKE '%- - TF1%'
               OR title LIKE '%TF1+%'
               OR title LIKE '%tf1.fr%'
               OR trim(title) = '-'
               OR trim(title) = '- -'
               OR length(trim(title)) < 10
        """)
        deleted = res.rowcount
        conn.commit()
        return {"message": f"{deleted} faux article(s) ou déchet(s) supprimé(s).", "deleted": deleted}
    finally:
        conn.close()


@app.post("/api/maintenance/sanitize-consent")
async def trigger_sanitize_consent():
    """Assainit rétroactivement tous les articles pollués par le bandeau RGPD Google Consent."""
    cleaned = sanitize_existing_articles_in_db()
    return {
        "message": f"{cleaned} article(s) assaini(s) avec succès. Bandeau Google Consent éliminé.",
        "cleaned_count": cleaned
    }


# -------------------------------------------------------------
# ROUTES CHANTIER 3 (SDAT STRATEGIC SUITE)
# -------------------------------------------------------------

class BulletinMetaPayload(BaseModel):
    sdat_rubrique: Optional[str] = None
    bulletin_order: Optional[int] = 0
    bulletin_title_override: Optional[str] = None
    bulletin_summary_override: Optional[str] = None
    bulletin_included: Optional[int] = 1
    analyst_note: Optional[str] = None
    reliability_score: Optional[str] = None


class BulletinReorderPayload(BaseModel):
    ordered_ids: List[int]


class BulletinDraftPayload(BaseModel):
    edition: Optional[str] = "matin"
    period_filter: Optional[str] = "all"
    density_mode: Optional[str] = "complet"
    chief_note: Optional[str] = ""


class BulletinArchivePayload(BaseModel):
    edition: Optional[str] = "Matinée"
    period_filter: Optional[str] = "all"
    density_mode: Optional[str] = "complet"
    chief_note: Optional[str] = ""
    unstar_after: Optional[bool] = False


class AnalystNotePayload(BaseModel):
    analyst_note: Optional[str] = ""
    reliability_score: Optional[str] = ""


class CreateEntityAliasPayload(BaseModel):
    canonical_name: str
    alias: str
    category: Optional[str] = "Entité"
    color: Optional[str] = "#3b82f6"


class AddTelegramPayload(BaseModel):
    channel: str
    name: Optional[str] = None
    category: Optional[str] = "OSINT Terrain"
    folder_id: Optional[int] = None


class TranslateBatchRequest(BaseModel):
    article_ids: List[int]


@app.post("/api/articles/translate-batch")
async def translate_batch_endpoint(req: TranslateBatchRequest):
    """Traduit un lot d'articles en tâche asynchrone non-bloquante pour affichage instantané."""
    if not req.article_ids:
        return {"translated": {}}
    results = {}
    target_ids = req.article_ids[:30]
    for art_id in target_ids:
        res = await asyncio.to_thread(translate_article_to_french, art_id)
        results[str(art_id)] = res
    return {"translated": results}


@app.post("/api/articles/{article_id}/translate")
async def translate_article_endpoint(article_id: int, force: bool = False):
    """Traduit à la volée en français le titre et le contenu de l'article (Axe 4)."""
    result = await asyncio.to_thread(translate_article_to_french, article_id, force=force)
    if "error" in result:
        raise HTTPException(status_code=404, detail=result["error"])
    return result


@app.post("/api/admin/sanctuary-french")
async def trigger_sanctuary_french():
    """Sanctuarise immédiatement et de façon définitive tous les articles francophones."""
    stats = await asyncio.to_thread(sanctuary_french_articles_in_db)
    return {"status": "ok", "stats": stats}


@app.post("/api/articles/{article_id}/sanctuarize")
async def sanctuarize_article_endpoint(article_id: int):
    """Sanctuarise immédiatement l'image distante en JPEG pur local (Axe 6 & Correction 1)."""
    local_path = await sanctuarize_article_media(article_id)
    return {
        "id": article_id,
        "local_image_path": local_path,
        "is_sanctuarized": bool(local_path)
    }


@app.put("/api/articles/{article_id}/bulletin-meta")
async def update_article_bulletin_meta(article_id: int, payload: BulletinMetaPayload):
    """Met à jour les métadonnées et surcharges éditoriales du bulletin pour un article (Phase V5)."""
    rub = normalize_rubrique(payload.sdat_rubrique) if payload.sdat_rubrique else None
    with get_db_connection() as conn:
        row = conn.execute("SELECT id FROM articles WHERE id = ?", (article_id,)).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Article introuvable.")

        updates = []
        params = []
        if payload.sdat_rubrique is not None:
            updates.append("sdat_rubrique = ?")
            params.append(rub)
        if payload.bulletin_order is not None:
            updates.append("bulletin_order = ?")
            params.append(payload.bulletin_order)
        if payload.bulletin_title_override is not None:
            updates.append("bulletin_title_override = ?")
            params.append(payload.bulletin_title_override.strip() or None)
        if payload.bulletin_summary_override is not None:
            updates.append("bulletin_summary_override = ?")
            params.append(payload.bulletin_summary_override.strip() or None)
        if payload.bulletin_included is not None:
            updates.append("bulletin_included = ?")
            params.append(payload.bulletin_included)
        if payload.analyst_note is not None:
            updates.append("analyst_note = ?")
            params.append(payload.analyst_note.strip())
        if payload.reliability_score is not None:
            updates.append("reliability_score = ?")
            params.append(payload.reliability_score.strip().upper())

        if updates:
            params.append(article_id)
            conn.execute(f"UPDATE articles SET {', '.join(updates)} WHERE id = ?", params)
            conn.commit()

    return {
        "id": article_id,
        "sdat_rubrique": rub,
        "bulletin_order": payload.bulletin_order,
        "bulletin_title_override": payload.bulletin_title_override,
        "bulletin_summary_override": payload.bulletin_summary_override,
        "bulletin_included": payload.bulletin_included,
        "analyst_note": payload.analyst_note,
        "reliability_score": payload.reliability_score
    }


@app.patch("/api/articles/{article_id}/note")
async def update_article_analyst_note(article_id: int, payload: AnalystNotePayload):
    """Enregistre la note opérationnelle de l'analyste et la cotation OTAN (A1, B2, C3)."""
    note_clean = (payload.analyst_note or "").strip()
    score_clean = (payload.reliability_score or "").strip()
    with get_db_connection() as conn:
        row = conn.execute("SELECT id FROM articles WHERE id = ?", (article_id,)).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Article introuvable.")
        conn.execute(
            "UPDATE articles SET analyst_note = ?, reliability_score = ? WHERE id = ?",
            (note_clean, score_clean, article_id),
        )
        conn.commit()
    return {
        "id": article_id,
        "analyst_note": note_clean,
        "reliability_score": score_clean,
        "status": "saved",
    }


@app.get("/api/articles/{article_id}/fiche")
async def get_article_fiche_html(article_id: int):
    """
    Retourne la Fiche d'Incident / Renseignement unitaire A4 haute fidélité
    normée pour la Direction Générale de la Police Nationale (DGPN/SDAT).
    """
    html_content = render_single_article_fiche_html(article_id)
    return Response(content=html_content, media_type="text/html; charset=utf-8")


async def process_background_fulltext_batch(batch_size: int = 15) -> Dict[str, Any]:
    """
    Tâche de fond SDAT V4 :
    Résout le texte intégral des dépêches (Google News / résumés tronqués < 150 car)
    par petits lots de 15 dépêches max avec temporisation douce (2s) et arrêt immédiat sur 429.
    """
    conn = get_db_connection()
    try:
        rows = conn.execute("""
            SELECT id, title, url, summary, content_clean, image_url, fulltext_attempts
            FROM articles
            WHERE fulltext_attempts < 2
              AND (
                length(coalesce(content_clean, '')) < 150
                OR url LIKE '%news.google.com%'
              )
            ORDER BY 
              (is_bookmarked = 1 OR EXISTS (
                  SELECT 1 FROM article_tags WHERE article_id = articles.id AND tag_id IN (1, 506)
              )) DESC,
              published_at DESC
            LIMIT ?
        """, (batch_size,)).fetchall()
        candidates = [dict(r) for r in rows]
    finally:
        conn.close()

    if not candidates:
        logger.debug("Tâche de fond texte intégral : aucune dépêche en attente d'enrichissement.")
        return {"processed": 0, "success": 0, "candidates": 0}

    logger.info(f"Tâche de fond texte intégral : traitement d'un lot de {len(candidates)} dépêches...")
    processed = 0
    success = 0
    hit_rate_limit = False

    for c in candidates:
        art_id = c["id"]
        orig_url = c["url"] or ""
        orig_sum = c["summary"] or c["title"] or ""
        orig_img = c["image_url"] or ""
        old_clean = c["content_clean"] or ""
        attempts = (c.get("fulltext_attempts") or 0) + 1

        try:
            final_url, new_content, new_img, reading_time = await enrich_article(orig_url, orig_sum, orig_img)
            has_better_content = bool(new_content and len(new_content) > max(150, len(old_clean)))
            final_clean = new_content if has_better_content else (old_clean or orig_sum)
            now_iso = datetime.now(timezone.utc).isoformat()

            entities_json = detect_article_entities(c["title"] or "", final_clean)

            with get_db_connection() as db:
                db.execute("""
                    UPDATE articles
                    SET url = ?,
                        original_resolved_url = COALESCE(original_resolved_url, ?),
                        content_clean = ?,
                        image_url = COALESCE(?, image_url),
                        reading_time_min = ?,
                        detected_entities_json = ?,
                        fulltext_attempts = ?,
                        fulltext_resolved_at = ?
                    WHERE id = ?
                """, (
                    final_url,
                    final_url if final_url != orig_url else None,
                    final_clean,
                    new_img,
                    reading_time,
                    entities_json,
                    attempts,
                    now_iso if has_better_content else None,
                    art_id
                ))
                db.commit()

            processed += 1
            if has_better_content:
                success += 1
                asyncio.create_task(asyncio.to_thread(translate_article_to_french, art_id, True))

            await asyncio.sleep(2.0)

        except httpx.HTTPStatusError as e_http:
            if e_http.response.status_code == 429:
                logger.warning(f"Texte intégral : HTTP 429 sur {orig_url[:60]}, interruption du lot.")
                hit_rate_limit = True
                break
        except Exception as e_err:
            logger.debug(f"Erreur enrichissement dépêche #{art_id}: {e_err}")
            with get_db_connection() as db:
                db.execute("UPDATE articles SET fulltext_attempts = ? WHERE id = ?", (attempts, art_id))
                db.commit()
            processed += 1
            await asyncio.sleep(1.0)

    logger.info(f"Tâche de fond texte intégral terminée : {processed} traités, {success} enrichis (429: {hit_rate_limit}).")
    return {"processed": processed, "success": success, "candidates": len(candidates), "rate_limited": hit_rate_limit}


@app.post("/api/admin/resolve-fulltext-batch")
async def trigger_fulltext_batch(batch_size: int = Query(15, ge=1, le=50)):
    """Déclenche manuellement un lot de résolution de texte intégral."""
    result = await process_background_fulltext_batch(batch_size=batch_size)
    return result


@app.post("/api/articles/{article_id}/extract-fulltext")
async def extract_article_fulltext_endpoint(article_id: int):
    """
    Décode l'URL Google News (si applicable), aspire le texte intégral de la dépêche via
    enrich_article (httpx + curl_cffi + trafilatura), ré-extrait les entités NER,
    et traduit immédiatement le corps complet en français.
    """
    conn = get_db_connection()
    try:
        row = conn.execute(
            "SELECT id, title, url, summary, content_clean, image_url FROM articles WHERE id = ?",
            (article_id,),
        ).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Article introuvable.")
        orig_url = row["url"] or ""
        orig_summary = row["summary"] or row["title"] or ""
        orig_img = row["image_url"] or ""
        old_clean = row["content_clean"] or ""
    finally:
        conn.close()

    # 1. Décodage + extraction plein texte
    final_url, new_content, new_img, reading_time = await enrich_article(orig_url, orig_summary, orig_img)
    final_clean = new_content if (new_content and len(new_content) > len(old_clean)) else (old_clean or orig_summary)

    # 2. Ré-indexation NER sur le texte intégral
    entities_json = detect_article_entities(row["title"] or "", final_clean)

    conn = get_db_connection()
    try:
        conn.execute(
            """
            UPDATE articles
            SET url = ?, content_clean = ?, image_url = COALESCE(?, image_url),
                reading_time_min = ?, detected_entities_json = ?
            WHERE id = ?
            """,
            (final_url, final_clean, new_img, reading_time, entities_json, article_id),
        )
        conn.commit()
    finally:
        conn.close()

    # 3. Traduction française forcée sur le nouveau texte intégral
    tr_res = await asyncio.to_thread(translate_article_to_french, article_id, True)

    conn = get_db_connection()
    try:
        updated = conn.execute("SELECT * FROM articles WHERE id = ?", (article_id,)).fetchone()
        art_dict = dict(updated) if updated else {}
        art_dict["translation_result"] = tr_res
        return art_dict
    finally:
        conn.close()


@app.get("/api/sitrep")
async def get_geopolitical_sitrep(hours: int = Query(24, ge=1, le=168)):
    """
    Cockpit Géopolitique SITREP : Synthèse opérationnelle temps réel (Théâtres, Radar NER,
    Clusters d'événements corroborés multi-sources, et Alertes #Prioritaire).
    """
    import json as _json
    conn = get_db_connection()
    try:
        now_utc = datetime.now(timezone.utc)
        cutoff_iso = (now_utc - timedelta(hours=hours)).isoformat()
        cutoff_48h = (now_utc - timedelta(hours=48)).isoformat()

        # 1. Articles de la fenêtre temporelle
        rows = conn.execute(
            """
            SELECT a.id, a.title, a.title_fr, a.source_name, a.url, a.published_at, a.engine,
                   a.keyword_id, a.keyword_term, a.source_id, a.is_read, a.is_bookmarked,
                   a.detected_entities_json, a.analyst_note, a.reliability_score
            FROM articles a
            WHERE a.published_at >= ?
            ORDER BY a.published_at DESC
            """,
            (cutoff_iso,),
        ).fetchall()

        total_period = len(rows)
        unread_period = sum(1 for r in rows if not r["is_read"])

        # Répartition par moteur sur la période
        by_engine = {}
        for r in rows:
            eng = r["engine"] or "google"
            by_engine[eng] = by_engine.get(eng, 0) + 1

        # 2. Radar des Entités Stratégiques (NER)
        entity_counts = {}
        entity_by_cat = {}
        for r in rows:
            raw_ent = r["detected_entities_json"]
            if not raw_ent:
                continue
            try:
                ents = _json.loads(raw_ent)
                if isinstance(ents, list):
                    for e in ents:
                        name = e.get("name")
                        cat = e.get("category") or "Entité"
                        color = e.get("color") or "#3b82f6"
                        if not name:
                            continue
                        key = (name, cat, color)
                        entity_counts[key] = entity_counts.get(key, 0) + 1
                        cat_map = entity_by_cat.setdefault(cat, {})
                        cat_map[name] = cat_map.get(name, 0) + 1
            except Exception:
                continue

        top_entities = [
            {"name": k[0], "category": k[1], "color": k[2], "count": v}
            for k, v in sorted(entity_counts.items(), key=lambda x: x[1], reverse=True)[:18]
        ]

        # 3. Clusters d'événements corroborés (Multi-Sources >= 2 médias distincts)
        _stop = {"dans", "pour", "avec", "plus", "sont", "cette", "après", "contre", "entre", "vers", "from", "with", "that", "this", "have", "over", "after", "into", "their", "about"}
        art_list = [dict(r) for r in rows[:250]]
        tok_sets = []
        for it in art_list:
            t_str = (it.get("title_fr") or it.get("title") or "").lower()
            tok_sets.append({w for w in re.findall(r"[a-z\u00c0-\u017f]{4,}", t_str) if w not in _stop})

        used_ids = set()
        story_clusters = []
        for i, it_a in enumerate(art_list):
            if it_a["id"] in used_ids or len(tok_sets[i]) < 3:
                continue
            members = [it_a]
            sources_set = {it_a.get("source_name") or "Presse"}
            for j, it_b in enumerate(art_list):
                if i == j or it_b["id"] in used_ids:
                    continue
                if len(tok_sets[i].intersection(tok_sets[j])) >= 3:
                    members.append(it_b)
                    sources_set.add(it_b.get("source_name") or "Presse")
            if len(sources_set) >= 2:
                for m in members:
                    used_ids.add(m["id"])
                story_clusters.append({
                    "lead_id": it_a["id"],
                    "title": it_a.get("title_fr") or it_a.get("title"),
                    "published_at": it_a.get("published_at"),
                    "published_relative": format_relative_date(it_a.get("published_at", "")),
                    "sources_count": len(sources_set),
                    "articles_count": len(members),
                    "sources": sorted(list(sources_set)),
                    "keyword_term": it_a.get("keyword_term") or "Régional",
                    "article_ids": [m["id"] for m in members],
                    "articles": [
                        {
                            "id": m["id"],
                            "title": m.get("title_fr") or m.get("title"),
                            "source_name": m.get("source_name") or "Presse",
                            "published_at": m.get("published_at"),
                            "published_relative": format_relative_date(m.get("published_at", "")),
                            "url": m.get("url"),
                            "engine": m.get("engine", "google"),
                            "is_read": m.get("is_read", 0),
                            "is_bookmarked": m.get("is_bookmarked", 0)
                        }
                        for m in members
                    ],
                })

        story_clusters.sort(key=lambda c: (c["sources_count"], c["articles_count"]), reverse=True)

        # 4. Alertes Prioritaires & Sécurité Maritime
        priority_rows = conn.execute(
            """
            SELECT a.id, a.title, a.title_fr, a.source_name, a.published_at, a.engine,
                   t.name as tag_name, t.color as tag_color
            FROM articles a
            JOIN article_tags at ON at.article_id = a.id
            JOIN tags t ON t.id = at.tag_id
            WHERE t.id IN (1, 506) AND a.published_at >= ?
            ORDER BY a.published_at DESC
            LIMIT 15
            """,
            (cutoff_48h,),
        ).fetchall()
        priority_alerts = []
        seen_alert_ids = set()
        for pr in priority_rows:
            if pr["id"] in seen_alert_ids:
                continue
            seen_alert_ids.add(pr["id"])
            d = dict(pr)
            d["published_relative"] = format_relative_date(d.get("published_at", ""))
            priority_alerts.append(d)

        # 5. Synthèse par Théâtre (réutilise get_folders)
        folders_data = await list_folders()
        theaters = [
            {
                "id": f["id"],
                "name": f["name"],
                "icon": f["icon"],
                "count_24h": f.get("count_24h", 0),
                "count_48h": f.get("count_48h", 0),
                "articles_count": f.get("articles_count", 0),
                "unread_count": f.get("unread_count", 0),
                "sources_count": f.get("sources_count", 0),
            }
            for f in folders_data
        ]

        return {
            "hours": hours,
            "generated_at": now_utc.isoformat(),
            "summary": {
                "total_period": total_period,
                "unread_period": unread_period,
                "clusters_count": len(story_clusters),
                "priority_alerts_count": len(priority_alerts),
                "by_engine": by_engine,
            },
            "theaters": theaters,
            "top_entities": top_entities,
            "story_clusters": story_clusters[:12],
            "priority_alerts": priority_alerts,
        }
    finally:
        conn.close()


@app.get("/api/bulletin/starred")
async def list_starred_for_bulletin(
    period: str = "all",
    include_excluded: bool = True
):
    """Récupère tous les articles retenus pour l'atelier d'édition SDAT avec surcharges et filtres."""
    articles = get_starred_articles_for_bulletin(period_filter=period, include_excluded=include_excluded)
    return {
        "rubriques": SDAT_RUBRIQUES,
        "total": len(articles),
        "items": articles
    }


@app.get("/api/bulletin/preview")
async def preview_bulletin_html(
    edition: str = "Matinée",
    period: str = "all",
    density: str = "complet"
):
    """Rend la vue web prête à l'impression / PDF haute fidélité (Axe 7)."""
    draft = get_bulletin_draft()
    chief = draft.get("chief_note", "")
    html_content = render_sdat_bulletin_html(
        edition=edition,
        period_filter=period,
        density_mode=density,
        chief_note=chief
    )
    return Response(content=html_content, media_type="text/html")


@app.get("/api/bulletin/export/docx")
async def export_bulletin_docx(
    edition: str = "Matinée",
    period: str = "all",
    density: str = "complet"
):
    """Génère et télécharge le document Word .docx officiel de la SDAT (Axe 7 & Correction 1)."""
    draft = get_bulletin_draft()
    chief = draft.get("chief_note", "")
    docx_bytes = generate_sdat_bulletin_docx(
        edition=edition,
        period_filter=period,
        density_mode=density,
        chief_note=chief
    )
    now_tag = datetime.now().strftime("%Y%m%d_%H%M")
    clean_ed = re.sub(r'[^a-zA-Z0-9]', '', edition).upper()
    filename = f"Revue_Presse_SDAT_{clean_ed}_{now_tag}.docx"
    return Response(
        content=docx_bytes,
        media_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'}
    )


@app.post("/api/bulletin/reorder")
async def reorder_bulletin_articles(payload: BulletinReorderPayload):
    """Met à jour l'ordre des articles dans le bulletin en masse."""
    with get_db_connection() as conn:
        for order_idx, art_id in enumerate(payload.ordered_ids, 1):
            conn.execute("UPDATE articles SET bulletin_order = ? WHERE id = ?", (order_idx, art_id))
        conn.commit()
    return {"status": "ok", "count": len(payload.ordered_ids)}


@app.post("/api/bulletin/prepare-all")
async def prepare_all_bulletin_articles(period: str = "all"):
    """
    Action 1-clic pour enrichir, sanctuariser et traduire toutes les dépêches de la revue de presse.
    1. Résolution URL Google News + extraction intégrale trafilatura si < 200 car.
    2. Sanctuarisation locale JPEG si absente
    3. Traduction française si non encore traduite
    """
    articles = get_starred_articles_for_bulletin(period_filter=period, include_excluded=False)
    extracted = 0
    sanctuarized = 0
    translated = 0

    for a in articles:
        art_id = a["id"]
        # 1. Trafilatura fulltext si contenu court
        content = (a.get("content_clean") or "").strip()
        if len(content) < 200:
            try:
                final_url, content_clean, new_image, read_time = await enrich_article(
                    a["url"],
                    a.get("summary") or "",
                    a.get("image_url") or ""
                )
                # Validation stricte de l'image extraite : doit être une URL HTTP(S) propre
                if new_image and (not isinstance(new_image, str) or not new_image.startswith(("http://", "https://")) or "\n" in new_image or "<" in new_image):
                    new_image = None

                # Rejet si le texte extrait est en réalité une simple URL ou du contenu pollué / widget
                if content_clean:
                    if (content_clean.startswith("http://") or content_clean.startswith("https://")) and len(content_clean.split()) == 1:
                        content_clean = None
                    elif is_garbage_content(content_clean):
                        content_clean = None

                if content_clean and len(content_clean) >= 80:
                    with get_db_connection() as conn:
                        conn.execute("""
                            UPDATE articles
                            SET content_clean = ?, reading_time_min = ?,
                                image_url = COALESCE(?, image_url),
                                original_resolved_url = ?
                            WHERE id = ?
                        """, (content_clean, read_time, new_image, final_url, art_id))
                        conn.commit()
                    extracted += 1
            except Exception as e:
                logger.warning(f"Erreur enrichissement article #{art_id}: {e}")

        # 2. Sanctuarisation image JPEG si absente
        if not a.get("has_local_jpeg") and a.get("image_url"):
            try:
                loc_path = await sanctuarize_article_media(art_id)
                if loc_path:
                    sanctuarized += 1
            except Exception as e:
                logger.warning(f"Erreur sanctuarisation media #{art_id}: {e}")

        # 3. Traduction française si non encore traduite
        if not a.get("is_translated"):
            try:
                res_trans = await asyncio.to_thread(translate_article_to_french, art_id)
                if res_trans and "error" not in res_trans:
                    translated += 1
            except Exception as e:
                logger.warning(f"Erreur traduction article #{art_id}: {e}")

    return {
        "status": "success",
        "total_selected": len(articles),
        "fulltext_extracted": extracted,
        "media_sanctuarized": sanctuarized,
        "translated": translated
    }


@app.get("/api/bulletin/draft-meta")
async def get_bulletin_draft_meta():
    """Récupère les paramètres du brouillon de revue de presse en cours (Chef de quart)."""
    return get_bulletin_draft()


@app.post("/api/bulletin/draft-meta")
async def save_bulletin_draft_meta(payload: BulletinDraftPayload):
    """Enregistre le point de situation du chef de quart et les options du brouillon actif."""
    return save_bulletin_draft(
        edition=payload.edition or "matin",
        period_filter=payload.period_filter or "all",
        density_mode=payload.density_mode or "complet",
        chief_note=payload.chief_note or ""
    )


@app.get("/api/bulletin/messaging-summary")
async def get_bulletin_messaging_summary_endpoint(
    edition: str = "Matinée",
    period: str = "all"
):
    """Retourne la synthèse textuelle formatée prête pour diffusion WhatsApp / Telegram."""
    draft = get_bulletin_draft()
    chief_note = draft.get("chief_note", "")
    summary_text = generate_bulletin_messaging_summary(
        edition=edition,
        period_filter=period,
        chief_note=chief_note
    )
    return {"text": summary_text}


@app.post("/api/bulletin/archive")
async def archive_bulletin_endpoint(payload: BulletinArchivePayload):
    """
    Clôture, génère le document .docx d'archive, fige le snapshot des articles et stocke l'édition.
    Optionnellement réinitialise les étoiles pour la prochaine vacation si unstar_after=True.
    """
    edition_label = payload.edition or "Matinée"
    period = payload.period_filter or "all"
    density = payload.density_mode or "complet"
    chief = payload.chief_note or ""

    date_str = datetime.now(timezone.utc).strftime("%d/%m/%Y")
    date_slug = datetime.now(timezone.utc).strftime("%Y%m%d")
    clean_ed = re.sub(r'[^a-zA-Z0-9]', '', edition_label).upper()
    now_ts = datetime.now().strftime("%H%M%S")
    ref_code = f"SDAT-RP-{date_slug}-{clean_ed}-{now_ts}"

    # Récupérer les articles retenus pour figer le snapshot
    articles = get_starred_articles_for_bulletin(period_filter=period, include_excluded=False)
    if not articles:
        raise HTTPException(status_code=400, detail="Aucun article retenu à archiver dans cette édition.")

    # Générer le fichier .docx et l'enregistrer sur disque
    docx_bytes = generate_sdat_bulletin_docx(
        edition=edition_label,
        custom_date=date_str,
        period_filter=period,
        density_mode=density,
        chief_note=chief,
        articles_list=articles,
        ref_code=ref_code
    )

    BULLETINS_DIR = os.environ.get("BULLETINS_DIR", "/root/veille/data/bulletins")
    os.makedirs(BULLETINS_DIR, exist_ok=True)
    docx_filename = f"{ref_code}.docx"
    docx_file_path = os.path.join(BULLETINS_DIR, docx_filename)
    with open(docx_file_path, "wb") as f:
        f.write(docx_bytes)

    # Sauvegarder dans bulletin_editions
    snapshot_json = json.dumps(articles, ensure_ascii=False)
    archive_result = archive_bulletin_edition(
        ref_code=ref_code,
        edition=edition_label,
        edition_date=date_str,
        period_filter=period,
        density_mode=density,
        chief_note=chief,
        articles_count=len(articles),
        snapshot_json=snapshot_json,
        docx_path=docx_file_path
    )

    # Réinitialisation facultative des étoiles pour la vacation suivante
    if payload.unstar_after:
        with get_db_connection() as conn:
            conn.execute("UPDATE articles SET is_bookmarked = 0 WHERE is_bookmarked = 1")
            conn.commit()

    return {
        "status": "success",
        "archive": archive_result,
        "message": f"Édition {ref_code} clôturée et archivée avec succès ({len(articles)} dépêches)."
    }


@app.get("/api/bulletin/archives")
async def list_archived_bulletins_endpoint(limit: int = 50):
    """Liste l'historique des éditions publiées et archivées de la revue de presse."""
    return get_archived_bulletins(limit=limit)


@app.get("/api/bulletin/archives/{edition_id}/preview")
async def preview_archived_bulletin_endpoint(edition_id: int):
    """Affiche la vue web haute fidélité (A4/PDF) d'une édition archivée."""
    html_content = render_archived_bulletin_html(edition_id)
    return Response(content=html_content, media_type="text/html")


@app.get("/api/bulletin/archives/{edition_id}/docx")
async def download_archived_bulletin_docx(edition_id: int):
    """Télécharge le fichier Word (.docx) original d'une édition archivée."""
    archive = get_archived_bulletin_by_id(edition_id)
    if not archive:
        raise HTTPException(status_code=404, detail="Archive introuvable.")

    docx_path = archive.get("docx_path")
    if not docx_path or not os.path.exists(docx_path):
        articles = json.loads(archive.get("snapshot_json") or "[]")
        docx_bytes = generate_sdat_bulletin_docx(
            edition=archive["edition"],
            custom_date=archive["edition_date"],
            period_filter=archive.get("period_filter", "all"),
            density_mode=archive.get("density_mode", "complet"),
            chief_note=archive.get("chief_note", ""),
            articles_list=articles,
            ref_code=archive["ref_code"]
        )
        return Response(
            content=docx_bytes,
            media_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
            headers={"Content-Disposition": f'attachment; filename="{archive["ref_code"]}.docx"'}
        )

    return FileResponse(
        path=docx_path,
        media_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        filename=f"{archive['ref_code']}.docx"
    )


@app.delete("/api/bulletin/archives/{edition_id}")
async def delete_archived_bulletin_endpoint(edition_id: int):
    """Supprime une revue de presse archivée."""
    success = delete_archived_bulletin(edition_id)
    if not success:
        raise HTTPException(status_code=404, detail="Archive introuvable.")
    return {"status": "success", "id": edition_id}


@app.get("/api/entities/aliases")
async def api_list_entity_aliases():
    """Liste les alias d'entités stratégiques configurés pour la reconnaissance Aho-Corasick (Axe 5)."""
    return get_entity_aliases()


@app.post("/api/entities/aliases")
async def api_add_entity_alias(payload: CreateEntityAliasPayload):
    """Ajoute un alias d'entité et recharge le processeur FlashText en direct (Axe 5)."""
    entity_dict = add_entity_alias(payload.canonical_name, payload.alias, payload.category, payload.color)
    matcher = get_entity_matcher()
    matcher.reload()
    return {"id": entity_dict["id"], "item": entity_dict, "message": f"Alias '{payload.alias}' associé à '{payload.canonical_name}' avec succès."}


@app.delete("/api/entities/aliases/{alias_id}")
async def api_delete_entity_alias(alias_id: int):
    """Supprime un alias d'entité et recharge le processeur FlashText."""
    success = delete_entity_alias(alias_id)
    if not success:
        raise HTTPException(status_code=404, detail="Alias d'entité introuvable.")
    matcher = get_entity_matcher()
    matcher.reload()
    return {"status": "deleted", "id": alias_id}


@app.post("/api/entities/reindex")
async def api_reindex_entities(limit: int = Query(500, ge=1, le=2000)):
    """Ré-exécute la reconnaissance d'entités NER FlashText sur les articles récents."""
    matcher = get_entity_matcher()
    matcher.reload()
    conn = get_db_connection()
    try:
        rows = conn.execute(
            "SELECT id, title, content_clean, summary FROM articles ORDER BY id DESC LIMIT ?",
            (limit,)
        ).fetchall()
        updated = 0
        for r in rows:
            text = (r["content_clean"] or r["summary"] or "")
            ents_json = detect_article_entities(r["title"] or "", text)
            conn.execute("UPDATE articles SET detected_entities_json = ? WHERE id = ?", (ents_json, r["id"]))
            updated += 1
        conn.commit()
        return {"status": "reindexed", "articles_updated": updated}
    finally:
        conn.close()


@app.post("/api/sources/telegram/add")
async def api_add_telegram_source(payload: AddTelegramPayload, background_tasks: BackgroundTasks):
    """Ajoute un canal public Telegram comme source directe et lance le premier scraping (Axe 3)."""
    clean_handle = payload.channel.strip().replace("https://t.me/s/", "").replace("https://t.me/", "").replace("@", "").strip("/")
    if not clean_handle:
        raise HTTPException(status_code=400, detail="Nom de canal Telegram invalide.")
    
    source_name = payload.name or f"Telegram @{clean_handle}"
    feed_url = f"https://t.me/s/{clean_handle}"
    
    with get_db_connection() as conn:
        exists = conn.execute("SELECT id FROM sources WHERE feed_url = ?", (feed_url,)).fetchone()
        if exists:
            raise HTTPException(status_code=400, detail="Ce canal Telegram est déjà abonné.")
        
        cur = conn.cursor()
        cur.execute("""
            INSERT INTO sources (name, feed_url, category, color, is_active, source_type)
            VALUES (?, ?, ?, '#0284c7', 1, 'osint_terrain')
        """, (source_name, feed_url, payload.category))
        new_id = cur.lastrowid

        if payload.folder_id and payload.folder_id > 0:
            cur.execute("INSERT OR IGNORE INTO source_folders (source_id, folder_id) VALUES (?, ?)", (new_id, payload.folder_id))

        conn.commit()

    background_tasks.add_task(poll_direct_source, new_id)
    return {
        "id": new_id,
        "name": source_name,
        "feed_url": feed_url,
        "message": f"Canal Telegram @{clean_handle} ajouté avec succès. Scraping initial lancé."
    }


@app.post("/api/maintenance/vacuum")
async def api_vacuum_database():
    """Déclenche manuellement l'optimisation VACUUM de SQLite en autocommit sans blocage (Axe 5 / Correction 3)."""
    vacuum_database()
    return {"message": "Base de données SQLite optimisée avec succès (VACUUM autocommit exécuté)."}


