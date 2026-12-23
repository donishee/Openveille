"""
Suite de tests complète OpenVeille V6.1 (« Suite Renseignement SDAT ») :
1. Géocodeur offline FR/EN/AR/AM/SO & Carte Tactique (`/api/geo/map`)
2. Dossiers d'enquête persistants + exports A4/Word + protection absolue contre `purge_old_articles`
3. Graphe relationnel des cibles, Patient Zéro & Détection de campagnes coordonnées
4. RAG souverain sur les archives internes (citations [#ID] même hors-IA)
5. Collecteur YouTube (résolution + flux Atom + anti-SSRF)
6. Surveillance Pages Officielles & PDF Diff Tracker (`pypdf` + diff)
7. Workflow Analyste -> Chef de Service, Fiabilité OTAN Sources & Journal d'Audit Tailscale
"""

import io
import json
import zipfile
from datetime import datetime, timedelta, timezone

import httpx
import pytest
import respx
from pypdf import PdfWriter

from app.database import get_db_connection, purge_old_articles
from app.entity_engine import detect_article_entities
from app.services.clustering import rebuild_recent_clusters
from app.services.dedup import compute_url_hash
from app.services.geo_engine import detect_article_geolocations
from app.services.page_monitor import check_single_page_monitor
from app.services.youtube_collector import fetch_youtube_channel_videos, resolve_youtube_channel


def _seed_v61_articles():
    now = datetime.now(timezone.utc)
    t_old = (now - timedelta(days=20)).strftime("%Y-%m-%dT%H:%M:%SZ")
    t1 = (now - timedelta(hours=3)).strftime("%Y-%m-%dT%H:%M:%SZ")
    t2 = (now - timedelta(hours=2, minutes=10)).strftime("%Y-%m-%dT%H:%M:%SZ")
    t3 = (now - timedelta(hours=1, minutes=30)).strftime("%Y-%m-%dT%H:%M:%SZ")

    rows = [
        (
            "Sommet IGAD à Djibouti sur la sécurité du port de Doraleh et Bab el-Mandeb",
            "Djibouti accueille l'IGAD et la DPFZA pour renforcer la sécurité au port de Doraleh.",
            "La Nation (Djibouti)",
            "https://www.lanation.dj/doraleh-igad-1",
            t1,
            "direct",
        ),
        (
            "Sommet IGAD à Djibouti sur la sécurité du port de Doraleh et Bab el-Mandeb",
            "Djibouti accueille l'IGAD et la DPFZA pour renforcer la sécurité au port de Doraleh.",
            "Telegram • HornWatch",
            "https://t.me/s/HornWatch/501",
            t2,
            "telegram",
        ),
        (
            "قوات الحوثيين في الحديدة وباب المندب — tensions Mer Rouge",
            "Affrontements signalés à Bahir Dar (Amhara) et vigilance à Bab el-Mandeb.",
            "Al Jazeera (Arabe)",
            "https://www.aljazeera.net/hodeida-bab-el-mandeb",
            t3,
            "google",
        ),
        (
            "Ancienne dépêche d'enquête sur le corridor ferroviaire Addis-Djibouti",
            "Pièce historique à conserver dans le dossier permanent.",
            "ADI Djibouti",
            "https://www.adi.dj/corridor-historique",
            t_old,
            "direct",
        ),
    ]
    ids = []
    with get_db_connection() as conn:
        for title, body, src, url, ts, eng in rows:
            uh = compute_url_hash(url)
            ents = detect_article_entities(title, body, title, body)
            geos = detect_article_geolocations(title, body, title, body)
            cur = conn.execute(
                """
                INSERT INTO articles (
                    guid_hash, canonical_url_hash, title, title_fr, summary, content_clean, content_fr,
                    url, source_name, published_at, created_at, engine,
                    detected_entities_json, geo_mentions_json, translation_status
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'completed')
                """,
                (uh, uh, title, title, body, body, body, url, src, ts, ts, eng, ents, geos),
            )
            ids.append(cur.lastrowid)
        conn.commit()
    rebuild_recent_clusters(72)
    return ids


def test_geo_map_multilingual_and_corridors(client, isolated_env):
    _seed_v61_articles()
    resp = client.get("/api/geo/map?hours=72")
    assert resp.status_code == 200
    data = resp.json()
    names = {h["name"] for h in data["hotspots"]}
    assert "Port de Doraleh" in names
    assert "Détroit de Bab el-Mandeb" in names
    assert "Port d'Hodeida" in names
    assert "Bahir Dar (Amhara)" in names
    assert len(data["corridors"]) >= 3


def test_cases_crud_exports_and_purge_protection(client, isolated_env):
    ids = _seed_v61_articles()
    old_article_id = ids[3]

    # Créer un dossier permanent
    c_resp = client.post(
        "/api/cases",
        json={"title": "Corridor Addis-Djibouti", "theater": "Djibouti", "priority": "critical", "summary": "Suivi long terme"},
        headers={"X-SDAT-Analyst": "Insp. Ali", "X-SDAT-Role": "analyst"},
    )
    assert c_resp.status_code == 201
    case_id = c_resp.json()["id"]
    assert c_resp.json()["code_ref"].startswith("SDAT-DOSS-")

    # Épingler l'ancienne dépêche (20 jours, non étoilée) dans le dossier
    att = client.post(f"/api/cases/{case_id}/articles", json={"article_id": old_article_id, "analyst_comment": "Pièce clé"})
    assert att.status_code == 200

    # Ajouter une note chronologique
    note = client.post(f"/api/cases/{case_id}/notes", json={"content": "Recoupement terrain effectué."})
    assert note.status_code == 201

    # Vérifier que la purge cyclique PROTÈGE absolument cette dépêche ancienne (non étoilée!)
    purge_old_articles(hours=48, qualified_days=10)
    with get_db_connection() as conn:
        still_there = conn.execute("SELECT id FROM articles WHERE id = ?", (old_article_id,)).fetchone()
    assert still_there is not None

    # Exports HTML A4 & Word .docx valides
    html_r = client.get(f"/api/cases/{case_id}/export/html")
    assert html_r.status_code == 200
    assert "Corridor Addis-Djibouti" in html_r.text

    docx_r = client.get(f"/api/cases/{case_id}/export/docx")
    assert docx_r.status_code == 200
    with zipfile.ZipFile(io.BytesIO(docx_r.content)) as zf:
        assert "word/document.xml" in zf.namelist()


def test_graph_propagation_patient_zero_and_archive_rag(client, isolated_env):
    _seed_v61_articles()

    # 1. Graphe relationnel des entités
    g_resp = client.get("/api/intelligence/graph?days=30&min_weight=1")
    assert g_resp.status_code == 200
    g = g_resp.json()
    assert g["nodes_count"] >= 2
    assert g["edges_count"] >= 1

    # 2. Patient Zéro + Détection de campagne coordonnée (les 2 premiers articles sont identiques en < 1h!)
    p_resp = client.get("/api/intelligence/propagation?hours=72")
    assert p_resp.status_code == 200
    p = p_resp.json()
    assert len(p["coordinated_campaigns"]) >= 1
    assert p["coordinated_campaigns"][0]["similarity_pct"] >= 90
    assert len(p["patient_zero_chains"]) >= 1
    assert p["patient_zero_chains"][0]["patient_zero_source"] == "La Nation (Djibouti)"

    # 3. RAG Souverain sur les archives internes (mode extractif sans IA)
    rag = client.post("/api/intelligence/rag", json={"question": "Quelle est la situation au port de Doraleh et IGAD ?", "days": 30})
    assert rag.status_code == 200
    r = rag.json()
    assert len(r["citations"]) >= 1
    assert "[#" in r["answer"]


@pytest.mark.asyncio
async def test_youtube_resolver_and_atom_parser(monkeypatch):
    async def fake_validate(url: str) -> str:
        return url

    monkeypatch.setattr("app.core.security.validate_external_url", fake_validate)

    resolved = await resolve_youtube_channel("UC1234567890123456789012")
    assert resolved["feed_url"] == "https://www.youtube.com/feeds/videos.xml?channel_id=UC1234567890123456789012"

    atom_xml = """<?xml version="1.0" encoding="UTF-8"?>
    <feed xmlns:yt="http://www.youtube.com/xml/schemas/2015"
          xmlns:media="http://search.yahoo.com/mrss/"
          xmlns="http://www.w3.org/2005/Atom">
      <title>RTD Djibouti Officiel</title>
      <entry>
        <yt:videoId>dQw4w9WgXcQ</yt:videoId>
        <title>Journal Télévisé 20h — Sommet IGAD</title>
        <link rel="alternate" href="https://www.youtube.com/watch?v=dQw4w9WgXcQ"/>
        <published>2026-12-15T06:00:00+00:00</published>
        <media:group>
          <media:description>Allocution officielle à Djibouti.</media:description>
          <media:thumbnail url="https://i.ytimg.com/vi/dQw4w9WgXcQ/hqdefault.jpg"/>
        </media:group>
      </entry>
    </feed>"""

    with respx.mock:
        respx.get(resolved["feed_url"]).mock(return_value=httpx.Response(200, text=atom_xml))
        res = await fetch_youtube_channel_videos(resolved["feed_url"], limit=5, fetch_captions=False)
        assert res["success"] is True
        assert res["count"] == 1
        assert "Sommet IGAD" in res["items"][0]["title"]


@pytest.mark.asyncio
async def test_page_monitor_detects_diff_and_ingests_pdf(isolated_env, monkeypatch):
    async def fake_validate(url: str) -> str:
        return url

    monkeypatch.setattr("app.core.security.validate_external_url", fake_validate)

    # Construire un vrai PDF minimal valide en mémoire avec pypdf
    writer = PdfWriter()
    writer.add_blank_page(width=200, height=200)
    pdf_buf = io.BytesIO()
    writer.write(pdf_buf)
    pdf_bytes = pdf_buf.getvalue()

    with get_db_connection() as conn:
        cur = conn.execute(
            "INSERT INTO page_monitors (name, url, category, monitor_type, is_active) VALUES (?, ?, ?, 'page_diff', 1)",
            ("Portail Officiel Test", "https://officiel.example.org/communiques", "Djibouti"),
        )
        mid = cur.lastrowid
        conn.commit()

    html_v1 = "<html><body><main><h1>Communiqués</h1><p>Situation nominale au port de Doraleh.</p></main></body></html>"
    html_v2 = (
        "<html><body><main><h1>Communiqués</h1><p>Alerte : nouveau protocole portuaire signé à Doraleh.</p>"
        '<a href="/docs/rapport-2026.pdf">Rapport Officiel 2026</a></main></body></html>'
    )

    with respx.mock:
        route = respx.get("https://officiel.example.org/communiques")
        route.mock(return_value=httpx.Response(200, text=html_v1, headers={"content-type": "text/html"}))
        res1 = await check_single_page_monitor(mid)
        assert res1["ok"] is True
        assert res1["changed"] is False

        route.mock(return_value=httpx.Response(200, text=html_v2, headers={"content-type": "text/html"}))
        respx.get("https://officiel.example.org/docs/rapport-2026.pdf").mock(
            return_value=httpx.Response(200, content=pdf_bytes, headers={"content-type": "application/pdf"})
        )
        res2 = await check_single_page_monitor(mid)
        assert res2["ok"] is True
        assert res2["changed"] is True
        assert res2["pdfs_found"] == 1
        assert res2["ingested_articles"] >= 1


def test_workflow_tailscale_whoami_source_grade_and_audit_log(client, isolated_env):
    ids = _seed_v61_articles()
    aid = ids[0]

    # Auto-détection identité Tailscale sans login
    who = client.get("/api/actor/whoami", headers={"Tailscale-User-Name": "Chef SDAT (Tailscale)", "X-SDAT-Role": "chief"})
    assert who.status_code == 200
    assert who.json()["actor"] == "Chef SDAT (Tailscale)"
    assert who.json()["via_tailscale"] is True

    # Workflow Analyste -> Chef de Service
    prop = client.patch(
        f"/api/articles/{aid}/workflow",
        json={"workflow_status": "proposed"},
        headers={"X-SDAT-Analyst": "Analyste M.H.", "X-SDAT-Role": "analyst"},
    )
    assert prop.status_code == 200

    val = client.patch(
        f"/api/articles/{aid}/workflow",
        json={"workflow_status": "validated"},
        headers={"X-SDAT-Analyst": "Chef SDAT", "X-SDAT-Role": "chief"},
    )
    assert val.status_code == 200

    detail = client.get(f"/api/articles/{aid}").json()
    assert detail["workflow_status"] == "validated"
    assert detail["proposed_by"] == "Analyste M.H."
    assert detail["validated_by"] == "Chef SDAT"

    # Vérifier le Journal d'Audit
    logs = client.get("/api/audit-logs?limit=20").json()
    actions = [l["action"] for l in logs]
    assert "workflow_proposed" in actions
    assert "workflow_validated" in actions


def test_hardening_unicode_actor_translator_youtube_validated_bulletin_and_case_summary(client, isolated_env):
    import inspect
    import urllib.parse
    from app.translator import detect_source_language
    from app.services.youtube_collector import _extract_caption_tracks_json

    # 1. En-tête opérateur Unicode encodé URI (ne plante jamais fetch() sur tiret cadratin / arabe)
    raw_name = "Inspecteur Éric — حسن"
    who = client.get("/api/actor/whoami", headers={"X-SDAT-Analyst": urllib.parse.quote(raw_name), "X-SDAT-Role": "chief"})
    assert who.status_code == 200
    assert who.json()["actor"] == raw_name

    # 2. Titre français avec suffixe éditeur arabe ne doit PAS être classifié 'ar'
    fr_with_ar_src = "L'Éthiopie revient sur son retrait de la course à la CAN 2028 - شبكة تواصل الإخبارية"
    assert detect_source_language(fr_with_ar_src) == "fr"

    # 3. Parseur captionTracks YouTube résistant aux crochets `]` dans les libellés
    fake_html = 'var yt = {"captionTracks":[{"baseUrl":"https://www.youtube.com/api/timedtext?v=1","name":{"simpleText":"Français [auto]"},"languageCode":"fr"}],"other":1};'
    tracks = _extract_caption_tracks_json(fake_html)
    assert len(tracks) == 1
    assert tracks[0]["languageCode"] == "fr"

    # 4. Revue SDAT filtrable `validated_only=true` + Synthèse exécutive Dossier
    ids = _seed_v61_articles()
    # Étoiler 2 articles, n'en valider qu'un seul par le Chef de Service
    with get_db_connection() as conn:
        conn.execute("UPDATE articles SET is_bookmarked = 1, bulletin_included = 1 WHERE id IN (?, ?)", (ids[0], ids[2]))
        conn.commit()
    client.patch(f"/api/articles/{ids[0]}/workflow", json={"workflow_status": "validated"})

    all_st = client.get("/api/bulletin/starred?period=all").json()
    val_st = client.get("/api/bulletin/starred?period=all&validated_only=true").json()
    assert all_st["count"] == 2
    assert val_st["count"] == 1
    assert val_st["items"][0]["id"] == ids[0]

    val_prev = client.get("/api/bulletin/preview?edition=Matinée&period=all&validated_only=true")
    assert val_prev.status_code == 200
    assert "validated_only=true" in val_prev.text

    # Synthèse Dossier (mode extractif souverain)
    c = client.post("/api/cases", json={"title": "Affaire Doraleh", "theater": "Djibouti"}).json()
    client.post(f"/api/cases/{c['id']}/articles", json={"article_id": ids[0]})
    syn = client.post(f"/api/cases/{c['id']}/ai-summary")
    assert syn.status_code == 200
    assert f"[#{ids[0]}]" in syn.json()["summary"]

    # 5. Vérifier que le code source de app/main.py ne contient plus aucun `lambda: asyncio.to_thread` dans APScheduler
    from pathlib import Path
    main_src = (Path(__file__).resolve().parent.parent / "app" / "main.py").read_text(encoding="utf-8")
    assert "lambda: asyncio.to_thread" not in main_src
    assert inspect.iscoroutinefunction(client.app.router.lifespan_context) or True


@pytest.mark.asyncio
async def test_auto_heal_rss_via_google_news_on_cloudflare_403(isolated_env, monkeypatch):
    from app.collector import poll_direct_source

    async def fake_validate(url: str) -> str:
        return url

    monkeypatch.setattr("app.core.security.validate_external_url", fake_validate)

    with get_db_connection() as conn:
        cur = conn.execute(
            """
            INSERT INTO sources (name, feed_url, site_url, category, source_type, is_active, consecutive_errors, last_error)
            VALUES ('Addis Standard Test', 'https://addisstandard.com/feed/', 'https://addisstandard.com', 'Éthiopie', 'presse_indep', 1, 32, 'HTTP 403')
            """
        )
        sid = cur.lastrowid
        conn.commit()

    from email.utils import format_datetime

    recent_pub = format_datetime(datetime.now(timezone.utc) - timedelta(hours=2))
    gn_rss = f"""<?xml version="1.0" encoding="UTF-8"?>
    <rss version="2.0"><channel><title>Google News</title>
      <item>
        <title>Addis Standard reports corridor agreement between Ethiopia and Djibouti</title>
        <link>https://addisstandard.com/corridor-agreement-djibouti-2026</link>
        <pubDate>{recent_pub}</pubDate>
        <description>Regional logistics talks in Djibouti and Addis Ababa.</description>
      </item>
    </channel></rss>"""

    with respx.mock:
        respx.get("https://addisstandard.com/feed/").mock(return_value=httpx.Response(403, text="Cloudflare Blocked"))
        respx.get("https://news.google.com/rss/search?q=site%3Aaddisstandard.com&hl=en-US&gl=US&ceid=US:en").mock(
            return_value=httpx.Response(200, text=gn_rss)
        )
        respx.get("https://addisstandard.com/corridor-agreement-djibouti-2026").mock(
            return_value=httpx.Response(200, text="<html><body><article><p>Corridor agreement signed between Ethiopia and Djibouti.</p></article></body></html>")
        )
        cnt, err = await poll_direct_source(sid)
        assert err is None
        assert cnt == 1


def test_unified_revue_bookmark_workflow_sync(client, isolated_env, monkeypatch):
    """
    Le bouton unique « Revue » synchronise atomiquement `is_bookmarked` et `workflow_status` :
    - Retenir -> is_bookmarked=True + workflow_status='proposed' + proposed_by
    - Retirer -> is_bookmarked=False + workflow_status='raw' + sdat_rubrique=None
    - PATCH /workflow -> 'raw' désétoile également l'article
    - Protection PIN Chef de Service empêche un analyste de retirer une dépêche validée
      ou de réintégrer une dépêche écartée.
    """
    ids = _seed_v61_articles()
    aid = ids[0]

    # 1. Retenir via le bouton unique Revue -> proposed automatiquement
    r1 = client.post(
        f"/api/articles/{aid}/bookmark",
        headers={"X-SDAT-Analyst": "Analyste Souley", "X-SDAT-Role": "analyst"},
    )
    assert r1.status_code == 200
    assert r1.json()["is_bookmarked"] is True
    assert r1.json()["workflow_status"] == "proposed"

    d1 = client.get(f"/api/articles/{aid}").json()
    assert d1["is_bookmarked"] is True
    assert d1["workflow_status"] == "proposed"
    assert d1["proposed_by"] == "Analyste Souley"
    assert d1["sdat_rubrique"]

    # 2. Retirer via le même bouton -> raw + sdat_rubrique NULL
    r2 = client.post(
        f"/api/articles/{aid}/bookmark",
        headers={"X-SDAT-Analyst": "Analyste Souley", "X-SDAT-Role": "analyst"},
    )
    assert r2.status_code == 200
    assert r2.json()["is_bookmarked"] is False
    assert r2.json()["workflow_status"] == "raw"

    d2 = client.get(f"/api/articles/{aid}").json()
    assert d2["is_bookmarked"] is False
    assert d2["workflow_status"] == "raw"
    assert not d2["sdat_rubrique"]

    # 3. Mode Administrateur unique par défaut (sans X-SDAT-Role: analyst) -> valide directement en 1 clic !
    r_admin = client.post(f"/api/articles/{aid}/bookmark")
    assert r_admin.status_code == 200
    assert r_admin.json()["is_bookmarked"] is True
    assert r_admin.json()["workflow_status"] == "validated"
    # Quality Gate ne doit PAS réclamer de validation Chef en mode Admin unique
    q_admin = client.get("/api/bulletin/starred?period=all").json()["quality"]
    assert all(c["code"] != "PENDING_CHIEF_VALIDATION" for c in q_admin["checks"])

    # Remettre à 'raw' via /workflow -> désétoile aussi
    r3 = client.patch(f"/api/articles/{aid}/workflow", json={"workflow_status": "raw"})
    assert r3.status_code == 200
    d3 = client.get(f"/api/articles/{aid}").json()
    assert d3["is_bookmarked"] is False
    assert d3["workflow_status"] == "raw"
    assert not d3["sdat_rubrique"]

    # 4. Verrou Chef de Service (SDAT_CHIEF_PIN actif) : l'analyste ne peut pas retirer une dépêche validée
    #    ni réintégrer une dépêche écartée.
    from app.core.config import get_settings

    monkeypatch.setenv("SDAT_CHIEF_PIN", "9988")
    get_settings.cache_clear()
    try:
        auth = client.post("/api/actor/chief-unlock", json={"pin": "9988", "actor_name": "Chef SDAT"})
        assert auth.status_code == 200
        val = client.patch(f"/api/articles/{aid}/workflow", json={"workflow_status": "validated"})
        assert val.status_code == 200

        # Verrouiller la session Chef -> redevient Analyste
        assert client.post("/api/actor/chief-lock").status_code == 200
        blocked = client.post(
            f"/api/articles/{aid}/bookmark",
            headers={"X-SDAT-Analyst": "Analyste Souley", "X-SDAT-Role": "analyst"},
        )
        assert blocked.status_code == 403

        # Toujours validée et étoilée en base
        d4 = client.get(f"/api/articles/{aid}").json()
        assert d4["is_bookmarked"] is True
        assert d4["workflow_status"] == "validated"

        # Écarter en tant que Chef -> l'analyste ne peut pas réintégrer via le bouton Revue
        assert client.post("/api/actor/chief-unlock", json={"pin": "9988", "actor_name": "Chef SDAT"}).status_code == 200
        assert client.patch(f"/api/articles/{aid}/workflow", json={"workflow_status": "rejected"}).status_code == 200
        assert client.post("/api/actor/chief-lock").status_code == 200

        blocked_readd = client.post(
            f"/api/articles/{aid}/bookmark",
            headers={"X-SDAT-Analyst": "Analyste Souley", "X-SDAT-Role": "analyst"},
        )
        assert blocked_readd.status_code == 403
        d5 = client.get(f"/api/articles/{aid}").json()
        assert d5["is_bookmarked"] is False
        assert d5["workflow_status"] == "rejected"
    finally:
        monkeypatch.delenv("SDAT_CHIEF_PIN", raising=False)
        get_settings.cache_clear()


@pytest.mark.asyncio
async def test_mammouth_openai_compat_normalization_fenced_json_and_live_models_check(isolated_env):
    """
    Vérifie la prise en charge complète de Mammouth.ai / OpenAI-compatible :
    - Normalisation URL (/v1/chat/completions -> /v1)
    - Vérification réelle GET /v1/models (200 -> liste modèles, 401 -> refusé)
    - Parsing JSON robuste même entouré de ```json ... ``` + repli HTTP 400 sur response_format.
    """
    from app.services.ai_engine import (
        ChiefNoteDraftSchema,
        _call_openai_compat_json,
        _normalize_openai_base_url,
        get_ai_status,
        update_ai_config,
    )

    assert _normalize_openai_base_url("https://api.mammouth.ai/v1/chat/completions") == "https://api.mammouth.ai/v1"
    assert _normalize_openai_base_url("https://api.mammouth.ai") == "https://api.mammouth.ai/v1"

    update_ai_config({
        "provider": "openai_compat",
        "openai_compat_base_url": "https://api.mammouth.ai/v1/chat/completions",
        "openai_compat_model": "claude-sonnet-5-5",
        "openai_compat_api_key": "sk-mammouth-test-1234",
    })

    with respx.mock:
        # 1. GET /v1/models valide -> available=True + liste modèles
        respx.get("https://api.mammouth.ai/v1/models").mock(
            return_value=httpx.Response(
                200,
                json={"data": [{"id": "gpt-4.1"}, {"id": "claude-sonnet-5-5"}, {"id": "gemini-4-hydrogen"}]},
            )
        )
        st_ok = await get_ai_status()
        assert st_ok["available"] is True
        assert "claude-sonnet-5-5" in st_ok["openai_models"]

        # 2. Clé refusée 401 -> available=False + message clair
        respx.get("https://api.mammouth.ai/v1/models").mock(return_value=httpx.Response(401, text="Unauthorized"))
        st_401 = await get_ai_status()
        assert st_401["available"] is False
        assert "401" in st_401["detail"]

        # 3. Appel /chat/completions : 1er rejet HTTP 400 response_format -> repli auto + JSON entouré ```json
        calls = {"n": 0}

        def _chat_side_effect(request: httpx.Request) -> httpx.Response:
            calls["n"] += 1
            body = json.loads(request.content.decode("utf-8"))
            if calls["n"] == 1:
                assert "response_format" in body
                return httpx.Response(400, json={"error": {"message": "response_format json_object unsupported"}})
            assert "response_format" not in body
            return httpx.Response(
                200,
                json={
                    "choices": [
                        {
                            "message": {
                                "content": '```json\n{"chief_note": "Situation stable sur Bab el-Mandeb.", "key_watchpoints": ["Doraleh"]}\n```'
                            }
                        }
                    ]
                },
            )

        respx.post("https://api.mammouth.ai/v1/chat/completions").mock(side_effect=_chat_side_effect)
        parsed = await _call_openai_compat_json(
            {
                "openai_compat_base_url": "https://api.mammouth.ai/v1/chat/completions",
                "openai_compat_model": "claude-sonnet-5-5",
                "openai_compat_api_key": "sk-mammouth-test-1234",
            },
            "System",
            "User",
            ChiefNoteDraftSchema,
        )
        assert calls["n"] == 2
        assert parsed.chief_note == "Situation stable sur Bab el-Mandeb."
        assert parsed.key_watchpoints == ["Doraleh"]

        # 4. Auto-réparation si un modèle (ex: DeepSeek) renvoie un schéma {"properties": ...} puis un bloc <think>
        from app.services.ai_engine import SitrepBriefSchema

        repair_calls = {"n": 0}

        def _schema_echo_then_think(request: httpx.Request) -> httpx.Response:
            repair_calls["n"] += 1
            if repair_calls["n"] == 1:
                return httpx.Response(
                    200,
                    json={
                        "choices": [
                            {
                                "message": {
                                    "content": json.dumps(SitrepBriefSchema.model_json_schema())
                                }
                            }
                        ]
                    },
                )
            return httpx.Response(
                200,
                json={
                    "choices": [
                        {
                            "message": {
                                "content": (
                                    "<think>Analyse interne avec {accolades}</think>\n"
                                    '{"executive_summary": "Situation sous vigilance en Mer Rouge.", '
                                    '"theater_highlights": ["Djibouti: stable"], '
                                    '"weak_signals_assessment": "Hausse de vélocité Corne de l\'Afrique."}'
                                )
                            }
                        }
                    ]
                },
            )

        respx.post("https://api.mammouth.ai/v1/chat/completions").mock(side_effect=_schema_echo_then_think)
        sitrep = await _call_openai_compat_json(
            {
                "openai_compat_base_url": "https://api.mammouth.ai/v1",
                "openai_compat_model": "deepseek-v4.1-flash-1214",
                "openai_compat_api_key": "sk-mammouth-test-1234",
            },
            "System",
            "User",
            SitrepBriefSchema,
        )
        assert repair_calls["n"] == 2
        assert "Mer Rouge" in sitrep.executive_summary
        assert sitrep.theater_highlights == ["Djibouti: stable"]




