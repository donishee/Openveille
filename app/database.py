"""
Module de gestion de la base de données SQLite pour OpenVeille Desk.
Gère le schéma, l'amorçage des mots-clés, la purge 48h (avec préservation des favoris)
et la sauvegarde à chaud via l'API sqlite3.backup().
"""

import sqlite3
import os
import json
import logging
from datetime import datetime, timezone, timedelta
from typing import List, Dict, Any, Optional

logger = logging.getLogger("openveille.db")

DB_PATH = os.environ.get("DATABASE_PATH", "/root/veille/data/veille.db")
BACKUP_DIR = os.environ.get("BACKUP_DIR", "/root/veille/backups")

# Politiques de rétention SDAT (Phase V4 - Fiabilisation)
RETENTION_RAW_HOURS = int(os.environ.get("RETENTION_RAW_HOURS", "48"))
RETENTION_QUALIFIED_DAYS = int(os.environ.get("RETENTION_QUALIFIED_DAYS", "10"))

# Mots-clés initiaux de la cellule de veille
DEFAULT_KEYWORDS = [
    {"term": "Djibouti", "category": "Corne de l'Afrique", "color": "#3b82f6", "language": "fr"},
    {"term": "Éthiopie", "category": "Corne de l'Afrique", "color": "#f59e0b", "language": "fr"},
    {"term": "Érythrée", "category": "Corne de l'Afrique", "color": "#06b6d4", "language": "fr"},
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
    {"name": "Érythrée", "icon": "anchor", "position": 3},
    {"name": "Somalie & Somaliland", "icon": "compass", "position": 4},
    {"name": "Yémen & Mer Rouge", "icon": "shield", "position": 5},
    {"name": "Terrorisme & Menaces", "icon": "alert-triangle", "position": 6},
    {"name": "Corne de l'Afrique (Régional)", "icon": "globe", "position": 7},
]

# Tags initiaux de qualification de l'analyste
DEFAULT_TAGS = [
    {"name": "Prioritaire", "color": "#ef4444"},
    {"name": "Sécurité Maritime", "color": "#f97316"},
    {"name": "Diplomatie & IGAD", "color": "#3b82f6"},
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
    {"canonical_name": "AQPA / AQAP", "alias": "AQPA", "category": "Faction", "color": "#991b1b"},
    {"canonical_name": "AQPA / AQAP", "alias": "AQAP", "category": "Faction", "color": "#991b1b"},
    {"canonical_name": "Djibouti", "alias": "Ismail Omar Guelleh", "category": "Leader", "color": "#3b82f6"},
    {"canonical_name": "Djibouti", "alias": "Guelleh", "category": "Leader", "color": "#3b82f6"},
    {"canonical_name": "Djibouti", "alias": "Mahamoud Ali Youssouf", "category": "Leader", "color": "#3b82f6"},
    {"canonical_name": "Port de Doraleh", "alias": "Doraleh", "category": "Infrastructure", "color": "#3b82f6"},
    {"canonical_name": "Port de Doraleh", "alias": "SGTD", "category": "Infrastructure", "color": "#3b82f6"},
    {"canonical_name": "Port de Doraleh", "alias": "DMP", "category": "Infrastructure", "color": "#3b82f6"},
    {"canonical_name": "Djibouti", "alias": "Damerjog", "category": "Infrastructure", "color": "#3b82f6"},
    {"canonical_name": "Djibouti", "alias": "Tadjourah", "category": "Région", "color": "#3b82f6"},
    {"canonical_name": "Djibouti", "alias": "Obock", "category": "Région", "color": "#3b82f6"},
    {"canonical_name": "Camp Lemonnier", "alias": "Lemonnier", "category": "Infrastructure", "color": "#3b82f6"},
    {"canonical_name": "Mer Rouge / Bab-el-Mandeb", "alias": "Bab-el-Mandeb", "category": "Infrastructure", "color": "#dc2626"},
    {"canonical_name": "Mer Rouge / Bab-el-Mandeb", "alias": "Mandab Strait", "category": "Infrastructure", "color": "#dc2626"},
    {"canonical_name": "Mer Rouge / Bab-el-Mandeb", "alias": "UKMTO", "category": "Organisation", "color": "#dc2626"},
    {"canonical_name": "EUNAVFOR Aspides", "alias": "Aspides", "category": "Organisation", "color": "#2563eb"},
    {"canonical_name": "IGAD", "alias": "IGAD", "category": "Organisation", "color": "#8b5cf6"},
    {"canonical_name": "Union Africaine", "alias": "Union Africaine", "category": "Organisation", "color": "#8b5cf6"},
    {"canonical_name": "Union Africaine", "alias": "African Union", "category": "Organisation", "color": "#8b5cf6"},
    {"canonical_name": "AUSSOM / ATMIS", "alias": "AUSSOM", "category": "Organisation", "color": "#10b981"},
    {"canonical_name": "AUSSOM / ATMIS", "alias": "ATMIS", "category": "Organisation", "color": "#10b981"},
    {"canonical_name": "Éthiopie", "alias": "Abiy Ahmed", "category": "Leader", "color": "#f59e0b"},
    {"canonical_name": "Éthiopie", "alias": "Tigré", "category": "Région", "color": "#f59e0b"},
    {"canonical_name": "Éthiopie", "alias": "Tigray", "category": "Région", "color": "#f59e0b"},
    {"canonical_name": "Éthiopie", "alias": "TPLF", "category": "Faction", "color": "#f59e0b"},
    {"canonical_name": "Éthiopie", "alias": "FANO", "category": "Faction", "color": "#f59e0b"},
    {"canonical_name": "Éthiopie", "alias": "OLA", "category": "Faction", "color": "#f59e0b"},
    {"canonical_name": "Barrage GERD", "alias": "GERD", "category": "Infrastructure", "color": "#f59e0b"},
    {"canonical_name": "Érythrée", "alias": "Isaias Afwerki", "category": "Leader", "color": "#06b6d4"},
    {"canonical_name": "Érythrée", "alias": "Asmara", "category": "Région", "color": "#06b6d4"},
    {"canonical_name": "Port d'Assab", "alias": "Assab", "category": "Infrastructure", "color": "#06b6d4"},
    {"canonical_name": "Port de Massawa", "alias": "Massawa", "category": "Infrastructure", "color": "#06b6d4"},
    {"canonical_name": "Somalie", "alias": "Hassan Sheikh", "category": "Leader", "color": "#10b981"},
    {"canonical_name": "Somalie", "alias": "Mogadiscio", "category": "Région", "color": "#10b981"},
    {"canonical_name": "Somalie", "alias": "Mogadishu", "category": "Région", "color": "#10b981"},
    {"canonical_name": "Somalie", "alias": "Puntland", "category": "Région", "color": "#10b981"},
    {"canonical_name": "Somalie", "alias": "Jubaland", "category": "Région", "color": "#10b981"},
    {"canonical_name": "Somaliland", "alias": "Hargeisa", "category": "Région", "color": "#ec4899"},
    {"canonical_name": "Port de Berbera", "alias": "Berbera", "category": "Infrastructure", "color": "#ec4899"},
    {"canonical_name": "Yémen", "alias": "Sanaa", "category": "Région", "color": "#ef4444"},
    {"canonical_name": "Yémen", "alias": "Aden", "category": "Région", "color": "#ef4444"},
    {"canonical_name": "Port de Hodeïda", "alias": "Hodeïda", "category": "Infrastructure", "color": "#ef4444"},
    {"canonical_name": "Port de Hodeïda", "alias": "Hodeidah", "category": "Infrastructure", "color": "#ef4444"},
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
        if "analyst_note" not in art_cols:
            cursor.execute("ALTER TABLE articles ADD COLUMN analyst_note TEXT DEFAULT ''")
        if "reliability_score" not in art_cols:
            cursor.execute("ALTER TABLE articles ADD COLUMN reliability_score TEXT DEFAULT ''")

        # NOUVELLES COLONNES CH-03 (RÉSOLUTION TEXTE INTÉGRAL EN FOND)
        if "fulltext_attempts" not in art_cols:
            cursor.execute("ALTER TABLE articles ADD COLUMN fulltext_attempts INTEGER DEFAULT 0")
        if "fulltext_resolved_at" not in art_cols:
            cursor.execute("ALTER TABLE articles ADD COLUMN fulltext_resolved_at TEXT NULL")
        if "original_resolved_url" not in art_cols:
            cursor.execute("ALTER TABLE articles ADD COLUMN original_resolved_url TEXT NULL")

        # NOUVELLES COLONNES PHASE V5 (REVUE DE PRESSE SDAT)
        if "bulletin_title_override" not in art_cols:
            cursor.execute("ALTER TABLE articles ADD COLUMN bulletin_title_override TEXT NULL")
        if "bulletin_summary_override" not in art_cols:
            cursor.execute("ALTER TABLE articles ADD COLUMN bulletin_summary_override TEXT NULL")
        if "bulletin_included" not in art_cols:
            cursor.execute("ALTER TABLE articles ADD COLUMN bulletin_included INTEGER DEFAULT 1")

        cursor.execute("CREATE INDEX IF NOT EXISTS idx_articles_source_id ON articles(source_id);")
        cursor.execute("CREATE INDEX IF NOT EXISTS idx_articles_engine ON articles(engine);")
        cursor.execute("CREATE INDEX IF NOT EXISTS idx_articles_canonical_hash ON articles(canonical_hash);")
        cursor.execute("CREATE INDEX IF NOT EXISTS idx_articles_is_sanctuarized ON articles(is_sanctuarized);")
        cursor.execute("CREATE INDEX IF NOT EXISTS idx_articles_sdat_rubrique ON articles(sdat_rubrique);")
        cursor.execute("CREATE INDEX IF NOT EXISTS idx_articles_translation_status ON articles(translation_status);")
        cursor.execute("CREATE INDEX IF NOT EXISTS idx_articles_fulltext_attempts ON articles(fulltext_attempts);")
        cursor.execute("CREATE INDEX IF NOT EXISTS idx_articles_bulletin_included ON articles(bulletin_included);")

        # Migration dynamique pour la table sources
        cursor.execute("PRAGMA table_info(sources)")
        src_cols = [row[1] for row in cursor.fetchall()]
        if "source_type" not in src_cols:
            cursor.execute("ALTER TABLE sources ADD COLUMN source_type TEXT DEFAULT 'presse_indep'")
        cursor.execute("CREATE INDEX IF NOT EXISTS idx_sources_source_type ON sources(source_type);")

        # Rétro-compatibilité : tagger 'telegram' pour les canaux Telegram et 'direct' pour les autres sources directes
        cursor.execute("UPDATE articles SET engine = 'telegram' WHERE url LIKE 'https://t.me/%' AND engine != 'telegram'")
        cursor.execute("UPDATE articles SET engine = 'direct' WHERE source_id IS NOT NULL AND url NOT LIKE 'https://t.me/%' AND (engine IS NULL OR engine NOT IN ('direct', 'telegram'))")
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
                rule_id INTEGER NULL REFERENCES rules(id) ON DELETE SET NULL,
                matched_term TEXT NULL,
                PRIMARY KEY (article_id, tag_id)
            );
        """)
        cursor.execute("PRAGMA table_info(article_tags)")
        at_cols = [row[1] for row in cursor.fetchall()]
        if "rule_id" not in at_cols:
            cursor.execute("ALTER TABLE article_tags ADD COLUMN rule_id INTEGER NULL REFERENCES rules(id) ON DELETE SET NULL")
        if "matched_term" not in at_cols:
            cursor.execute("ALTER TABLE article_tags ADD COLUMN matched_term TEXT NULL")

        cursor.execute("CREATE INDEX IF NOT EXISTS idx_article_tags_tag ON article_tags(tag_id);")
        cursor.execute("CREATE INDEX IF NOT EXISTS idx_article_tags_article ON article_tags(article_id);")
        cursor.execute("CREATE INDEX IF NOT EXISTS idx_article_tags_rule ON article_tags(rule_id);")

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

        # Amorçage des 4 Vues Opérationnelles SDAT par défaut si la table est vide
        sv_count = cursor.execute("SELECT COUNT(*) FROM saved_views").fetchone()[0]
        if sv_count == 0:
            default_views = [
                (
                    "Alertes Critiques Djibouti",
                    "🚨",
                    json.dumps({"tag_id": 1, "period": "48h", "unread_only": False}),
                    1,
                ),
                (
                    "Corridor Mer Rouge & Ports",
                    "⚓",
                    json.dumps({"search": "Doraleh OR Bab-el-Mandeb OR Hodeïda OR Aspides OR Houthis OR Berbera", "period": "48h"}),
                    2,
                ),
                (
                    "Terrain OSINT Telegram",
                    "✈️",
                    json.dumps({"engine": "telegram", "period": "48h"}),
                    3,
                ),
                (
                    "Sujets Corroborés (≥2 sources)",
                    "🔗",
                    json.dumps({"corroborated_only": True, "period": "48h"}),
                    4,
                ),
            ]
            cursor.executemany(
                "INSERT INTO saved_views (name, icon, filters_json, position) VALUES (?, ?, ?, ?)",
                default_views,
            )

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

        # 8c. Tables Revue de Presse SDAT & Historique des Éditions (Phase V5)
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS bulletin_editions (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                ref_code TEXT NOT NULL UNIQUE,
                edition TEXT NOT NULL,
                edition_date TEXT NOT NULL,
                period_filter TEXT DEFAULT 'all',
                density_mode TEXT DEFAULT 'complet',
                chief_note TEXT DEFAULT '',
                articles_count INTEGER DEFAULT 0,
                snapshot_json TEXT NOT NULL,
                docx_path TEXT NULL,
                created_at TEXT DEFAULT (datetime('now'))
            );
        """)
        cursor.execute("CREATE INDEX IF NOT EXISTS idx_bulletin_editions_date ON bulletin_editions(edition_date DESC);")
        cursor.execute("CREATE INDEX IF NOT EXISTS idx_bulletin_editions_ref ON bulletin_editions(ref_code);")

        cursor.execute("""
            CREATE TABLE IF NOT EXISTS bulletin_drafts (
                id INTEGER PRIMARY KEY CHECK (id = 1),
                edition TEXT DEFAULT 'matin',
                period_filter TEXT DEFAULT 'all',
                density_mode TEXT DEFAULT 'complet',
                chief_note TEXT DEFAULT '',
                updated_at TEXT DEFAULT (datetime('now'))
            );
        """)
        cursor.execute("""
            INSERT OR IGNORE INTO bulletin_drafts (id, edition, period_filter, density_mode, chief_note)
            VALUES (1, 'matin', 'all', 'complet', '')
        """)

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

        # 10. Amorçage automatique des mots-clés par défaut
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

        # 11b. Liaison automatique Unicode-safe en Python des mots-clés aux Théâtres (Dossiers)
        folder_rows = cursor.execute("SELECT id, name FROM folders").fetchall()
        folder_map = {r["name"]: r["id"] for r in folder_rows}
        kw_rows = cursor.execute("SELECT id, term, folder_id FROM keywords").fetchall()
        for kr in kw_rows:
            if kr["folder_id"] is not None:
                continue
            t_cf = (kr["term"] or "").strip().casefold()
            target_fid = None
            if "djibouti" in t_cf:
                target_fid = folder_map.get("Djibouti")
            elif t_cf in ("éthiopie", "ethiopie", "ethiopia"):
                target_fid = folder_map.get("Éthiopie")
            elif t_cf in ("érythrée", "erythree", "eritrea"):
                target_fid = folder_map.get("Érythrée")
            elif t_cf in ("somalie", "somalia", "somaliland"):
                target_fid = folder_map.get("Somalie & Somaliland")
            elif "yémen" in t_cf or "yemen" in t_cf or "houthi" in t_cf or "mer rouge" in t_cf:
                target_fid = folder_map.get("Yémen & Mer Rouge")
            elif "shabaab" in t_cf or "terrorisme" in t_cf or "terrorism" in t_cf:
                target_fid = folder_map.get("Terrorisme & Menaces")
            elif "corne" in t_cf or "horn" in t_cf:
                target_fid = folder_map.get("Corne de l'Afrique (Régional)")
            if target_fid:
                cursor.execute("UPDATE keywords SET folder_id = ? WHERE id = ?", (target_fid, kr["id"]))

        # 11c. Réparation automatique du flux Eastleigh Voice s'il utilisait l'ancienne URL en erreur
        cursor.execute("""
            UPDATE sources
            SET feed_url = 'https://news.google.com/rss/search?q=site:eastleighvoice.co.ke+OR+%22Eastleigh+Voice%22&hl=en-KE&gl=KE&ceid=KE:en',
                consecutive_errors = 0,
                last_error = NULL
            WHERE name = 'The Eastleigh Voice' AND feed_url = 'https://eastleighvoice.ke/feed/'
        """)

        # 11d. Amorçage des canaux Telegram OSINT et sources Érythrée dans sources et source_folders
        osint_seed_sources = [
            ("Shabait (Eritrea Ministry of Information)", "https://shabait.com/feed/", "https://shabait.com/", "Presse Régionale", "#06b6d4", "officiel", "Érythrée"),
            ("Awate (Eritrean News & Analysis)", "https://awate.com/feed/", "https://awate.com/", "Presse Régionale", "#0891b2", "presse_indep", "Érythrée"),
            ("Telegram OSINT — Tikvah Ethiopia", "https://t.me/s/TikvahEthiopia", "https://t.me/s/TikvahEthiopia", "Presse Régionale", "#f59e0b", "osint_terrain", "Éthiopie"),
            ("Telegram OSINT — AnsarAllah Media Center (Yémen)", "https://t.me/s/AnsarAllahMC", "https://t.me/s/AnsarAllahMC", "Sécurité Maritime", "#dc2626", "osint_terrain", "Yémen & Mer Rouge"),
            ("Telegram OSINT — Militant Wire", "https://t.me/s/MilitantWire", "https://t.me/s/MilitantWire", "Sécurité & Menaces", "#dc2626", "osint_terrain", "Terrorisme & Menaces"),
            ("Telegram OSINT — Garowe Online Live", "https://t.me/s/garoweonline", "https://t.me/s/garoweonline", "Presse Régionale", "#10b981", "osint_terrain", "Somalie & Somaliland"),
            ("Telegram OSINT — Middle East & Red Sea Spectator", "https://t.me/s/Middle_East_Spectator", "https://t.me/s/Middle_East_Spectator", "Sécurité Maritime", "#ef4444", "osint_terrain", "Yémen & Mer Rouge"),
        ]
        for s_name, s_feed, s_site, s_cat, s_col, s_type, s_folder_name in osint_seed_sources:
            cursor.execute("""
                INSERT OR IGNORE INTO sources (name, feed_url, site_url, category, color, source_type, is_active)
                VALUES (?, ?, ?, ?, ?, ?, 1)
            """, (s_name, s_feed, s_site, s_cat, s_col, s_type))
            s_row = cursor.execute("SELECT id FROM sources WHERE feed_url = ?", (s_feed,)).fetchone()
            f_id = folder_map.get(s_folder_name)
            if s_row and f_id:
                cursor.execute("INSERT OR IGNORE INTO source_folders (source_id, folder_id) VALUES (?, ?)", (s_row["id"], f_id))

        # 12. Amorçage des tags par défaut
        for tg in DEFAULT_TAGS:
            cursor.execute("""
                INSERT OR IGNORE INTO tags (name, color)
                VALUES (?, ?)
            """, (tg["name"], tg["color"]))

        # 12b. Amorçage des 4 Règles d'Automatisation SDAT par défaut (si la table rules est vide)
        cursor.execute("SELECT COUNT(*) FROM rules")
        if cursor.fetchone()[0] == 0:
            import json as _json
            tag_rows = cursor.execute("SELECT id, name FROM tags").fetchall()
            tag_map = {r["name"]: r["id"] for r in tag_rows}
            prio_id = tag_map.get("Prioritaire", 1)
            mar_id = tag_map.get("Sécurité Maritime", prio_id)
            diplo_id = tag_map.get("Diplomatie & IGAD", prio_id)

            default_rules = [
                (
                    "🔥 Alerte Souveraineté & Sécurité Djibouti",
                    _json.dumps({
                        "scope": "headline",
                        "any": [
                            "djibouti", "doraleh", "damerjog", "guelleh", "tadjourah", "obock",
                            "lemonnier", "fad", "forces armées djiboutiennes", "garde-côtes",
                            "garde cotes", "police djiboutienne", "gendarmerie djiboutienne"
                        ],
                        "require_any": [
                            "attaque", "explosion", "arrestation", "menace", "drone", "saisie",
                            "frontière", "militaire", "piraterie", "otage", "armée", "conflit",
                            "incident", "frappe", "missile", "navire", "sécurité", "défense",
                            "attentat", "incursion", "tirs", "sabotage", "embuscade"
                        ],
                        "none": [
                            "football", "ligue des champions", "premier league", "mercato",
                            "pronostic", "match", "joueur", "championnat", "caf", "fifa",
                            "inauguration", "célébration", "anniversaire", "fondation",
                            "festival", "musique", "culturel", "tourisme"
                        ]
                    }),
                    _json.dumps([{"action": "tag", "tag_id": prio_id}])
                ),
                (
                    "⚓ Alerte Sécurité Maritime Mer Rouge & Bab-el-Mandeb",
                    _json.dumps({
                        "scope": "headline",
                        "any": [
                            "bab-el-mandeb", "bab el mandeb", "ukmto", "aspides", "houthi",
                            "ansar allah", "mer rouge", "red sea", "golfe d'aden", "gulf of aden",
                            "détroit", "strait", "porte-conteneurs", "pétrolier", "tanker", "cargo",
                            "missile antinavire", "drone maritime", "usv", "uav"
                        ],
                        "none": [
                            "tourisme", "plongée", "aquarium", "croisière festive"
                        ]
                    }),
                    _json.dumps([{"action": "tag", "tag_id": mar_id}])
                ),
                (
                    "🤝 Veille Diplomatique & Intégration Régionale (IGAD / UA)",
                    _json.dumps({
                        "scope": "headline",
                        "any": [
                            "igad", "union africaine", "african union", "mahamoud ali youssouf",
                            "aussom", "atmis", "sommet régional", "accord bilatéral", "négociations de paix"
                        ],
                        "none": [
                            "football", "sport"
                        ]
                    }),
                    _json.dumps([{"action": "tag", "tag_id": diplo_id}])
                ),
                (
                    "🧹 Filtre Anti-Bruit (Sport & Pronostics Football)",
                    _json.dumps({
                        "scope": "headline",
                        "any": ["ligue des champions", "premier league", "mercato", "pronostic", "coupe du monde de football"]
                    }),
                    _json.dumps([{"action": "mark_read"}])
                )
            ]
            for r_name, r_cond, r_act in default_rules:
                cursor.execute("""
                    INSERT INTO rules (name, is_active, conditions_json, actions_json)
                    VALUES (?, 1, ?, ?)
                """, (r_name, r_cond, r_act))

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


def purge_old_articles(hours: int = None, qualified_days: int = None) -> int:
    """
    SPÉCIFICATION 1 (Rétention Intelligente SDAT V4) :
    1. EXCEPTION STRICTE : Tout article marqué is_bookmarked = 1 (⭐ Retenu pour la revue)
       est PROTÉGÉ et conservé indéfiniment.
    2. ARTICLES QUALIFIÉS : Tout article ayant une note d'analyste (analyst_note),
       une cotation OTAN (reliability_score), le statut sanctuarisé (is_sanctuarized=1),
       ou tagué Prioritaire / Sécurité Maritime est conservé pendant `qualified_days` (10 jours par défaut).
    3. FLUX BRUT NON QUALIFIÉ : Purgé après `hours` (48 heures par défaut).
    """
    raw_hours = hours if hours is not None else RETENTION_RAW_HOURS
    q_days = qualified_days if qualified_days is not None else RETENTION_QUALIFIED_DAYS

    with get_db_connection() as conn:
        cursor = conn.cursor()
        
        now = datetime.now(timezone.utc)
        raw_cutoff = (now - timedelta(hours=raw_hours)).isoformat()
        qualified_cutoff = (now - timedelta(days=q_days)).isoformat()
        
        # Requête paramétrée sécurisée à 2 niveaux
        cursor.execute("""
            DELETE FROM articles 
            WHERE is_bookmarked = 0 
              AND (
                -- Cas 1 : Article qualifié (note, cote OTAN, sanctuarisé, tag Prioritaire ou Sécurité Maritime)
                -- -> Purgé seulement s'il dépasse l'échéance des 10 jours
                (
                  (
                    (analyst_note IS NOT NULL AND trim(analyst_note) != '')
                    OR (reliability_score IS NOT NULL AND trim(reliability_score) != '')
                    OR is_sanctuarized = 1
                    OR EXISTS (
                      SELECT 1 FROM article_tags at
                      JOIN tags t ON at.tag_id = t.id
                      WHERE at.article_id = articles.id
                        AND t.name IN ('Prioritaire', 'Sécurité Maritime')
                    )
                  )
                  AND (
                    published_at < ? 
                    OR (published_at IS NULL AND created_at < ?)
                  )
                )
                OR
                -- Cas 2 : Flux brut non qualifié -> Purgé au bout de 48h
                (
                  (analyst_note IS NULL OR trim(analyst_note) = '')
                  AND (reliability_score IS NULL OR trim(reliability_score) = '')
                  AND (is_sanctuarized IS NULL OR is_sanctuarized = 0)
                  AND NOT EXISTS (
                    SELECT 1 FROM article_tags at
                    JOIN tags t ON at.tag_id = t.id
                    WHERE at.article_id = articles.id
                      AND t.name IN ('Prioritaire', 'Sécurité Maritime')
                  )
                  AND (
                    published_at < ? 
                    OR (published_at IS NULL AND created_at < ?)
                  )
                )
              )
        """, (qualified_cutoff, qualified_cutoff, raw_cutoff, raw_cutoff))
        
        deleted_count = cursor.rowcount
        conn.commit()

    if deleted_count > 0:
        logger.info(
            f"Purge automatique intelligente exécutée : {deleted_count} anciens articles supprimés "
            f"(brut > {raw_hours}h, qualifiés > {q_days}j, favoris préservés indéfiniment)."
        )
    return deleted_count


def backup_database(force: bool = False) -> str:
    """
    SPÉCIFICATION 4 : Sauvegarde SQLite à chaud via l'API sqlite3.backup().
    Crée une copie cohérente horodatée dans BACKUP_DIR sans bloquer les lectures/écritures.
    Si force=False, évite les doublons si une sauvegarde récente (< 1h) existe déjà.
    Gère une rotation sur 7 jours.
    """
    os.makedirs(BACKUP_DIR, exist_ok=True)

    if not force:
        try:
            existing = [
                os.path.join(BACKUP_DIR, f)
                for f in os.listdir(BACKUP_DIR)
                if f.startswith("veille_") and f.endswith(".db")
            ]
            if existing:
                latest = max(existing, key=os.path.getmtime)
                latest_age_secs = datetime.now().timestamp() - os.path.getmtime(latest)
                if latest_age_secs < 3600:
                    logger.info(f"Sauvegarde ignorée : une sauvegarde récente existe déjà ({os.path.basename(latest)}, il y a {int(latest_age_secs/60)} min).")
                    return latest
        except Exception as e:
            logger.debug(f"Vérification sauvegarde récente ignorée : {e}")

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


def delete_entity_alias(alias_id: int) -> bool:
    """Supprime un alias d'entité stratégique par son ID."""
    with get_db_connection() as conn:
        cursor = conn.cursor()
        cursor.execute("DELETE FROM entity_aliases WHERE id = ?", (alias_id,))
        conn.commit()
        return cursor.rowcount > 0


# -------------------------------------------------------------
# REVUE DE PRESSE SDAT : BROUILLON & ARCHIVAGE (PHASE V5)
# -------------------------------------------------------------

def save_bulletin_draft(edition: str = "matin", period_filter: str = "all", density_mode: str = "complet", chief_note: str = "") -> dict:
    """Enregistre ou met à jour les paramètres du brouillon de travail de la revue de presse (Chef de quart)."""
    with get_db_connection() as conn:
        cursor = conn.cursor()
        cursor.execute("""
            INSERT INTO bulletin_drafts (id, edition, period_filter, density_mode, chief_note, updated_at)
            VALUES (1, ?, ?, ?, ?, datetime('now'))
            ON CONFLICT(id) DO UPDATE SET
                edition = excluded.edition,
                period_filter = excluded.period_filter,
                density_mode = excluded.density_mode,
                chief_note = excluded.chief_note,
                updated_at = datetime('now');
        """, (edition, period_filter, density_mode, chief_note))
        conn.commit()
        return {
            "id": 1,
            "edition": edition,
            "period_filter": period_filter,
            "density_mode": density_mode,
            "chief_note": chief_note
        }


def get_bulletin_draft() -> dict:
    """Récupère les paramètres du brouillon actuel de la revue de presse."""
    with get_db_connection() as conn:
        row = conn.execute("""
            SELECT id, edition, period_filter, density_mode, chief_note, updated_at
            FROM bulletin_drafts
            WHERE id = 1
        """).fetchone()
        if row:
            return dict(row)
        return {
            "id": 1,
            "edition": "matin",
            "period_filter": "all",
            "density_mode": "complet",
            "chief_note": "",
            "updated_at": None
        }


def archive_bulletin_edition(
    ref_code: str,
    edition: str,
    edition_date: str,
    period_filter: str,
    density_mode: str,
    chief_note: str,
    articles_count: int,
    snapshot_json: str,
    docx_path: str = ""
) -> dict:
    """Archive de façon immuable une édition publiée de la Revue de Presse SDAT."""
    with get_db_connection() as conn:
        cursor = conn.cursor()
        cursor.execute("""
            INSERT INTO bulletin_editions (
                ref_code, edition, edition_date, period_filter, density_mode,
                chief_note, articles_count, snapshot_json, docx_path, created_at
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, datetime('now'))
        """, (
            ref_code, edition, edition_date, period_filter, density_mode,
            chief_note, articles_count, snapshot_json, docx_path
        ))
        new_id = cursor.lastrowid
        conn.commit()
        return {
            "id": new_id,
            "ref_code": ref_code,
            "edition": edition,
            "edition_date": edition_date,
            "period_filter": period_filter,
            "density_mode": density_mode,
            "chief_note": chief_note,
            "articles_count": articles_count,
            "docx_path": docx_path
        }


def get_archived_bulletins(limit: int = 50) -> list:
    """Retourne la liste des revues de presse archivées (sans le lourd snapshot_json pour la vitesse)."""
    with get_db_connection() as conn:
        rows = conn.execute("""
            SELECT id, ref_code, edition, edition_date, period_filter, density_mode,
                   chief_note, articles_count, docx_path, created_at
            FROM bulletin_editions
            ORDER BY id DESC
            LIMIT ?
        """, (limit,)).fetchall()
        return [dict(r) for r in rows]


def get_archived_bulletin_by_id(edition_id: int) -> Optional[dict]:
    """Récupère une revue de presse archivée complète par son ID, y compris son snapshot_json."""
    with get_db_connection() as conn:
        row = conn.execute("""
            SELECT id, ref_code, edition, edition_date, period_filter, density_mode,
                   chief_note, articles_count, snapshot_json, docx_path, created_at
            FROM bulletin_editions
            WHERE id = ?
        """, (edition_id,)).fetchone()
        if row:
            return dict(row)
        return None


def delete_archived_bulletin(edition_id: int) -> bool:
    """Supprime une archive de revue de presse et son fichier .docx associé le cas échéant."""
    archive = get_archived_bulletin_by_id(edition_id)
    if not archive:
        return False

    docx_path = archive.get("docx_path")
    if docx_path and os.path.exists(docx_path):
        try:
            os.remove(docx_path)
            logger.info(f"Fichier docx archivé supprimé : {docx_path}")
        except Exception as e:
            logger.warning(f"Impossible de supprimer le fichier docx archivé {docx_path}: {e}")

    with get_db_connection() as conn:
        cursor = conn.cursor()
        cursor.execute("DELETE FROM bulletin_editions WHERE id = ?", (edition_id,))
        conn.commit()
        return cursor.rowcount > 0



