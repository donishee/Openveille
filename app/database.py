"""
Module de gestion de la base de données SQLite pour OpenVeille Desk.
Gère le schéma, l'amorçage des mots-clés, la purge 48h (avec préservation des favoris)
et la sauvegarde à chaud via l'API sqlite3.backup().
"""

import sqlite3
import os
import logging
from datetime import datetime, timezone, timedelta
from typing import List, Dict, Any, Optional

logger = logging.getLogger("openveille.db")

DB_PATH = os.environ.get("DATABASE_PATH", "/root/veille/data/veille.db")
BACKUP_DIR = os.environ.get("BACKUP_DIR", "/root/veille/backups")

# Mots-clés initiaux de la cellule de veille
DEFAULT_KEYWORDS = [
    {"term": "Djibouti", "category": "Corne de l'Afrique", "color": "#3b82f6", "language": "fr"},
    {"term": "Éthiopie", "category": "Corne de l'Afrique", "color": "#f59e0b", "language": "fr"},
    {"term": "Somalie", "category": "Corne de l'Afrique", "color": "#10b981", "language": "fr"},
    {"term": "Somaliland", "category": "Corne de l'Afrique", "color": "#ec4899", "language": "fr"},
    {"term": "Yémen", "category": "Moyen-Orient", "color": "#ef4444", "language": "fr"},
    {"term": "Houthis / Mer Rouge", "category": "Sécurité Maritime", "color": "#dc2626", "language": "fr"},
    {"term": "Corne de l'Afrique", "category": "Régional", "color": "#8b5cf6", "language": "fr"},
    {"term": "Al-Shabaab / Terrorisme", "category": "Sécurité & Menaces", "color": "#b91c1c", "language": "fr"},
]

# Dossiers initiaux de classement des flux (5 Pôles Stratégiques Inoreader)
DEFAULT_FOLDERS = [
    {"name": "Éthiopie & Tigré", "icon": "flag", "position": 1},
    {"name": "Somalie & Corne", "icon": "compass", "position": 2},
    {"name": "Yémen & Mer Rouge", "icon": "shield", "position": 3},
    {"name": "Terrorisme & Sécurité", "icon": "alert-triangle", "position": 4},
    {"name": "International & Diplomatie", "icon": "globe", "position": 5},
]

# Tags initiaux de qualification de l'analyste
DEFAULT_TAGS = [
    {"name": "Prioritaire", "color": "#ef4444"},
    {"name": "À analyser", "color": "#f59e0b"},
    {"name": "Vérifié", "color": "#10b981"},
    {"name": "Archive", "color": "#6b7280"},
]


def get_db_connection() -> sqlite3.Connection:
    """Ouvre une connexion SQLite avec row_factory, mode WAL et busy_timeout à 30s."""
    conn = sqlite3.connect(DB_PATH, timeout=30.0)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode = WAL;")
    conn.execute("PRAGMA busy_timeout = 30000;")
    conn.execute("PRAGMA synchronous = NORMAL;")
    conn.execute("PRAGMA foreign_keys = ON;")
    return conn


def init_db():
    """Initialise le schéma de base de données et pré-charge les 6 mots-clés initiaux."""
    os.makedirs(os.path.dirname(DB_PATH), exist_ok=True)
    os.makedirs(BACKUP_DIR, exist_ok=True)

    with get_db_connection() as conn:
        cursor = conn.cursor()

        # 1. Table des mots-clés
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS keywords (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                term TEXT NOT NULL UNIQUE,
                category TEXT DEFAULT 'Géopolitique',
                color TEXT DEFAULT '#3b82f6',
                language TEXT DEFAULT 'fr',
                is_active INTEGER DEFAULT 1,
                created_at TEXT DEFAULT (datetime('now')),
                last_synced_at TEXT NULL
            );
        """)

        # 2. Table des articles (avec champs de Phase 1 et colonnes prêtes pour la Phase 2 IA)
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS articles (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                guid_hash TEXT NOT NULL UNIQUE,
                title TEXT NOT NULL,
                url TEXT NOT NULL,
                source_name TEXT NOT NULL,
                source_favicon TEXT,
                published_at TEXT NOT NULL,
                summary TEXT,
                content_clean TEXT,
                image_url TEXT,
                reading_time_min INTEGER DEFAULT 2,
                keyword_id INTEGER,
                keyword_term TEXT,
                is_read INTEGER DEFAULT 0,
                is_bookmarked INTEGER DEFAULT 0,
                created_at TEXT DEFAULT (datetime('now')),
                
                -- Origine d'ingestion Multi-Moteurs (Chantier 2)
                engine TEXT DEFAULT 'google',
                canonical_hash TEXT NULL,

                -- Champs réservés pour l'extension Phase 2 (Synthèse IA)
                ai_summary TEXT NULL,
                ai_category TEXT NULL,
                ai_cluster_id TEXT NULL,
                ai_sentiment REAL NULL,

                FOREIGN KEY(keyword_id) REFERENCES keywords(id) ON DELETE SET NULL
            );
        """)

        # 3. Index d'optimisation indispensables pour la réactivité
        cursor.execute("CREATE INDEX IF NOT EXISTS idx_articles_published_at ON articles(published_at DESC);")
        cursor.execute("CREATE INDEX IF NOT EXISTS idx_articles_guid_hash ON articles(guid_hash);")
        cursor.execute("CREATE INDEX IF NOT EXISTS idx_articles_keyword_id ON articles(keyword_id);")
        cursor.execute("CREATE INDEX IF NOT EXISTS idx_articles_bookmarked ON articles(is_bookmarked);")

        # 4. Table des sources directes (Flux RSS médias, Agences régionales)
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS sources (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL,
                feed_url TEXT NOT NULL UNIQUE,
                site_url TEXT,
                favicon_url TEXT,
                category TEXT DEFAULT 'Général',
                color TEXT DEFAULT '#3b82f6',
                is_active INTEGER DEFAULT 1,
                etag TEXT,
                last_modified TEXT,
                last_polled_at TEXT,
                last_error TEXT,
                consecutive_errors INTEGER DEFAULT 0,
                articles_count INTEGER DEFAULT 0,
                created_at TEXT DEFAULT (datetime('now'))
            );
        """)

        # Migration dynamique : vérifier et ajouter colonnes manquantes dans articles
        cursor.execute("PRAGMA table_info(articles)")
        art_cols = [row[1] for row in cursor.fetchall()]
        if "source_id" not in art_cols:
            cursor.execute("ALTER TABLE articles ADD COLUMN source_id INTEGER REFERENCES sources(id) ON DELETE SET NULL")
        if "engine" not in art_cols:
            cursor.execute("ALTER TABLE articles ADD COLUMN engine TEXT DEFAULT 'google'")
        if "canonical_hash" not in art_cols:
            cursor.execute("ALTER TABLE articles ADD COLUMN canonical_hash TEXT NULL")

        cursor.execute("CREATE INDEX IF NOT EXISTS idx_articles_source_id ON articles(source_id);")
        cursor.execute("CREATE INDEX IF NOT EXISTS idx_articles_engine ON articles(engine);")
        cursor.execute("CREATE INDEX IF NOT EXISTS idx_articles_canonical_hash ON articles(canonical_hash);")

        # Rétro-compatibilité : tagger 'direct' pour les sources directes et 'google' pour l'existant
        cursor.execute("UPDATE articles SET engine = 'direct' WHERE source_id IS NOT NULL AND (engine IS NULL OR engine != 'direct')")
        cursor.execute("UPDATE articles SET engine = 'google' WHERE engine IS NULL OR engine = ''")

        # 5. Tables Dossiers & Associations (Organisation Inoreader)
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS folders (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL UNIQUE,
                icon TEXT DEFAULT 'folder',
                position INTEGER DEFAULT 0,
                created_at TEXT DEFAULT (datetime('now'))
            );
        """)

        cursor.execute("""
            CREATE TABLE IF NOT EXISTS source_folders (
                source_id INTEGER NOT NULL REFERENCES sources(id) ON DELETE CASCADE,
                folder_id INTEGER NOT NULL REFERENCES folders(id) ON DELETE CASCADE,
                PRIMARY KEY (source_id, folder_id)
            );
        """)
        cursor.execute("CREATE INDEX IF NOT EXISTS idx_source_folders_folder ON source_folders(folder_id);")
        cursor.execute("CREATE INDEX IF NOT EXISTS idx_source_folders_source ON source_folders(source_id);")

        # 6. Tables Tags & Articles (Qualification de l'analyste)
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS tags (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL UNIQUE,
                color TEXT DEFAULT '#3b82f6',
                created_at TEXT DEFAULT (datetime('now'))
            );
        """)

        cursor.execute("""
            CREATE TABLE IF NOT EXISTS article_tags (
                article_id INTEGER NOT NULL REFERENCES articles(id) ON DELETE CASCADE,
                tag_id INTEGER NOT NULL REFERENCES tags(id) ON DELETE CASCADE,
                created_at TEXT DEFAULT (datetime('now')),
                PRIMARY KEY (article_id, tag_id)
            );
        """)
        cursor.execute("CREATE INDEX IF NOT EXISTS idx_article_tags_tag ON article_tags(tag_id);")
        cursor.execute("CREATE INDEX IF NOT EXISTS idx_article_tags_article ON article_tags(article_id);")

        # 7. Table Règles d'automatisation (Moteur de règles Inoreader)
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS rules (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL,
                is_active INTEGER DEFAULT 1,
                conditions_json TEXT NOT NULL,
                actions_json TEXT NOT NULL,
                hit_count INTEGER DEFAULT 0,
                created_at TEXT DEFAULT (datetime('now'))
            );
        """)

        # 8. Table Vues Sauvegardées (Saved Views / Vues Personnalisées)
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS saved_views (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL,
                icon TEXT DEFAULT '🔖',
                filters_json TEXT NOT NULL,
                position INTEGER DEFAULT 0,
                created_at TEXT DEFAULT (datetime('now'))
            );
        """)

        # 8. Nettoyage préventif des faux articles et résidus de capture (AVANT indexation FTS5)
        cursor.execute("""
            DELETE FROM articles
            WHERE title LIKE '%- - TF1%'
               OR title LIKE '%TF1+%'
               OR title LIKE '%tf1.fr%'
               OR trim(title) = '-'
               OR trim(title) = '- -'
               OR length(trim(title)) < 10;
        """)

        # Purge immédiate des dépêches polluées Yahoo hors-sujet (Zelensky, Canada, trending parasites)
        cursor.execute("""
            DELETE FROM articles
            WHERE engine = 'yahoo' AND is_bookmarked = 0;
        """)

        # 9. Moteur de Recherche Plein Texte SQLite FTS5
        cursor.execute("""
            CREATE VIRTUAL TABLE IF NOT EXISTS articles_fts USING fts5(
                title,
                summary,
                content_clean,
                content='articles',
                content_rowid='id'
            );
        """)

        # Reconstruction de l'index FTS5
        cursor.execute("INSERT INTO articles_fts(articles_fts) VALUES('rebuild')")

        # Triggers de synchronisation automatique FTS5
        cursor.execute("""
            CREATE TRIGGER IF NOT EXISTS articles_ai AFTER INSERT ON articles BEGIN
                INSERT INTO articles_fts(rowid, title, summary, content_clean)
                VALUES (new.id, new.title, coalesce(new.summary, ''), coalesce(new.content_clean, ''));
            END;
        """)

        cursor.execute("""
            CREATE TRIGGER IF NOT EXISTS articles_ad AFTER DELETE ON articles BEGIN
                INSERT INTO articles_fts(articles_fts, rowid, title, summary, content_clean)
                VALUES ('delete', old.id, old.title, coalesce(old.summary, ''), coalesce(old.content_clean, ''));
            END;
        """)

        cursor.execute("""
            CREATE TRIGGER IF NOT EXISTS articles_au AFTER UPDATE ON articles BEGIN
                INSERT INTO articles_fts(articles_fts, rowid, title, summary, content_clean)
                VALUES ('delete', old.id, old.title, coalesce(old.summary, ''), coalesce(old.content_clean, ''));
                INSERT INTO articles_fts(rowid, title, summary, content_clean)
                VALUES (new.id, new.title, coalesce(new.summary, ''), coalesce(new.content_clean, ''));
            END;
        """)

        # 10. Amorçage automatique des 6 mots-clés par défaut
        for kw in DEFAULT_KEYWORDS:
            cursor.execute("""
                INSERT OR IGNORE INTO keywords (term, category, color, language, is_active)
                VALUES (?, ?, ?, ?, 1)
            """, (kw["term"], kw["category"], kw["color"], kw["language"]))

        # 11. Amorçage des dossiers par défaut
        for fld in DEFAULT_FOLDERS:
            cursor.execute("""
                INSERT OR IGNORE INTO folders (name, icon, position)
                VALUES (?, ?, ?)
            """, (fld["name"], fld["icon"], fld["position"]))

        # 12. Amorçage des tags par défaut
        for tg in DEFAULT_TAGS:
            cursor.execute("""
                INSERT OR IGNORE INTO tags (name, color)
                VALUES (?, ?)
            """, (tg["name"], tg["color"]))

        # 13. Rattachement initial des sources existantes dans les dossiers si source_folders est vide
        cursor.execute("SELECT COUNT(*) FROM source_folders")
        if cursor.fetchone()[0] == 0:
            cursor.execute("SELECT id FROM folders WHERE name = 'Corne de l''Afrique'")
            row_corne = cursor.fetchone()
            cursor.execute("SELECT id FROM folders WHERE name = 'International & Diplomatie'")
            row_intl = cursor.fetchone()

            if row_corne:
                cursor.execute("""
                    INSERT OR IGNORE INTO source_folders (source_id, folder_id)
                    SELECT id, ? FROM sources WHERE category != 'International'
                """, (row_corne[0],))
            if row_intl:
                cursor.execute("""
                    INSERT OR IGNORE INTO source_folders (source_id, folder_id)
                    SELECT id, ? FROM sources WHERE category = 'International'
                """, (row_intl[0],))

        conn.commit()
    logger.info("Base de données initialisée avec succès.")


def sanitize_fts_query(q: str) -> str:
    """
    Transforme une requête utilisateur (ex: 'Djibouti Telecom "fibre optique" -paris')
    en syntaxe sécurisée et performante pour SQLite FTS5 (avec jokers de préfixe et opérateurs booléens).
    Protège contre les erreurs de syntaxe SQLite FTS5 (parenthèses, guillemets mal fermés, caractères réservés).
    """
    import re
    if not q or not q.strip():
        return ""
    raw = q.strip()
    tokens = []
    parts = re.findall(r'"[^"]+"|\S+', raw)
    for p in parts:
        upper = p.upper()
        if upper in ("AND", "OR", "NOT"):
            tokens.append(upper)
        elif p.startswith("-") and len(p) > 1:
            clean = re.sub(r"[^a-zA-Z0-9_\u00C0-\u017F]", "", p[1:])
            if clean:
                tokens.append(f"NOT {clean}")
        elif p.startswith('"') and p.endswith('"'):
            clean = re.sub(r'[^a-zA-Z0-9_\s\u00C0-\u017F]', '', p[1:-1]).strip()
            if clean:
                tokens.append(f'"{clean}"')
        else:
            clean = re.sub(r"[^a-zA-Z0-9_\u00C0-\u017F]", "", p)
            if clean:
                tokens.append(f"{clean}*")

    while tokens and tokens[-1] in ("AND", "OR", "NOT"):
        tokens.pop()
    while tokens and tokens[0] in ("AND", "OR"):
        tokens.pop(0)

    out = []
    for tok in tokens:
        if tok in ("AND", "OR", "NOT") or tok.startswith("NOT "):
            out.append(tok)
        else:
            if out and out[-1] not in ("AND", "OR", "NOT"):
                out.append("AND")
            out.append(tok)
    return " ".join(out)


def purge_old_articles(hours: int = 48) -> int:
    """
    SPÉCIFICATION 1 : Purge automatique des articles antérieurs à 'hours' heures.
    EXCEPTION STRICTE : Tout article marqué is_bookmarked = 1 (⭐ Retenu pour la revue)
    est PROTÉGÉ et conservé indéfiniment.
    """
    with get_db_connection() as conn:
        cursor = conn.cursor()
        
        # Calcul du timestamp seuil ISO (ex: il y a 48h)
        cutoff_date = (datetime.now(timezone.utc) - timedelta(hours=hours)).isoformat()
        
        # Requête paramétrée sécurisée
        cursor.execute("""
            DELETE FROM articles 
            WHERE is_bookmarked = 0 
              AND (
                published_at < ? 
                OR (published_at IS NULL AND created_at < ?)
              )
        """, (cutoff_date, cutoff_date))
        
        deleted_count = cursor.rowcount
        conn.commit()

    if deleted_count > 0:
        logger.info(f"Purge automatique 48h exécutée : {deleted_count} anciens articles non-favoris supprimés.")
    return deleted_count


def backup_database() -> str:
    """
    SPÉCIFICATION 4 : Sauvegarde SQLite à chaud via l'API sqlite3.backup().
    Crée une copie cohérente horodatée dans BACKUP_DIR sans bloquer les lectures/écritures.
    Gère une rotation sur 7 jours.
    """
    os.makedirs(BACKUP_DIR, exist_ok=True)
    timestamp_str = datetime.now().strftime("%Y%m%d_%H%M%S")
    backup_filename = f"veille_{timestamp_str}.db"
    backup_file_path = os.path.join(BACKUP_DIR, backup_filename)

    # Sauvegarde atomique avec sqlite3.backup
    source_conn = get_db_connection()
    try:
        dest_conn = sqlite3.connect(backup_file_path)
        try:
            with dest_conn:
                source_conn.backup(dest_conn, pages=100)
        finally:
            dest_conn.close()
    finally:
        source_conn.close()

    logger.info(f"Sauvegarde SQLite réussie : {backup_file_path}")

    # Rotation automatique : suppression des backups de plus de 7 jours
    try:
        retention_days = 7
        now_ts = datetime.now().timestamp()
        for f in os.listdir(BACKUP_DIR):
            if f.startswith("veille_") and f.endswith(".db"):
                f_path = os.path.join(BACKUP_DIR, f)
                if os.path.isfile(f_path):
                    file_age_days = (now_ts - os.path.getmtime(f_path)) / 86400
                    if file_age_days > retention_days:
                        os.remove(f_path)
                        logger.info(f"Rotation backup : ancien fichier supprimé {f}")
    except Exception as e:
        logger.warning(f"Erreur mineure lors de la rotation des sauvegardes : {e}")

    return backup_file_path


# -------------------------------------------------------------
# FONCTIONS UTILITAIRES : VUES SAUVEGARDÉES (SAVED VIEWS)
# -------------------------------------------------------------

def get_saved_views() -> list:
    """Retourne la liste ordonnée des vues personnalisées sauvegardées."""
    with get_db_connection() as conn:
        rows = conn.execute("""
            SELECT id, name, icon, filters_json, position, created_at
            FROM saved_views
            ORDER BY position ASC, id ASC
        """).fetchall()
        return [dict(r) for r in rows]


def create_saved_view(name: str, icon: str = "🔖", filters_json: str = "{}", position: int = 0) -> dict:
    """Enregistre une nouvelle vue de recherche / filtrage personnalisée."""
    with get_db_connection() as conn:
        cursor = conn.cursor()
        cursor.execute("""
            INSERT INTO saved_views (name, icon, filters_json, position)
            VALUES (?, ?, ?, ?)
        """, (name.strip(), icon or "🔖", filters_json, position))
        new_id = cursor.lastrowid
        conn.commit()
        return {
            "id": new_id,
            "name": name.strip(),
            "icon": icon or "🔖",
            "filters_json": filters_json,
            "position": position
        }


def update_saved_view(view_id: int, name: str = None, icon: str = None, filters_json: str = None, position: int = None) -> bool:
    """Met à jour une vue sauvegardée existante."""
    updates = []
    params = []
    if name is not None:
        updates.append("name = ?")
        params.append(name.strip())
    if icon is not None:
        updates.append("icon = ?")
        params.append(icon)
    if filters_json is not None:
        updates.append("filters_json = ?")
        params.append(filters_json)
    if position is not None:
        updates.append("position = ?")
        params.append(position)
    
    if not updates:
        return False
    
    params.append(view_id)
    with get_db_connection() as conn:
        cursor = conn.cursor()
        cursor.execute(f"UPDATE saved_views SET {', '.join(updates)} WHERE id = ?", params)
        conn.commit()
        return cursor.rowcount > 0


def delete_saved_view(view_id: int) -> bool:
    """Supprime une vue sauvegardée."""
    with get_db_connection() as conn:
        cursor = conn.cursor()
        cursor.execute("DELETE FROM saved_views WHERE id = ?", (view_id,))
        conn.commit()
        return cursor.rowcount > 0

