"""Tests fonctionnels complets OpenVeille V6 : OPML, Collecte multilingue, Web Feeds, Traducteur, Clustering, Entités, IA, Bulletin & Notifications."""

import json

import httpx
import pytest
import respx

from app.collector import (
    _extract_url_from_batchexecute_response,
    clean_html_summary,
    is_relevant_to_keyword,
    parse_relative_time_str,
)
from app.database import get_db_connection, utc_now_iso
from app.entity_engine import detect_article_entities, get_entity_dossier, get_entity_matcher
from app.feed_engine import generate_opml_content, parse_opml_content
from app.services.ai_engine import ArticleAnalysisSchema
from app.services.clustering import rebuild_recent_clusters
from app.services.web_feed_scraper import scrape_web_feed
from app.translator import detect_source_language, translate_article_to_french


def test_opml_export_and_import_roundtrip_with_special_xml_chars(client):
    sources = [
        {"name": 'News & "Analysis" <Horn>', "feed_url": "https://example.com/rss?a=1&b=2", "site_url": "https://example.com", "category": "Yémen & Mer Rouge"},
    ]
    xml_out = generate_opml_content(sources)
    assert "&amp;" in xml_out
    parsed = parse_opml_content(xml_out)
    assert len(parsed) == 1
    assert parsed[0]["name"] == 'News & "Analysis" <Horn>'
    assert parsed[0]["feed_url"] == "https://example.com/rss?a=1&b=2"
    assert parsed[0]["category"] == "Yémen & Mer Rouge"

    # Vérifier l'endpoint /api/sources/opml-export ne plante plus (bug ET.canonicalize corrigé)
    resp = client.get("/api/sources/opml-export")
    assert resp.status_code == 200
    assert "<opml" in resp.text


def test_fbv4je_batchexecute_preserves_query_params_with_u0026():
    inner_json = json.dumps(["garturlres", "https://www.example.com/news?id=42&lang=fr&ref=1"])
    envelope = json.dumps([["wrb.fr", "Fbv4je", inner_json, None, None, None, "generic"]])
    raw_resp = ")]}'\n\n" + envelope
    decoded = _extract_url_from_batchexecute_response(raw_resp)
    assert decoded == "https://www.example.com/news?id=42&lang=fr&ref=1"


def test_multilingual_relevance_accepts_arabic_and_blocks_substring_false_positives():
    # Articles arabes SA:ar acceptés !
    assert is_relevant_to_keyword("تطورات جديدة في ميناء جيبوتي اليوم", "", "", "Djibouti") is True
    assert is_relevant_to_keyword("الحوثيون يعلنون عن عملية جديدة في البحر الأحمر", "", "", "Houthis / Mer Rouge") is True
    assert is_relevant_to_keyword("إثيوبيا تناقش التطورات الإقليمية في أديس أبابا", "", "", "Éthiopie") is True

    # Faux positifs sous-chaînes rejetés (ex: 'partage', 'brigade', 'broaden')
    assert is_relevant_to_keyword("Partage des eaux en Europe", "Un accord de partage", "", "Djibouti") is False
    assert is_relevant_to_keyword("La brigade de pompiers intervient à Lyon", "", "", "Corne de l'Afrique") is False


def test_clean_html_summary_preserves_link_text_and_relative_date_fix():
    html_sum = '<a href="https://example.com">Djibouti inaugure un nouveau corridor</a> — <b>RFI</b>'
    cleaned = clean_html_summary(html_sum)
    assert "Djibouti inaugure un nouveau corridor" in cleaned

    # "12 décembre" ne doit PAS être parsé comme "12 jours"
    parsed_dec = parse_relative_time_str("12 décembre 2026")
    now_day = utc_now_iso()[:10]
    assert parsed_dec[:10] == now_day


@pytest.mark.asyncio
async def test_web_feed_scraper_extracts_official_site_without_rss(monkeypatch):
    async def fake_validate(url: str) -> str:
        return url

    monkeypatch.setattr("app.core.security.validate_external_url", fake_validate)

    mock_html = """
    <html><head><title>Portail Officiel Ministère Test</title></head>
    <body>
      <nav><a href="/contact">Contactez-nous</a></nav>
      <main>
        <article>
          <h2><a href="/communique-1">Communiqué officiel sur la sécurité frontalière à Djibouti</a></h2>
          <p>Les autorités annoncent le renforcement du dispositif.</p>
        </article>
        <article>
          <h2><a href="/communique-2">Sommet bilatéral Djibouti - Éthiopie sur le corridor ferroviaire</a></h2>
          <p>Signature d'un nouvel accord stratégique.</p>
        </article>
      </main>
    </body></html>
    """
    with respx.mock:
        respx.get("https://ministry.example.dj/news").mock(return_value=httpx.Response(200, text=mock_html))
        res = await scrape_web_feed("https://ministry.example.dj/news")

    assert res["success"] is True
    assert res["count"] == 2
    assert res["items"][0]["link"] == "https://ministry.example.dj/communique-1"
    assert "sécurité frontalière" in res["items"][0]["title"]


def test_language_detection_fixes_multilingual_media_and_single_char_hijack():
    # France 24 / RFI en anglais ne sont PLUS forcés en français natif
    assert detect_source_language(
        "Ethiopian forces launch major security operation in northern region",
        source_name="France 24",
        source_url="https://www.france24.com/en/africa/20261001-ethiopia",
    ) == "en"
    # Une citation d'Erdoğan dans un article français reste français
    assert detect_source_language(
        "Le président Erdoğan a rencontré son homologue à Djibouti lors du sommet diplomatique.",
        source_name="RFI",
    ) == "fr"
    # L'arabe majoritaire est bien détecté
    assert detect_source_language("قالت مصادر أمنية إن ميناء الحديدة شهد تطورات جديدة اليوم") == "ar"


def test_translator_does_not_cache_failed_english_as_completed(isolated_env, monkeypatch):
    now_iso = utc_now_iso()
    with get_db_connection() as conn:
        cur = conn.cursor()
        cur.execute(
            """
            INSERT INTO articles (guid_hash, title, url, source_name, published_at, summary, content_clean)
            VALUES ('tr_fail', 'Red Sea military forces report incident near Bab el Mandeb', 'https://example.com/en1', 'Reuters', ?, 'Military forces said...', 'Military forces said...')
            """,
            (now_iso,),
        )
        art_id = cur.lastrowid
        conn.commit()

    # Simuler échec des 3 tiers de traduction
    monkeypatch.setattr("app.translator._translate_single_chunk", lambda text, src_lang: (text, False))
    res = translate_article_to_french(art_id)
    assert res["status"] == "failed"

    with get_db_connection() as conn:
        row = conn.execute("SELECT translation_status, translation_attempts FROM articles WHERE id = ?", (art_id,)).fetchone()
        assert row["translation_status"] == "failed"
        assert row["translation_attempts"] == 1


def test_entities_categories_preserved_and_dossier_timeline(client):
    get_entity_matcher().reload()
    ents = json.loads(detect_article_entities("Abiy Ahmed rencontre Ismail Omar Guelleh à Djibouti", "Discussion sur le port de Doraleh et les attaques Houthi."))
    by_name = {e["name"]: e["category"] for e in ents}
    assert by_name["Abiy Ahmed"] == "Leader"
    assert by_name["Ismail Omar Guelleh"] == "Leader"
    assert by_name["Port de Doraleh"] == "Infrastructure"
    assert by_name["Houthis / Ansar Allah"] == "Faction"

    # Insérer un article portant ces entités et vérifier la Fiche Cible API
    with get_db_connection() as conn:
        conn.execute(
            """
            INSERT INTO articles (guid_hash, title, url, source_name, published_at, detected_entities_json)
            VALUES ('ent1', 'Sommet Guelleh - Abiy Ahmed', 'https://example.com/e1', 'La Nation', ?, ?)
            """,
            (utc_now_iso(), json.dumps(ents, ensure_ascii=False)),
        )
        conn.commit()

    r = client.get("/api/entities/Abiy Ahmed/dossier", params={"days": 7})
    assert r.status_code == 200
    dossier = r.json()
    assert dossier["category"] == "Leader"
    assert dossier["total_mentions"] == 1
    assert len(dossier["timeline"]) == 7
    assert any(c["name"] == "Ismail Omar Guelleh" for c in dossier["co_occurrences"])


def test_persistent_clustering_unstar_quality_gate_and_archive_comparator(client):
    now_iso = utc_now_iso()
    with get_db_connection() as conn:
        cur = conn.cursor()
        cur.execute(
            """
            INSERT INTO articles (guid_hash, title, title_fr, url, source_name, published_at, summary, content_clean, translation_status, keyword_term)
            VALUES ('c1', 'Sommet IGAD UA à Djibouti sur la sécurité régionale', 'Sommet IGAD UA à Djibouti sur la sécurité régionale', 'https://a.example.com/1', 'La Nation', ?, 'Résumé long', ?, 'french_native', 'Djibouti'),
                   ('c2', 'Djibouti accueille le sommet IGAD UA sur la sécurité régionale', 'Djibouti accueille le sommet IGAD UA sur la sécurité régionale', 'https://b.example.com/2', 'RFI', ?, 'Résumé long', ?, 'french_native', 'Djibouti')
            """,
            (now_iso, "Texte complet " * 40, now_iso, "Texte complet " * 40),
        )
        conn.commit()
        ids = [r[0] for r in conn.execute("SELECT id FROM articles ORDER BY id ASC").fetchall()]

    # Clustering persistant + sigles courts (UA, IGAD)
    c_stats = rebuild_recent_clusters(hours=72)
    assert c_stats["clusters_created"] >= 1
    assert c_stats["articles_clustered"] == 2

    # Étoiler art #1 puis le désétoiler -> doit réellement quitter le bulletin !
    assert client.post(f"/api/articles/{ids[0]}/bookmark").json()["is_bookmarked"] is True
    assert client.get("/api/bulletin/starred").json()["count"] == 1
    assert client.post(f"/api/articles/{ids[0]}/bookmark").json()["is_bookmarked"] is False
    assert client.get("/api/bulletin/starred").json()["count"] == 0

    # Ré-étoiler, coter OTAN A1, vérifier Quality Gate & archivage + comparateur
    client.post(f"/api/articles/{ids[0]}/bookmark")
    client.patch(f"/api/articles/{ids[0]}/note", json={"reliability_score": "A1 - Confirmé", "analyst_note": "Source officielle confirmée"})

    # Filtre OTAN par 'A1' retrouve bien l'article coté
    r_nato = client.get("/api/articles", params={"reliability": "A1", "period": "all"})
    assert r_nato.status_code == 200
    assert r_nato.json()["total"] == 1

    # Quality Gate
    r_qg = client.get("/api/bulletin/quality-check")
    assert r_qg.status_code == 200
    assert r_qg.json()["readiness_score"] >= 80

    # Archiver 2 éditions et les comparer
    a1 = client.post("/api/bulletin/archive", json={"edition": "Matinée", "unstar_after": False}).json()
    client.post(f"/api/articles/{ids[1]}/bookmark")
    a2 = client.post("/api/bulletin/archive", json={"edition": "Soir", "unstar_after": True}).json()

    # Après unstar_after=True, le bulletin doit être vide
    assert client.get("/api/bulletin/starred").json()["count"] == 0

    # Aperçu d'archive doit pointer vers `/api/bulletin/archives/{id}/docx` (et non le brouillon live)
    prev = client.get(f"/api/bulletin/archives/{a1['id']}/preview")
    assert prev.status_code == 200
    assert f"/api/bulletin/archives/{a1['id']}/docx" in prev.text

    # Comparateur d'éditions
    diff = client.get("/api/bulletin/archives/compare", params={"left_id": a1["id"], "right_id": a2["id"]})
    assert diff.status_code == 200
    assert diff.json()["right"]["articles_count"] == 2


def test_ai_hybrid_disabled_and_mocked_analysis_and_notifications_ssrf(client, monkeypatch):
    # Par défaut AI_PROVIDER=disabled -> dégradation gracieuse propre
    r_status = client.get("/api/ai/status")
    assert r_status.status_code == 200
    assert r_status.json()["provider"] == "disabled"
    assert r_status.json()["available"] is False

    # Insérer une dépêche et mocker run_structured_ai
    with get_db_connection() as conn:
        cur = conn.cursor()
        cur.execute(
            "INSERT INTO articles (guid_hash, title, url, source_name, published_at, content_clean) VALUES ('ai1', 'Accord Djibouti', 'https://example.com/ai1', 'ADI', ?, 'Contenu test')",
            (utc_now_iso(),),
        )
        aid = cur.lastrowid
        conn.commit()

    async def fake_ai(system_prompt, user_prompt, schema_cls):
        return ArticleAnalysisSchema(
            summary_bullets=["Point 1", "Point 2", "Point 3"],
            strategic_stakes="Enjeu stratégique pour Djibouti.",
            suggested_rubrique="III. DIPLOMATIE, IGAD & RELATIONS BILATÉRALES",
            suggested_nato_score="B2",
            sentiment_score=0.4,
            emergent_entities=["Djibouti", "IGAD"],
        )

    monkeypatch.setattr("app.services.ai_engine.run_structured_ai", fake_ai)
    r_an = client.post(f"/api/ai/analyze-article/{aid}")
    assert r_an.status_code == 200
    assert r_an.json()["suggested_nato_score"] == "B2"

    # Webhook SSRF bloqué lors de la création de canal de notification
    r_bad_wh = client.post(
        "/api/notifications/channels",
        json={"name": "Interne", "channel_type": "webhook", "config": {"url": "http://100.123.96.105:8080/api/purge"}},
    )
    assert r_bad_wh.status_code == 400
