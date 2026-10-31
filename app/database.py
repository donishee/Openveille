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

# Dossiers initiaux de classement des flux (Théâtres d'Opérations)
DEFAULT_FOLDERS = [
    {"name": "Djibouti", "icon": "flag", "position": 1},
    {"name": "Éthiopie", "icon": "layers", "position": 2},
    {"name": "Somalie & Somaliland", "icon": "compass", "position": 3},
    {"name": "Yémen & Mer Rouge", "icon": "shield", "position": 4},
    {"name": "Terrorisme & Menaces", "icon": "alert-triangle", "position": 5},
    {"name": "Corne de l'Afrique (Régional)", "icon": "globe", "position": 6},
]

# Tags initiaux de qualification de l'analyste
DEFAULT_TAGS = [
    {"name": "Prioritaire", "color": "#ef4444"},
    {"name": "À analyser", "color": "#f59e0b"},
    {"name": "Vérifié", "color": "#10b981"},
    {"name": "Archive", "color": "#6b7280"},
]

# Entités et alias stratégiques déterministes (Chantier 3 - SDAT)
DEFAULT_ENTITY_ALIASES = [
    {"canonical_name": "Houthis / Ansar Allah", "alias": "Houthis", "category": "Faction", "color": "#ef4444"},
    {"canonical_name": "Houthis / Ansar Allah", "alias": "Ansar Allah", "category": "Faction", "color": "#ef4444"},
    {"canonical_name": "Houthis / Ansar Allah", "alias": "Yahya Saree", "category": "Faction", "color": "#ef4444"},
    {"canonical_name": "Al-Shabaab", "alias": "Al-Shabaab", "category": "Faction", "color": "#b91c1c"},
    {"canonical_name": "Al-Shabaab", "alias": "Al-Chabab", "category": "Faction", "color": "#b91c1c"},
    {"canonical_name": "Al-Shabaab", "alias": "Shahada", "category": "Faction", "color": "#b91c1c"},
    {"canonical_name": "Djibouti", "alias": "Ismail Omar Guelleh", "category": "Leader", "color": "#3b82f6"},
    {"canonical_name": "Djibouti", "alias": "Guelleh", "category": "Leader", "color": "#3b82f6"},
    {"canonical_name": "Djibouti", "alias": "Doraleh", "category": "Infrastructure", "color": "#3b82f6"},
    {"canonical_name": "Djibouti", "alias": "Damerjog", "category": "Infrastructure", "color": "#3b82f6"},
    {"canonical_name": "Mer Rouge", "alias": "Bab-el-Mandeb", "category": "Infrastructure", "color": "#dc2626"},
    {"canonical_name": "Mer Rouge", "alias": "Mandab Strait", "category": "Infrastructure", "color": "#dc2626"},
    {"canonical_name": "Éthiopie", "alias": "Abiy Ahmed", "category": "Leader", "color": "#f59e0b"},
    {"canonical_name": "Éthiopie", "alias": "Tigré", "category": "Région", "color": "#f59e0b"},
    {"canonical_name": "Éthiopie", "alias": "TPLF", "category": "Faction", "color": "#f59e0b"},
    {"canonical_name": "Éthiopie", "alias": "FANO", "category": "Faction", "color": "#f59e0b"},
    {"canonical_name": "Somalie", "alias": "Hassan Sheikh", "category": "Leader", "color": "#10b981"},
    {"canonical_name": "Somalie", "alias": "Mogadiscio", "category": "Région", "color": "#10b981"},
    {"canonical_name": "Somaliland", "alias": "Hargeisa", "category": "Région", "color": "#ec4899"},
    {"canonical_name": "Somaliland", "alias": "Berbera", "category": "Infrastructure", "color": "#ec4899"},
    {"canonical_name": "Yémen", "alias": "Sanaa", "category": "Région", "color": "#ef4444"},
    {"canonical_name": "Yémen", "alias": "Aden", "category": "Région", "color": "#ef4444"},
    {"canonical_name": "Yémen", "alias": "Hodeïda", "category": "Infrastructure", "color": "#ef4444"},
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

        # NOUVELLES COLONNES CH-03 (CELLULE VEILLE SDAT)
        if "title_fr" not in art_cols:
            cursor.execute("ALTER TABLE articles ADD COLUMN title_fr TEXT NULL")
        if "content_fr" not in art_cols:
            cursor.execute("ALTER TABLE articles ADD COLUMN content_fr TEXT NULL")
        if "translation_status" not in art_cols:
            cursor.execute("ALTER TABLE articles ADD COLUMN translation_status TEXT DEFAULT 'none'")
        if "local_image_path" not in art_cols:
            cursor.execute("ALTER TABLE articles ADD COLUMN local_image_path TEXT NULL")
        if "is_sanctuarized" not in art_cols:
            cursor.execute("ALTER TABLE articles ADD COLUMN is_sanctuarized INTEGER DEFAULT 0")
        if "sanctuarized_at" not in art_cols:
            cursor.execute("ALTER TABLE articles ADD COLUMN sanctuarized_at TEXT NULL")
        if "author" not in art_cols:
            cursor.execute("ALTER TABLE articles ADD COLUMN author TEXT NULL")
        if "detected_entities_json" not in art_cols:
            cursor.execute("ALTER TABLE articles ADD COLUMN detected_entities_json TEXT NULL")
        if "sdat_rubrique" not in art_cols:
            cursor.execute("ALTER TABLE articles ADD COLUMN sdat_rubrique TEXT NULL")
        if "bulletin_order" not in art_cols:
            cursor.execute("ALTER TABLE articles ADD COLUMN bulletin_order INTEGER DEFAULT 0")

        cursor.execute("CREATE INDEX IF NOT EXISTS idx_articles_source_id ON articles(source_id);")
        cursor.execute("CREATE INDEX IF NOT EXISTS idx_articles_engine ON articles(engine);")
        cursor.execute("CREATE INDEX IF NOT EXISTS idx_articles_canonical_hash ON articles(canonical_hash);")
        cursor.execute("CREATE INDEX IF NOT EXISTS idx_articles_is_sanctuarized ON articles(is_sanctuarized);")
        cursor.execute("CREATE INDEX IF NOT EXISTS idx_articles_sdat_rubrique ON articles(sdat_rubrique);")
        cursor.execute("CREATE INDEX IF NOT EXISTS idx_articles_translation_status ON articles(translation_status);")

        # Migration dynamique pour la table sources
        cursor.execute("PRAGMA table_info(sources)")
        src_cols = [row[1] for row in cursor.fetchall()]
        if "source_type" not in src_cols:
            cursor.execute("ALTER TABLE sources ADD COLUMN source_type TEXT DEFAULT 'presse_indep'")
        cursor.execute("CREATE INDEX IF NOT EXISTS idx_sources_source_type ON sources(source_type);")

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

        # Migration : Associer directement les mots-clés de veille aux théâtres d'opérations (Dossiers)
        cursor.execute("PRAGMA table_info(keywords)")
        kw_cols = [row[1] for row in cursor.fetchall()]
        if "folder_id" not in kw_cols:
            cursor.execute("ALTER TABLE keywords ADD COLUMN folder_id INTEGER REFERENCES folders(id) ON DELETE SET NULL")
        cursor.execute("CREATE INDEX IF NOT EXISTS idx_keywords_folder ON keywords(folder_id);")

        # Liaison automatique initiale des mots-clés historiques aux dossiers correspondants
        cursor.execute("UPDATE keywords SET folder_id = (SELECT id FROM folders WHERE name = 'Djibouti') WHERE folder_id IS NULL AND lower(term) = 'djibouti'")
        cursor.execute("UPDATE keywords SET folder_id = (SELECT id FROM folders WHERE name = 'Éthiopie') WHERE folder_id IS NULL AND (lower(term) = 'éthiopie' OR lower(term) = 'ethiopie')")
        cursor.execute("UPDATE keywords SET folder_id = (SELECT id FROM folders WHERE name = 'Somalie & Somaliland') WHERE folder_id IS NULL AND (lower(term) = 'somalie' OR lower(term) = 'somaliland')")
        cursor.execute("UPDATE keywords SET folder_id = (SELECT id FROM folders WHERE name = 'Yémen & Mer Rouge') WHERE folder_id IS NULL AND (lower(term) = 'yémen' OR lower(term) = 'houthis / mer rouge')")
        cursor.execute("UPDATE keywords SET folder_id = (SELECT id FROM folders WHERE name = 'Terrorisme & Menaces') WHERE folder_id IS NULL AND (lower(term) = 'al-shabaab / terrorisme' OR lower(term) = 'terrorisme')")
        cursor.execute("UPDATE keywords SET folder_id = (SELECT id FROM folders WHERE name LIKE 'Corne de l''Afrique%') WHERE folder_id IS NULL AND lower(term) = 'corne de l''afrique'")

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

        # 8b. Table Entités & Alias Stratégiques (Aho-Corasick FlashText - Chantier 3)
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS entity_aliases (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                canonical_name TEXT NOT NULL,
                alias TEXT NOT NULL UNIQUE,
                category TEXT DEFAULT 'Faction',
                target_folder_id INTEGER NULL REFERENCES folders(id) ON DELETE SET NULL,
                color TEXT DEFAULT '#ef4444',
                created_at TEXT DEFAULT (datetime('now'))
            );
        """)
        cursor.execute("CREATE INDEX IF NOT EXISTS idx_entity_aliases_canonical ON entity_aliases(canonical_name);")
        cursor.execute("CREATE INDEX IF NOT EXISTS idx_entity_aliases_alias ON entity_aliases(alias);")

        # Amorçage des alias stratégiques
        for ea in DEFAULT_ENTITY_ALIASES:
            cursor.execute("""
                INSERT OR IGNORE INTO entity_aliases (canonical_name, alias, category, color)
                VALUES (?, ?, ?, ?)
            """, (ea["canonical_name"], ea["alias"], ea["category"], ea["color"]))

        # 9. Moteur de Recherche Plein Texte SQLite FTS5 (Enrichi avec title_fr et content_fr)
        cursor.execute("PRAGMA table_info(articles_fts)")
        fts_cols = [row[1] for row in cursor.fetchall()]
        if "title_fr" not in fts_cols:
            cursor.execute("DROP TABLE IF EXISTS articles_fts")
            cursor.execute("DROP TRIGGER IF EXISTS articles_ai")
            cursor.execute("DROP TRIGGER IF EXISTS articles_ad")
            cursor.execute("DROP TRIGGER IF EXISTS articles_au")

        cursor.execute("""
            CREATE VIRTUAL TABLE IF NOT EXISTS articles_fts USING fts5(
                title,
                summary,
                content_clean,
                title_fr,
                content_fr,
                content='articles',
                content_rowid='id'
            );
        """)

        # Reconstruction de l'index FTS5
        cursor.execute("INSERT INTO articles_fts(articles_fts) VALUES('rebuild')")

        # Triggers de synchronisation automatique FTS5 (prenant en compte title_fr et content_fr)
        cursor.execute("""
            CREATE TRIGGER IF NOT EXISTS articles_ai AFTER INSERT ON articles BEGIN
                INSERT INTO articles_fts(rowid, title, summary, content_clean, title_fr, content_fr)
                VALUES (new.id, new.title, coalesce(new.summary, ''), coalesce(new.content_clean, ''), coalesce(new.title_fr, ''), coalesce(new.content_fr, ''));
            END;
        """)

        cursor.execute("""
            CREATE TRIGGER IF NOT EXISTS articles_ad AFTER DELETE ON articles BEGIN
                INSERT INTO articles_fts(articles_fts, rowid, title, summary, content_clean, title_fr, content_fr)
                VALUES ('delete', old.id, old.title, coalesce(old.summary, ''), coalesce(old.content_clean, ''), coalesce(old.title_fr, ''), coalesce(old.content_fr, ''));
            END;
        """)

        cursor.execute("""
            CREATE TRIGGER IF NOT EXISTS articles_au AFTER UPDATE ON articles BEGIN
                INSERT INTO articles_fts(articles_fts, rowid, title, summary, content_clean, title_fr, content_fr)
                VALUES ('delete', old.id, old.title, coalesce(old.summary, ''), coalesce(old.content_clean, ''), coalesce(old.title_fr, ''), coalesce(old.content_fr, ''));
                INSERT INTO articles_fts(rowid, title, summary, content_clean, title_fr, content_fr)
                VALUES (new.id, new.title, coalesce(new.summary, ''), coalesce(new.content_clean, ''), coalesce(new.title_fr, ''), coalesce(new.content_fr, ''));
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


# -------------------------------------------------------------
# MAINTENANCE SQLITE VACUUM (MODE AUTOCOMMIT SÉCURISÉ) - AXE 5
# -------------------------------------------------------------

def vacuum_database() -> bool:
    """Exécute un VACUUM SQLite sécurisé en mode autocommit (isolation_level=None)
    pour défragmenter la base de données et libérer l'espace disque après les purges."""
    try:
        # SQLite exige isolation_level=None pour exécuter VACUUM sans transaction ouverte
        conn = sqlite3.connect(DB_PATH, timeout=120.0, isolation_level=None)
        conn.execute("VACUUM;")
        conn.close()
        logger.info("Maintenance SQLite VACUUM exécutée avec succès (défragmentation terminée).")
        return True
    except Exception as e:
        logger.error(f"Erreur lors de l'exécution du VACUUM SQLite: {e}")
        return False


# -------------------------------------------------------------
# GESTION DES ENTITÉS ET ALIAS STRATÉGIQUES (FLASHTEXT) - AXE 5
# -------------------------------------------------------------

def get_entity_aliases() -> list:
    """Retourne la liste des entités et alias stratégiques."""
    with get_db_connection() as conn:
        rows = conn.execute("""
            SELECT id, canonical_name, alias, category, color, created_at
            FROM entity_aliases
            ORDER BY category ASC, canonical_name ASC, alias ASC
        """).fetchall()
        return [dict(r) for r in rows]


def add_entity_alias(canonical_name: str, alias: str, category: str = "Faction", color: str = "#ef4444") -> dict:
    """Enregistre un nouvel alias stratégique."""
    with get_db_connection() as conn:
        cursor = conn.cursor()
        cursor.execute("""
            INSERT OR REPLACE INTO entity_aliases (canonical_name, alias, category, color)
            VALUES (?, ?, ?, ?)
        """, (canonical_name.strip(), alias.strip(), category.strip(), color))
        new_id = cursor.lastrowid
        conn.commit()
        return {
            "id": new_id,
            "canonical_name": canonical_name.strip(),
            "alias": alias.strip(),
            "category": category.strip(),
            "color": color
        }


