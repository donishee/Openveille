"""
Tests automatisés Phase 3 — Priorité ⭐⭐ (OpenVeille V6.3) :
- T3.1 : SITREP Automatique du Matin (PNG Pillow signature, accents FR, SVG HTML anti-XSS,
         sendPhoto Telegram, idempotence anti-doublon sur la même sitrep_date_eat, réglages dynamiques)
- T3.2 : Rapport Mensuel d'Activité Word (.docx) + Excel (.xlsx 6 onglets) + exactitude mathématique
         `purged + live` après 3 exécutions successives de `purge_old_articles()` (zéro perte, zéro double-comptage)
- T3.3 : Manifeste PWA, exclusions cache strictes Service Worker (`/api/cases`, `/api/audit-logs`), CSP `worker-src`
"""

from __future__ import annotations

import io
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import AsyncMock, patch

import pytest
from docx import Document
from openpyxl import load_workbook

from app.database import get_db_connection, purge_old_articles, utc_now_iso
from app.services.geo_engine import detect_article_geolocations
from app.services.sitrep_scheduler import generate_and_dispatch_morning_sitrep


@pytest.mark.asyncio
async def test_t31_morning_sitrep_png_xss_telegram_photo_and_idempotence(client, isolated_env):
    now = utc_now_iso()
    geo_json = detect_article_geolocations("Djibouti et Détroit de Bab-el-Mandeb", "Port de Doraleh et Mer Rouge.")

    with get_db_connection() as conn:
        conn.execute(
            """
            INSERT INTO articles (guid_hash, title, url, source_name, published_at, summary,
                                  geo_mentions_json, engine, is_bookmarked, created_at)
            VALUES ('sitrep_xss_1', 'Alerte Djibouti <script>alert(1)</script> Bab-el-Mandeb',
                    'https://example.org/sitrep-1', 'La Nation', ?, 'Résumé tactique.', ?, 'direct', 1, ?)
            """,
            (now, geo_json, now),
        )
        # Canal abonné SITREP Matinal (`trigger_sitrep = 1`)
        conn.execute(
            """
            INSERT INTO notification_channels (name, channel_type, config_json, is_active, trigger_priority, trigger_digest, trigger_sitrep)
            VALUES ('TG SITREP 07h', 'telegram', ?, 1, 0, 0, 1)
            """,
            (json.dumps({"bot_token": "12345:TEST_TOKEN", "chat_id": "-100777"}),),
        )
        conn.commit()

    # 1. Réglages dynamiques SITREP Matinal
    r_put = client.put("/api/sitrep/morning/settings", json={"enabled": True, "hour_eat": 7, "period_hours": 24})
    assert r_put.status_code == 200
    assert client.get("/api/sitrep/morning/settings").json()["hour_eat"] == 7

    # 2. Génération & diffusion Telegram (sendPhoto PNG + sendMessage HTML strict)
    sent_photos = []
    sent_texts = []

    async def _fake_photo(token, chat_id, png_bytes, caption_html="", filename=""):
        sent_photos.append((png_bytes, caption_html))
        return True, "photo ok"

    async def _fake_msg(token, chat_id, text_html):
        sent_texts.append(text_html)
        return True, "msg ok"

    with (
        patch("app.services.notifier.send_telegram_photo", new=AsyncMock(side_effect=_fake_photo)),
        patch("app.services.notifier.send_telegram_message", new=AsyncMock(side_effect=_fake_msg)),
    ):
        r_gen = client.post("/api/sitrep/morning/generate-now?force=true&dispatch=true&period_hours=24")
        assert r_gen.status_code == 200
        gen = r_gen.json()
        assert gen["skipped"] is False
        assert gen["sent_channels_count"] == 1
        ed_id = gen["id"]

        assert len(sent_photos) == 1
        assert sent_photos[0][0].startswith(b"\x89PNG\r\n\x1a\n")
        assert len(sent_texts) == 1
        assert "<h3>" not in sent_texts[0]
        assert "<script>" not in sent_texts[0]

        # 3. Idempotence : un second appel planifié (`force=False`) le même jour ne renvoie rien !
        dup = await generate_and_dispatch_morning_sitrep(force=False, period_hours=24, dispatch=True)
        assert dup["skipped"] is True
        assert len(sent_photos) == 1

    # 4. Vérifier endpoints HTML A4 (anti-XSS) et PNG
    r_html = client.get(f"/api/sitrep/morning/{ed_id}/html")
    assert r_html.status_code == 200
    assert "<script>alert(1)</script>" not in r_html.text
    assert "<svg" in r_html.text

    r_png = client.get(f"/api/sitrep/morning/{ed_id}/map.png")
    assert r_png.status_code == 200
    assert r_png.content.startswith(b"\x89PNG\r\n\x1a\n")

    archives = client.get("/api/sitrep/morning/archives").json()
    assert len(archives) == 1
    assert archives[0]["id"] == ed_id


def test_t32_monthly_report_exact_after_multiple_purges_and_valid_docx_xlsx(client, isolated_env):
    # Utiliser un mois dédié fixe (ex. 2026-10) pour garantir des articles vieux (>48h) et un test déterministe
    test_month = "2026-10"
    ent_json = json.dumps([{"name": "Djibouti", "category": "Pays", "color": "#3b82f6"}])

    with get_db_connection() as conn:
        # 3 articles non étoilés dans 2026-10 (seront purgés) + 2 articles étoilés (resteront vivants) = 5 EXACT
        for i in range(3):
            pub = f"2026-10-0{i + 1}T10:00:00+00:00"
            conn.execute(
                """
                INSERT INTO articles (guid_hash, title, url, source_name, keyword_term, published_at,
                                      detected_entities_json, is_bookmarked, engine, translation_status, created_at)
                VALUES (?, ?, ?, 'RFI Afrique', 'Djibouti', ?, ?, 0, 'direct', 'completed', ?)
                """,
                (f"m_purged_{i}", f"Dépêche purgée {i}", f"https://example.org/mp/{i}", pub, ent_json, pub),
            )
        for i in range(2):
            pub = f"2026-10-1{i + 1}T12:00:00+00:00"
            conn.execute(
                """
                INSERT INTO articles (guid_hash, title, url, source_name, keyword_term, published_at,
                                      detected_entities_json, is_bookmarked, engine, workflow_status, created_at)
                VALUES (?, ?, ?, 'La Nation Djibouti', 'Djibouti', ?, ?, 1, 'direct', 'validated', ?)
                """,
                (f"m_live_{i}", f"Dépêche étoilée {i}", f"https://example.org/ml/{i}", pub, ent_json, pub),
            )
        conn.commit()

    # Exécuter purge_old_articles() 3 fois de suite : les 3 bruts partent au 1er passage, 0 aux 2 suivants
    assert purge_old_articles(hours=48, qualified_days=10) == 3
    assert purge_old_articles(hours=48, qualified_days=10) == 0
    assert purge_old_articles(hours=48, qualified_days=10) == 0

    # Le bilan mensuel doit comptabiliser EXACTEMENT 5 articles (3 purgés + 2 vivants, zéro double-comptage)
    prev = client.get(f"/api/reports/monthly/preview?month={test_month}")
    assert prev.status_code == 200
    data = prev.json()
    assert data["kpis"]["total"] == 5
    assert data["kpis"]["translated"] == 3
    assert data["kpis"]["validated"] == 2
    dj_ent = next(e for e in data["entities"] if e["name"] == "Djibouti")
    assert dj_ent["total"] == 5

    # Export Word (.docx) valide lisible par python-docx
    r_docx = client.get(f"/api/reports/monthly/export/docx?month={test_month}")
    assert r_docx.status_code == 200
    assert "Rapport_Activite_SDAT_2026_10.docx" in r_docx.headers.get("content-disposition", "")
    doc = Document(io.BytesIO(r_docx.content))
    full_text = "\n".join(p.text for p in doc.paragraphs)
    assert "RAPPORT MENSUEL D'ACTIVITÉ — 2026-10" in full_text

    # Export Excel (.xlsx) valide lisible par openpyxl avec les 6 onglets attendus
    r_xlsx = client.get(f"/api/reports/monthly/export/xlsx?month={test_month}")
    assert r_xlsx.status_code == 200
    assert "Rapport_Activite_SDAT_2026_10.xlsx" in r_xlsx.headers.get("content-disposition", "")
    wb = load_workbook(io.BytesIO(r_xlsx.content))
    assert wb.sheetnames == [
        "Synthese_KPI",
        "Evolution_Journaliere",
        "Theatres_Themes",
        "Sources_Fiabilite",
        "Top_Cibles",
        "Revues_et_Dossiers",
    ]
    # Vérifier que la ligne "Dépêches collectées" vaut bien 5 dans Synthese_KPI
    ws1 = wb["Synthese_KPI"]
    kpi_rows = {ws1.cell(r, 1).value: ws1.cell(r, 2).value for r in range(2, ws1.max_row + 1)}
    assert kpi_rows["Dépêches collectées"] == 5


def test_t33_pwa_manifest_service_worker_exclusions_and_csp(client):
    root = Path(__file__).resolve().parent.parent
    manifest_path = root / "frontend" / "public" / "manifest.webmanifest"
    sw_path = root / "frontend" / "public" / "sw.js"

    assert manifest_path.is_file()
    mf = json.loads(manifest_path.read_text(encoding="utf-8"))
    assert mf["short_name"] == "OpenVeille"
    assert mf["display"] == "standalone"
    assert len(mf["icons"]) >= 3

    sw_code = sw_path.read_text(encoding="utf-8")
    for sensitive in ("/api/cases", "/api/audit-logs", "/api/notifications", "/api/actor", "/api/reports"):
        assert sensitive in sw_code, f"Le Service Worker doit exclure {sensitive} du cache !"

    # Vérifier la CSP FastAPI
    resp = client.get("/api/health")
    csp = resp.headers.get("content-security-policy", "")
    assert "worker-src 'self'" in csp
    assert "manifest-src 'self'" in csp
