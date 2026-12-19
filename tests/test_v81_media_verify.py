"""
Tests automatisés V8.1 — Poste Autonome de Vérification Média (Image & Vidéo Inversée).
Couvre : Anti-SSRF, upload image (EXIF + ELA heatmap + C2PA IA + dHash miroir local + verdict TinEye 2019),
upload vidéo réelle avec extraction de keyframes FFmpeg, recherche inversée sur un 2e plan clé, rapport A4 & suppression.
"""

from __future__ import annotations

import io
import subprocess
from datetime import datetime, timedelta, timezone
from pathlib import Path

from PIL import Image, ImageDraw, ImageOps

from app.database import SCHEMA_VERSION, get_db_connection
from app.services.image_forensics import compute_fingerprints_from_bytes, register_and_check_image_reuse_sync
from app.services.video_archiver import _detect_ffmpeg


def _make_rich_image_bytes(mirror: bool = False, inject_c2pa_ai: bool = False) -> bytes:
    img = Image.new("RGB", (400, 260), (20, 40, 80))
    draw = ImageDraw.Draw(img)
    for y in range(260):
        draw.line([(0, y), (400, y)], fill=(int(y * 0.6), 90, 220 - int(y * 0.5)))
    draw.rectangle([40, 120, 220, 220], fill=(15, 23, 42))
    draw.ellipse([280, 30, 360, 110], fill=(250, 204, 21))
    if mirror:
        img = ImageOps.mirror(img)
    buf = io.BytesIO()
    img.save(buf, format="JPEG", quality=92)
    raw = buf.getvalue()
    if inject_c2pa_ai:
        raw = raw + b"<!-- c2pa Midjourney Content Credentials -->"
    return raw


def _make_real_mp4_bytes(tmp_path: Path) -> bytes:
    """Génère un véritable petit MP4 de 3 secondes (changement de couleur) via notre FFmpeg local."""
    ff_exe, _ = _detect_ffmpeg()
    assert ff_exe is not None
    out_mp4 = tmp_path / "sample_test.mp4"
    subprocess.run(
        [
            ff_exe,
            "-hide_banner",
            "-loglevel",
            "error",
            "-y",
            "-f",
            "lavfi",
            "-i",
            "testsrc=duration=3:size=320x240:rate=10",
            "-c:v",
            "libx264",
            "-pix_fmt",
            "yuv420p",
            str(out_mp4),
        ],
        check=True,
        timeout=20,
    )
    return out_mp4.read_bytes()


def test_v81_schema_version_11_and_ssrf_guard(client, isolated_env):
    with get_db_connection() as conn:
        ver = conn.execute("PRAGMA user_version").fetchone()[0]
    assert SCHEMA_VERSION >= 11
    assert ver >= 11

    assert client.post("/api/verify/analyze-url", json={"url": "http://127.0.0.1:8080/x.jpg"}).status_code == 403
    assert client.post("/api/verify/analyze-url", json={"url": "http://169.254.169.254/latest"}).status_code == 403


def test_v81_image_verify_ela_c2pa_mirror_dhash_and_tineye_2019_verdict(client, isolated_env, monkeypatch):
    # Enregistrer une ancienne image (il y a 30 jours) dans media_fingerprints, puis soumettre sa version MIROIR !
    orig_bytes = _make_rich_image_bytes(mirror=False)
    dhash_orig, sha_orig = compute_fingerprints_from_bytes(orig_bytes)
    old_dt = (datetime.now(timezone.utc) - timedelta(days=30)).isoformat()
    with get_db_connection() as conn:
        cur = conn.execute(
            """
            INSERT INTO articles (guid_hash, title, url, source_name, published_at, summary, content_clean, engine, created_at)
            VALUES ('old-mirror-1', 'Scene originale 2026', 'https://example.org/old', 'Presse Ancienne', ?, 's', 'c', 'direct', ?)
            """,
            (old_dt, old_dt),
        )
        aid = int(cur.lastrowid)
        conn.commit()
    register_and_check_image_reuse_sync(aid, dhash_hex=dhash_orig, sha256=sha_orig)

    # Mocker la recherche inversée externe avec une 1ère apparition TinEye en 2019
    async def _fake_reverse(image_path: Path, public_image_url: str = ""):
        return {
            "blocked_by_sovereign_mode": False,
            "searched_at": "2026-12-20T00:00:00+00:00",
            "earliest_web_date": "2019-06-14",
            "earliest_web_source": "TinEye — reuters.com",
            "tineye": {
                "status": "ok",
                "count": 1,
                "search_url": "https://tineye.com/search/fake",
                "items": [{"crawl_date": "2019-06-14", "domain": "reuters.com", "url": "https://reuters.com/2019/06/old", "title": "old", "size": "800x600"}],
            },
            "yandex": {"status": "ok", "count": 1, "total_raw": 12, "search_url": "https://yandex.com/images/fake", "items": [{"title": "Archive 2019", "url": "https://news.example/2019/06/x", "domain": "news.example", "size": "800x600", "inferred_date": "2019-06-01"}]},
            "google_lens": {"status": "ok", "count": 0, "search_url": "https://www.google.com/search?vsrid=TEST", "items": []},
            "baidu": {"status": "ok", "count": 0, "search_url": "", "items": []},
            "manual_links": {"tineye": "https://tineye.com/", "yandex": "https://yandex.com/images/", "google_lens": "https://www.google.com/search?vsrid=TEST", "bing": "https://www.bing.com/visualsearch"},
        }

    monkeypatch.setattr("app.services.media_verifier.run_reverse_image_search", _fake_reverse)

    # Soumettre l'image MIROIR + marqueur C2PA/Midjourney
    mirrored_bytes = _make_rich_image_bytes(mirror=True, inject_c2pa_ai=True)
    r = client.post(
        "/api/verify/analyze-file",
        files={"file": ("whatsapp_suspect.jpg", mirrored_bytes, "image/jpeg")},
        data={"auto_reverse_search": "true"},
    )
    assert r.status_code == 201
    res = r.json()
    assert res["media_type"] == "image"
    assert res["verdict_level"] == "recycled_old"
    assert res["earliest_date_found"] == "2019-06-14"
    assert res["ela_asset"] == "ela.png"
    assert res["forensics"]["c2pa"]["has_ai_marker"] is True
    assert res["forensics"]["local_dhash"]["local_match"]["mirrored"] is True

    # Vérifier le service sécurisé de la carte ELA et du rapport A4
    r_ela = client.get(f"/api/verify/{res['id']}/asset/ela.png")
    assert r_ela.status_code == 200
    assert r_ela.headers["content-type"].startswith("image/png")

    r_rep = client.get(f"/api/verify/{res['id']}/report")
    assert r_rep.status_code == 200
    assert "2019-06-14" in r_rep.text
    assert res["sha256"] in r_rep.text


def test_v81_video_upload_real_ffmpeg_keyframes_and_reverse_search_on_frame(client, isolated_env, tmp_path, monkeypatch):
    mp4_bytes = _make_real_mp4_bytes(tmp_path)

    async def _fake_reverse(image_path: Path, public_image_url: str = ""):
        return {
            "blocked_by_sovereign_mode": False,
            "searched_at": "2026-12-20T00:00:00+00:00",
            "earliest_web_date": "2021-11-02",
            "earliest_web_source": "TinEye — youtube.com",
            "tineye": {"status": "ok", "count": 1, "search_url": "https://tineye.com/", "items": [{"crawl_date": "2021-11-02", "domain": "youtube.com", "url": "https://youtube.com/watch?v=old", "title": "old", "size": "320x240"}]},
            "yandex": {"status": "ok", "count": 0, "total_raw": 0, "search_url": "https://yandex.com/images/", "items": []},
            "google_lens": {"status": "ok", "count": 0, "search_url": "https://www.google.com/search?vsrid=VID", "items": []},
            "baidu": {"status": "ok", "count": 0, "search_url": "", "items": []},
            "manual_links": {"tineye": "https://tineye.com/", "yandex": "https://yandex.com/images/", "google_lens": "https://www.google.com/search?vsrid=VID", "bing": "https://www.bing.com/visualsearch"},
        }

    monkeypatch.setattr("app.services.media_verifier.run_reverse_image_search", _fake_reverse)

    r = client.post(
        "/api/verify/analyze-file",
        files={"file": ("clip_facebook.mp4", mp4_bytes, "video/mp4")},
        data={"auto_reverse_search": "true"},
    )
    assert r.status_code == 201
    res = r.json()
    assert res["media_type"] == "video"
    assert len(res["keyframes"]) >= 4
    assert res["earliest_date_found"] == "2021-11-02"
    assert res["verdict_level"] == "recycled_old"

    # Lancer la recherche inversée sur le plan clé #0 explicitement
    r_kf = client.post(f"/api/verify/{res['id']}/reverse-search", json={"keyframe_index": 0})
    assert r_kf.status_code == 200
    assert "0" in r_kf.json()["reverse_results"]

    # Vérifier qu'on peut servir le JPEG du plan clé #0
    kf0_name = res["keyframes"][0]["filename"]
    assert client.get(f"/api/verify/{res['id']}/asset/{kf0_name}").status_code == 200

    # Suppression propre
    assert client.delete(f"/api/verify/{res['id']}").status_code == 200
