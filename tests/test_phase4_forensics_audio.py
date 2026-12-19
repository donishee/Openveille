"""
Tests automatisés Phase 4 — OpenVeille V6.4 :
- T4.1 : Détection d'images recyclées (dHash 64-bit, redimensionnement/JPEG q=60, filtre logos génériques,
         Quality Gate RECYCLED_IMAGE, marquage manuel 1-clic, persistance 180 j indépendante de la purge 48 h).
- T4.2 : Transcription audio / radio / TV locale Whisper CPU (statut, rejet explicite Afar `aa` HTTP 400,
         plafond upload streamé HTTP 413, ingestion `audio_transcript` + FTS5/NER/stats,
         garde-fou Anti-SSRF FFmpeg `-protocol_whitelist http,https,tcp,tls` + `-t <= 900`,
         protection Chief PIN sur `/api/audio/streams`).
"""

from __future__ import annotations

import io
import os
from datetime import datetime, timedelta, timezone

from PIL import Image, ImageDraw

from app.core.config import reload_settings
from app.database import SCHEMA_VERSION, get_db_connection, purge_old_articles
from app.services.audio_service import build_safe_ffmpeg_stream_args
from app.services.image_forensics import (
    compute_fingerprints_from_bytes,
    hamming_distance_hex,
    register_and_check_image_reuse_sync,
)


def _make_scene_image_bytes(seed_variant: str = "scene_a", size=(400, 300), quality: int = 92) -> bytes:
    """Génère une image synthétique riche en gradients/formes pour des empreintes dHash réalistes."""
    img = Image.new("RGB", size, (18, 32, 58))
    draw = ImageDraw.Draw(img)
    w, h = size
    if seed_variant == "scene_a":
        # Horizon + navire + soleil asymétrique (gradient net horizontal)
        for y in range(h):
            c = int(20 + (y / h) * 160)
            draw.line([(0, y), (w, y)], fill=(c // 2, c, min(255, c + 40)))
        draw.rectangle([int(w * 0.12), int(h * 0.55), int(w * 0.65), int(h * 0.78)], fill=(15, 23, 42))
        draw.polygon(
            [(int(w * 0.65), int(h * 0.55)), (int(w * 0.85), int(h * 0.55)), (int(w * 0.72), int(h * 0.78))],
            fill=(15, 23, 42),
        )
        draw.ellipse([int(w * 0.72), int(h * 0.12), int(w * 0.88), int(h * 0.34)], fill=(250, 204, 21))
    elif seed_variant == "scene_b":
        # Motifs inversés / bandes diagonales distinctes
        for x in range(w):
            c = int(230 - (x / w) * 200)
            draw.line([(x, 0), (x, h)], fill=(c, 40, 255 - c))
        draw.rectangle([int(w * 0.50), int(h * 0.15), int(w * 0.92), int(h * 0.60)], fill=(245, 245, 245))
        draw.ellipse([int(w * 0.08), int(h * 0.45), int(w * 0.42), int(h * 0.88)], fill=(185, 28, 28))
    else:
        # Bannière / logo agence géométrique
        draw.rectangle([0, 0, w, h], fill=(12, 74, 110))
        draw.rectangle([int(w * 0.1), int(h * 0.25), int(w * 0.9), int(h * 0.75)], fill=(240, 249, 255))
        draw.rectangle([int(w * 0.2), int(h * 0.38), int(w * 0.5), int(h * 0.62)], fill=(220, 38, 38))

    buf = io.BytesIO()
    img.save(buf, format="JPEG", quality=quality)
    return buf.getvalue()


def _insert_article(
    guid: str,
    title: str,
    source_name: str,
    days_ago: float = 0.0,
    is_bookmarked: int = 0,
    local_image_path: str = "",
) -> int:
    dt = (datetime.now(timezone.utc) - timedelta(days=days_ago)).isoformat()
    with get_db_connection() as conn:
        cur = conn.execute(
            """
            INSERT INTO articles (
                guid_hash, title, url, source_name, published_at, summary, content_clean,
                is_bookmarked, sdat_rubrique, bulletin_included, local_image_path, engine, created_at
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 1, ?, 'direct', ?)
            """,
            (
                guid,
                title,
                f"https://example.org/{guid}",
                source_name,
                dt,
                title,
                title,
                is_bookmarked,
                "I. SITUATION SÉCURITAIRE & OPÉRATIONS" if is_bookmarked else None,
                local_image_path,
                dt,
            ),
        )
        conn.commit()
        return int(cur.lastrowid)


def test_schema_version_is_8(isolated_env):
    with get_db_connection() as conn:
        ver = conn.execute("PRAGMA user_version").fetchone()[0]
    assert SCHEMA_VERSION >= 8
    assert ver == SCHEMA_VERSION


def test_t41_recycled_image_detection_resized_recompressed_and_quality_gate(client, isolated_env):
    orig_bytes = _make_scene_image_bytes("scene_a", size=(480, 360), quality=95)
    recomp_bytes = _make_scene_image_bytes("scene_a", size=(240, 180), quality=60)
    distinct_bytes = _make_scene_image_bytes("scene_b", size=(400, 300), quality=85)

    dhash_orig, sha_orig = compute_fingerprints_from_bytes(orig_bytes)
    dhash_recomp, sha_recomp = compute_fingerprints_from_bytes(recomp_bytes)
    dhash_dist, sha_dist = compute_fingerprints_from_bytes(distinct_bytes)

    assert sha_orig != sha_recomp
    assert hamming_distance_hex(dhash_orig, dhash_recomp) <= 6
    assert hamming_distance_hex(dhash_orig, dhash_dist) > 6

    # Article 1 (il y a 10 jours)
    a1 = _insert_article("img-orig-1", "Incident maritime ancien", "Source Alpha", days_ago=10)
    r1 = register_and_check_image_reuse_sync(a1, dhash_hex=dhash_orig, sha256=sha_orig)
    assert r1["recycled"] is False

    # Reprise même jour (< 7 j) -> PAS de faux positif recyclage
    a_same_day = _insert_article("img-sameday", "Reprise simultanée", "Source Beta", days_ago=9.8)
    r_same = register_and_check_image_reuse_sync(a_same_day, dhash_hex=dhash_recomp, sha256=sha_recomp)
    assert r_same["recycled"] is False

    # Article 2 aujourd'hui (écart ~10 j) avec version redimensionnée/recompressée q=60 -> ALERTE RECYCLAGE
    a2 = _insert_article("img-recycled-2", "Photo recyclée présentée comme récente", "Canal Gamma", days_ago=0, is_bookmarked=1)
    r2 = register_and_check_image_reuse_sync(a2, dhash_hex=dhash_recomp, sha256=sha_recomp)
    assert r2["recycled"] is True
    assert r2["match"]["distance"] <= 6
    assert r2["match"]["days_apart"] >= 7.0
    assert r2["match"]["earliest_source"] == "Source Alpha"

    # Vérifier exposition API détail + liste + Quality Gate RECYCLED_IMAGE
    det = client.get(f"/api/articles/{a2}").json()
    assert det["image_recycled_flag"] is True
    assert det["image_recycled_match"]["earliest_source"] == "Source Alpha"
    fp_id = det["image_recycled_match"]["fingerprint_id"]

    qg = client.get("/api/bulletin/starred?period=all").json()["quality"]
    assert any(c["code"] == "RECYCLED_IMAGE" and a2 in c["article_ids"] for c in qg["checks"])

    # Image distincte -> 0 alerte
    a3 = _insert_article("img-distinct-3", "Photo originale distincte", "Source Delta", days_ago=0)
    r3 = register_and_check_image_reuse_sync(a3, dhash_hex=dhash_dist, sha256=sha_dist)
    assert r3["recycled"] is False

    # Marquage manuel 1-clic comme logo générique -> lève l'alerte
    mk = client.post(f"/api/media/fingerprints/{fp_id}/mark-generic")
    assert mk.status_code == 200
    assert mk.json()["found"] is True
    det_after = client.get(f"/api/articles/{a2}").json()
    assert det_after["image_recycled_flag"] is False
    assert det_after["image_recycled_match"] is None


def test_t41_generic_logo_auto_filter_and_manual_check_endpoint(client, isolated_env):
    logo_bytes = _make_scene_image_bytes("logo", size=(320, 200), quality=90)
    dhash_logo, sha_logo = compute_fingerprints_from_bytes(logo_bytes)

    # 4 occurrences sur la MÊME source -> auto-classé logo générique, 0 alerte même à J+25
    for idx in range(4):
        aid = _insert_article(f"logo-same-{idx}", f"Dépêche logo #{idx}", "Agence Officielle", days_ago=25 - idx)
        res = register_and_check_image_reuse_sync(aid, dhash_hex=dhash_logo, sha256=sha_logo)
        if idx == 3:
            assert res["is_generic_logo"] is True
            assert res["recycled"] is False

    a_later = _insert_article("logo-later", "Nouvelle dépêche avec même logo", "Agence Officielle", days_ago=0)
    res_later = register_and_check_image_reuse_sync(a_later, dhash_hex=dhash_logo, sha256=sha_logo)
    assert res_later["is_generic_logo"] is True
    assert res_later["recycled"] is False

    # Vérifier aussi 8 occurrences multi-sources en < 48 h -> auto-classé logo générique
    banner_bytes = _make_scene_image_bytes("scene_b", size=(300, 200), quality=88)
    dhash_ban, sha_ban = compute_fingerprints_from_bytes(banner_bytes)
    last_res = None
    for idx in range(8):
        aid = _insert_article(f"wire-multi-{idx}", f"Bannière dépêche #{idx}", f"Media {idx}", days_ago=0.1 * idx)
        last_res = register_and_check_image_reuse_sync(aid, dhash_hex=dhash_ban, sha256=sha_ban)
    assert last_res is not None and last_res["is_generic_logo"] is True

    # Endpoint POST /api/articles/{id}/check-image-reuse sur image locale (sans appel réseau)
    local_img_name = "test_local_check.jpg"
    local_path = os.path.join(str(isolated_env["media_dir"]), local_img_name)
    os.makedirs(str(isolated_env["media_dir"]), exist_ok=True)
    with open(local_path, "wb") as fh:
        fh.write(_make_scene_image_bytes("scene_a", size=(320, 240), quality=85))
    a_local = _insert_article("local-check-1", "Image locale vérifiée", "Source Locale", days_ago=0, local_image_path=f"/media/{local_img_name}")
    chk = client.post(f"/api/articles/{a_local}/check-image-reuse")
    assert chk.status_code == 200
    assert chk.json()["ok"] is True
    assert len(chk.json()["dhash_hex"]) == 16


def test_t41_fingerprints_survive_48h_article_purge(isolated_env):
    img_bytes = _make_scene_image_bytes("scene_a", size=(320, 240), quality=90)
    dhash, sha = compute_fingerprints_from_bytes(img_bytes)
    a_old = _insert_article("old-to-purge", "Ancien article non étoilé", "Source Archive", days_ago=5, is_bookmarked=0)
    register_and_check_image_reuse_sync(a_old, dhash_hex=dhash, sha256=sha)

    deleted = purge_old_articles(hours=48)
    assert deleted >= 1

    # L'article brut est purgé, mais son empreinte reste en base pendant 180 jours
    with get_db_connection() as conn:
        art_left = conn.execute("SELECT COUNT(*) FROM articles WHERE id = ?", (a_old,)).fetchone()[0]
        fp_left = conn.execute("SELECT COUNT(*) FROM media_fingerprints WHERE dhash_hex = ?", (dhash,)).fetchone()[0]
    assert art_left == 0
    assert fp_left == 1


def test_t42_audio_status_afar_reject_size_cap_and_mocked_ingestion(client, isolated_env, monkeypatch):
    # 1. Statut & matrice linguistique honnête
    st = client.get("/api/audio/status")
    assert st.status_code == 200
    body = st.json()
    assert set(body["languages"].keys()) == {"fr", "en", "ar", "am", "so"}
    assert any(u["code"] == "aa" for u in body["unsupported_languages"])

    # 2. Rejet explicite de l'afar (`aa`) en HTTP 400
    resp_aa = client.post(
        "/api/audio/upload",
        data={"title": "Test Afar", "language": "aa", "category": "Djibouti"},
        files={"file": ("extrait.mp3", b"ID3" + b"\x00" * 512, "audio/mpeg")},
    )
    assert resp_aa.status_code == 400
    assert "afar" in resp_aa.json()["detail"].lower()

    # 3. Plafond strict de taille en streaming (HTTP 413)
    monkeypatch.setenv("AUDIO_MAX_UPLOAD_MB", "5")
    reload_settings()
    oversized = b"A" * (5 * 1024 * 1024 + 8192)
    resp_big = client.post(
        "/api/audio/upload",
        data={"title": "Trop gros", "language": "fr"},
        files={"file": ("big.mp3", oversized, "audio/mpeg")},
    )
    assert resp_big.status_code == 413

    # 4. Ingestion complète avec backend Whisper mocké (zéro GPU / zéro poids modèle)
    async def _fake_whisper(audio_path: str, language: str):
        return (
            "[00:00] Communiqué radio Djibouti sur la sécurité du port de Doraleh et du détroit de Bab-el-Mandeb.",
            42.5,
        )

    monkeypatch.setattr("app.services.audio_service._run_transcription_backend", _fake_whisper)
    resp_ok = client.post(
        "/api/audio/upload",
        data={"title": "Flash Radio RTD — Port de Doraleh", "language": "am", "category": "Djibouti"},
        files={"file": ("rtd.mp3", b"ID3" + b"\x11" * 1024, "audio/mpeg")},
    )
    assert resp_ok.status_code == 200
    payload = resp_ok.json()
    assert payload["status"] == "completed"
    assert "[Transcription auto AM — à vérifier]" in payload["quality_warning"]
    art_id = payload["article_id"]

    # Vérifier article ingéré + NER/FTS5 + stats by_engine["audio_transcript"] + historique jobs
    art = client.get(f"/api/articles/{art_id}").json()
    assert art["engine"] == "audio_transcript"
    assert "Doraleh" in art["content_clean"]
    assert "[Transcription auto AM — à vérifier]" in art["content_clean"]

    search = client.get("/api/articles?search=Doraleh&period=all").json()
    assert any(it["id"] == art_id for it in search["items"])

    stats = client.get("/api/stats").json()
    assert stats["by_engine"].get("audio_transcript", 0) >= 1

    jobs = client.get("/api/audio/jobs").json()
    assert len(jobs) >= 1
    assert jobs[0]["article_id"] == art_id


def test_t42_ffmpeg_ssrf_whitelist_and_streams_chief_guard(client, isolated_env, monkeypatch):
    # 1. Vérifier la liste blanche FFmpeg et le bornage durée <= 900s
    args = build_safe_ffmpeg_stream_args("https://stream.rfi.fr/live.mp3", "/tmp/cap.wav", duration_sec=3600)
    idx_wl = args.index("-protocol_whitelist")
    assert args[idx_wl + 1] == "http,https,tcp,tls"
    idx_t = args.index("-t")
    assert int(args[idx_t + 1]) == 900

    # 2. Protection Chief PIN + Anti-SSRF sur /api/audio/streams
    monkeypatch.setenv("SDAT_CHIEF_PIN", "482910")
    reload_settings()

    # Sans déverrouillage Chef -> HTTP 403
    unauth = client.post(
        "/api/audio/streams",
        json={"name": "Radio Test", "stream_url": "https://stream.example.org/live.mp3", "language": "fr"},
    )
    assert unauth.status_code == 403

    # Déverrouillage mode Chef
    unlock = client.post("/api/actor/chief-unlock", json={"pin": "482910", "actor_name": "Chef SDAT"})
    assert unlock.status_code == 200

    # URL loopback locale -> bloquée Anti-SSRF (HTTP 400)
    ssrf_resp = client.post(
        "/api/audio/streams",
        json={"name": "Flux Local Interdit", "stream_url": "http://127.0.0.1:8080/live.mp3", "language": "fr"},
    )
    assert ssrf_resp.status_code == 400

    # URL publique valide (mock validation DNS pour environnement offline)
    async def _allow_public(url: str) -> str:
        return url

    monkeypatch.setattr("app.routers.audio.validate_external_url", _allow_public)
    created = client.post(
        "/api/audio/streams",
        json={"name": "RFI Afrique", "stream_url": "https://live.rfi.fr/rfiafrique.mp3", "language": "fr", "duration_sec": 120},
    )
    assert created.status_code == 201
    sid = created.json()["id"]

    listed = client.get("/api/audio/streams").json()
    assert any(s["id"] == sid and s["name"] == "RFI Afrique" for s in listed)

    deleted = client.delete(f"/api/audio/streams/{sid}")
    assert deleted.status_code == 200
