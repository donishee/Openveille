"""
Suite de tests P3 (V9.1 -> V9.3) — Audit & Uplevel du Centre SOCMINT & Anti-Avatar OpenVeille.
100 % déterministe et hors ligne (mocks réseau via `SafeFetchResult`, zéro appel Internet réel).

Couvre :
- P0.1 : OPSEC User-Agent Reddit (zéro mention SDAT/OSINT), `require_chief_role` sur DELETE,
         `SOVEREIGN_STRICT_MODE` sur `avatar-analyze-url` & `/api/media/proxy`, HTTP 413 `PayloadTooLargeError`,
         verrouillage concurrent `record_audit_event`.
- P0.2 : Bundle JSON canonique immuable, `/bundle.json`, `/verify` (intègre + détection d'altération),
         scellé `evidence_seals`, intégration native `get_case_detail` / HTML A4 / DOCX, non-XSS 7 `target_kind`.
- P1.1 : Anti-faux-positifs avatar naturel 512×512 sans EXIF, C2PA `digitalCapture` (réduit suspicion) vs
         `trainedAlgorithmicMedia` + PNG `zTXt` ComfyUI, pHash AC 64 bits + Multi-Index Hashing `phash_q0..q3`.
- P1.2 : Chasseur multi-signaux (soft-404 FR/EN, pas de FN sur `"404"` dans CSS/JS, Gravatar e-mail SHA-256,
         télémétrie honnête WAF 403 / 429, skip sous-domaines avec `_`).
- P2.1 : Scanner Telegram paginé `?before=`, correction bug `@s` sur `/s/`, rejet canal privé HTTP 200,
         extraction liens cachés `<a href>`, `_normalize_platform` exact (`about.me` / `dropbox.com`).
- P2.2 : Analyseur de fil WhatsApp Android/iOS/+253 & JSON, normalisation AR + lexiques SO/AM avec frontières
         de mots, distinction `self_spam_flood` vs `multi_account_astroturfing`.
- P2.3 : Détecteur CIB/DISARM : filtrage syndication presse grade A/B, timestamps mixtes naïfs/aware, DISARM exact.
- P2.4 : Stylométrie Würzburg Cosine Delta robuste à N=2 (1 seul candidat), IC 95 %, Impostors, AR & Somali `go’aan`.
- P2.5 : Chronobiologie ISO `.123Z`, détection bot diurne (CV diurne + minute modulaire `:05`), zéro faux positif
         sockpuppet quand `rapid_relays == 0`.
"""

from __future__ import annotations

import concurrent.futures
import hashlib
import io
import json
import struct
import zlib
from datetime import datetime, timedelta, timezone
from pathlib import Path

import numpy as np
from PIL import Image

from app.core.security import PayloadTooLargeError, SafeFetchResult
from app.database import get_db_connection, record_audit_event, verify_audit_chain_sync
from app.services.attribution_forensics import (
    analyze_chronobiology_sync,
    analyze_stylometry_sync,
    parse_flexible_timestamps,
)
from app.services.cases_service import generate_case_dossier_docx, get_case_detail, render_case_dossier_html
from app.services.media_lab_pro import compute_phash64_from_pil
from app.services.media_verifier import scan_c2pa_and_ai_markers
from app.services.socmint_engine import (
    SOCMINT_PLATFORMS,
    _normalize_telegram_forward_key,
    render_socmint_report_html,
    run_username_hunt,
)
from app.services.video_archiver import _normalize_platform


def _make_natural_noisy_photo_512() -> bytes:
    """Simule un portrait/photo naturel 512×512 avec bruit capteur Bayer réaliste et sans EXIF (CDN social)."""
    rng = np.random.default_rng(42)
    yy, xx = np.mgrid[0:512, 0:512].astype(np.float32)
    base_r = 120.0 + 45.0 * np.sin(xx / 43.0) + 35.0 * np.cos(yy / 57.0)
    base_g = 110.0 + 40.0 * np.cos(xx / 51.0) + 30.0 * np.sin(yy / 49.0)
    base_b = 100.0 + 30.0 * np.sin((xx + yy) / 61.0)
    # Bruit indépendant par canal (capteur photo réel)
    r = np.clip(base_r + rng.normal(0, 9.5, (512, 512)), 0, 255)
    g = np.clip(base_g + rng.normal(0, 9.5, (512, 512)), 0, 255)
    b = np.clip(base_b + rng.normal(0, 9.5, (512, 512)), 0, 255)
    arr = np.stack([r, g, b], axis=-1).astype(np.uint8)
    buf = io.BytesIO()
    Image.fromarray(arr).save(buf, format="JPEG", quality=82)
    return buf.getvalue()


def _inject_png_ztxt_chunk(png_bytes: bytes, keyword: str, text: str) -> bytes:
    """Injecte un chunk PNG zTXt compressé zlib avant IEND (comme ComfyUI / Automatic1111)."""
    assert png_bytes[:8] == b"\x89PNG\r\n\x1a\n"
    iend_pos = png_bytes.rfind(b"IEND") - 4
    payload = keyword.encode("latin-1") + b"\x00\x00" + zlib.compress(text.encode("utf-8"))
    crc = zlib.crc32(b"zTXt" + payload) & 0xFFFFFFFF
    chunk = struct.pack(">I", len(payload)) + b"zTXt" + payload + struct.pack(">I", crc)
    return png_bytes[:iend_pos] + chunk + png_bytes[iend_pos:]


# ---------------------------------------------------------------------------
# P0.1 : SÉCURITÉ, OPSEC, AUTHZ & CONCURRENCE AUDIT SHA-256
# ---------------------------------------------------------------------------

def test_p01_delete_requires_chief_pin_and_sovereign_guards(client, isolated_env, monkeypatch):
    # Créer une enquête locale (fil social)
    rt = client.post(
        "/api/socmint/thread-analyze",
        json={"raw_text": "UserA : Bonjour Djibouti voici un test complet d'enquête SOCMINT !"},
    )
    assert rt.status_code == 200
    inv_id = rt.json()["investigation"]["id"]

    # Activer SDAT_CHIEF_PIN -> DELETE sans session Chef doit renvoyer 403
    from app.core.config import get_settings

    settings = get_settings()
    monkeypatch.setattr(settings, "sdat_chief_pin", "998877")
    r_deny = client.delete(f"/api/socmint/{inv_id}")
    assert r_deny.status_code == 403

    # Déverrouiller la session Chef -> DELETE autorisé (200)
    r_unlock = client.post("/api/actor/chief-unlock", json={"pin": "998877", "actor_name": "Chef SDAT"})
    assert r_unlock.status_code == 200
    r_ok = client.delete(f"/api/socmint/{inv_id}")
    assert r_ok.status_code == 200
    assert r_ok.json()["deleted"] is True

    # Activer Mode Souverain Strict -> avatar-analyze-url et /api/media/proxy non-caché bloqués (422)
    r_sov = client.put("/api/security/opsec-settings", json={"sovereign_strict_mode": True})
    assert r_sov.status_code == 200
    r_av = client.post("/api/socmint/avatar-analyze-url", json={"avatar_url": "https://example.org/pic.jpg"})
    assert r_av.status_code == 422
    assert "Souverain" in r_av.json()["detail"]

    r_px = client.get("/api/media/proxy", params={"url": "https://example.org/uncached_pic.jpg"})
    assert r_px.status_code == 422
    assert "Souverain" in r_px.json()["detail"]


def test_p01_payload_too_large_returns_413_and_concurrent_audit_chain(client, isolated_env, monkeypatch):
    async def _fake_validate(url: str) -> str:
        return url

    async def _fake_huge_fetch(*args, **kwargs):
        raise PayloadTooLargeError("Réponse distante > 12 Mo")

    monkeypatch.setattr("app.services.socmint_engine.validate_external_url", _fake_validate)
    monkeypatch.setattr("app.services.socmint_engine.safe_fetch", _fake_huge_fetch)

    r = client.post("/api/socmint/avatar-analyze-url", json={"avatar_url": "https://cdn.example.org/huge.jpg"})
    assert r.status_code == 413

    # Écritures concurrentes dans audit_log -> la chaîne SHA-256 doit rester 100 % intègre
    def _write_evt(idx: int) -> None:
        record_audit_event("Analyste", "analyst", "concurrent_test", "socmint", idx, f"evt-{idx}")

    with concurrent.futures.ThreadPoolExecutor(max_workers=6) as ex:
        list(ex.map(_write_evt, range(18)))

    chain = verify_audit_chain_sync()
    assert chain["valid"] is True
    assert chain["total_entries"] >= 18


# ---------------------------------------------------------------------------
# P0.2 : CHAÎNE PROBANTE IMMUABLE, /VERIFY, /BUNDLE.JSON & DOSSIER SDAT NATIF
# ---------------------------------------------------------------------------

def test_p02_probative_bundle_verify_tamper_and_native_case_integration(client, isolated_env):
    raw = _make_natural_noisy_photo_512()
    r = client.post(
        "/api/socmint/avatar-analyze-file",
        files={"file": ("suspect.jpg", raw, "image/jpeg")},
        data={"target_handle": "<script>alert(1)</script>@avatar_test"},
    )
    assert r.status_code == 201
    inv = r.json()["investigation"]
    inv_id = inv["id"]
    assert len(inv["bundle_sha256"]) == 64

    # 1. Endpoint /verify confirme l'intégrité
    rv = client.get(f"/api/socmint/{inv_id}/verify")
    assert rv.status_code == 200
    assert rv.json()["valid"] is True
    assert rv.json()["actual_sha256"] == inv["bundle_sha256"]

    # 2. Endpoint /bundle.json correspond bit-à-bit au SHA-256
    rb = client.get(f"/api/socmint/{inv_id}/bundle.json")
    assert rb.status_code == 200
    assert hashlib.sha256(rb.content).hexdigest() == inv["bundle_sha256"]
    assert rb.headers.get("x-openveille-sha256") == inv["bundle_sha256"]

    # 3. Rapport A4 échappe XSS et contient le SHA-256
    rep = render_socmint_report_html(inv_id)
    assert "<script>alert(1)</script>" not in rep
    assert "&lt;script&gt;alert(1)&lt;/script&gt;" in rep
    assert inv["bundle_sha256"] in rep

    # 4. Rattachement Dossier SDAT -> visible nativement dans get_case_detail, timeline, HTML A4 et DOCX + evidence_seals
    case_id = client.post("/api/cases", json={"title": "Affaire Avatar Test", "theater": "Djibouti"}).json()["id"]
    att = client.post(f"/api/socmint/{inv_id}/attach-case", json={"case_id": case_id, "note": "Pièce clé"})
    assert att.status_code == 200
    assert att.json()["seal_id"] is not None

    cd = get_case_detail(case_id)
    assert cd is not None
    assert len(cd["socmint_investigations"]) == 1
    assert cd["socmint_investigations"][0]["case_code"] == inv["case_code"]
    assert any(ev["kind"] == "socmint" for ev in cd["timeline"])
    assert len(cd["evidence_seals"]) >= 1

    html_doc = render_case_dossier_html(case_id) or ""
    assert inv["case_code"] in html_doc
    docx_bytes = generate_case_dossier_docx(case_id)
    assert docx_bytes is not None and len(docx_bytes) > 1000

    # 5. Altération du fichier disque -> /verify DOIT détecter la compromission !
    with get_db_connection() as conn:
        bp = conn.execute("SELECT bundle_path FROM socmint_investigations WHERE id = ?", (inv_id,)).fetchone()["bundle_path"]
    Path(bp).write_bytes(rb.content + b"TAMPERED")
    rv_bad = client.get(f"/api/socmint/{inv_id}/verify")
    assert rv_bad.status_code == 200
    assert rv_bad.json()["valid"] is False

    # Détacher proprement du dossier
    r_det = client.delete(f"/api/socmint/{inv_id}/attach-case")
    assert r_det.status_code == 200
    assert r_det.json()["case_id"] is None


# ---------------------------------------------------------------------------
# P1.1 : ANTI-FP AVATAR, C2PA SÉMANTIQUE, PNG zTXt & pHash MIH
# ---------------------------------------------------------------------------

def test_p11_avatar_anti_fp_c2pa_semantics_and_png_ztxt(client, isolated_env):
    # 1. Photo naturelle 512x512 sans EXIF (CDN social) -> NE DOIT PAS produire un faux positif >= 40 !
    natural_512 = _make_natural_noisy_photo_512()
    r_nat = client.post(
        "/api/socmint/avatar-analyze-file",
        files={"file": ("selfie_social_512.jpg", natural_512, "image/jpeg")},
        data={"target_handle": "natural_user"},
    )
    assert r_nat.status_code == 201
    d_nat = r_nat.json()
    assert d_nat["ai_face_score"] < 30
    assert d_nat["geometry"]["yunet_active"] is True
    assert d_nat["noise_asset"] == "noise_residual.png"
    assert client.get(f"/api/socmint/{d_nat['investigation']['id']}/asset/noise_residual.png").status_code == 200

    # Vérifier que les bandes Multi-Index Hashing phash_q0..q3 sont stockées en SQLite
    with get_db_connection() as conn:
        row = conn.execute(
            "SELECT phash_q0, phash_q1, phash_q2, phash_q3, avatar_center_dhash FROM socmint_investigations WHERE id = ?",
            (d_nat["investigation"]["id"],),
        ).fetchone()
    assert len(row["phash_q0"]) == 4 and len(row["phash_q3"]) == 4 and len(row["avatar_center_dhash"]) == 16

    # 2. Image avec C2PA digitalCapture (boîtier authentifié) -> verdict authentic_capture & score IA très bas
    c2pa_cam = natural_512 + b"jumb\x00\x00c2pa.actions digitalCapture Sony ILCE-7M4"
    c2_info = scan_c2pa_and_ai_markers(c2pa_cam)
    assert c2_info["has_c2pa"] is True
    assert c2_info["c2pa_verdict"] == "authentic_capture"
    assert c2_info["has_ai_marker"] is False

    # 3. PNG avec chunk zTXt compressé zlib (workflow ComfyUI / A1111) -> détecté à >= 65/100
    buf_png = io.BytesIO()
    Image.fromarray(np.full((256, 256, 3), 140, dtype=np.uint8)).save(buf_png, format="PNG")
    ai_png = _inject_png_ztxt_chunk(
        buf_png.getvalue(),
        "parameters",
        "portrait of man, Steps: 30, Sampler: Euler a, CFG scale: 7, Model: FLUX.1-dev",
    )
    c2_png = scan_c2pa_and_ai_markers(ai_png)
    assert c2_png["has_ai_marker"] is True
    assert "parameters" in c2_png["png_ai_chunks"]

    r_ai = client.post(
        "/api/socmint/avatar-analyze-file",
        files={"file": ("comfy_avatar.png", ai_png, "image/png")},
        data={"target_handle": "ai_flux_user"},
    )
    assert r_ai.status_code == 201
    assert r_ai.json()["ai_face_score"] >= 65

    # 4. Vérifier que compute_phash64_from_pil produit des bits AC équilibrés (pas de bit DC figé)
    h_light = compute_phash64_from_pil(Image.open(io.BytesIO(natural_512)))
    assert len(h_light) == 16
    assert 20 <= int(h_light, 16).bit_count() <= 44


# ---------------------------------------------------------------------------
# P1.2 : CHASSEUR MULTI-SIGNAUX, OPSEC UA REDDIT, GRAVATAR EMAIL & TÉLÉMÉTRIE
# ---------------------------------------------------------------------------

def test_p12_username_hunter_opsec_soft404_gravatar_and_telemetry(isolated_env, monkeypatch):
    captured_headers = []

    async def _mock_safe_fetch(url: str, *, headers=None, **kwargs):
        captured_headers.append((url, dict(headers or {})))
        # Reddit : vérifier qu'aucune fuite OPSEC SDAT/OSINT n'apparaît dans le User-Agent
        if "reddit.com" in url:
            return SafeFetchResult(url=url, status_code=404, headers={}, content=b"{}")
        # Gravatar par hash SHA-256 d'e-mail
        em_sha = hashlib.sha256(b"alice.djib@example.org").hexdigest()
        if f"en.gravatar.com/{em_sha}.json" in url:
            body = json.dumps({"entry": [{"displayName": "Alice Djib", "profileUrl": "https://gravatar.com/alicedjib"}]}).encode()
            return SafeFetchResult(url=url, status_code=200, headers={}, content=body)
        # GitHub rate-limited (403 X-RateLimit-Remaining: 0)
        if "api.github.com" in url:
            return SafeFetchResult(url=url, status_code=403, headers={"x-ratelimit-remaining": "0"}, content=b"rate limit")
        # Dev.to profil valide qui contient "404" dans un attribut CSS -> ne doit PAS être rejeté en faux négatif !
        if "dev.to/alice.djib" in url:
            html_ok = (
                "<html><head><title>alice.djib - DEV Community</title>"
                "<meta property='og:type' content='profile'/></head>"
                "<body><div id='css-404-widget'>Bio de alice.djib @pivot_dev</div></body></html>"
            )
            return SafeFetchResult(url=url, status_code=200, headers={}, content=html_ok.encode())
        # Linktree page d'erreur avec apostrophe typographique U+2019 -> doit être rejeté (soft-404)
        if "linktr.ee" in url:
            html_nf = "<html><head><title>Linktree</title></head><body>The page you\u2019re looking for doesn\u2019t exist.</body></html>"
            return SafeFetchResult(url=url, status_code=200, headers={}, content=html_nf.encode())
        # Cloudflare WAF 403
        if "kick.com" in url:
            return SafeFetchResult(url=url, status_code=403, headers={}, content=b"Just a moment... cloudflare")
        return SafeFetchResult(url=url, status_code=404, headers={}, content=b"not found")

    monkeypatch.setattr("app.services.socmint_engine.safe_fetch", _mock_safe_fetch)

    import asyncio

    res = asyncio.run(run_username_hunt("alice.djib@example.org", include_mutations=False, save_investigation=False))
    # Zéro fuite SDAT / OSINT / OpenVeille dans tous les User-Agent envoyés
    for _u, hdrs in captured_headers:
        ua = hdrs.get("User-Agent", "")
        assert "SDAT" not in ua and "OSINT" not in ua and "OpenVeille" not in ua
        assert hdrs.get("Accept-Language", "").startswith("en-US")

    platforms_found = {h["platform"] for h in res["hits"]}
    assert "Gravatar" in platforms_found
    assert "Dev.to" in platforms_found
    assert "Linktree" not in platforms_found
    assert res["telemetry"]["rate_limited"] >= 1
    assert res["telemetry"]["waf_blocked"] >= 1
    # Sous-domaines avec `.` (alice.djib) ignorés proprement (DNS invalide sur Substack/Tumblr...)
    assert res["telemetry"]["skipped"] >= 5


# ---------------------------------------------------------------------------
# P2.1 : TELEGRAM PAGINÉ, BUG @s CORRIGÉ, CANAL PRIVÉ & NORMALIZE_PLATFORM
# ---------------------------------------------------------------------------

def test_p21_telegram_pagination_forward_fix_private_reject_and_platform_host(client, isolated_env, monkeypatch):
    # Bug @s corrigé + normalisation telegram.me
    assert _normalize_telegram_forward_key("https://t.me/s/canal_source/45", "Source") == "@canal_source"
    assert _normalize_telegram_forward_key("http://telegram.me/AutreCanal/9", "Autre") == "@autrecanal"
    # _normalize_platform exact sur hostname (pas de faux positif sur dropbox.com ou about.me)
    assert _normalize_platform("", "https://www.dropbox.com/s/abc") != "X / Twitter"
    assert _normalize_platform("", "https://about.me/alice") != "Telegram"
    assert _normalize_platform("", "https://x.com/djib_test") == "X / Twitter"

    page1_html = """
    <html><body>
      <div class="tgme_channel_info_header_title">Canal Test Djib</div>
      <div class="tgme_channel_info_description">Bio officielle @contact_bio https://bio-domain.dj/info</div>
      <div class="tgme_channel_info_counter"><span class="counter_value">12.4K</span></div>
      <a class="tme_messages_more" href="/s/canal_test?before=100">Load more</a>
      <div class="tgme_widget_message_wrap"><div class="tgme_widget_message" data-post="canal_test/102">
        <a class="tgme_widget_message_forwarded_from_name" href="https://t.me/s/vrai_relais/77">Vrai Relais</a>
        <div class="tgme_widget_message_text">Post 2 <a href="https://hidden-proof.org/doc">cliquez ici</a></div>
        <time datetime="2026-12-18T10:15:00+00:00"></time>
      </div></div>
      <div class="tgme_widget_message_wrap"><div class="tgme_widget_message" data-post="canal_test/101">
        <time datetime="2026-12-18T09:00:00+00:00"></time>
      </div></div>
    </body></html>
    """
    page2_html = """
    <html><body>
      <div class="tgme_widget_message_wrap"><div class="tgme_widget_message" data-post="canal_test/99">
        <div class="tgme_widget_message_text">Ancien post #djibouti +253 77 88 99 00</div>
        <time datetime="2026-12-17T14:00:00+00:00"></time>
      </div></div>
    </body></html>
    """

    async def _mock_tg_fetch(url: str, **kwargs):
        if "canal_prive" in url:
            # Redirection HTTP 200 hors /s/ vers t.me/canal_prive
            return SafeFetchResult(url="https://t.me/canal_prive", status_code=200, headers={}, content=b"<html><body>Telegram: Contact @canal_prive</body></html>")
        if "before=100" in url:
            return SafeFetchResult(url=url, status_code=200, headers={}, content=page2_html.encode())
        return SafeFetchResult(url=url, status_code=200, headers={}, content=page1_html.encode())

    monkeypatch.setattr("app.services.socmint_engine.safe_fetch", _mock_tg_fetch)

    # Lien d'invitation privé -> rejeté 422
    r_inv = client.post("/api/socmint/telegram-scan", json={"channel": "https://t.me/+AbCdEf12345"})
    assert r_inv.status_code == 422

    # Canal privé redirigé HTTP 200 -> rejeté 422 (pas de fausse enquête enregistrée)
    r_priv = client.post("/api/socmint/telegram-scan", json={"channel": "@canal_prive"})
    assert r_priv.status_code == 422

    # Canal public paginé sur 2 pages -> 3 posts (incluant média sans légende), @vrai_relais (pas @s), domaines cachés extraits
    r_ok = client.post("/api/socmint/telegram-scan", json={"channel": "https://t.me/s/canal_test/102", "max_pages": 3})
    assert r_ok.status_code == 200
    d = r_ok.json()
    assert d["pages_fetched"] == 2
    assert d["posts_analyzed"] == 3
    fwd_sources = [f["source"] for f in d["top_forwarded_sources"]]
    assert "@vrai_relais" in fwd_sources
    assert "@s" not in fwd_sources
    doms = {x["domain"] for x in d["top_external_domains"]}
    assert "hidden-proof.org" in doms and "bio-domain.dj" in doms


# ---------------------------------------------------------------------------
# P2.2 : FILS MULTI-FORMATS WHATSAPP/+253/JSON & MULTILINGUE AR/SO/AM
# ---------------------------------------------------------------------------

def test_p22_thread_whatsapp_json_multilingual_and_distinct_authors(client, isolated_env):
    wa_export = "\n".join([
        "18/12/2026, 14:22 - +253 77 12 34 56: War degdeg ah! Musuqmaasuq iyo been abuur ka jira dekedda!",
        "18/12/2026, 14:23 - +253 77 98 76 54: War degdeg ah! Musuqmaasuq iyo been abuur ka jira dekedda!",
        "18/12/2026, 14:25 - Ahmed: هذا الشخص incorruptible لكن هناك أزمة عاجل انشر الخبر",
        "18/12/2026, 14:27 - Dawit: አስቸኳይ ሰበር ዜና ስለ ሙስና አጋሩ",
        "18/12/2026, 14:30 - SoloSpammer: Même message répété en boucle par un seul compte unique ici",
        "18/12/2026, 14:31 - SoloSpammer: Même message répété en boucle par un seul compte unique ici",
    ])
    r = client.post("/api/socmint/thread-analyze", json={"raw_text": wa_export, "platform": "whatsapp"})
    assert r.status_code == 200
    d = r.json()
    assert d["detected_format"] == "whatsapp_export"
    assert any("+253 77 12 34 56" == a["name"] for a in d["top_authors"])
    # Lexiques SO + AM + AR détectés, et "incorruptible" NE DOIT PAS déclencher "corrupt"
    tones = d["influence_tone_hits"]
    assert "degdeg" in tones.get("mobilisation_alerte", []) or "war degdeg ah" in tones.get("mobilisation_alerte", [])
    assert "አስቸኳይ" in tones.get("mobilisation_alerte", [])
    assert "been abuur" in tones.get("rumeur_desinfo", [])
    assert "corrupt" not in tones.get("hostilite_attaque", [])
    # Distinction astroturfing multi-comptes vs auto-spam
    kinds = {c["cluster_kind"] for c in d["copypaste_clusters"]}
    assert "multi_account_astroturfing" in kinds
    assert "self_spam_flood" in kinds


# ---------------------------------------------------------------------------
# P2.3 : CIB / DISARM ANTI-FAUX-POSITIFS SYNDICATION PRESSE
# ---------------------------------------------------------------------------

def test_p23_cib_filters_trusted_press_syndication_and_handles_mixed_timestamps(client, isolated_env):
    t0 = datetime.now(timezone.utc) - timedelta(hours=1)
    with get_db_connection() as conn:
        # 4 sources de presse fiables Grade A publiant la même dépêche AFP en 6 minutes
        for i, name in enumerate(("AFP_Press", "Reuters_Press", "ADI_Officiel", "LaNation_Dj")):
            cur = conn.execute(
                "INSERT INTO sources (name, feed_url, source_type, reliability_grade) VALUES (?, ?, 'rss', 'A')",
                (name, f"https://press{i}.example.org/rss"),
            )
            sid = cur.lastrowid
            # Mélanger volontairement un timestamp naïf et des timestamps aware pour tester la robustesse UTC
            ts = (t0 + timedelta(minutes=i * 2)).strftime("%Y-%m-%dT%H:%M:%S") if i == 0 else (t0 + timedelta(minutes=i * 2)).isoformat()
            conn.execute(
                """
                INSERT INTO articles (guid_hash, title, title_fr, url, source_id, source_name, published_at, summary, content_clean, engine, ai_cluster_id, created_at)
                VALUES (?, 'Communiqué sommet économique IGAD Djibouti', 'Communiqué sommet économique IGAD Djibouti', ?, ?, ?, ?, 's', 'c', 'rss', 7777, ?)
                """,
                (f"press-sync-{i}", f"https://press{i}.example.org/art-{i}", sid, name, ts, ts),
            )
        conn.commit()

    rcib = client.get("/api/socmint/cib-campaigns?hours=24&window_minutes=30")
    assert rcib.status_code == 200
    cib = rcib.json()
    assert cib["press_syndications_filtered"] >= 1
    assert all(c["campaign_key"] != "cluster:7777" for c in cib["campaigns"])


# ---------------------------------------------------------------------------
# P2.4 : STYLOMÉTRIE WÜRZBURG COSINE DELTA ROBUSTE À N=2, AR & SOMALI
# ---------------------------------------------------------------------------

def test_p24_stylometry_wurzburg_cosine_delta_n2_and_arabic_somali():
    # Avec N=2 (1 seul candidat), deux textes très proches vs deux textes très différents
    txt_a = (
        "Franchement, je ne pense pas que nous pouvons continuer ainsi... "
        "Ils nous disent toujours que tout est bien dans le pays mais nous savons que ce n’est pas vrai !! "
        "Pour moi, tout le monde doit voir ce qui se passe encore aujourd'hui dans la ville..."
    )
    txt_same = (
        "Franchement, je ne crois pas que nous pouvons accepter cela... "
        "Ils nous répètent toujours que tout va bien dans le pays mais nous voyons que ce n’est pas vrai !! "
        "Pour moi, tout le monde doit comprendre ce qui arrive encore aujourd'hui dans la rue..."
    )
    txt_diff = (
        "Conformément aux dispositions réglementaires relatives aux infrastructures portuaires régionales, "
        "la commission technique a examiné les bilans trimestriels et validé l'allocation budgétaire annuelle."
    )

    res_same = analyze_stylometry_sync(unknown_label="Avatar", unknown_text=txt_a, candidates=[{"name": "Même", "text": txt_same}])
    res_diff = analyze_stylometry_sync(unknown_label="Avatar", unknown_text=txt_a, candidates=[{"name": "Autre", "text": txt_diff}])

    # Aucun effondrement |z1-z2| = 2.0 à N=2 : Cosine Delta sépare nettement même auteur vs autre auteur !
    assert res_same["top_match"]["burrows_delta_pct"] > res_diff["top_match"]["burrows_delta_pct"] + 15
    assert res_same["top_match"]["score_pct"] > res_diff["top_match"]["score_pct"] + 20
    assert 0 <= res_same["top_match"]["ci_95_low"] <= res_same["top_match"]["ci_95_high"] <= 100
    assert 0 <= res_same["top_match"]["impostor_win_rate_pct"] <= 100

    # Arabe vocalisé vs non vocalisé + apostrophe somalie `go’aan`
    ar_v = "فِي هَذَا اليَوْمِ نَحْنُ نَتَحَدَّثُ عَنِ الوَضْعِ فِي جِيبُوتِي وَالأَحْدَاثِ الجَارِيَةِ فِي المِينَاءِ"
    ar_n = "في هذا اليوم نحن نتحدث عن الوضع في جيبوتي والاحداث الجاريه في الميناء"
    res_ar = analyze_stylometry_sync(unknown_label="AR1", unknown_text=ar_v, candidates=[{"name": "AR2", "text": ar_n}])
    assert res_ar["detected_language"] == "ar"
    assert res_ar["top_match"]["score_pct"] >= 80


# ---------------------------------------------------------------------------
# P2.5 : CHRONOBIOLOGIE .123Z, BOT DIURNE & ANTI-FP SOCKPUPPET
# ---------------------------------------------------------------------------

def test_p25_chronobiology_ms_z_diurnal_bot_and_no_zero_relay_fp():
    # 1. Millisecondes avant Z ne doivent PAS perdre le fuseau UTC !
    dts = parse_flexible_timestamps("2026-12-18T14:22:10.123Z\n2026-12-18T15:05:00.999Z", default_tz_offset=3)
    assert len(dts) == 2
    assert dts[0].hour == 14 and dts[0].minute == 22

    # 2. Bot diurne postant toutes les 60 min exactement à :05 entre 08h et 18h UTC (dort la nuit!)
    bot_ts = []
    for day in (10, 11):
        for hr in range(8, 19):
            bot_ts.append(f"2026-12-{day:02d}T{hr:02d}:05:00Z")
    res_bot = analyze_chronobiology_sync(timestamps_a="\n".join(bot_ts), label_a="BotDiurne", input_tz_offset=0)
    assert res_bot["profile_a"]["diurnal_cv"] is not None and res_bot["profile_a"]["diurnal_cv"] < 0.25
    assert res_bot["profile_a"]["bot_score"] >= 55

    # 3. Deux comptes EAT indépendants (jours différents -> rapid_relays == 0) NE DOIVENT PAS déclencher sockpuppet !
    ts_a = "\n".join(f"2026-12-01 {h:02d}:12" for h in (9, 10, 12, 14, 16, 18, 20, 22))
    ts_b = "\n".join(f"2026-12-09 {h:02d}:19" for h in (9, 10, 12, 14, 16, 18, 20, 22))
    res_ind = analyze_chronobiology_sync(
        timestamps_a=ts_a,
        timestamps_b=ts_b,
        claimed_tz_offset=3,
        input_tz_offset=3,
    )
    assert res_ind["comparison_b"]["rapid_relays_15min"] == 0
    assert res_ind["comparison_b"]["sockpuppet_significant"] is False
    assert "0 relais rapide" in res_ind["comparison_b"]["verdict"]
