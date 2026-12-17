"""
Tests E2E bout-en-bout des routes OpenVeille V6 :
- SPA React compilée servie sur / et /assets/
- Contrats OpenAPI (100 % des routes appelées par frontend/src existent dans le backend)
- Parcours complet : Web Feed, FTS5, Fiche A4, SITREP + clusters, Fiche Cible,
  Revue SDAT V6 (Quality Gate, aperçu A4, export DOCX OOXML valide, archive + comparateur),
  IA hybride, notifications & Digest EAT.
"""

import re
import zipfile
from io import BytesIO
from pathlib import Path

from app.database import get_db_connection
from app.entity_engine import detect_article_entities
from app.main import app as fastapi_app
from app.services.clustering import rebuild_recent_clusters
from app.services.dedup import compute_url_hash


def test_frontend_api_contract_matches_backend_openapi():
    """Vérifie que chaque endpoint /api/... référencé par le frontend React existe dans OpenAPI."""
    openapi_paths = fastapi_app.openapi()["paths"]
    frontend_src = Path(__file__).resolve().parent.parent / "frontend" / "src"
    src_files = list(frontend_src.rglob("*.ts")) + list(frontend_src.rglob("*.tsx"))
    assert len(src_files) > 10

    missing = []
    checked = 0
    for f in src_files:
        txt = f.read_text(encoding="utf-8")
        for m in re.finditer(r'["\'`](/api/[^"\'`?]+)', txt):
            u = re.sub(r"\$\{buildQuery\([^)]*\)\}$", "", m.group(1))
            norm = re.sub(r"\$\{[^}]+\}", "{param}", u)
            pat = "^" + re.escape(norm).replace(r"\{param\}", r"\{[^}]+\}") + "$"
            checked += 1
            if not any(re.match(pat, p) for p in openapi_paths):
                missing.append((f.name, u))

    assert checked >= 60
    assert missing == [], f"Endpoints frontend absents du backend: {missing}"


def test_full_v6_api_and_spa_e2e_flow(client, isolated_env, monkeypatch):
    async def _noop_poll(source_id: int):
        return 0, None

    monkeypatch.setattr("app.routers.sources.poll_direct_source", _noop_poll)
    # 1. SPA React compilée servie sur /
    root = client.get("/")
    assert root.status_code == 200
    assert "text/html" in root.headers.get("content-type", "")
    assert "OpenVeille" in root.text

    # 2. Santé & statistiques
    health = client.get("/api/health")
    assert health.status_code == 200
    assert health.json()["status"] == "ok"

    stats = client.get("/api/stats")
    assert stats.status_code == 200
    assert "articles_24h" in stats.json()

    # 3. Absence totale d'UKMTO dans le répertoire d'entités, le catalogue et les règles par défaut
    entities_dir = client.get("/api/entities/directory?days=14")
    assert entities_dir.status_code == 200
    assert not any("ukmto" in (e.get("canonical_name") or "").lower() for e in entities_dir.json())

    catalog = client.get("/api/sources/catalog")
    assert catalog.status_code == 200
    assert not any("ukmto" in (c.get("name") or "").lower() for c in catalog.json())

    rules = client.get("/api/rules")
    assert rules.status_code == 200
    assert not any("ukmto" in (r.get("name") or "").lower() for r in rules.json())

    # 4. Créer une source Web Feed (sans RSS) et 2 dépêches corroborées + cluster
    wf = client.post(
        "/api/sources",
        json={
            "name": "Présidence Djibouti Web Feed",
            "feed_url": "https://www.presidence.dj/actualites",
            "category": "Djibouti",
            "source_type": "web_feed",
            "css_selector": "article h2 a",
        },
    )
    assert wf.status_code in (200, 201)

    with get_db_connection() as conn:
        for idx, (title, title_fr, src) in enumerate(
            [
                (
                    "Sommet IGAD à Djibouti sur la sécurité du port de Doraleh",
                    "Sommet IGAD à Djibouti sur la sécurité du port de Doraleh",
                    "La Nation",
                ),
                (
                    "IGAD summit in Djibouti focuses on Doraleh port security",
                    "Le sommet de l'IGAD à Djibouti porte sur la sécurité du port de Doraleh",
                    "Horn Diplomat",
                ),
            ],
            start=1,
        ):
            url = f"https://example.org/igad-doraleh-{idx}"
            uhash = compute_url_hash(url)
            ents = detect_article_entities(title, title_fr, title_fr, title_fr)
            conn.execute(
                """
                INSERT INTO articles (
                    guid_hash, canonical_url_hash, title, title_fr, summary, content_clean, content_fr,
                    url, source_name, published_at, engine, is_bookmarked, sdat_rubrique,
                    reliability_score, detected_entities_json, translation_status
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, strftime('%Y-%m-%dT%H:%M:%SZ', 'now'), 'direct', 1,
                          'III. DIPLOMATIE, IGAD & RELATIONS BILATÉRALES', 'A1', ?, 'translated')
                """,
                (uhash, uhash, title, title_fr, title_fr, title_fr, title_fr, url, src, ents),
            )
        conn.commit()

    rebuild_recent_clusters(72)

    # 5. Flux articles + FTS5 + Détail + Fiche A4
    arts_resp = client.get("/api/articles?search=Doraleh&period=all")
    assert arts_resp.status_code == 200
    items = arts_resp.json()["items"]
    assert len(items) == 2
    first_id = items[0]["id"]

    detail = client.get(f"/api/articles/{first_id}")
    assert detail.status_code == 200
    assert detail.json()["reliability_score"] == "A1"

    fiche = client.get(f"/api/articles/{first_id}/fiche")
    assert fiche.status_code == 200
    assert "Doraleh" in fiche.text

    # 6. SITREP (tendances, clusters persistants, signaux faibles) & Fiche Cible
    sitrep = client.get("/api/sitrep?hours=48")
    assert sitrep.status_code == 200
    s_data = sitrep.json()
    assert "event_clusters" in s_data or "clusters" in s_data
    assert "trends" in s_data or "multiday_trends" in s_data

    dossier = client.get("/api/entities/IGAD/dossier?days=14")
    assert dossier.status_code == 200
    assert dossier.json()["canonical_name"] == "IGAD"
    assert dossier.json()["total_mentions"] >= 2

    # 7. Revue SDAT V6 : Quality Gate + Aperçu A4 + Export DOCX valide + Archive + Comparateur
    starred = client.get("/api/bulletin/starred?period=all")
    assert starred.status_code == 200
    st_data = starred.json()
    assert st_data["count"] == 2
    assert 0 <= st_data["quality"]["readiness_score"] <= 100
    assert st_data["quality"]["total_included"] == 2

    preview = client.get("/api/bulletin/preview?edition=Matinée&period=all")
    assert preview.status_code == 200
    assert "Doraleh" in preview.text

    docx_resp = client.get("/api/bulletin/export/docx?edition=Matinée&period=all")
    assert docx_resp.status_code == 200
    assert "wordprocessingml" in docx_resp.headers.get("content-type", "")
    with zipfile.ZipFile(BytesIO(docx_resp.content)) as zf:
        assert "word/document.xml" in zf.namelist()

    arch1 = client.post(
        "/api/bulletin/archive",
        json={
            "edition": "Matinée",
            "period_filter": "all",
            "density_mode": "complet",
            "chief_note": "Note édition 1",
            "unstar_after": False,
        },
    )
    assert arch1.status_code in (200, 201)
    arch1_id = arch1.json()["id"]

    # Vérifier que la preview d'archive pointe bien vers /api/bulletin/archives/{id}/docx et que le DOCX se télécharge
    arch_prev = client.get(f"/api/bulletin/archives/{arch1_id}/preview")
    assert arch_prev.status_code == 200
    assert f"/api/bulletin/archives/{arch1_id}/docx" in arch_prev.text

    arch_docx = client.get(f"/api/bulletin/archives/{arch1_id}/docx")
    assert arch_docx.status_code == 200
    with zipfile.ZipFile(BytesIO(arch_docx.content)) as zf:
        assert "word/document.xml" in zf.namelist()

    # 8. IA Hybride & Digest EAT
    ai_status = client.get("/api/ai/status")
    assert ai_status.status_code == 200
    assert ai_status.json()["provider"] == "disabled"

    digest = client.get("/api/notifications/digest-settings")
    assert digest.status_code == 200
    assert digest.json()["hour_eat"] == 7

    upd_digest = client.put(
        "/api/notifications/digest-settings",
        json={"enabled": True, "hour_eat": 6, "edition": "Matinée", "period_filter": "24h", "include_docx": True},
    )
    assert upd_digest.status_code == 200
    assert client.get("/api/notifications/digest-settings").json()["hour_eat"] == 6
