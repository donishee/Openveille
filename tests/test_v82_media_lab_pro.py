"""
Tests automatisés V8.2 — Labo Média OSINT SDAT XXL (6 briques complètes, 0 clé API).
Couvre :
1. Schéma SQLite v12 (`verify_fingerprints`), Auto-Crop anti-bandeaux, ELA réglable + score,
   Carte de Bruit (Noise), Détecteur de Clones (Copy-Move), Tables JPEG (DQT) + FFT 2D,
   OCR multilingue, Crop ROI interactif et Mémoire Interne Multi-Invariante (dHash/pHash/Miroir).
2. Vidéo réelle avec piste audio : Top 3 plans par netteté, Spectrogramme Audio FFmpeg,
   deep_probe, OCR multi-plans, extraction/transcription audio + rejet Afar (`aa`).
3. Météo Historique (Open-Meteo Archive) + Ombres Solaires, Rattachement Dossier SDAT
   et Scellé Probatoire SHA-256 + Certificat A4.
"""

from __future__ import annotations

import io
import subprocess
from pathlib import Path

from PIL import Image, ImageDraw, ImageOps

from app.database import SCHEMA_VERSION, get_db_connection
from app.services.video_archiver import _detect_ffmpeg


def _make_v82_test_image(*, with_bars: bool = True, with_clone: bool = True, mirror: bool = False) -> bytes:
    h_tot = 480 if with_bars else 320
    y_off = 80 if with_bars else 0
    img = Image.new("RGB", (480, h_tot), (0, 0, 0))
    draw = ImageDraw.Draw(img)

    # Fond texturé non-répétitif
    for y in range(y_off, y_off + 320):
        draw.line([(0, y), (480, y)], fill=(30 + (y - y_off) // 2, 70 + (y - y_off) // 3, 180 - (y - y_off) // 3))

    # Motif complexe 2D puis dupliqué (clone Copy-Move)
    for dx in range(0, 64, 4):
        for dy in range(0, 64, 4):
            c = ((dx * 11 + dy * 17) % 255, (dx * 5 + dy * 3) % 255, (dx * 7 + dy * 13) % 255)
            draw.rectangle([40 + dx, y_off + 40 + dy, 43 + dx, y_off + 43 + dy], fill=c)

    if with_clone:
        patch = img.crop((40, y_off + 40, 104, y_off + 104))
        img.paste(patch, (260, y_off + 120))

    # Bandeau texte clair pour OCR
    draw.rectangle([40, y_off + 240, 440, y_off + 295], fill=(10, 15, 30))
    draw.text((70, y_off + 260), "DJIBOUTI PORT 2024", fill=(255, 255, 255))

    if mirror:
        img = ImageOps.mirror(img)

    buf = io.BytesIO()
    img.save(buf, format="JPEG", quality=80)
    return buf.getvalue()


def _make_mp4_with_audio(tmp_path: Path) -> bytes:
    ff_exe, _ = _detect_ffmpeg()
    assert ff_exe is not None
    out_mp4 = tmp_path / "sample_av.mp4"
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
            "-f",
            "lavfi",
            "-i",
            "sine=frequency=660:duration=3",
            "-c:v",
            "libx264",
            "-pix_fmt",
            "yuv420p",
            "-c:a",
            "aac",
            "-shortest",
            str(out_mp4),
        ],
        check=True,
        timeout=25,
    )
    return out_mp4.read_bytes()


def _fake_reverse_factory(earliest_date: str = "2020-05-12"):
    async def _fake_reverse(image_path: Path, public_image_url: str = "", apply_auto_crop: bool = True):
        return {
            "blocked_by_sovereign_mode": False,
            "searched_at": "2026-12-20T00:00:00+00:00",
            "earliest_web_date": earliest_date,
            "earliest_web_source": "TinEye — archive.example",
            "tineye": {
                "status": "ok",
                "count": 1,
                "search_url": "https://tineye.com/",
                "items": [{"crawl_date": earliest_date, "domain": "archive.example", "url": "https://archive.example/old", "title": "old", "size": "480x320"}],
            },
            "yandex": {"status": "ok", "count": 0, "total_raw": 0, "search_url": "https://yandex.com/images/", "items": []},
            "google_lens": {"status": "ok", "count": 0, "search_url": "https://www.google.com/search?vsrid=V82", "items": []},
            "baidu": {"status": "ok", "count": 0, "search_url": "", "items": []},
            "manual_links": {"tineye": "https://tineye.com/", "yandex": "https://yandex.com/images/", "google_lens": "https://www.google.com/search?vsrid=V82", "bing": "https://www.bing.com/visualsearch"},
        }
    return _fake_reverse


def test_v82_schema_v12_auto_crop_forensics_lab_roi_and_memory_recycling(client, isolated_env, monkeypatch):
    with get_db_connection() as conn:
        ver = conn.execute("PRAGMA user_version").fetchone()[0]
    assert SCHEMA_VERSION == 12
    assert ver == 12

    monkeypatch.setattr("app.services.media_verifier.run_reverse_image_search", _fake_reverse_factory("2020-05-12"))

    img1 = _make_v82_test_image(with_bars=True, with_clone=True, mirror=False)
    r = client.post(
        "/api/verify/analyze-file",
        files={"file": ("tiktok_barres_clone.jpg", img1, "image/jpeg")},
        data={"auto_reverse_search": "true"},
    )
    assert r.status_code == 201
    res = r.json()
    vid = res["id"]

    # 1. Auto-Crop, Noise, Copy-Move Clones, DQT JPEG ~80, OCR
    assert res["forensics"]["auto_crop"]["trimmed"] is True
    assert res["forensics"]["noise_asset"] == "noise.png"
    assert client.get(f"/api/verify/{vid}/asset/noise.png").status_code == 200
    assert res["forensics"]["clone_report"]["suspicious"] is True
    assert res["forensics"]["clones_asset"] == "clones.png"
    assert client.get(f"/api/verify/{vid}/asset/clones.png").status_code == 200
    assert res["forensics"]["dqt_fft"]["estimated_quality"] == 80
    assert res["forensics"]["ocr"]["raw_text"] != ""

    # 2. ELA réglable en direct
    r_ela = client.get(f"/api/verify/{vid}/ela-custom?quality=84&scale=24&keyframe_index=0")
    assert r_ela.status_code == 200
    assert r_ela.headers["content-type"] == "image/png"
    assert "x-ela-anomaly-score" in r_ela.headers

    # 3. Recherche inversée sur Zone ROI (Crop interactif)
    monkeypatch.setattr("app.services.media_verifier.run_reverse_image_search", _fake_reverse_factory("2018-02-10"))
    r_roi = client.post(
        f"/api/verify/{vid}/reverse-search-roi",
        json={"keyframe_index": 0, "x": 0.1, "y": 0.2, "w": 0.4, "h": 0.4, "label": "Écusson"},
    )
    assert r_roi.status_code == 200
    res_roi = r_roi.json()
    assert "roi_1" in res_roi["reverse_results"]
    assert res_roi["earliest_date_found"] == "2018-02-10"
    assert client.get(f"/api/verify/{vid}/asset/roi_1.jpg").status_code == 200

    # Rapport A4 gère bien roi_1 sans erreur
    r_rep = client.get(f"/api/verify/{vid}/report")
    assert r_rep.status_code == 200
    assert "Zone ROI" in r_rep.text

    # 4. Mémoire interne multi-invariante : soumettre la MÊME image retournée en MIROIR -> détectée automatiquement !
    monkeypatch.setattr("app.services.media_verifier.run_reverse_image_search", _fake_reverse_factory(""))
    img_mir = _make_v82_test_image(with_bars=True, with_clone=True, mirror=True)
    r2 = client.post(
        "/api/verify/analyze-file",
        files={"file": ("whatsapp_miroir.jpg", img_mir, "image/jpeg")},
        data={"auto_reverse_search": "false"},
    )
    assert r2.status_code == 201
    res2 = r2.json()
    mem = res2["forensics"]["local_dhash"]["verify_memory_match"]
    assert mem is not None
    assert mem["verify_code"] == res["verify_code"]
    assert mem["mirrored"] is True


def test_v82_video_top3_scan_spectrogram_ocr_all_and_audio_extract(client, isolated_env, tmp_path, monkeypatch):
    monkeypatch.setattr("app.services.media_verifier.run_reverse_image_search", _fake_reverse_factory("2021-09-01"))
    mp4_bytes = _make_mp4_with_audio(tmp_path)

    r = client.post(
        "/api/verify/analyze-file",
        files={"file": ("clip_audio_test.mp4", mp4_bytes, "video/mp4")},
        data={"auto_reverse_search": "true"},
    )
    assert r.status_code == 201
    res = r.json()
    vid = res["id"]

    assert res["media_type"] == "video"
    assert any(k.get("is_recommended") for k in res["keyframes"])
    assert all(isinstance(k.get("sharpness_score"), (int, float)) for k in res["keyframes"])
    assert res["forensics"]["spectrogram_asset"] == "spectrogram.png"
    assert client.get(f"/api/verify/{vid}/asset/spectrogram.png").status_code == 200
    assert res["forensics"]["video_container"]["deep_probe"]["has_audio"] is True

    # Scan Top 3 plans + OCR multi-plans
    assert client.post(f"/api/verify/{vid}/scan-top-frames").status_code == 200
    assert client.post(f"/api/verify/{vid}/ocr", json={"all_keyframes": True}).status_code == 200

    # Rejet explicite de l'afar (aa) + extraction piste audio WAV
    assert client.post(f"/api/verify/{vid}/transcribe", json={"language": "aa"}).status_code == 400
    r_tr = client.post(f"/api/verify/{vid}/transcribe", json={"language": "fr"})
    assert r_tr.status_code == 200
    assert r_tr.json()["forensics"]["audio_transcript"]["audio_asset"] == "audio.wav"
    assert client.get(f"/api/verify/{vid}/asset/audio.wav").status_code == 200


def test_v82_weather_chrono_case_attach_and_evidence_seal(client, isolated_env, monkeypatch):
    monkeypatch.setattr("app.services.media_verifier.run_reverse_image_search", _fake_reverse_factory("2022-03-10"))

    img = _make_v82_test_image(with_bars=False, with_clone=False)
    r = client.post(
        "/api/verify/analyze-file",
        files={"file": ("scene_djibouti.jpg", img, "image/jpeg")},
        data={"auto_reverse_search": "false"},
    )
    assert r.status_code == 201
    vid = r.json()["id"]

    # 1. Météo Historique + Ombres Solaires (mock Open-Meteo pour exécution 100 % offline)
    async def _fake_weather(**kwargs):
        return {
            "location_name": "Djibouti-Ville (Djibouti)",
            "lat": 11.5886,
            "lon": 43.1451,
            "date": "2024-04-15",
            "hour_local": 14,
            "tz_offset_hours": 3,
            "weather": {"available": True, "blocked_by_sovereign_mode": False, "source": "Open-Meteo Archive", "condition_fr": "Ciel dégagé", "temperature_c": 32.5, "precipitation_mm": 0.0, "cloud_cover_pct": 10, "wind_kmh": 14.0},
            "solar": {"lat": 11.5886, "lon": 43.1451, "datetime_utc": "2024-04-15T11:00:00+00:00", "solar_elevation_deg": 61.0, "solar_azimuth_deg": 275.0, "sun_compass": "Ouest", "shadow_azimuth_deg": 95.0, "shadow_compass": "Est", "shadow_length_ratio": 0.55, "is_daylight": True, "verdict": "Jour confirmé"},
            "checklist": ["Jour confirmé", "Ciel sec et dégagé confirmé."],
            "checked_at": "2026-12-20T00:00:00+00:00",
        }

    monkeypatch.setattr("app.services.media_verifier.verify_historical_weather_and_sun", _fake_weather)
    r_wc = client.post(
        "/api/verify/weather-chrono",
        json={"city_query": "Djibouti", "date": "2024-04-15", "hour_local": 14, "verify_id": vid},
    )
    assert r_wc.status_code == 200
    assert r_wc.json()["weather"]["condition_fr"] == "Ciel dégagé"
    assert client.get(f"/api/verify/{vid}").json()["forensics"]["weather_chrono"]["location_name"] == "Djibouti-Ville (Djibouti)"

    # 2. Rattacher à un Dossier SDAT
    c_resp = client.post("/api/cases", json={"title": "Affaire Désinformation Vidéo", "theater": "Djibouti", "priority": "high"})
    assert c_resp.status_code == 201
    case_id = c_resp.json()["id"]

    r_att = client.post(f"/api/verify/{vid}/attach-case", json={"case_id": case_id, "note": "Pièce vérifiée SDAT"})
    assert r_att.status_code == 200
    assert r_att.json()["case_id"] == case_id
    c_detail = client.get(f"/api/cases/{case_id}").json()
    assert any("VÉRIF MÉDIA" in n["content"] for n in c_detail["notes"])

    # 3. Sceller comme Preuve Judiciaire SHA-256 + Certificat A4 + Vérification d'intégrité
    r_seal = client.post(f"/api/verify/{vid}/seal-evidence", json={"case_id": case_id, "note": "Scellé judiciaire V8.2"})
    assert r_seal.status_code == 201
    seal_data = r_seal.json()
    assert seal_data["seal_code"].startswith("SDAT-EV-")
    assert client.get(seal_data["certificate_url"]).status_code == 200
    assert client.post(f"/api/evidence/{seal_data['seal_id']}/verify").json()["valid"] is True
