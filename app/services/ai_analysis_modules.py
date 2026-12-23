"""
Services Métier pour les 5 Modules d'Analyse IA à la Demande (OpenVeille V9.5) :
- R1 : Détecteur de Narratifs & Liens de Propagande (`SITREP → Narratifs`)
- R2 : Mise en Lien & Filiation d'une Dépêche (`Desk → Liens & Contexte IA`)
- R3 : Synthèse Comparée Multi-Sources par Cluster (`Desk` & `SITREP`)
- R4 : Pré-sélection Intelligente « Top 10 Revue » (`Revue SDAT`)
- R5 : Graphe de Relations Sémantiques Qualifiées (`Cibles → Graphe`)

Invariants :
- Déclenchement strictement à la demande (zéro tâche automatique en arrière-plan).
- Garde-fou fournisseur IA actif vérifié AVANT tout retour de cache sur les routes actives (`POST`).
- Lecture passive sans appel LLM (`get_cached_module_result`).
- Cache SQLite borné par `min(4h, RETENTION_RAW_HOURS)` et nettoyé par `purge_old_articles()`.
- Nettoyage strict des citations `[#ID]` hallucinées pour prévenir tout lien Desk cassé.
"""

from __future__ import annotations

import hashlib
import inspect
import json
import logging
import re
import unicodedata
from collections import Counter
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Literal, Optional, Set

from pydantic import BaseModel

from app.bulletin_engine import auto_classify_rubrique
from app.core.config import get_settings
from app.database import (
    get_db_connection,
    record_audit_event,
    utc_now_iso,
    utc_offset_iso,
)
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
)
from app.services import ai_engine
from app.services.ai_engine import (
    SDAT_RUBRIQUES_LIST,
    get_effective_ai_config,
    run_structured_ai,
)
from app.services.clustering import extract_entity_names, extract_semantic_tokens
from app.services.graph_propaganda import build_entity_relationship_graph

logger = logging.getLogger("openveille.ai_modules")

MODULE_NAMES = {"r1_narratives", "r2_context", "r3_compare", "r4_top10", "r5_semantic"}
VALID_HOURS = {6, 12, 24}
CACHE_TTL_HOURS = 4
DEFAULT_AI_TIMEOUT_SECONDS = 110.0

_ORIG_RUN_STRUCTURED_AI = run_structured_ai
_ORIG_GET_EFFECTIVE_AI_CONFIG = get_effective_ai_config
_CITATION_RE = re.compile(r"\[#(\d+)\]")


# -------------------------------------------------------------
# OUTILS PARTAGÉS : CLÉS CACHE, GARDE FOURNISSEUR, VALIDATION [#ID]
# -------------------------------------------------------------

def normalize_edition_key(edition: str) -> str:
    """Normalise un libellé d'édition pour former une clé cache déterministe."""
    norm = unicodedata.normalize("NFKD", (edition or "Mi-Journée").strip())
    ascii_txt = norm.encode("ascii", "ignore").decode("ascii").lower()
    slug = re.sub(r"[^a-z0-9]+", "_", ascii_txt).strip("_")
    return slug or "mi_journee"


def build_r1_cache_key(hours: int) -> str:
    return f"r1_narratives:{hours}h"


def build_r2_cache_key(article_id: int) -> str:
    return f"r2_context:{article_id}"


def build_r3_cache_key(resolved_cluster_key: str) -> str:
    return f"r3_compare:{resolved_cluster_key.strip()}"


def build_r4_cache_key(hours: int, edition: str = "Mi-Journée") -> str:
    return f"r4_top10:{hours}h:{normalize_edition_key(edition)}"


def build_r5_cache_key(hours: int) -> str:
    return f"r5_semantic:{hours}h"


def _validate_hours(hours: int) -> int:
    if hours not in VALID_HOURS:
        raise ValueError(f"Fenêtre temporelle invalide : {hours}h (valeurs autorisées : 6, 12, 24).")
    return hours


def _resolve_ai_config() -> Dict[str, Any]:
    fn = (
        get_effective_ai_config
        if get_effective_ai_config is not _ORIG_GET_EFFECTIVE_AI_CONFIG
        else ai_engine.get_effective_ai_config
    )
    return fn(mask_secrets=False)


def _require_active_ai_config() -> Dict[str, Any]:
    """Vérifie AVANT tout retour de cache qu'un fournisseur IA est actif et autorisé OPSEC."""
    cfg = _resolve_ai_config()
    if cfg.get("provider") == "disabled":
        if cfg.get("blocked_by_sovereign_mode"):
            raise RuntimeError(
                "API IA externe bloquée par le Mode Souverain Strict (Cyber → OPSEC). Utilisez Ollama local ou désactivez ce verrou."
            )
        raise RuntimeError(
            "Le moteur IA est actuellement désactivé. Activez Ollama (local) ou une API dans l'onglet Moteur IA."
        )
    return cfg


def _active_model_name(cfg: Dict[str, Any]) -> str:
    provider = cfg.get("provider") or ""
    if provider == "ollama":
        return str(cfg.get("ollama_model") or "")
    if provider == "gemini":
        return str(cfg.get("gemini_model") or "")
    if provider == "openai_compat":
        return str(cfg.get("openai_compat_model") or "")
    return ""


async def _invoke_structured_ai(
    system_prompt: str,
    user_prompt: str,
    schema_cls: type[BaseModel],
    timeout_seconds: Optional[float] = DEFAULT_AI_TIMEOUT_SECONDS,
) -> BaseModel:
    """Appelle `run_structured_ai` en restant compatible avec les mocks 3-arguments des tests."""
    fn = (
        run_structured_ai
        if run_structured_ai is not _ORIG_RUN_STRUCTURED_AI
        else ai_engine.run_structured_ai
    )
    if timeout_seconds is not None:
        try:
            sig = inspect.signature(fn)
            has_kw = "timeout_seconds" in sig.parameters or any(
                p.kind == inspect.Parameter.VAR_KEYWORD for p in sig.parameters.values()
            )
        except Exception:
            has_kw = False
        if has_kw:
            return await fn(system_prompt, user_prompt, schema_cls, timeout_seconds=timeout_seconds)
    return await fn(system_prompt, user_prompt, schema_cls)


def get_cached_module_result(module_name: str, cache_key: str) -> Dict[str, Any]:
    """
    Lecture passive du cache SQLite sans JAMAIS déclencher d'appel LLM ni de 503.
    Vérifie simultanément `expires_at > now_utc` et `created_at >= raw_cutoff_48h`.
    """
    if module_name not in MODULE_NAMES or not (cache_key or "").strip():
        return {"cached": False, "cache_key": cache_key, "cached_at": None, "data": None}

    settings = get_settings()
    now_iso = utc_now_iso()
    raw_cutoff = utc_offset_iso(hours=settings.retention_raw_hours)

    with get_db_connection() as conn:
        row = conn.execute(
            """
            SELECT payload_json, created_at, expires_at
            FROM ai_module_cache
            WHERE cache_key = ?
              AND module_name = ?
              AND expires_at > ?
              AND created_at >= ?
            """,
            (cache_key, module_name, now_iso, raw_cutoff),
        ).fetchone()

    if not row:
        return {"cached": False, "cache_key": cache_key, "cached_at": None, "data": None}

    try:
        payload = json.loads(row["payload_json"] or "{}")
        if not isinstance(payload, dict):
            return {"cached": False, "cache_key": cache_key, "cached_at": None, "data": None}
    except Exception:
        return {"cached": False, "cache_key": cache_key, "cached_at": None, "data": None}

    enriched = {
        **payload,
        "cache_key": cache_key,
        "cached": True,
        "cached_at": row["created_at"],
    }
    return {
        "cached": True,
        "cache_key": cache_key,
        "cached_at": row["created_at"],
        "data": enriched,
    }


def _save_module_cache(
    *,
    cache_key: str,
    module_name: str,
    window_hours: Optional[int],
    article_id: Optional[int],
    cluster_key: Optional[str],
    cfg: Dict[str, Any],
    payload: Dict[str, Any],
    source_article_ids: List[int],
) -> str:
    settings = get_settings()
    retention_hours = max(1, int(settings.retention_raw_hours))
    ttl_hours = min(CACHE_TTL_HOURS, retention_hours)

    now_dt = datetime.now(timezone.utc).replace(microsecond=0)
    created_at = now_dt.isoformat()
    max_dt = now_dt + timedelta(hours=retention_hours)
    expires_dt = min(now_dt + timedelta(hours=ttl_hours), max_dt)
    expires_at = expires_dt.isoformat()

    provider = str(cfg.get("provider") or "")
    model = _active_model_name(cfg)
    clean_ids = sorted({int(i) for i in source_article_ids if isinstance(i, int)})

    with get_db_connection() as conn:
        conn.execute(
            """
            INSERT INTO ai_module_cache (
                cache_key, module_name, window_hours, article_id, cluster_key,
                provider, model, payload_json, source_article_ids_json,
                created_at, expires_at
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(cache_key) DO UPDATE SET
                module_name = excluded.module_name,
                window_hours = excluded.window_hours,
                article_id = excluded.article_id,
                cluster_key = excluded.cluster_key,
                provider = excluded.provider,
                model = excluded.model,
                payload_json = excluded.payload_json,
                source_article_ids_json = excluded.source_article_ids_json,
                created_at = excluded.created_at,
                expires_at = excluded.expires_at
            """,
            (
                cache_key,
                module_name,
                window_hours,
                article_id,
                cluster_key,
                provider,
                model,
                json.dumps(payload, ensure_ascii=False),
                json.dumps(clean_ids),
                created_at,
                expires_at,
            ),
        )
        conn.commit()
    return created_at


def _scrub_citations_text(text: str, valid_ids: Set[int]) -> str:
    """Remplace tout jeton `[#N]` absent de `valid_ids` par `[réf. N hors-fenêtre]`."""
    if not text:
        return ""

    def _repl(match: re.Match[str]) -> str:
        num = int(match.group(1))
        if num in valid_ids:
            return f"[#{num}]"
        return f"[réf. {num} hors-fenêtre]"

    return _CITATION_RE.sub(_repl, text)


def _filter_valid_ids(ids: List[int], valid_ids: Set[int]) -> List[int]:
    out: List[int] = []
    seen: Set[int] = set()
    for raw in ids or []:
        try:
            val = int(raw)
        except (TypeError, ValueError):
            continue
        if val in valid_ids and val not in seen:
            seen.add(val)
            out.append(val)
    return out


def _parse_ts(iso_str: Optional[str]) -> float:
    try:
        return datetime.fromisoformat((iso_str or "").replace("Z", "+00:00")).timestamp()
    except Exception:
        return 0.0


def _extract_geo_names(geo_json: str) -> Set[str]:
    if not geo_json:
        return set()
    try:
        items = json.loads(geo_json)
        if not isinstance(items, list):
            return set()
        out: Set[str] = set()
        for g in items:
            if isinstance(g, dict):
                name = str(g.get("name") or g.get("label") or "").strip()
                if name:
                    out.add(name.casefold())
            elif isinstance(g, str) and g.strip():
                out.add(g.strip().casefold())
        return out
    except Exception:
        return set()


def _compact_excerpt(text: str, max_len: int) -> str:
    clean = re.sub(r"\s+", " ", (text or "")).strip()
    if len(clean) <= max_len:
        return clean
    return clean[: max_len - 1].rstrip() + "…"


# -------------------------------------------------------------
# R1 — DÉTECTEUR DE NARRATIFS & LIENS DE PROPAGANDE (SITREP)
# -------------------------------------------------------------

async def analyze_sitrep_narratives(
    hours: int = 24,
    force_refresh: bool = False,
) -> Dict[str, Any]:
    """
    Analyse en 1 seul appel IA les dépêches presse/officielles, canaux Telegram et pages Facebook
    suivies sur une fenêtre de 6h, 12h ou 24h pour regrouper les narratifs dominants.
    """
    _validate_hours(hours)
    cfg = _require_active_ai_config()
    cache_key = build_r1_cache_key(hours)

    if not force_refresh:
        cached = get_cached_module_result("r1_narratives", cache_key)
        if cached["cached"] and cached["data"] is not None:
            return cached["data"]

    cutoff = utc_offset_iso(hours=hours)

    with get_db_connection() as conn:
        art_rows = conn.execute(
            """
            SELECT a.id, a.guid_hash, a.title, a.title_fr, a.summary, a.content_clean, a.content_fr,
                   a.source_name, a.published_at, a.engine, a.ai_cluster_id, a.keyword_term,
                   COALESCE(s.source_type, '') AS source_type,
                   COALESCE(s.reliability_grade, '') AS source_grade,
                   EXISTS(
                       SELECT 1 FROM article_tags at
                       JOIN tags t ON t.id = at.tag_id
                       WHERE at.article_id = a.id
                         AND lower(t.name) IN ('prioritaire', 'sécurité & défense', 'sécurité maritime', 'alerte')
                   ) AS is_priority
            FROM articles a
            LEFT JOIN sources s ON s.id = a.source_id
            WHERE a.published_at >= ?
            ORDER BY a.published_at DESC
            LIMIT 400
            """,
            (cutoff,),
        ).fetchall()

        fb_rows = conn.execute(
            """
            SELECT fp.id AS fb_post_id, fp.post_uid, fp.author_name, fp.text_content, fp.published_at,
                   fp.reactions_count, fp.shares_count,
                   wp.display_name AS page_display_name, wp.page_handle
            FROM facebook_page_posts fp
            JOIN facebook_watched_pages wp ON wp.id = fp.page_id
            WHERE wp.is_active = 1
              AND fp.is_deleted = 0
              AND fp.published_at >= ?
            ORDER BY fp.published_at DESC
            LIMIT 100
            """,
            (cutoff,),
        ).fetchall()

        # Déduplication exacte contre articles.guid_hash via sha256("fb_post:{post_uid}")
        existing_fb_hashes: Set[str] = set()
        fb_hash_map: Dict[int, str] = {}
        for fr in fb_rows:
            puid = str(fr["post_uid"] or "")
            gh = hashlib.sha256(f"fb_post:{puid}".encode("utf-8")).hexdigest()
            fb_hash_map[int(fr["fb_post_id"])] = gh
        all_fb_hashes = list(set(fb_hash_map.values()))
        for i in range(0, len(all_fb_hashes), 500):
            batch = all_fb_hashes[i : i + 500]
            ph = ",".join("?" for _ in batch)
            matched = conn.execute(
                f"SELECT guid_hash FROM articles WHERE guid_hash IN ({ph})",
                batch,
            ).fetchall()
            existing_fb_hashes.update(str(m["guid_hash"]) for m in matched)

    press_bucket: List[Dict[str, Any]] = []
    tg_bucket: List[Dict[str, Any]] = []
    fb_bucket: List[Dict[str, Any]] = []

    for r in art_rows:
        engine = (r["engine"] or "google").strip().lower()
        source_type = (r["source_type"] or "").strip().lower()
        title = (r["title_fr"] or r["title"] or "").strip()
        excerpt = _compact_excerpt(r["content_fr"] or r["content_clean"] or r["summary"] or "", 160)
        item = {
            "is_unsynced_fb": False,
            "id": int(r["id"]),
            "fb_post_id": None,
            "ref_token": f"[#{int(r['id'])}]",
            "published_at": r["published_at"] or "",
            "source_name": (r["source_name"] or "Presse").strip(),
            "engine": engine,
            "title": title,
            "excerpt": excerpt,
            "is_priority": bool(r["is_priority"]),
            "has_cluster": bool(r["ai_cluster_id"]),
            "is_official": source_type == "officiel" or engine == "monitor",
            "engagement": 0,
        }
        if engine == "telegram" or source_type == "osint_terrain":
            item["bucket"] = "telegram"
            item["canal_type"] = "militant_osint"
            tg_bucket.append(item)
        elif engine == "facebook":
            item["bucket"] = "facebook"
            item["canal_type"] = "militant_osint"
            fb_bucket.append(item)
        else:
            item["bucket"] = "press_official"
            item["canal_type"] = "officiel" if item["is_official"] else "presse"
            press_bucket.append(item)

    for fr in fb_rows:
        fb_id = int(fr["fb_post_id"])
        if fb_hash_map.get(fb_id) in existing_fb_hashes:
            continue
        txt = (fr["text_content"] or "").strip()
        first_line = txt.splitlines()[0][:120] if txt else (fr["page_display_name"] or fr["page_handle"] or "Facebook")
        source_label = (fr["page_display_name"] or fr["author_name"] or fr["page_handle"] or "Page Facebook").strip()
        fb_bucket.append({
            "is_unsynced_fb": True,
            "id": None,
            "fb_post_id": fb_id,
            "ref_token": f"[FB#{fb_id}]",
            "published_at": fr["published_at"] or "",
            "source_name": source_label,
            "engine": "facebook",
            "title": first_line,
            "excerpt": _compact_excerpt(txt, 160),
            "is_priority": False,
            "has_cluster": False,
            "is_official": False,
            "engagement": int(fr["reactions_count"] or 0) + int(fr["shares_count"] or 0),
            "bucket": "facebook",
            "canal_type": "militant_osint",
        })

    # Sélection stratifiée jusqu'à 60 items max (20 presse/officiels, 20 Telegram, 20 Facebook)
    press_sorted = sorted(
        press_bucket,
        key=lambda x: (not x["is_priority"], not x["has_cluster"], not x["is_official"], -_parse_ts(x["published_at"])),
    )
    tg_sorted = sorted(
        tg_bucket,
        key=lambda x: (not x["is_priority"], not x["has_cluster"], -_parse_ts(x["published_at"])),
    )
    fb_sorted = sorted(
        fb_bucket,
        key=lambda x: (x["is_unsynced_fb"], -x["engagement"], -_parse_ts(x["published_at"])),
    )

    selected: List[Dict[str, Any]] = []
    selected.extend(press_sorted[:20])
    selected.extend(tg_sorted[:20])
    selected.extend(fb_sorted[:20])

    # Compléter jusqu'à 60 si un canal est peu peuplé
    if len(selected) < 60:
        leftovers = press_sorted[20:] + tg_sorted[20:] + fb_sorted[20:]
        leftovers.sort(key=lambda x: -_parse_ts(x["published_at"]))
        selected.extend(leftovers[: 60 - len(selected)])

    if not selected:
        raise ValueError("Aucune dépêche, publication Telegram ou Facebook sur cette fenêtre.")

    # Tri chronologique ascendant pour reconstruire source_initiale -> relais -> derive_angle
    selected.sort(key=lambda x: (_parse_ts(x["published_at"]), x["ref_token"]))

    valid_article_ids: Set[int] = {int(it["id"]) for it in selected if not it["is_unsynced_fb"] and it["id"] is not None}
    article_source_by_id: Dict[int, str] = {
        int(it["id"]): it["source_name"].casefold()
        for it in selected
        if not it["is_unsynced_fb"] and it["id"] is not None
    }
    unsynced_fb_by_id: Dict[int, str] = {
        int(it["fb_post_id"]): it["source_name"].casefold()
        for it in selected
        if it["is_unsynced_fb"] and it["fb_post_id"] is not None
    }
    facebook_post_ids = sorted(unsynced_fb_by_id.keys())

    # Construction du prompt borné (~13 500 car. max)
    lines: List[str] = []
    total_chars = 0
    for it in selected:
        line = (
            f"{it['ref_token']} [{it['published_at']}] [{it['canal_type']}:{it['engine']}] "
            f"{it['source_name']} | {it['title'][:110]} | {it['excerpt']}"
        )
        if total_chars + len(line) + 1 > 13500 and lines:
            break
        lines.append(line)
        total_chars += len(line) + 1

    system_prompt = (
        "Tu es analyste senior en guerre informationnelle et OSINT à la SDAT (Police Nationale de Djibouti). "
        "Analyse l'ensemble des dépêches presse/officielles, canaux Telegram et pages Facebook de la fenêtre "
        "pour identifier les narratifs dominants, les éléments de langage répétés, les acteurs amplificateurs, "
        "la chronologie de reprise (source_initiale -> relais -> derive_angle) et les contradictions factuelles "
        "entre médias officiels et canaux militants. "
        "RÈGLE DE SOURÇAGE STRICTE : cite uniquement les identifiants [#ID] fournis pour les dépêches Desk "
        "(n'invente jamais d'ID et ne mets jamais un identifiant [FB#...] dans les listes numériques article_ids)."
    )
    user_prompt = (
        f"Fenêtre d'analyse : dernières {hours}h\n"
        f"Volume sélectionné : {len(lines)} éléments (triés chronologiquement)\n\n"
        + "\n".join(lines)
    )

    raw_res: NarrativesAnalysisSchema = await _invoke_structured_ai(
        system_prompt, user_prompt, NarrativesAnalysisSchema
    )  # type: ignore[assignment]

    clean_narratives: List[Dict[str, Any]] = []
    for nar in (raw_res.narratives or [])[:6]:
        clean_steps: List[Dict[str, Any]] = []
        for st in nar.chronologie_reprise or []:
            aid = st.article_id
            if aid is not None:
                try:
                    aid_int = int(aid)
                except (TypeError, ValueError):
                    aid_int = None
                if aid_int not in valid_article_ids:
                    aid_int = None
                elif aid_int in unsynced_fb_by_id:
                    fb_name = unsynced_fb_by_id[aid_int]
                    src_cf = (st.source or "").strip().casefold()
                    art_src_cf = article_source_by_id.get(aid_int, "")
                    if "[FB#" in (st.angle_observe or ""):
                        aid_int = None
                    elif (
                        st.canal_type == "militant_osint"
                        and src_cf
                        and fb_name
                        and src_cf != art_src_cf
                        and (
                            src_cf == fb_name
                            or (len(src_cf) >= 4 and (fb_name in src_cf or src_cf in fb_name))
                        )
                    ):
                        aid_int = None
            else:
                aid_int = None

            step_obj = NarrativeStepItem(
                horodatage=st.horodatage,
                source=st.source,
                canal_type=st.canal_type,
                etape=st.etape,
                angle_observe=_scrub_citations_text(st.angle_observe, valid_article_ids),
                article_id=aid_int,
            )
            clean_steps.append(step_obj.model_dump())

        clean_contras: List[Dict[str, Any]] = []
        for ct in nar.contradictions_factuelles or []:
            c_obj = NarrativeContradictionItem(
                sujet=_scrub_citations_text(ct.sujet, valid_article_ids),
                version_medias_officiels=_scrub_citations_text(ct.version_medias_officiels, valid_article_ids),
                version_canaux_militants=_scrub_citations_text(ct.version_canaux_militants, valid_article_ids),
                article_ids=_filter_valid_ids(ct.article_ids, valid_article_ids),
            )
            clean_contras.append(c_obj.model_dump())

        nar_obj = NarrativeItem(
            narrative_title=_scrub_citations_text(nar.narrative_title, valid_article_ids),
            these_poussee=_scrub_citations_text(nar.these_poussee, valid_article_ids),
            elements_de_langage=[
                _scrub_citations_text(el, valid_article_ids)
                for el in (nar.elements_de_langage or [])
                if (el or "").strip()
            ],
            acteurs_amplificateurs=[a.strip() for a in (nar.acteurs_amplificateurs or []) if (a or "").strip()],
            chronologie_reprise=[NarrativeStepItem(**s) for s in clean_steps],
            contradictions_factuelles=[NarrativeContradictionItem(**c) for c in clean_contras],
            article_ids=_filter_valid_ids(nar.article_ids, valid_article_ids),
        )
        clean_narratives.append(nar_obj.model_dump())

    counts_by_bucket = Counter(it["bucket"] for it in selected)
    payload = {
        "window_summary": _scrub_citations_text(raw_res.window_summary, valid_article_ids),
        "narratives": clean_narratives,
        "facebook_post_ids": facebook_post_ids,
        "hours": hours,
        "sources_breakdown": {
            "press_official": int(counts_by_bucket.get("press_official", 0)),
            "telegram": int(counts_by_bucket.get("telegram", 0)),
            "facebook": int(counts_by_bucket.get("facebook", 0)),
            "total_analyzed": len(selected),
        },
    }

    created_at = _save_module_cache(
        cache_key=cache_key,
        module_name="r1_narratives",
        window_hours=hours,
        article_id=None,
        cluster_key=None,
        cfg=cfg,
        payload=payload,
        source_article_ids=sorted(valid_article_ids),
    )

    return {
        **payload,
        "cache_key": cache_key,
        "cached": False,
        "cached_at": created_at,
    }


# -------------------------------------------------------------
# R2 — MISE EN LIEN & FILIATION D'UNE DÉPÊCHE (DESK)
# -------------------------------------------------------------

async def analyze_article_context_links(
    article_id: int,
    force_refresh: bool = False,
) -> Dict[str, Any]:
    """
    Croise la dépêche cible avec les 8 à 10 dépêches les plus proches en base
    (entités, lieux, cluster, tokens sémantiques, ancienneté longitudinale) et les
    Dossiers d'enquête ouverts, en 1 seul appel IA avec sourçage strict `[#ID]`.
    """
    cfg = _require_active_ai_config()

    with get_db_connection() as conn:
        target = conn.execute(
            """
            SELECT id, title, title_fr, summary, content_clean, content_fr,
                   source_name, published_at, keyword_term, ai_cluster_id,
                   detected_entities_json, geo_mentions_json
            FROM articles
            WHERE id = ?
            """,
            (article_id,),
        ).fetchone()
        if not target:
            raise LookupError(f"Article #{article_id} introuvable.")

        cache_key = build_r2_cache_key(article_id)
        if not force_refresh:
            cached = get_cached_module_result("r2_context", cache_key)
            if cached["cached"] and cached["data"] is not None:
                return cached["data"]

        cutoff_14d = utc_offset_iso(days=14)
        cand_rows = conn.execute(
            """
            SELECT id, title, title_fr, summary, content_clean, content_fr,
                   source_name, published_at, keyword_term, ai_cluster_id,
                   detected_entities_json, geo_mentions_json
            FROM articles
            WHERE id != ?
              AND published_at >= ?
            ORDER BY published_at DESC
            LIMIT 400
            """,
            (article_id, cutoff_14d),
        ).fetchall()

        open_cases = conn.execute(
            """
            SELECT id, code_ref, title, theater, priority, status, summary
            FROM case_files
            WHERE status IN ('open', 'monitoring')
            ORDER BY updated_at DESC
            LIMIT 25
            """
        ).fetchall()

    target_title = (target["title_fr"] or target["title"] or "").strip()
    target_text = (target["content_fr"] or target["content_clean"] or target["summary"] or "").strip()
    ent_a = extract_entity_names(target["detected_entities_json"] or "")
    geo_a = _extract_geo_names(target["geo_mentions_json"] or "")
    tok_a = extract_semantic_tokens(f"{target_title} {(target['summary'] or '')[:240]}")
    cluster_a = (target["ai_cluster_id"] or "").strip()
    ts_a = _parse_ts(target["published_at"])

    scored_candidates: List[Dict[str, Any]] = []
    for cr in cand_rows:
        c_title = (cr["title_fr"] or cr["title"] or "").strip()
        ent_c = extract_entity_names(cr["detected_entities_json"] or "")
        geo_c = _extract_geo_names(cr["geo_mentions_json"] or "")
        tok_c = extract_semantic_tokens(f"{c_title} {(cr['summary'] or '')[:240]}")
        same_cluster = bool(cluster_a and (cr["ai_cluster_id"] or "").strip() == cluster_a)

        base_score = (
            4.0 * len(ent_a.intersection(ent_c))
            + 3.0 * len(geo_a.intersection(geo_c))
            + (3.5 if same_cluster else 0.0)
            + 1.5 * len(tok_a.intersection(tok_c))
        )
        ts_c = _parse_ts(cr["published_at"])
        longitudinal_bonus = 1.5 if (base_score > 0 and (ts_a - ts_c) >= 12 * 3600) else 0.0
        total_score = round(base_score + longitudinal_bonus, 2)

        scored_candidates.append({
            "id": int(cr["id"]),
            "title": c_title,
            "source_name": (cr["source_name"] or "Presse").strip(),
            "published_at": cr["published_at"] or "",
            "keyword_term": cr["keyword_term"] or "",
            "ai_cluster_id": cr["ai_cluster_id"] or "",
            "entities": sorted(ent_c),
            "geos": sorted(geo_c),
            "excerpt": _compact_excerpt(cr["content_fr"] or cr["content_clean"] or cr["summary"] or "", 320),
            "score": total_score,
            "_ts": ts_c,
        })

    scored_candidates.sort(key=lambda x: (-x["score"], -x["_ts"]))
    selected_cands = scored_candidates[:10]
    valid_ids: Set[int] = {article_id} | {c["id"] for c in selected_cands}

    # Préparation du prompt borné
    target_block = (
        f"DÉPÊCHE CIBLE [#{article_id}]\n"
        f"Date : {target['published_at']} | Source : {target['source_name']} | Théâtre : {target['keyword_term'] or 'Général'}\n"
        f"Entités : {', '.join(sorted(ent_a)) or 'Aucune'} | Lieux : {', '.join(sorted(geo_a)) or 'Aucun'}\n"
        f"Titre : {target_title}\n"
        f"Texte : {_compact_excerpt(target_text, 1200)}"
    )

    cand_lines = [
        (
            f"[#{c['id']}] ({c['published_at']}, {c['source_name']}, score={c['score']}) "
            f"{c['title']} | Entités: [{', '.join(c['entities'][:6])}] | Lieux: [{', '.join(c['geos'][:5])}] | {c['excerpt']}"
        )
        for c in selected_cands
    ]

    case_lines = [
        f"- case_id={int(cf['id'])} | {cf['code_ref']} | {cf['title']} | Théâtre: {cf['theater']} | Résumé: {_compact_excerpt(cf['summary'] or '', 200)}"
        for cf in open_cases
    ]

    system_prompt = (
        "Tu es officier analyste de renseignement à la SDAT (Djibouti). "
        "Croise la dépêche cible avec les dépêches proches fournies et les Dossiers d'enquête ouverts "
        "pour établir : liens causaux, contradictions entre sources, évolution par rapport aux jours précédents, "
        "et suggestion éventuelle d'un Dossier ouvert pertinent. "
        "CONTRAINTE ABSOLUE : chaque élément dans synthese_filiation, liens_causaux, contradictions_sources "
        "et evolution_precedents_jours DOIT citer explicitement ses sources sous la forme [#ID] en utilisant "
        "UNIQUEMENT les IDs numériques fournis."
    )
    user_prompt = (
        f"{target_block}\n\n"
        f"DÉPÊCHES PROCHES EN BASE ({len(cand_lines)}) :\n"
        + ("\n".join(cand_lines) if cand_lines else "Aucune autre dépêche récente disponible.")
        + "\n\nDOSSIERS D'ENQUÊTE OUVERTS :\n"
        + ("\n".join(case_lines) if case_lines else "Aucun dossier ouvert.")
    )

    raw_res: ArticleContextLinksSchema = await _invoke_structured_ai(
        system_prompt, user_prompt, ArticleContextLinksSchema
    )  # type: ignore[assignment]

    def _clean_context_items(items: List[ContextLinkItem]) -> List[Dict[str, Any]]:
        out: List[Dict[str, Any]] = []
        for it in items or []:
            clean_titre = _scrub_citations_text(it.titre, valid_ids)
            clean_detail = _scrub_citations_text(it.detail, valid_ids)
            clean_ids = _filter_valid_ids(it.article_ids, valid_ids)

            inline_valid = [int(m) for m in _CITATION_RE.findall(clean_detail) if int(m) in valid_ids]
            for iv in inline_valid:
                if iv not in clean_ids:
                    clean_ids.append(iv)

            if not inline_valid:
                refs_to_append = clean_ids if clean_ids else [article_id]
                suffix = " ".join(f"[#{fid}]" for fid in refs_to_append[:3])
                clean_detail = f"{clean_detail.rstrip()} {suffix}".strip()
                if not clean_ids:
                    clean_ids = [article_id]

            out.append(
                ContextLinkItem(
                    titre=clean_titre,
                    detail=clean_detail,
                    article_ids=clean_ids,
                ).model_dump()
            )
        return out

    open_cases_by_id: Dict[int, Dict[str, Any]] = {int(cf["id"]): dict(cf) for cf in open_cases}
    open_cases_by_ref: Dict[str, Dict[str, Any]] = {
        str(cf["code_ref"]).strip().casefold(): dict(cf) for cf in open_cases if cf["code_ref"]
    }

    suggested_case_dict: Optional[Dict[str, Any]] = None
    if raw_res.dossier_suggere is not None:
        ds = raw_res.dossier_suggere
        matched_case: Optional[Dict[str, Any]] = None
        if ds.case_id is not None and int(ds.case_id) in open_cases_by_id:
            matched_case = open_cases_by_id[int(ds.case_id)]
        elif ds.code_ref and ds.code_ref.strip().casefold() in open_cases_by_ref:
            matched_case = open_cases_by_ref[ds.code_ref.strip().casefold()]

        if matched_case is not None:
            suggested_case_dict = SuggestedCaseSchema(
                case_id=int(matched_case["id"]),
                code_ref=str(matched_case["code_ref"]),
                title=str(matched_case["title"]),
                raison=_scrub_citations_text(ds.raison, valid_ids),
            ).model_dump()
        elif ds.raison or ds.title or ds.code_ref:
            suggested_case_dict = SuggestedCaseSchema(
                case_id=None,
                code_ref="",
                title=ds.title,
                raison=_scrub_citations_text(ds.raison, valid_ids),
            ).model_dump()

    candidates_articles = [
        {
            "id": c["id"],
            "title": c["title"],
            "source_name": c["source_name"],
            "published_at": c["published_at"],
            "score": c["score"],
            "ai_cluster_id": c["ai_cluster_id"],
        }
        for c in selected_cands
    ]

    clean_synthese = _scrub_citations_text(raw_res.synthese_filiation, valid_ids)
    if not _CITATION_RE.search(clean_synthese):
        clean_synthese = f"{clean_synthese.rstrip()} [#{article_id}]".strip()

    payload = {
        "article_id": article_id,
        "synthese_filiation": clean_synthese,
        "liens_causaux": _clean_context_items(raw_res.liens_causaux),
        "contradictions_sources": _clean_context_items(raw_res.contradictions_sources),
        "evolution_precedents_jours": _clean_context_items(raw_res.evolution_precedents_jours),
        "dossier_suggere": suggested_case_dict,
        "candidates_articles": candidates_articles,
    }

    created_at = _save_module_cache(
        cache_key=cache_key,
        module_name="r2_context",
        window_hours=None,
        article_id=article_id,
        cluster_key=cluster_a or None,
        cfg=cfg,
        payload=payload,
        source_article_ids=sorted(valid_ids),
    )

    return {
        **payload,
        "cache_key": cache_key,
        "cached": False,
        "cached_at": created_at,
    }


# -------------------------------------------------------------
# R3 — SYNTHÈSE COMPARÉE MULTI-SOURCES PAR CLUSTER (DESK / SITREP)
# -------------------------------------------------------------

async def compare_cluster_sources(
    cluster_key: Optional[str] = None,
    article_id: Optional[int] = None,
    force_refresh: bool = False,
) -> Dict[str, Any]:
    """
    Compare 5 à 20 sources (dégradation gracieuse à partir de 2 sources distinctes)
    d'un cluster en 1 seul appel IA : faits confirmés, divergences/non confirmés, angle & biais par source.
    """
    cfg = _require_active_ai_config()

    clean_ckey = (cluster_key or "").strip()
    if not clean_ckey and article_id is None:
        raise ValueError("Veuillez fournir un identifiant de cluster ou d'article à comparer.")

    with get_db_connection() as conn:
        if clean_ckey:
            resolved_cluster_key = clean_ckey
            cluster_exists = conn.execute(
                "SELECT 1 FROM event_clusters WHERE cluster_key = ?",
                (resolved_cluster_key,),
            ).fetchone()
        else:
            art_row = conn.execute(
                "SELECT id, ai_cluster_id FROM articles WHERE id = ?",
                (article_id,),
            ).fetchone()
            if not art_row:
                raise LookupError(f"Article #{article_id} introuvable.")
            resolved_cluster_key = (art_row["ai_cluster_id"] or "").strip()
            if not resolved_cluster_key:
                raise ValueError(f"La dépêche #{article_id} n'appartient à aucun cluster multi-sources.")
            cluster_exists = True

        rows = conn.execute(
            """
            SELECT a.id, a.title, a.title_fr, a.summary, a.content_clean, a.content_fr,
                   a.source_name, a.published_at, a.engine, a.url, a.reliability_score,
                   COALESCE(s.reliability_grade, '') AS source_grade
            FROM articles a
            LEFT JOIN sources s ON s.id = a.source_id
            WHERE a.ai_cluster_id = ?
            ORDER BY length(COALESCE(a.content_fr, a.content_clean, a.summary, '')) DESC,
                     CASE COALESCE(s.reliability_grade, '') WHEN 'A' THEN 0 WHEN 'B' THEN 1 WHEN 'C' THEN 2 ELSE 3 END ASC,
                     a.published_at DESC
            """,
            (resolved_cluster_key,),
        ).fetchall()

        if not rows and not cluster_exists:
            raise LookupError(f"Cluster '{resolved_cluster_key}' introuvable.")

    cache_key = build_r3_cache_key(resolved_cluster_key)
    if not force_refresh:
        cached = get_cached_module_result("r3_compare", cache_key)
        if cached["cached"] and cached["data"] is not None:
            return cached["data"]

    deduped: List[Dict[str, Any]] = []
    seen_sources: Set[str] = set()
    for r in rows:
        src_name = (r["source_name"] or "Source").strip()
        src_key = src_name.casefold()
        if src_key in seen_sources:
            continue
        seen_sources.add(src_key)
        deduped.append({
            "article_id": int(r["id"]),
            "source_name": src_name,
            "source_key": src_key,
            "title": (r["title_fr"] or r["title"] or "").strip(),
            "published_at": r["published_at"] or "",
            "engine": r["engine"] or "google",
            "reliability_grade": r["source_grade"] or r["reliability_score"] or "",
            "url": r["url"] or "",
            "excerpt": _compact_excerpt(r["content_fr"] or r["content_clean"] or r["summary"] or "", 420),
        })

    total_distinct = len(deduped)
    if total_distinct < 2:
        raise ValueError(
            f"Au moins 2 sources distinctes sont requises pour comparer un cluster (trouvé : {total_distinct})."
        )

    selected = deduped[:20]
    if total_distinct < 5:
        coverage_status = "partial"
        coverage_note = f"Couverture partielle (< 5 sources) : {total_distinct} sources distinctes disponibles."
    elif total_distinct > 20:
        coverage_status = "capped"
        coverage_note = f"Cluster étendu : 20 sources les plus détaillées retenues sur {total_distinct}."
    else:
        coverage_status = "nominal"
        coverage_note = f"Couverture nominale : {total_distinct} sources distinctes comparées."

    valid_ids: Set[int] = {s["article_id"] for s in selected}
    source_to_art_id: Dict[str, int] = {s["source_key"]: s["article_id"] for s in selected}

    source_lines = [
        (
            f"[#{s['article_id']}] Source: {s['source_name']} (grade={s['reliability_grade'] or 'N/A'}, "
            f"canal={s['engine']}, date={s['published_at']})\n"
            f"Titre : {s['title']}\nExtrait : {s['excerpt']}"
        )
        for s in selected
    ]

    system_prompt = (
        "Tu es officier de recoupement multi-sources à la SDAT (Djibouti). "
        "Compare les différentes sources couvrant le même événement afin de distinguer rigoureusement : "
        "(1) les faits confirmés par tous, (2) les points divergents ou non confirmés, "
        "(3) l'angle éditorial et le biais éventuel de chaque source. "
        "Cite exclusivement les IDs [#ID] fournis."
    )
    user_prompt = (
        f"Cluster : {resolved_cluster_key} ({len(selected)} sources comparées)\n\n"
        + "\n\n".join(source_lines)
    )

    raw_res: ClusterComparisonSchema = await _invoke_structured_ai(
        system_prompt, user_prompt, ClusterComparisonSchema
    )  # type: ignore[assignment]

    clean_confirmed = [
        ConfirmedFactSchema(
            fait=_scrub_citations_text(f.fait, valid_ids),
            sources=[s.strip() for s in (f.sources or []) if (s or "").strip()],
            article_ids=_filter_valid_ids(f.article_ids, valid_ids),
        ).model_dump()
        for f in (raw_res.faits_confirmes_par_tous or [])
    ]

    clean_divergent = [
        DivergentPointSchema(
            point=_scrub_citations_text(d.point, valid_ids),
            versions_en_presence=_scrub_citations_text(d.versions_en_presence, valid_ids),
            statut=d.statut,
            article_ids=_filter_valid_ids(d.article_ids, valid_ids),
        ).model_dump()
        for d in (raw_res.points_divergents_ou_non_confirmes or [])
    ]

    clean_angles: List[Dict[str, Any]] = []
    for a in raw_res.angles_biais_par_source or []:
        aid = a.article_id if (a.article_id is not None and int(a.article_id) in valid_ids) else None
        if aid is None and a.source_name:
            aid = source_to_art_id.get(a.source_name.strip().casefold())
        clean_angles.append(
            SourceAngleSchema(
                source_name=a.source_name,
                article_id=aid,
                angle_editorial=_scrub_citations_text(a.angle_editorial, valid_ids),
                biais_detecte=_scrub_citations_text(a.biais_detecte, valid_ids),
                tons_ou_cadre=_scrub_citations_text(a.tons_ou_cadre, valid_ids),
            ).model_dump()
        )

    sources_meta = [
        {
            "article_id": s["article_id"],
            "source_name": s["source_name"],
            "title": s["title"],
            "published_at": s["published_at"],
            "engine": s["engine"],
            "reliability_grade": s["reliability_grade"],
            "url": s["url"],
        }
        for s in selected
    ]

    payload = {
        "evenement_resume": _scrub_citations_text(raw_res.evenement_resume, valid_ids),
        "faits_confirmes_par_tous": clean_confirmed,
        "points_divergents_ou_non_confirmes": clean_divergent,
        "angles_biais_par_source": clean_angles,
        "cluster_key": resolved_cluster_key,
        "sources_count": len(selected),
        "coverage_status": coverage_status,
        "coverage_note": coverage_note,
        "sources_meta": sources_meta,
    }

    created_at = _save_module_cache(
        cache_key=cache_key,
        module_name="r3_compare",
        window_hours=None,
        article_id=None,
        cluster_key=resolved_cluster_key,
        cfg=cfg,
        payload=payload,
        source_article_ids=sorted(valid_ids),
    )

    return {
        **payload,
        "cache_key": cache_key,
        "cached": False,
        "cached_at": created_at,
    }


# -------------------------------------------------------------
# R4 — PRÉ-SÉLECTION INTELLIGENTE « TOP 10 REVUE SDAT »
# -------------------------------------------------------------

def _fold_ascii_casefold(txt: str) -> str:
    norm = unicodedata.normalize("NFKD", (txt or "").strip())
    ascii_txt = "".join(ch for ch in norm if not unicodedata.combining(ch))
    return re.sub(r"\s+", " ", ascii_txt).casefold().strip()


_ROMAN_PREFIX_RE = re.compile(r"^(?:i{1,3}|iv|v)\s*[\.\-:]\s*")


def _normalize_sdat_rubrique(raw_rubrique: str, title: str, keyword_term: str) -> str:
    clean = (raw_rubrique or "").strip()
    if clean in SDAT_RUBRIQUES_LIST:
        return clean
    folded = _fold_ascii_casefold(clean)
    folded_no_prefix = _ROMAN_PREFIX_RE.sub("", folded).strip()
    for candidate in SDAT_RUBRIQUES_LIST:
        cand_folded = _fold_ascii_casefold(candidate)
        cand_no_prefix = _ROMAN_PREFIX_RE.sub("", cand_folded).strip()
        if cand_folded == folded or (folded_no_prefix and cand_no_prefix == folded_no_prefix):
            return candidate
    # Correspondance par préfixe romain (I., II., III., IV., V.)
    m = re.match(r"^(i{1,3}|iv|v)\b", folded)
    if m:
        roman_map = {"i": 0, "ii": 1, "iii": 2, "iv": 3, "v": 4}
        idx = roman_map.get(m.group(1))
        if idx is not None:
            return SDAT_RUBRIQUES_LIST[idx]
    return auto_classify_rubrique(title, "", keyword_term)


async def suggest_bulletin_top10(
    hours: int = 12,
    edition: str = "Mi-Journée",
    force_refresh: bool = False,
) -> Dict[str, Any]:
    """
    Propose en 1 seul appel IA le Top 10 des dépêches incontournables réparties dans les
    5 rubriques SDAT à partir UNIQUEMENT des titres et clusters de la fenêtre 6h/12h/24h.
    """
    _validate_hours(hours)
    cfg = _require_active_ai_config()
    cache_key = build_r4_cache_key(hours, edition)

    if not force_refresh:
        cached = get_cached_module_result("r4_top10", cache_key)
        if cached["cached"] and cached["data"] is not None:
            return cached["data"]

    cutoff = utc_offset_iso(hours=hours)

    with get_db_connection() as conn:
        # STRICT : ne JAMAIS sélectionner summary, content_clean, content_fr, analyst_note ou ai_summary
        art_rows = conn.execute(
            """
            SELECT id, title, title_fr, source_name, published_at,
                   keyword_term, ai_cluster_id, reliability_score, is_bookmarked
            FROM articles
            WHERE published_at >= ?
            ORDER BY is_bookmarked DESC, published_at DESC
            LIMIT 120
            """,
            (cutoff,),
        ).fetchall()

        cluster_rows = conn.execute(
            """
            SELECT cluster_key, title, theater, sources_count, article_count
            FROM event_clusters
            WHERE last_seen_at >= ?
            ORDER BY sources_count DESC, velocity_score DESC, last_seen_at DESC
            LIMIT 25
            """,
            (cutoff,),
        ).fetchall()

    if not art_rows:
        raise ValueError("Aucune dépêche disponible sur cette fenêtre pour suggérer un Top 10.")

    cand_map: Dict[int, Dict[str, Any]] = {int(r["id"]): dict(r) for r in art_rows}

    cluster_lines = [
        f"- [{c['cluster_key']}] ({c['sources_count']} sources, {c['article_count']} dépêches, théâtre={c['theater'] or 'Général'}) {c['title']}"
        for c in cluster_rows
    ]
    title_lines = [
        (
            f"[#{int(r['id'])}] ({r['published_at']}, {r['source_name']}, "
            f"théâtre={r['keyword_term'] or 'Général'}, cluster={r['ai_cluster_id'] or 'aucun'}, "
            f"étoilé={'oui' if r['is_bookmarked'] else 'non'}) "
            f"{(r['title_fr'] or r['title'] or '').strip()}"
        )
        for r in art_rows
    ]

    rubriques_str = "\n".join(f"- {rub}" for rub in SDAT_RUBRIQUES_LIST)
    system_prompt = (
        "Tu es Rédacteur en Chef de la Revue de Presse Stratégique SDAT (Police Nationale de Djibouti). "
        "À partir UNIQUEMENT des titres de dépêches et des clusters fournis, sélectionne jusqu'à 10 dépêches "
        "incontournables pour l'édition demandée, réparties dans les 5 rubriques SDAT officielles exactes :\n"
        f"{rubriques_str}\n"
        "Fournis une justification en 1 ligne concise pour chaque dépêche sélectionnée et un rang de priorité 1..10."
    )
    user_prompt = (
        f"Édition : {edition} | Fenêtre : {hours}h\n\n"
        f"CLUSTERS MULTI-SOURCES ({len(cluster_lines)}) :\n"
        + ("\n".join(cluster_lines) if cluster_lines else "Aucun cluster majeur sur la fenêtre.")
        + f"\n\nTITRES DES DÉPÊCHES ({len(title_lines)}) :\n"
        + "\n".join(title_lines)
    )

    raw_res: Top10BulletinSchema = await _invoke_structured_ai(
        system_prompt, user_prompt, Top10BulletinSchema
    )  # type: ignore[assignment]

    clean_suggestions: List[Dict[str, Any]] = []
    seen_ids: Set[int] = set()
    for item in raw_res.suggestions or []:
        try:
            aid = int(item.article_id)
        except (TypeError, ValueError):
            continue
        if aid not in cand_map or aid in seen_ids:
            continue
        seen_ids.add(aid)

        cand = cand_map[aid]
        display_title = (cand.get("title_fr") or cand.get("title") or "").strip()
        norm_rub = _normalize_sdat_rubrique(item.rubrique, display_title, cand.get("keyword_term") or "")
        try:
            rank = max(1, min(10, int(item.priorite_rang)))
        except (TypeError, ValueError):
            rank = len(clean_suggestions) + 1

        clean_suggestions.append({
            "article_id": aid,
            "rubrique": norm_rub,
            "justification": _compact_excerpt(item.justification or "", 240),
            "priorite_rang": rank,
            "decision": "pending",
            "title": display_title,
            "source_name": cand.get("source_name") or "",
            "published_at": cand.get("published_at") or "",
        })
        if len(clean_suggestions) >= 10:
            break

    payload = {
        "edition_resume": (raw_res.edition_resume or "").strip(),
        "suggestions": clean_suggestions,
        "hours": hours,
        "edition": edition,
        "rubriques": list(SDAT_RUBRIQUES_LIST),
    }

    created_at = _save_module_cache(
        cache_key=cache_key,
        module_name="r4_top10",
        window_hours=hours,
        article_id=None,
        cluster_key=None,
        cfg=cfg,
        payload=payload,
        source_article_ids=[s["article_id"] for s in clean_suggestions],
    )

    return {
        **payload,
        "cache_key": cache_key,
        "cached": False,
        "cached_at": created_at,
    }


def decide_top10_suggestion(
    article_id: int,
    decision: Literal["accept", "reject"],
    actor: Dict[str, Any],
    rubrique: Optional[str] = None,
    cache_key: Optional[str] = None,
) -> Dict[str, Any]:
    """
    Valide ou écarte en 1 clic une proposition du Top 10 IA :
    - `accept` : valide rubrique dans SDAT_RUBRIQUES_LIST, respecte parité 403 si rejetée + PIN actif,
      étoile + inclut dans la Revue (`is_bookmarked=1`, `bulletin_included=1`), audite `top10_ai_accepted`.
    - `reject` : laisse `articles.is_bookmarked` intact, audite `top10_ai_rejected`.
    Met à jour l'état décisionnel dans `ai_module_cache`.
    """
    if decision not in ("accept", "reject"):
        raise ValueError(f"Décision invalide : {decision!r} ('accept' ou 'reject' attendu).")

    actor_name = str(actor.get("actor") or "Admin SDAT")
    actor_role = str(actor.get("role") or "chief")
    is_chief = bool(actor.get("is_chief"))
    pin_required = bool(actor.get("chief_pin_required"))
    now_iso = utc_now_iso()

    with get_db_connection() as conn:
        row = conn.execute(
            """
            SELECT id, title, title_fr, summary, content_clean, keyword_term,
                   is_bookmarked, sdat_rubrique, COALESCE(workflow_status, 'raw') AS workflow_status
            FROM articles
            WHERE id = ?
            """,
            (article_id,),
        ).fetchone()
        if not row:
            raise LookupError(f"Article #{article_id} introuvable.")

        current_wf = row["workflow_status"] or "raw"
        resolved_rubrique = ""
        next_wf = current_wf
        is_bookmarked_after = bool(row["is_bookmarked"])

        if decision == "accept":
            if rubrique is not None and rubrique.strip() != "":
                cand_rub = rubrique.strip()
                if cand_rub not in SDAT_RUBRIQUES_LIST:
                    raise ValueError(
                        f"Rubrique SDAT invalide : {cand_rub!r}. "
                        f"Valeurs autorisées : {', '.join(SDAT_RUBRIQUES_LIST)}"
                    )
                resolved_rubrique = cand_rub
            elif (row["sdat_rubrique"] or "") in SDAT_RUBRIQUES_LIST:
                resolved_rubrique = str(row["sdat_rubrique"])
            else:
                resolved_rubrique = auto_classify_rubrique(
                    row["title_fr"] or row["title"] or "",
                    row["content_clean"] or row["summary"] or "",
                    row["keyword_term"] or "",
                )

            if pin_required and not is_chief and current_wf == "rejected":
                raise PermissionError(
                    "Seul le Chef de Service peut réintégrer une dépêche préalablement écartée."
                )

            if is_chief:
                next_wf = "validated"
                conn.execute(
                    """
                    UPDATE articles
                    SET is_bookmarked = 1, bulletin_included = 1, sdat_rubrique = ?,
                        workflow_status = 'validated',
                        proposed_by = CASE WHEN COALESCE(proposed_by, '') = '' THEN ? ELSE proposed_by END,
                        validated_by = ?, validated_at = ?
                    WHERE id = ?
                    """,
                    (resolved_rubrique, actor_name, actor_name, now_iso, article_id),
                )
            else:
                next_wf = "validated" if current_wf == "validated" else "proposed"
                if next_wf == "validated":
                    conn.execute(
                        """
                        UPDATE articles
                        SET is_bookmarked = 1, bulletin_included = 1, sdat_rubrique = ?
                        WHERE id = ?
                        """,
                        (resolved_rubrique, article_id),
                    )
                else:
                    conn.execute(
                        """
                        UPDATE articles
                        SET is_bookmarked = 1, bulletin_included = 1, sdat_rubrique = ?,
                            workflow_status = 'proposed', proposed_by = ?,
                            validated_by = CASE WHEN workflow_status = 'rejected' THEN '' ELSE validated_by END,
                            validated_at = CASE WHEN workflow_status = 'rejected' THEN NULL ELSE validated_at END
                        WHERE id = ?
                        """,
                        (resolved_rubrique, actor_name, article_id),
                    )
            is_bookmarked_after = True

        # Mise à jour de l'état décisionnel dans le cache r4_top10
        target_decision: Literal["accepted", "rejected"] = (
            "accepted" if decision == "accept" else "rejected"
        )
        if cache_key and cache_key.strip():
            cache_rows = conn.execute(
                "SELECT cache_key, payload_json FROM ai_module_cache WHERE cache_key = ? AND module_name = 'r4_top10'",
                (cache_key.strip(),),
            ).fetchall()
        else:
            cache_rows = conn.execute(
                "SELECT cache_key, payload_json FROM ai_module_cache WHERE module_name = 'r4_top10' AND expires_at > ?",
                (now_iso,),
            ).fetchall()

        updated_cache_keys: List[str] = []
        for crow in cache_rows:
            try:
                pdata = json.loads(crow["payload_json"] or "{}")
            except Exception:
                continue
            suggestions = pdata.get("suggestions")
            if not isinstance(suggestions, list):
                continue
            changed = False
            for sug in suggestions:
                if isinstance(sug, dict) and sug.get("article_id") == article_id:
                    sug["decision"] = target_decision
                    if decision == "accept" and resolved_rubrique:
                        sug["rubrique"] = resolved_rubrique
                    changed = True
            if changed:
                conn.execute(
                    "UPDATE ai_module_cache SET payload_json = ? WHERE cache_key = ?",
                    (json.dumps(pdata, ensure_ascii=False), crow["cache_key"]),
                )
                updated_cache_keys.append(str(crow["cache_key"]))

        conn.commit()

    if decision == "accept":
        record_audit_event(
            actor_name,
            actor_role,
            "top10_ai_accepted",
            "article",
            article_id,
            f"Top 10 IA validé -> {resolved_rubrique}",
        )
    else:
        record_audit_event(
            actor_name,
            actor_role,
            "top10_ai_rejected",
            "article",
            article_id,
            "Proposition Top 10 IA écartée",
        )

    return {
        "article_id": article_id,
        "decision": target_decision,
        "rubrique": resolved_rubrique,
        "workflow_status": next_wf,
        "is_bookmarked": is_bookmarked_after,
        "updated_cache_keys": updated_cache_keys,
    }


# -------------------------------------------------------------
# R5 — GRAPHE DE RELATIONS SÉMANTIQUES QUALIFIÉES (CIBLES)
# -------------------------------------------------------------

async def extract_semantic_entity_graph(
    hours: int = 24,
    force_refresh: bool = False,
) -> Dict[str, Any]:
    """
    Extrait en 1 seul appel IA les relations sémantiques typées et orientées sur les
    dépêches clés de la fenêtre 6h/12h/24h, avec résolution d'alias vers `entity_aliases.canonical_name`.
    """
    _validate_hours(hours)
    cfg = _require_active_ai_config()
    cache_key = build_r5_cache_key(hours)

    if not force_refresh:
        cached = get_cached_module_result("r5_semantic", cache_key)
        if cached["cached"] and cached["data"] is not None:
            return cached["data"]

    cutoff = utc_offset_iso(hours=hours)

    with get_db_connection() as conn:
        rows = conn.execute(
            """
            SELECT a.id, a.title, a.title_fr, a.summary, a.content_clean, a.content_fr,
                   a.source_name, a.published_at, a.detected_entities_json, a.ai_cluster_id,
                   EXISTS(
                       SELECT 1 FROM article_tags at
                       JOIN tags t ON t.id = at.tag_id
                       WHERE at.article_id = a.id
                         AND lower(t.name) IN ('prioritaire', 'sécurité & défense', 'sécurité maritime', 'alerte')
                   ) AS is_priority
            FROM articles a
            WHERE a.published_at >= ?
            ORDER BY is_priority DESC,
                     CASE WHEN a.detected_entities_json IS NOT NULL AND a.detected_entities_json != '[]' THEN 1 ELSE 0 END DESC,
                     CASE WHEN a.ai_cluster_id IS NOT NULL AND a.ai_cluster_id != '' THEN 1 ELSE 0 END DESC,
                     a.published_at DESC
            LIMIT 40
            """,
            (cutoff,),
        ).fetchall()

        alias_rows = conn.execute(
            "SELECT canonical_name, alias, category, color FROM entity_aliases"
        ).fetchall()

    if not rows:
        raise ValueError("Aucune dépêche disponible sur cette fenêtre pour extraire les relations.")

    valid_ids: Set[int] = {int(r["id"]) for r in rows}

    # Préparation de la table de normalisation canonique
    alias_lookup: Dict[str, str] = {}
    canonical_meta: Dict[str, Dict[str, str]] = {}
    for ar in alias_rows:
        canon = str(ar["canonical_name"] or "").strip()
        al = str(ar["alias"] or "").strip()
        if not canon:
            continue
        alias_lookup[canon.casefold()] = canon
        if al:
            alias_lookup[al.casefold()] = canon
        if canon not in canonical_meta:
            canonical_meta[canon] = {
                "category": str(ar["category"] or "Autre"),
                "color": str(ar["color"] or "#4c90f0"),
            }

    def _resolve_actor(raw_actor: str) -> str:
        clean = re.sub(r"\s+", " ", (raw_actor or "")).strip()
        if not clean:
            return ""
        return alias_lookup.get(clean.casefold(), clean)

    article_lines: List[str] = []
    for r in rows:
        try:
            ents_raw = json.loads(r["detected_entities_json"] or "[]")
            ent_names = [
                str(e.get("name")).strip()
                for e in ents_raw
                if isinstance(e, dict) and e.get("name")
            ]
        except Exception:
            ent_names = []
        title = (r["title_fr"] or r["title"] or "").strip()
        excerpt = _compact_excerpt(r["content_fr"] or r["content_clean"] or r["summary"] or "", 220)
        article_lines.append(
            f"[#{int(r['id'])}] ({r['published_at']}, {r['source_name']}) {title} "
            f"| Entités: [{', '.join(ent_names[:8])}] | Extrait: {excerpt}"
        )

    system_prompt = (
        "Tu es analyste de renseignement relationnel à la SDAT (Corne de l'Afrique / Mer Rouge). "
        "Extrais jusqu'à 30 relations sémantiques orientées et typées entre acteurs, groupes, États, "
        "infrastructures ou navires (ex: Acteur A —[accuse]→ Acteur B, Port X —[accord]→ État Y, "
        "Groupe Z —[revendique frappe]→ Navire W). "
        "Cite uniquement les identifiants [#ID] fournis dans `article_ids` et `evidence`."
    )
    user_prompt = (
        f"Fenêtre d'analyse : {hours}h ({len(article_lines)} dépêches clés)\n\n"
        + "\n".join(article_lines)
    )

    raw_res: SemanticGraphSchema = await _invoke_structured_ai(
        system_prompt, user_prompt, SemanticGraphSchema
    )  # type: ignore[assignment]

    cooc_graph = build_entity_relationship_graph(days=14, min_weight=1, limit_nodes=32)
    existing_node_ids: Set[str] = {str(n["id"]) for n in cooc_graph.get("nodes", []) if n.get("id")}

    clean_relations: List[Dict[str, Any]] = []
    actor_mentions: Counter[str] = Counter()

    for rel in (raw_res.relations or [])[:30]:
        src = _resolve_actor(rel.source_actor)
        tgt = _resolve_actor(rel.target_actor)
        if not src or not tgt or src.casefold() == tgt.casefold():
            continue

        rel_art_ids = _filter_valid_ids(rel.article_ids, valid_ids)
        clean_evidence = _scrub_citations_text(rel.evidence, valid_ids)

        rel_obj = SemanticRelationItem(
            source_actor=src,
            relation_label=re.sub(r"\s+", " ", (rel.relation_label or "lié à")).strip()[:60],
            relation_category=rel.relation_category,
            target_actor=tgt,
            evidence=clean_evidence,
            article_ids=rel_art_ids,
        )
        clean_relations.append(rel_obj.model_dump())
        weight = max(1, len(rel_art_ids))
        actor_mentions[src] += weight
        actor_mentions[tgt] += weight

    extra_nodes: List[Dict[str, Any]] = []
    for actor_name, mentions in actor_mentions.items():
        if actor_name in existing_node_ids:
            continue
        meta = canonical_meta.get(actor_name)
        extra_nodes.append({
            "id": actor_name,
            "label": actor_name,
            "category": meta["category"] if meta else "Autre",
            "color": meta["color"] if meta else "#94a3b8",
            "mentions": mentions,
            "is_ai_node": True,
        })
    extra_nodes.sort(key=lambda n: (-n["mentions"], n["label"]))

    payload = {
        "summary": _scrub_citations_text(raw_res.summary, valid_ids),
        "relations": clean_relations,
        "extra_nodes": extra_nodes,
        "hours": hours,
        "articles_analyzed": len(rows),
    }

    created_at = _save_module_cache(
        cache_key=cache_key,
        module_name="r5_semantic",
        window_hours=hours,
        article_id=None,
        cluster_key=None,
        cfg=cfg,
        payload=payload,
        source_article_ids=sorted(valid_ids),
    )

    return {
        **payload,
        "cache_key": cache_key,
        "cached": False,
        "cached_at": created_at,
    }


__all__ = [
    "MODULE_NAMES",
    "SDAT_RUBRIQUES_LIST",
    "NarrativesAnalysisSchema",
    "ArticleContextLinksSchema",
    "ClusterComparisonSchema",
    "Top10BulletinSchema",
    "SemanticGraphSchema",
    "normalize_edition_key",
    "build_r1_cache_key",
    "build_r2_cache_key",
    "build_r3_cache_key",
    "build_r4_cache_key",
    "build_r5_cache_key",
    "get_cached_module_result",
    "analyze_sitrep_narratives",
    "analyze_article_context_links",
    "compare_cluster_sources",
    "suggest_bulletin_top10",
    "decide_top10_suggestion",
    "extract_semantic_entity_graph",
]
