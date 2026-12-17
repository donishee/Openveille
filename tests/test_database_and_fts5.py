"""Tests base de données SQLite V6 : migrations PRAGMA user_version, FTS5 Unicode/BM25, fermeture connexions & purge médias."""

import os
import sqlite3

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
