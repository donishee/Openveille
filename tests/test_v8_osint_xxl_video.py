"""
Tests automatisés Suite OSINT XXL & Capture Vidéo Probatoire — OpenVeille V8.0 (Lots A, B, C & D).
100 % hors-ligne (yt-dlp, RDAP, DoH, Abuse.ch, Ransomware.live, Wayback et UN XML mockés).
"""

from __future__ import annotations

import io
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

import docx
import openpyxl

from app.core.security import SafeFetchResult
from app.database import SCHEMA_VERSION, get_db_connection
from app.services.video_archiver import _run_download_job_sync


def test_v8_schema_version_10_and_video_status(client, isolated_env):
    with get_db_connection() as conn:
        ver = conn.execute("PRAGMA user_version").fetchone()[0]
    assert SCHEMA_VERSION >= 10
    assert ver == SCHEMA_VERSION

    r = client.get("/api/videos/status")
    assert r.status_code == 200
    st = r.json()
    assert st["yt_dlp_installed"] is True
    assert st["ffmpeg_available"] is True


def test_lot_a_video_archiver_ssrf_probe_download_verify_and_delete(client, isolated_env, monkeypatch):
    # 1. Anti-SSRF sur probe et download
    assert client.post("/api/videos/probe", json={"url": "http://127.0.0.1:8080/vid.mp4"}).status_code == 403
    assert client.post("/api/videos/download", json={"url": "http://169.254.169.254/latest"}).status_code == 403

    async def _fake_validate(u: str) -> str:
        return u

    monkeypatch.setattr("app.services.video_archiver.validate_external_url", _fake_validate)

    # 2. Probe métadonnées TikTok mocké
    def _fake_extract(url: str, download: bool = False, extra_opts=None):
        if download and extra_opts:
            tmpl = str(extra_opts["outtmpl"])
            out_file = Path(tmpl.replace("%(ext)s", "mp4"))
            out_file.parent.mkdir(parents=True, exist_ok=True)
            out_file.write_bytes(b"\x00\x00\x00\x18ftypmp42FAKE_HD_VIDEO_PAYLOAD_1080P")
        return {
            "extractor": "TikTok",
            "title": "Déclaration terrain Corne de l'Afrique",
            "uploader": "osint_reporter",
            "upload_date": "20261219",
            "duration": 42.5,
            "width": 1080,
            "height": 1920,
            "thumbnail": "https://cdn.example.org/thumb.jpg",
            "formats": [{"height": 720}, {"height": 1080}],
        }

    monkeypatch.setattr("app.services.video_archiver._extract_info_sync", _fake_extract)

    r_probe = client.post("/api/videos/probe", json={"url": "https://www.tiktok.com/@osint_reporter/video/123456"})
    assert r_probe.status_code == 200
    pr = r_probe.json()
    assert pr["platform"] == "TikTok"
    assert pr["best_resolution"] == "1080p"

    # 3. Exécution directe du worker de téléchargement + vérifications stream/download/verify/certificate
    with get_db_connection() as conn:
        cur = conn.execute(
            """
            INSERT INTO video_archives (seal_code, source_url, platform, title, quality_mode, status, progress_pct, captured_by)
            VALUES ('VID-20261220-TEST01', 'https://www.tiktok.com/@osint_reporter/video/123456', 'TikTok', 'Capture', 'best_mp4', 'downloading', 5, 'Analyste SDAT')
            """
        )
        aid = int(cur.lastrowid)
        conn.commit()

    _run_download_job_sync(aid, "VID-20261220-TEST01", "https://www.tiktok.com/@osint_reporter/video/123456", "best_mp4", "Analyste SDAT", "analyst")

    vids = client.get("/api/videos").json()
    v = next(x for x in vids if x["id"] == aid)
    assert v["status"] == "completed"
    assert len(v["sha256"]) == 64
    assert "1080" in v["resolution_label"]

    assert client.post(f"/api/videos/{aid}/verify").json()["valid"] is True
    assert client.get(f"/api/videos/{aid}/stream").status_code == 200
    r_dl = client.get(f"/api/videos/{aid}/download")
    assert r_dl.status_code == 200
    assert b"FAKE_HD_VIDEO_PAYLOAD" in r_dl.content

    r_cert = client.get(f"/api/videos/{aid}/certificate")
    assert r_cert.status_code == 200
    assert v["sha256"] in r_cert.text

    # Altération du fichier sur disque -> détectée !
    mp4_file = Path(isolated_env["videos_dir"]) / "VID-20261220-TEST01.mp4"
    mp4_file.write_bytes(mp4_file.read_bytes() + b"TAMPER")
    assert client.post(f"/api/videos/{aid}/verify").json()["valid"] is False

    # Suppression propre
    assert client.delete(f"/api/videos/{aid}").status_code == 200
    assert not mp4_file.exists()


def test_lot_b_ioc_enricher_and_threat_feeds(client, monkeypatch):
    # Rejet IP privée
    assert client.post("/api/cyber/enrich", json={"ioc_type": "ipv4", "value": "192.168.1.10"}).status_code == 400

    recent_created = (datetime.now(timezone.utc) - timedelta(days=5)).isoformat()

    async def _fake_fetch(url, *args, **kwargs):
        if "cloudflare-dns.com" in url:
            return SafeFetchResult(url=url, status_code=200, headers={}, content=json.dumps({"Answer": [{"data": "185.220.101.4"}]}).encode())
        if "rdap.org/domain" in url:
            rdap = {"events": [{"eventAction": "registration", "eventDate": recent_created}], "status": ["active"]}
            return SafeFetchResult(url=url, status_code=200, headers={}, content=json.dumps(rdap).encode())
        if "urlhaus-api.abuse.ch" in url:
            return SafeFetchResult(url=url, status_code=200, headers={}, content=json.dumps({"query_status": "ok", "url_count": 3}).encode())
        if "ransomware.live" in url:
            victims = [
                {"victim": "Djibouti Regional Bank", "group": "lockbit3", "country": "DJ", "activity": "Finance", "description": "Data leak", "attackdate": "2026-12-18"},
                {"victim": "Acme Corp", "group": "akira", "country": "US", "activity": "Retail", "description": "Leak", "attackdate": "2026-12-18"},
            ]
            return SafeFetchResult(url=url, status_code=200, headers={}, content=json.dumps(victims).encode())
        if "openphish.com" in url:
            return SafeFetchResult(url=url, status_code=200, headers={}, content=b"http://bad-dj.xyz/login\n")
        if "feodotracker.abuse.ch" in url:
            feodo = 'first_seen_utc,dst_ip,dst_port,c2_status,last_online,malware\n2026-12-19 10:00:00,185.220.101.4,443,online,2026-12-19,QakBot\n'
            return SafeFetchResult(url=url, status_code=200, headers={}, content=feodo.encode())
        return SafeFetchResult(url=url, status_code=404, headers={}, content=b"")

    monkeypatch.setattr("app.services.cti_enrichment.safe_fetch", _fake_fetch)

    # Enrichissement domaine jeune + listé URLhaus -> critique
    r_enr = client.post("/api/cyber/enrich", json={"ioc_type": "auto", "value": "djib-login[.]xyz"})
    assert r_enr.status_code == 200
    enr = r_enr.json()
    assert enr["ioc_type"] == "domain"
    assert enr["risk_score"] >= 70
    assert enr["risk_level"] == "critical"
    assert enr["cached"] is False

    # 2e appel -> servi depuis le cache SQLite 24h
    r_cached = client.post("/api/cyber/enrich", json={"ioc_type": "auto", "value": "djib-login.xyz"})
    assert r_cached.json()["cached"] is True

    # Sync Threat Feeds (Ransomware.live DJ + URLhaus)
    r_sync = client.post("/api/cyber/threat-feeds/sync")
    assert r_sync.status_code == 200
    sdata = r_sync.json()
    assert sdata["ransomware_inserted"] == 2
    assert sdata["regional_hits"] == 1
    assert sdata["urlhaus_inserted"] >= 2

    # Vérifier que la victime DJ a bien généré une alerte surface critique
    alerts = client.get("/api/cyber/surface-alerts").json()["items"]
    assert any("Djibouti Regional Bank" in a["detail"] for a in alerts)


def test_lot_c_un_sanctions_xml_and_osint_pivot_and_correlation(client, monkeypatch):
    fake_un_xml = b"""<?xml version="1.0" encoding="UTF-8"?>
    <CONSOLIDATED_LIST>
      <INDIVIDUALS>
        <INDIVIDUAL>
          <DATAID>999001</DATAID>
          <REFERENCE_NUMBER>SOi.999</REFERENCE_NUMBER>
          <FIRST_NAME>AHMED</FIRST_NAME>
          <SECOND_NAME>UMAR</SECOND_NAME>
          <UN_LIST_TYPE>Somalia</UN_LIST_TYPE>
          <LISTED_ON>2016-05-01</LISTED_ON>
          <COMMENTS1>Chef operationnel Al-Shabaab.</COMMENTS1>
          <INDIVIDUAL_ALIAS><ALIAS_NAME>Abu Ubaidah</ALIAS_NAME></INDIVIDUAL_ALIAS>
        </INDIVIDUAL>
      </INDIVIDUALS>
      <ENTITIES>
        <ENTITY>
          <DATAID>999002</DATAID>
          <REFERENCE_NUMBER>SOe.001</REFERENCE_NUMBER>
          <FIRST_NAME>AL-SHABAAB</FIRST_NAME>
          <UN_LIST_TYPE>Somalia</UN_LIST_TYPE>
          <LISTED_ON>2010-04-12</LISTED_ON>
          <COMMENTS1>Groupe arme Somalie.</COMMENTS1>
          <ENTITY_ALIAS><ALIAS_NAME>Harakat al-Shabaab</ALIAS_NAME></ENTITY_ALIAS>
        </ENTITY>
      </ENTITIES>
    </CONSOLIDATED_LIST>"""

    async def _fake_fetch(url, *args, **kwargs):
        if "consolidated.xml" in url:
            return SafeFetchResult(url=url, status_code=200, headers={}, content=fake_un_xml)
        if "archive.org/wayback/available" in url:
            wb = {"archived_snapshots": {"closest": {"available": True, "url": "https://web.archive.org/web/20261201/https://djib.dj", "timestamp": "20261201000000", "status": "200"}}}
            return SafeFetchResult(url=url, status_code=200, headers={}, content=json.dumps(wb).encode())
        return SafeFetchResult(url=url, status_code=404, headers={}, content=b"")

    monkeypatch.setattr("app.services.sanctions_osint.safe_fetch", _fake_fetch)

    r_sync = client.post("/api/sanctions/sync")
    assert r_sync.status_code == 200
    assert r_sync.json()["synced"] == 2

    # Recherche offline par alias
    r_s = client.get("/api/sanctions", params={"q": "Abu Ubaidah"})
    assert r_s.status_code == 200
    assert any(x["external_id"] == "SOi.999" for x in r_s.json()["items"])

    # Criblage automatique des Cibles SDAT
    r_scr = client.get("/api/sanctions/screen-entities")
    assert r_scr.status_code == 200
    assert r_scr.json()["count"] >= 1

    # Pivot OSINT domaine + Wayback + Google Dorks
    r_piv = client.post("/api/osint/pivot", json={"query": "djiboutitelecom.dj"})
    assert r_piv.status_code == 200
    piv = r_piv.json()
    assert piv["detected_kind"] == "domain"
    assert piv["wayback"]["available"] is True
    assert len(piv["dorks"]) >= 3

    # Corrélation multi-dossiers
    r_cor = client.get("/api/cyber/correlation")
    assert r_cor.status_code == 200
    assert "cross_case_iocs" in r_cor.json()


def test_lot_d_office_docx_xlsx_forensics_and_solar_chronolocation(client):
    # 1. Fichier Word (.docx) avec auteur caché + CVE
    doc = docx.Document()
    doc.core_properties.author = "Inspecteur Inconnu"
    doc.core_properties.last_modified_by = "Editeur Externe"
    doc.add_paragraph("Rapport technique mentionnant CVE-2025-77777 et 185[.]220[.]101[.]44")
    doc_buf = io.BytesIO()
    doc.save(doc_buf)

    r_docx = client.post(
        "/api/cyber/forensics/inspect-file",
        files={"file": ("note_saisie.docx", doc_buf.getvalue(), "application/vnd.openxmlformats-officedocument.wordprocessingml.document")},
    )
    assert r_docx.status_code == 200
    drep = r_docx.json()
    assert drep["kind"] == "docx"
    assert drep["metadata"]["author"] == "Inspecteur Inconnu"
    assert any(ic["value_raw"] == "CVE-2025-77777" for ic in drep["iocs"])

    # 2. Fichier Excel (.xlsx) avec créateur
    wb = openpyxl.Workbook()
    wb.properties.creator = "Cellule Finance"
    ws = wb.active
    ws["A1"] = "Wallet suspect"
    ws["B1"] = "bc1qxy2kgdygjrsqtzq2n0yrf2493p83kkfjhx0wlh"
    x_buf = io.BytesIO()
    wb.save(x_buf)

    r_xlsx = client.post(
        "/api/cyber/forensics/inspect-file",
        files={"file": ("flux.xlsx", x_buf.getvalue(), "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")},
    )
    assert r_xlsx.status_code == 200
    xrep = r_xlsx.json()
    assert xrep["kind"] == "xlsx"
    assert xrep["metadata"]["author"] == "Cellule Finance"
    assert any(ic["ioc_type"] == "crypto_btc" for ic in xrep["iocs"])

    # 3. Chronolocalisation solaire 100 % offline (Djibouti midi vs minuit EAT)
    r_day = client.post("/api/cyber/forensics/solar", json={"lat": 11.5886, "lon": 43.1456, "datetime_iso": "2026-12-20T12:00:00+03:00"})
    assert r_day.status_code == 200
    assert r_day.json()["is_daylight"] is True
    assert r_day.json()["solar_elevation_deg"] > 40.0

    r_night = client.post("/api/cyber/forensics/solar", json={"lat": 11.5886, "lon": 43.1456, "datetime_iso": "2026-12-20T01:00:00+03:00"})
    assert r_night.status_code == 200
    assert r_night.json()["is_daylight"] is False
