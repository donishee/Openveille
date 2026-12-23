"""Tests base de données SQLite V6 : migrations PRAGMA user_version, FTS5 Unicode/BM25, fermeture connexions & purge médias."""

import os
import sqlite3

import pytest

from app.core.config import get_settings
from app.database import (
    SCHEMA_VERSION,
    get_db_connection,
    init_db,
    purge_old_articles,
    sanitize_fts_query,
    utc_now_iso,
    utc_offset_iso,
)


def test_connection_closes_automatically_on_context_exit(isolated_env):
    with get_db_connection() as conn:
        assert conn.execute("SELECT 1").fetchone()[0] == 1

    # Après sortie du bloc `with`, la connexion doit être réellement fermée
    try:
        conn.execute("SELECT 1")
        assert False, "La connexion SQLite aurait dû être fermée !"
    except sqlite3.ProgrammingError as exc:
        assert "closed" in str(exc).lower()


def test_fts5_sanitize_unicode_and_boolean_safety():
    # Support Arabe et Amharique
    assert "جيبوتي*" in sanitize_fts_query("جيبوتي")
    assert "ጅቡቲ*" in sanitize_fts_query("ጅቡቲ")
    # Opérateur NOT / -mot en tête ne doit JAMAIS produire une requête FTS5 illégale
    assert sanitize_fts_query("-paris") == ""
    assert sanitize_fts_query("NOT paris") == ""
    assert sanitize_fts_query("-paris Djibouti") == "Djibouti*"
    # Opérateurs consécutifs propres
    assert sanitize_fts_query("Djibouti OR OR Somalie") == "Djibouti* OR Somalie*"
    assert sanitize_fts_query('Djibouti "port de doraleh" -football') == 'Djibouti* AND "port de doraleh" NOT football*'


def test_fts5_arabic_search_and_bm25_and_no_crash_on_leading_not(client):
    now_iso = utc_now_iso()
    with get_db_connection() as conn:
        conn.execute(
            """
            INSERT INTO articles (guid_hash, title, url, source_name, published_at, summary, content_clean)
            VALUES ('h1', 'جيبوتي توقع اتفاقية ميناء دوراليه', 'https://example.com/1', 'AlJazeera', ?, 'ميناء جيبوتي', 'تفاصيل اتفاقية ميناء جيبوتي'),
                   ('h2', 'Port de Doraleh à Djibouti : record de trafic', 'https://example.com/2', 'La Nation', ?, 'Trafic portuaire', 'Le port de Doraleh à Djibouti enregistre une hausse.')
            """,
            (now_iso, now_iso),
        )
        conn.commit()

    # Recherche Arabe via FTS5
    r_ar = client.get("/api/articles", params={"search": "جيبوتي", "period": "all"})
    assert r_ar.status_code == 200
    assert r_ar.json()["total"] == 1

    # Recherche avec -mot en tête -> ne doit jamais renvoyer 500
    r_not = client.get("/api/articles", params={"search": "-football", "period": "all"})
    assert r_not.status_code == 200

    # Recherche BM25 standard
    r_fr = client.get("/api/articles", params={"search": "Doraleh Djibouti", "period": "all"})
    assert r_fr.status_code == 200
    assert r_fr.json()["total"] == 1


def test_migration_normalizes_legacy_nato_scores_and_removes_ukmto(isolated_env):
    with get_db_connection() as conn:
        # Simuler une ancienne base V5 (user_version = 0) avec cotation longue
        conn.execute("PRAGMA user_version = 0;")
        conn.execute(
            """
            INSERT INTO articles (guid_hash, title, url, source_name, published_at, reliability_score)
            VALUES ('legacy1', 'Dépêche V4 test OTAN', 'https://example.com/l1', 'RFI', '2026-10-01 12:00:00', 'A1 - Confirmé')
            """
        )
        conn.commit()

    init_db()

    with get_db_connection() as conn:
        ver = conn.execute("PRAGMA user_version;").fetchone()[0]
        assert ver == SCHEMA_VERSION
        row = conn.execute("SELECT reliability_score, published_at FROM articles WHERE guid_hash = 'legacy1'").fetchone()
        assert row["reliability_score"] == "A1"
        assert row["published_at"] == "2026-10-01T12:00:00+00:00"
        # Vérifier que UKMTO n'est plus dans les alias par défaut
        ukmto = conn.execute("SELECT 1 FROM entity_aliases WHERE upper(alias) = 'UKMTO'").fetchone()
        assert ukmto is None


def test_purge_deletes_expired_articles_and_orphan_media_while_protecting_starred(isolated_env):
    media_dir = get_settings().media_dir
    os.makedirs(media_dir, exist_ok=True)
    old_15d = utc_offset_iso(days=15)

    with get_db_connection() as conn:
        cur = conn.cursor()
        cur.execute(
            """
            INSERT INTO articles (guid_hash, title, url, source_name, published_at, is_bookmarked, is_sanctuarized, local_image_path)
            VALUES ('old_exp', 'Ancien article expiré', 'https://example.com/exp', 'Test', ?, 0, 1, '/media/old_exp.jpg')
            """,
            (old_15d,),
        )
        cur.execute(
            """
            INSERT INTO articles (guid_hash, title, url, source_name, published_at, is_bookmarked, is_sanctuarized, local_image_path)
            VALUES ('old_star', 'Article étoilé protégé', 'https://example.com/star', 'Test', ?, 1, 1, '/media/old_star.jpg')
            """,
            (old_15d,),
        )
        conn.commit()

    exp_file = os.path.join(media_dir, "old_exp.jpg")
    star_file = os.path.join(media_dir, "old_star.jpg")
    open(exp_file, "wb").write(b"fakejpeg123")
    open(star_file, "wb").write(b"fakejpeg456")

    deleted = purge_old_articles(hours=48, qualified_days=10)
    assert deleted == 1
    assert not os.path.exists(exp_file)
    assert os.path.exists(star_file)


def test_purge_48h_cleans_auto_tagged_raw_articles_and_keeps_human_qualified(isolated_env):
    """
    Les tags automatiques (#Prioritaire, #Sécurité & Défense) ne doivent PAS empêcher
    le nettoyage 48h : seules les dépêches étoilées, en Dossier/Preuve, ou qualifiées
    manuellement (note analyste / cote OTAN / sanctuarisées) survivent au-delà de 48h.
    """
    old_60h = utc_offset_iso(hours=60)
    recent_6h = utc_offset_iso(hours=6)

    with get_db_connection() as conn:
        cur = conn.cursor()
        prio_tag = cur.execute("SELECT id FROM tags WHERE lower(name) = 'prioritaire' LIMIT 1").fetchone()
        assert prio_tag is not None
        prio_tag_id = prio_tag["id"]

        # 1. Article brut > 48h auto-tagué #Prioritaire -> DOIT être purgé
        cur.execute(
            """
            INSERT INTO articles (guid_hash, title, url, source_name, published_at, is_bookmarked)
            VALUES ('auto_prio_old', 'Alerte auto-taguée expirée', 'https://example.com/auto-prio', 'RTD', ?, 0)
            """,
            (old_60h,),
        )
        auto_id = cur.lastrowid
        cur.execute("INSERT INTO article_tags (article_id, tag_id) VALUES (?, ?)", (auto_id, prio_tag_id))

        # 2. Article > 48h avec note analyste (qualification humaine) -> CONSERVÉ (10j)
        cur.execute(
            """
            INSERT INTO articles (guid_hash, title, url, source_name, published_at, is_bookmarked, analyst_note)
            VALUES ('human_note_old', 'Dépêche annotée', 'https://example.com/note', 'ADI', ?, 0, 'Recoupement terrain')
            """,
            (old_60h,),
        )
        note_id = cur.lastrowid

        # 3. Article récent (< 48h) -> CONSERVÉ
        cur.execute(
            """
            INSERT INTO articles (guid_hash, title, url, source_name, published_at, is_bookmarked)
            VALUES ('recent_raw', 'Dépêche fraîche du jour', 'https://example.com/fresh', 'ADI', ?, 0)
            """,
            (recent_6h,),
        )
        fresh_id = cur.lastrowid
        conn.commit()

    deleted = purge_old_articles(hours=48, qualified_days=10)
    assert deleted == 1

    with get_db_connection() as conn:
        remaining = {r["id"] for r in conn.execute("SELECT id FROM articles").fetchall()}
    assert auto_id not in remaining
    assert note_id in remaining
    assert fresh_id in remaining


@pytest.mark.asyncio
async def test_collector_skips_direct_source_articles_older_than_48h(isolated_env, monkeypatch):
    """Un flux RSS / Web Feed direct ne doit pas ré-ingérer des articles de plus de 48h après la purge."""
    from email.utils import format_datetime
    from datetime import datetime, timedelta, timezone
    import app.collector as collector_mod

    async def fake_enrich(link, summary, fallback_img):
        return summary, fallback_img, link, 1

    monkeypatch.setattr(collector_mod, "enrich_article", fake_enrich)

    old_pub = format_datetime(datetime.now(timezone.utc) - timedelta(days=5))
    fresh_pub = format_datetime(datetime.now(timezone.utc) - timedelta(hours=3))

    entries = [
        {
            "title": "Ancienne dépêche de 5 jours à ignorer par le collecteur",
            "link": "https://www.lanation.dj/old-article-5d",
            "summary": "Article ancien hors fenêtre 48h.",
            "published": old_pub,
        },
        {
            "title": "Nouvelle dépêche Djibouti de moins de 3 heures",
            "link": "https://www.lanation.dj/fresh-article-3h",
            "summary": "Article frais du jour à Djibouti.",
            "published": fresh_pub,
        },
    ]

    inserted = await collector_mod.parse_and_insert_feed_entries(
        entries,
        keyword_id=None,
        keyword_term="Djibouti",
        category="Djibouti",
        source_id=1,
        enforce_relevance=False,
    )
    assert inserted == 1
    with get_db_connection() as conn:
        titles = [r["title"] for r in conn.execute("SELECT title FROM articles").fetchall()]
    assert len(titles) == 1
    assert "Nouvelle dépêche Djibouti" in titles[0]

