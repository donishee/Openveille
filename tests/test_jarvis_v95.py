"""
Suite de tests complète OpenVeille V9.5 — Copilote Opérationnel Proactif « Mode Jarvis » (SDAT Djibouti) :
1. Étage A déterministe (0 token LLM) : corrélation multi-flux (Presse/RSS, SOCMINT Facebook,
   Cyber .dj / IOC, Diff Page) sur Djibouti et corridors frontaliers (Galafi, Guelileh, Loyada,
   Ras Doumeira, Bab el-Mandeb, Doraleh), déduplication FB/Diff et anti-auto-corroboration.
2. Étage B ciblé & gating : 0 appel sous le seuil, déclenchement critique >= 75 + cache `state_hash`,
   validation post-LLM anti-hallucination (`[réf. invalide filtrée]`) sur `cited_refs` et textes.
3. Briefings proactifs Mi-Journée (11h EAT) & Soirée (18h EAT) non bloqués par le cooldown critique
   + idempotence journalière de `run_jarvis_background_cycle`.
4. Requête Copilote (`POST /api/jarvis/query`), cache `query_hash`, garde-fous budget 3 $/mois,
   Mode Souverain Strict, statut concordance + audit et protection PIN Chef sur `PUT /api/jarvis/settings`.
5. Purge stricte 48h inconditionnelle des tables Jarvis (même si 0 article supprimé) avec
   consolidation des coûts dans `jarvis_budget_rollups`.
"""

from __future__ import annotations

import hashlib
import json
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, Tuple

import pytest

from app.core.config import get_settings
from app.database import SCHEMA_VERSION, get_db_connection, purge_old_articles, utc_now_iso, utc_offset_iso
from app.models.schemas import (
    JarvisBriefingAiSchema,
    JarvisConcordanceAiSchema,
    JarvisQueryAiSchema,
)
from app.services import ai_engine, jarvis_engine
from app.services.ai_engine import update_ai_config
from app.services.dedup import compute_url_hash
from app.services.jarvis_scheduler import run_jarvis_background_cycle


def _seed_djibouti_multi_flux_scenario() -> Dict[str, Any]:
    """Construit un jeu de données synthétique multi-flux couvrant Djibouti et ses corridors."""
    now_iso = utc_now_iso()
    h2_ago = utc_offset_iso(hours=2)
    h3_ago = utc_offset_iso(hours=3)
    h4_ago = utc_offset_iso(hours=4)

    with get_db_connection() as conn:
        # 1. Corridor Éthiopie (Galafi / Guelileh) — Article presse + Post FB + Diff Page + doublons volontaires
        u_galafi = "https://www.lanation.dj/galafi-incident-convoi-1"
        c_galafi = conn.execute(
            """
            INSERT INTO articles (
                guid_hash, canonical_url_hash, title, title_fr, summary, content_clean, content_fr,
                url, source_name, published_at, created_at, engine, translation_status
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'direct', 'completed')
            """,
            (
                compute_url_hash(u_galafi),
                compute_url_hash(u_galafi),
                "Alerte frontalière à Galafi : attaque armée contre un convoi sur le corridor Addis-Djibouti",
                "Alerte frontalière à Galafi : attaque armée contre un convoi sur le corridor Addis-Djibouti",
                "Un convoi logistique sur l'axe Galafi - Guelileh - Dikhil a essuyé des tirs près de la frontière éthiopienne.",
                "Un convoi logistique sur l'axe Galafi - Guelileh - Dikhil a essuyé des tirs près de la frontière éthiopienne.",
                "Un convoi logistique sur l'axe Galafi - Guelileh - Dikhil a essuyé des tirs près de la frontière éthiopienne.",
                u_galafi,
                "La Nation (Djibouti)",
                h2_ago,
                h2_ago,
            ),
        )
        art_galafi_id = c_galafi.lastrowid

        # Seconde source indépendante sur le même incident Galafi
        u_galafi2 = "https://www.addisstandard.com/galafi-corridor-clashes-2"
        c_galafi2 = conn.execute(
            """
            INSERT INTO articles (
                guid_hash, canonical_url_hash, title, title_fr, summary, content_clean, content_fr,
                url, source_name, published_at, created_at, engine, translation_status
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'google', 'completed')
            """,
            (
                compute_url_hash(u_galafi2),
                compute_url_hash(u_galafi2),
                "Clashes disrupt trucks at Galafi border post along Addis-Djibouti corridor",
                "Des affrontements perturbent les camions au poste frontière de Galafi sur le corridor Addis-Djibouti",
                "Tensions armées à Galafi et Guelileh impliquant des milices en région Afar.",
                "Tensions armées à Galafi et Guelileh impliquant des milices en région Afar.",
                "Tensions armées à Galafi et Guelileh impliquant des milices en région Afar.",
                u_galafi2,
                "Addis Standard",
                h3_ago,
                h3_ago,
            ),
        )
        art_galafi2_id = c_galafi2.lastrowid

        # Page Facebook surveillée + 1 post natif non synchronisé + 1 post déjà synchronisé dans articles (doit être dédupliqué!)
        cur_pg = conn.execute(
            """
            INSERT INTO facebook_watched_pages (page_handle, page_url, display_name, category, is_active)
            VALUES ('alertecorridorafar', 'https://www.facebook.com/alertecorridorafar', 'Alerte Corridor Afar', 'Djibouti', 1)
            """
        )
        fb_page_id = cur_pg.lastrowid

        cur_fp1 = conn.execute(
            """
            INSERT INTO facebook_page_posts (
                page_id, post_uid, post_url, author_name, text_content, published_at, captured_at
            ) VALUES (?, 'fb_uid_galafi_1', 'https://www.facebook.com/alertecorridorafar/posts/101', 'Alerte Corridor Afar',
                      'Urgent Galafi et Guelileh : blocage armé du corridor Addis-Djibouti signalé par des chauffeurs.', ?, ?)
            """,
            (fb_page_id, h2_ago, h2_ago),
        )
        fb_post_id = cur_fp1.lastrowid

        # Post FB déjà synchronisé en article (guid_hash = sha256("fb_post:fb_uid_galafi_synced")) -> 0 double comptage
        synced_uid = "fb_uid_galafi_synced"
        synced_hash = hashlib.sha256(f"fb_post:{synced_uid}".encode("utf-8")).hexdigest()
        conn.execute(
            """
            INSERT INTO facebook_page_posts (
                page_id, post_uid, post_url, author_name, text_content, published_at, captured_at, is_edited, edited_detected_at
            ) VALUES (?, ?, 'https://www.facebook.com/alertecorridorafar/posts/102', 'Alerte Corridor Afar',
                      'Mise à jour Galafi corridor Addis-Djibouti : convoi immobilisé.', ?, ?, 1, ?)
            """,
            (fb_page_id, synced_uid, h2_ago, h2_ago, h2_ago),
        )
        conn.execute(
            """
            INSERT INTO articles (
                guid_hash, canonical_url_hash, title, title_fr, summary, content_clean, content_fr,
                url, source_name, published_at, created_at, engine, translation_status
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'facebook', 'completed')
            """,
            (
                synced_hash,
                synced_hash,
                "Mise à jour Galafi corridor Addis-Djibouti",
                "Mise à jour Galafi corridor Addis-Djibouti",
                "Mise à jour Galafi corridor Addis-Djibouti : convoi immobilisé.",
                "Mise à jour Galafi corridor Addis-Djibouti : convoi immobilisé.",
                "Mise à jour Galafi corridor Addis-Djibouti : convoi immobilisé.",
                "https://www.facebook.com/alertecorridorafar/posts/102",
                "Facebook • Alerte Corridor Afar",
                h2_ago,
                h2_ago,
            ),
        )

        # Page Monitor + page_monitor_events + article engine='monitor' dans ±10 min (doit être dédupliqué !)
        cur_pm = conn.execute(
            """
            INSERT INTO page_monitors (name, url, category, monitor_type, is_active)
            VALUES ('Douanes Djibouti', 'https://douanes.gouv.dj/avis', 'Djibouti', 'page_diff', 1)
            """
        )
        pm_id = cur_pm.lastrowid
        cur_diff = conn.execute(
            """
            INSERT INTO page_monitor_events (monitor_id, diff_text, detected_pdfs_json, created_at)
            VALUES (?, '+ Avis urgent Galafi / Guelileh : Suspension temporaire du transit au poste frontière de Galafi (corridor Addis-Djibouti)',
                    '[]', ?)
            """,
            (pm_id, h2_ago),
        )
        diff_id = cur_diff.lastrowid

        # Article [Changement Officiel] synchronisé dans la même minute -> ne doit pas être compté 2 fois avec diff_id
        u_diff_art = "https://douanes.gouv.dj/avis#diff-20261229"
        conn.execute(
            """
            INSERT INTO articles (
                guid_hash, canonical_url_hash, title, title_fr, summary, content_clean, content_fr,
                url, source_name, published_at, created_at, engine, translation_status
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'monitor', 'completed')
            """,
            (
                compute_url_hash(u_diff_art),
                compute_url_hash(u_diff_art),
                "[Changement Officiel] Douanes Djibouti — Suspension transit Galafi",
                "[Changement Officiel] Douanes Djibouti — Suspension transit Galafi",
                "Suspension temporaire du transit au poste frontière de Galafi.",
                "Suspension temporaire du transit au poste frontière de Galafi.",
                "Suspension temporaire du transit au poste frontière de Galafi.",
                u_diff_art,
                "Diff • Douanes Djibouti",
                h2_ago,
                h2_ago,
            ),
        )

        # 2. Frontière Somalie / Somaliland (Loyada / Al-Shabaab)
        u_loyada = "https://www.garoweonline.com/loyada-shabaab-alert"
        c_loyada = conn.execute(
            """
            INSERT INTO articles (
                guid_hash, canonical_url_hash, title, title_fr, summary, content_clean, content_fr,
                url, source_name, published_at, created_at, engine, translation_status
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'direct', 'completed')
            """,
            (
                compute_url_hash(u_loyada),
                compute_url_hash(u_loyada),
                "Alerte sécurité à Loyada et Zeila : cellule Al-Shabaab repérée près de la frontière",
                "Alerte sécurité à Loyada et Zeila : cellule Al-Shabaab repérée près de la frontière",
                "Patrouilles renforcées entre Loyada, Zeila et Berbera face à une menace d'attentat Al-Shabaab.",
                "Patrouilles renforcées entre Loyada, Zeila et Berbera face à une menace d'attentat Al-Shabaab.",
                "Patrouilles renforcées entre Loyada, Zeila et Berbera face à une menace d'attentat Al-Shabaab.",
                u_loyada,
                "Garowe Online",
                h3_ago,
                h3_ago,
            ),
        )
        art_loyada_id = c_loyada.lastrowid

        # 3. Mer Rouge & Bab el-Mandeb (Houthis) + Port de Doraleh
        u_mer = "https://www.reuters.com/bab-el-mandeb-houthi-drone"
        c_mer = conn.execute(
            """
            INSERT INTO articles (
                guid_hash, canonical_url_hash, title, title_fr, summary, content_clean, content_fr,
                url, source_name, published_at, created_at, engine, translation_status
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'google', 'completed')
            """,
            (
                compute_url_hash(u_mer),
                compute_url_hash(u_mer),
                "Frappe de drone Houthi dans le détroit de Bab el-Mandeb menaçant un câble sous-marin",
                "Frappe de drone Houthi dans le détroit de Bab el-Mandeb menaçant un câble sous-marin",
                "Les Houthis revendiquent une frappe missile et drone au large de Bab el-Mandeb et du Golfe d'Aden.",
                "Les Houthis revendiquent une frappe missile et drone au large de Bab el-Mandeb et du Golfe d'Aden.",
                "Les Houthis revendiquent une frappe missile et drone au large de Bab el-Mandeb et du Golfe d'Aden.",
                u_mer,
                "Reuters",
                h3_ago,
                h3_ago,
            ),
        )
        art_mer_id = c_mer.lastrowid

        # 4. Cyber Surface .dj (lookalike critique indépendant) + IOC dérivé d'un article (anti-auto-corroboration!)
        u_cyber = "https://www.adi.dj/alerte-phishing-djibouti-telecom"
        c_cyber = conn.execute(
            """
            INSERT INTO articles (
                guid_hash, canonical_url_hash, title, title_fr, summary, content_clean, content_fr,
                url, source_name, published_at, created_at, engine, translation_status
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'direct', 'completed')
            """,
            (
                compute_url_hash(u_cyber),
                compute_url_hash(u_cyber),
                "Campagne de phishing ciblant Djibouti Telecom et le portail gouvernemental .dj",
                "Campagne de phishing ciblant Djibouti Telecom et le portail gouvernemental .dj",
                "Des domaines frauduleux imitant djiboutitelecom.dj visent les infrastructures de Djibouti.",
                "Des domaines frauduleux imitant djiboutitelecom.dj visent les infrastructures de Djibouti.",
                "Des domaines frauduleux imitant djiboutitelecom.dj visent les infrastructures de Djibouti.",
                u_cyber,
                "ADI Djibouti",
                h4_ago,
                h4_ago,
            ),
        )
        art_cyber_id = c_cyber.lastrowid

        # IOC dérivé directement de art_cyber_id (NE DOIT PAS auto-corroborer art_cyber_id comme second flux!)
        cur_ioc = conn.execute(
            """
            INSERT INTO cyber_iocs (article_id, ioc_type, value_raw, value_defanged, context_snippet, source_name, confidence, first_seen_at)
            VALUES (?, 'domain', 'login-djiboutitelecom.dj', 'login-djiboutitelecom[.]dj', 'Phishing Djibouti Telecom', 'ADI Djibouti', 'high', ?)
            """,
            (art_cyber_id, h4_ago),
        )
        ioc_id = cur_ioc.lastrowid

        # Alerte surface indépendante crt_lookalike critique (.dj)
        cur_surf = conn.execute(
            """
            INSERT INTO cyber_surface_alerts (
                brand_name, alert_type, indicator, indicator_defanged, severity, detail, status, detected_at
            ) VALUES (
                'Djibouti Telecom', 'crt_lookalike', 'auth-djiboutitelecom-portal.dj',
                'auth-djiboutitelecom-portal[.]dj',
                'critical', 'Certificat SSL suspect imitant djiboutitelecom.dj détecté via CT Logs.', 'open', ?
            )
            """,
            (h2_ago,),
        )
        surface_id = cur_surf.lastrowid

        conn.commit()

    return {
        "art_galafi_id": art_galafi_id,
        "art_galafi2_id": art_galafi2_id,
        "art_loyada_id": art_loyada_id,
        "art_mer_id": art_mer_id,
        "art_cyber_id": art_cyber_id,
        "fb_post_id": fb_post_id,
        "diff_id": diff_id,
        "ioc_id": ioc_id,
        "surface_id": surface_id,
        "now_iso": now_iso,
    }


def test_jarvis_stage_a_multi_flux_djibouti_zero_token_and_dedup(client, isolated_env, monkeypatch):
    """Stage A corrèle les 5 flux sur Djibouti & corridors sans aucun appel LLM, sans double-comptage ni auto-corroboration."""
    with get_db_connection() as conn:
        assert conn.execute("PRAGMA user_version").fetchone()[0] == SCHEMA_VERSION

    seeded = _seed_djibouti_multi_flux_scenario()

    async def _forbid_llm(*args, **kwargs):
        raise AssertionError("Stage A ne doit jamais appeler le LLM !")

    monkeypatch.setattr(jarvis_engine, "run_structured_ai_with_usage", _forbid_llm)
    monkeypatch.setattr(ai_engine, "run_structured_ai_with_usage", _forbid_llm)

    resp = client.post("/api/jarvis/correlate", json={"hours": 24, "allow_auto_llm": False})
    assert resp.status_code == 200
    body = resp.json()
    assert body["auto_llm_triggered"] is False
    assert body["concordances_count"] >= 3

    concordances = body["concordances"]
    zones_found = {c["zone_id"] for c in concordances}
    assert "corridor_ethiopie" in zones_found
    assert "cyber_surface_dj" in zones_found

    # Vérifier la concordance Galafi multi-flux (article + socmint_fb + page_diff) et l'absence de doublon diff:{id}
    eth_concs = [c for c in concordances if c["zone_id"] == "corridor_ethiopie"]
    assert eth_concs
    top_eth = max(eth_concs, key=lambda x: x["threat_score"])
    assert len(top_eth["flux_types"]) >= 2
    assert f"article:{seeded['art_galafi_id']}" in top_eth["source_refs"]
    assert f"fb_post:{seeded['fb_post_id']}" in top_eth["source_refs"]
    # L'événement diff_id est déjà représenté par l'article `engine='monitor'` dans la même minute
    assert f"diff:{seeded['diff_id']}" not in top_eth["source_refs"]

    # Vérifier la vue globale GET /api/jarvis/overview (0 appel LLM) — 8 zones en 3 cercles, Djibouti #1
    ov = client.get("/api/jarvis/overview?hours=24")
    assert ov.status_code == 200
    ov_data = ov.json()
    assert len(ov_data["zones"]) == 8
    assert ov_data["zones"][0]["zone_id"] == "djibouti_interieur"
    assert ov_data["zones"][0]["ring"] == 1
    assert ov_data["budget"]["daily_calls"] == 0

    # Vérifier que Djibouti National capte un signal douanier/sécurité intérieure et exclut les faux IOCs email/telegram + ransomware hors-Corne
    with get_db_connection() as conn:
        h1 = utc_offset_iso(hours=1)
        for idx, (src, title) in enumerate([
            ("The Maritime Executive", "La chaîne d'approvisionnement des Houthis contourne les contrôles douaniers à Djibouti"),
            ("Sawt Al-Asima", "Djibouti : une porte d'entrée commerciale pour la contrebande de composants d'armes Houthis"),
        ], start=1):
            u = f"https://example.org/dj-customs-{idx}"
            conn.execute(
                """
                INSERT INTO articles (
                    guid_hash, canonical_url_hash, title, title_fr, summary, content_clean, content_fr,
                    url, source_name, published_at, created_at, engine, translation_status
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'google', 'completed')
                """,
                (compute_url_hash(u), compute_url_hash(u), title, title, title, title, title, u, src, h1, h1),
            )
        # Faux IOC éditorial email + claim ransomware AE (hors Corne) -> ne doivent PAS polluer Cyber .dj
        conn.execute(
            """
            INSERT INTO cyber_iocs (article_id, ioc_type, value_raw, value_defanged, context_snippet, source_name, confidence, first_seen_at)
            VALUES (?, 'email', 'contact@press.org', 'contact[@]press[.]org', 'footer', 'Press', 'low', ?)
            """,
            (seeded["art_galafi_id"], h1),
        )
        conn.execute(
            """
            INSERT INTO cyber_surface_alerts (
                brand_name, alert_type, indicator, indicator_defanged, severity, detail, status, detected_at
            ) VALUES ('Ransomware (AE)', 'threat_claim', 'RL:lockbit5:uaecorp.ae', 'RL:lockbit5:uaecorp[.]ae', 'critical', 'UAE conglomerate', 'open', ?)
            """,
            (h1,),
        )
        conn.commit()

    resp2 = client.post("/api/jarvis/correlate", json={"hours": 24, "allow_auto_llm": False})
    assert resp2.status_code == 200
    concs2 = resp2.json()["concordances"]
    dj_concs = [c for c in concs2 if c["zone_id"] == "djibouti_interieur"]
    assert dj_concs, "La menace douanière directe à Djibouti doit apparaître dans djibouti_interieur (Cercle 1)"
    assert dj_concs[0]["ring"] == 1
    assert dj_concs[0]["threat_score"] >= 75
    assert all("uaecorp" not in c["title"].lower() for c in concs2)


def test_jarvis_gating_threshold_auto_trigger_cache_and_anti_hallucination(client, isolated_env, monkeypatch):
    """
    - Sous le seuil : 0 appel LLM automatique.
    - Au-dessus du seuil : 1 appel LLM validé + filtrage anti-hallucination des fausses citations + cache hit `state_hash`.
    """
    update_ai_config({
        "provider": "openai_compat",
        "openai_compat_base_url": "https://api.mammouth.ai/v1",
        "openai_compat_model": "deepseek-v4.1-flash-1214",
        "openai_compat_api_key": "sk-test-jarvis",
    })

    calls = {"count": 0}

    async def _mock_llm(system_prompt: str, user_prompt: str, schema_cls: Any, timeout_seconds: Any = None) -> Tuple[Any, Dict[str, Any]]:
        calls["count"] += 1
        if schema_cls is JarvisConcordanceAiSchema:
            # Injecte des citations réelles ET des citations hallucinées à filtrer !
            return (
                JarvisConcordanceAiSchema(
                    threat_assessment=(
                        f"Menace confirmée à Galafi [article:{seeded['art_galafi_id']}] "
                        f"avec source fictive [article:999999] et faux raccourci [#888888]."
                    ),
                    zone_impact=f"Blocage sur le corridor Addis-Djibouti [fb_post:{seeded['fb_post_id']}].",
                    cross_flux_synthesis=(
                        f"Recoupement presse [article:{seeded['art_galafi2_id']}] et SOCMINT "
                        f"avec faux IOC ioc:777777."
                    ),
                    recommended_actions=[
                        f"Alerter poste frontière Galafi [article:{seeded['art_galafi_id']}].",
                        "Ignorer référence imaginaire [ioc:777777].",
                    ],
                    cited_refs=[
                        f"article:{seeded['art_galafi_id']}",
                        f"fb_post:{seeded['fb_post_id']}",
                        "article:999999",
                        "#888888",
                        "ioc:777777",
                    ],
                ),
                {"input_tokens": 900, "output_tokens": 280, "provider": "openai_compat", "model": "deepseek-v4.1-flash-1214"},
            )
        raise AssertionError(f"Schéma inattendu: {schema_cls}")

    monkeypatch.setattr(jarvis_engine, "run_structured_ai_with_usage", _mock_llm)

    # 1. Scénario faible (mono-source sous le seuil 75) -> 0 appel LLM auto
    h1 = utc_offset_iso(hours=1)
    with get_db_connection() as conn:
        u_low = "https://www.lanation.dj/atelier-culturel-ordinaire"
        conn.execute(
            """
            INSERT INTO articles (
                guid_hash, canonical_url_hash, title, title_fr, summary, content_clean, content_fr,
                url, source_name, published_at, created_at, engine, translation_status
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'direct', 'completed')
            """,
            (
                compute_url_hash(u_low),
                compute_url_hash(u_low),
                "Salon du livre et de la culture à Djibouti-Ville",
                "Salon du livre et de la culture à Djibouti-Ville",
                "Inauguration culturelle calme au palais du peuple de Djibouti.",
                "Inauguration culturelle calme au palais du peuple de Djibouti.",
                "Inauguration culturelle calme au palais du peuple de Djibouti.",
                u_low,
                "La Nation (Djibouti)",
                h1,
                h1,
            ),
        )
        conn.commit()

    r_low = client.post("/api/jarvis/correlate", json={"hours": 24, "allow_auto_llm": True})
    assert r_low.status_code == 200
    assert r_low.json()["auto_llm_triggered"] is False
    assert calls["count"] == 0

    # 2. Ajouter le scénario critique multi-flux -> 1 seul appel auto LLM + scrubbing anti-hallucination
    seeded = _seed_djibouti_multi_flux_scenario()
    r_crit = client.post("/api/jarvis/correlate", json={"hours": 24, "allow_auto_llm": True})
    assert r_crit.status_code == 200
    crit_body = r_crit.json()
    assert crit_body["auto_llm_triggered"] is True
    assert crit_body["llm_analyzed_key"]
    assert calls["count"] == 1

    analyzed_key = crit_body["llm_analyzed_key"]
    # 3. Appel manuel sur le même state_hash -> Cache Hit (0 nouvel appel LLM) + vérification anti-hallucination
    r_cached = client.post(f"/api/jarvis/concordances/{analyzed_key}/analyze", json={"force_refresh": False})
    assert r_cached.status_code == 200
    an = r_cached.json()
    assert an["cached"] is True
    assert an["llm_used"] is True
    assert calls["count"] == 1  # Aucun nouvel appel LLM !

    # Vérifier qu'aucune citation hallucinée ne subsiste
    assert "article:999999" not in an["analysis"]["cited_refs"]
    assert "article:888888" not in an["analysis"]["cited_refs"]
    assert "ioc:777777" not in an["analysis"]["cited_refs"]
    assert "[réf. invalide filtrée]" in an["analysis"]["threat_assessment"]
    assert all(r["ref_id"] not in ("article:999999", "article:888888", "ioc:777777") for r in an["verified_sources"])
    assert len(an["verified_sources"]) >= 1


@pytest.mark.asyncio
async def test_jarvis_briefing_not_blocked_by_critical_cooldown_and_scheduler_idempotent(isolated_env, monkeypatch):
    """Un briefing pré-revue (11h/18h EAT) n'est PAS bloqué par le cooldown critique et reste idempotent par jour/créneau."""
    seeded = _seed_djibouti_multi_flux_scenario()
    update_ai_config({
        "provider": "openai_compat",
        "openai_compat_base_url": "https://api.mammouth.ai/v1",
        "openai_compat_model": "deepseek-v4.1-flash-1214",
        "openai_compat_api_key": "sk-test-jarvis",
    })

    calls = {"concordance": 0, "briefing": 0}

    async def _mock_llm(system_prompt: str, user_prompt: str, schema_cls: Any, timeout_seconds: Any = None):
        if schema_cls is JarvisConcordanceAiSchema:
            calls["concordance"] += 1
            return (
                JarvisConcordanceAiSchema(
                    threat_assessment=f"Critique [article:{seeded['art_galafi_id']}]",
                    zone_impact="Corridor Éthiopie",
                    cross_flux_synthesis="Multi-flux confirmé.",
                    recommended_actions=["Vigilance renforcée"],
                    cited_refs=[f"article:{seeded['art_galafi_id']}"],
                ),
                {"input_tokens": 500, "output_tokens": 150, "provider": "openai_compat", "model": "deepseek-v4.1-flash-1214"},
            )
        if schema_cls is JarvisBriefingAiSchema:
            calls["briefing"] += 1
            return (
                JarvisBriefingAiSchema(
                    headline="Briefing Mi-Journée SDAT — Vigilance Galafi & Surface .dj",
                    executive_brief=f"Situation sous tension à Galafi [article:{seeded['art_galafi_id']}] et cyber [surface:{seeded['surface_id']}].",
                    priority_zones=["corridor_ethiopie", "cyber_surface_dj"],
                    watchpoints_next_12h=[f"Suivi convoi Galafi [article:{seeded['art_galafi_id']}]"],
                    cited_refs=[f"article:{seeded['art_galafi_id']}", f"surface:{seeded['surface_id']}"],
                ),
                {"input_tokens": 700, "output_tokens": 220, "provider": "openai_compat", "model": "deepseek-v4.1-flash-1214"},
            )
        raise AssertionError(f"Schéma inattendu: {schema_cls}")

    monkeypatch.setattr(jarvis_engine, "run_structured_ai_with_usage", _mock_llm)

    # 11h00 EAT == 08h00 UTC
    eat_11h_as_utc = datetime(2026, 12, 29, 8, 15, 0, tzinfo=timezone.utc)
    res1 = await run_jarvis_background_cycle(now_utc=eat_11h_as_utc)
    assert res1["correlation"]["auto_llm_triggered"] is True
    # Même juste après le déclenchement auto critique (cooldown 30 min actif), le briefing 11h EAT DOIT passer !
    assert res1["briefing_triggered"] is True
    assert res1["briefing_slot"] == "midday"
    assert res1["briefing_llm_used"] is True
    assert calls["briefing"] == 1

    # Second passage dans la même heure EAT -> idempotent (0 nouveau briefing LLM)
    res2 = await run_jarvis_background_cycle(now_utc=eat_11h_as_utc + timedelta(minutes=25))
    assert res2["briefing_triggered"] is False
    assert calls["briefing"] == 1


def test_jarvis_copilot_query_budget_guardrail_sovereign_and_status_pin(client, isolated_env, monkeypatch):
    """Vérifie requête Copilote + cache query_hash + garde-fou budget + Mode Souverain Strict + PATCH status + PIN Chef."""
    seeded = _seed_djibouti_multi_flux_scenario()
    update_ai_config({
        "provider": "openai_compat",
        "openai_compat_base_url": "https://api.mammouth.ai/v1",
        "openai_compat_model": "deepseek-v4.1-flash-1214",
        "openai_compat_api_key": "sk-test-jarvis",
    })
    client.post("/api/jarvis/correlate", json={"hours": 24, "allow_auto_llm": False})

    query_calls = {"n": 0}

    async def _mock_query_llm(system_prompt: str, user_prompt: str, schema_cls: Any, timeout_seconds: Any = None):
        query_calls["n"] += 1
        assert schema_cls is JarvisQueryAiSchema
        return (
            JarvisQueryAiSchema(
                answer=f"Incident confirmé à Galafi [article:{seeded['art_galafi_id']}] (faux [article:555555]).",
                key_findings=[f"Relais SOCMINT [fb_post:{seeded['fb_post_id']}]"],
                confidence_note="Haute confiance (multi-sources).",
                cited_refs=[f"article:{seeded['art_galafi_id']}", f"fb_post:{seeded['fb_post_id']}", "article:555555"],
            ),
            {"input_tokens": 600, "output_tokens": 180, "provider": "openai_compat", "model": "deepseek-v4.1-flash-1214"},
        )

    monkeypatch.setattr(jarvis_engine, "run_structured_ai_with_usage", _mock_query_llm)

    # 1. Requête Copilote -> 1 appel LLM + filtrage article:555555
    q1 = client.post(
        "/api/jarvis/query",
        json={"question": "Quelle est la situation à Galafi ?", "zone_id": "corridor_ethiopie", "hours": 24},
    )
    assert q1.status_code == 200
    qd1 = q1.json()
    assert qd1["llm_used"] is True
    assert qd1["cached"] is False
    assert qd1["stripped_citations_count"] >= 1
    assert "article:555555" not in qd1["cited_refs"]
    assert query_calls["n"] == 1

    # 2. Même question (espaces/casse différents) -> Cache Hit 0 token
    q2 = client.post(
        "/api/jarvis/query",
        json={"question": "  quelle   est la situation à Galafi ? ", "zone_id": "corridor_ethiopie", "hours": 24},
    )
    assert q2.status_code == 200
    assert q2.json()["cached"] is True
    assert query_calls["n"] == 1

    # 3. Épuisement du plafond journalier (daily_max_calls=1) -> repli déterministe propre (HTTP 200, 0 appel LLM)
    r_set = client.put("/api/jarvis/settings", json={"daily_max_calls": 1})
    assert r_set.status_code == 200
    q3 = client.post(
        "/api/jarvis/query",
        json={"question": "Quelles alertes cyber sur .dj ?", "zone_id": "cyber_surface_dj", "hours": 24},
    )
    assert q3.status_code == 200
    assert q3.json()["llm_used"] is False
    assert q3.json()["fallback_reason"] == "daily_cap"
    assert query_calls["n"] == 1

    # 4. Mode Souverain Strict -> blocage cloud + repli déterministe
    client.put("/api/jarvis/settings", json={"daily_max_calls": 20})
    monkeypatch.setattr(jarvis_engine, "is_sovereign_strict_mode", lambda: True)
    q4 = client.post(
        "/api/jarvis/query",
        json={"question": "Menaces Bab el-Mandeb ?", "hours": 24},
    )
    assert q4.status_code == 200
    assert q4.json()["llm_used"] is False
    assert q4.json()["fallback_reason"] == "sovereign_strict"
    assert query_calls["n"] == 1

    # 5. Mise à jour statut concordance + PIN Chef 403 sur PUT /api/jarvis/settings
    ov = client.get("/api/jarvis/overview?hours=24").json()
    ckey = ov["concordances"][0]["concordance_key"]
    r_st = client.patch(f"/api/jarvis/concordances/{ckey}/status", json={"status": "acknowledged"})
    assert r_st.status_code == 200
    assert r_st.json()["new_status"] == "acknowledged"

    monkeypatch.setenv("SDAT_CHIEF_PIN", "778899")
    get_settings.cache_clear()
    try:
        r_denied = client.put("/api/jarvis/settings", json={"auto_trigger_threshold": 80})
        assert r_denied.status_code == 403
    finally:
        monkeypatch.delenv("SDAT_CHIEF_PIN", raising=False)
        get_settings.cache_clear()


def test_jarvis_48h_purge_unconditional_and_budget_rollup_preservation(client, isolated_env):
    """
    `purge_old_articles(hours=48)` purge inconditionnellement les 4 tables Jarvis > 48h
    (même quand 0 article est supprimé) tout en consolidant le coût dans `jarvis_budget_rollups`.
    """
    old_60h = utc_offset_iso(hours=60)
    expired_10h = utc_offset_iso(hours=10)
    now_iso = utc_now_iso()
    future_24h = (datetime.now(timezone.utc) + timedelta(hours=24)).isoformat()

    with get_db_connection() as conn:
        # 0 article expiré -> `to_delete` sera vide dans purge_old_articles() !
        conn.execute(
            """
            INSERT INTO jarvis_concordances (
                concordance_key, zone_id, zone_label, threat_type, severity, threat_score,
                title, summary_deterministic, state_hash, first_seen_at, last_seen_at, created_at, updated_at, expires_at
            ) VALUES ('jrv_expired_1', 'corridor_ethiopie', 'Corridor', 'frontalier', 'high', 65,
                      'Ancienne concordance', 'Résumé', 'hash1', ?, ?, ?, ?, ?)
            """,
            (old_60h, old_60h, old_60h, old_60h, expired_10h),
        )
        conn.execute(
            """
            INSERT INTO jarvis_briefings (
                briefing_key, slot, briefing_date_eat, window_hours, state_hash, llm_used,
                provider, model, payload_json, source_refs_json, created_at, expires_at
            ) VALUES ('2026-12-20:midday', 'midday', '2026-12-20', 12, 'bhash', 1,
                      'openai_compat', 'deepseek', '{}', '[]', ?, ?)
            """,
            (old_60h, expired_10h),
        )
        conn.execute(
            """
            INSERT INTO jarvis_query_cache (
                query_hash, question_norm, zone_filter, state_hash, llm_used,
                payload_json, source_refs_json, created_at, expires_at
            ) VALUES ('qhash_old', 'galafi', 'all', 'shash', 1, '{}', '[]', ?, ?)
            """,
            (old_60h, expired_10h),
        )
        # 1 ligne ledger expirée dans le MOIS courant -> doit être purgée ET consolidée dans jarvis_budget_rollups
        conn.execute(
            """
            INSERT INTO jarvis_llm_ledger (
                call_type, cache_key, provider, model, input_tokens, output_tokens,
                est_cost_usd, is_auto, status, created_at, expires_at
            ) VALUES ('critical_concordance', 'jrv_expired_1', 'openai_compat', 'deepseek',
                      2000, 500, 0.045, 1, 'ok', ?, ?)
            """,
            (now_iso, expired_10h),
        )
        # 1 concordance fraîche -> doit rester !
        conn.execute(
            """
            INSERT INTO jarvis_concordances (
                concordance_key, zone_id, zone_label, threat_type, severity, threat_score,
                title, summary_deterministic, state_hash, first_seen_at, last_seen_at, created_at, updated_at, expires_at
            ) VALUES ('jrv_fresh_1', 'ports_bases_djibouti', 'Ports', 'maritime', 'medium', 45,
                      'Concordance fraîche', 'Résumé', 'hash2', ?, ?, ?, ?, ?)
            """,
            (now_iso, now_iso, now_iso, now_iso, future_24h),
        )
        conn.commit()

    deleted_articles = purge_old_articles(hours=48, qualified_days=10)
    assert deleted_articles == 0

    with get_db_connection() as conn:
        assert conn.execute("SELECT COUNT(*) FROM jarvis_concordances").fetchone()[0] == 1
        assert conn.execute("SELECT concordance_key FROM jarvis_concordances").fetchone()[0] == "jrv_fresh_1"
        assert conn.execute("SELECT COUNT(*) FROM jarvis_briefings").fetchone()[0] == 0
        assert conn.execute("SELECT COUNT(*) FROM jarvis_query_cache").fetchone()[0] == 0
        assert conn.execute("SELECT COUNT(*) FROM jarvis_llm_ledger").fetchone()[0] == 0
        rollup = conn.execute("SELECT SUM(purged_cost_usd) AS c, SUM(purged_calls) AS n FROM jarvis_budget_rollups").fetchone()
        assert rollup["n"] == 1
        assert abs(float(rollup["c"]) - 0.045) < 1e-6

    # Le budget mensuel restitué par l'API conserve exactement le coût consolidé !
    budget = client.get("/api/jarvis/budget").json()
    assert abs(float(budget["monthly_spent_usd"]) - 0.045) < 1e-6
    assert budget["daily_calls"] == 1
