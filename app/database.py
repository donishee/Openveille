"""
Module de gestion de la base de données SQLite pour OpenVeille V6.
- Connexions auto-fermantes (ClosingSQLiteConnection) : zéro fuite de descripteurs
- Migrations versionnées via PRAGMA user_version (v1 -> v4, 100 % rétrocompatibles V5)
- FTS5 haute performance (trigger ciblé OF title/summary/content + recherche Unicode AR/AM/SO/FR/EN)
- Rétention intelligente SDAT (48h brut / 10j qualifié / protection infinie ⭐) avec purge des médias orphelins
- Sauvegarde à chaud atomique via sqlite3.backup()
"""

import hashlib
import json
import logging
import os
import re
import sqlite3
import threading
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional

from app.core.config import get_settings
from app.core.security import normalize_nato_score, sanitize_hex_color

logger = logging.getLogger("openveille.db")

SCHEMA_VERSION = 18
_AUDIT_LOG_LOCK = threading.Lock()

DEFAULT_JARVIS_CONFIG: Dict[str, Any] = {
    "monthly_budget_usd": 3.00,
    "daily_soft_cap_usd": 0.12,
    "daily_max_calls": 20,
    "min_auto_cooldown_minutes": 30,
    "auto_analyze_critical": True,
    "auto_trigger_threshold": 75,
    "proactive_briefings_enabled": True,
    "midday_hour_eat": 11,
    "evening_hour_eat": 18,
    "price_per_1m_input_usd": 0.30,
    "price_per_1m_output_usd": 0.90,
    "max_prompt_chars": 9500,
}

# Aliases de rétrocompatibilité évalués au chargement (les fonctions lisent get_settings() à chaud)
_initial_settings = get_settings()
DB_PATH = _initial_settings.database_path
BACKUP_DIR = _initial_settings.backup_dir
RETENTION_RAW_HOURS = _initial_settings.retention_raw_hours
RETENTION_QUALIFIED_DAYS = _initial_settings.retention_qualified_days

# Mots-clés initiaux de la cellule de veille (language='all' pour couvrir FR + EN + AR + Régional)
DEFAULT_KEYWORDS = [
    {"term": "Djibouti", "category": "Corne de l'Afrique", "color": "#3b82f6", "language": "all"},
    {"term": "Éthiopie", "category": "Corne de l'Afrique", "color": "#f59e0b", "language": "all"},
    {"term": "Érythrée", "category": "Corne de l'Afrique", "color": "#06b6d4", "language": "all"},
    {"term": "Somalie", "category": "Corne de l'Afrique", "color": "#10b981", "language": "all"},
    {"term": "Somaliland", "category": "Corne de l'Afrique", "color": "#ec4899", "language": "all"},
    {"term": "Yémen", "category": "Moyen-Orient", "color": "#ef4444", "language": "all"},
    {"term": "Houthis / Mer Rouge", "category": "Sécurité & Menaces", "color": "#dc2626", "language": "all"},
    {"term": "Corne de l'Afrique", "category": "Régional", "color": "#8b5cf6", "language": "all"},
    {"term": "Al-Shabaab / Terrorisme", "category": "Sécurité & Menaces", "color": "#b91c1c", "language": "all"},
]

# Dossiers initiaux (Théâtres d'Opérations)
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
    {"name": "Sécurité & Défense", "color": "#f97316"},
    {"name": "Diplomatie & IGAD", "color": "#3b82f6"},
    {"name": "À analyser", "color": "#f59e0b"},
    {"name": "Vérifié", "color": "#10b981"},
    {"name": "Archive", "color": "#6b7280"},
]

# Entités & alias stratégiques V6 (catégories non écrasées + multilingue FR/EN/AR/AM/SO, sans UKMTO)
DEFAULT_ENTITY_ALIASES = [
    # Factions & groupes armés
    {"canonical_name": "Houthis / Ansar Allah", "alias": "Houthis", "category": "Faction", "color": "#ef4444", "entity_role": "Mouvement armé yéménite"},
    {"canonical_name": "Houthis / Ansar Allah", "alias": "Houthi", "category": "Faction", "color": "#ef4444", "entity_role": "Mouvement armé yéménite"},
    {"canonical_name": "Houthis / Ansar Allah", "alias": "Ansar Allah", "category": "Faction", "color": "#ef4444", "entity_role": "Mouvement armé yéménite"},
    {"canonical_name": "Houthis / Ansar Allah", "alias": "Yahya Saree", "category": "Faction", "color": "#ef4444", "entity_role": "Porte-parole militaire Houthi"},
    {"canonical_name": "Houthis / Ansar Allah", "alias": "الحوثيون", "category": "Faction", "color": "#ef4444", "entity_role": "Mouvement armé yéménite"},
    {"canonical_name": "Houthis / Ansar Allah", "alias": "أنصار الله", "category": "Faction", "color": "#ef4444", "entity_role": "Mouvement armé yéménite"},
    {"canonical_name": "Al-Shabaab", "alias": "Al-Shabaab", "category": "Faction", "color": "#b91c1c", "entity_role": "Groupe terroriste affilié Al-Qaïda"},
    {"canonical_name": "Al-Shabaab", "alias": "Al-Chabab", "category": "Faction", "color": "#b91c1c", "entity_role": "Groupe terroriste affilié Al-Qaïda"},
    {"canonical_name": "Al-Shabaab", "alias": "Al-Shabab", "category": "Faction", "color": "#b91c1c", "entity_role": "Groupe terroriste affilié Al-Qaïda"},
    {"canonical_name": "Al-Shabaab", "alias": "حركة الشباب", "category": "Faction", "color": "#b91c1c", "entity_role": "Groupe terroriste affilié Al-Qaïda"},
    {"canonical_name": "AQPA / AQAP", "alias": "AQPA", "category": "Faction", "color": "#991b1b", "entity_role": "Al-Qaïda dans la péninsule arabique"},
    {"canonical_name": "AQPA / AQAP", "alias": "AQAP", "category": "Faction", "color": "#991b1b", "entity_role": "Al-Qaïda dans la péninsule arabique"},
    {"canonical_name": "TPLF", "alias": "TPLF", "category": "Faction", "color": "#f59e0b", "entity_role": "Front de libération du peuple du Tigré"},
    {"canonical_name": "Milice FANO", "alias": "FANO", "category": "Faction", "color": "#d97706", "entity_role": "Milice régionale Amhara (Éthiopie)"},
    {"canonical_name": "OLA / OLF-Shene", "alias": "OLA", "category": "Faction", "color": "#b45309", "entity_role": "Armée de libération Oromo"},
    # Leaders (canoniques distincts -> zéro écrasement de catégorie)
    {"canonical_name": "Ismail Omar Guelleh", "alias": "Ismail Omar Guelleh", "category": "Leader", "color": "#2563eb", "entity_role": "Président de la République de Djibouti"},
    {"canonical_name": "Ismail Omar Guelleh", "alias": "Guelleh", "category": "Leader", "color": "#2563eb", "entity_role": "Président de la République de Djibouti"},
    {"canonical_name": "Ismail Omar Guelleh", "alias": "إسماعيل عمر جيله", "category": "Leader", "color": "#2563eb", "entity_role": "Président de la République de Djibouti"},
    {"canonical_name": "Mahamoud Ali Youssouf", "alias": "Mahamoud Ali Youssouf", "category": "Leader", "color": "#3b82f6", "entity_role": "Président de la Commission de l'UA / Diplomatie Djibouti"},
    {"canonical_name": "Abiy Ahmed", "alias": "Abiy Ahmed", "category": "Leader", "color": "#f59e0b", "entity_role": "Premier ministre d'Éthiopie"},
    {"canonical_name": "Abiy Ahmed", "alias": "አብይ አህመድ", "category": "Leader", "color": "#f59e0b", "entity_role": "Premier ministre d'Éthiopie"},
    {"canonical_name": "Isaias Afwerki", "alias": "Isaias Afwerki", "category": "Leader", "color": "#06b6d4", "entity_role": "Président de l'Érythrée"},
    {"canonical_name": "Hassan Sheikh Mohamud", "alias": "Hassan Sheikh", "category": "Leader", "color": "#10b981", "entity_role": "Président de la Somalie"},
    {"canonical_name": "Hassan Sheikh Mohamud", "alias": "Xasan Sheekh", "category": "Leader", "color": "#10b981", "entity_role": "Président de la Somalie"},
    # Infrastructures stratégiques
    {"canonical_name": "Port de Doraleh", "alias": "Doraleh", "category": "Infrastructure", "color": "#3b82f6", "entity_role": "Terminal stratégique de Djibouti"},
    {"canonical_name": "Port de Doraleh", "alias": "SGTD", "category": "Infrastructure", "color": "#3b82f6", "entity_role": "Société de Gestion du Terminal de Doraleh"},
    {"canonical_name": "Port de Doraleh", "alias": "DMP", "category": "Infrastructure", "color": "#3b82f6", "entity_role": "Doraleh Multi-Purpose Port"},
    {"canonical_name": "Port de Doraleh", "alias": "DPFZA", "category": "Infrastructure", "color": "#3b82f6", "entity_role": "Autorité des Ports et Zones Franches de Djibouti"},
    {"canonical_name": "Damerjog", "alias": "Damerjog", "category": "Infrastructure", "color": "#3b82f6", "entity_role": "Zone industrielle et portuaire de Djibouti"},
    {"canonical_name": "Camp Lemonnier", "alias": "Lemonnier", "category": "Infrastructure", "color": "#1d4ed8", "entity_role": "Base militaire à Djibouti"},
    {"canonical_name": "Mer Rouge / Bab-el-Mandeb", "alias": "Bab-el-Mandeb", "category": "Infrastructure", "color": "#dc2626", "entity_role": "Détroit stratégique"},
    {"canonical_name": "Mer Rouge / Bab-el-Mandeb", "alias": "Mandab Strait", "category": "Infrastructure", "color": "#dc2626", "entity_role": "Détroit stratégique"},
    {"canonical_name": "Mer Rouge / Bab-el-Mandeb", "alias": "باب المندب", "category": "Infrastructure", "color": "#dc2626", "entity_role": "Détroit stratégique"},
    {"canonical_name": "Barrage GERD", "alias": "GERD", "category": "Infrastructure", "color": "#f59e0b", "entity_role": "Grand barrage de la Renaissance éthiopienne"},
    {"canonical_name": "Port d'Assab", "alias": "Assab", "category": "Infrastructure", "color": "#06b6d4", "entity_role": "Port érythréen stratégique"},
    {"canonical_name": "Port de Massawa", "alias": "Massawa", "category": "Infrastructure", "color": "#06b6d4", "entity_role": "Port érythréen sur la mer Rouge"},
    {"canonical_name": "Port de Berbera", "alias": "Berbera", "category": "Infrastructure", "color": "#ec4899", "entity_role": "Port du Somaliland"},
    {"canonical_name": "Port de Hodeïda", "alias": "Hodeïda", "category": "Infrastructure", "color": "#ef4444", "entity_role": "Port stratégique du Yémen"},
    {"canonical_name": "Port de Hodeïda", "alias": "Hodeidah", "category": "Infrastructure", "color": "#ef4444", "entity_role": "Port stratégique du Yémen"},
    {"canonical_name": "Port de Hodeïda", "alias": "الحديدة", "category": "Infrastructure", "color": "#ef4444", "entity_role": "Port stratégique du Yémen"},
    # Organisations
    {"canonical_name": "EUNAVFOR Aspides", "alias": "Aspides", "category": "Organisation", "color": "#2563eb", "entity_role": "Opération navale européenne"},
    {"canonical_name": "IGAD", "alias": "IGAD", "category": "Organisation", "color": "#8b5cf6", "entity_role": "Autorité intergouvernementale pour le développement"},
    {"canonical_name": "Union Africaine", "alias": "Union Africaine", "category": "Organisation", "color": "#8b5cf6", "entity_role": "Organisation continentale"},
    {"canonical_name": "Union Africaine", "alias": "African Union", "category": "Organisation", "color": "#8b5cf6", "entity_role": "Organisation continentale"},
    {"canonical_name": "AUSSOM / ATMIS", "alias": "AUSSOM", "category": "Organisation", "color": "#10b981", "entity_role": "Mission de stabilisation en Somalie"},
    {"canonical_name": "AUSSOM / ATMIS", "alias": "ATMIS", "category": "Organisation", "color": "#10b981", "entity_role": "Mission de transition en Somalie"},
    # Régions & Villes clés
    {"canonical_name": "Djibouti", "alias": "Tadjourah", "category": "Région", "color": "#3b82f6", "entity_role": "Région nord de Djibouti"},
    {"canonical_name": "Djibouti", "alias": "Obock", "category": "Région", "color": "#3b82f6", "entity_role": "Région côtière de Djibouti"},
    {"canonical_name": "Djibouti", "alias": "جيبوتي", "category": "Région", "color": "#3b82f6", "entity_role": "République de Djibouti"},
    {"canonical_name": "Djibouti", "alias": "Jabuuti", "category": "Région", "color": "#3b82f6", "entity_role": "République de Djibouti"},
    {"canonical_name": "Éthiopie", "alias": "Tigré", "category": "Région", "color": "#f59e0b", "entity_role": "Région nord de l'Éthiopie"},
    {"canonical_name": "Éthiopie", "alias": "Tigray", "category": "Région", "color": "#f59e0b", "entity_role": "Région nord de l'Éthiopie"},
    {"canonical_name": "Éthiopie", "alias": "إثيوبيا", "category": "Région", "color": "#f59e0b", "entity_role": "Éthiopie"},
    {"canonical_name": "Éthiopie", "alias": "ኢትዮጵያ", "category": "Région", "color": "#f59e0b", "entity_role": "Éthiopie"},
    {"canonical_name": "Érythrée", "alias": "Asmara", "category": "Région", "color": "#06b6d4", "entity_role": "Capitale de l'Érythrée"},
    {"canonical_name": "Somalie", "alias": "Mogadiscio", "category": "Région", "color": "#10b981", "entity_role": "Capitale de la Somalie"},
    {"canonical_name": "Somalie", "alias": "Mogadishu", "category": "Région", "color": "#10b981", "entity_role": "Capitale de la Somalie"},
    {"canonical_name": "Somalie", "alias": "Puntland", "category": "Région", "color": "#10b981", "entity_role": "État fédéré de Somalie"},
    {"canonical_name": "Somalie", "alias": "Jubaland", "category": "Région", "color": "#10b981", "entity_role": "État fédéré de Somalie"},
    {"canonical_name": "Somalie", "alias": "الصومال", "category": "Région", "color": "#10b981", "entity_role": "Somalie"},
    {"canonical_name": "Somaliland", "alias": "Hargeisa", "category": "Région", "color": "#ec4899", "entity_role": "Capitale du Somaliland"},
    {"canonical_name": "Yémen", "alias": "Sanaa", "category": "Région", "color": "#ef4444", "entity_role": "Sanaa (Yémen)"},
    {"canonical_name": "Yémen", "alias": "Aden", "category": "Région", "color": "#ef4444", "entity_role": "Aden (Sud-Yémen)"},
    {"canonical_name": "Yémen", "alias": "اليمن", "category": "Région", "color": "#ef4444", "entity_role": "Yémen"},
]


class ClosingSQLiteConnection(sqlite3.Connection):
    """
    Connexion SQLite garantissant à la fois commit/rollback ET fermeture du descripteur
    en sortie de bloc `with get_db_connection() as conn:`.
    Élimine toutes les fuites de connexions/snapshots WAL tout en restant 100 % compatible
    avec les appels manuels `.close()`.
    """

    def __exit__(self, exc_type, exc_val, exc_tb):
        try:
            super().__exit__(exc_type, exc_val, exc_tb)
        finally:
            self.close()
        return False


def utc_now_iso() -> str:
    """Retourne l'horodatage UTC canonique homogène (YYYY-MM-DDTHH:MM:SS+00:00)."""
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def utc_offset_iso(**kwargs) -> str:
    """Retourne un horodatage UTC ISO-8601 décalé (ex: hours=24, days=7)."""
    return (datetime.now(timezone.utc) - timedelta(**kwargs)).replace(microsecond=0).isoformat()


def get_db_connection() -> ClosingSQLiteConnection:
    """Ouvre une connexion SQLite avec row_factory, FK stricts, busy_timeout 30s et fermeture auto."""
    settings = get_settings()
    conn = sqlite3.connect(
        settings.database_path,
        timeout=30.0,
        factory=ClosingSQLiteConnection,
    )
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA busy_timeout = 30000;")
    conn.execute("PRAGMA foreign_keys = ON;")
    return conn


def _create_base_schema(cursor: sqlite3.Cursor) -> None:
    """Crée toutes les tables de base (idempotent IF NOT EXISTS)."""
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS folders (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL UNIQUE,
            icon TEXT DEFAULT 'folder',
            position INTEGER DEFAULT 0,
            created_at TEXT DEFAULT (strftime('%Y-%m-%dT%H:%M:%S+00:00', 'now'))
        );
    """)

    cursor.execute("""
        CREATE TABLE IF NOT EXISTS keywords (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            term TEXT NOT NULL UNIQUE,
            category TEXT DEFAULT 'Géopolitique',
            color TEXT DEFAULT '#3b82f6',
            language TEXT DEFAULT 'all',
            is_active INTEGER DEFAULT 1,
            created_at TEXT DEFAULT (strftime('%Y-%m-%dT%H:%M:%S+00:00', 'now')),
            last_synced_at TEXT NULL,
            folder_id INTEGER NULL REFERENCES folders(id) ON DELETE SET NULL
        );
    """)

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
            source_type TEXT DEFAULT 'presse_indep',
            css_selector TEXT NULL,
            poll_interval_min INTEGER DEFAULT 30,
            created_at TEXT DEFAULT (strftime('%Y-%m-%dT%H:%M:%S+00:00', 'now'))
        );
    """)

    cursor.execute("""
        CREATE TABLE IF NOT EXISTS source_folders (
            source_id INTEGER NOT NULL REFERENCES sources(id) ON DELETE CASCADE,
            folder_id INTEGER NOT NULL REFERENCES folders(id) ON DELETE CASCADE,
            PRIMARY KEY (source_id, folder_id)
        );
    """)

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
            keyword_id INTEGER REFERENCES keywords(id) ON DELETE SET NULL,
            keyword_term TEXT,
            source_id INTEGER REFERENCES sources(id) ON DELETE SET NULL,
            is_read INTEGER DEFAULT 0,
            is_bookmarked INTEGER DEFAULT 0,
            created_at TEXT DEFAULT (strftime('%Y-%m-%dT%H:%M:%S+00:00', 'now')),
            engine TEXT DEFAULT 'google',
            canonical_hash TEXT NULL,
            canonical_url_hash TEXT NULL,
            title_fr TEXT NULL,
            content_fr TEXT NULL,
            translation_status TEXT DEFAULT 'none',
            translation_attempts INTEGER DEFAULT 0,
            local_image_path TEXT NULL,
            is_sanctuarized INTEGER DEFAULT 0,
            sanctuarized_at TEXT NULL,
            author TEXT NULL,
            detected_entities_json TEXT NULL,
            sdat_rubrique TEXT NULL,
            bulletin_order INTEGER DEFAULT 0,
            analyst_note TEXT DEFAULT '',
            reliability_score TEXT DEFAULT '',
            fulltext_attempts INTEGER DEFAULT 0,
            fulltext_resolved_at TEXT NULL,
            original_resolved_url TEXT NULL,
            bulletin_title_override TEXT NULL,
            bulletin_summary_override TEXT NULL,
            bulletin_included INTEGER DEFAULT 1,
            ai_summary TEXT NULL,
            ai_category TEXT NULL,
            ai_cluster_id TEXT NULL,
            ai_sentiment REAL NULL,
            ai_rubrique_suggested TEXT NULL,
            ai_nato_suggested TEXT NULL,
            ai_analyzed_at TEXT NULL
        );
    """)

    cursor.execute("""
        CREATE TABLE IF NOT EXISTS tags (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL UNIQUE,
            color TEXT DEFAULT '#3b82f6',
            created_at TEXT DEFAULT (strftime('%Y-%m-%dT%H:%M:%S+00:00', 'now'))
        );
    """)

    cursor.execute("""
        CREATE TABLE IF NOT EXISTS rules (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL,
            is_active INTEGER DEFAULT 1,
            conditions_json TEXT NOT NULL,
            actions_json TEXT NOT NULL,
            hit_count INTEGER DEFAULT 0,
            created_at TEXT DEFAULT (strftime('%Y-%m-%dT%H:%M:%S+00:00', 'now'))
        );
    """)

    cursor.execute("""
        CREATE TABLE IF NOT EXISTS article_tags (
            article_id INTEGER NOT NULL REFERENCES articles(id) ON DELETE CASCADE,
            tag_id INTEGER NOT NULL REFERENCES tags(id) ON DELETE CASCADE,
            created_at TEXT DEFAULT (strftime('%Y-%m-%dT%H:%M:%S+00:00', 'now')),
            rule_id INTEGER NULL REFERENCES rules(id) ON DELETE SET NULL,
            matched_term TEXT NULL,
            PRIMARY KEY (article_id, tag_id)
        );
    """)

    cursor.execute("""
        CREATE TABLE IF NOT EXISTS saved_views (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL,
            icon TEXT DEFAULT '🔖',
            filters_json TEXT NOT NULL,
            position INTEGER DEFAULT 0,
            created_at TEXT DEFAULT (strftime('%Y-%m-%dT%H:%M:%S+00:00', 'now'))
        );
    """)

    cursor.execute("""
        CREATE TABLE IF NOT EXISTS entity_aliases (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            canonical_name TEXT NOT NULL,
            alias TEXT NOT NULL UNIQUE,
            category TEXT DEFAULT 'Faction',
            target_folder_id INTEGER NULL REFERENCES folders(id) ON DELETE SET NULL,
            color TEXT DEFAULT '#ef4444',
            entity_role TEXT DEFAULT '',
            description TEXT DEFAULT '',
            created_at TEXT DEFAULT (strftime('%Y-%m-%dT%H:%M:%S+00:00', 'now'))
        );
    """)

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
            created_at TEXT DEFAULT (strftime('%Y-%m-%dT%H:%M:%S+00:00', 'now'))
        );
    """)

    cursor.execute("""
        CREATE TABLE IF NOT EXISTS bulletin_drafts (
            id INTEGER PRIMARY KEY CHECK (id = 1),
            edition TEXT DEFAULT 'Matinée',
            period_filter TEXT DEFAULT 'all',
            density_mode TEXT DEFAULT 'complet',
            chief_note TEXT DEFAULT '',
            updated_at TEXT DEFAULT (strftime('%Y-%m-%dT%H:%M:%S+00:00', 'now'))
        );
    """)

    # --- NOUVELLES TABLES V6 ---
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS event_clusters (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            cluster_key TEXT NOT NULL UNIQUE,
            title TEXT NOT NULL,
            theater TEXT DEFAULT '',
            summary_ai TEXT DEFAULT '',
            article_count INTEGER DEFAULT 0,
            sources_count INTEGER DEFAULT 0,
            velocity_score REAL DEFAULT 1.0,
            is_weak_signal INTEGER DEFAULT 0,
            first_seen_at TEXT NOT NULL,
            last_seen_at TEXT NOT NULL,
            updated_at TEXT DEFAULT (strftime('%Y-%m-%dT%H:%M:%S+00:00', 'now'))
        );
    """)

    cursor.execute("""
        CREATE TABLE IF NOT EXISTS notification_channels (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL,
            channel_type TEXT NOT NULL, -- 'telegram' | 'email' | 'webhook'
            config_json TEXT NOT NULL DEFAULT '{}',
            is_active INTEGER DEFAULT 1,
            trigger_priority INTEGER DEFAULT 1,
            trigger_digest INTEGER DEFAULT 0,
            last_sent_at TEXT NULL,
            last_error TEXT NULL,
            created_at TEXT DEFAULT (strftime('%Y-%m-%dT%H:%M:%S+00:00', 'now'))
        );
    """)

    cursor.execute("""
        CREATE TABLE IF NOT EXISTS notification_log (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            channel_id INTEGER REFERENCES notification_channels(id) ON DELETE CASCADE,
            article_id INTEGER NULL REFERENCES articles(id) ON DELETE SET NULL,
            cluster_key TEXT NULL,
            event_type TEXT NOT NULL, -- 'priority_alert' | 'digest' | 'test'
            status TEXT NOT NULL,     -- 'sent' | 'failed'
            error_msg TEXT NULL,
            sent_at TEXT DEFAULT (strftime('%Y-%m-%dT%H:%M:%S+00:00', 'now'))
        );
    """)

    cursor.execute("""
        CREATE TABLE IF NOT EXISTS app_settings (
            key TEXT PRIMARY KEY,
            value_json TEXT NOT NULL,
            updated_at TEXT DEFAULT (strftime('%Y-%m-%dT%H:%M:%S+00:00', 'now'))
        );
    """)

    # V6.1 : Dossiers d'Enquête Persistants (« Affaires / Classeurs »)
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS case_files (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            code_ref TEXT NOT NULL UNIQUE,
            title TEXT NOT NULL,
            status TEXT DEFAULT 'open',
            priority TEXT DEFAULT 'normal',
            theater TEXT DEFAULT 'Djibouti',
            summary TEXT DEFAULT '',
            lead_analyst TEXT DEFAULT '',
            created_at TEXT DEFAULT (strftime('%Y-%m-%dT%H:%M:%S+00:00', 'now')),
            updated_at TEXT DEFAULT (strftime('%Y-%m-%dT%H:%M:%S+00:00', 'now'))
        );
    """)

    cursor.execute("""
        CREATE TABLE IF NOT EXISTS case_articles (
            case_id INTEGER NOT NULL REFERENCES case_files(id) ON DELETE CASCADE,
            article_id INTEGER NOT NULL REFERENCES articles(id) ON DELETE CASCADE,
            added_by TEXT DEFAULT '',
            analyst_comment TEXT DEFAULT '',
            added_at TEXT DEFAULT (strftime('%Y-%m-%dT%H:%M:%S+00:00', 'now')),
            PRIMARY KEY (case_id, article_id)
        );
    """)

    cursor.execute("""
        CREATE TABLE IF NOT EXISTS case_notes (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            case_id INTEGER NOT NULL REFERENCES case_files(id) ON DELETE CASCADE,
            author TEXT DEFAULT 'Analyste',
            content TEXT NOT NULL,
            created_at TEXT DEFAULT (strftime('%Y-%m-%dT%H:%M:%S+00:00', 'now'))
        );
    """)

    # V6.1 : Surveillance Pages Officielles & PDF (Diff Tracker)
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS page_monitors (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL,
            url TEXT NOT NULL UNIQUE,
            css_selector TEXT NULL,
            category TEXT DEFAULT 'Djibouti',
            monitor_type TEXT DEFAULT 'page_diff',
            is_active INTEGER DEFAULT 1,
            last_hash TEXT NULL,
            last_snapshot_text TEXT NULL,
            last_diff_summary TEXT NULL,
            last_changed_at TEXT NULL,
            last_checked_at TEXT NULL,
            last_error TEXT NULL,
            created_at TEXT DEFAULT (strftime('%Y-%m-%dT%H:%M:%S+00:00', 'now'))
        );
    """)

    cursor.execute("""
        CREATE TABLE IF NOT EXISTS page_monitor_events (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            monitor_id INTEGER NOT NULL REFERENCES page_monitors(id) ON DELETE CASCADE,
            diff_text TEXT NOT NULL,
            detected_pdfs_json TEXT DEFAULT '[]',
            created_at TEXT DEFAULT (strftime('%Y-%m-%dT%H:%M:%S+00:00', 'now'))
        );
    """)

    # V6.1 : Embeddings souverains optionnels pour RAG archives
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS article_embeddings (
            article_id INTEGER PRIMARY KEY REFERENCES articles(id) ON DELETE CASCADE,
            model TEXT NOT NULL,
            vector_json TEXT NOT NULL,
            updated_at TEXT DEFAULT (strftime('%Y-%m-%dT%H:%M:%S+00:00', 'now'))
        );
    """)

    # V6.1 : Journal d'Audit & Traçabilité SDAT (sans login, compatible Tailscale-User-Login)
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS audit_log (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            actor TEXT NOT NULL,
            role TEXT NOT NULL DEFAULT 'analyst',
            action TEXT NOT NULL,
            target_type TEXT NOT NULL,
            target_id TEXT NOT NULL,
            detail TEXT DEFAULT '',
            created_at TEXT DEFAULT (strftime('%Y-%m-%dT%H:%M:%S+00:00', 'now'))
        );
    """)

    # V6.2 (T2.3) : Historique de santé des sources (glissant 14 jours)
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS source_health_events (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            source_id INTEGER NOT NULL REFERENCES sources(id) ON DELETE CASCADE,
            status TEXT NOT NULL,
            http_status INTEGER NULL,
            latency_ms INTEGER NULL,
            articles_added INTEGER DEFAULT 0,
            detail TEXT DEFAULT '',
            created_at TEXT DEFAULT (strftime('%Y-%m-%dT%H:%M:%S+00:00', 'now'))
        );
    """)

    # V6.2 (T2.2 & T3.2) : Delta atomique anti-purge (exactitude vélocité 14j & rapports mensuels)
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS daily_activity_metrics (
            metric_date TEXT NOT NULL,
            dimension TEXT NOT NULL,
            dimension_key TEXT NOT NULL,
            purged_total INTEGER DEFAULT 0,
            purged_priority INTEGER DEFAULT 0,
            purged_translated INTEGER DEFAULT 0,
            purged_nato_graded INTEGER DEFAULT 0,
            purged_validated INTEGER DEFAULT 0,
            purged_rejected INTEGER DEFAULT 0,
            updated_at TEXT DEFAULT (strftime('%Y-%m-%dT%H:%M:%S+00:00', 'now')),
            PRIMARY KEY (metric_date, dimension, dimension_key)
        );
    """)

    # V6.2 (T2.2) : Règles de surveillance de pics par cible canonique (alertes Telegram)
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS entity_watch_rules (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            canonical_name TEXT NOT NULL UNIQUE,
            is_active INTEGER DEFAULT 1,
            min_mentions_24h INTEGER DEFAULT 4,
            min_velocity_ratio REAL DEFAULT 2.0,
            min_distinct_sources INTEGER DEFAULT 2,
            cooldown_hours INTEGER DEFAULT 6,
            channel_ids_json TEXT DEFAULT '[]',
            last_alert_at TEXT NULL,
            last_peak_value INTEGER DEFAULT 0,
            created_at TEXT DEFAULT (strftime('%Y-%m-%dT%H:%M:%S+00:00', 'now')),
            updated_at TEXT DEFAULT (strftime('%Y-%m-%dT%H:%M:%S+00:00', 'now'))
        );
    """)

    # V6.2 (T2.1) : Cache SQLite de traduction souveraine locale (évite retraduction CPU des doublons)
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS translation_cache (
            cache_key TEXT PRIMARY KEY,
            src_lang TEXT NOT NULL,
            provider TEXT NOT NULL,
            translated_text TEXT NOT NULL,
            created_at TEXT DEFAULT (strftime('%Y-%m-%dT%H:%M:%S+00:00', 'now'))
        );
    """)

    # V6.3 (T3.1) : Archives des SITREP matinaux automatiques (idempotence par sitrep_date_eat)
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS sitrep_editions (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            ref_code TEXT NOT NULL UNIQUE,
            sitrep_date_eat TEXT NOT NULL UNIQUE,
            period_hours INTEGER DEFAULT 24,
            summary_json TEXT NOT NULL,
            map_png_path TEXT NULL,
            html_snapshot TEXT NOT NULL,
            sent_channels_count INTEGER DEFAULT 0,
            created_at TEXT DEFAULT (strftime('%Y-%m-%dT%H:%M:%S+00:00', 'now'))
        );
    """)

    # V6.4 (T4.1) : Empreintes perceptuelles dHash 64-bit (rétention 180 j indépendante de la purge 48 h)
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS media_fingerprints (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            article_id INTEGER NULL,
            article_title TEXT NOT NULL,
            source_name TEXT NOT NULL,
            article_url TEXT DEFAULT '',
            published_at TEXT NOT NULL,
            image_url TEXT DEFAULT '',
            sha256 TEXT NOT NULL,
            dhash_hex TEXT NOT NULL,
            is_generic_logo INTEGER DEFAULT 0,
            created_at TEXT DEFAULT (strftime('%Y-%m-%dT%H:%M:%S+00:00', 'now'))
        );
    """)

    # V6.4 (T4.2) : Jobs de transcription audio/vidéo Whisper CPU & flux radio/TV
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS audio_transcription_jobs (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            source_mode TEXT NOT NULL DEFAULT 'upload',
            title TEXT NOT NULL,
            language TEXT NOT NULL DEFAULT 'fr',
            quality_warning TEXT DEFAULT '',
            status TEXT NOT NULL DEFAULT 'pending',
            duration_sec REAL NULL,
            transcript_text TEXT DEFAULT '',
            article_id INTEGER NULL REFERENCES articles(id) ON DELETE SET NULL,
            error_msg TEXT NULL,
            created_at TEXT DEFAULT (strftime('%Y-%m-%dT%H:%M:%S+00:00', 'now')),
            completed_at TEXT NULL
        );
    """)

    cursor.execute("""
        CREATE TABLE IF NOT EXISTS audio_streams (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL UNIQUE,
            stream_url TEXT NOT NULL,
            language TEXT NOT NULL DEFAULT 'fr',
            category TEXT DEFAULT 'Djibouti',
            duration_sec INTEGER DEFAULT 180,
            is_active INTEGER DEFAULT 1,
            last_captured_at TEXT NULL,
            last_error TEXT NULL,
            created_at TEXT DEFAULT (strftime('%Y-%m-%dT%H:%M:%S+00:00', 'now'))
        );
    """)

    # V7.0 (Pack Cyber SDAT) : IOC défangés, Radar CVE/CERT-FR, Surface .dj & Scellement probatoire SHA-256
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS cyber_iocs (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            article_id INTEGER NULL REFERENCES articles(id) ON DELETE SET NULL,
            ioc_type TEXT NOT NULL,
            value_raw TEXT NOT NULL,
            value_defanged TEXT NOT NULL,
            context_snippet TEXT DEFAULT '',
            source_name TEXT DEFAULT '',
            confidence TEXT DEFAULT 'medium',
            first_seen_at TEXT NOT NULL,
            created_at TEXT DEFAULT (strftime('%Y-%m-%dT%H:%M:%S+00:00', 'now')),
            UNIQUE(article_id, ioc_type, value_raw)
        );
    """)

    cursor.execute("""
        CREATE TABLE IF NOT EXISTS cyber_watch_stack (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL UNIQUE,
            vendor TEXT DEFAULT '',
            category TEXT DEFAULT 'Infrastructure',
            keywords_json TEXT NOT NULL DEFAULT '[]',
            is_active INTEGER DEFAULT 1,
            created_at TEXT DEFAULT (strftime('%Y-%m-%dT%H:%M:%S+00:00', 'now'))
        );
    """)

    cursor.execute("""
        CREATE TABLE IF NOT EXISTS cyber_advisories (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            source TEXT NOT NULL,
            advisory_id TEXT NOT NULL UNIQUE,
            title TEXT NOT NULL,
            cve_ids_json TEXT DEFAULT '[]',
            severity TEXT DEFAULT 'high',
            is_kev INTEGER DEFAULT 0,
            published_at TEXT NOT NULL,
            due_date TEXT DEFAULT '',
            url TEXT DEFAULT '',
            summary TEXT DEFAULT '',
            matched_techs_json TEXT DEFAULT '[]',
            alerted INTEGER DEFAULT 0,
            created_at TEXT DEFAULT (strftime('%Y-%m-%dT%H:%M:%S+00:00', 'now'))
        );
    """)

    cursor.execute("""
        CREATE TABLE IF NOT EXISTS cyber_brand_watch (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL UNIQUE,
            keyword TEXT NOT NULL,
            official_domains_json TEXT NOT NULL DEFAULT '[]',
            category TEXT DEFAULT 'Institution',
            is_active INTEGER DEFAULT 1,
            created_at TEXT DEFAULT (strftime('%Y-%m-%dT%H:%M:%S+00:00', 'now'))
        );
    """)

    cursor.execute("""
        CREATE TABLE IF NOT EXISTS cyber_surface_alerts (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            alert_type TEXT NOT NULL,
            brand_name TEXT DEFAULT '',
            indicator TEXT NOT NULL,
            indicator_defanged TEXT NOT NULL,
            issuer_or_group TEXT DEFAULT '',
            severity TEXT DEFAULT 'high',
            detail TEXT DEFAULT '',
            status TEXT DEFAULT 'open',
            detected_at TEXT NOT NULL,
            created_at TEXT DEFAULT (strftime('%Y-%m-%dT%H:%M:%S+00:00', 'now')),
            UNIQUE(alert_type, indicator)
        );
    """)

    cursor.execute("""
        CREATE TABLE IF NOT EXISTS evidence_seals (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            seal_code TEXT NOT NULL UNIQUE,
            article_id INTEGER NULL REFERENCES articles(id) ON DELETE SET NULL,
            case_id INTEGER NULL REFERENCES case_files(id) ON DELETE SET NULL,
            title TEXT NOT NULL,
            source_name TEXT DEFAULT '',
            source_url TEXT DEFAULT '',
            captured_by TEXT DEFAULT 'Analyste SDAT',
            bundle_path TEXT NOT NULL,
            bundle_sha256 TEXT NOT NULL,
            media_sha256 TEXT DEFAULT '',
            file_size_bytes INTEGER DEFAULT 0,
            metadata_json TEXT DEFAULT '{}',
            created_at TEXT DEFAULT (strftime('%Y-%m-%dT%H:%M:%S+00:00', 'now'))
        );
    """)

    # V8.0 (Suite OSINT XXL) : Capture Vidéo HD Probatoire, Enrichissement IOC, Threat Feeds & Sanctions ONU
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS video_archives (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            seal_code TEXT NOT NULL UNIQUE,
            source_url TEXT NOT NULL,
            platform TEXT DEFAULT 'web',
            title TEXT NOT NULL,
            uploader TEXT DEFAULT '',
            upload_date TEXT DEFAULT '',
            duration_sec REAL NULL,
            width INTEGER NULL,
            height INTEGER NULL,
            resolution_label TEXT DEFAULT '',
            file_path TEXT DEFAULT '',
            filename TEXT DEFAULT '',
            file_size_bytes INTEGER DEFAULT 0,
            sha256 TEXT DEFAULT '',
            thumbnail_url TEXT DEFAULT '',
            quality_mode TEXT DEFAULT 'best_mp4',
            status TEXT NOT NULL DEFAULT 'queued',
            progress_pct INTEGER DEFAULT 0,
            error_msg TEXT DEFAULT '',
            case_id INTEGER NULL REFERENCES case_files(id) ON DELETE SET NULL,
            captured_by TEXT DEFAULT 'Analyste SDAT',
            metadata_json TEXT DEFAULT '{}',
            created_at TEXT DEFAULT (strftime('%Y-%m-%dT%H:%M:%S+00:00', 'now')),
            completed_at TEXT NULL
        );
    """)

    cursor.execute("""
        CREATE TABLE IF NOT EXISTS cyber_enrichments (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            ioc_type TEXT NOT NULL,
            value_raw TEXT NOT NULL,
            risk_score INTEGER DEFAULT 0,
            risk_level TEXT DEFAULT 'info',
            summary TEXT DEFAULT '',
            data_json TEXT NOT NULL DEFAULT '{}',
            enriched_at TEXT NOT NULL,
            UNIQUE(ioc_type, value_raw)
        );
    """)

    cursor.execute("""
        CREATE TABLE IF NOT EXISTS cyber_threat_feeds (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            feed_source TEXT NOT NULL,
            entry_key TEXT NOT NULL UNIQUE,
            title TEXT NOT NULL,
            actor_or_family TEXT DEFAULT '',
            country TEXT DEFAULT '',
            sector TEXT DEFAULT '',
            indicator TEXT DEFAULT '',
            indicator_defanged TEXT DEFAULT '',
            severity TEXT DEFAULT 'high',
            url TEXT DEFAULT '',
            published_at TEXT NOT NULL,
            is_regional INTEGER DEFAULT 0,
            detail TEXT DEFAULT '',
            created_at TEXT DEFAULT (strftime('%Y-%m-%dT%H:%M:%S+00:00', 'now'))
        );
    """)

    cursor.execute("""
        CREATE TABLE IF NOT EXISTS sanctions_entries (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            source TEXT NOT NULL DEFAULT 'UN_SC',
            external_id TEXT NOT NULL,
            name TEXT NOT NULL,
            name_norm TEXT NOT NULL,
            aliases_json TEXT DEFAULT '[]',
            entity_type TEXT DEFAULT 'individual',
            program TEXT DEFAULT '',
            nationality TEXT DEFAULT '',
            remarks TEXT DEFAULT '',
            listed_on TEXT DEFAULT '',
            updated_at TEXT DEFAULT (strftime('%Y-%m-%dT%H:%M:%S+00:00', 'now')),
            UNIQUE(source, external_id)
        );
    """)

    # V8.1 / V8.2 : Poste autonome de Vérification Média & Labo Forensique SDAT
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS media_verifications (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            verify_code TEXT NOT NULL UNIQUE,
            media_type TEXT NOT NULL,
            input_mode TEXT NOT NULL DEFAULT 'url',
            source_url TEXT DEFAULT '',
            title TEXT DEFAULT '',
            platform TEXT DEFAULT '',
            uploader TEXT DEFAULT '',
            upload_date TEXT DEFAULT '',
            session_dir TEXT NOT NULL,
            main_asset TEXT DEFAULT '',
            ela_asset TEXT DEFAULT '',
            sha256 TEXT DEFAULT '',
            file_size_bytes INTEGER DEFAULT 0,
            earliest_date_found TEXT DEFAULT '',
            earliest_source TEXT DEFAULT '',
            verdict_level TEXT DEFAULT 'unverified',
            verdict_text TEXT DEFAULT '',
            keyframes_json TEXT DEFAULT '[]',
            forensics_json TEXT DEFAULT '{}',
            reverse_results_json TEXT DEFAULT '{}',
            case_id INTEGER NULL REFERENCES case_files(id) ON DELETE SET NULL,
            seal_id INTEGER NULL REFERENCES evidence_seals(id) ON DELETE SET NULL,
            seal_code TEXT DEFAULT '',
            captured_by TEXT DEFAULT 'Analyste SDAT',
            created_at TEXT DEFAULT (strftime('%Y-%m-%dT%H:%M:%S+00:00', 'now'))
        );
    """)

    # V8.2 : Mémoire interne anti-recyclage multi-invariante (pHash DCT + dHash + Miroir + Crop central)
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS verify_fingerprints (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            verify_id INTEGER NOT NULL REFERENCES media_verifications(id) ON DELETE CASCADE,
            verify_code TEXT NOT NULL,
            frame_index INTEGER NOT NULL DEFAULT 0,
            title TEXT DEFAULT '',
            platform TEXT DEFAULT '',
            verdict_level TEXT DEFAULT '',
            earliest_date_found TEXT DEFAULT '',
            sha256 TEXT DEFAULT '',
            dhash_hex TEXT NOT NULL,
            dhash_mirror_hex TEXT NOT NULL,
            phash_hex TEXT NOT NULL,
            phash_mirror_hex TEXT NOT NULL,
            center_dhash_hex TEXT NOT NULL,
            created_at TEXT DEFAULT (strftime('%Y-%m-%dT%H:%M:%S+00:00', 'now'))
        );
    """)

    # V9.0 -> V9.3 : Enquêtes SOCMINT & Anti-Avatar (Chasseur 62+ sites, YuNet/FFT/C2PA, Stylométrie, Chronobiologie, CIB, Chaîne Probante SHA-256)
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS socmint_investigations (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            case_code TEXT NOT NULL UNIQUE,
            target_handle TEXT NOT NULL,
            target_kind TEXT NOT NULL DEFAULT 'username',
            risk_score INTEGER DEFAULT 0,
            risk_level TEXT DEFAULT 'low',
            summary TEXT DEFAULT '',
            avatar_asset TEXT DEFAULT '',
            avatar_dhash TEXT DEFAULT '',
            avatar_phash TEXT DEFAULT '',
            avatar_center_dhash TEXT DEFAULT '',
            phash_q0 TEXT DEFAULT '',
            phash_q1 TEXT DEFAULT '',
            phash_q2 TEXT DEFAULT '',
            phash_q3 TEXT DEFAULT '',
            bundle_sha256 TEXT DEFAULT '',
            bundle_path TEXT DEFAULT '',
            seal_id INTEGER NULL REFERENCES evidence_seals(id) ON DELETE SET NULL,
            data_json TEXT NOT NULL DEFAULT '{}',
            case_id INTEGER NULL REFERENCES case_files(id) ON DELETE SET NULL,
            captured_by TEXT DEFAULT 'Analyste SDAT',
            created_at TEXT DEFAULT (strftime('%Y-%m-%dT%H:%M:%S+00:00', 'now'))
        );
    """)


    # V9.4 -> V9.5 : Suivi passif de Pages Publiques Facebook + Coffre Médias Local + Identity Drift & Suppressions
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS facebook_watched_pages (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            page_handle TEXT NOT NULL UNIQUE,
            page_url TEXT NOT NULL,
            display_name TEXT NOT NULL DEFAULT '',
            followers_label TEXT DEFAULT '',
            followers_count INTEGER NULL,
            bio TEXT DEFAULT '',
            bio_clean TEXT DEFAULT '',
            avatar_url TEXT DEFAULT '',
            avatar_local_path TEXT DEFAULT '',
            avatar_sha256 TEXT DEFAULT '',
            avatar_dhash TEXT DEFAULT '',
            category TEXT DEFAULT 'Veille SOCMINT',
            rss_url TEXT DEFAULT '',
            sync_to_desk INTEGER DEFAULT 1,
            is_active INTEGER DEFAULT 1,
            last_polled_at TEXT NULL,
            last_status TEXT DEFAULT 'pending',
            last_error TEXT DEFAULT '',
            consecutive_failures INTEGER DEFAULT 0,
            posts_count INTEGER DEFAULT 0,
            drift_events_count INTEGER DEFAULT 0,
            deleted_posts_count INTEGER DEFAULT 0,
            created_at TEXT DEFAULT (strftime('%Y-%m-%dT%H:%M:%S+00:00', 'now'))
        );
    """)

    cursor.execute("""
        CREATE TABLE IF NOT EXISTS facebook_page_posts (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            page_id INTEGER NOT NULL REFERENCES facebook_watched_pages(id) ON DELETE CASCADE,
            post_uid TEXT NOT NULL UNIQUE,
            post_url TEXT NOT NULL DEFAULT '',
            author_name TEXT DEFAULT '',
            text_content TEXT NOT NULL DEFAULT '',
            original_text_content TEXT NOT NULL DEFAULT '',
            published_at TEXT NOT NULL,
            reactions_count INTEGER DEFAULT 0,
            comments_count INTEGER DEFAULT 0,
            shares_count INTEGER DEFAULT 0,
            images_json TEXT NOT NULL DEFAULT '[]',
            local_images_json TEXT NOT NULL DEFAULT '[]',
            hashtags_json TEXT NOT NULL DEFAULT '[]',
            mentions_json TEXT NOT NULL DEFAULT '[]',
            phones_json TEXT NOT NULL DEFAULT '[]',
            iocs_json TEXT NOT NULL DEFAULT '[]',
            source_method TEXT DEFAULT 'public_ssr',
            is_deleted INTEGER DEFAULT 0,
            deleted_detected_at TEXT NULL,
            deletion_reason TEXT DEFAULT '',
            last_seen_at TEXT NULL,
            missing_polls INTEGER DEFAULT 0,
            is_edited INTEGER DEFAULT 0,
            edit_count INTEGER DEFAULT 0,
            edited_detected_at TEXT NULL,
            captured_at TEXT DEFAULT (strftime('%Y-%m-%dT%H:%M:%S+00:00', 'now'))
        );
    """)

    cursor.execute("""
        CREATE TABLE IF NOT EXISTS facebook_media_vault (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            sha256 TEXT NOT NULL UNIQUE,
            local_path TEXT NOT NULL,
            dhash_hex TEXT NOT NULL DEFAULT '',
            phash_hex TEXT NOT NULL DEFAULT '',
            center_dhash_hex TEXT NOT NULL DEFAULT '',
            width INTEGER DEFAULT 0,
            height INTEGER DEFAULT 0,
            byte_size INTEGER DEFAULT 0,
            mime_type TEXT DEFAULT 'image/jpeg',
            original_url TEXT DEFAULT '',
            first_seen_at TEXT DEFAULT (strftime('%Y-%m-%dT%H:%M:%S+00:00', 'now'))
        );
    """)

    cursor.execute("""
        CREATE TABLE IF NOT EXISTS facebook_page_events (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            page_id INTEGER NOT NULL REFERENCES facebook_watched_pages(id) ON DELETE CASCADE,
            event_type TEXT NOT NULL,
            severity TEXT NOT NULL DEFAULT 'medium',
            title TEXT NOT NULL,
            old_value TEXT DEFAULT '',
            new_value TEXT DEFAULT '',
            post_id INTEGER NULL REFERENCES facebook_page_posts(id) ON DELETE SET NULL,
            meta_json TEXT NOT NULL DEFAULT '{}',
            acknowledged INTEGER DEFAULT 0,
            detected_at TEXT DEFAULT (strftime('%Y-%m-%dT%H:%M:%S+00:00', 'now'))
        );
    """)

    cursor.execute("""
        CREATE TABLE IF NOT EXISTS facebook_page_snapshots (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            page_id INTEGER NOT NULL REFERENCES facebook_watched_pages(id) ON DELETE CASCADE,
            display_name TEXT DEFAULT '',
            followers_label TEXT DEFAULT '',
            followers_count INTEGER NULL,
            bio_clean TEXT DEFAULT '',
            avatar_sha256 TEXT DEFAULT '',
            avatar_local_path TEXT DEFAULT '',
            posts_count INTEGER DEFAULT 0,
            status TEXT DEFAULT 'ok',
            captured_at TEXT DEFAULT (strftime('%Y-%m-%dT%H:%M:%S+00:00', 'now'))
        );
    """)

    # V9.5 : Cache à la demande des 5 modules d'analyse IA (TTL borné <= rétention 48h)
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS ai_module_cache (
            cache_key TEXT PRIMARY KEY,
            module_name TEXT NOT NULL,
            window_hours INTEGER NULL,
            article_id INTEGER NULL REFERENCES articles(id) ON DELETE CASCADE,
            cluster_key TEXT NULL,
            provider TEXT NOT NULL DEFAULT '',
            model TEXT NOT NULL DEFAULT '',
            payload_json TEXT NOT NULL,
            source_article_ids_json TEXT NOT NULL DEFAULT '[]',
            created_at TEXT NOT NULL,
            expires_at TEXT NOT NULL
        );
    """)

    # V9.5 (Mode Jarvis) : Concordances multi-sources, briefings proactifs, cache requêtes, ledger & rollups budget
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS jarvis_concordances (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            concordance_key TEXT NOT NULL UNIQUE,
            zone_id TEXT NOT NULL,
            zone_label TEXT NOT NULL,
            threat_type TEXT NOT NULL,
            severity TEXT NOT NULL,
            threat_score INTEGER NOT NULL,
            title TEXT NOT NULL,
            summary_deterministic TEXT NOT NULL,
            ai_analysis_json TEXT DEFAULT '',
            source_refs_json TEXT NOT NULL DEFAULT '[]',
            flux_types_json TEXT NOT NULL DEFAULT '[]',
            entities_json TEXT NOT NULL DEFAULT '[]',
            geo_points_json TEXT NOT NULL DEFAULT '[]',
            state_hash TEXT NOT NULL,
            llm_analyzed INTEGER DEFAULT 0,
            llm_state_hash TEXT DEFAULT '',
            status TEXT NOT NULL DEFAULT 'active',
            first_seen_at TEXT NOT NULL,
            last_seen_at TEXT NOT NULL,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL,
            expires_at TEXT NOT NULL
        );
    """)

    cursor.execute("""
        CREATE TABLE IF NOT EXISTS jarvis_briefings (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            briefing_key TEXT NOT NULL UNIQUE,
            slot TEXT NOT NULL,
            briefing_date_eat TEXT NOT NULL,
            window_hours INTEGER NOT NULL,
            state_hash TEXT NOT NULL,
            llm_used INTEGER DEFAULT 0,
            provider TEXT DEFAULT '',
            model TEXT DEFAULT '',
            payload_json TEXT NOT NULL,
            source_refs_json TEXT NOT NULL DEFAULT '[]',
            created_at TEXT NOT NULL,
            expires_at TEXT NOT NULL
        );
    """)

    cursor.execute("""
        CREATE TABLE IF NOT EXISTS jarvis_query_cache (
            query_hash TEXT PRIMARY KEY,
            question_norm TEXT NOT NULL,
            zone_filter TEXT DEFAULT '',
            state_hash TEXT NOT NULL,
            llm_used INTEGER DEFAULT 0,
            payload_json TEXT NOT NULL,
            source_refs_json TEXT NOT NULL DEFAULT '[]',
            created_at TEXT NOT NULL,
            expires_at TEXT NOT NULL
        );
    """)

    cursor.execute("""
        CREATE TABLE IF NOT EXISTS jarvis_llm_ledger (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            call_type TEXT NOT NULL,
            cache_key TEXT DEFAULT '',
            provider TEXT NOT NULL,
            model TEXT DEFAULT '',
            input_tokens INTEGER DEFAULT 0,
            output_tokens INTEGER DEFAULT 0,
            est_cost_usd REAL DEFAULT 0.0,
            is_auto INTEGER DEFAULT 0,
            status TEXT NOT NULL,
            created_at TEXT NOT NULL,
            expires_at TEXT NOT NULL
        );
    """)

    cursor.execute("""
        CREATE TABLE IF NOT EXISTS jarvis_budget_rollups (
            period_month TEXT NOT NULL,
            period_date TEXT NOT NULL,
            purged_calls INTEGER DEFAULT 0,
            purged_auto_calls INTEGER DEFAULT 0,
            purged_input_tokens INTEGER DEFAULT 0,
            purged_output_tokens INTEGER DEFAULT 0,
            purged_cost_usd REAL DEFAULT 0.0,
            updated_at TEXT NOT NULL,
            PRIMARY KEY (period_month, period_date)
        );
    """)


def _ensure_columns_for_legacy_dbs(cursor: sqlite3.Cursor) -> None:
    """Ajoute les colonnes introduites au fil des versions V1..V6 si la base est pré-existante."""
    def _add_missing(table: str, specs: List[tuple]):
        cols = {row[1] for row in cursor.execute(f"PRAGMA table_info({table})").fetchall()}
        for col_name, col_def in specs:
            if col_name not in cols:
                cursor.execute(f"ALTER TABLE {table} ADD COLUMN {col_name} {col_def}")

    _add_missing("articles", [
        ("source_id", "INTEGER REFERENCES sources(id) ON DELETE SET NULL"),
        ("engine", "TEXT DEFAULT 'google'"),
        ("canonical_hash", "TEXT NULL"),
        ("canonical_url_hash", "TEXT NULL"),
        ("title_fr", "TEXT NULL"),
        ("content_fr", "TEXT NULL"),
        ("translation_status", "TEXT DEFAULT 'none'"),
        ("translation_attempts", "INTEGER DEFAULT 0"),
        ("local_image_path", "TEXT NULL"),
        ("is_sanctuarized", "INTEGER DEFAULT 0"),
        ("sanctuarized_at", "TEXT NULL"),
        ("author", "TEXT NULL"),
        ("detected_entities_json", "TEXT NULL"),
        ("sdat_rubrique", "TEXT NULL"),
        ("bulletin_order", "INTEGER DEFAULT 0"),
        ("analyst_note", "TEXT DEFAULT ''"),
        ("reliability_score", "TEXT DEFAULT ''"),
        ("fulltext_attempts", "INTEGER DEFAULT 0"),
        ("fulltext_resolved_at", "TEXT NULL"),
        ("original_resolved_url", "TEXT NULL"),
        ("bulletin_title_override", "TEXT NULL"),
        ("bulletin_summary_override", "TEXT NULL"),
        ("bulletin_included", "INTEGER DEFAULT 1"),
        ("ai_summary", "TEXT NULL"),
        ("ai_category", "TEXT NULL"),
        ("ai_cluster_id", "TEXT NULL"),
        ("ai_sentiment", "REAL NULL"),
        ("ai_rubrique_suggested", "TEXT NULL"),
        ("ai_nato_suggested", "TEXT NULL"),
        ("ai_analyzed_at", "TEXT NULL"),
        ("geo_mentions_json", "TEXT NULL"),
        ("workflow_status", "TEXT DEFAULT 'raw'"),
        ("proposed_by", "TEXT DEFAULT ''"),
        ("validated_by", "TEXT DEFAULT ''"),
        ("validated_at", "TEXT NULL"),
        ("nato_rated_by", "TEXT DEFAULT ''"),
        ("translation_provider", "TEXT DEFAULT ''"),
        ("image_recycled_flag", "INTEGER DEFAULT 0"),
        ("image_recycled_match_json", "TEXT NULL"),
        ("exif_metadata_json", "TEXT NULL"),
        ("ioc_count", "INTEGER DEFAULT 0"),
    ])

    _add_missing("sources", [
        ("source_type", "TEXT DEFAULT 'presse_indep'"),
        ("css_selector", "TEXT NULL"),
        ("poll_interval_min", "INTEGER DEFAULT 30"),
        ("reliability_grade", "TEXT DEFAULT ''"),
        ("health_status", "TEXT DEFAULT 'unknown'"),
        ("last_http_status", "INTEGER NULL"),
        ("last_success_at", "TEXT NULL"),
        ("last_article_at", "TEXT NULL"),
        ("last_latency_ms", "INTEGER NULL"),
        ("auto_healed_at", "TEXT NULL"),
        ("auto_heal_count", "INTEGER DEFAULT 0"),
        ("auto_heal_reason", "TEXT NULL"),
    ])

    _add_missing("keywords", [
        ("folder_id", "INTEGER NULL REFERENCES folders(id) ON DELETE SET NULL"),
    ])

    _add_missing("article_tags", [
        ("rule_id", "INTEGER NULL REFERENCES rules(id) ON DELETE SET NULL"),
        ("matched_term", "TEXT NULL"),
    ])

    _add_missing("entity_aliases", [
        ("target_folder_id", "INTEGER NULL REFERENCES folders(id) ON DELETE SET NULL"),
        ("entity_role", "TEXT DEFAULT ''"),
        ("description", "TEXT DEFAULT ''"),
    ])

    _add_missing("notification_channels", [
        ("trigger_sitrep", "INTEGER DEFAULT 0"),
    ])

    _add_missing("audit_log", [
        ("prev_hash", "TEXT DEFAULT ''"),
        ("entry_hash", "TEXT DEFAULT ''"),
    ])

    _add_missing("media_verifications", [
        ("case_id", "INTEGER NULL REFERENCES case_files(id) ON DELETE SET NULL"),
        ("seal_id", "INTEGER NULL REFERENCES evidence_seals(id) ON DELETE SET NULL"),
        ("seal_code", "TEXT DEFAULT ''"),
    ])

    _add_missing("socmint_investigations", [
        ("avatar_center_dhash", "TEXT DEFAULT ''"),
        ("phash_q0", "TEXT DEFAULT ''"),
        ("phash_q1", "TEXT DEFAULT ''"),
        ("phash_q2", "TEXT DEFAULT ''"),
        ("phash_q3", "TEXT DEFAULT ''"),
        ("bundle_sha256", "TEXT DEFAULT ''"),
        ("bundle_path", "TEXT DEFAULT ''"),
        ("seal_id", "INTEGER NULL REFERENCES evidence_seals(id) ON DELETE SET NULL"),
    ])

    _add_missing("facebook_watched_pages", [
        ("followers_count", "INTEGER NULL"),
        ("bio_clean", "TEXT DEFAULT ''"),
        ("avatar_local_path", "TEXT DEFAULT ''"),
        ("avatar_sha256", "TEXT DEFAULT ''"),
        ("avatar_dhash", "TEXT DEFAULT ''"),
        ("consecutive_failures", "INTEGER DEFAULT 0"),
        ("drift_events_count", "INTEGER DEFAULT 0"),
        ("deleted_posts_count", "INTEGER DEFAULT 0"),
    ])

    _add_missing("facebook_page_posts", [
        ("original_text_content", "TEXT NOT NULL DEFAULT ''"),
        ("local_images_json", "TEXT NOT NULL DEFAULT '[]'"),
        ("is_deleted", "INTEGER DEFAULT 0"),
        ("deleted_detected_at", "TEXT NULL"),
        ("deletion_reason", "TEXT DEFAULT ''"),
        ("last_seen_at", "TEXT NULL"),
        ("missing_polls", "INTEGER DEFAULT 0"),
        ("is_edited", "INTEGER DEFAULT 0"),
        ("edit_count", "INTEGER DEFAULT 0"),
        ("edited_detected_at", "TEXT NULL"),
    ])


def _ensure_indexes(cursor: sqlite3.Cursor) -> None:
    """Crée les index optimisés V6 et supprime les index redondants avec UNIQUE/PK."""
    # Suppression des index redondants hérités
    for old_idx in (
        "idx_articles_guid_hash",
        "idx_source_folders_source",
        "idx_article_tags_article",
        "idx_entity_aliases_alias",
        "idx_bulletin_editions_ref",
    ):
        cursor.execute(f"DROP INDEX IF EXISTS {old_idx};")

    indexes = [
        "CREATE INDEX IF NOT EXISTS idx_articles_published_at ON articles(published_at DESC);",
        "CREATE INDEX IF NOT EXISTS idx_articles_keyword_id ON articles(keyword_id);",
        "CREATE INDEX IF NOT EXISTS idx_articles_keyword_term ON articles(keyword_term);",
        "CREATE INDEX IF NOT EXISTS idx_articles_source_id ON articles(source_id);",
        "CREATE INDEX IF NOT EXISTS idx_articles_source_name ON articles(source_name);",
        "CREATE INDEX IF NOT EXISTS idx_articles_engine ON articles(engine);",
        "CREATE INDEX IF NOT EXISTS idx_articles_is_read ON articles(is_read);",
        "CREATE INDEX IF NOT EXISTS idx_articles_bookmarked_pub ON articles(is_bookmarked, published_at DESC);",
        "CREATE INDEX IF NOT EXISTS idx_articles_canonical_hash ON articles(canonical_hash);",
        "CREATE INDEX IF NOT EXISTS idx_articles_canonical_url_hash ON articles(canonical_url_hash);",
        "CREATE INDEX IF NOT EXISTS idx_articles_is_sanctuarized ON articles(is_sanctuarized);",
        "CREATE INDEX IF NOT EXISTS idx_articles_sdat_rubrique ON articles(sdat_rubrique);",
        "CREATE INDEX IF NOT EXISTS idx_articles_translation_status ON articles(translation_status);",
        "CREATE INDEX IF NOT EXISTS idx_articles_fulltext_attempts ON articles(fulltext_attempts);",
        "CREATE INDEX IF NOT EXISTS idx_articles_bulletin_included ON articles(bulletin_included);",
        "CREATE INDEX IF NOT EXISTS idx_articles_cluster_id ON articles(ai_cluster_id);",
        "CREATE INDEX IF NOT EXISTS idx_sources_source_type ON sources(source_type);",
        "CREATE INDEX IF NOT EXISTS idx_source_folders_folder ON source_folders(folder_id);",
        "CREATE INDEX IF NOT EXISTS idx_keywords_folder ON keywords(folder_id);",
        "CREATE INDEX IF NOT EXISTS idx_article_tags_tag ON article_tags(tag_id);",
        "CREATE INDEX IF NOT EXISTS idx_article_tags_rule ON article_tags(rule_id);",
        "CREATE INDEX IF NOT EXISTS idx_entity_aliases_canonical ON entity_aliases(canonical_name);",
        "CREATE INDEX IF NOT EXISTS idx_bulletin_editions_date ON bulletin_editions(edition_date DESC);",
        "CREATE INDEX IF NOT EXISTS idx_event_clusters_last_seen ON event_clusters(last_seen_at DESC);",
        "CREATE INDEX IF NOT EXISTS idx_notification_log_lookup ON notification_log(channel_id, article_id, sent_at DESC);",
        "CREATE INDEX IF NOT EXISTS idx_articles_workflow_status ON articles(workflow_status);",
        "CREATE INDEX IF NOT EXISTS idx_case_articles_article ON case_articles(article_id);",
        "CREATE INDEX IF NOT EXISTS idx_case_notes_case ON case_notes(case_id, created_at DESC);",
        "CREATE INDEX IF NOT EXISTS idx_page_monitor_events_mon ON page_monitor_events(monitor_id, created_at DESC);",
        "CREATE INDEX IF NOT EXISTS idx_audit_log_created ON audit_log(created_at DESC);",
        "CREATE INDEX IF NOT EXISTS idx_source_health_events_src ON source_health_events(source_id, created_at DESC);",
        "CREATE INDEX IF NOT EXISTS idx_daily_metrics_dim_date ON daily_activity_metrics(dimension, metric_date DESC);",
        "CREATE INDEX IF NOT EXISTS idx_translation_cache_created ON translation_cache(created_at);",
        "CREATE INDEX IF NOT EXISTS idx_sitrep_editions_date ON sitrep_editions(sitrep_date_eat DESC);",
        "CREATE INDEX IF NOT EXISTS idx_media_fp_dhash ON media_fingerprints(dhash_hex);",
        "CREATE INDEX IF NOT EXISTS idx_media_fp_sha256 ON media_fingerprints(sha256);",
        "CREATE INDEX IF NOT EXISTS idx_media_fp_created ON media_fingerprints(created_at DESC);",
        "CREATE INDEX IF NOT EXISTS idx_audio_jobs_created ON audio_transcription_jobs(created_at DESC);",
        "CREATE INDEX IF NOT EXISTS idx_cyber_iocs_type_seen ON cyber_iocs(ioc_type, first_seen_at DESC);",
        "CREATE INDEX IF NOT EXISTS idx_cyber_iocs_article ON cyber_iocs(article_id);",
        "CREATE INDEX IF NOT EXISTS idx_cyber_adv_pub ON cyber_advisories(is_kev DESC, published_at DESC);",
        "CREATE INDEX IF NOT EXISTS idx_cyber_surface_det ON cyber_surface_alerts(status, detected_at DESC);",
        "CREATE INDEX IF NOT EXISTS idx_evidence_seals_case ON evidence_seals(case_id, created_at DESC);",
        "CREATE INDEX IF NOT EXISTS idx_evidence_seals_art ON evidence_seals(article_id);",
        "CREATE INDEX IF NOT EXISTS idx_video_archives_created ON video_archives(created_at DESC);",
        "CREATE INDEX IF NOT EXISTS idx_video_archives_case ON video_archives(case_id);",
        "CREATE INDEX IF NOT EXISTS idx_cyber_threat_feeds_pub ON cyber_threat_feeds(is_regional DESC, published_at DESC);",
        "CREATE INDEX IF NOT EXISTS idx_sanctions_name_norm ON sanctions_entries(name_norm);",
        "CREATE INDEX IF NOT EXISTS idx_sanctions_program ON sanctions_entries(program);",
        "CREATE INDEX IF NOT EXISTS idx_media_verif_created ON media_verifications(created_at DESC);",
        "CREATE INDEX IF NOT EXISTS idx_verify_fp_verify ON verify_fingerprints(verify_id);",
        "CREATE INDEX IF NOT EXISTS idx_verify_fp_created ON verify_fingerprints(created_at DESC);",
        "CREATE INDEX IF NOT EXISTS idx_socmint_inv_created ON socmint_investigations(created_at DESC);",
        "CREATE INDEX IF NOT EXISTS idx_socmint_inv_phash ON socmint_investigations(avatar_phash);",
        "CREATE INDEX IF NOT EXISTS idx_socmint_inv_case ON socmint_investigations(case_id);",
        "CREATE INDEX IF NOT EXISTS idx_socmint_inv_phash_q0 ON socmint_investigations(phash_q0);",
        "CREATE INDEX IF NOT EXISTS idx_socmint_inv_phash_q1 ON socmint_investigations(phash_q1);",
        "CREATE INDEX IF NOT EXISTS idx_socmint_inv_phash_q2 ON socmint_investigations(phash_q2);",
        "CREATE INDEX IF NOT EXISTS idx_socmint_inv_phash_q3 ON socmint_investigations(phash_q3);",
        "CREATE INDEX IF NOT EXISTS idx_fb_posts_page_pub ON facebook_page_posts(page_id, published_at DESC);",
        "CREATE INDEX IF NOT EXISTS idx_fb_posts_captured ON facebook_page_posts(captured_at DESC);",
        "CREATE INDEX IF NOT EXISTS idx_fb_posts_deleted ON facebook_page_posts(page_id, is_deleted);",
        "CREATE INDEX IF NOT EXISTS idx_fb_vault_phash ON facebook_media_vault(phash_hex);",
        "CREATE INDEX IF NOT EXISTS idx_fb_events_page_det ON facebook_page_events(page_id, detected_at DESC);",
        "CREATE INDEX IF NOT EXISTS idx_fb_events_ack ON facebook_page_events(acknowledged, detected_at DESC);",
        "CREATE INDEX IF NOT EXISTS idx_fb_snaps_page_cap ON facebook_page_snapshots(page_id, captured_at DESC);",
        "CREATE INDEX IF NOT EXISTS idx_ai_module_cache_mod_exp ON ai_module_cache(module_name, expires_at);",
        "CREATE INDEX IF NOT EXISTS idx_ai_module_cache_art ON ai_module_cache(article_id);",
        "CREATE INDEX IF NOT EXISTS idx_jarvis_concordances_zone_score ON jarvis_concordances(zone_id, threat_score DESC);",
        "CREATE INDEX IF NOT EXISTS idx_jarvis_concordances_last_seen ON jarvis_concordances(last_seen_at);",
        "CREATE INDEX IF NOT EXISTS idx_jarvis_concordances_expires ON jarvis_concordances(expires_at);",
        "CREATE INDEX IF NOT EXISTS idx_jarvis_concordances_status ON jarvis_concordances(status);",
        "CREATE INDEX IF NOT EXISTS idx_jarvis_briefings_date_slot ON jarvis_briefings(briefing_date_eat, slot);",
        "CREATE INDEX IF NOT EXISTS idx_jarvis_ledger_created ON jarvis_llm_ledger(created_at);",
    ]
    for ddl in indexes:
        cursor.execute(ddl)


def _setup_fts5(cursor: sqlite3.Cursor, force_rebuild: bool = False) -> None:
    """Crée la table virtuelle FTS5 et ses triggers ciblés (OF title, summary, content_clean, title_fr, content_fr)."""
    fts_cols = [row[1] for row in cursor.execute("PRAGMA table_info(articles_fts)").fetchall()]
    needs_create = "title_fr" not in fts_cols

    if needs_create:
        cursor.execute("DROP TABLE IF EXISTS articles_fts;")
        cursor.execute("DROP TRIGGER IF EXISTS articles_ai;")
        cursor.execute("DROP TRIGGER IF EXISTS articles_ad;")
        cursor.execute("DROP TRIGGER IF EXISTS articles_au;")
        cursor.execute("""
            CREATE VIRTUAL TABLE articles_fts USING fts5(
                title,
                summary,
                content_clean,
                title_fr,
                content_fr,
                content='articles',
                content_rowid='id',
                tokenize='unicode61 remove_diacritics 2'
            );
        """)
        force_rebuild = True

    # Recréer toujours les triggers pour garantir la clause OF sur articles_au (évite réindex sur is_read)
    cursor.execute("DROP TRIGGER IF EXISTS articles_ai;")
    cursor.execute("DROP TRIGGER IF EXISTS articles_ad;")
    cursor.execute("DROP TRIGGER IF EXISTS articles_au;")

    cursor.execute("""
        CREATE TRIGGER articles_ai AFTER INSERT ON articles BEGIN
            INSERT INTO articles_fts(rowid, title, summary, content_clean, title_fr, content_fr)
            VALUES (
                new.id,
                new.title,
                coalesce(new.summary, ''),
                coalesce(new.content_clean, ''),
                coalesce(new.title_fr, ''),
                coalesce(new.content_fr, '')
            );
        END;
    """)

    cursor.execute("""
        CREATE TRIGGER articles_ad AFTER DELETE ON articles BEGIN
            INSERT INTO articles_fts(articles_fts, rowid, title, summary, content_clean, title_fr, content_fr)
            VALUES (
                'delete',
                old.id,
                old.title,
                coalesce(old.summary, ''),
                coalesce(old.content_clean, ''),
                coalesce(old.title_fr, ''),
                coalesce(old.content_fr, '')
            );
        END;
    """)

    cursor.execute("""
        CREATE TRIGGER articles_au AFTER UPDATE OF title, summary, content_clean, title_fr, content_fr ON articles BEGIN
            INSERT INTO articles_fts(articles_fts, rowid, title, summary, content_clean, title_fr, content_fr)
            VALUES (
                'delete',
                old.id,
                old.title,
                coalesce(old.summary, ''),
                coalesce(old.content_clean, ''),
                coalesce(old.title_fr, ''),
                coalesce(old.content_fr, '')
            );
            INSERT INTO articles_fts(rowid, title, summary, content_clean, title_fr, content_fr)
            VALUES (
                new.id,
                new.title,
                coalesce(new.summary, ''),
                coalesce(new.content_clean, ''),
                coalesce(new.title_fr, ''),
                coalesce(new.content_fr, '')
            );
        END;
    """)

    if force_rebuild:
        cursor.execute("INSERT INTO articles_fts(articles_fts) VALUES('rebuild');")


def _run_versioned_migrations(cursor: sqlite3.Cursor) -> None:
    """Exécute les migrations incrémentales de données pilotées par PRAGMA user_version."""
    current_version = cursor.execute("PRAGMA user_version;").fetchone()[0]
    if current_version >= SCHEMA_VERSION:
        return

    logger.info(f"Migration SQLite OpenVeille : user_version {current_version} -> {SCHEMA_VERSION}")

    # Migration 1 : Normalisation OTAN STANAG 2022 ('A1 - Confirmé' -> 'A1') & dédoublonnage dates ISO UTC
    if current_version < 2:
        rows = cursor.execute(
            "SELECT id, reliability_score FROM articles WHERE reliability_score IS NOT NULL AND trim(reliability_score) != ''"
        ).fetchall()
        for r in rows:
            normalized = normalize_nato_score(r["reliability_score"])
            if normalized != r["reliability_score"]:
                cursor.execute("UPDATE articles SET reliability_score = ? WHERE id = ?", (normalized, r["id"]))

        # Normalisation ponctuelle des engine historiques
        cursor.execute("UPDATE articles SET engine = 'telegram' WHERE url LIKE 'https://t.me/%' AND engine != 'telegram'")
        cursor.execute(
            "UPDATE articles SET engine = 'direct' "
            "WHERE source_id IS NOT NULL AND url NOT LIKE 'https://t.me/%' "
            "AND (engine IS NULL OR engine NOT IN ('direct', 'telegram', 'web_feed'))"
        )
        cursor.execute("UPDATE articles SET engine = 'google' WHERE engine IS NULL OR engine = ''")

        # Normaliser les dates 'YYYY-MM-DD HH:MM:SS' (espace) vers ISO 'T...+00:00'
        cursor.execute("""
            UPDATE articles
            SET published_at = replace(substr(published_at, 1, 19), ' ', 'T') || '+00:00'
            WHERE published_at LIKE '____-__-__ __:__:__%'
        """)
        cursor.execute("""
            UPDATE articles
            SET published_at = substr(published_at, 1, 19) || '+00:00'
            WHERE published_at LIKE '____-__-__T__:__:__Z'
        """)

    # Migration 2 : Corriger brouillon 'matin' -> 'Matinée' & débloquer Eastleigh Voice & retirer UKMTO des entités par défaut
    if current_version < 3:
        cursor.execute("UPDATE bulletin_drafts SET edition = 'Matinée' WHERE id = 1 AND lower(edition) = 'matin'")
        cursor.execute("DELETE FROM entity_aliases WHERE upper(alias) = 'UKMTO'")
        cursor.execute("""
            UPDATE sources
            SET feed_url = 'https://news.google.com/rss/search?q=site:eastleighvoice.co.ke+OR+%22Eastleigh+Voice%22&hl=en-KE&gl=KE&ceid=KE:en',
                consecutive_errors = 0,
                last_error = NULL
            WHERE name = 'The Eastleigh Voice' AND feed_url = 'https://eastleighvoice.ke/feed/'
        """)
        # Basculer les anciens mots-clés par défaut de language='fr' vers 'all' pour débloquer Bing/Yahoo multi-marchés
        default_terms = [kw["term"] for kw in DEFAULT_KEYWORDS]
        placeholders = ",".join("?" for _ in default_terms)
        cursor.execute(
            f"UPDATE keywords SET language = 'all' WHERE language = 'fr' AND term IN ({placeholders})",
            default_terms,
        )

    # Migration 3 : Reconstruire FTS5 une seule fois avec tokenizer unicode61 + séparer leaders dans entity_aliases
    if current_version < 4:
        # Corriger les anciens alias de leaders qui pointaient vers le pays (ex: 'Abiy Ahmed' -> 'Éthiopie')
        leader_fixes = [
            ("Ismail Omar Guelleh", "Ismail Omar Guelleh", "Leader", "#2563eb", "Président de la République de Djibouti"),
            ("Ismail Omar Guelleh", "Guelleh", "Leader", "#2563eb", "Président de la République de Djibouti"),
            ("Mahamoud Ali Youssouf", "Mahamoud Ali Youssouf", "Leader", "#3b82f6", "Président de la Commission de l'UA / Diplomatie Djibouti"),
            ("Abiy Ahmed", "Abiy Ahmed", "Leader", "#f59e0b", "Premier ministre d'Éthiopie"),
            ("Isaias Afwerki", "Isaias Afwerki", "Leader", "#06b6d4", "Président de l'Érythrée"),
            ("Hassan Sheikh Mohamud", "Hassan Sheikh", "Leader", "#10b981", "Président de la Somalie"),
            ("TPLF", "TPLF", "Faction", "#f59e0b", "Front de libération du peuple du Tigré"),
            ("Milice FANO", "FANO", "Faction", "#d97706", "Milice régionale Amhara (Éthiopie)"),
            ("OLA / OLF-Shene", "OLA", "Faction", "#b45309", "Armée de libération Oromo"),
        ]
        for canon, alias, cat, col, role in leader_fixes:
            cursor.execute(
                "UPDATE entity_aliases SET canonical_name = ?, category = ?, color = ?, entity_role = ? WHERE alias = ?",
                (canon, cat, col, role, alias),
            )
        _setup_fts5(cursor, force_rebuild=True)

    # Migration 4 (V6.1) : Pré-cotation de fiabilité OTAN (A/B/C) par défaut sur les sources connues
    if current_version < 5:
        grade_a_patterns = [
            "%La Nation%", "%ADI%", "%Agence Djiboutienne%", "%RFI%", "%France 24%",
            "%BBC%", "%Reuters%", "%IGAD%", "%Africanews%", "%Al Jazeera%",
        ]
        for pat in grade_a_patterns:
            cursor.execute(
                "UPDATE sources SET reliability_grade = 'A' WHERE (reliability_grade IS NULL OR reliability_grade = '') AND name LIKE ?",
                (pat,),
            )
        cursor.execute(
            "UPDATE sources SET reliability_grade = 'C' WHERE (reliability_grade IS NULL OR reliability_grade = '') AND (source_type = 'telegram' OR feed_url LIKE '%t.me%')"
        )
        cursor.execute(
            "UPDATE sources SET reliability_grade = 'B' WHERE reliability_grade IS NULL OR reliability_grade = ''"
        )

    # Migration 5 (V6.2 — Trio ⭐⭐⭐) : Initialisation santé sources + backfill last_article_at anti-purge
    if current_version < 6:
        cursor.execute("""
            UPDATE sources
            SET last_article_at = (
                SELECT MAX(a.published_at) FROM articles a WHERE a.source_id = sources.id
            )
            WHERE last_article_at IS NULL
        """)
        cursor.execute("UPDATE sources SET health_status = 'disabled' WHERE is_active = 0")
        cursor.execute("UPDATE sources SET health_status = 'circuit_open' WHERE is_active = 1 AND COALESCE(consecutive_errors, 0) >= 25")
        cursor.execute("UPDATE sources SET health_status = 'blocked' WHERE is_active = 1 AND COALESCE(consecutive_errors, 0) >= 5 AND COALESCE(consecutive_errors, 0) < 25")
        cursor.execute("UPDATE sources SET health_status = 'degraded' WHERE is_active = 1 AND COALESCE(consecutive_errors, 0) >= 1 AND COALESCE(consecutive_errors, 0) < 5")
        cursor.execute(
            "UPDATE sources SET health_status = 'healthy', last_success_at = COALESCE(last_success_at, last_polled_at) "
            "WHERE is_active = 1 AND COALESCE(consecutive_errors, 0) = 0 AND last_polled_at IS NOT NULL"
        )

    # Migration 9 (V7.0 Pack Cyber SDAT) : chaînage SHA-256 initial des lignes existantes d'audit_log
    if current_version < 9:
        rows = cursor.execute(
            "SELECT id, actor, role, action, target_type, target_id, detail, created_at FROM audit_log ORDER BY id ASC"
        ).fetchall()
        prev_h = "GENESIS"
        for r in rows:
            h = _compute_audit_entry_hash(
                prev_h,
                r["actor"] or "",
                r["role"] or "",
                r["action"] or "",
                r["target_type"] or "",
                r["target_id"] or "",
                r["detail"] or "",
                r["created_at"] or "",
            )
            cursor.execute(
                "UPDATE audit_log SET prev_hash = ?, entry_hash = ? WHERE id = ?",
                (prev_h, h, r["id"]),
            )
            prev_h = h

    # Migration 14 (V9.1-V9.3) : Backfill bandes Multi-Index Hashing (phash_q0..q3) sur socmint_investigations
    if current_version < 14:
        srows = cursor.execute(
            "SELECT id, avatar_phash FROM socmint_investigations WHERE LENGTH(COALESCE(avatar_phash, '')) = 16 AND COALESCE(phash_q0, '') = ''"
        ).fetchall()
        for sr in srows:
            ph = str(sr["avatar_phash"] or "").lower()
            cursor.execute(
                "UPDATE socmint_investigations SET phash_q0 = ?, phash_q1 = ?, phash_q2 = ?, phash_q3 = ? WHERE id = ?",
                (ph[0:4], ph[4:8], ph[8:12], ph[12:16], sr["id"]),
            )

    # Migration 17 (V9.5) : Création table ai_module_cache + index pour les 5 modules IA à la demande
    if current_version < 17:
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS ai_module_cache (
                cache_key TEXT PRIMARY KEY,
                module_name TEXT NOT NULL,
                window_hours INTEGER NULL,
                article_id INTEGER NULL REFERENCES articles(id) ON DELETE CASCADE,
                cluster_key TEXT NULL,
                provider TEXT NOT NULL DEFAULT '',
                model TEXT NOT NULL DEFAULT '',
                payload_json TEXT NOT NULL,
                source_article_ids_json TEXT NOT NULL DEFAULT '[]',
                created_at TEXT NOT NULL,
                expires_at TEXT NOT NULL
            );
        """)
        cursor.execute("CREATE INDEX IF NOT EXISTS idx_ai_module_cache_mod_exp ON ai_module_cache(module_name, expires_at);")
        cursor.execute("CREATE INDEX IF NOT EXISTS idx_ai_module_cache_art ON ai_module_cache(article_id);")

    # Migration 18 (V9.5 Mode Jarvis) : Création des 5 tables Jarvis + index + seed config
    if current_version < 18:
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS jarvis_concordances (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                concordance_key TEXT NOT NULL UNIQUE,
                zone_id TEXT NOT NULL,
                zone_label TEXT NOT NULL,
                threat_type TEXT NOT NULL,
                severity TEXT NOT NULL,
                threat_score INTEGER NOT NULL,
                title TEXT NOT NULL,
                summary_deterministic TEXT NOT NULL,
                ai_analysis_json TEXT DEFAULT '',
                source_refs_json TEXT NOT NULL DEFAULT '[]',
                flux_types_json TEXT NOT NULL DEFAULT '[]',
                entities_json TEXT NOT NULL DEFAULT '[]',
                geo_points_json TEXT NOT NULL DEFAULT '[]',
                state_hash TEXT NOT NULL,
                llm_analyzed INTEGER DEFAULT 0,
                llm_state_hash TEXT DEFAULT '',
                status TEXT NOT NULL DEFAULT 'active',
                first_seen_at TEXT NOT NULL,
                last_seen_at TEXT NOT NULL,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                expires_at TEXT NOT NULL
            );
        """)
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS jarvis_briefings (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                briefing_key TEXT NOT NULL UNIQUE,
                slot TEXT NOT NULL,
                briefing_date_eat TEXT NOT NULL,
                window_hours INTEGER NOT NULL,
                state_hash TEXT NOT NULL,
                llm_used INTEGER DEFAULT 0,
                provider TEXT DEFAULT '',
                model TEXT DEFAULT '',
                payload_json TEXT NOT NULL,
                source_refs_json TEXT NOT NULL DEFAULT '[]',
                created_at TEXT NOT NULL,
                expires_at TEXT NOT NULL
            );
        """)
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS jarvis_query_cache (
                query_hash TEXT PRIMARY KEY,
                question_norm TEXT NOT NULL,
                zone_filter TEXT DEFAULT '',
                state_hash TEXT NOT NULL,
                llm_used INTEGER DEFAULT 0,
                payload_json TEXT NOT NULL,
                source_refs_json TEXT NOT NULL DEFAULT '[]',
                created_at TEXT NOT NULL,
                expires_at TEXT NOT NULL
            );
        """)
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS jarvis_llm_ledger (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                call_type TEXT NOT NULL,
                cache_key TEXT DEFAULT '',
                provider TEXT NOT NULL,
                model TEXT DEFAULT '',
                input_tokens INTEGER DEFAULT 0,
                output_tokens INTEGER DEFAULT 0,
                est_cost_usd REAL DEFAULT 0.0,
                is_auto INTEGER DEFAULT 0,
                status TEXT NOT NULL,
                created_at TEXT NOT NULL,
                expires_at TEXT NOT NULL
            );
        """)
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS jarvis_budget_rollups (
                period_month TEXT NOT NULL,
                period_date TEXT NOT NULL,
                purged_calls INTEGER DEFAULT 0,
                purged_auto_calls INTEGER DEFAULT 0,
                purged_input_tokens INTEGER DEFAULT 0,
                purged_output_tokens INTEGER DEFAULT 0,
                purged_cost_usd REAL DEFAULT 0.0,
                updated_at TEXT NOT NULL,
                PRIMARY KEY (period_month, period_date)
            );
        """)
        cursor.execute("CREATE INDEX IF NOT EXISTS idx_jarvis_concordances_zone_score ON jarvis_concordances(zone_id, threat_score DESC);")
        cursor.execute("CREATE INDEX IF NOT EXISTS idx_jarvis_concordances_last_seen ON jarvis_concordances(last_seen_at);")
        cursor.execute("CREATE INDEX IF NOT EXISTS idx_jarvis_concordances_expires ON jarvis_concordances(expires_at);")
        cursor.execute("CREATE INDEX IF NOT EXISTS idx_jarvis_concordances_status ON jarvis_concordances(status);")
        cursor.execute("CREATE INDEX IF NOT EXISTS idx_jarvis_briefings_date_slot ON jarvis_briefings(briefing_date_eat, slot);")
        cursor.execute("CREATE INDEX IF NOT EXISTS idx_jarvis_ledger_created ON jarvis_llm_ledger(created_at);")

    cursor.execute(f"PRAGMA user_version = {SCHEMA_VERSION};")


def _seed_defaults(cursor: sqlite3.Cursor) -> None:
    """Amorce les dossiers, mots-clés, tags, entités, vues sauvegardées, sources OSINT et règles SDAT."""
    cursor.execute("""
        INSERT OR IGNORE INTO bulletin_drafts (id, edition, period_filter, density_mode, chief_note)
        VALUES (1, 'Mi-Journée', 'all', 'complet', '')
    """)

    for fld in DEFAULT_FOLDERS:
        cursor.execute(
            "INSERT OR IGNORE INTO folders (name, icon, position) VALUES (?, ?, ?)",
            (fld["name"], fld["icon"], fld["position"]),
        )

    for kw in DEFAULT_KEYWORDS:
        cursor.execute(
            "INSERT OR IGNORE INTO keywords (term, category, color, language, is_active) VALUES (?, ?, ?, ?, 1)",
            (kw["term"], kw["category"], kw["color"], kw["language"]),
        )

    # Liaison Unicode-safe des mots-clés aux théâtres
    folder_map = {r["name"]: r["id"] for r in cursor.execute("SELECT id, name FROM folders").fetchall()}
    for kr in cursor.execute("SELECT id, term, folder_id FROM keywords WHERE folder_id IS NULL").fetchall():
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
        elif any(w in t_cf for w in ("yémen", "yemen", "houthi", "mer rouge")):
            target_fid = folder_map.get("Yémen & Mer Rouge")
        elif any(w in t_cf for w in ("shabaab", "terrorisme", "terrorism")):
            target_fid = folder_map.get("Terrorisme & Menaces")
        elif "corne" in t_cf or "horn" in t_cf:
            target_fid = folder_map.get("Corne de l'Afrique (Régional)")
        if target_fid:
            cursor.execute("UPDATE keywords SET folder_id = ? WHERE id = ?", (target_fid, kr["id"]))

    # Tags par défaut (avant saved_views et rules pour résoudre les IDs dynamiquement)
    for tg in DEFAULT_TAGS:
        cursor.execute("INSERT OR IGNORE INTO tags (name, color) VALUES (?, ?)", (tg["name"], tg["color"]))

    tag_map = {r["name"]: r["id"] for r in cursor.execute("SELECT id, name FROM tags").fetchall()}
    prio_id = tag_map.get("Prioritaire", 1)
    sec_id = tag_map.get("Sécurité & Défense") or tag_map.get("Sécurité Maritime") or prio_id
    diplo_id = tag_map.get("Diplomatie & IGAD", prio_id)

    # Entités & alias stratégiques
    for ea in DEFAULT_ENTITY_ALIASES:
        cursor.execute(
            """
            INSERT OR IGNORE INTO entity_aliases (canonical_name, alias, category, color, entity_role)
            VALUES (?, ?, ?, ?, ?)
            """,
            (ea["canonical_name"], ea["alias"], ea["category"], ea["color"], ea.get("entity_role", "")),
        )

    # Sources OSINT & Érythrée initiales
    osint_seed_sources = [
        ("Shabait (Eritrea Ministry of Information)", "https://shabait.com/feed/", "https://shabait.com/", "Presse Régionale", "#06b6d4", "officiel", "Érythrée"),
        ("Awate (Eritrean News & Analysis)", "https://awate.com/feed/", "https://awate.com/", "Presse Régionale", "#0891b2", "presse_indep", "Érythrée"),
        ("Telegram OSINT — Tikvah Ethiopia", "https://t.me/s/TikvahEthiopia", "https://t.me/s/TikvahEthiopia", "Presse Régionale", "#f59e0b", "osint_terrain", "Éthiopie"),
        ("Telegram OSINT — AnsarAllah Media Center (Yémen)", "https://t.me/s/AnsarAllahMC", "https://t.me/s/AnsarAllahMC", "Sécurité & Menaces", "#dc2626", "osint_terrain", "Yémen & Mer Rouge"),
        ("Telegram OSINT — Militant Wire", "https://t.me/s/MilitantWire", "https://t.me/s/MilitantWire", "Sécurité & Menaces", "#dc2626", "osint_terrain", "Terrorisme & Menaces"),
        ("Telegram OSINT — Garowe Online Live", "https://t.me/s/garoweonline", "https://t.me/s/garoweonline", "Presse Régionale", "#10b981", "osint_terrain", "Somalie & Somaliland"),
        ("Telegram OSINT — Middle East & Red Sea Spectator", "https://t.me/s/Middle_East_Spectator", "https://t.me/s/Middle_East_Spectator", "Sécurité & Menaces", "#ef4444", "osint_terrain", "Yémen & Mer Rouge"),
    ]
    for s_name, s_feed, s_site, s_cat, s_col, s_type, s_folder_name in osint_seed_sources:
        cursor.execute(
            """
            INSERT OR IGNORE INTO sources (name, feed_url, site_url, category, color, source_type, is_active)
            VALUES (?, ?, ?, ?, ?, ?, 1)
            """,
            (s_name, s_feed, s_site, s_cat, s_col, s_type),
        )
        s_row = cursor.execute("SELECT id FROM sources WHERE feed_url = ?", (s_feed,)).fetchone()
        f_id = folder_map.get(s_folder_name)
        if s_row and f_id:
            cursor.execute("INSERT OR IGNORE INTO source_folders (source_id, folder_id) VALUES (?, ?)", (s_row["id"], f_id))

    # Vues opérationnelles sauvegardées si vide
    if cursor.execute("SELECT COUNT(*) FROM saved_views").fetchone()[0] == 0:
        default_views = [
            ("Alertes Critiques Djibouti", "🚨", json.dumps({"tag_id": prio_id, "period": "48h", "unread_only": False}), 1),
            ("Corridor Mer Rouge & Ports", "⚓", json.dumps({"search": "Doraleh OR Bab-el-Mandeb OR Hodeïda OR Aspides OR Houthis OR Berbera", "period": "48h"}), 2),
            ("Terrain OSINT Telegram", "✈️", json.dumps({"engine": "telegram", "period": "48h"}), 3),
            ("Sujets Corroborés (≥2 sources)", "🔗", json.dumps({"corroborated_only": True, "period": "48h"}), 4),
        ]
        cursor.executemany(
            "INSERT INTO saved_views (name, icon, filters_json, position) VALUES (?, ?, ?, ?)",
            default_views,
        )

    # Règles d'automatisation SDAT par défaut (bilingues FR/EN, sans UKMTO)
    if cursor.execute("SELECT COUNT(*) FROM rules").fetchone()[0] == 0:
        default_rules = [
            (
                "🔥 Alerte Souveraineté & Sécurité Djibouti",
                json.dumps({
                    "scope": "headline",
                    "any": [
                        "djibouti", "doraleh", "damerjog", "guelleh", "tadjourah", "obock",
                        "lemonnier", "fad", "forces armées djiboutiennes", "garde-côtes",
                        "police djiboutienne", "gendarmerie djiboutienne",
                    ],
                    "require_any": [
                        "attaque", "attack", "explosion", "arrestation", "arrest", "menace", "threat",
                        "drone", "saisie", "seizure", "frontière", "border", "militaire", "military",
                        "otage", "hostage", "armée", "army", "conflit", "conflict", "incident",
                        "frappe", "strike", "missile", "sécurité", "security", "défense", "defense",
                        "attentat", "bombing", "incursion", "tirs", "shooting", "sabotage", "embuscade", "ambush",
                    ],
                    "none": [
                        "football", "ligue des champions", "premier league", "mercato",
                        "pronostic", "championnat", "fifa", "festival", "musique", "tourisme",
                    ],
                }),
                json.dumps([{"action": "tag", "tag_id": prio_id}]),
            ),
            (
                "🛡️ Alerte Menaces Régionales (Al-Shabaab / Houthis / Bab-el-Mandeb)",
                json.dumps({
                    "scope": "headline",
                    "any": [
                        "al-shabaab", "al-chabab", "al-shabab", "aqpa", "aqap", "houthi", "houthis",
                        "ansar allah", "bab-el-mandeb", "bab el mandeb", "aspides",
                        "missile", "frappe aérienne", "airstrike", "attentat", "suicide bombing", "ied",
                    ],
                    "require_any": [
                        "attaque", "attack", "frappe", "strike", "explosion", "tué", "killed",
                        "attentat", "missile", "drone", "embuscade", "ambush", "combats", "clashes",
                        "revendique", "claims", "raid", "alerte", "alert",
                    ],
                    "none": ["tourisme", "football", "sport", "festival"],
                }),
                json.dumps([{"action": "tag", "tag_id": sec_id}]),
            ),
            (
                "🤝 Veille Diplomatique & Intégration Régionale (IGAD / UA)",
                json.dumps({
                    "scope": "headline",
                    "any": [
                        "igad", "union africaine", "african union", "mahamoud ali youssouf",
                        "aussom", "atmis", "sommet régional", "regional summit", "accord bilatéral",
                        "bilateral agreement", "négociations de paix", "peace talks",
                    ],
                    "none": ["football", "sport"],
                }),
                json.dumps([{"action": "tag", "tag_id": diplo_id}]),
            ),
            (
                "🧹 Filtre Anti-Bruit (Sport & Pronostics Football)",
                json.dumps({
                    "scope": "headline",
                    "any": ["ligue des champions", "premier league", "mercato", "pronostic", "coupe du monde de football"],
                }),
                json.dumps([{"action": "mark_read"}]),
            ),
        ]
        for r_name, r_cond, r_act in default_rules:
            cursor.execute(
                "INSERT INTO rules (name, is_active, conditions_json, actions_json) VALUES (?, 1, ?, ?)",
                (r_name, r_cond, r_act),
            )

    # V7.0 : Inventaire technologique par défaut pour le Radar CVE / CERT-FR (parc Afrique de l'Est / Djibouti)
    default_watch_stack = [
        ("Fortinet / FortiOS", "Fortinet", "Pare-feu & VPN", ["fortinet", "fortios", "fortigate", "fortimanager", "fortianalyzer", "fortiproxy"]),
        ("Cisco / IOS XE / ASA", "Cisco", "Réseau & Sécurité", ["cisco", "ios xe", "cisco asa", "ftd", "anyconnect", "nx-os"]),
        ("MikroTik RouterOS", "MikroTik", "Réseau", ["mikrotik", "routeros", "winbox"]),
        ("Microsoft Windows / Exchange", "Microsoft", "Système & Messagerie", ["windows server", "microsoft exchange", "active directory", "sharepoint", "outlook", "rdp", "mshtml"]),
        ("Linux / OpenSSH / Kernel", "Linux", "Serveurs", ["openssh", "linux kernel", "ubuntu", "debian", "sudo", "systemd"]),
        ("WordPress / CMS Web", "WordPress", "Web Institutionnel", ["wordpress", "joomla", "drupal", "php", "elementor"]),
        ("Hikvision / Dahua / Caméras IP", "Hikvision", "Vidéosurveillance", ["hikvision", "dahua", "axis", "nvr", "ip camera"]),
        ("Ivanti / Palo Alto / VMware", "Multi", "Périmètre & Virtualisation", ["ivanti", "palo alto", "pan-os", "vmware", "esxi", "vcenter", "citrix", "netscaler"]),
        ("Huawei / ZTE Télécom", "Télécom", "Infrastructure Télécom", ["huawei", "zte", "bgp", "5g", "gpon", "olt"]),
        ("Apache / Nginx / Tomcat", "Web", "Serveurs Web", ["apache", "nginx", "tomcat", "openssl", "http server"]),
    ]
    for st_name, vendor, cat, kws in default_watch_stack:
        cursor.execute(
            """
            INSERT OR IGNORE INTO cyber_watch_stack (name, vendor, category, keywords_json, is_active)
            VALUES (?, ?, ?, ?, 1)
            """,
            (st_name, vendor, cat, json.dumps(kws, ensure_ascii=False)),
        )

    # V7.0 : Surveillance passive de marques/entités institutionnelles Djibouti (anti-phishing crt.sh)
    default_brands = [
        ("Djibouti Telecom", "djiboutitelecom", ["djiboutitelecom.dj", "intnet.dj"], "Télécoms"),
        ("Présidence & Gouvernement .dj", "presidence", ["presidence.dj", "gouvernement.dj", "primature.dj"], "Institution"),
        ("Police Nationale / SDAT", "police-djibouti", ["police.dj", "interieur.gouv.dj"], "Sécurité"),
        ("Ports & Doraleh (DPFZA / SGTD)", "doraleh", ["dpfza.gov.dj", "sgtd-terminal.com", "portdedjibouti.com"], "Infrastructures"),
        ("Banques Djibouti (BCI / CAC / Salaam)", "bci-djibouti", ["bcimr.dj", "cacintbank.com", "salaamabank.dj", "eximbank-dj.com"], "Finance"),
        ("Portail e-Visa Djibouti", "evisa-djibouti", ["evisa.gouv.dj"], "Institution"),
        ("Médias Officiels (La Nation / ADI / RTD)", "lanation", ["lanation.dj", "adi.dj", "rtd.dj"], "Média Officiel"),
    ]
    for b_name, kw, doms, cat in default_brands:
        cursor.execute(
            """
            INSERT OR IGNORE INTO cyber_brand_watch (name, keyword, official_domains_json, category, is_active)
            VALUES (?, ?, ?, ?, 1)
            """,
            (b_name, kw, json.dumps(doms, ensure_ascii=False), cat),
        )

    # V9.5 (Mode Jarvis) : Configuration par défaut si absente (sans écraser l'existant)
    cursor.execute(
        """
        INSERT OR IGNORE INTO app_settings (key, value_json, updated_at)
        VALUES ('jarvis_config', ?, ?)
        """,
        (json.dumps(DEFAULT_JARVIS_CONFIG, ensure_ascii=False), utc_now_iso()),
    )


def _repair_outdated_catalog_sources(cursor: sqlite3.Cursor) -> None:
    """
    Répare de façon strictement idempotente les URLs RSS obsolètes (404 ou pages HTML sans RSS)
    détectées sur des sources régionales du catalogue, sans risque de collision UNIQUE.
    """
    repairs = [
        # (old_feed_url, new_feed_url, new_site_url, new_source_type_or_None)
        ("https://cat-int.org/feed/", "https://www.cat-int.org/index.php/feed/", "https://www.cat-int.org/", None),
        ("https://dawan.africa/feed/", "https://www.dawan.africa/rss.xml", "https://www.dawan.africa/", None),
        ("https://garoweonline.com/en/feed", "https://www.garoweonline.com/feed/en", "https://www.garoweonline.com/en", None),
        ("https://garoweonline.com/so/rss/feeds", "https://www.garoweonline.com/feed/so", "https://www.garoweonline.com/so", None),
        ("https://sonna.so/en/feed/", "https://sonna.so/en", "https://sonna.so/en", "web_feed"),
        ("https://sonna.so/so/feed/", "https://sonna.so/so", "https://sonna.so/so", "web_feed"),
        ("https://icct.nl/feed/", "https://icct.nl/", "https://icct.nl/", "web_feed"),
        ("https://ctc.westpoint.edu/feed/", "https://ctc.westpoint.edu/", "https://ctc.westpoint.edu/", "web_feed"),
    ]
    for old_url, new_url, new_site, new_type in repairs:
        if new_type:
            cursor.execute(
                """
                UPDATE sources
                SET feed_url = ?, site_url = ?, source_type = ?,
                    etag = NULL, last_modified = NULL, consecutive_errors = 0, last_error = NULL
                WHERE feed_url = ?
                  AND NOT EXISTS (SELECT 1 FROM sources WHERE feed_url = ?)
                """,
                (new_url, new_site, new_type, old_url, new_url),
            )
        else:
            cursor.execute(
                """
                UPDATE sources
                SET feed_url = ?, site_url = ?,
                    etag = NULL, last_modified = NULL, consecutive_errors = 0, last_error = NULL
                WHERE feed_url = ?
                  AND NOT EXISTS (SELECT 1 FROM sources WHERE feed_url = ?)
                """,
                (new_url, new_site, old_url, new_url),
            )


def init_db() -> None:
    """Initialise SQLite WAL, crée le schéma, applique les migrations versionnées et amorce les données."""
    settings = get_settings()
    settings.ensure_directories()

    with get_db_connection() as conn:
        # WAL et synchronous sont persistants / configurés une seule fois au démarrage
        conn.execute("PRAGMA journal_mode = WAL;")
        conn.execute("PRAGMA synchronous = NORMAL;")
        cursor = conn.cursor()

        _create_base_schema(cursor)
        _ensure_columns_for_legacy_dbs(cursor)
        _ensure_indexes(cursor)
        _setup_fts5(cursor, force_rebuild=False)
        _seed_defaults(cursor)
        _run_versioned_migrations(cursor)
        _repair_outdated_catalog_sources(cursor)
        conn.commit()

    logger.info(f"Base de données OpenVeille V6 prête ({settings.database_path}, schema v{SCHEMA_VERSION}).")


# Pattern Unicode complet pour FTS5 : Latin étendu, chiffres, Arabe, Éthiopien/Amharique, Cyrillique
_FTS_KEEP_RE = re.compile(r"[^\w\u00C0-\u024F\u0600-\u06FF\u0750-\u077F\u08A0-\u08FF\u1200-\u137F\u0400-\u04FF]", re.UNICODE)
_FTS_PHRASE_KEEP_RE = re.compile(r"[^\w\s\u00C0-\u024F\u0600-\u06FF\u0750-\u077F\u08A0-\u08FF\u1200-\u137F\u0400-\u04FF]", re.UNICODE)


def sanitize_fts_query(q: str) -> str:
    """
    Transforme une requête utilisateur en syntaxe SQLite FTS5 sûre (support Unicode FR/EN/AR/AM/SO).
    Empêche toute erreur SQLite FTS5 sur opérateurs en tête (-mot, NOT mot), consécutifs (OR OR)
    ou caractères spéciaux non échappés.
    """
    if not q or not q.strip():
        return ""

    parts = re.findall(r'"[^"]+"|\S+', q.strip())
    positive_tokens: List[str] = []
    # Représentation structurée : ('OP', 'AND'|'OR'|'NOT') ou ('TERM', str)
    raw_items: List[tuple] = []

    for p in parts:
        upper = p.upper()
        if upper in ("AND", "OR", "NOT"):
            raw_items.append(("OP", upper))
        elif p.startswith("-") and len(p) > 1:
            clean = _FTS_KEEP_RE.sub("", p[1:]).strip("_")
            if clean:
                raw_items.append(("OP", "NOT"))
                raw_items.append(("TERM", f"{clean}*"))
        elif p.startswith('"') and p.endswith('"') and len(p) >= 2:
            clean = _FTS_PHRASE_KEEP_RE.sub(" ", p[1:-1])
            clean = re.sub(r"\s+", " ", clean).strip()
            if clean:
                raw_items.append(("TERM", f'"{clean}"'))
                positive_tokens.append(clean)
        else:
            clean = _FTS_KEEP_RE.sub("", p).strip("_")
            if clean:
                raw_items.append(("TERM", f"{clean}*"))
                positive_tokens.append(clean)

    # FTS5 exige au moins un terme positif avant tout NOT (NOT est un opérateur binaire)
    if not raw_items or not positive_tokens:
        return ""

    # Construire une séquence strictement valide : TERM (OP TERM)*
    normalized: List[str] = []
    pending_op: Optional[str] = None

    for kind, val in raw_items:
        if kind == "OP":
            if not normalized:
                # Impossible de commencer une requête FTS5 par AND / OR / NOT -> on ignore l'opérateur de tête
                # et si c'était NOT, on ignore aussi son terme qui suivra via marqueur spécial
                if val == "NOT":
                    pending_op = "DROP_LEADING_NOT"
                continue
            if pending_op == "DROP_LEADING_NOT":
                continue
            # Conserver le dernier opérateur si opérateurs consécutifs (ex: "AND OR" -> "OR", "AND NOT" -> "NOT")
            pending_op = val
        else:
            if pending_op == "DROP_LEADING_NOT":
                pending_op = None
                continue
            if normalized:
                normalized.append(pending_op or "AND")
            normalized.append(val)
            pending_op = None

    return " ".join(normalized)


def get_priority_tag_ids(conn: sqlite3.Connection) -> List[int]:
    """Résout dynamiquement les IDs des tags d'alerte prioritaire (remplace les IDs 1/506 codés en dur)."""
    rows = conn.execute(
        "SELECT id FROM tags WHERE lower(name) IN ('prioritaire', 'sécurité & défense', 'sécurité maritime', 'alerte')"
    ).fetchall()
    return [int(r["id"]) for r in rows]


def purge_old_articles(hours: Optional[int] = None, qualified_days: Optional[int] = None) -> int:
    """
    Rétention intelligente SDAT (cycle strict 48h pour 2 revues quotidiennes Mi-Journée / Soirée) :
    1. Protégé indéfiniment : is_bookmarked = 1 (Revue), attaché à un Dossier d'enquête, ou Preuve scellée.
    2. Qualifié manuellement par l'analyste (note analyste, cote OTAN, ou sanctuarisé) : conservé `qualified_days` jours.
    3. Flux brut non qualifié (y compris les tags automatiques #Prioritaire / #Sécurité & Défense) : purgé après `hours` heures (48h).
    Supprime aussi les fichiers média locaux devenus orphelins sur disque.
    """
    settings = get_settings()
    raw_hours = hours if hours is not None else settings.retention_raw_hours
    q_days = qualified_days if qualified_days is not None else settings.retention_qualified_days

    raw_cutoff = utc_offset_iso(hours=raw_hours)
    qualified_cutoff = utc_offset_iso(days=q_days)

    orphan_files: List[str] = []
    with get_db_connection() as conn:
        cursor = conn.cursor()

        # Identifier les articles à supprimer et leurs éventuels médias locaux avant suppression
        # Protection absolue : is_bookmarked = 1 OU lié à un Dossier d'enquête (case_articles) OU preuve scellée (evidence_seals)
        select_sql = """
            SELECT id, local_image_path FROM articles
            WHERE is_bookmarked = 0
              AND NOT EXISTS (
                SELECT 1 FROM case_articles ca WHERE ca.article_id = articles.id
              )
              AND NOT EXISTS (
                SELECT 1 FROM evidence_seals es WHERE es.article_id = articles.id
              )
              AND (
                (
                  (
                    (analyst_note IS NOT NULL AND trim(analyst_note) != '')
                    OR (reliability_score IS NOT NULL AND trim(reliability_score) != '')
                    OR is_sanctuarized = 1
                  )
                  AND (
                    (published_at != '' AND published_at < ?)
                    OR ((published_at IS NULL OR published_at = '') AND created_at < ?)
                  )
                )
                OR
                (
                  (analyst_note IS NULL OR trim(analyst_note) = '')
                  AND (reliability_score IS NULL OR trim(reliability_score) = '')
                  AND (is_sanctuarized IS NULL OR is_sanctuarized = 0)
                  AND (
                    (published_at != '' AND published_at < ?)
                    OR ((published_at IS NULL OR published_at = '') AND created_at < ?)
                  )
                )
              )
        """
        to_delete = cursor.execute(
            select_sql, (qualified_cutoff, qualified_cutoff, raw_cutoff, raw_cutoff)
        ).fetchall()

        deleted_count = 0
        if to_delete:
            del_ids = [r["id"] for r in to_delete]
            for r in to_delete:
                if r["local_image_path"]:
                    filename = os.path.basename(r["local_image_path"])
                    orphan_files.append(os.path.join(settings.media_dir, filename))

            # Enregistrer le delta anti-purge DANS la même transaction SQLite juste avant DELETE
            from app.services.activity_rollup import record_purged_articles_metrics

            record_purged_articles_metrics(conn, del_ids)

            # Suppression par paquets de 500 (respect limite SQLITE_MAX_VARIABLE_NUMBER)
            for i in range(0, len(del_ids), 500):
                batch = del_ids[i : i + 500]
                placeholders = ",".join("?" for _ in batch)
                cursor.execute(f"DELETE FROM articles WHERE id IN ({placeholders})", batch)
                deleted_count += cursor.rowcount

            # Entretien glissant des tables auxiliaires V6.2–V6.4
            cursor.execute("DELETE FROM source_health_events WHERE created_at < ?", (utc_offset_iso(days=14),))
            cursor.execute("DELETE FROM translation_cache WHERE created_at < ?", (utc_offset_iso(days=30),))
            cursor.execute("DELETE FROM media_fingerprints WHERE created_at < ?", (utc_offset_iso(days=180),))

        # Nettoyage inconditionnel du cache IA 48h et des entrées r3_compare orphelines (même si to_delete est vide)
        now_iso = utc_now_iso()
        cursor.execute(
            "DELETE FROM ai_module_cache WHERE expires_at < ? OR created_at < ?",
            (now_iso, raw_cutoff),
        )
        cursor.execute(
            """
            DELETE FROM ai_module_cache
            WHERE module_name = 'r3_compare'
              AND cluster_key IS NOT NULL
              AND cluster_key NOT IN (SELECT cluster_key FROM event_clusters)
            """
        )

        # Nettoyage inconditionnel Jarvis 48h + consolidation numérique budget dans jarvis_budget_rollups
        cursor.execute(
            """
            INSERT INTO jarvis_budget_rollups (
                period_month, period_date, purged_calls, purged_auto_calls,
                purged_input_tokens, purged_output_tokens, purged_cost_usd, updated_at
            )
            SELECT
                substr(created_at, 1, 7) AS period_month,
                substr(created_at, 1, 10) AS period_date,
                COUNT(*) AS purged_calls,
                COALESCE(SUM(CASE WHEN is_auto = 1 THEN 1 ELSE 0 END), 0) AS purged_auto_calls,
                COALESCE(SUM(COALESCE(input_tokens, 0)), 0) AS purged_input_tokens,
                COALESCE(SUM(COALESCE(output_tokens, 0)), 0) AS purged_output_tokens,
                COALESCE(SUM(COALESCE(est_cost_usd, 0.0)), 0.0) AS purged_cost_usd,
                ?
            FROM jarvis_llm_ledger
            WHERE (expires_at < ? OR created_at < ?)
              AND length(created_at) >= 10
            GROUP BY substr(created_at, 1, 7), substr(created_at, 1, 10)
            ON CONFLICT(period_month, period_date) DO UPDATE SET
                purged_calls = jarvis_budget_rollups.purged_calls + excluded.purged_calls,
                purged_auto_calls = jarvis_budget_rollups.purged_auto_calls + excluded.purged_auto_calls,
                purged_input_tokens = jarvis_budget_rollups.purged_input_tokens + excluded.purged_input_tokens,
                purged_output_tokens = jarvis_budget_rollups.purged_output_tokens + excluded.purged_output_tokens,
                purged_cost_usd = jarvis_budget_rollups.purged_cost_usd + excluded.purged_cost_usd,
                updated_at = excluded.updated_at
            """,
            (now_iso, now_iso, raw_cutoff),
        )
        cursor.execute(
            "DELETE FROM jarvis_llm_ledger WHERE expires_at < ? OR created_at < ?",
            (now_iso, raw_cutoff),
        )
        cursor.execute(
            "DELETE FROM jarvis_concordances WHERE expires_at < ? OR last_seen_at < ?",
            (now_iso, raw_cutoff),
        )
        cursor.execute(
            "DELETE FROM jarvis_briefings WHERE expires_at < ? OR created_at < ?",
            (now_iso, raw_cutoff),
        )
        cursor.execute(
            "DELETE FROM jarvis_query_cache WHERE expires_at < ? OR created_at < ?",
            (now_iso, raw_cutoff),
        )
        rollup_cutoff_date = utc_offset_iso(days=90)[:10]
        cursor.execute(
            "DELETE FROM jarvis_budget_rollups WHERE period_date < ?",
            (rollup_cutoff_date,),
        )
        conn.commit()

    # Nettoyage disque hors transaction SQLite
    removed_media = 0
    for fpath in orphan_files:
        try:
            if os.path.isfile(fpath):
                os.remove(fpath)
                removed_media += 1
        except OSError as exc:
            logger.debug(f"Impossible de supprimer le média orphelin {fpath}: {exc}")

    if deleted_count > 0:
        logger.info(
            f"Purge rétention exécutée : {deleted_count} article(s) supprimé(s), "
            f"{removed_media} média(s) local(aux) nettoyé(s) (brut > {raw_hours}h, qualifiés > {q_days}j)."
        )
    return deleted_count


def backup_database(force: bool = False) -> str:
    """Sauvegarde SQLite atomique à chaud dans BACKUP_DIR avec rotation sur 7 jours."""
    settings = get_settings()
    backup_dir = settings.backup_dir
    os.makedirs(backup_dir, exist_ok=True)

    now_utc = datetime.now(timezone.utc)
    if not force:
        try:
            existing = [
                os.path.join(backup_dir, f)
                for f in os.listdir(backup_dir)
                if f.startswith("veille_") and f.endswith(".db")
            ]
            if existing:
                latest = max(existing, key=os.path.getmtime)
                latest_age_secs = now_utc.timestamp() - os.path.getmtime(latest)
                if latest_age_secs < 3600:
                    logger.info(
                        f"Sauvegarde ignorée : copie récente déjà présente ({os.path.basename(latest)})."
                    )
                    return latest
        except Exception as exc:
            logger.debug(f"Vérification backup récent ignorée : {exc}")

    timestamp_str = now_utc.strftime("%Y%m%d_%H%M%S")
    backup_file_path = os.path.join(backup_dir, f"veille_{timestamp_str}.db")

    with get_db_connection() as source_conn:
        dest_conn = sqlite3.connect(backup_file_path)
        try:
            with dest_conn:
                source_conn.backup(dest_conn, pages=100)
        finally:
            dest_conn.close()

    logger.info(f"Sauvegarde SQLite réussie : {backup_file_path}")

    # Rotation sur 7 jours
    try:
        now_ts = now_utc.timestamp()
        for f in os.listdir(backup_dir):
            if f.startswith("veille_") and f.endswith(".db"):
                f_path = os.path.join(backup_dir, f)
                if os.path.isfile(f_path) and (now_ts - os.path.getmtime(f_path)) / 86400 > 7:
                    os.remove(f_path)
    except Exception as exc:
        logger.warning(f"Erreur mineure rotation sauvegardes : {exc}")

    return backup_file_path


def vacuum_database() -> bool:
    """Exécute VACUUM SQLite en mode autocommit avec fermeture garantie."""
    settings = get_settings()
    conn = None
    try:
        conn = sqlite3.connect(settings.database_path, timeout=120.0, isolation_level=None)
        conn.execute("VACUUM;")
        logger.info("Maintenance SQLite VACUUM exécutée avec succès.")
        return True
    except Exception as exc:
        logger.error(f"Erreur lors du VACUUM SQLite: {exc}")
        return False
    finally:
        if conn is not None:
            conn.close()


# -------------------------------------------------------------
# VUES SAUVEGARDÉES
# -------------------------------------------------------------

def get_saved_views() -> List[Dict[str, Any]]:
    with get_db_connection() as conn:
        rows = conn.execute("""
            SELECT id, name, icon, filters_json, position, created_at
            FROM saved_views
            ORDER BY position ASC, id ASC
        """).fetchall()
        return [dict(r) for r in rows]


def create_saved_view(name: str, icon: str = "🔖", filters_json: str = "{}", position: int = 0) -> Dict[str, Any]:
    with get_db_connection() as conn:
        cursor = conn.cursor()
        cursor.execute(
            "INSERT INTO saved_views (name, icon, filters_json, position) VALUES (?, ?, ?, ?)",
            (name.strip(), icon or "🔖", filters_json, position),
        )
        new_id = cursor.lastrowid
        conn.commit()
        return {
            "id": new_id,
            "name": name.strip(),
            "icon": icon or "🔖",
            "filters_json": filters_json,
            "position": position,
        }


def update_saved_view(
    view_id: int,
    name: Optional[str] = None,
    icon: Optional[str] = None,
    filters_json: Optional[str] = None,
    position: Optional[int] = None,
) -> bool:
    updates = []
    params: List[Any] = []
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
    with get_db_connection() as conn:
        cursor = conn.cursor()
        cursor.execute("DELETE FROM saved_views WHERE id = ?", (view_id,))
        conn.commit()
        return cursor.rowcount > 0


# -------------------------------------------------------------
# ENTITÉS ET ALIAS STRATÉGIQUES
# -------------------------------------------------------------

def get_entity_aliases() -> List[Dict[str, Any]]:
    with get_db_connection() as conn:
        rows = conn.execute("""
            SELECT id, canonical_name, alias, category, color, entity_role, description, created_at
            FROM entity_aliases
            ORDER BY category ASC, canonical_name ASC, alias ASC
        """).fetchall()
        return [dict(r) for r in rows]


def add_entity_alias(
    canonical_name: str,
    alias: str,
    category: str = "Faction",
    color: str = "#ef4444",
    entity_role: str = "",
    description: str = "",
) -> Dict[str, Any]:
    """Ajoute ou met à jour un alias stratégique via ON CONFLICT DO UPDATE (préserve ID et created_at)."""
    clean_canon = canonical_name.strip()
    clean_alias = alias.strip()
    clean_cat = category.strip() or "Faction"
    clean_col = sanitize_hex_color(color, "#ef4444")

    with get_db_connection() as conn:
        cursor = conn.cursor()
        cursor.execute(
            """
            INSERT INTO entity_aliases (canonical_name, alias, category, color, entity_role, description)
            VALUES (?, ?, ?, ?, ?, ?)
            ON CONFLICT(alias) DO UPDATE SET
                canonical_name = excluded.canonical_name,
                category = excluded.category,
                color = excluded.color,
                entity_role = CASE WHEN excluded.entity_role != '' THEN excluded.entity_role ELSE entity_aliases.entity_role END,
                description = CASE WHEN excluded.description != '' THEN excluded.description ELSE entity_aliases.description END
            """,
            (clean_canon, clean_alias, clean_cat, clean_col, entity_role.strip(), description.strip()),
        )
        row = conn.execute(
            "SELECT id, canonical_name, alias, category, color, entity_role, description FROM entity_aliases WHERE alias = ?",
            (clean_alias,),
        ).fetchone()
        conn.commit()
        return dict(row)


def delete_entity_alias(alias_id: int) -> bool:
    with get_db_connection() as conn:
        cursor = conn.cursor()
        cursor.execute("DELETE FROM entity_aliases WHERE id = ?", (alias_id,))
        conn.commit()
        return cursor.rowcount > 0


# -------------------------------------------------------------
# REVUE DE PRESSE SDAT : BROUILLON & ARCHIVAGE
# -------------------------------------------------------------

def save_bulletin_draft(
    edition: str = "Matinée",
    period_filter: str = "all",
    density_mode: str = "complet",
    chief_note: str = "",
) -> Dict[str, Any]:
    now_iso = utc_now_iso()
    with get_db_connection() as conn:
        conn.execute(
            """
            INSERT INTO bulletin_drafts (id, edition, period_filter, density_mode, chief_note, updated_at)
            VALUES (1, ?, ?, ?, ?, ?)
            ON CONFLICT(id) DO UPDATE SET
                edition = excluded.edition,
                period_filter = excluded.period_filter,
                density_mode = excluded.density_mode,
                chief_note = excluded.chief_note,
                updated_at = excluded.updated_at;
            """,
            (edition, period_filter, density_mode, chief_note, now_iso),
        )
        conn.commit()
        return {
            "id": 1,
            "edition": edition,
            "period_filter": period_filter,
            "density_mode": density_mode,
            "chief_note": chief_note,
            "updated_at": now_iso,
        }


def get_bulletin_draft() -> Dict[str, Any]:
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
            "edition": "Matinée",
            "period_filter": "all",
            "density_mode": "complet",
            "chief_note": "",
            "updated_at": None,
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
    docx_path: str = "",
) -> Dict[str, Any]:
    with get_db_connection() as conn:
        cursor = conn.cursor()
        cursor.execute(
            """
            INSERT INTO bulletin_editions (
                ref_code, edition, edition_date, period_filter, density_mode,
                chief_note, articles_count, snapshot_json, docx_path, created_at
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                ref_code,
                edition,
                edition_date,
                period_filter,
                density_mode,
                chief_note,
                articles_count,
                snapshot_json,
                docx_path,
                utc_now_iso(),
            ),
        )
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
            "docx_path": docx_path,
        }


def get_archived_bulletins(limit: int = 50) -> List[Dict[str, Any]]:
    with get_db_connection() as conn:
        rows = conn.execute(
            """
            SELECT id, ref_code, edition, edition_date, period_filter, density_mode,
                   chief_note, articles_count, docx_path, created_at
            FROM bulletin_editions
            ORDER BY id DESC
            LIMIT ?
            """,
            (limit,),
        ).fetchall()
        return [dict(r) for r in rows]


def get_archived_bulletin_by_id(edition_id: int) -> Optional[Dict[str, Any]]:
    with get_db_connection() as conn:
        row = conn.execute(
            """
            SELECT id, ref_code, edition, edition_date, period_filter, density_mode,
                   chief_note, articles_count, snapshot_json, docx_path, created_at
            FROM bulletin_editions
            WHERE id = ?
            """,
            (edition_id,),
        ).fetchone()
        return dict(row) if row else None


def delete_archived_bulletin(edition_id: int) -> bool:
    archive = get_archived_bulletin_by_id(edition_id)
    if not archive:
        return False

    docx_path = archive.get("docx_path")
    if docx_path and os.path.isfile(docx_path):
        try:
            os.remove(docx_path)
        except OSError as exc:
            logger.warning(f"Impossible de supprimer le fichier docx archivé {docx_path}: {exc}")

    with get_db_connection() as conn:
        cursor = conn.cursor()
        cursor.execute("DELETE FROM bulletin_editions WHERE id = ?", (edition_id,))
        conn.commit()
        return cursor.rowcount > 0


# -------------------------------------------------------------
# PARAMÈTRES APPLICATIFS PERSISTÉS (IA HYBRIDE, DIGEST, ETC.)
# -------------------------------------------------------------

def get_app_setting(key: str, default: Any = None) -> Any:
    with get_db_connection() as conn:
        row = conn.execute("SELECT value_json FROM app_settings WHERE key = ?", (key,)).fetchone()
        if not row:
            return default
        try:
            return json.loads(row["value_json"])
        except Exception:
            return default


def set_app_setting(key: str, value: Any) -> None:
    payload = json.dumps(value, ensure_ascii=False)
    now_iso = utc_now_iso()
    with get_db_connection() as conn:
        conn.execute(
            """
            INSERT INTO app_settings (key, value_json, updated_at)
            VALUES (?, ?, ?)
            ON CONFLICT(key) DO UPDATE SET value_json = excluded.value_json, updated_at = excluded.updated_at
            """,
            (key, payload, now_iso),
        )
        conn.commit()


# -------------------------------------------------------------
# JOURNAL D'AUDIT & TRAÇABILITÉ SDAT (V6.1 -> V7 CHAÎNÉ SHA-256)
# -------------------------------------------------------------

def _compute_audit_entry_hash(
    prev_hash: str,
    actor: str,
    role: str,
    action: str,
    target_type: str,
    target_id: str,
    detail: str,
    created_at: str,
) -> str:
    payload = f"{prev_hash}|{actor}|{role}|{action}|{target_type}|{target_id}|{detail}|{created_at}"
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def record_audit_event(
    actor: str,
    role: str,
    action: str,
    target_type: str,
    target_id: Any,
    detail: str = "",
) -> None:
    clean_actor = (actor or "Analyste SDAT").strip()[:80]
    clean_role = role if role in ("analyst", "chief", "system") else "analyst"
    clean_action = action[:60]
    clean_ttype = target_type[:40]
    clean_tid = str(target_id)[:60]
    clean_detail = (detail or "")[:400]
    created_at = utc_now_iso()

    with _AUDIT_LOG_LOCK:
        with get_db_connection() as conn:
            conn.isolation_level = None
            conn.execute("BEGIN IMMEDIATE")
            try:
                last_row = conn.execute("SELECT entry_hash FROM audit_log ORDER BY id DESC LIMIT 1").fetchone()
                prev_hash = (last_row["entry_hash"] or "GENESIS") if last_row else "GENESIS"
                entry_hash = _compute_audit_entry_hash(
                    prev_hash, clean_actor, clean_role, clean_action, clean_ttype, clean_tid, clean_detail, created_at
                )
                conn.execute(
                    """
                    INSERT INTO audit_log (actor, role, action, target_type, target_id, detail, created_at, prev_hash, entry_hash)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (clean_actor, clean_role, clean_action, clean_ttype, clean_tid, clean_detail, created_at, prev_hash, entry_hash),
                )
                conn.execute("COMMIT")
            except Exception:
                conn.execute("ROLLBACK")
                raise


def verify_audit_chain_sync() -> Dict[str, Any]:
    """Vérifie l'intégrité cryptographique SHA-256 de l'ensemble du journal d'audit SDAT."""
    with get_db_connection() as conn:
        rows = conn.execute(
            """
            SELECT id, actor, role, action, target_type, target_id, detail, created_at,
                   COALESCE(prev_hash, '') AS prev_hash, COALESCE(entry_hash, '') AS entry_hash
            FROM audit_log
            ORDER BY id ASC
            """
        ).fetchall()

    expected_prev = "GENESIS"
    verified = 0
    for r in rows:
        expected_hash = _compute_audit_entry_hash(
            expected_prev,
            r["actor"] or "",
            r["role"] or "",
            r["action"] or "",
            r["target_type"] or "",
            r["target_id"] or "",
            r["detail"] or "",
            r["created_at"] or "",
        )
        if r["prev_hash"] != expected_prev or r["entry_hash"] != expected_hash:
            return {
                "valid": False,
                "total_entries": len(rows),
                "verified_entries": verified,
                "broken_at_id": int(r["id"]),
                "head_hash": expected_prev,
            }
        expected_prev = expected_hash
        verified += 1

    return {
        "valid": True,
        "total_entries": len(rows),
        "verified_entries": verified,
        "broken_at_id": None,
        "head_hash": expected_prev,
    }


def get_recent_audit_logs(limit: int = 100) -> List[Dict[str, Any]]:
    with get_db_connection() as conn:
        rows = conn.execute(
            """
            SELECT id, actor, role, action, target_type, target_id, detail, created_at,
                   COALESCE(entry_hash, '') AS entry_hash
            FROM audit_log
            ORDER BY id DESC
            LIMIT ?
            """,
            (max(1, min(limit, 500)),),
        ).fetchall()
    return [dict(r) for r in rows]
