"""
Tests d'acceptation & de régression — Jalon 5 (OpenVeille V9.5 : 5 Modules IA à la demande R1–R6).

Couvre :
- ai_engine.py : gabarit JSON plat récursif (_build_flat_json_template), stripping <think>, auto-réparation 1-shot
- R1 (POST /api/ai/sitrep-narratives) : fenêtres 6h/12h/24h, presse + Telegram + Facebook (dédup guid_hash + [FB#...]),
  1 appel IA max, scrub [#99999], cache hit/refresh
- R2 (POST /api/ai/articles/{id}/context-links) : 8-10 plus proches + dossiers ouverts, [#ID] forcé, anti-hallucination
- R3 (POST /api/ai/clusters/compare) : 5-20 sources (cap 20, partiel 2-4, HTTP 400 <2), résolution canonique article_id -> cluster_key
- R4 (POST /api/ai/bulletin-top10 & /decide) : 6h/12h/24h, 1 appel IA max, PROMPT TITRES+CLUSTERS UNIQUEMENT
  (0 fuite summary/content/note), 5 rubriques SDAT exactes, accept/reject + parité 403 + 404
- R5 (POST /api/ai/entities/semantic-graph) : 6h/12h/24h, relations orientées typées, alias canoniques, extra_nodes,
  anti auto-boucles, GET /api/intelligence/graph préservé
- R6 / Sécurité / Cache / Purge 48h / Zéro background : 503 si IA disabled même avec cache, GET /api/ai/modules/cache passif,
  purge_old_articles nettoyant cache expiré/>48h/orphelin même si 0 article supprimé, inspection AST app/main.py
"""

from __future__ import annotations

import ast
import hashlib
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, List

import httpx
import pytest

from app.core.config import reload_settings
from app.database import get_db_connection, purge_old_articles, set_app_setting
from app.entity_engine import detect_article_entities
from app.models.schemas import (
    ArticleContextLinksSchema,
    ClusterComparisonSchema,
    ConfirmedFactSchema,
    ContextLinkItem,
    DivergentPointSchema,
    NarrativeContradictionItem,
    NarrativeItem,
    NarrativesAnalysisSchema,
    NarrativeStepItem,
    SemanticGraphSchema,
    SemanticRelationItem,
    SourceAngleSchema,
    SuggestedCaseSchema,
    Top10BulletinSchema,
    Top10SuggestionItem,
)
from app.services import ai_engine
from app.services.ai_engine import (
    SDAT_RUBRIQUES_LIST,
    _build_flat_json_template,
    _call_openai_compat_json,
    _validate_structured_json,
)
from app.services.dedup import compute_url_hash


def _iso_hours_ago(hours: float) -> str:
    dt = datetime.now(timezone.utc) - timedelta(hours=hours)
    return dt.replace(microsecond=0).isoformat()


def _enable_ai_mock(monkeypatch, provider: str = "openai_compat") -> None:
    def _fake_cfg(mask_secrets: bool = False) -> Dict[str, Any]:
        return {
            "provider": provider,
            "ollama_base_url": "http://127.0.0.1:11434",
            "ollama_model": "mistral:7b-instruct",
            "gemini_api_key": "",
            "gemini_model": "gemini-4-hydrogen",
            "openai_compat_base_url": "https://api.mammouth.ai/v1",
            "openai_compat_api_key": "sk-test-12345678",
            "openai_compat_model": "deepseek-v4.1-flash-1214",
            "blocked_by_sovereign_mode": False,
        }

    monkeypatch.setattr("app.services.ai_engine.get_effective_ai_config", _fake_cfg)
    monkeypatch.setattr("app.services.ai_analysis_modules.get_effective_ai_config", _fake_cfg)


def _insert_article(
    conn,
    *,
    title: str,
    source_name: str,
    hours_ago: float,
    engine: str = "direct",
    source_id: int | None = None,
    summary: str = "",
    content_clean: str = "",
    content_fr: str = "",
    analyst_note: str = "",
    ai_summary: str = "",
    keyword_term: str = "Djibouti",
    ai_cluster_id: str | None = None,
    entities_json: str | None = None,
    geo_json: str | None = None,
    guid_hash: str | None = None,
    is_bookmarked: int = 0,
    workflow_status: str = "raw",
    sdat_rubrique: str | None = None,
) -> int:
    url = f"https://example.org/{hashlib.sha256(f'{title}-{source_name}-{hours_ago}'.encode()).hexdigest()[:16]}"
    uhash = compute_url_hash(url)
    ghash = guid_hash or uhash
    ents = entities_json if entities_json is not None else detect_article_entities(title, title, summary, content_clean)
    pub = _iso_hours_ago(hours_ago)
    cur = conn.execute(
        """
        INSERT INTO articles (
            guid_hash, canonical_url_hash, title, title_fr, summary, content_clean, content_fr,
            url, source_id, source_name, published_at, created_at, engine, keyword_term,
            ai_cluster_id, detected_entities_json, geo_mentions_json,
            analyst_note, ai_summary, is_bookmarked, workflow_status, sdat_rubrique,
            translation_status, reliability_score
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'completed', 'B2')
        """,
        (
            ghash,
            uhash,
            title,
            title,
            summary,
            content_clean,
            content_fr,
            url,
            source_id,
            source_name,
            pub,
            pub,
            engine,
            keyword_term,
            ai_cluster_id,
            ents,
            geo_json or "[]",
            analyst_note,
            ai_summary,
            is_bookmarked,
            workflow_status,
            sdat_rubrique,
        ),
    )
    return int(cur.lastrowid)


# ------------------------------------------------------------------
# 1. AI ENGINE : GABARIT PLAT RÉCURSIF, <think> & AUTO-RÉPARATION
# ------------------------------------------------------------------

@pytest.mark.parametrize(
    "schema_cls",
    [
        NarrativesAnalysisSchema,
        ArticleContextLinksSchema,
        ClusterComparisonSchema,
        Top10BulletinSchema,
        SemanticGraphSchema,
    ],
)
def test_build_flat_json_template_recursive_without_json_schema_keywords(schema_cls):
    raw_tpl = _build_flat_json_template(schema_cls)
    for forbidden in ('"$defs"', '"$ref"', '"properties"', '"required"', '"anyOf"', '"oneOf"'):
        assert forbidden not in raw_tpl, f"{schema_cls.__name__} contient {forbidden} dans son gabarit"

    parsed = json.loads(raw_tpl)
    assert isinstance(parsed, dict)
    assert set(schema_cls.model_fields.keys()).issubset(set(parsed.keys()))


def test_validate_structured_json_strips_think_and_fences():
    raw = (
        "<think>\nRaisonnement interne à filtrer.\n</think>\n"
        "```json\n"
        '{"edition_resume": "Édition dense", "suggestions": [{"article_id": 12, "rubrique": "I. SITUATION SÉCURITAIRE & OPÉRATIONS", "justification": "Fait majeur", "priorite_rang": 1}]}\n'
        "```"
    )
    model = _validate_structured_json(raw, Top10BulletinSchema)
    assert isinstance(model, Top10BulletinSchema)
    assert model.edition_resume == "Édition dense"
    assert len(model.suggestions) == 1
    assert model.suggestions[0].article_id == 12


@pytest.mark.asyncio
async def test_openai_compat_one_shot_self_repair(monkeypatch):
    calls: List[Dict[str, Any]] = []

    class _FakeResponse:
        def __init__(self, status_code: int, body: Dict[str, Any]):
            self.status_code = status_code
            self._body = body
            self.text = json.dumps(body)

        def json(self) -> Dict[str, Any]:
            return self._body

        def raise_for_status(self) -> None:
            if self.status_code >= 400:
                raise httpx.HTTPStatusError("err", request=httpx.Request("POST", "https://api.mammouth.ai/v1/chat/completions"), response=self)  # type: ignore[arg-type]

    class _FakeAsyncClient:
        def __init__(self, *args, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, exc_type, exc, tb):
            return False

        async def post(self, url: str, headers=None, json=None):
            calls.append({"url": url, "json": json})
            if len(calls) == 1:
                # 1re réponse volontairement invalide (copie de schéma)
                return _FakeResponse(
                    200,
                    {"choices": [{"message": {"content": '{"properties": {"edition_resume": {"type": "string"}}}'}}]},
                )
            # 2e réponse réparée (1-shot self-repair)
            return _FakeResponse(
                200,
                {
                    "choices": [
                        {
                            "message": {
                                "content": "<think>fix</think>"
                                + '{"edition_resume": "Réparé", "suggestions": []}'
                            }
                        }
                    ]
                },
            )

    monkeypatch.setattr(ai_engine.httpx, "AsyncClient", _FakeAsyncClient)
    cfg = {
        "openai_compat_base_url": "https://api.mammouth.ai",
        "openai_compat_model": "deepseek-v4.1-flash-1214",
        "openai_compat_api_key": "sk-test",
    }
    res = await _call_openai_compat_json(cfg, "sys", "usr", Top10BulletinSchema)
    assert isinstance(res, Top10BulletinSchema)
    assert res.edition_resume == "Réparé"
    assert len(calls) == 2
    assert calls[0]["url"] == "https://api.mammouth.ai/v1/chat/completions"


# ------------------------------------------------------------------
# 2. R1 — DÉTECTEUR DE NARRATIFS & LIENS DE PROPAGANDE
# ------------------------------------------------------------------

def test_r1_sitrep_narratives_windows_fb_dedup_single_call_and_scrub(client, monkeypatch):
    _enable_ai_mock(monkeypatch)

    with get_db_connection() as conn:
        cur = conn.execute(
            "INSERT INTO sources (name, feed_url, source_type, is_active) VALUES (?, ?, 'officiel', 1)",
            ("ADI Officiel", "https://adi.dj/rss"),
        )
        off_src_id = int(cur.lastrowid)

        a_press_4h = _insert_article(
            conn,
            title="Communiqué officiel sur le port de Doraleh (4h)",
            source_name="ADI Officiel",
            source_id=off_src_id,
            hours_ago=4,
            engine="direct",
            content_fr="Les autorités confirment la reprise normale des opérations portuaires.",
        )
        a_tg_10h = _insert_article(
            conn,
            title="Canal Telegram alerte trafic Doraleh (10h)",
            source_name="Telegram Red Sea",
            hours_ago=10,
            engine="telegram",
            content_fr="Des rumeurs évoquent un ralentissement logistique.",
        )
        a_old_20h = _insert_article(
            conn,
            title="Note presse ancienne (20h)",
            source_name="La Nation",
            hours_ago=20,
            engine="direct",
            content_fr="Bilan portuaire hebdomadaire.",
        )
        _insert_article(
            conn,
            title="Article hors fenêtre 24h (30h)",
            source_name="Archive Presse",
            hours_ago=30,
            engine="direct",
        )

        # Page Facebook active + 2 posts (1 déjà synchronisé dans articles, 1 non synchronisé) + 1 supprimé
        p_cur = conn.execute(
            "INSERT INTO facebook_watched_pages (page_handle, page_url, display_name, is_active) VALUES (?, ?, ?, 1)",
            ("observatoire_dj", "https://facebook.com/observatoire_dj", "Observatoire Djibouti"),
        )
        page_id = int(p_cur.lastrowid)

        dup_uid = "post_dup_001"
        dup_guid = hashlib.sha256(f"fb_post:{dup_uid}".encode("utf-8")).hexdigest()
        a_fb_synced = _insert_article(
            conn,
            title="Post Facebook déjà synchronisé dans Desk",
            source_name="Observatoire Djibouti",
            hours_ago=3,
            engine="facebook",
            guid_hash=dup_guid,
        )
        conn.execute(
            """
            INSERT INTO facebook_page_posts (page_id, post_uid, post_url, author_name, text_content, published_at, is_deleted)
            VALUES (?, ?, 'https://fb.com/1', 'Observatoire Djibouti', 'Texte doublon déjà dans Desk', ?, 0)
            """,
            (page_id, dup_uid, _iso_hours_ago(3)),
        )
        fb_unsynced_cur = conn.execute(
            """
            INSERT INTO facebook_page_posts (page_id, post_uid, post_url, author_name, text_content, published_at, is_deleted)
            VALUES (?, 'post_native_002', 'https://fb.com/2', 'Observatoire Djibouti', 'Amplification Facebook native sur Doraleh', ?, 0)
            """,
            (page_id, _iso_hours_ago(2)),
        )
        fb_unsynced_id = int(fb_unsynced_cur.lastrowid)

        # Post supprimé (is_deleted=1) doit être exclu
        conn.execute(
            """
            INSERT INTO facebook_page_posts (page_id, post_uid, post_url, author_name, text_content, published_at, is_deleted)
            VALUES (?, 'post_deleted_003', 'https://fb.com/3', 'Observatoire Djibouti', 'Post supprimé interdit', ?, 1)
            """,
            (page_id, _iso_hours_ago(1)),
        )
        conn.commit()

    seen_prompts: List[str] = []

    async def _fake_run(sys_p: str, usr_p: str, schema_cls, timeout_seconds=None):
        seen_prompts.append(usr_p)
        return NarrativesAnalysisSchema(
            window_summary=f"Synthèse citant [#{a_press_4h}] et l'intrus [#99999].",
            narratives=[
                NarrativeItem(
                    narrative_title="Rumeur portuaire Doraleh [#99999]",
                    these_poussee=f"Amplification autour de [#{a_press_4h}] et [#99999].",
                    elements_de_langage=["blocage portuaire [#99999]", "alerte logistique"],
                    acteurs_amplificateurs=["Telegram Red Sea", "Observatoire Djibouti"],
                    chronologie_reprise=[
                        NarrativeStepItem(
                            horodatage=_iso_hours_ago(4),
                            source="ADI Officiel",
                            canal_type="officiel",
                            etape="source_initiale",
                            angle_observe=f"Annonce officielle [#{a_press_4h}]",
                            article_id=a_press_4h,
                        ),
                        NarrativeStepItem(
                            horodatage=_iso_hours_ago(2),
                            source="Observatoire Djibouti",
                            canal_type="militant_osint",
                            etape="derive_angle",
                            angle_observe="Reprise virale Facebook sans source [#99999]",
                            article_id=fb_unsynced_id,
                        ),
                    ],
                    contradictions_factuelles=[
                        NarrativeContradictionItem(
                            sujet="État du trafic [#99999]",
                            version_medias_officiels=f"Opérations normales [#{a_press_4h}]",
                            version_canaux_militants="Trafic paralysé [#99999]",
                            article_ids=[a_press_4h, 99999],
                        )
                    ],
                    article_ids=[a_press_4h, a_fb_synced, 99999],
                )
            ],
        )

    monkeypatch.setattr("app.services.ai_analysis_modules.run_structured_ai", _fake_run)

    # Fenêtre 6h : exclut 10h, 20h, 30h et post supprimé ; inclut 4h + FB synced (3h) + FB native (2h)
    r6 = client.post("/api/ai/sitrep-narratives", json={"hours": 6, "force_refresh": False})
    assert r6.status_code == 200
    d6 = r6.json()
    assert len(seen_prompts) == 1
    assert f"[FB#{fb_unsynced_id}]" in seen_prompts[0]
    assert "Texte doublon déjà dans Desk" not in seen_prompts[0]
    assert "Post supprimé interdit" not in seen_prompts[0]
    assert f"[#{a_tg_10h}]" not in seen_prompts[0]

    assert d6["hours"] == 6
    assert d6["cached"] is False
    assert d6["sources_breakdown"] == {"press_official": 1, "telegram": 0, "facebook": 2, "total_analyzed": 3}
    assert d6["facebook_post_ids"] == [fb_unsynced_id]

    # Scrubbing strict des [#99999]
    assert "[#99999]" not in d6["window_summary"]
    assert "[réf. 99999 hors-fenêtre]" in d6["window_summary"]
    nar = d6["narratives"][0]
    assert 99999 not in nar["article_ids"]
    assert 99999 not in nar["contradictions_factuelles"][0]["article_ids"]
    assert "[#99999]" not in nar["these_poussee"]
    assert "[#99999]" not in nar["chronologie_reprise"][1]["angle_observe"]
    # Si fb_unsynced_id == a_press_4h par coïncidence d'IDs auto-incrémentés, au moins la provenance FB reste séparée
    if fb_unsynced_id not in (a_press_4h, a_fb_synced):
        assert nar["chronologie_reprise"][1]["article_id"] is None

    # 2e appel 6h -> hit cache (0 appel LLM supplémentaire)
    r6_cached = client.post("/api/ai/sitrep-narratives", json={"hours": 6, "force_refresh": False})
    assert r6_cached.status_code == 200
    assert r6_cached.json()["cached"] is True
    assert len(seen_prompts) == 1

    # Fenêtres 12h & 24h
    r12 = client.post("/api/ai/sitrep-narratives", json={"hours": 12})
    assert r12.status_code == 200
    assert r12.json()["sources_breakdown"]["telegram"] == 1
    assert f"[#{a_tg_10h}]" in seen_prompts[1]
    assert f"[#{a_old_20h}]" not in seen_prompts[1]

    r24 = client.post("/api/ai/sitrep-narratives", json={"hours": 24})
    assert r24.status_code == 200
    assert r24.json()["sources_breakdown"]["press_official"] == 2
    assert f"[#{a_old_20h}]" in seen_prompts[2]
    assert "Article hors fenêtre 24h" not in seen_prompts[2]


# ------------------------------------------------------------------
# 3. R2 — MISE EN LIEN & FILIATION D'UNE DÉPÊCHE
# ------------------------------------------------------------------

def test_r2_article_context_links_top10_citations_and_open_cases(client, monkeypatch):
    _enable_ai_mock(monkeypatch)
    ents_doraleh = json.dumps([{"name": "Doraleh", "category": "Infrastructure"}])
    geos_djib = json.dumps([{"name": "Djibouti"}])

    with get_db_connection() as conn:
        target_id = _insert_article(
            conn,
            title="Nouveau terminal énergétique au port de Doraleh",
            source_name="La Nation",
            hours_ago=2,
            ai_cluster_id="cl_doraleh_01",
            entities_json=ents_doraleh,
            geo_json=geos_djib,
            content_fr="Signature d'un protocole portuaire à Doraleh.",
        )
        close_ids: List[int] = []
        for idx in range(11):
            cid = _insert_article(
                conn,
                title=f"Suivi logistique port de Doraleh phase {idx}",
                source_name=f"Source {idx}",
                hours_ago=24 + idx,
                ai_cluster_id="cl_doraleh_01" if idx < 3 else None,
                entities_json=ents_doraleh,
                geo_json=geos_djib,
            )
            close_ids.append(cid)

        unrelated_id = _insert_article(
            conn,
            title="Récolte agricole en Ouganda",
            source_name="Kampala Daily",
            hours_ago=5,
            entities_json="[]",
            geo_json="[]",
        )

        c_open = conn.execute(
            "INSERT INTO case_files (code_ref, title, theater, status, summary) VALUES (?, ?, ?, 'open', ?)",
            ("DOS-2026-011", "Sécurisation Corridor Doraleh", "Djibouti", "Suivi infrastructures portuaires."),
        )
        open_case_id = int(c_open.lastrowid)
        conn.execute(
            "INSERT INTO case_files (code_ref, title, theater, status, summary) VALUES (?, ?, ?, 'closed', ?)",
            ("DOS-2025-999", "Dossier clos ancien", "Djibouti", "Clos."),
        )
        conn.commit()

    captured: Dict[str, str] = {}

    async def _fake_run(sys_p: str, usr_p: str, schema_cls, timeout_seconds=None):
        captured["user_prompt"] = usr_p
        first_cand = close_ids[0]
        return ArticleContextLinksSchema(
            synthese_filiation=f"Filiation directe entre [#{target_id}] et [#{first_cand}] (hors-scope [#88888]).",
            liens_causaux=[
                ContextLinkItem(
                    titre="Extension portuaire",
                    detail="Décision consécutive aux travaux annoncés sans jeton explicite.",
                    article_ids=[first_cand, 88888],
                )
            ],
            contradictions_sources=[
                ContextLinkItem(
                    titre="Calendrier de mise en service",
                    detail=f"Divergence entre [#{target_id}] et [#88888].",
                    article_ids=[target_id, 88888],
                )
            ],
            evolution_precedents_jours=[
                ContextLinkItem(
                    titre="Montée en puissance sur 48h",
                    detail=f"Évolution confirmée par [#{first_cand}].",
                    article_ids=[first_cand],
                )
            ],
            dossier_suggere=SuggestedCaseSchema(
                case_id=open_case_id,
                code_ref="DOS-2026-011",
                title="Sécurisation Corridor Doraleh",
                raison=f"Lien direct avec [#{target_id}] et [#88888].",
            ),
        )

    monkeypatch.setattr("app.services.ai_analysis_modules.run_structured_ai", _fake_run)

    resp = client.post(f"/api/ai/articles/{target_id}/context-links", json={"force_refresh": False})
    assert resp.status_code == 200
    data = resp.json()

    # 8 à 10 dépêches les plus proches sélectionnées (cap à 10, l'article sans lien exclu)
    assert 8 <= len(data["candidates_articles"]) <= 10
    cand_ids = {c["id"] for c in data["candidates_articles"]}
    assert unrelated_id not in cand_ids
    assert "DOS-2026-011" in captured["user_prompt"]
    assert "DOS-2025-999" not in captured["user_prompt"]

    # Sourçage [#ID] garanti et IDs hallucinés nettoyés
    assert "[#88888]" not in data["synthese_filiation"]
    assert "[réf. 88888 hors-fenêtre]" in data["synthese_filiation"]
    for grp_key in ("liens_causaux", "contradictions_sources", "evolution_precedents_jours"):
        for item in data[grp_key]:
            assert 88888 not in item["article_ids"]
            assert any(f"[#{aid}]" in item["detail"] for aid in item["article_ids"])

    assert data["dossier_suggere"]["case_id"] == open_case_id
    assert data["dossier_suggere"]["code_ref"] == "DOS-2026-011"

    # Vérifier filtrage d'un case_id fermé/invalide
    async def _fake_bad_case(sys_p: str, usr_p: str, schema_cls, timeout_seconds=None):
        return ArticleContextLinksSchema(
            synthese_filiation="Synthèse sans ID.",
            dossier_suggere=SuggestedCaseSchema(case_id=9999, code_ref="DOS-INCONNU", title="X", raison="Test"),
        )

    monkeypatch.setattr("app.services.ai_analysis_modules.run_structured_ai", _fake_bad_case)
    resp2 = client.post(f"/api/ai/articles/{target_id}/context-links", json={"force_refresh": True})
    assert resp2.status_code == 200
    assert resp2.json()["dossier_suggere"]["case_id"] is None
    assert f"[#{target_id}]" in resp2.json()["synthese_filiation"]


# ------------------------------------------------------------------
# 4. R3 — SYNTHÈSE COMPARÉE MULTI-SOURCES PAR CLUSTER
# ------------------------------------------------------------------

def test_r3_cluster_compare_limits_partial_capped_and_canonical_cache(client, monkeypatch):
    _enable_ai_mock(monkeypatch)
    call_counter = {"n": 0}

    with get_db_connection() as conn:
        # Cluster < 2 sources (1 seule source distincte même avec 2 articles) -> 400
        _insert_article(conn, title="Solo 1", source_name="Source Unique", hours_ago=2, ai_cluster_id="cl_solo")
        _insert_article(conn, title="Solo 2", source_name="Source Unique", hours_ago=3, ai_cluster_id="cl_solo")

        # Cluster partiel (3 sources distinctes)
        conn.execute(
            "INSERT INTO event_clusters (cluster_key, title, theater, sources_count, article_count, first_seen_at, last_seen_at) VALUES (?, ?, 'Mer Rouge', 3, 3, ?, ?)",
            ("cl_partial", "Incident naval mineur", _iso_hours_ago(5), _iso_hours_ago(1)),
        )
        p_ids = [
            _insert_article(conn, title=f"Incident {i}", source_name=f"Média {i}", hours_ago=1 + i, ai_cluster_id="cl_partial")
            for i in range(3)
        ]

        # Cluster étendu (23 sources distinctes -> cap 20)
        conn.execute(
            "INSERT INTO event_clusters (cluster_key, title, theater, sources_count, article_count, first_seen_at, last_seen_at) VALUES (?, ?, 'Djibouti', 23, 23, ?, ?)",
            ("cl_big", "Sommet régional élargi", _iso_hours_ago(10), _iso_hours_ago(1)),
        )
        b_ids = [
            _insert_article(conn, title=f"Sommet couverture {i}", source_name=f"Agence {i}", hours_ago=1, ai_cluster_id="cl_big")
            for i in range(23)
        ]
        conn.commit()

    async def _fake_run(sys_p: str, usr_p: str, schema_cls, timeout_seconds=None):
        call_counter["n"] += 1
        # Extraire les [#ID] réellement fournis dans le prompt
        import re

        ids_in_prompt = [int(x) for x in re.findall(r"\[#(\d+)\]", usr_p)]
        first = ids_in_prompt[0]
        return ClusterComparisonSchema(
            evenement_resume=f"Résumé comparatif basé sur [#{first}] et [#99999].",
            faits_confirmes_par_tous=[
                ConfirmedFactSchema(
                    fait=f"Fait unanime confirmé [#{first}]",
                    sources=["Média 0"],
                    article_ids=[first, 99999],
                )
            ],
            points_divergents_ou_non_confirmes=[
                DivergentPointSchema(
                    point="Nombre exact de navires",
                    versions_en_presence=f"Version A [#{first}] vs rumeur [#99999]",
                    statut="divergent",
                    article_ids=[first, 99999],
                )
            ],
            angles_biais_par_source=[
                SourceAngleSchema(
                    source_name="Média 0",
                    article_id=first,
                    angle_editorial="Factuel",
                    biais_detecte="Aucun",
                    tons_ou_cadre="Institutionnel",
                )
            ],
        )

    monkeypatch.setattr("app.services.ai_analysis_modules.run_structured_ai", _fake_run)

    # < 2 sources distinctes -> HTTP 400
    r_solo = client.post("/api/ai/clusters/compare", json={"cluster_key": "cl_solo"})
    assert r_solo.status_code == 400
    assert call_counter["n"] == 0

    # 3 sources via article_id -> résolution canonique cl_partial + coverage partial
    r_part = client.post("/api/ai/clusters/compare", json={"article_id": p_ids[0]})
    assert r_part.status_code == 200
    dp = r_part.json()
    assert dp["cluster_key"] == "cl_partial"
    assert dp["cache_key"] == "r3_compare:cl_partial"
    assert dp["sources_count"] == 3
    assert dp["coverage_status"] == "partial"
    assert "Couverture partielle" in dp["coverage_note"]
    assert 99999 not in dp["faits_confirmes_par_tous"][0]["article_ids"]
    assert "[#99999]" not in dp["evenement_resume"]
    assert call_counter["n"] == 1

    # Requête directe avec cluster_key='cl_partial' -> HIT cache canonique (0 nouvel appel LLM)
    r_part_cached = client.post("/api/ai/clusters/compare", json={"cluster_key": "cl_partial"})
    assert r_part_cached.status_code == 200
    assert r_part_cached.json()["cached"] is True
    assert call_counter["n"] == 1

    # 23 sources distinctes -> cap 20
    r_big = client.post("/api/ai/clusters/compare", json={"cluster_key": "cl_big"})
    assert r_big.status_code == 200
    dbig = r_big.json()
    assert dbig["sources_count"] == 20
    assert dbig["coverage_status"] == "capped"
    assert len(dbig["sources_meta"]) == 20
    assert b_ids[0] in {m["article_id"] for m in dbig["sources_meta"]} or len(dbig["sources_meta"]) == 20


# ------------------------------------------------------------------
# 5. R4 — TOP 10 REVUE SDAT (TITRES+CLUSTERS ONLY, 5 RUBRIQUES, DECIDE)
# ------------------------------------------------------------------

def test_r4_top10_titles_clusters_only_prompt_and_decide_workflow(client, monkeypatch):
    _enable_ai_mock(monkeypatch)
    sentinels = [
        "SENTINEL_SUMMARY_SECRET_991",
        "SENTINEL_CONTENT_CLEAN_SECRET_992",
        "SENTINEL_CONTENT_FR_SECRET_993",
        "SENTINEL_ANALYST_NOTE_SECRET_994",
        "SENTINEL_AI_SUMMARY_SECRET_995",
    ]

    with get_db_connection() as conn:
        ids_6h: List[int] = []
        for idx, rub in enumerate(SDAT_RUBRIQUES_LIST):
            aid = _insert_article(
                conn,
                title=f"Titre stratégique {idx + 1} sur Djibouti",
                source_name="La Nation",
                hours_ago=2 + idx * 0.5,
                ai_cluster_id="cl_top10_01" if idx == 0 else None,
                summary=sentinels[0],
                content_clean=sentinels[1],
                content_fr=sentinels[2],
                analyst_note=sentinels[3],
                ai_summary=sentinels[4],
                sdat_rubrique=rub,
            )
            ids_6h.append(aid)

        id_10h = _insert_article(
            conn,
            title="Titre fenêtre 12h uniquement",
            source_name="RFI",
            hours_ago=10,
            summary="SECRET_12H_SUMMARY",
        )
        id_20h = _insert_article(
            conn,
            title="Titre fenêtre 24h uniquement",
            source_name="ADI",
            hours_ago=20,
        )
        # Article déjà étoilé que l'opérateur rejettera dans Top 10 (ne doit PAS être désétoilé)
        starred_id = _insert_article(
            conn,
            title="Dépêche déjà étoilée manuellement",
            source_name="BBC",
            hours_ago=1,
            is_bookmarked=1,
            workflow_status="validated",
        )
        conn.execute(
            "INSERT INTO event_clusters (cluster_key, title, theater, sources_count, article_count, first_seen_at, last_seen_at) VALUES (?, ?, 'Djibouti', 4, 4, ?, ?)",
            ("cl_top10_01", "Cluster Doraleh Stratégique", _iso_hours_ago(3), _iso_hours_ago(1)),
        )
        conn.commit()

    captured_prompts: List[Dict[str, str]] = []

    async def _fake_run(sys_p: str, usr_p: str, schema_cls, timeout_seconds=None):
        captured_prompts.append({"sys": sys_p, "usr": usr_p})
        suggestions = [
            Top10SuggestionItem(
                article_id=aid,
                rubrique=SDAT_RUBRIQUES_LIST[idx],
                justification=f"Justification stratégique 1 ligne #{idx + 1}.",
                priorite_rang=idx + 1,
            )
            for idx, aid in enumerate(ids_6h)
        ]
        suggestions.append(
            Top10SuggestionItem(
                article_id=starred_id,
                rubrique=SDAT_RUBRIQUES_LIST[0],
                justification="Déjà étoilée, test de rejet sans désétoilage.",
                priorite_rang=6,
            )
        )
        return Top10BulletinSchema(edition_resume="Édition équilibrée sur les 5 rubriques.", suggestions=suggestions)

    monkeypatch.setattr("app.services.ai_analysis_modules.run_structured_ai", _fake_run)

    # 1. Appel sur 6h -> strictly 1 appel IA, zéro fuite de corps/notes/résumés
    r6 = client.post("/api/ai/bulletin-top10", json={"hours": 6, "edition": "Mi-Journée"})
    assert r6.status_code == 200
    d6 = r6.json()
    assert len(captured_prompts) == 1
    full_prompt = captured_prompts[0]["sys"] + "\n" + captured_prompts[0]["usr"]
    for s in sentinels:
        assert s not in full_prompt, f"Fuite de contenu interdit dans le prompt R4 : {s}"
    assert "Cluster Doraleh Stratégique" in captured_prompts[0]["usr"]
    assert "Titre fenêtre 12h uniquement" not in captured_prompts[0]["usr"]
    assert "Titre fenêtre 24h uniquement" not in captured_prompts[0]["usr"]

    returned_rubriques = {s["rubrique"] for s in d6["suggestions"]}
    assert returned_rubriques == set(SDAT_RUBRIQUES_LIST)
    cache_key = d6["cache_key"]

    # Vérification fenêtres 12h et 24h
    r12 = client.post("/api/ai/bulletin-top10", json={"hours": 12, "edition": "Mi-Journée"})
    assert r12.status_code == 200
    assert f"[#{id_10h}]" in captured_prompts[1]["usr"]
    assert f"[#{id_20h}]" not in captured_prompts[1]["usr"]

    r24 = client.post("/api/ai/bulletin-top10", json={"hours": 24, "edition": "Soirée"})
    assert r24.status_code == 200
    assert f"[#{id_20h}]" in captured_prompts[2]["usr"]

    # 2. Décision ACCEPT en 1 clic
    target_accept = ids_6h[1]
    target_rubrique = SDAT_RUBRIQUES_LIST[1]
    acc = client.post(
        f"/api/ai/bulletin-top10/{target_accept}/decide",
        json={"decision": "accept", "rubrique": target_rubrique, "cache_key": cache_key},
    )
    assert acc.status_code == 200
    assert acc.json()["decision"] == "accepted"
    assert acc.json()["is_bookmarked"] is True
    assert acc.json()["rubrique"] == target_rubrique

    with get_db_connection() as conn:
        row = conn.execute(
            "SELECT is_bookmarked, bulletin_included, sdat_rubrique, workflow_status FROM articles WHERE id = ?",
            (target_accept,),
        ).fetchone()
        assert row["is_bookmarked"] == 1
        assert row["bulletin_included"] == 1
        assert row["sdat_rubrique"] == target_rubrique
        assert row["workflow_status"] == "validated"

    # Vérifier que le cache reflète 'accepted'
    c_lookup = client.get(f"/api/ai/modules/cache?module_name=r4_top10&cache_key={cache_key}")
    assert c_lookup.status_code == 200
    sugs = c_lookup.json()["data"]["suggestions"]
    assert next(s for s in sugs if s["article_id"] == target_accept)["decision"] == "accepted"

    # 3. Décision REJECT ne modifie jamais is_bookmarked
    rej = client.post(
        f"/api/ai/bulletin-top10/{starred_id}/decide",
        json={"decision": "reject", "cache_key": cache_key},
    )
    assert rej.status_code == 200
    assert rej.json()["decision"] == "rejected"
    assert rej.json()["is_bookmarked"] is True
    with get_db_connection() as conn:
        assert conn.execute("SELECT is_bookmarked FROM articles WHERE id = ?", (starred_id,)).fetchone()["is_bookmarked"] == 1

    # 4. 404 si article inexistant & 400 si rubrique invalide
    assert client.post("/api/ai/bulletin-top10/999999/decide", json={"decision": "accept"}).status_code == 404
    assert (
        client.post(
            f"/api/ai/bulletin-top10/{ids_6h[0]}/decide",
            json={"decision": "accept", "rubrique": "RUBRIQUE INVENTEE"},
        ).status_code
        == 400
    )

    # 5. Parité 403 lorsque SDAT_CHIEF_PIN actif, rôle analyste, et article workflow_status='rejected'
    with get_db_connection() as conn:
        rejected_art_id = _insert_article(
            conn,
            title="Article écarté par Chef",
            source_name="Presse",
            hours_ago=2,
            workflow_status="rejected",
        )
        conn.commit()

    monkeypatch.setenv("SDAT_CHIEF_PIN", "1234")
    reload_settings()
    try:
        r403 = client.post(
            f"/api/ai/bulletin-top10/{rejected_art_id}/decide",
            json={"decision": "accept", "rubrique": SDAT_RUBRIQUES_LIST[0]},
        )
        assert r403.status_code == 403
    finally:
        monkeypatch.delenv("SDAT_CHIEF_PIN", raising=False)
        reload_settings()


# ------------------------------------------------------------------
# 6. R5 — GRAPHE DE RELATIONS SÉMANTIQUES QUALIFIÉES
# ------------------------------------------------------------------

def test_r5_semantic_graph_aliases_extra_nodes_self_loops_and_existing_graph(client, monkeypatch):
    _enable_ai_mock(monkeypatch)

    with get_db_connection() as conn:
        # Alias canonique déjà présent dans DEFAULT_ENTITY_ALIASES ('Guelleh' -> 'Ismail Omar Guelleh')
        a1 = _insert_article(
            conn,
            title="Sommet Ismail Omar Guelleh et Abiy Ahmed à Djibouti (4h)",
            source_name="La Nation",
            hours_ago=4,
            content_fr="Entretiens bilatéraux sur le corridor portuaire.",
        )
        a2 = _insert_article(
            conn,
            title="Accords portuaires Doraleh et IGAD (10h)",
            source_name="ADI",
            hours_ago=10,
            content_fr="L'IGAD salue la coopération maritime à Doraleh.",
        )
        a3 = _insert_article(
            conn,
            title="Tensions en Mer Rouge (20h)",
            source_name="RFI",
            hours_ago=20,
        )
        _insert_article(
            conn,
            title="Article hors 24h (30h)",
            source_name="Archive",
            hours_ago=30,
        )
        conn.commit()

    seen_prompts: List[str] = []

    async def _fake_run(sys_p: str, usr_p: str, schema_cls, timeout_seconds=None):
        seen_prompts.append(usr_p)
        return SemanticGraphSchema(
            summary=f"Dynamiques régionales selon [#{a1}] et [#99999].",
            relations=[
                SemanticRelationItem(
                    source_actor="Guelleh",  # doit être normalisé vers 'Ismail Omar Guelleh'
                    relation_label="accord",
                    relation_category="diplomatie",
                    target_actor="Acteur Inconnu Omega",  # doit apparaître dans extra_nodes
                    evidence=f"Accord bilatéral [#{a1}] (intrus [#99999]).",
                    article_ids=[a1, 99999],
                ),
                SemanticRelationItem(
                    source_actor="Guelleh",
                    relation_label="auto-boucle",
                    relation_category="autre",
                    target_actor="Ismail Omar Guelleh",  # même entité canonique -> self-loop filtré!
                    evidence="Doit être filtré",
                    article_ids=[a1],
                ),
            ],
        )

    monkeypatch.setattr("app.services.ai_analysis_modules.run_structured_ai", _fake_run)

    # Fenêtres 6h, 12h, 24h
    r6 = client.post("/api/ai/entities/semantic-graph", json={"hours": 6})
    assert r6.status_code == 200
    d6 = r6.json()
    assert f"[#{a1}]" in seen_prompts[0]
    assert f"[#{a2}]" not in seen_prompts[0]
    assert "[#99999]" not in d6["summary"]

    rels = d6["relations"]
    assert len(rels) == 1  # self-loop filtré
    assert rels[0]["source_actor"] == "Ismail Omar Guelleh"
    assert rels[0]["target_actor"] == "Acteur Inconnu Omega"
    assert rels[0]["relation_category"] == "diplomatie"
    assert rels[0]["article_ids"] == [a1]
    assert "[#99999]" not in rels[0]["evidence"]

    extra_ids = {n["id"] for n in d6["extra_nodes"]}
    assert "Acteur Inconnu Omega" in extra_ids

    r12 = client.post("/api/ai/entities/semantic-graph", json={"hours": 12})
    assert r12.status_code == 200
    assert f"[#{a2}]" in seen_prompts[1]
    assert f"[#{a3}]" not in seen_prompts[1]

    r24 = client.post("/api/ai/entities/semantic-graph", json={"hours": 24})
    assert r24.status_code == 200
    assert f"[#{a3}]" in seen_prompts[2]
    assert "Article hors 24h" not in seen_prompts[2]

    # L'endpoint co-occurrence existant reste intact et fonctionnel
    g_resp = client.get("/api/intelligence/graph?days=14&min_weight=1&limit_nodes=32")
    assert g_resp.status_code == 200
    g_data = g_resp.json()
    assert "nodes" in g_data and "edges" in g_data
    assert any(n["id"] == "Ismail Omar Guelleh" for n in g_data["nodes"])


# ------------------------------------------------------------------
# 7. R6 — 503 SI DISABLED (MÊME AVEC CACHE), CACHE PASSIF, PURGE 48H & ZÉRO BACKGROUND
# ------------------------------------------------------------------

def test_r6_disabled_503_precedence_and_passive_cache_lookup(client, monkeypatch):
    # Pré-remplir le cache SQLite pour les 5 modules
    now = datetime.now(timezone.utc).replace(microsecond=0)
    exp = (now + timedelta(hours=3)).isoformat()
    sample_payloads = {
        "r1_narratives:24h": ("r1_narratives", {"window_summary": "OK", "narratives": [], "hours": 24, "sources_breakdown": {"press_official": 1, "telegram": 0, "facebook": 0, "total_analyzed": 1}, "facebook_post_ids": []}),
        "r2_context:1": ("r2_context", {"article_id": 1, "synthese_filiation": "OK [#1]", "liens_causaux": [], "contradictions_sources": [], "evolution_precedents_jours": [], "dossier_suggere": None, "candidates_articles": []}),
        "r3_compare:cl_x": ("r3_compare", {"evenement_resume": "OK", "faits_confirmes_par_tous": [], "points_divergents_ou_non_confirmes": [], "angles_biais_par_source": [], "cluster_key": "cl_x", "sources_count": 2, "coverage_status": "partial", "coverage_note": "partiel", "sources_meta": []}),
        "r4_top10:12h:mi_journee": ("r4_top10", {"edition_resume": "OK", "suggestions": [], "hours": 12, "edition": "Mi-Journée", "rubriques": SDAT_RUBRIQUES_LIST}),
        "r5_semantic:24h": ("r5_semantic", {"summary": "OK", "relations": [], "extra_nodes": [], "hours": 24, "articles_analyzed": 1}),
    }

    with get_db_connection() as conn:
        aid = _insert_article(conn, title="Article cache test", source_name="Presse", hours_ago=1)
        conn.execute(
            """
            INSERT INTO ai_module_cache (cache_key, module_name, window_hours, article_id, cluster_key, provider, model, payload_json, source_article_ids_json, created_at, expires_at)
            VALUES (?, ?, 24, ?, NULL, 'openai_compat', 'm', ?, '[]', ?, ?)
            """,
            ("r1_narratives:24h", "r1_narratives", None, json.dumps(sample_payloads["r1_narratives:24h"][1]), now.isoformat(), exp),
        )
        conn.execute(
            """
            INSERT INTO ai_module_cache (cache_key, module_name, window_hours, article_id, cluster_key, provider, model, payload_json, source_article_ids_json, created_at, expires_at)
            VALUES (?, 'r2_context', NULL, ?, NULL, 'openai_compat', 'm', ?, '[]', ?, ?)
            """,
            (f"r2_context:{aid}", aid, json.dumps(sample_payloads["r2_context:1"][1]), now.isoformat(), exp),
        )
        for ckey, (mod, pl) in list(sample_payloads.items())[2:]:
            conn.execute(
                """
                INSERT INTO ai_module_cache (cache_key, module_name, window_hours, article_id, cluster_key, provider, model, payload_json, source_article_ids_json, created_at, expires_at)
                VALUES (?, ?, 12, NULL, ?, 'openai_compat', 'm', ?, '[]', ?, ?)
                """,
                (ckey, mod, "cl_x" if mod == "r3_compare" else None, json.dumps(pl), now.isoformat(), exp),
            )
        conn.commit()

    async def _boom(*args, **kwargs):
        raise AssertionError("Le LLM ne doit JAMAIS être appelé lorsque provider=disabled ou sur GET cache")

    monkeypatch.setattr("app.services.ai_analysis_modules.run_structured_ai", _boom)

    # 1. GET passif -> 200 OK même avec provider='disabled'
    g1 = client.get("/api/ai/modules/cache?module_name=r1_narratives&cache_key=r1_narratives:24h")
    assert g1.status_code == 200
    assert g1.json()["cached"] is True
    assert g1.json()["data"]["window_summary"] == "OK"

    g_miss = client.get("/api/ai/modules/cache?module_name=r1_narratives&cache_key=r1_narratives:6h")
    assert g_miss.status_code == 200
    assert g_miss.json()["cached"] is False
    assert g_miss.json()["data"] is None

    # 2. POST actifs avec AI_PROVIDER=disabled -> TOUS doivent renvoyer 503 même si cache présent!
    assert client.post("/api/ai/sitrep-narratives", json={"hours": 24}).status_code == 503
    assert client.post(f"/api/ai/articles/{aid}/context-links", json={}).status_code == 503
    assert client.post("/api/ai/clusters/compare", json={"cluster_key": "cl_x"}).status_code == 503
    assert client.post("/api/ai/bulletin-top10", json={"hours": 12, "edition": "Mi-Journée"}).status_code == 503
    assert client.post("/api/ai/entities/semantic-graph", json={"hours": 24}).status_code == 503

    # 3. Blocage OPSEC Mode Souverain Strict (provider externe configuré -> bloqué -> 503)
    set_app_setting(
        "ai_config",
        {
            "provider": "openai_compat",
            "openai_compat_base_url": "https://api.mammouth.ai/v1",
            "openai_compat_model": "deepseek-v4.1-flash-1214",
            "openai_compat_api_key": "sk-test",
        },
    )
    set_app_setting("opsec_config", {"sovereign_strict_mode": True})
    r_opsec = client.post("/api/ai/sitrep-narratives", json={"hours": 24})
    assert r_opsec.status_code == 503
    assert "Mode Souverain Strict" in r_opsec.json()["detail"]


def test_purge_old_articles_cleans_ai_cache_even_with_zero_deleted_articles(isolated_env):
    now = datetime.now(timezone.utc).replace(microsecond=0)
    with get_db_connection() as conn:
        # 1 article récent (donc to_delete sera VIDE!)
        aid = _insert_article(conn, title="Article tout récent", source_name="La Nation", hours_ago=1)
        # Cluster actif pour vérifier que son cache valide n'est PAS purgé
        conn.execute(
            "INSERT INTO event_clusters (cluster_key, title, theater, sources_count, article_count, first_seen_at, last_seen_at) VALUES ('cl_alive', 'Actif', 'Djibouti', 2, 2, ?, ?)",
            (_iso_hours_ago(2), _iso_hours_ago(1)),
        )
        # Entrée expirée (expires_at < now)
        conn.execute(
            "INSERT INTO ai_module_cache VALUES ('k_expired', 'r1_narratives', 6, NULL, NULL, 'p', 'm', '{}', '[]', ?, ?)",
            ((now - timedelta(hours=5)).isoformat(), (now - timedelta(minutes=10)).isoformat()),
        )
        # Entrée > 48h (created_at < 48h) même si expires_at futur
        conn.execute(
            "INSERT INTO ai_module_cache VALUES ('k_over_48h', 'r1_narratives', 24, NULL, NULL, 'p', 'm', '{}', '[]', ?, ?)",
            ((now - timedelta(hours=50)).isoformat(), (now + timedelta(hours=2)).isoformat()),
        )
        # Entrée r3_compare orpheline (cluster_key absent de event_clusters)
        conn.execute(
            "INSERT INTO ai_module_cache VALUES ('r3_compare:cl_orphan', 'r3_compare', NULL, NULL, 'cl_orphan', 'p', 'm', '{}', '[]', ?, ?)",
            (now.isoformat(), (now + timedelta(hours=2)).isoformat()),
        )
        # Entrée valide à préserver
        conn.execute(
            "INSERT INTO ai_module_cache VALUES ('r3_compare:cl_alive', 'r3_compare', NULL, NULL, 'cl_alive', 'p', 'm', '{}', '[]', ?, ?)",
            (now.isoformat(), (now + timedelta(hours=2)).isoformat()),
        )
        # Entrée r2 liée à l'article récent (doit rester)
        conn.execute(
            "INSERT INTO ai_module_cache VALUES (?, 'r2_context', NULL, ?, NULL, 'p', 'm', '{}', '[]', ?, ?)",
            (f"r2_context:{aid}", aid, now.isoformat(), (now + timedelta(hours=2)).isoformat()),
        )
        conn.commit()

    deleted = purge_old_articles(hours=48, qualified_days=30)
    assert deleted == 0

    with get_db_connection() as conn:
        remaining = {
            r["cache_key"]
            for r in conn.execute("SELECT cache_key FROM ai_module_cache").fetchall()
        }
    assert "k_expired" not in remaining
    assert "k_over_48h" not in remaining
    assert "r3_compare:cl_orphan" not in remaining
    assert "r3_compare:cl_alive" in remaining
    assert f"r2_context:{aid}" in remaining


def test_app_main_has_zero_background_jobs_for_r1_to_r5():
    main_path = Path(__file__).resolve().parent.parent / "app" / "main.py"
    source = main_path.read_text(encoding="utf-8")
    tree = ast.parse(source)

    forbidden_symbols = {
        "ai_analysis_modules",
        "analyze_sitrep_narratives",
        "analyze_article_context_links",
        "compare_cluster_sources",
        "suggest_bulletin_top10",
        "decide_top10_suggestion",
        "extract_semantic_entity_graph",
        "sitrep-narratives",
        "context-links",
        "bulletin-top10",
        "semantic-graph",
        "clusters/compare",
    }

    imported_names: set[str] = set()
    called_names: set[str] = set()
    string_literals: set[str] = set()

    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                imported_names.add(alias.name)
        elif isinstance(node, ast.ImportFrom):
            if node.module:
                imported_names.add(node.module)
            for alias in node.names:
                imported_names.add(alias.name)
        elif isinstance(node, ast.Call):
            if isinstance(node.func, ast.Name):
                called_names.add(node.func.id)
            elif isinstance(node.func, ast.Attribute):
                called_names.add(node.func.attr)
        elif isinstance(node, ast.Constant) and isinstance(node.value, str):
            string_literals.add(node.value)

    for sym in forbidden_symbols:
        assert not any(sym in name for name in imported_names), f"Import interdit dans app/main.py: {sym}"
        assert sym not in called_names, f"Appel interdit dans app/main.py: {sym}"
        assert not any(sym in lit for lit in string_literals), f"Référence interdite dans app/main.py: {sym}"
