"""
Tests automatisés V9.0 — Centre SOCMINT & Démasquage de Comptes Avatars (Sockpuppet Unmasker).
Couvre :
1. Schéma SQLite v13 (`socmint_investigations`), garde-fous Anti-SSRF & mutations de pseudos (62 plateformes).
2. Autopsie Forensique d'Avatar : grille oculaire StyleGAN (`stylegan_grid.png`), marqueurs IA,
   clustering multi-comptes (`pHash DCT` + miroir), rapport A4 SHA-256 & rattachement Dossier SDAT.
3. Stylométrie Forensique Multilingue (Burrows' Delta + N-grammes + emojis/tics) distinguant le vrai auteur d'un témoin.
4. Chronobiologie 24h×7j : détection d'incohérence de fuseau horaire (opérateur USA prétendant être à Djibouti UTC+3),
   score Bot et corrélation de relais rapide entre 2 comptes.
5. Analyseur de fil social (astroturfing / commentaires copiés-collés + `+253` + `@handles`),
   détecteur interne de Campagnes Coordonnées (CIB / DISARM) et générateur d'opérateurs SOCMINT.
"""

from __future__ import annotations

import io
from datetime import datetime, timedelta, timezone

from PIL import Image, ImageDraw, ImageOps

from app.database import SCHEMA_VERSION, get_db_connection
from app.services.socmint_engine import SOCMINT_PLATFORMS, generate_username_mutations


def _make_stylegan_like_avatar(*, mirror: bool = False, inject_ai_tag: bool = True) -> bytes:
    """Crée un avatar carré 512x512 symétrique autour des coordonnées oculaires StyleGAN (37%/63%, 47%)."""
    img = Image.new("RGB", (512, 512), (210, 185, 165))
    draw = ImageDraw.Draw(img)
    # Ovale visage centré + deux yeux symétriques exactement à (37%, 47%) et (63%, 47%)
    draw.ellipse([110, 70, 402, 455], fill=(225, 190, 165), outline=(140, 100, 80), width=3)
    ey = int(512 * 0.47)
    lx = int(512 * 0.37)
    rx = int(512 * 0.63)
    for ex in (lx, rx):
        draw.ellipse([ex - 22, ey - 12, ex + 22, ey + 12], fill=(250, 250, 250), outline=(40, 30, 25), width=2)
        draw.ellipse([ex - 9, ey - 9, ex + 9, ey + 9], fill=(25, 25, 35))
    draw.line([(230, 325), (282, 325)], fill=(120, 80, 70), width=3)
    draw.arc([205, 365, 307, 420], start=10, end=170, fill=(170, 70, 75), width=4)
    if mirror:
        img = ImageOps.mirror(img)
    buf = io.BytesIO()
    img.save(buf, format="JPEG", quality=88)
    raw = buf.getvalue()
    if inject_ai_tag:
        raw = raw + b"<!-- Stable Diffusion synthetic portrait -->"
    return raw


def test_v90_schema_v13_platforms_mutations_and_ssrf(client, isolated_env):
    with get_db_connection() as conn:
        ver = conn.execute("PRAGMA user_version").fetchone()[0]
    assert SCHEMA_VERSION >= 14
    assert ver == SCHEMA_VERSION
    assert len(SOCMINT_PLATFORMS) >= 60

    muts = generate_username_mutations("ahmed_djib99")
    assert any("253" in m for m in muts)
    assert any("." in m for m in muts)

    # Anti-SSRF sur URLs avatar & profil social
    assert client.post("/api/socmint/avatar-analyze-url", json={"avatar_url": "http://127.0.0.1:8080/a.jpg"}).status_code == 403
    assert client.post("/api/socmint/profile-url", json={"url": "http://169.254.169.254/latest"}).status_code == 403


def test_v90_avatar_stylegan_grid_clustering_report_and_case_attach(client, isolated_env):
    # 1. Analyser un premier avatar synthétique 512x512
    raw1 = _make_stylegan_like_avatar(mirror=False, inject_ai_tag=True)
    r1 = client.post(
        "/api/socmint/avatar-analyze-file",
        files={"file": ("fake_profile_1.jpg", raw1, "image/jpeg")},
        data={"target_handle": "fb:@compte_avatar_1"},
    )
    assert r1.status_code == 201
    res1 = r1.json()
    inv1_id = res1["investigation"]["id"]
    assert res1["geometry"]["is_ai_standard_dim"] is True
    assert res1["ai_face_score"] >= 60
    assert client.get(f"/api/socmint/{inv1_id}/asset/stylegan_grid.png").status_code == 200
    assert client.get(f"/api/socmint/{inv1_id}/asset/avatar.jpg").status_code == 200

    # 2. Soumettre la MÊME photo retournée en MIROIR sous un 2e compte -> le clustering multi-comptes doit l'attraper !
    raw2 = _make_stylegan_like_avatar(mirror=True, inject_ai_tag=False)
    r2 = client.post(
        "/api/socmint/avatar-analyze-file",
        files={"file": ("fake_profile_2_mir.jpg", raw2, "image/jpeg")},
        data={"target_handle": "tiktok:@compte_avatar_2"},
    )
    assert r2.status_code == 201
    res2 = r2.json()
    assert len(res2["cluster_matches"]) >= 1
    assert res2["cluster_matches"][0]["ref_code"] == res1["investigation"]["case_code"]

    # 3. Rattacher au Dossier SDAT + Rapport A4 + Suppression propre
    case_id = client.post("/api/cases", json={"title": "Réseau Faux Comptes Djibouti", "theater": "Djibouti"}).json()["id"]
    att = client.post(f"/api/socmint/{inv1_id}/attach-case", json={"case_id": case_id, "note": "Avatar IA confirmé"})
    assert att.status_code == 200
    assert att.json()["case_id"] == case_id
    rep = client.get(f"/api/socmint/{inv1_id}/report")
    assert rep.status_code == 200
    assert "Empreinte d'intégrité SHA-256" in rep.text
    assert client.delete(f"/api/socmint/{inv1_id}").status_code == 200


def test_v90_stylometry_distinguishes_true_author_from_unrelated_control(client, isolated_env):
    unknown_avatar = (
        "Franchement c est incroyable ce qui se passe au port de Doraleh... "
        "Les gens doivent savoir la verite !! Partagez massivement svp 🔥🇩🇯 "
        "On nous cache tout depuis des mois... reveillez vous !! 🔥🇩🇯"
    )
    real_author_suspect = (
        "Franchement c est grave ce qui se passe au port de Doraleh... "
        "Tout le monde doit connaitre la verite !! Partagez svp 🔥🇩🇯 "
        "Ils nous cachent les chiffres depuis des mois... reveillez vous !! 🔥🇩🇯"
    )
    unrelated_formal = (
        "Le conseil d'administration de l'autorité portuaire a publié ce mardi un communiqué "
        "technique relatif aux investissements logistiques du troisième trimestre conformément au plan annuel."
    )

    r = client.post(
        "/api/socmint/stylometry",
        json={
            "unknown_label": "@DjibTruthAnonymous",
            "unknown_text": unknown_avatar,
            "candidates": [
                {"name": "Suspect A (Compte Principal)", "text": real_author_suspect},
                {"name": "Compte Témoin Institutionnel", "text": unrelated_formal},
            ],
        },
    )
    assert r.status_code == 200
    data = r.json()
    assert data["top_match"]["candidate_name"] == "Suspect A (Compte Principal)"
    assert data["rankings"][0]["score_pct"] > data["rankings"][1]["score_pct"] + 25
    assert any("🔥" in e or "🇩🇯" in e for e in data["top_match"]["shared_emojis"])


def test_v90_chronobiology_detects_timezone_lie_and_rapid_sockpuppet_relay(client, isolated_env):
    # Opérateur postant entre 14h et 03h UTC (dort entre 05h et 12h UTC = sommeil USA Est UTC-5 !)
    # mais qui prétend être à Djibouti (UTC+3) -> doit déclencher tz_mismatch_alert !
    ts_a = "\n".join([
        "2026-12-10 15:10", "2026-12-10 17:22", "2026-12-10 19:45", "2026-12-10 22:05",
        "2026-12-11 01:12", "2026-12-11 02:30", "2026-12-11 16:04", "2026-12-11 20:18",
        "2026-12-12 00:40", "2026-12-12 18:11", "2026-12-12 21:50", "2026-12-13 01:05",
    ])
    # Compte B relaye systématiquement 4 minutes après Compte A (0 collision exacte!)
    ts_b = "\n".join([
        "2026-12-10 15:14", "2026-12-10 17:26", "2026-12-10 19:49", "2026-12-10 22:09",
        "2026-12-11 01:16", "2026-12-11 16:08", "2026-12-11 20:22", "2026-12-12 18:15",
    ])
    r = client.post(
        "/api/socmint/chronobiology",
        json={
            "label_a": "@PseudoDjibFake",
            "timestamps_a": ts_a,
            "claimed_tz_offset": 3,
            "input_tz_offset": 0,
            "label_b": "@AmplificateurB",
            "timestamps_b": ts_b,
        },
    )
    assert r.status_code == 200
    d = r.json()
    assert d["profile_a"]["tz_mismatch_alert"] is True
    assert d["comparison_b"]["rapid_relays_15min"] >= 6
    assert d["comparison_b"]["exact_collisions_5s"] == 0


def test_v90_thread_astroturfing_internal_cib_and_dorks(client, isolated_env):
    # 1. Fil de commentaires avec meute copiée-collée + numéro +253 + @mentions
    thread_txt = "\n".join([
        "UserAlpha : Partagez massivement cette vidéo censurée avant suppression #Djibouti @alerte_djib",
        "UserBeta : Partagez massivement cette vidéo censurée avant suppression #Djibouti +253 77 12 34 56",
        "UserGamma : Partagez massivement cette vidéo censurée avant suppression #Djibouti @alerte_djib",
        "CitoyenNormal : Quelqu'un a vérifié la date réelle de cette vidéo ?",
    ])
    rt = client.post("/api/socmint/thread-analyze", json={"raw_text": thread_txt, "platform": "facebook"})
    assert rt.status_code == 200
    td = rt.json()
    assert len(td["copypaste_clusters"]) >= 1
    assert td["copypaste_clusters"][0]["count"] == 3
    assert any("77 12 34 56" in p for p in td["phones"])
    assert any(m["handle"] == "@alerte_djib" for m in td["top_mentions"])

    # 2. Campagne coordonnée interne CIB (>= 3 sources distinctes en < 15 min)
    t0 = datetime.now(timezone.utc) - timedelta(hours=2)
    with get_db_connection() as conn:
        for i, src in enumerate(("Canal_TG_1", "Canal_TG_2", "Canal_TG_3")):
            ts = (t0 + timedelta(minutes=i * 4)).isoformat()
            conn.execute(
                """
                INSERT INTO articles (guid_hash, title, title_fr, url, source_name, published_at, summary, content_clean, engine, ai_cluster_id, created_at)
                VALUES (?, 'Rumeur coordonnee coupure portuaire', 'Rumeur coordonnee coupure portuaire', ?, ?, ?, 's', 'c', 'telegram', 999, ?)
                """,
                (f"cib-test-{i}", f"https://t.me/{src}/1", src, ts, ts),
            )
        conn.commit()

    rcib = client.get("/api/socmint/cib-campaigns?hours=24&window_minutes=30")
    assert rcib.status_code == 200
    cib = rcib.json()
    assert cib["campaigns_detected"] >= 1
    assert cib["campaigns"][0]["patient_zero_source"] == "Canal_TG_1"

    # 3. Opérateurs SOCMINT Pro
    rdk = client.post("/api/socmint/dorks", json={"query": "ahmed_djib", "city": "Djibouti", "date_from": "2026-01-01"})
    assert rdk.status_code == 200
    assert len(rdk.json()["dorks"]) >= 8
