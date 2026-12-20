"""
Tests automatisés V9.4 — Moniteur Passif de Pages Publiques Facebook (SOCMINT Continu).
100 % déterministe et hors ligne (mocks `safe_fetch`, zéro appel réseau externe).
"""

from __future__ import annotations

import json

import pytest

from app.core.security import SafeFetchResult
from app.database import SCHEMA_VERSION, get_db_connection
from app.services.facebook_monitor import (
    normalize_facebook_page_input,
    parse_facebook_public_ssr_html,
    parse_facebook_rss_bridge,
)


def _make_sample_fb_ssr_html(
    *,
    title: str = "Présidence de la République de Djibouti",
    desc: str = "Présidence de la République de Djibouti. 25 170 followers · 285 en parlent.",
    post_text: str = "Communiqué officiel à Djibouti #Djibouti @port_doraleh Contact +253 77 12 34 56",
    post_url: str = "https://www.facebook.com/PresidenceDjibouti/posts/pfbid028nASTxjb2zqCEqEHv3E3qTtM4XbEPc",
    creation_time: int = 1797521382,
    reactions: int = 117,
    shares: int = 19,
) -> str:
    story_payload = {
        "require": [
            [
                "Relay",
                "prefetched",
                {
                    "node": {
                        "__typename": "Story",
                        "actors": [{"name": title}],
                        "comet_sections": {
                            "context_layout": {
                                "story": {
                                    "comet_sections": {
                                        "metadata": [
                                            {"story": {"creation_time": creation_time, "url": post_url}}
                                        ]
                                    }
                                }
                            },
                            "content": {
                                "story": {
                                    "message": {"text": post_text},
                                    "attachments": [
                                        {
                                            "media": {
                                                "image": {
                                                    "width": 1280,
                                                    "height": 720,
                                                    "uri": "https://scontent.fjib1-1.fna.fbcdn.net/v/t39.30808-6/sample_hd.jpg",
                                                }
                                            }
                                        }
                                    ],
                                }
                            },
                            "feedback": {
                                "story": {
                                    "feedback_context": {
                                        "feedback_target_with_context": {
                                            "ufi_renderer": {
                                                "feedback": {
                                                    "reaction_count": {"count": reactions},
                                                    "total_comment_count": 14,
                                                    "share_count": {"count": shares},
                                                }
                                            }
                                        }
                                    }
                                }
                            },
                        },
                    }
                },
            ]
        ]
    }
    return f"""<!DOCTYPE html>
<html><head>
  <title>{title} | Facebook</title>
  <meta property="og:title" content="{title}" />
  <meta property="og:description" content="{desc}" />
  <meta property="og:image" content="https://scontent.fjib1-1.fna.fbcdn.net/v/t39.30808-1/avatar.jpg" />
  <meta property="og:url" content="https://www.facebook.com/PresidenceDjibouti" />
</head><body>
  <script type="application/json">{json.dumps(story_payload)}</script>
</body></html>"""


def test_v94_normalize_facebook_page_inputs_and_reject_groups():
    assert normalize_facebook_page_input("PresidenceDjibouti") == (
        "PresidenceDjibouti",
        "https://www.facebook.com/PresidenceDjibouti",
    )
    assert normalize_facebook_page_input("@LaNationDj") == (
        "LaNationDj",
        "https://www.facebook.com/LaNationDj",
    )
    assert normalize_facebook_page_input("https://m.facebook.com/RTD.Djibouti/posts/12345") == (
        "RTD.Djibouti",
        "https://www.facebook.com/RTD.Djibouti",
    )
    assert normalize_facebook_page_input("https://www.facebook.com/profile.php?id=100064351748901") == (
        "id:100064351748901",
        "https://www.facebook.com/profile.php?id=100064351748901",
    )

    with pytest.raises(ValueError, match="groupes"):
        normalize_facebook_page_input("https://www.facebook.com/groups/djibouti_prive")
    with pytest.raises(ValueError, match="facebook.com"):
        normalize_facebook_page_input("https://example.org/PresidenceDjibouti")


def test_v94_parse_ssr_html_and_rss_bridge():
    parsed = parse_facebook_public_ssr_html(
        _make_sample_fb_ssr_html(),
        "https://www.facebook.com/PresidenceDjibouti",
        "PresidenceDjibouti",
    )
    assert parsed["available"] is True
    assert parsed["display_name"] == "Présidence de la République de Djibouti"
    assert "25 170" in parsed["followers_label"]
    assert len(parsed["posts"]) == 1
    p0 = parsed["posts"][0]
    assert p0["reactions_count"] == 117
    assert p0["comments_count"] == 14
    assert p0["shares_count"] == 19
    assert len(p0["images"]) == 1
    assert "#djibouti" in p0["hashtags"]
    assert "@port_doraleh" in p0["mentions"]
    assert any("77 12 34 56" in ph for ph in p0["phones"])

    # Page restreinte/inexistante -> available == False
    unavail = parse_facebook_public_ssr_html(
        "<html><head><title>Log into Facebook</title></head><body>This content isn't available</body></html>",
        "https://www.facebook.com/PrivatePage999",
        "PrivatePage999",
    )
    assert unavail["available"] is False

    # Parseur RSS passerelle optionnel
    rss_xml = b"""<?xml version="1.0" encoding="UTF-8"?>
    <rss version="2.0"><channel><title>FB Page</title>
      <item>
        <title>Annonce portuaire</title>
        <link>https://www.facebook.com/LaNationDj/posts/pfbid001</link>
        <description>&lt;p&gt;Nouveau terminal #Djibouti &lt;img src="https://scontent.example.org/pic.jpg"/&gt;&lt;/p&gt;</description>
        <pubDate>Fri, 18 Dec 2026 10:00:00 GMT</pubDate>
      </item>
    </channel></rss>"""
    rss_posts = parse_facebook_rss_bridge(rss_xml, "LaNationDj", "La Nation", "https://www.facebook.com/LaNationDj")
    assert len(rss_posts) == 1
    assert rss_posts[0]["source_method"] == "rss_bridge"
    assert rss_posts[0]["images"] == ["https://scontent.example.org/pic.jpg"]


def test_v94_facebook_pages_api_lifecycle_desk_sync_dedup_and_authz(client, isolated_env, monkeypatch):
    with get_db_connection() as conn:
        assert conn.execute("PRAGMA user_version").fetchone()[0] == SCHEMA_VERSION
        assert SCHEMA_VERSION >= 15

    reactions_state = {"count": 117}

    async def _mock_fb_fetch(url: str, **kwargs):
        html_doc = _make_sample_fb_ssr_html(reactions=reactions_state["count"])
        return SafeFetchResult(url=url, status_code=200, headers={}, content=html_doc.encode("utf-8"))

    monkeypatch.setattr("app.services.facebook_monitor.safe_fetch", _mock_fb_fetch)

    # 1. Ajouter une page publique -> collecte immédiate + synchronisation Desk articles
    r_add = client.post(
        "/api/socmint/facebook-pages",
        json={"page_input": "https://www.facebook.com/PresidenceDjibouti/", "category": "Institutions", "sync_to_desk": True},
    )
    assert r_add.status_code == 201
    add_data = r_add.json()
    assert add_data["status"] == "ok"
    assert add_data["new_posts"] == 1
    page_id = add_data["page"]["id"]

    # Vérifier que le post est aussi synchronisé sur le Desk principal (engine='facebook')
    with get_db_connection() as conn:
        art = conn.execute("SELECT title, source_name, engine FROM articles WHERE engine = 'facebook'").fetchone()
    assert art is not None
    assert "Présidence" in art["source_name"]

    # 2. Re-poll avec réactions augmentées -> dédupliqué (0 nouveau, 1 mis à jour avec 250 réactions)
    reactions_state["count"] = 250
    r_poll = client.post(f"/api/socmint/facebook-pages/{page_id}/poll")
    assert r_poll.status_code == 200
    assert r_poll.json()["new_posts"] == 0
    assert r_poll.json()["updated_posts"] == 1

    # 3. Lister pages & publications avec filtre texte
    r_pages = client.get("/api/socmint/facebook-pages")
    assert r_pages.status_code == 200 and len(r_pages.json()) == 1

    r_posts = client.get(f"/api/socmint/facebook-posts?page_id={page_id}&q=Doraleh")
    assert r_posts.status_code == 200
    posts_data = r_posts.json()
    assert posts_data["posts_count"] == 1
    assert posts_data["posts"][0]["reactions_count"] == 250
    assert len(posts_data["stylometry_corpus_sample"]) >= 30

    # 4. PATCH pause/reprise
    r_patch = client.patch(f"/api/socmint/facebook-pages/{page_id}", json={"is_active": False})
    assert r_patch.status_code == 200
    assert r_patch.json()["is_active"] == 0

    # 5. DELETE protégé par require_chief_role quand SDAT_CHIEF_PIN est actif
    from app.core.config import get_settings

    monkeypatch.setattr(get_settings(), "sdat_chief_pin", "554433")
    assert client.delete(f"/api/socmint/facebook-pages/{page_id}").status_code == 403
    assert client.post("/api/actor/chief-unlock", json={"pin": "554433", "actor_name": "Chef SDAT"}).status_code == 200
    assert client.delete(f"/api/socmint/facebook-pages/{page_id}").status_code == 200
    assert client.get("/api/socmint/facebook-pages").json() == []
