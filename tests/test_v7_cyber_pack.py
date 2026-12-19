"""
Tests automatisés Pack Cyber SDAT — OpenVeille V7.0 (Lots 1, 2 & 3).
100 % hors-ligne (tous les appels externes CISA KEV, CERT-FR, crt.sh, proxy média sont mockés).
"""

from __future__ import annotations

import io
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

from PIL import Image
from pypdf import PdfWriter

from app.core.config import reload_settings
from app.core.security import SafeFetchResult
from app.database import (
    SCHEMA_VERSION,
    get_db_connection,
    purge_old_articles,
    record_audit_event,
)
from app.services.ai_engine import get_effective_ai_config, update_ai_config
from app.services.cti_engine import defang_indicator, extract_iocs_from_text
from app.services.forensics_meta import inspect_image_exif_bytes
from app.translator import get_effective_translation_config


def _make_jpeg_with_exif(
    make: str = "Canon",
    model: str = "EOS R5",
    software: str = "Adobe Photoshop 2025",
    dt_original: str = "2024:01:15 10:30:00",
    with_gps: bool = True,
) -> bytes:
    img = Image.new("RGB", (320, 200), (20, 60, 110))
    exif = Image.Exif()
    exif[271] = make  # Make
    exif[272] = model  # Model
    exif[305] = software  # Software
    exif[306] = dt_original  # DateTime
    if with_gps:
        # Djibouti approx: 11°35'20"N, 43°08'42"E (Pillow 11+ attend float/Fraction/IFDRational)
        exif[0x8825] = {
            1: "N",
            2: (11.0, 35.0, 20.0),
            3: "E",
            4: (43.0, 8.0, 42.0),
        }
    buf = io.BytesIO()
    img.save(buf, format="JPEG", quality=90, exif=exif)
    return buf.getvalue()


def _make_sample_pdf(author: str = "Bureau Cyber", text_hint: str = "") -> bytes:
    writer = PdfWriter()
    writer.add_blank_page(width=400, height=400)
    writer.add_metadata({
        "/Author": author,
        "/Creator": "LibreOffice Writer",
        "/Producer": "OpenVeille Test PDF",
        "/Title": f"Note technique {text_hint}",
    })
    buf = io.BytesIO()
    writer.write(buf)
    return buf.getvalue()


def _insert_article(
    guid: str,
    title: str,
    body: str,
    source_name: str = "Desk Cyber",
    days_ago: float = 0.0,
    local_image_path: str = "",
) -> int:
    dt = (datetime.now(timezone.utc) - timedelta(days=days_ago)).isoformat()
    with get_db_connection() as conn:
        cur = conn.execute(
            """
            INSERT INTO articles (
                guid_hash, title, url, source_name, published_at, summary, content_clean,
                local_image_path, engine, created_at
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'direct', ?)
            """,
            (
                guid,
                title,
                f"https://example.org/{guid}",
                source_name,
                dt,
                body[:280],
                body,
                local_image_path,
                dt,
            ),
        )
        conn.commit()
        return int(cur.lastrowid)


# =============================================================
# LOT 1 : SCHEMA V9, AUDIT SHA-256, PROXY MÉDIA OPSEC, MODE SOUVERAIN & TLS LAN
# =============================================================

def test_v7_schema_version_9_and_seed_no_ukmto(client, isolated_env):
    with get_db_connection() as conn:
        ver = conn.execute("PRAGMA user_version").fetchone()[0]
        stack_rows = conn.execute("SELECT name FROM cyber_watch_stack").fetchall()
        brand_rows = conn.execute("SELECT name, keyword FROM cyber_brand_watch").fetchall()

    assert SCHEMA_VERSION >= 9
    assert ver == SCHEMA_VERSION
    assert len(stack_rows) >= 8
    assert len(brand_rows) >= 5
    for r in brand_rows:
        assert "ukmto" not in (r["name"] + r["keyword"]).lower()


def test_lot1_media_proxy_ssrf_block_and_exif_stripping(client, monkeypatch):
    # 1. Blocage Anti-SSRF sur localhost / metadata cloud
    r_local = client.get("/api/media/proxy", params={"url": "http://127.0.0.1:8080/secret.png"})
    assert r_local.status_code == 403
    r_meta = client.get("/api/media/proxy", params={"url": "http://169.254.169.254/latest/meta-data"})
    assert r_meta.status_code == 403

    # 2. Blocage SVG (XSS potentiel)
    async def _fake_svg(*args, **kwargs):
        return SafeFetchResult(
            url="https://cdn.example.org/pic.svg",
            status_code=200,
            headers={"content-type": "image/svg+xml"},
            content=b"<svg><script>alert(1)</script></svg>",
            content_type="image/svg+xml",
        )

    monkeypatch.setattr("app.services.opsec.safe_fetch", _fake_svg)
    r_svg = client.get("/api/media/proxy", params={"url": "https://cdn.example.org/pic.svg"})
    assert r_svg.status_code == 422

    # 3. Image JPEG avec EXIF GPS/Camera -> proxifiée en JPEG propre SANS aucun EXIF + CSP strict
    raw_exif_jpg = _make_jpeg_with_exif(with_gps=True)
    with Image.open(io.BytesIO(raw_exif_jpg)) as orig:
        assert len(orig.getexif()) >= 3

    async def _fake_jpg(*args, **kwargs):
        return SafeFetchResult(
            url="https://cdn.example.org/photo.jpg",
            status_code=200,
            headers={"content-type": "image/jpeg"},
            content=raw_exif_jpg,
            content_type="image/jpeg",
        )

    monkeypatch.setattr("app.services.opsec.safe_fetch", _fake_jpg)
    r_ok = client.get("/api/media/proxy", params={"url": "https://cdn.example.org/photo.jpg"})
    assert r_ok.status_code == 200
    assert r_ok.headers["content-type"].startswith("image/jpeg")
    assert "default-src 'none'" in r_ok.headers.get("content-security-policy", "")

    with Image.open(io.BytesIO(r_ok.content)) as sanitized:
        assert len(sanitized.getexif()) == 0


def test_lot1_audit_chain_sha256_detects_tampering(client):
    record_audit_event("Analyste 1", "analyst", "test_event_a", "article", 101, "detail A")
    record_audit_event("Chef SDAT", "chief", "test_event_b", "article", 102, "detail B")

    r_ok = client.get("/api/audit-logs/verify")
    assert r_ok.status_code == 200
    data = r_ok.json()
    assert data["valid"] is True
    assert data["verified_entries"] >= 2
    assert data["broken_at_id"] is None

    # Altération directe en SQLite d'une ligne existante -> doit être détectée immédiatement !
    with get_db_connection() as conn:
        row = conn.execute("SELECT id FROM audit_log ORDER BY id ASC LIMIT 1").fetchone()
        target_id = int(row["id"])
        conn.execute("UPDATE audit_log SET detail = 'TAMPERED_DETAIL' WHERE id = ?", (target_id,))
        conn.commit()

    r_bad = client.get("/api/audit-logs/verify")
    assert r_bad.status_code == 200
    bad = r_bad.json()
    assert bad["valid"] is False
    assert bad["broken_at_id"] == target_id


def test_lot1_sovereign_strict_mode_blocks_cloud_and_requires_chief_pin(client, monkeypatch):
    monkeypatch.setenv("SDAT_CHIEF_PIN", "987654")
    reload_settings()

    # Configurer Gemini avant activation du Mode Souverain Strict
    update_ai_config({"provider": "gemini", "gemini_api_key": "fake-key-123456"})
    assert get_effective_ai_config()["provider"] == "gemini"

    # Analyste refusé (403)
    r_deny = client.put("/api/security/opsec-settings", json={"sovereign_strict_mode": True})
    assert r_deny.status_code == 403

    # Déverrouillage Chef par PIN
    r_unlock = client.post("/api/actor/chief-unlock", json={"pin": "987654", "actor_name": "Chef Cyber"})
    assert r_unlock.status_code == 200

    # Activation Mode Souverain Strict
    r_strict = client.put("/api/security/opsec-settings", json={"sovereign_strict_mode": True})
    assert r_strict.status_code == 200
    st = r_strict.json()
    assert st["sovereign_strict_mode"] is True
    assert st["media_proxy_enabled"] is True
    assert st["effective_ai_provider"] == "disabled"
    assert st["ai_blocked_by_sovereign"] is True
    assert st["effective_translation_provider"] == "disabled"
    assert st["translation_blocked_by_sovereign"] is True

    # Double vérification directe sur les moteurs
    assert get_effective_ai_config()["provider"] == "disabled"
    tr = get_effective_translation_config()
    assert tr["provider"] == "disabled"
    assert tr["allow_unofficial_fallback"] is False


def test_lot1_lan_tls_cert_generator(tmp_path):
    from scripts.generate_lan_tls import generate_lan_cert

    cert_path, key_path = generate_lan_cert(tmp_path / "certs", lan_ip="192.168.10.42", hostname="sdat.local")
    assert cert_path.is_file()
    assert key_path.is_file()
    assert b"BEGIN CERTIFICATE" in cert_path.read_bytes()
    assert b"BEGIN RSA PRIVATE KEY" in key_path.read_bytes()


# =============================================================
# LOT 2 : EXTRACTEUR IOC, EXPORTS STIX/MISP/CSV, RADAR CVE & SURFACE .DJ
# =============================================================

def test_lot2_ioc_extraction_defanging_and_exports(client):
    sample = (
        "Cyberattack alert CVE-2025-24813 targeting regional firewall. "
        "C2 server at 185.220.101.4 (ignore internal 192.168.1.50 and 127.0.0.1). "
        "Payload SHA256: 4e07408562bedb8b60ce05c1decfe3ad16b72230967de01f640b7e4729b49fce. "
        "Phishing site hxxps://djiboutitelecom-verify[.]xyz/login and actor@darkmail.ru. "
        "Ransom BTC bc1qxy2kgdygjrsqtzq2n0yrf2493p83kkfjhx0wlh and USDT-TRC20 TQn9Y2khEsLJW1ChVWFMSMeRDow5KcbLSE. "
        "Telegram channel https://t.me/redsea_cyber_ops"
    )
    extracted = extract_iocs_from_text(sample)
    by_type = {}
    for item in extracted:
        by_type.setdefault(item["ioc_type"], []).append(item)

    assert "CVE-2025-24813" in [x["value_raw"] for x in by_type.get("cve", [])]
    assert "185.220.101.4" in [x["value_raw"] for x in by_type.get("ipv4", [])]
    assert "192.168.1.50" not in [x["value_raw"] for x in by_type.get("ipv4", [])]
    assert defang_indicator("ipv4", "185.220.101.4") == "185[.]220[.]101[.]4"
    assert "4e07408562bedb8b60ce05c1decfe3ad16b72230967de01f640b7e4729b49fce" in [x["value_raw"] for x in by_type.get("sha256", [])]
    assert "djiboutitelecom-verify.xyz" in [x["value_raw"] for x in by_type.get("domain", [])]
    assert any(x["value_raw"].startswith("bc1q") for x in by_type.get("crypto_btc", []))
    assert any(x["value_raw"].startswith("TQn9") for x in by_type.get("crypto_tron", []))
    assert "redsea_cyber_ops" in [x["value_raw"] for x in by_type.get("telegram_handle", [])]

    # Insertion article + backfill API + exports CSV / STIX 2.1 / MISP
    art_id = _insert_article("cti-art-1", "Alerte CTI Mer Rouge CVE-2025-24813", sample)
    r_bf = client.post("/api/cyber/iocs/backfill")
    assert r_bf.status_code == 200
    assert r_bf.json()["new_iocs_inserted"] >= 6

    # Vérifier que le détail d'article renvoie bien ses IOCs
    r_art = client.get(f"/api/articles/{art_id}")
    assert r_art.status_code == 200
    assert r_art.json()["ioc_count"] >= 6

    r_csv = client.get("/api/cyber/iocs/export", params={"format": "csv"})
    assert r_csv.status_code == 200
    assert "185[.]220[.]101[.]4" in r_csv.text

    r_stix = client.get("/api/cyber/iocs/export", params={"format": "stix"})
    assert r_stix.status_code == 200
    stix = r_stix.json()
    assert stix["type"] == "bundle"
    assert stix["spec_version"] == "2.1"
    assert any(o["type"] == "vulnerability" and o["name"] == "CVE-2025-24813" for o in stix["objects"])
    assert any(o["type"] == "indicator" and "185.220.101.4" in o["pattern"] for o in stix["objects"])

    r_misp = client.get("/api/cyber/iocs/export", params={"format": "misp"})
    assert r_misp.status_code == 200
    misp = r_misp.json()
    assert "Event" in misp
    assert any(a["type"] == "ip-dst" and a["value"] == "185.220.101.4" for a in misp["Event"]["Attribute"])


def test_lot2_cve_radar_cisa_kev_and_cert_fr_stack_match(client, monkeypatch):
    fake_kev = {
        "vulnerabilities": [
            {
                "cveID": "CVE-2025-99001",
                "vendorProject": "Fortinet",
                "product": "FortiOS",
                "vulnerabilityName": "FortiOS SSL-VPN Authentication Bypass",
                "shortDescription": "Critical authentication bypass affecting Fortinet FortiGate SSL-VPN.",
                "dateAdded": "2026-12-10",
                "dueDate": "2026-12-31",
                "knownRansomwareCampaignUse": "Known",
            }
        ]
    }
    fake_certfr_rss = """<?xml version="1.0" encoding="UTF-8"?>
    <rss version="2.0"><channel><title>CERT-FR</title>
    <item>
      <title>CERTFR-2026-ALE-001 : Vulnérabilité critique dans Microsoft Exchange Server (CVE-2026-11111)</title>
      <link>https://www.cert.ssi.gouv.fr/alerte/CERTFR-2026-ALE-001/</link>
      <description>Faille critique sur Microsoft Exchange exploitée activement.</description>
      <pubDate>Thu, 17 Dec 2026 08:00:00 +0000</pubDate>
    </item></channel></rss>"""

    async def _fake_fetch(url, *args, **kwargs):
        if "known_exploited_vulnerabilities.json" in url:
            return SafeFetchResult(url=url, status_code=200, headers={}, content=json.dumps(fake_kev).encode("utf-8"))
        return SafeFetchResult(url=url, status_code=200, headers={}, content=fake_certfr_rss.encode("utf-8"))

    monkeypatch.setattr("app.services.cti_radar.safe_fetch", _fake_fetch)

    r_sync = client.post("/api/cyber/advisories/sync")
    assert r_sync.status_code == 200
    res = r_sync.json()
    assert res["fetched"] >= 2
    assert res["matched_stack_count"] >= 2

    r_adv = client.get("/api/cyber/advisories", params={"matched_only": "true"})
    assert r_adv.status_code == 200
    items = r_adv.json()["items"]
    assert any("CVE-2025-99001" in it["cve_ids"] and any("Fortinet" in t for t in it["matched_techs"]) for it in items)


def test_lot2_surface_crt_sh_and_threat_claims(client, monkeypatch):
    fake_crt = [
        {"name_value": "www.djiboutitelecom.dj", "issuer_name": "Let's Encrypt", "not_before": "2026-12-10T00:00:00"},
        {"name_value": "djiboutitelecom-login.xyz", "issuer_name": "ZeroSSL", "not_before": "2026-12-16T12:00:00"},
    ]

    async def _fake_crt(url, *args, **kwargs):
        if "djiboutitelecom" in url:
            return SafeFetchResult(url=url, status_code=200, headers={}, content=json.dumps(fake_crt).encode("utf-8"))
        return SafeFetchResult(url=url, status_code=200, headers={}, content=b"[]")

    monkeypatch.setattr("app.services.cti_radar.safe_fetch", _fake_crt)

    # Ajouter une dépêche locale mentionnant une cyberattaque ransomware visant Djibouti
    _insert_article(
        "threat-claim-1",
        "Anonymous Sudan claims DDoS cyberattack against Djibouti Telecom",
        "Hacktivist group Anonymous Sudan claimed a DDoS cyberattack targeting Djibouti Telecom subsea cable gateways.",
    )

    r_scan = client.post("/api/cyber/surface-alerts/scan", params={"run_crt_sh": "true"})
    assert r_scan.status_code == 200
    sc = r_scan.json()
    assert sc["crt_alerts_inserted"] >= 1
    assert sc["threat_claims_inserted"] >= 1

    r_list = client.get("/api/cyber/surface-alerts")
    assert r_list.status_code == 200
    alerts = r_list.json()["items"]
    # Le domaine officiel djiboutitelecom.dj doit être ignoré, seul le lookalike remonte en critique
    assert not any(a["indicator"] == "www.djiboutitelecom.dj" for a in alerts)
    lookalike = next(a for a in alerts if a["indicator"] == "djiboutitelecom-login.xyz")
    assert lookalike["severity"] == "critical"
    assert lookalike["indicator_defanged"] == "djiboutitelecom-login[.]xyz"

    # Triage statut
    r_patch = client.patch(f"/api/cyber/surface-alerts/{lookalike['id']}", json={"status": "confirmed"})
    assert r_patch.status_code == 200
    assert r_patch.json()["status"] == "confirmed"


# =============================================================
# LOT 3 : FORENSIQUE EXIF/PDF, SCELLEMENT SHA-256 & TIMELINE DOSSIER
# =============================================================

def test_lot3_exif_gps_date_mismatch_and_pdf_inspection(client, isolated_env):
    # 1. Image locale avec EXIF GPS + Photoshop + date vieille de 2 ans
    raw_jpg = _make_jpeg_with_exif(
        make="Apple",
        model="iPhone 15 Pro",
        software="Adobe Photoshop 2025",
        dt_original="2023:05:10 14:22:00",
        with_gps=True,
    )
    media_file = Path(isolated_env["media_dir"]) / "test_exif_photo.jpg"
    media_file.parent.mkdir(parents=True, exist_ok=True)
    media_file.write_bytes(raw_jpg)

    art_id = _insert_article(
        "exif-art-1",
        "Photo terrain récente à Djibouti",
        "Article publié aujourd'hui avec une image ancienne.",
        local_image_path="/media/test_exif_photo.jpg",
    )

    r_exif = client.post(f"/api/articles/{art_id}/forensics-exif")
    assert r_exif.status_code == 200
    rep = r_exif.json()
    assert rep["has_exif"] is True
    assert rep["camera_make"] == "Apple"
    assert rep["software_edited_alert"] is True
    assert rep["date_mismatch_alert"] is True
    assert rep["gps_lat"] is not None and 11.5 < rep["gps_lat"] < 11.7
    assert rep["gps_lon"] is not None and 43.1 < rep["gps_lon"] < 43.2

    # 2. Upload PDF forensique hors-ligne
    pdf_bytes = _make_sample_pdf(author="Cellule Externe", text_hint="CVE-2025-12345")
    r_pdf = client.post(
        "/api/cyber/forensics/inspect-file",
        files={"file": ("rapport_saisi.pdf", pdf_bytes, "application/pdf")},
    )
    assert r_pdf.status_code == 200
    pdf_rep = r_pdf.json()
    assert pdf_rep["kind"] == "pdf"
    assert pdf_rep["page_count"] == 1
    assert pdf_rep["metadata"]["author"] == "Cellule Externe"


def test_lot3_evidence_seal_sha256_tamper_purge_immunity_and_case_timeline(client, isolated_env):
    # Créer un dossier d'enquête
    r_case = client.post("/api/cases", json={"title": "Affaire Cyber Câble Mer Rouge", "theater": "Djibouti", "priority": "critical"})
    assert r_case.status_code == 201
    case_id = r_case.json()["id"]

    # Créer une dépêche ancienne (> 10 jours) avec un IOC
    art_id = _insert_article(
        "seal-art-old",
        "Alerte sabotage câble sous-marin CVE-2025-88888",
        "Tentative d'intrusion CVE-2025-88888 depuis 185[.]220[.]101[.]99 sur passerelle régionale.",
        days_ago=15,
    )
    client.post("/api/cyber/iocs/backfill")

    # Sceller la dépêche en la rattachant au dossier
    r_seal = client.post(
        f"/api/articles/{art_id}/seal-evidence",
        json={"case_id": case_id, "note": "Pièce maîtresse pour procès-verbal SDAT"},
    )
    assert r_seal.status_code == 201
    seal = r_seal.json()
    seal_id = seal["id"]
    assert seal["seal_code"].startswith("SEAL-")
    assert len(seal["bundle_sha256"]) == 64

    # Vérification cryptographique intacte
    r_ver = client.post(f"/api/evidence/{seal_id}/verify")
    assert r_ver.status_code == 200
    assert r_ver.json()["valid"] is True

    # Certificat A4 imprimable HTML
    r_cert = client.get(f"/api/evidence/{seal_id}/certificate")
    assert r_cert.status_code == 200
    assert seal["seal_code"] in r_cert.text
    assert seal["bundle_sha256"] in r_cert.text

    # Immunité contre la purge automatique malgré l'âge de 15 jours
    purge_old_articles(1, 1)
    r_still = client.get(f"/api/articles/{art_id}")
    assert r_still.status_code == 200

    # Timeline unifiée + Scellés + IOCs dans le détail du dossier
    r_detail = client.get(f"/api/cases/{case_id}")
    assert r_detail.status_code == 200
    cd = r_detail.json()
    assert len(cd["evidence_seals"]) == 1
    assert any(ev["kind"] == "seal" for ev in cd["timeline"])
    assert any(ev["kind"] == "article" for ev in cd["timeline"])
    assert any(ioc["value_raw"] == "CVE-2025-88888" for ioc in cd["iocs"])

    # Altération du bundle scellé sur disque -> détection SHA-256 immédiate !
    bundle_file = Path(isolated_env["evidence_dir"]) / f"{seal['seal_code']}.json"
    assert bundle_file.is_file()
    bundle_file.write_bytes(bundle_file.read_bytes() + b"\n// tampered")

    r_tamper = client.post(f"/api/evidence/{seal_id}/verify")
    assert r_tamper.status_code == 200
    assert r_tamper.json()["valid"] is False
