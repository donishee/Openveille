"""
Tests automatisés du Trio Priorité ⭐⭐⭐ (OpenVeille V6.2) :
- T2.3 : Santé des sources (Auto-Heal tracé, HTTP 304, silent post-purge, coupe-circuit, reset-circuit, KPIs)
- T2.2 : Rollup atomique anti-purge (`daily_activity_metrics`), alertes pics Telegram par cible (y compris `/`),
         corroboration multi-sources et cooldown anti-spam
- T2.1 : Traduction souveraine CPU NLLB-200 (chunking <= 450 car. AR, cache SQLite, cycle 2 vitesses
         `title_only -> completed`, Quality Gate strict, détection somali enrichie, API settings)
"""

from __future__ import annotations

import json
from unittest.mock import AsyncMock, patch

import httpx
import pytest
import respx

from app.bulletin_engine import get_starred_articles_for_bulletin
from app.collector import poll_direct_source
from app.core.config import reload_settings
from app.database import get_db_connection, purge_old_articles, utc_now_iso, utc_offset_iso
from app.services.activity_rollup import get_exact_entity_daily_counts
from app.services.entity_alerts import evaluate_entity_watch_rules
from app.translator import (
    detect_source_language,
    reset_translation_circuit_breaker,
    translate_article_to_french,
    translate_text_with_status,
)


@pytest.mark.asyncio
async def test_t23_source_health_auto_heal_304_silent_and_reset_circuit(client, isolated_env):
    old_10d = utc_offset_iso(days=10)
    now = utc_now_iso()

    with get_db_connection() as conn:
        # 1. Source qui sera bloquée 403 -> Auto-Heal Google News
        s_heal = conn.execute(
            """
            INSERT INTO sources (name, feed_url, site_url, category, is_active, source_type)
            VALUES ('Addis Standard Test', 'https://addisstandard.example.org/feed/', 'https://addisstandard.example.org', 'Éthiopie', 1, 'presse_indep')
            """
        ).lastrowid
        # 2. Source HTTP 304 Not Modified
        s_304 = conn.execute(
            """
            INSERT INTO sources (name, feed_url, site_url, category, is_active, source_type, etag, last_article_at)
            VALUES ('RFI 304 Test', 'https://rfi304.example.org/rss', 'https://rfi304.example.org', 'Djibouti', 1, 'presse_indep', '"abc"', ?)
            """,
            (now,),
        ).lastrowid
        # 3. Source silencieuse (aucun article depuis 10 jours)
        conn.execute(
            """
            INSERT INTO sources (name, feed_url, site_url, category, is_active, source_type, consecutive_errors, last_polled_at, last_article_at)
            VALUES ('Silent Press', 'https://silent.example.org/rss', 'https://silent.example.org', 'Somalie', 1, 'presse_indep', 0, ?, ?)
            """,
            (now, old_10d),
        )
        # 4. Source en coupe-circuit ouvert (30 erreurs)
        s_open = conn.execute(
            """
            INSERT INTO sources (name, feed_url, site_url, category, is_active, source_type, consecutive_errors, last_error, health_status, last_polled_at)
            VALUES ('Shabait Mock', 'https://shabait.example.org/feed/', 'https://shabait.example.org', 'Érythrée', 1, 'officiel', 30, 'DNS fail', 'circuit_open', ?)
            """,
            (now,),
        ).lastrowid
        conn.commit()

    rss_healed = """<?xml version="1.0" encoding="UTF-8"?>
    <rss version="2.0"><channel><title>Google News</title>
    <item><title>Addis Standard report on Djibouti corridor</title>
    <link>https://addisstandard.example.org/corridor-1</link>
    <description>Corridor logistique stratégique.</description></item>
    </channel></rss>"""

    with patch("app.core.security.validate_external_url", new=AsyncMock(side_effect=lambda u: u)):
        with respx.mock(assert_all_called=False) as mock:
            mock.get("https://addisstandard.example.org/feed/").mock(return_value=httpx.Response(403, text="Cloudflare"))
            mock.get(url__startswith="https://news.google.com/rss/search").mock(
                return_value=httpx.Response(200, text=rss_healed, headers={"content-type": "application/xml"})
            )
            mock.get("https://rfi304.example.org/rss").mock(return_value=httpx.Response(304))
            mock.get("https://shabait.example.org/feed/").mock(return_value=httpx.Response(304))

            added, err = await poll_direct_source(s_heal)
            assert err is None
            assert added == 1

            added_304, err_304 = await poll_direct_source(s_304)
            assert err_304 is None
            assert added_304 == 0

            # Vérifier l'API /api/sources/health & /health-history
            h_all = client.get("/api/sources/health").json()
            assert h_all["kpis"]["auto_healed"] >= 1
            assert h_all["kpis"]["circuit_open"] >= 1
            assert h_all["kpis"]["silent"] >= 1

            h_ah = client.get("/api/sources/health?status=auto_healed").json()
            ah_src = next(s for s in h_ah["sources"] if s["id"] == s_heal)
            assert ah_src["auto_heal_count"] == 1
            assert "403" in (ah_src["auto_heal_reason"] or "")

            hist = client.get(f"/api/sources/{s_heal}/health-history").json()
            assert any(ev["status"] == "auto_healed" for ev in hist)

            stats = client.get("/api/stats").json()
            assert stats["sources_failing_count"] >= 1
            assert stats["sources_auto_healed_count"] >= 1

            # Réarmement 1-clic du coupe-circuit
            rst = client.post(f"/api/sources/{s_open}/reset-circuit")
            assert rst.status_code == 200
            assert rst.json()["error"] is None


@pytest.mark.asyncio
async def test_t22_anti_purge_rollup_and_entity_spike_telegram_alerts_with_slash(client, isolated_env):
    target = "Houthis / Ansar Allah"
    ent_json = json.dumps([{"name": target, "category": "Faction", "color": "#dc2626"}])

    # 1. Insérer 6 articles anciens (J-5, J-4, J-3) -> 2/jour -> puis les purger (test delta atomique anti-purge !)
    with get_db_connection() as conn:
        for day_back in (5, 4, 3):
            pub = utc_offset_iso(days=day_back)
            for idx in range(2):
                conn.execute(
                    """
                    INSERT INTO articles (guid_hash, title, url, source_name, published_at, summary,
                                          detected_entities_json, is_bookmarked, engine, created_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?, 0, 'direct', ?)
                    """,
                    (
                        f"old_h_{day_back}_{idx}",
                        f"Ancienne dépêche Houthis {day_back}-{idx}",
                        f"https://example.org/old-{day_back}-{idx}",
                        f"SourceOld{idx}",
                        pub,
                        "Résumé historique.",
                        ent_json,
                        pub,
                    ),
                )
        # Ajouter un canal Telegram actif prioritaire
        conn.execute(
            """
            INSERT INTO notification_channels (name, channel_type, config_json, is_active, trigger_priority, trigger_digest)
            VALUES ('TG Alertes Cibles', 'telegram', ?, 1, 1, 0)
            """,
            (json.dumps({"bot_token": "12345:TEST_TOKEN", "chat_id": "-100999"}),),
        )
        conn.commit()

    purged = purge_old_articles(hours=48, qualified_days=10)
    assert purged == 6

    # Vérifier qu'une seconde purge ne double-compte jamais
    assert purge_old_articles(hours=48, qualified_days=10) == 0

    daily_counts, span_days = get_exact_entity_daily_counts(target, days=14)
    assert sum(daily_counts.values()) == 6
    assert span_days >= 5

    # 2. Créer la règle de surveillance pour "Houthis / Ansar Allah" (compatible '/')
    r_put = client.put(
        "/api/entities/watch-rules",
        json={
            "canonical_name": target,
            "is_active": True,
            "min_mentions_24h": 4,
            "min_velocity_ratio": 2.0,
            "min_distinct_sources": 2,
            "cooldown_hours": 6,
        },
    )
    assert r_put.status_code == 200
    rule_id = r_put.json()["rule"]["id"]

    # 3. Insérer 5 mentions récentes (< 24h) mais d'UNE SEULE source -> NE DOIT PAS déclencher !
    now = utc_now_iso()
    with get_db_connection() as conn:
        for i in range(5):
            conn.execute(
                """
                INSERT INTO articles (guid_hash, title, url, source_name, published_at, summary,
                                      detected_entities_json, is_bookmarked, engine, created_at)
                VALUES (?, ?, ?, 'SourceUnique', ?, ?, ?, 0, 'direct', ?)
                """,
                (f"mono_{i}", f"Alerte mono-source {i}", f"https://example.org/m/{i}", now, "Test.", ent_json, now),
            )
        conn.commit()

    sim_mono = await evaluate_entity_watch_rules(dry_run=True)
    assert sim_mono["triggered_count"] == 0

    # 4. Ajouter une 2e et 3e source distincte -> pic corroboré multi-sources -> alerte Telegram envoyée !
    with get_db_connection() as conn:
        for src_name in ("RFI Afrique", "Al Jazeera"):
            conn.execute(
                """
                INSERT INTO articles (guid_hash, title, url, source_name, published_at, summary,
                                      detected_entities_json, is_bookmarked, engine, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, 0, 'direct', ?)
                """,
                (f"multi_{src_name}", f"Attaque Houthis confirmée par {src_name}", f"https://example.org/{src_name}", src_name, now, "Test.", ent_json, now),
            )
        conn.commit()

    captured = []

    async def _fake_tg(token: str, chat_id: str, html_text: str):
        captured.append(html_text)
        return True, "sent"

    with patch("app.services.notifier.send_telegram_message", new=AsyncMock(side_effect=_fake_tg)):
        res1 = await evaluate_entity_watch_rules(dry_run=False)
        assert res1["triggered_count"] == 1
        assert res1["alerts_sent"] == 1
        assert len(captured) == 1
        assert "<b>ALERTE PIC" in captured[0]
        assert "<h3>" not in captured[0]
        assert "/?entity=" in captured[0]

        # 5. Cooldown anti-spam : seconde évaluation immédiate bloquée par cooldown_hours=6
        res2 = await evaluate_entity_watch_rules(dry_run=False)
        assert res2["triggered_count"] == 0
        assert target in res2["skipped_cooldown"]

    # 6. Suppression propre par ID numérique
    assert client.delete(f"/api/entities/watch-rules/{rule_id}").status_code == 200


def test_t21_sovereign_nllb_chunking_cache_two_speed_quality_gate_and_somali(client, isolated_env, monkeypatch):
    reset_translation_circuit_breaker()

    # 1. Enrichissement détection Somali sur titre court
    assert detect_source_language("Wasiirka arrimaha dibadda Soomaaliya ayaa ku dhawaaqday heshiis cusub") == "so"

    # 2. Configurer le fournisseur local_nllb via URL interne mockée (zéro repli Google !)
    r_set = client.put(
        "/api/translation/settings",
        json={
            "provider": "local_nllb",
            "allow_unofficial_fallback": False,
            "disable_mymemory": True,
            "two_speed": True,
            "nllb_base_url": "http://nllb.local:8090",
        },
    )
    assert r_set.status_code == 200
    assert r_set.json()["status"]["provider"] == "local_nllb"
    assert r_set.json()["status"]["allow_unofficial_fallback"] is False

    # 3. Vérifier le chunking strict <= 450 car. pour l'arabe (anti-troncature 512 tokens NLLB) + cache SQLite
    long_arabic = ("أعلنت السلطات في جيبوتي تعزيز الأمن البحري في مضيق باب المندب لحماية السفن التجارية. " * 14).strip()
    assert len(long_arabic) > 900

    seen_chunks = []

    with respx.mock(assert_all_called=False) as mock:
        def _nllb_handler(request: httpx.Request) -> httpx.Response:
            body = json.loads(request.content.decode("utf-8"))
            assert body["src_lang"] == "arb_Arab"
            assert body["tgt_lang"] == "fra_Latn"
            for t in body["texts"]:
                seen_chunks.append(t)
                assert len(t) <= 460, f"Bloc arabe trop long pour NLLB 512 tokens : {len(t)} car."
            return httpx.Response(200, json={"translations": [f"[FR:{len(t)}]" for t in body["texts"]]})

        mock.post("http://nllb.local:8090/translate").mock(side_effect=_nllb_handler)

        tr1, ok1 = translate_text_with_status(long_arabic, src_lang="ar")
        assert ok1 is True
        assert len(seen_chunks) >= 2
        first_call_count = len(seen_chunks)

        # Second appel sur texte identique -> servi 100 % depuis translation_cache (0 appel HTTP !)
        tr2, ok2 = translate_text_with_status(long_arabic, src_lang="ar")
        assert ok2 is True
        assert tr2 == tr1
        assert len(seen_chunks) == first_call_count

    # 4. Vérifier la stratégie 2 vitesses (`title_only -> completed`) et le Quality Gate strict
    now = utc_now_iso()
    long_en = "Regional security forces in Djibouti conducted joint maritime patrols across Bab-el-Mandeb. " * 8
    with get_db_connection() as conn:
        aid = conn.execute(
            """
            INSERT INTO articles (guid_hash, title, url, source_name, published_at, summary, content_clean,
                                  is_bookmarked, bulletin_included, engine, created_at)
            VALUES ('nllb_2speed_1', 'Djibouti naval forces expand Red Sea patrols',
                    'https://example.org/en-patrol', 'Horn News', ?, ?, ?, 1, 1, 'direct', ?)
            """,
            (now, long_en[:240], long_en, now),
        ).lastrowid
        conn.commit()

    with respx.mock(assert_all_called=False) as mock:
        mock.post("http://nllb.local:8090/translate").mock(
            side_effect=lambda req: httpx.Response(
                200,
                json={"translations": [f"Traduit FR : {t[:80]}" for t in json.loads(req.content)["texts"]]},
            )
        )

        # Passe 1 : title_only=True -> statut 'title_only', Quality Gate doit signaler is_translated == False !
        p1 = translate_article_to_french(aid, title_only=True)
        assert p1["status"] == "title_only"
        starred_p1 = get_starred_articles_for_bulletin("all")
        art_p1 = next(a for a in starred_p1 if a["id"] == aid)
        assert art_p1["is_translated"] is False

        # Passe 2 : ouverture / Préparer tout -> ne saute PAS 'title_only', complète le corps -> 'completed'
        p2 = translate_article_to_french(aid, title_only=False)
        assert p2["status"] == "completed"
        starred_p2 = get_starred_articles_for_bulletin("all")
        art_p2 = next(a for a in starred_p2 if a["id"] == aid)
        assert art_p2["is_translated"] is True

    # 5. Vérifier /api/translation/status
    st = client.get("/api/translation/status").json()
    assert st["provider"] == "local_nllb"
    assert st["completed"] >= 1
    assert st["cache_entries"] >= 1


@pytest.mark.asyncio
async def test_smart_rss_discovery_weekly_window_and_html_auto_heal(isolated_env, monkeypatch):
    from datetime import datetime, timedelta, timezone
    from email.utils import format_datetime
    from app.collector import poll_direct_source
    from app.feed_engine import discover_feeds

    async def _allow_all(url: str) -> str:
        return url

    monkeypatch.setattr("app.core.security.validate_external_url", _allow_all)

    # 1. Fenêtre stricte RETENTION_RAW_HOURS (48h) : un article vieux de 5 jours est ignoré
    #    (évite toute ré-ingestion après purge 48h), tandis qu'un article de 30h est bien ingéré.
    five_days_ago = format_datetime(datetime.now(timezone.utc) - timedelta(days=5))
    thirty_hours_ago = format_datetime(datetime.now(timezone.utc) - timedelta(hours=30))
    rss_weekly = f"""<?xml version="1.0" encoding="UTF-8"?>
    <rss version="2.0"><channel><title>Weekly Horn</title>
      <item>
        <title>Port of Djibouti old logistics report</title>
        <link>https://weekly-horn.example.org/report-old</link>
        <pubDate>{five_days_ago}</pubDate>
        <description>Old report outside 48h retention window.</description>
      </item>
      <item>
        <title>Port of Djibouti recent logistics report</title>
        <link>https://weekly-horn.example.org/report-1</link>
        <pubDate>{thirty_hours_ago}</pubDate>
        <description>Recent trade update for Djibouti and Addis Ababa.</description>
      </item>
    </channel></rss>"""

    with get_db_connection() as conn:
        sid_w = conn.execute(
            """
            INSERT INTO sources (name, feed_url, site_url, category, source_type, is_active)
            VALUES ('Weekly Horn', 'https://weekly-horn.example.org/feed/', 'https://weekly-horn.example.org/', 'Djibouti', 'presse_indep', 1)
            """
        ).lastrowid
        sid_html = conn.execute(
            """
            INSERT INTO sources (name, feed_url, site_url, category, source_type, is_active)
            VALUES ('Moved Feed Media', 'https://moved-media.example.org/feed/', 'https://moved-media.example.org/', 'Somalie', 'presse_indep', 1)
            """
        ).lastrowid
        conn.commit()

    recent_pub = format_datetime(datetime.now(timezone.utc) - timedelta(hours=3))
    rss_moved = f"""<?xml version="1.0" encoding="UTF-8"?>
    <rss version="2.0"><channel><title>Moved Media</title>
      <item>
        <title>Somalia regional security conference opens</title>
        <link>https://moved-media.example.org/news-1</link>
        <pubDate>{recent_pub}</pubDate>
        <description>Regional summit details.</description>
      </item>
    </channel></rss>"""

    with respx.mock(assert_all_called=False) as mock:
        mock.get("https://weekly-horn.example.org/feed/").mock(return_value=httpx.Response(200, text=rss_weekly))
        mock.get("https://weekly-horn.example.org/report-1").mock(return_value=httpx.Response(200, text="<p>Report body</p>"))
        cnt_w, err_w = await poll_direct_source(sid_w)
        assert err_w is None
        assert cnt_w == 1

        # 2. Réponse HTML 200 sur ancien /feed/ -> auto-réparation permanente via <link rel="alternate"> !
        mock.get("https://moved-media.example.org/feed/").mock(
            return_value=httpx.Response(200, text="<!DOCTYPE html><html><head><title>Moved</title></head><body>Not RSS</body></html>")
        )
        mock.get("https://moved-media.example.org/").mock(
            return_value=httpx.Response(
                200,
                text='<html><head><link rel="alternate" type="application/rss+xml" href="/rss.xml" title="Moved"/></head></html>',
            )
        )
        mock.get("https://moved-media.example.org/rss.xml").mock(return_value=httpx.Response(200, text=rss_moved))
        mock.get("https://moved-media.example.org/news-1").mock(return_value=httpx.Response(200, text="<p>Summit body</p>"))

        cnt_m, err_m = await poll_direct_source(sid_html)
        assert err_m is None
        assert cnt_m == 1
        with get_db_connection() as conn:
            repaired_url = conn.execute("SELECT feed_url FROM sources WHERE id = ?", (sid_html,)).fetchone()["feed_url"]
        assert repaired_url == "https://moved-media.example.org/rss.xml"

        # 3. discover_feeds("cf-blocked.example.org") sans https:// bloqué Cloudflare 403 -> propose secours Google News
        mock.get("https://cf-blocked.example.org").mock(return_value=httpx.Response(403, text="Just a moment..."))
        mock.get("https://cf-blocked.example.org/feed/").mock(return_value=httpx.Response(403, text="Just a moment..."))
        mock.get("https://cf-blocked.example.org/rss.xml").mock(return_value=httpx.Response(403, text="Just a moment..."))
        mock.get("https://cf-blocked.example.org/index.php/feed/").mock(return_value=httpx.Response(403, text="Just a moment..."))
        mock.get("https://cf-blocked.example.org/feed").mock(return_value=httpx.Response(403, text="Just a moment..."))
        mock.get("https://cf-blocked.example.org/rss").mock(return_value=httpx.Response(403, text="Just a moment..."))
        mock.get("https://cf-blocked.example.org/atom.xml").mock(return_value=httpx.Response(403, text="Just a moment..."))
        mock.get("https://cf-blocked.example.org/feed/en").mock(return_value=httpx.Response(403, text="Just a moment..."))
        mock.get("https://cf-blocked.example.org/?feed=rss2").mock(return_value=httpx.Response(403, text="Just a moment..."))
        mock.get("https://news.google.com/rss/search?q=site%3Acf-blocked.example.org&hl=en-US&gl=US&ceid=US:en").mock(
            return_value=httpx.Response(200, text=rss_moved)
        )
        disc = await discover_feeds("cf-blocked.example.org")
        assert disc["success"] is True
        assert disc["discovered_feeds"][0]["type"] == "google_news_mirror"
        assert "site%3Acf-blocked.example.org" in disc["discovered_feeds"][0]["feed_url"]


def test_translate_batch_multi_q_updates_cards_and_cache(client, isolated_env, monkeypatch):
    from app.translator import detect_source_language

    # Vérifier que les dépêches anglaises contenant 'in' ne sont plus classées en somali
    assert detect_source_language(
        "Iran's Revolutionary Guards say two tankers exploded in the Strait of Hormuz",
        "Garowe Online",
        "https://www.garoweonline.com/en/news/hormuz",
    ) == "en"

    now = utc_now_iso()
    with get_db_connection() as conn:
        a1 = conn.execute(
            """
            INSERT INTO articles (guid_hash, title, url, source_name, published_at, summary, content_clean, engine, created_at)
            VALUES ('mq_1', 'Djibouti port signs maritime logistics agreement', 'https://example.org/mq1', 'Horn News', ?,
                    'Djibouti port officials announced a new maritime corridor deal.', 'Djibouti port officials announced a new maritime corridor deal. ' || zeroblob(0), 'direct', ?)
            """,
            (now, now),
        ).lastrowid
        a2 = conn.execute(
            """
            INSERT INTO articles (guid_hash, title, url, source_name, published_at, summary, content_clean, engine, created_at)
            VALUES ('mq_2', 'Red Sea security forces increase naval patrols', 'https://example.org/mq2', 'Horn News', ?,
                    'Patrol vessels deployed near Bab el-Mandeb.', ?, 'direct', ?)
            """,
            (now, "Patrol vessels deployed near Bab el-Mandeb. " * 15, now),
        ).lastrowid
        conn.commit()

    monkeypatch.setattr(
        "app.translator._clients5_translate_many",
        lambda texts, src_lang: [f"[FR] {t}" for t in texts],
    )
    resp = client.post("/api/articles/translate-batch", json={"article_ids": [a1, a2]})
    assert resp.status_code == 200
    body = resp.json()
    assert body["count"] == 2
    by_id = {it["id"]: it for it in body["items"]}
    assert by_id[a1]["title_fr"].startswith("[FR] Djibouti port")
    assert by_id[a2]["status"] == "title_only"
    assert by_id[a2]["content_fr"].startswith("[FR] Patrol vessels")
