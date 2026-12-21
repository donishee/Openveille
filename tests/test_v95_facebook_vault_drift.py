"""
Tests automatisés V9.5 — Sanctuarisation Locale des Médias Facebook (anti-expiration `oe=`)
& Détection d'Identity Drift / Éditions / Suppressions de publications.
100 % déterministe et hors ligne (mocks `safe_fetch`, zéro appel réseau externe).
"""

from __future__ import annotations

import io
import json
from pathlib import Path
from typing import Dict, List

import pytest
from PIL import Image, ImageDraw

from app.core.config import get_settings
from app.core.security import SafeFetchResult
from app.database import SCHEMA_VERSION, get_db_connection
from app.services.facebook_monitor import (
    classify_facebook_post_permalink_html,
    extract_clean_facebook_bio,
    parse_followers_count,
    resolve_fb_vault_file,
    vault_facebook_image_bytes_sync,
)


def _make_jpeg_bytes(pattern: str = "blue_circle", size: tuple = (320, 320)) -> bytes:
    """Génère des images JPEG visuellement très distinctes (Hamming dHash élevé entre motifs)."""
    img = Image.new("RGB", size, (15, 25, 45) if pattern == "blue_circle" else (240, 220, 40))
    draw = ImageDraw.Draw(img)
    if pattern == "blue_circle":
        draw.ellipse((40, 40, 280, 280), fill=(30, 144, 255), outline=(255, 255, 255), width=8)
        draw.rectangle((110, 140, 210, 200), fill=(255, 255, 255))
    elif pattern == "red_stripes":
        for y in range(0, size[1], 32):
            draw.rectangle((0, y, size[0], y + 16), fill=(220, 30, 50))
        draw.polygon([(20, 290), (160, 20), (300, 290)], fill=(10, 10, 10))
    else:
        for x in range(0, size[0], 40):
            draw.rectangle((x, 0, x + 20, size[1]), fill=(20, 160, 90))
        draw.line((0, 0, size[0], size[1]), fill=(255, 255, 255), width=14)
    buf = io.BytesIO()
    img.save(buf, format="JPEG", quality=90)
    return buf.getvalue()


def _make_multi_story_ssr_html(
    *,
    title: str = "Présidence de la République de Djibouti",
    desc: str = "Présidence de la République de Djibouti. 25 170 followers · 285 en parlent. Page officielle.",
    avatar_url: str = "https://scontent.fjib1-1.fna.fbcdn.net/v/t39.30808-1/avatar_v1.jpg?oe=TOKEN1",
    stories: List[Dict] | None = None,
) -> str:
    stories = stories or []
    nodes = []
    for st in stories:
        attachments = []
        for img_u in st.get("images", []):
            attachments.append({"media": {"image": {"width": 1280, "height": 720, "uri": img_u}}})
        nodes.append(
            {
                "node": {
                    "__typename": "Story",
                    "actors": [{"name": title}],
                    "comet_sections": {
                        "context_layout": {
                            "story": {
                                "comet_sections": {
                                    "metadata": [
                                        {"story": {"creation_time": st["creation_time"], "url": st["post_url"]}}
                                    ]
                                }
                            }
                        },
                        "content": {
                            "story": {
                                "message": {"text": st["text"]},
                                "attachments": attachments,
                            }
                        },
                        "feedback": {
                            "story": {
                                "feedback_context": {
                                    "feedback_target_with_context": {
                                        "ufi_renderer": {
                                            "feedback": {
                                                "reaction_count": {"count": st.get("reactions", 50)},
                                                "total_comment_count": st.get("comments", 5),
                                                "share_count": {"count": st.get("shares", 3)},
                                            }
                                        }
                                    }
                                }
                            }
                        },
                    },
                }
            }
        )
    return f"""<!DOCTYPE html>
<html><head>
  <title>{title} | Facebook</title>
  <meta property="og:title" content="{title}" />
  <meta property="og:description" content="{desc}" />
  <meta property="og:image" content="{avatar_url}" />
  <meta property="og:url" content="https://www.facebook.com/PresidenceDjibouti" />
</head><body>
  <script type="application/json">{json.dumps({"require": [["Relay", "prefetched", nodes]]})}</script>
</body></html>"""


def test_v95_followers_parser_clean_bio_and_permalink_classifier():
    # Compteurs d'abonnés FR/EN/K/M
    assert parse_followers_count("25 170 followers") == 25170
    assert parse_followers_count("8\u202f763 followers") == 8763
    assert parse_followers_count("12,4 K abonnés") == 12400
    assert parse_followers_count("1.5M likes") == 1500000
    assert parse_followers_count("2,345 J'aime") == 2345
    assert parse_followers_count("") is None

    # Bio propre sans en-tête dynamique (zéro faux positif quand le nombre d'abonnés bouge)
    b1 = extract_clean_facebook_bio(
        "Présidence de la République de Djibouti. 25\u202f170\u00a0followers · 285 en parlent. Page officielle de la Présidence.",
        "Présidence de la République de Djibouti",
    )
    b2 = extract_clean_facebook_bio(
        "Présidence de la République de Djibouti. 25\u202f199\u00a0followers · 304 en parlent. Page officielle de la Présidence.",
        "Présidence de la République de Djibouti",
    )
    assert b1 == "Page officielle de la Présidence."
    assert b1 == b2
    assert extract_clean_facebook_bio("Ma Page. 120 followers · 3 en parlent.", "Ma Page") == ""

    # Classification passive de permalien post (zéro faux positif sur mur de connexion)
    assert classify_facebook_post_permalink_html(404, "<html>Not found</html>")[0] == "deleted"
    assert classify_facebook_post_permalink_html(200, "<html><body>Ce contenu n'est pas disponible pour le moment</body></html>")[0] == "deleted"
    assert classify_facebook_post_permalink_html(200, "<html><head><meta property='og:title' content='Log into Facebook'/></head><body>Log into Facebook</body></html>")[0] == "inconclusive"
    assert classify_facebook_post_permalink_html(200, '<html><body>{"creation_time":1797521382}</body></html>')[0] == "online"


def test_v95_vault_dedup_and_path_traversal_guard(isolated_env):
    img_bytes = _make_jpeg_bytes("blue_circle")
    v1 = vault_facebook_image_bytes_sync(img_bytes, "https://scontent.example/a.jpg?oe=1")
    v2 = vault_facebook_image_bytes_sync(img_bytes, "https://scontent.example/a.jpg?oe=2")
    assert v1["sha256"] == v2["sha256"]
    assert v1["local_path"] == f"/media/fb_vault/{v1['sha256']}.jpg"
    assert len(v1["dhash"]) == 16
    assert len(v1["phash"]) == 16
    fpath = resolve_fb_vault_file(v1["sha256"])
    assert fpath.is_file() and fpath.stat().st_size > 200

    # Protection path traversal stricte
    with pytest.raises(ValueError, match="SHA-256"):
        resolve_fb_vault_file("../../etc/passwd")
    with pytest.raises(ValueError, match="introuvable"):
        resolve_fb_vault_file("a" * 64)


def test_v95_full_vault_identity_drift_edits_deletions_and_api(client, isolated_env, monkeypatch):
    with get_db_connection() as conn:
        assert conn.execute("PRAGMA user_version").fetchone()[0] == SCHEMA_VERSION
        assert SCHEMA_VERSION >= 16

    avatar_v1 = _make_jpeg_bytes("blue_circle")
    avatar_v2 = _make_jpeg_bytes("red_stripes")
    post_photo = _make_jpeg_bytes("green_diag")

    post1_url = "https://www.facebook.com/PresidenceDjibouti/posts/pfbid001ALPHA"
    post2_url = "https://www.facebook.com/PresidenceDjibouti/posts/pfbid002BETA"
    post3_url = "https://www.facebook.com/PresidenceDjibouti/posts/pfbid003GAMMA"

    state: Dict[str, object] = {
        "page_html": _make_multi_story_ssr_html(
            title="Présidence Djibouti",
            desc="Présidence Djibouti. 20 000 followers · 120 en parlent. Compte officiel institutionnel.",
            avatar_url="https://scontent.fjib1-1.fna.fbcdn.net/v/t39.30808-1/av1.jpg?oe=TOK1",
            stories=[
                {
                    "post_url": post1_url,
                    "creation_time": 1797525000,
                    "text": "Communiqué initial sur le sommet portuaire de Djibouti et la coopération régionale.",
                    "images": ["https://scontent.fjib1-1.fna.fbcdn.net/v/t39.30808-6/photo1.jpg?oe=EXP1"],
                },
                {
                    "post_url": post2_url,
                    "creation_time": 1797521000,
                    "text": "Visite officielle au corridor ferroviaire Djibouti-Addis en présence des délégations.",
                    "images": [],
                },
            ],
        ),
        "post1_status_html": (200, '<html><body>{"creation_time":1797525000}</body></html>'),
    }

    async def _mock_fetch(url: str, **kwargs):
        if "av1.jpg" in url:
            return SafeFetchResult(url=url, status_code=200, headers={}, content=avatar_v1)
        if "av2.jpg" in url:
            return SafeFetchResult(url=url, status_code=200, headers={}, content=avatar_v2)
        if "photo1.jpg" in url:
            return SafeFetchResult(url=url, status_code=200, headers={}, content=post_photo)
        if "pfbid001ALPHA" in url:
            sc, body = state["post1_status_html"]  # type: ignore[misc]
            return SafeFetchResult(url=url, status_code=sc, headers={}, content=body.encode("utf-8"))
        if "pfbid002BETA" in url or "pfbid003GAMMA" in url:
            return SafeFetchResult(url=url, status_code=200, headers={}, content=b'<html><body>{"creation_time":1797521000}</body></html>')
        return SafeFetchResult(url=url, status_code=200, headers={}, content=str(state["page_html"]).encode("utf-8"))

    monkeypatch.setattr("app.services.facebook_monitor.safe_fetch", _mock_fetch)

    # 1. Ajout + collecte initiale -> sanctuarisation avatar + photo post + Desk local_image_path + 0 drift
    r_add = client.post(
        "/api/socmint/facebook-pages",
        json={"page_input": "PresidenceDjibouti", "category": "Institutions", "sync_to_desk": True},
    )
    assert r_add.status_code == 201, r_add.text
    add_data = r_add.json()
    page_id = add_data["page"]["id"]
    assert add_data["new_posts"] == 2
    assert add_data["drift_events_created"] == 0
    assert add_data["page"]["avatar_local_path"].startswith("/media/fb_vault/")
    assert add_data["page"]["followers_count"] == 20000
    assert add_data["page"]["bio_clean"] == "Compte officiel institutionnel."
    old_avatar_sha = add_data["page"]["avatar_sha256"]

    # Vérifier que le média local du post est servi en HTTP 200 via /media/fb_vault/...
    r_feed1 = client.get(f"/api/socmint/facebook-posts?page_id={page_id}")
    assert r_feed1.status_code == 200
    feed1 = r_feed1.json()
    assert feed1["stats"]["vaulted_media_count"] == 2  # 1 avatar + 1 photo post
    p1 = next(p for p in feed1["posts"] if "pfbid001ALPHA" in p["post_url"])
    assert len(p1["local_images"]) == 1
    assert p1["local_images"][0]["local_path"].startswith("/media/fb_vault/")
    r_media = client.get(p1["local_images"][0]["local_path"])
    assert r_media.status_code == 200 and len(r_media.content) > 200

    # Vérifier Desk sync sanctuarisé localement
    with get_db_connection() as conn:
        art = conn.execute("SELECT local_image_path, is_sanctuarized FROM articles WHERE engine='facebook' AND url LIKE '%pfbid001ALPHA%'").fetchone()
        assert art is not None
        assert art["is_sanctuarized"] == 1
        assert (art["local_image_path"] or "").startswith("/media/fb_vault/")

    # 2. Poll bénin (petit tick abonnés 20 000 -> 20 012 + nouveau token CDN `?oe=TOK2` sur même avatar) -> ZÉRO faux positif Drift !
    state["page_html"] = _make_multi_story_ssr_html(
        title="Présidence Djibouti",
        desc="Présidence Djibouti. 20 012 followers · 140 en parlent. Compte officiel institutionnel.",
        avatar_url="https://scontent.fjib1-1.fna.fbcdn.net/v/t39.30808-1/av1.jpg?oe=TOK2_ROTATED",
        stories=[
            {
                "post_url": post1_url,
                "creation_time": 1797525000,
                "text": "Communiqué initial sur le sommet portuaire de Djibouti et la coopération régionale.",
                "images": ["https://scontent.fjib1-1.fna.fbcdn.net/v/t39.30808-6/photo1.jpg?oe=EXP2"],
            },
            {
                "post_url": post2_url,
                "creation_time": 1797521000,
                "text": "Visite officielle au corridor ferroviaire Djibouti-Addis en présence des délégations.",
                "images": [],
            },
        ],
    )
    r_benign = client.post(f"/api/socmint/facebook-pages/{page_id}/poll")
    assert r_benign.status_code == 200
    assert r_benign.json()["drift_events_created"] == 0

    # 3. Poll avec MUTATIONS RÉELLES (nom, avatar différent, bio, pic abonnés +30%, post2 édité, post1 supprimé de la fenêtre & 404)
    state["post1_status_html"] = (200, "<html><body>Ce contenu n'est pas disponible pour le moment</body></html>")
    state["page_html"] = _make_multi_story_ssr_html(
        title="Actualités Corne Express",
        desc="Actualités Corne Express. 26 500 followers · 900 en parlent. Nouveau média indépendant de la région.",
        avatar_url="https://scontent.fjib1-1.fna.fbcdn.net/v/t39.30808-1/av2.jpg?oe=TOK3",
        stories=[
            {
                "post_url": post3_url,
                "creation_time": 1797529000,
                "text": "Nouvelle publication fraîche publiée après le changement d'identité de la page.",
                "images": [],
            },
            {
                "post_url": post2_url,
                "creation_time": 1797521000,
                "text": "TEXTE CORRIGÉ A POSTERIORI : Visite officielle annulée suite aux directives portuaires.",
                "images": [],
            },
        ],
    )
    r_drift = client.post(f"/api/socmint/facebook-pages/{page_id}/poll")
    assert r_drift.status_code == 200, r_drift.text
    drift_res = r_drift.json()
    assert drift_res["drift_events_created"] >= 6

    # Vérifier le journal Identity Drift & Suppressions
    r_ev = client.get(f"/api/socmint/facebook-events?page_id={page_id}")
    assert r_ev.status_code == 200
    ev_data = r_ev.json()
    ev_types = {e["event_type"] for e in ev_data["events"]}
    assert {"name_changed", "avatar_changed", "bio_changed", "followers_spike", "post_edited", "post_deleted"} <= ev_types

    # L'événement avatar_changed conserve bien les DEUX copies locales (ancien + nouvel avatar)
    av_ev = next(e for e in ev_data["events"] if e["event_type"] == "avatar_changed")
    assert av_ev["old_value"].startswith("/media/fb_vault/")
    assert av_ev["new_value"].startswith("/media/fb_vault/")
    assert av_ev["old_value"] != av_ev["new_value"]
    assert av_ev["meta"]["old_sha256"] == old_avatar_sha
    assert av_ev["meta"]["hamming_distance"] > 4

    # Filtres posts supprimés & modifiés + preuve locale intacte sur le post supprimé
    r_del_only = client.get(f"/api/socmint/facebook-posts?page_id={page_id}&deleted_only=true")
    assert r_del_only.status_code == 200
    del_posts = r_del_only.json()["posts"]
    assert len(del_posts) == 1
    assert "pfbid001ALPHA" in del_posts[0]["post_url"]
    assert del_posts[0]["is_deleted"] == 1
    assert del_posts[0]["deletion_reason"] == "permalink_unavailable"
    assert len(del_posts[0]["local_images"]) == 1  # Preuve photo intacte !

    r_ed_only = client.get(f"/api/socmint/facebook-posts?page_id={page_id}&edited_only=true")
    assert r_ed_only.status_code == 200
    ed_posts = r_ed_only.json()["posts"]
    assert len(ed_posts) == 1
    assert "corridor ferroviaire" in ed_posts[0]["original_text_content"]
    assert "TEXTE CORRIGÉ" in ed_posts[0]["text_content"]
    assert ed_posts[0]["edit_count"] == 1

    # 4. Autopsie Avatar 100 % hors-ligne sur l'ANCIEN avatar sanctuarisé (même après changement de profil)
    r_autopsy = client.post(f"/api/socmint/facebook-media/{old_avatar_sha}/analyze-avatar?label=ancien_avatar_test")
    assert r_autopsy.status_code == 200, r_autopsy.text
    autopsy_data = r_autopsy.json()
    assert autopsy_data["investigation"]["target_handle"] == "ancien_avatar_test"
    assert len(autopsy_data["hashes"]["dhash_hex"]) == 16
    assert len(autopsy_data["hashes"]["phash_hex"]) == 16

    # 5. Snapshots longitudinaux + check-deletions + acquittement événements
    r_snaps = client.get(f"/api/socmint/facebook-pages/{page_id}/snapshots")
    assert r_snaps.status_code == 200
    assert len(r_snaps.json()) >= 2

    r_chk = client.post(f"/api/socmint/facebook-pages/{page_id}/check-deletions?limit=3")
    assert r_chk.status_code == 200
    assert r_chk.json()["checked"] == 3

    first_ev_id = ev_data["events"][0]["id"]
    r_ack1 = client.post(f"/api/socmint/facebook-events/{first_ev_id}/ack")
    assert r_ack1.status_code == 200 and r_ack1.json()["acknowledged"] == 1

    r_ack_all = client.post(f"/api/socmint/facebook-events/ack-all?page_id={page_id}")
    assert r_ack_all.status_code == 200 and r_ack_all.json()["acknowledged"] >= 1
    assert client.get(f"/api/socmint/facebook-events?page_id={page_id}&unacknowledged_only=true").json()["unacknowledged_count"] == 0
