"""
OpenVeille V9.5 — Étage B : Couche LLM Ciblée, Budget & Traçabilité (« Mode Jarvis »).

Garanties strictes :
- Budget Mammouth.ai Starter (3.00 $/mois par défaut) protégé par `jarvis_llm_ledger` +
  `jarvis_budget_rollups` (la purge 48h ne remet jamais à zéro les compteurs mensuels/journaliers).
- Verrou `asyncio.Lock` (`_JARVIS_BUDGET_LOCK`) avec réservations en vol : aucune connexion SQLite
  n'est jamais maintenue ouverte pendant un `await` réseau vers un fournisseur LLM.
- Déclencheurs strictement bornés :
  1. Seuil critique auto (`threat_score >= threshold` ET `(distinct_sources >= 2 OR critical_cyber)`
     ET cooldown `min_auto_cooldown_minutes`)
  2. Briefings proactifs pré-revue (`midday` / `evening`) — JAMAIS bloqués par le cooldown critique
  3. Requête Copilote / action explicite analyste
- Validation post-LLM anti-hallucination (`verify_and_scrub_jarvis_citations`) sur `cited_refs`
  ET tous les champs texte / listes contre `valid_refs_index` issu de SQLite.
- Dégradation gracieuse 100 % déterministe (0 erreur HTTP 500) si IA off / Mode Souverain Strict /
  budget épuisé / erreur fournisseur.
"""

from __future__ import annotations

import asyncio
import hashlib
import inspect
import json
import logging
import re
import sqlite3
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, Iterable, List, Optional, Set, Tuple

from pydantic import BaseModel

from app.core.config import get_settings
from app.database import (
    DEFAULT_JARVIS_CONFIG,
    get_app_setting,
    get_db_connection,
    record_audit_event,
    set_app_setting,
    utc_now_iso,
    utc_offset_iso,
)
from app.models.schemas import (
    JarvisBriefingAiSchema,
    JarvisConcordanceAiSchema,
    JarvisQueryAiSchema,
)
from app.services import ai_engine, opsec
from app.services.ai_engine import (
    get_effective_ai_config,
    run_structured_ai_with_usage,
)
from app.services.clustering import extract_semantic_tokens
from app.services.jarvis_correlator import (
    DJIBOUTI_THREAT_ZONES,
    VALID_REF_PREFIXES,
    collect_multi_flux_signals,
    load_valid_source_refs,
    resolve_verified_sources,
    run_deterministic_correlation,
)
from app.services.opsec import is_sovereign_strict_mode

logger = logging.getLogger("openveille.jarvis_engine")

JARVIS_CONFIG_KEY = "jarvis_config"
JARVIS_LAST_AUTO_KEY = "jarvis_last_auto_trigger_at"

_JARVIS_BUDGET_LOCK = asyncio.Lock()
_IN_FLIGHT_CALLS = 0
_IN_FLIGHT_COST_USD = 0.0

_ORIG_RUN_WITH_USAGE = run_structured_ai_with_usage
_ORIG_AI_RUN_WITH_USAGE = ai_engine.run_structured_ai_with_usage
_ORIG_AI_RUN = ai_engine.run_structured_ai
_ORIG_GET_AI_CFG = get_effective_ai_config
_ORIG_AI_GET_CFG = ai_engine.get_effective_ai_config
_ORIG_IS_SOVEREIGN = is_sovereign_strict_mode
_ORIG_OPSEC_SOVEREIGN = opsec.is_sovereign_strict_mode

_VALID_PREFIXES_PATTERN = "|".join(VALID_REF_PREFIXES)
_TEXT_REF_RE = re.compile(
    rf"\[(?P<br_type>{_VALID_PREFIXES_PATTERN}):(?P<br_id>\d+)\]"
    rf"|\[#(?P<br_hash_id>\d+)\]"
    rf"|(?<![A-Za-z0-9_:/\[])(?P<bare_type>{_VALID_PREFIXES_PATTERN}):(?P<bare_id>\d+)\b"
    rf"|(?<![A-Za-z0-9_/\[\-])#(?P<bare_hash_id>\d+)\b",
    re.IGNORECASE,
)
_SCRUBBED_MARKER = "[réf. invalide filtrée]"


# ---------------------------------------------------------------------------
# OUTILS CONFIGURATION, FOURNISSEUR IA & BUDGET
# ---------------------------------------------------------------------------

def _parse_iso_dt(ts: Optional[str]) -> Optional[datetime]:
    if not ts or not isinstance(ts, str):
        return None
    try:
        dt = datetime.fromisoformat(ts.strip().replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.astimezone(timezone.utc)
    except Exception:
        return None


def _safe_json_loads(raw: Optional[str], default: Any) -> Any:
    if not raw:
        return default
    try:
        return json.loads(raw)
    except Exception:
        return default


def _resolve_sovereign_strict() -> bool:
    if is_sovereign_strict_mode is not _ORIG_IS_SOVEREIGN:
        return bool(is_sovereign_strict_mode())
    if opsec.is_sovereign_strict_mode is not _ORIG_OPSEC_SOVEREIGN:
        return bool(opsec.is_sovereign_strict_mode())
    return bool(opsec.is_sovereign_strict_mode())


def _resolve_ai_config() -> Dict[str, Any]:
    if get_effective_ai_config is not _ORIG_GET_AI_CFG:
        cfg = dict(get_effective_ai_config(mask_secrets=False))
    elif ai_engine.get_effective_ai_config is not _ORIG_AI_GET_CFG:
        cfg = dict(ai_engine.get_effective_ai_config(mask_secrets=False))
    else:
        cfg = dict(ai_engine.get_effective_ai_config(mask_secrets=False))

    # Appliquer le verrou Mode Souverain Strict si un mock a contourné opsec dans get_effective_ai_config
    if _resolve_sovereign_strict() and cfg.get("provider") in ("gemini", "openai_compat"):
        cfg["provider"] = "disabled"
        cfg["blocked_by_sovereign_mode"] = True
    return cfg


def _active_model_name(cfg: Dict[str, Any]) -> str:
    provider = str(cfg.get("provider") or "disabled")
    if provider == "ollama":
        return str(cfg.get("ollama_model") or "")
    if provider == "gemini":
        return str(cfg.get("gemini_model") or "")
    if provider == "openai_compat":
        return str(cfg.get("openai_compat_model") or "")
    return ""


def get_jarvis_settings(conn: Optional[sqlite3.Connection] = None) -> Dict[str, Any]:
    """Lit `app_settings['jarvis_config']` fusionné avec `DEFAULT_JARVIS_CONFIG`."""
    raw: Any = None
    if conn is not None:
        row = conn.execute("SELECT value_json FROM app_settings WHERE key = ?", (JARVIS_CONFIG_KEY,)).fetchone()
        if row:
            raw = _safe_json_loads(row["value_json"], {})
    else:
        raw = get_app_setting(JARVIS_CONFIG_KEY, {})

    merged = dict(DEFAULT_JARVIS_CONFIG)
    if isinstance(raw, dict):
        for k, default_val in DEFAULT_JARVIS_CONFIG.items():
            if k in raw and raw[k] is not None:
                try:
                    if isinstance(default_val, bool):
                        merged[k] = bool(raw[k])
                    elif isinstance(default_val, int):
                        merged[k] = int(raw[k])
                    elif isinstance(default_val, float):
                        merged[k] = float(raw[k])
                    else:
                        merged[k] = raw[k]
                except (TypeError, ValueError):
                    merged[k] = default_val
    return merged


def update_jarvis_settings(
    patch: Dict[str, Any],
    *,
    actor: str = "Admin SDAT",
    role: str = "chief",
) -> Dict[str, Any]:
    """Met à jour `app_settings['jarvis_config']` et trace l'opération dans `audit_log`."""
    current = get_jarvis_settings()
    changed_keys: List[str] = []
    for k, default_val in DEFAULT_JARVIS_CONFIG.items():
        if k not in patch or patch[k] is None:
            continue
        val = patch[k]
        if isinstance(default_val, bool):
            new_val: Any = bool(val)
        elif isinstance(default_val, int):
            new_val = int(val)
        elif isinstance(default_val, float):
            new_val = float(val)
        else:
            new_val = val
        if current.get(k) != new_val:
            changed_keys.append(f"{k}={new_val}")
        current[k] = new_val

    set_app_setting(JARVIS_CONFIG_KEY, current)
    if changed_keys:
        record_audit_event(
            actor=actor,
            role=role,
            action="jarvis_settings_updated",
            target_type="jarvis",
            target_id="jarvis_config",
            detail=", ".join(changed_keys)[:380],
        )
    return current


def _compute_cost_usd(input_tokens: int, output_tokens: int, jcfg: Dict[str, Any]) -> float:
    pin = float(jcfg.get("price_per_1m_input_usd", 0.30) or 0.0)
    pout = float(jcfg.get("price_per_1m_output_usd", 0.90) or 0.0)
    cost = (max(0, int(input_tokens)) / 1_000_000.0) * pin + (max(0, int(output_tokens)) / 1_000_000.0) * pout
    return round(cost, 6)


def _query_budget_status_sync(conn: sqlite3.Connection) -> Dict[str, Any]:
    jcfg = get_jarvis_settings(conn)
    ai_cfg = _resolve_ai_config()
    sovereign_strict = bool(ai_cfg.get("blocked_by_sovereign_mode") or _resolve_sovereign_strict())
    provider = str(ai_cfg.get("provider") or "disabled")
    model = _active_model_name(ai_cfg)

    now_utc = datetime.now(timezone.utc)
    period_month = now_utc.strftime("%Y-%m")
    period_date = now_utc.strftime("%Y-%m-%d")

    live_month = conn.execute(
        """
        SELECT
            COALESCE(SUM(est_cost_usd), 0.0) AS cost_usd,
            COALESCE(SUM(input_tokens), 0) AS in_tok,
            COALESCE(SUM(output_tokens), 0) AS out_tok
        FROM jarvis_llm_ledger
        WHERE substr(created_at, 1, 7) = ?
          AND status != 'skipped'
        """,
        (period_month,),
    ).fetchone()

    live_day = conn.execute(
        """
        SELECT
            COUNT(*) AS calls,
            COALESCE(SUM(CASE WHEN is_auto = 1 THEN 1 ELSE 0 END), 0) AS auto_calls,
            COALESCE(SUM(est_cost_usd), 0.0) AS cost_usd
        FROM jarvis_llm_ledger
        WHERE substr(created_at, 1, 10) = ?
          AND status != 'skipped'
        """,
        (period_date,),
    ).fetchone()

    rollup_month = conn.execute(
        """
        SELECT
            COALESCE(SUM(purged_cost_usd), 0.0) AS cost_usd,
            COALESCE(SUM(purged_input_tokens), 0) AS in_tok,
            COALESCE(SUM(purged_output_tokens), 0) AS out_tok
        FROM jarvis_budget_rollups
        WHERE period_month = ?
        """,
        (period_month,),
    ).fetchone()

    rollup_day = conn.execute(
        """
        SELECT
            COALESCE(SUM(purged_calls), 0) AS calls,
            COALESCE(SUM(purged_auto_calls), 0) AS auto_calls,
            COALESCE(SUM(purged_cost_usd), 0.0) AS cost_usd
        FROM jarvis_budget_rollups
        WHERE period_date = ?
        """,
        (period_date,),
    ).fetchone()

    last_auto_row = conn.execute(
        """
        SELECT MAX(created_at) AS last_at
        FROM jarvis_llm_ledger
        WHERE is_auto = 1 AND call_type = 'critical_concordance' AND status != 'skipped'
        """
    ).fetchone()
    last_auto_at = last_auto_row["last_at"] if last_auto_row else None
    if not last_auto_at:
        row_app = conn.execute(
            "SELECT value_json FROM app_settings WHERE key = ?",
            (JARVIS_LAST_AUTO_KEY,),
        ).fetchone()
        if row_app:
            val = _safe_json_loads(row_app["value_json"], None)
            if isinstance(val, str) and val:
                last_auto_at = val

    monthly_budget = float(jcfg["monthly_budget_usd"])
    daily_soft_cap = float(jcfg["daily_soft_cap_usd"])
    daily_max_calls = int(jcfg["daily_max_calls"])

    monthly_spent = round(float(live_month["cost_usd"] or 0.0) + float(rollup_month["cost_usd"] or 0.0), 6)
    monthly_remaining = round(max(0.0, monthly_budget - monthly_spent), 6)
    monthly_pct = round(min(100.0, (monthly_spent / monthly_budget * 100.0) if monthly_budget > 0 else 100.0), 2)

    daily_spent = round(float(live_day["cost_usd"] or 0.0) + float(rollup_day["cost_usd"] or 0.0), 6)
    daily_calls = int(live_day["calls"] or 0) + int(rollup_day["calls"] or 0)
    auto_calls_today = int(live_day["auto_calls"] or 0) + int(rollup_day["auto_calls"] or 0)

    total_in = int(live_month["in_tok"] or 0) + int(rollup_month["in_tok"] or 0)
    total_out = int(live_month["out_tok"] or 0) + int(rollup_month["out_tok"] or 0)

    circuit_open = False
    circuit_reason: Optional[str] = None
    if ai_cfg.get("blocked_by_sovereign_mode"):
        circuit_open = True
        circuit_reason = "sovereign_strict"
    elif monthly_spent >= monthly_budget:
        circuit_open = True
        circuit_reason = "budget_exhausted"
    elif daily_calls >= daily_max_calls or daily_spent >= daily_soft_cap:
        circuit_open = True
        circuit_reason = "daily_cap"
    elif provider == "disabled":
        circuit_reason = "ai_disabled"

    return {
        "monthly_budget_usd": monthly_budget,
        "monthly_spent_usd": monthly_spent,
        "monthly_remaining_usd": monthly_remaining,
        "monthly_pct": monthly_pct,
        "daily_soft_cap_usd": daily_soft_cap,
        "daily_spent_usd": daily_spent,
        "daily_calls": daily_calls,
        "daily_max_calls": daily_max_calls,
        "total_input_tokens": total_in,
        "total_output_tokens": total_out,
        "auto_calls_today": auto_calls_today,
        "circuit_breaker_open": circuit_open,
        "circuit_reason": circuit_reason,
        "provider": provider,
        "model": model,
        "sovereign_strict_mode": sovereign_strict,
        "last_auto_trigger_at": last_auto_at,
    }


def get_jarvis_budget_status(conn: Optional[sqlite3.Connection] = None) -> Dict[str, Any]:
    """Retourne la télémétrie budget mensuel/journalier combinant `jarvis_llm_ledger` + `jarvis_budget_rollups`."""
    if conn is not None:
        return _query_budget_status_sync(conn)
    with get_db_connection() as own_conn:
        return _query_budget_status_sync(own_conn)


def _check_llm_eligibility(
    conn: sqlite3.Connection,
    *,
    call_type: str,
    is_auto: bool,
) -> Tuple[bool, Optional[str], Dict[str, Any], Dict[str, Any]]:
    """
    Vérifie si un appel LLM est autorisé en tenant compte des réservations en vol (`_IN_FLIGHT_*`).
    Note : `min_auto_cooldown_minutes` s'applique EXCLUSIVEMENT aux auto-triggers `critical_concordance`.
    """
    jcfg = get_jarvis_settings(conn)
    budget = _query_budget_status_sync(conn)
    ai_cfg = _resolve_ai_config()

    if ai_cfg.get("blocked_by_sovereign_mode"):
        return False, "sovereign_strict", jcfg, budget
    if budget["provider"] == "disabled":
        return False, "ai_disabled", jcfg, budget

    eff_monthly_spent = budget["monthly_spent_usd"] + _IN_FLIGHT_COST_USD
    eff_daily_spent = budget["daily_spent_usd"] + _IN_FLIGHT_COST_USD
    eff_daily_calls = budget["daily_calls"] + _IN_FLIGHT_CALLS

    if eff_monthly_spent >= float(jcfg["monthly_budget_usd"]):
        return False, "budget_exhausted", jcfg, budget
    if eff_daily_calls >= int(jcfg["daily_max_calls"]) or eff_daily_spent >= float(jcfg["daily_soft_cap_usd"]):
        return False, "daily_cap", jcfg, budget

    if is_auto and call_type == "critical_concordance":
        if not bool(jcfg.get("auto_analyze_critical", True)):
            return False, "cooldown", jcfg, budget
        last_dt = _parse_iso_dt(budget.get("last_auto_trigger_at"))
        cooldown_min = max(1, int(jcfg.get("min_auto_cooldown_minutes", 30)))
        if last_dt is not None:
            elapsed_sec = (datetime.now(timezone.utc) - last_dt).total_seconds()
            if elapsed_sec < cooldown_min * 60.0:
                return False, "cooldown", jcfg, budget

    return True, None, jcfg, budget


def _record_ledger_entry(
    conn: sqlite3.Connection,
    *,
    call_type: str,
    cache_key: str,
    provider: str,
    model: str,
    input_tokens: int,
    output_tokens: int,
    est_cost_usd: float,
    is_auto: bool,
    status: str = "ok",
) -> None:
    settings = get_settings()
    retention_hours = max(1, int(getattr(settings, "retention_raw_hours", 48) or 48))
    ttl_hours = min(48, retention_hours)
    now_dt = datetime.now(timezone.utc).replace(microsecond=0)
    created_at = now_dt.isoformat()
    expires_at = (now_dt + timedelta(hours=ttl_hours)).isoformat()

    conn.execute(
        """
        INSERT INTO jarvis_llm_ledger (
            call_type, cache_key, provider, model,
            input_tokens, output_tokens, est_cost_usd, is_auto, status,
            created_at, expires_at
        )
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            call_type,
            cache_key,
            provider,
            model,
            max(0, int(input_tokens)),
            max(0, int(output_tokens)),
            float(est_cost_usd),
            1 if is_auto else 0,
            status,
            created_at,
            expires_at,
        ),
    )
    if is_auto and call_type == "critical_concordance":
        conn.execute(
            """
            INSERT INTO app_settings (key, value_json, updated_at)
            VALUES (?, ?, ?)
            ON CONFLICT(key) DO UPDATE SET value_json = excluded.value_json, updated_at = excluded.updated_at
            """,
            (JARVIS_LAST_AUTO_KEY, json.dumps(created_at), created_at),
        )


async def _invoke_llm_with_usage(
    system_prompt: str,
    user_prompt: str,
    schema_cls: type[BaseModel],
    timeout_seconds: float = 90.0,
) -> Tuple[BaseModel, Dict[str, Any]]:
    """Appelle `run_structured_ai_with_usage` (compatible avec mocks tests sur `ai_engine` ou `jarvis_engine`)."""
    if run_structured_ai_with_usage is not _ORIG_RUN_WITH_USAGE:
        fn = run_structured_ai_with_usage
    elif ai_engine.run_structured_ai_with_usage is not _ORIG_AI_RUN_WITH_USAGE:
        fn = ai_engine.run_structured_ai_with_usage
    elif ai_engine.run_structured_ai is not _ORIG_AI_RUN:
        parsed = await ai_engine.run_structured_ai(system_prompt, user_prompt, schema_cls)
        cfg = _resolve_ai_config()
        in_tok = max(1, (len(system_prompt) + len(user_prompt)) // 4)
        out_tok = max(1, len(parsed.model_dump_json()) // 4)
        return parsed, {
            "provider": cfg.get("provider") or "openai_compat",
            "model": _active_model_name(cfg),
            "input_tokens": in_tok,
            "output_tokens": out_tok,
            "repair_attempts": 0,
        }
    else:
        fn = ai_engine.run_structured_ai_with_usage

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


# ---------------------------------------------------------------------------
# VALIDATION POST-LLM ANTI-HALLUCINATION (`verify_and_scrub_jarvis_citations`)
# ---------------------------------------------------------------------------

def _normalize_ref_token(raw_token: str) -> Optional[str]:
    clean = str(raw_token or "").strip()
    if not clean:
        return None
    if clean.startswith("[") and clean.endswith("]"):
        clean = clean[1:-1].strip()
    if clean.startswith("#") and clean[1:].isdigit():
        num = int(clean[1:])
        return f"article:{num}" if num > 0 else None
    if ":" in clean:
        stype, raw_id = clean.split(":", 1)
        stype = stype.strip().lower()
        raw_id = raw_id.strip()
        if stype in VALID_REF_PREFIXES and raw_id.isdigit():
            num = int(raw_id)
            return f"{stype}:{num}" if num > 0 else None
    return None


def _scrub_text_field(
    text: str,
    valid_refs_index: Dict[str, Dict[str, Any]],
    discovered_valid: List[str],
) -> Tuple[str, int]:
    if not text:
        return "", 0
    stripped_count = 0

    def _replace(match: re.Match) -> str:
        nonlocal stripped_count
        if match.group("br_type"):
            canon = f"{match.group('br_type').lower()}:{int(match.group('br_id'))}"
        elif match.group("br_hash_id"):
            canon = f"article:{int(match.group('br_hash_id'))}"
        elif match.group("bare_type"):
            canon = f"{match.group('bare_type').lower()}:{int(match.group('bare_id'))}"
        else:
            canon = f"article:{int(match.group('bare_hash_id'))}"

        if canon in valid_refs_index:
            if canon not in discovered_valid:
                discovered_valid.append(canon)
            return f"[{canon}]"
        stripped_count += 1
        return _SCRUBBED_MARKER

    cleaned = _TEXT_REF_RE.sub(_replace, text)
    return cleaned, stripped_count


def verify_and_scrub_jarvis_citations(
    schema_obj: BaseModel,
    valid_refs_index: Dict[str, Dict[str, Any]],
) -> Tuple[BaseModel, List[Dict[str, Any]], int]:
    """
    Valide et nettoie post-LLM les citations sur `cited_refs` ET tous les champs texte / listes
    de `JarvisConcordanceAiSchema`, `JarvisBriefingAiSchema` et `JarvisQueryAiSchema`.

    - Normalise `[type:ID]`, `type:ID`, `[#ID]`, `#ID` (mappé vers `article:ID`).
    - Supprime de `cited_refs` et remplace par `[réf. invalide filtrée]` dans les textes/listes
      toute référence absente de `valid_refs_index`.
    - Retourne `(schema_nettoyé, verified_sources, stripped_citations_count)`.
    """
    stripped_count = 0
    discovered_valid: List[str] = []

    raw_cited = list(getattr(schema_obj, "cited_refs", []) or [])
    valid_cited: List[str] = []
    seen_cited: Set[str] = set()

    for raw_ref in raw_cited:
        canon = _normalize_ref_token(raw_ref)
        if canon and canon in valid_refs_index:
            if canon not in seen_cited:
                seen_cited.add(canon)
                valid_cited.append(canon)
        else:
            stripped_count += 1

    updates: Dict[str, Any] = {}
    for fname in type(schema_obj).model_fields:
        if fname == "cited_refs":
            continue
        val = getattr(schema_obj, fname)
        if isinstance(val, str):
            cleaned_s, cnt = _scrub_text_field(val, valid_refs_index, discovered_valid)
            stripped_count += cnt
            updates[fname] = cleaned_s
        elif isinstance(val, list):
            cleaned_list: List[str] = []
            for item in val:
                cleaned_i, cnt = _scrub_text_field(str(item or ""), valid_refs_index, discovered_valid)
                stripped_count += cnt
                if cleaned_i:
                    cleaned_list.append(cleaned_i)
            updates[fname] = cleaned_list

    for canon in discovered_valid:
        if canon not in seen_cited:
            seen_cited.add(canon)
            valid_cited.append(canon)

    updates["cited_refs"] = valid_cited
    cleaned_obj = schema_obj.model_copy(update=updates)
    verified_sources = [dict(valid_refs_index[r]) for r in valid_cited if r in valid_refs_index]
    return cleaned_obj, verified_sources, stripped_count


# ---------------------------------------------------------------------------
# REPLIS DÉTERMINISTES STAGE A (0 TOKEN LLM)
# ---------------------------------------------------------------------------

def _deterministic_concordance_analysis(
    conc: Dict[str, Any],
    valid_refs_index: Dict[str, Dict[str, Any]],
) -> Tuple[JarvisConcordanceAiSchema, List[Dict[str, Any]]]:
    valid_refs = [r for r in (conc.get("source_refs") or []) if r in valid_refs_index]
    if not valid_refs:
        valid_refs = list(valid_refs_index.keys())

    top_refs_tokens = " ".join(f"[{r}]" for r in valid_refs[:4])
    threat_type = str(conc.get("threat_type") or "regional")
    zone_label = str(conc.get("zone_label") or conc.get("zone_id") or "Djibouti")
    score = int(conc.get("threat_score") or 0)
    sev = str(conc.get("severity") or "medium").upper()
    fluxes = ", ".join(conc.get("flux_types") or ["article"])
    entities = ", ".join((conc.get("entities") or [])[:6]) or "aucune entité canonique isolée"

    assessment = (
        f"Niveau {sev} (score {score}/100 · type {threat_type}) détecté sur « {zone_label} ». "
        f"Signalement consolidé par {len(valid_refs)} source(s) vérifiée(s) {top_refs_tokens}."
    ).strip()
    zone_impact = (
        f"Périmètre concerné : {zone_label}. Entités associées : {entities}. "
        f"Exposition opérationnelle évaluée de manière déterministe sans appel LLM."
    )

    snippets = []
    for r in valid_refs[:4]:
        info = valid_refs_index[r]
        snippets.append(f"[{r}] {info['source_name']} : {info['title'][:110]}")
    cross_flux = (
        f"Recoupement multi-flux ({fluxes}) : " + (" ; ".join(snippets) if snippets else conc.get("summary_deterministic", ""))
    )

    actions_by_type = {
        "securite_interieure": [
            f"Qualifier immédiatement le signalement sur le territoire national djiboutien {top_refs_tokens}.",
            "Informer la hiérarchie SDAT et corréler avec les remontées Douanes, Police Nationale et SOCMINT.",
        ],
        "infrastructure_vitale": [
            f"Vérifier l'exposition des ports (Doraleh, Damerjog), bases, énergie ou câbles sous-marins {top_refs_tokens}.",
            "Assurer le suivi avec les opérateurs critiques nationaux et les services de sûreté portuaire.",
        ],
        "trafics": [
            f"Recouper avec les contrôles douaniers, postes frontières et flux portuaires de Djibouti {top_refs_tokens}.",
            "Ouvrir ou alimenter un Dossier SDAT sur les filières de contrebande / contournement identifiées.",
        ],
        "cyber": [
            f"Vérifier les indicateurs cyber et la surface .dj dans Radar / IOCs {top_refs_tokens}.",
            "Notifier l'équipe CERT / Djibouti Telecom si un domaine institutionnel est visé.",
        ],
        "maritime": [
            f"Maintenir la veille sur le littoral djiboutien, Bab el-Mandeb et les câbles sous-marins {top_refs_tokens}.",
            "Corréler avec les alertes maritimes, Garde-Côtes et dépêches portuaires de Doraleh / Damerjog.",
        ],
        "terrorisme": [
            f"Évaluer le risque de débordement sur Djibouti et ses postes frontières {top_refs_tokens}.",
            "Évaluer la fiabilité STANAG et préparer un point d'alerte Chef de Service SDAT.",
        ],
        "frontalier": [
            f"Surveiller l'axe frontalier concerné ({zone_label}) et les postes Galafi / Guelileh / Loyada / Ras Doumeira {top_refs_tokens}.",
            "Rattacher les dépêches clés au Dossier d'enquête territorial actif.",
        ],
    }
    actions = actions_by_type.get(
        threat_type,
        [
            f"Vérifier et qualifier les sources primaires associées {top_refs_tokens}.",
            "Maintenir le suivi dans le Cockpit Jarvis sur les prochaines 12 heures.",
        ],
    )

    schema = JarvisConcordanceAiSchema(
        threat_assessment=assessment,
        zone_impact=zone_impact,
        cross_flux_synthesis=cross_flux,
        recommended_actions=actions,
        cited_refs=valid_refs[:8],
    )
    verified = [dict(valid_refs_index[r]) for r in schema.cited_refs if r in valid_refs_index]
    return schema, verified


def _deterministic_briefing(
    slot: str,
    briefing_date_eat: str,
    window_hours: int,
    concordances: List[Dict[str, Any]],
    valid_refs_index: Dict[str, Dict[str, Any]],
) -> Tuple[JarvisBriefingAiSchema, List[Dict[str, Any]]]:
    slot_lbl = {"midday": "Mi-Journée (12h)", "evening": "Soirée"}.get(slot, "Manuel")
    active = [c for c in concordances if c.get("status", "active") != "dismissed"]

    cited: List[str] = []
    seen: Set[str] = set()
    brief_parts: List[str] = []
    watchpoints: List[str] = []
    prio_zones: List[str] = []

    for c in active[:5]:
        zlab = str(c.get("zone_label") or c.get("zone_id") or "")
        if zlab and zlab not in prio_zones:
            prio_zones.append(zlab)
        crefs = [r for r in (c.get("source_refs") or []) if r in valid_refs_index]
        ref_str = " ".join(f"[{r}]" for r in crefs[:2])
        for r in crefs[:2]:
            if r not in seen:
                seen.add(r)
                cited.append(r)
        brief_parts.append(
            f"- [{c['severity'].upper()} {c['threat_score']}/100] {zlab} : {c['title'][:120]} {ref_str}".strip()
        )
        if c["threat_score"] >= 55 or len(watchpoints) < 3:
            watchpoints.append(
                f"Suivre {zlab} ({c['threat_type']}, score {c['threat_score']}/100) {ref_str}".strip()
            )

    if not active:
        headline = f"Briefing Jarvis {slot_lbl} ({briefing_date_eat}) — Veille nominale ({window_hours}h)"
        exec_brief = (
            f"Aucune concordance multi-sources critique ou élevée active sur les dernières {window_hours}h. "
            "Maintien de la veille déterministe sur Djibouti (Cercle 1), les frontières (Cercle 2) et la périphérie (Cercle 3)."
        )
        watchpoints = ["Poursuivre la surveillance du territoire djiboutien, des postes frontières, de Bab el-Mandeb et de la surface .dj."]
    else:
        crit_cnt = sum(1 for c in active if c.get("severity") == "critical")
        headline = (
            f"Briefing Jarvis {slot_lbl} ({briefing_date_eat}) — "
            f"{len(active)} concordance(s), {crit_cnt} critique(s)"
        )
        exec_brief = (
            f"Synthèse déterministe Stage A sur {window_hours}h ({len(active)} concordance(s) active(s)) :\n"
            + "\n".join(brief_parts)
        )

    schema = JarvisBriefingAiSchema(
        headline=headline,
        executive_brief=exec_brief,
        priority_zones=prio_zones[:5],
        watchpoints_next_12h=watchpoints[:5],
        cited_refs=cited[:10],
    )
    verified = [dict(valid_refs_index[r]) for r in schema.cited_refs if r in valid_refs_index]
    return schema, verified


def _deterministic_query_answer(
    question: str,
    zone_filter: str,
    window_hours: int,
    concordances: List[Dict[str, Any]],
    valid_refs_index: Dict[str, Dict[str, Any]],
) -> Tuple[JarvisQueryAiSchema, List[Dict[str, Any]]]:
    q_tokens = extract_semantic_tokens(question)
    scored_concs: List[Tuple[int, Dict[str, Any]]] = []
    for c in concordances:
        blob = f"{c.get('zone_label', '')} {c.get('title', '')} {c.get('summary_deterministic', '')} {' '.join(c.get('entities') or [])}"
        ctoks = extract_semantic_tokens(blob)
        overlap = len(q_tokens & ctoks)
        scored_concs.append((overlap * 100 + int(c.get("threat_score") or 0), c))
    scored_concs.sort(key=lambda x: x[0], reverse=True)

    selected_concs = [c for _, c in scored_concs[:4]]
    cited: List[str] = []
    seen: Set[str] = set()
    findings: List[str] = []

    for c in selected_concs:
        crefs = [r for r in (c.get("source_refs") or []) if r in valid_refs_index]
        ref_str = " ".join(f"[{r}]" for r in crefs[:2])
        for r in crefs[:2]:
            if r not in seen:
                seen.add(r)
                cited.append(r)
        findings.append(
            f"[{c['severity'].upper()} {c['threat_score']}/100 · {c['zone_label']}] {c['title'][:130]} {ref_str}".strip()
        )

    # Compléter avec les sources SQLite directement pertinentes si peu de concordances
    if len(findings) < 3 and valid_refs_index:
        scored_refs: List[Tuple[int, str, Dict[str, Any]]] = []
        for ref_id, info in valid_refs_index.items():
            rtoks = extract_semantic_tokens(f"{info.get('title', '')} {info.get('source_name', '')}")
            scored_refs.append((len(q_tokens & rtoks), ref_id, info))
        scored_refs.sort(key=lambda x: (x[0], x[2].get("published_at", "")), reverse=True)
        for _, ref_id, info in scored_refs[:4]:
            if ref_id not in seen:
                seen.add(ref_id)
                cited.append(ref_id)
            findings.append(f"[{ref_id}] {info['source_name']} : {info['title'][:120]}")
            if len(findings) >= 5:
                break

    if findings:
        answer = (
            f"Synthèse déterministe Stage A (périmètre {zone_filter}, {window_hours}h) pour « {question[:140]} » : "
            f"{len(selected_concs)} concordance(s) et {len(cited)} source(s) vérifiée(s) recensée(s). "
            + " ".join(findings[:2])
        )
    else:
        answer = (
            f"Aucun signal ou concordance correspondant dans la fenêtre {window_hours}h "
            f"(périmètre {zone_filter}) pour la question posée."
        )

    schema = JarvisQueryAiSchema(
        answer=answer,
        key_findings=findings[:5],
        confidence_note=(
            f"Mode extractif déterministe Stage A (0 token LLM) sur les flux SQLite des dernières {window_hours}h."
        ),
        cited_refs=cited[:10],
    )
    verified = [dict(valid_refs_index[r]) for r in schema.cited_refs if r in valid_refs_index]
    return schema, verified


# ---------------------------------------------------------------------------
# CONCORDANCE STAGE B (`analyze_concordance`)
# ---------------------------------------------------------------------------

def _build_concordance_prompts(
    conc: Dict[str, Any],
    valid_refs_index: Dict[str, Dict[str, Any]],
    max_prompt_chars: int,
) -> Tuple[str, str]:
    zcfg = DJIBOUTI_THREAT_ZONES.get(str(conc.get("zone_id") or ""), {})
    ring = int(zcfg.get("ring", 3))
    ring_label = str(zcfg.get("ring_label", "Périphérie"))

    system_prompt = (
        "Tu es Jarvis, copilote d'analyse du renseignement opérationnel de la SDAT (Police Nationale de Djibouti). "
        "DJIBOUTI EST LE PILIER ET LE CENTRE DE TON ANALYSE. "
        "Analyse cette concordance de façon strictement factuelle, sobre et directement exploitable en français : "
        "1) Pour un signal Cercle 1 (Djibouti National / Ports & Bases / Cyber .dj), évalue l'enjeu direct pour la sécurité intérieure, les douanes, l'ordre public, les infrastructures vitales ou les domaines .dj. "
        "2) Pour un signal Cercle 2 (Frontières) ou Cercle 3 (Périphérie régionale), explique explicitement l'impact potentiel ou le risque de débordement sur Djibouti (postes Galafi, Guelileh, Loyada, Ras Doumeira, littoral Obock/Tadjourah, Bab el-Mandeb, câbles sous-marins, flux migratoires ou contrebande) et les mesures préventives SDAT. "
        "RÈGLE CRITIQUE DE TRAÇABILITÉ : cite UNIQUEMENT les identifiants exacts fournis entre crochets [type:ID] "
        "(ex: [article:12], [fb_post:4], [ioc:3], [surface:2]). N'invente jamais de référence."
    )
    lines = [
        f"Périmètre : Cercle {ring} ({ring_label}) — {conc['zone_label']} ({conc['zone_id']})",
        f"Score déterministe : {conc['threat_score']}/100 ({conc['severity']}) — Type : {conc['threat_type']}",
        f"Flux croisés : {', '.join(conc.get('flux_types') or [])}",
        f"Entités détectées : {', '.join(conc.get('entities') or []) or 'aucune'}",
        f"Synthèse initiale : {conc.get('summary_deterministic', '')}",
        "",
        "Sources vérifiées en base :",
    ]
    for ref_id in conc.get("source_refs") or []:
        info = valid_refs_index.get(ref_id)
        if not info:
            continue
        lines.append(
            f"- [{ref_id}] ({info['source_name']} · {info['published_at']}) {info['title']}"
        )
    user_prompt = "\n".join(lines)[: max(800, int(max_prompt_chars))]
    return system_prompt, user_prompt


def _check_independent_corroboration_for_refs(
    conn: sqlite3.Connection,
    source_refs: List[str],
    valid_refs_index: Dict[str, Dict[str, Any]],
) -> Tuple[int, bool]:
    """
    Calcule `(distinct_sources_count, has_independent_critical_cyber)` depuis SQLite
    en appliquant la règle d'anti-auto-corroboration (`cyber_iocs.article_id` et `ARTICLE-{id}:`).
    """
    present_articles = {
        int(r.split(":", 1)[1])
        for r in source_refs
        if r.startswith("article:") and r.split(":", 1)[1].isdigit()
    }
    derived_parent: Dict[str, int] = {}
    has_indep_crit_cyber = False

    ioc_ids = [
        int(r.split(":", 1)[1])
        for r in source_refs
        if r.startswith("ioc:") and r.split(":", 1)[1].isdigit()
    ]
    if ioc_ids:
        ph = ",".join("?" for _ in ioc_ids)
        for row in conn.execute(
            f"SELECT id, article_id FROM cyber_iocs WHERE id IN ({ph})", ioc_ids
        ).fetchall():
            if row["article_id"] is not None:
                derived_parent[f"ioc:{int(row['id'])}"] = int(row["article_id"])

    surf_ids = [
        int(r.split(":", 1)[1])
        for r in source_refs
        if r.startswith("surface:") and r.split(":", 1)[1].isdigit()
    ]
    if surf_ids:
        ph = ",".join("?" for _ in surf_ids)
        for row in conn.execute(
            f"SELECT id, alert_type, indicator, severity FROM cyber_surface_alerts WHERE id IN ({ph})",
            surf_ids,
        ).fetchall():
            atype = (row["alert_type"] or "").strip()
            sev = (row["severity"] or "").strip().lower()
            if atype == "crt_lookalike" and sev == "critical":
                has_indep_crit_cyber = True
            if atype == "threat_claim":
                m = re.match(r"^ARTICLE-(\d+):", str(row["indicator"] or ""), re.IGNORECASE)
                if m:
                    derived_parent[f"surface:{int(row['id'])}"] = int(m.group(1))

    adv_ids = [
        int(r.split(":", 1)[1])
        for r in source_refs
        if r.startswith("advisory:") and r.split(":", 1)[1].isdigit()
    ]
    if adv_ids:
        ph = ",".join("?" for _ in adv_ids)
        for row in conn.execute(
            f"SELECT id, is_kev, matched_techs_json FROM cyber_advisories WHERE id IN ({ph})",
            adv_ids,
        ).fetchall():
            if int(row["is_kev"] or 0) == 1 and (row["matched_techs_json"] or "[]") != "[]":
                has_indep_crit_cyber = True

    tf_ids = [
        int(r.split(":", 1)[1])
        for r in source_refs
        if r.startswith("threat_feed:") and r.split(":", 1)[1].isdigit()
    ]
    if tf_ids:
        ph = ",".join("?" for _ in tf_ids)
        for row in conn.execute(
            f"SELECT id, is_regional, severity FROM cyber_threat_feeds WHERE id IN ({ph})",
            tf_ids,
        ).fetchall():
            if int(row["is_regional"] or 0) == 1 and (row["severity"] or "").strip().lower() == "critical":
                has_indep_crit_cyber = True

    origin_sources: Set[str] = set()
    for ref in source_refs:
        if ref in derived_parent:
            pid = derived_parent[ref]
            parent_ref = f"article:{pid}"
            if parent_ref in valid_refs_index:
                origin_sources.add(
                    f"art:{valid_refs_index[parent_ref]['source_name'].strip().casefold()}"
                )
            elif pid in present_articles:
                origin_sources.add(f"art_id:{pid}")
            else:
                origin_sources.add(f"derived_art:{pid}")
        elif ref in valid_refs_index:
            info = valid_refs_index[ref]
            origin_sources.add(
                f"{info['source_type']}:{str(info.get('source_name') or ref).strip().casefold()}"
            )

    return len(origin_sources), has_indep_crit_cyber


async def analyze_concordance(
    concordance_key: str,
    *,
    force_refresh: bool = False,
    is_auto: bool = False,
) -> Dict[str, Any]:
    """
    Analyse Stage B d'une concordance (avec cache `state_hash`, gating auto critique,
    verrou `_JARVIS_BUDGET_LOCK` hors connexion SQLite, scrubbing citations et repli déterministe).
    """
    global _IN_FLIGHT_CALLS, _IN_FLIGHT_COST_USD

    call_type = "critical_concordance" if is_auto else "manual_concordance"
    reserved_est = 0.0

    # Étape 1 : lecture contexte + cache + contrôle budget/cooldown dans transaction SQLite courte
    async with _JARVIS_BUDGET_LOCK:
        with get_db_connection() as conn:
            row = conn.execute(
                "SELECT * FROM jarvis_concordances WHERE concordance_key = ?",
                (concordance_key,),
            ).fetchone()
            if not row:
                raise LookupError(f"Concordance '{concordance_key}' introuvable.")

            conc = {
                "concordance_key": row["concordance_key"],
                "zone_id": row["zone_id"],
                "zone_label": row["zone_label"],
                "threat_type": row["threat_type"],
                "severity": row["severity"],
                "threat_score": int(row["threat_score"]),
                "title": row["title"],
                "summary_deterministic": row["summary_deterministic"],
                "source_refs": _safe_json_loads(row["source_refs_json"], []),
                "flux_types": _safe_json_loads(row["flux_types_json"], []),
                "entities": _safe_json_loads(row["entities_json"], []),
                "geo_points": _safe_json_loads(row["geo_points_json"], []),
                "state_hash": row["state_hash"],
                "llm_analyzed": bool(row["llm_analyzed"]),
                "llm_state_hash": row["llm_state_hash"] or "",
                "status": row["status"],
                "first_seen_at": row["first_seen_at"],
                "last_seen_at": row["last_seen_at"],
            }
            valid_refs_index = load_valid_source_refs(conn, conc["source_refs"])

            # Hit cache si state_hash identique et !force_refresh
            if (
                conc["llm_analyzed"]
                and conc["llm_state_hash"] == conc["state_hash"]
                and row["ai_analysis_json"]
                and not force_refresh
            ):
                cached_raw = _safe_json_loads(row["ai_analysis_json"], None)
                if isinstance(cached_raw, dict):
                    try:
                        parsed_cached = JarvisConcordanceAiSchema.model_validate(cached_raw)
                        cleaned_cached, verified_cached, stripped_cnt = verify_and_scrub_jarvis_citations(
                            parsed_cached, valid_refs_index
                        )
                        ai_cfg = _resolve_ai_config()
                        return {
                            "concordance_key": concordance_key,
                            "llm_used": True,
                            "cached": True,
                            "fallback_reason": None,
                            "provider": str(ai_cfg.get("provider") or "openai_compat"),
                            "model": _active_model_name(ai_cfg),
                            "stripped_citations_count": stripped_cnt,
                            "analysis": cleaned_cached.model_dump(),
                            "verified_sources": verified_cached,
                        }
                    except Exception:
                        pass

            # Gating spécifique déclenchement auto critique
            jcfg = get_jarvis_settings(conn)
            if is_auto:
                if not bool(jcfg.get("auto_analyze_critical", True)):
                    det_schema, det_sources = _deterministic_concordance_analysis(conc, valid_refs_index)
                    ai_cfg = _resolve_ai_config()
                    return {
                        "concordance_key": concordance_key,
                        "llm_used": False,
                        "cached": False,
                        "fallback_reason": "cooldown",
                        "provider": str(ai_cfg.get("provider") or "disabled"),
                        "model": _active_model_name(ai_cfg),
                        "stripped_citations_count": 0,
                        "analysis": det_schema.model_dump(),
                        "verified_sources": det_sources,
                    }
                if conc["threat_score"] < int(jcfg.get("auto_trigger_threshold", 75)):
                    det_schema, det_sources = _deterministic_concordance_analysis(conc, valid_refs_index)
                    ai_cfg = _resolve_ai_config()
                    return {
                        "concordance_key": concordance_key,
                        "llm_used": False,
                        "cached": False,
                        "fallback_reason": "below_threshold",
                        "provider": str(ai_cfg.get("provider") or "disabled"),
                        "model": _active_model_name(ai_cfg),
                        "stripped_citations_count": 0,
                        "analysis": det_schema.model_dump(),
                        "verified_sources": det_sources,
                    }
                distinct_srcs, has_indep_cyber = _check_independent_corroboration_for_refs(
                    conn, conc["source_refs"], valid_refs_index
                )
                if distinct_srcs < 2 and not has_indep_cyber:
                    det_schema, det_sources = _deterministic_concordance_analysis(conc, valid_refs_index)
                    ai_cfg = _resolve_ai_config()
                    return {
                        "concordance_key": concordance_key,
                        "llm_used": False,
                        "cached": False,
                        "fallback_reason": "insufficient_corroboration",
                        "provider": str(ai_cfg.get("provider") or "disabled"),
                        "model": _active_model_name(ai_cfg),
                        "stripped_citations_count": 0,
                        "analysis": det_schema.model_dump(),
                        "verified_sources": det_sources,
                    }

            allowed, block_reason, jcfg, budget = _check_llm_eligibility(
                conn, call_type=call_type, is_auto=is_auto
            )
            if not allowed:
                det_schema, det_sources = _deterministic_concordance_analysis(conc, valid_refs_index)
                return {
                    "concordance_key": concordance_key,
                    "llm_used": False,
                    "cached": False,
                    "fallback_reason": block_reason,
                    "provider": budget["provider"],
                    "model": budget["model"],
                    "stripped_citations_count": 0,
                    "analysis": det_schema.model_dump(),
                    "verified_sources": det_sources,
                }

            # Réservation en vol (connexion SQLite fermée immédiatement après)
            reserved_est = 0.002
            _IN_FLIGHT_CALLS += 1
            _IN_FLIGHT_COST_USD += reserved_est

    # Étape 2 : appel LLM hors de toute connexion SQLite
    try:
        sys_prompt, usr_prompt = _build_concordance_prompts(
            conc, valid_refs_index, int(jcfg.get("max_prompt_chars", 9500))
        )
        raw_model, usage_meta = await _invoke_llm_with_usage(
            sys_prompt, usr_prompt, JarvisConcordanceAiSchema
        )
        validated_model = JarvisConcordanceAiSchema.model_validate(raw_model.model_dump())
        cleaned_model, verified_sources, stripped_cnt = verify_and_scrub_jarvis_citations(
            validated_model, valid_refs_index
        )

        in_tok = int(usage_meta.get("input_tokens") or 0)
        out_tok = int(usage_meta.get("output_tokens") or 0)
        provider = str(usage_meta.get("provider") or budget["provider"])
        model = str(usage_meta.get("model") or budget["model"])
        est_cost = _compute_cost_usd(in_tok, out_tok, jcfg)

        # Étape 3 : enregistrement résultat + ledger dans transaction courte sous verrou
        async with _JARVIS_BUDGET_LOCK:
            with get_db_connection() as conn:
                conn.execute(
                    """
                    UPDATE jarvis_concordances
                    SET ai_analysis_json = ?,
                        llm_analyzed = 1,
                        llm_state_hash = ?,
                        updated_at = ?
                    WHERE concordance_key = ?
                    """,
                    (
                        json.dumps(cleaned_model.model_dump(), ensure_ascii=False),
                        conc["state_hash"],
                        utc_now_iso(),
                        concordance_key,
                    ),
                )
                _record_ledger_entry(
                    conn,
                    call_type=call_type,
                    cache_key=concordance_key,
                    provider=provider,
                    model=model,
                    input_tokens=in_tok,
                    output_tokens=out_tok,
                    est_cost_usd=est_cost,
                    is_auto=is_auto,
                    status="ok",
                )
                conn.commit()

        return {
            "concordance_key": concordance_key,
            "llm_used": True,
            "cached": False,
            "fallback_reason": None,
            "provider": provider,
            "model": model,
            "stripped_citations_count": stripped_cnt,
            "analysis": cleaned_model.model_dump(),
            "verified_sources": verified_sources,
        }
    except Exception as exc:
        logger.warning("Repli déterministe sur concordance %s (%s): %s", concordance_key, type(exc).__name__, exc)
        det_schema, det_sources = _deterministic_concordance_analysis(conc, valid_refs_index)
        return {
            "concordance_key": concordance_key,
            "llm_used": False,
            "cached": False,
            "fallback_reason": "provider_error",
            "provider": budget["provider"],
            "model": budget["model"],
            "stripped_citations_count": 0,
            "analysis": det_schema.model_dump(),
            "verified_sources": det_sources,
        }
    finally:
        async with _JARVIS_BUDGET_LOCK:
            _IN_FLIGHT_CALLS = max(0, _IN_FLIGHT_CALLS - 1)
            _IN_FLIGHT_COST_USD = max(0.0, round(_IN_FLIGHT_COST_USD - reserved_est, 6))


# ---------------------------------------------------------------------------
# BRIEFINGS PROACTIFS PRÉ-REVUE (`generate_briefing`)
# ---------------------------------------------------------------------------

def _build_briefing_prompts(
    slot: str,
    briefing_date_eat: str,
    window_hours: int,
    concordances: List[Dict[str, Any]],
    valid_refs_index: Dict[str, Dict[str, Any]],
    max_prompt_chars: int,
) -> Tuple[str, str]:
    slot_lbl = {"midday": "Mi-Journée (12h EAT)", "evening": "Soirée (EAT)"}.get(slot, "Revue manuelle")
    system_prompt = (
        "Tu es Jarvis, copilote d'état-major de la SDAT (Police Nationale de Djibouti). "
        f"Rédige le briefing pré-revue « {slot_lbl} » en français opérationnel sobre et précis, CENTRÉ SUR DJIBOUTI. "
        "Structure impérativement la synthèse en 3 priorités : "
        "1) Territoire National Djibouti (sécurité intérieure, douanes, ports/bases, cyber .dj, SOCMINT) ; "
        "2) Frontières Immédiates (Galafi/Éthiopie, Loyada/Somalie, Ras Doumeira/Érythrée) ; "
        "3) Périphérie & Prévention des Débordements (Bab el-Mandeb, Mer Rouge, Yémen, trafics). "
        "RÈGLE CRITIQUE : cite UNIQUEMENT les références exactes présentes dans le contexte sous la forme [type:ID]."
    )
    lines = [
        f"Date EAT : {briefing_date_eat} · Créneau : {slot_lbl} · Fenêtre : {window_hours}h",
        f"Nombre de concordances actives : {len(concordances)}",
        "",
        "Concordances prioritaires :",
    ]
    for c in concordances[:10]:
        refs_str = " ".join(f"[{r}]" for r in (c.get("source_refs") or [])[:4] if r in valid_refs_index)
        lines.append(
            f"- ({c['severity'].upper()} {c['threat_score']}/100 · {c['zone_label']}) {c['title']} {refs_str}".strip()
        )
        lines.append(f"  Résumé Stage A : {c.get('summary_deterministic', '')[:260]}")

    lines.append("")
    lines.append("Détail des sources vérifiées :")
    for ref_id, info in list(valid_refs_index.items())[:25]:
        lines.append(f"- [{ref_id}] ({info['source_name']} · {info['published_at']}) {info['title']}")

    user_prompt = "\n".join(lines)[: max(800, int(max_prompt_chars))]
    return system_prompt, user_prompt


async def generate_briefing(
    *,
    slot: str = "manual",
    hours: int = 12,
    force_refresh: bool = False,
    is_auto: bool = False,
) -> Dict[str, Any]:
    """
    Génère ou restitue un briefing pré-revue (`midday` | `evening` | `manual`).
    Idempotence stricte par `(briefing_key, window_hours, state_hash)`.
    NOTE : `min_auto_cooldown_minutes` ne bloque JAMAIS les briefings `midday` / `evening`.
    """
    global _IN_FLIGHT_CALLS, _IN_FLIGHT_COST_USD

    if slot not in ("midday", "evening", "manual"):
        raise ValueError(f"Créneau de briefing invalide : {slot}")

    settings = get_settings()
    retention_hours = max(1, int(getattr(settings, "retention_raw_hours", 48) or 48))
    bounded_hours = max(1, min(int(hours), retention_hours))

    now_utc = datetime.now(timezone.utc).replace(microsecond=0)
    now_eat = now_utc + timedelta(hours=3)
    briefing_date_eat = now_eat.strftime("%Y-%m-%d")
    briefing_key = f"{briefing_date_eat}:{slot}"
    now_iso = now_utc.isoformat()
    raw_cutoff = utc_offset_iso(hours=retention_hours)
    window_cutoff = utc_offset_iso(hours=bounded_hours)

    # Rafraîchir Stage A (0 token) hors verrou pour capturer les flux les plus récents
    await asyncio.to_thread(run_deterministic_correlation, bounded_hours, True)

    reserved_est = 0.0
    async with _JARVIS_BUDGET_LOCK:
        with get_db_connection() as conn:
            rows = conn.execute(
                """
                SELECT * FROM jarvis_concordances
                WHERE expires_at > ? AND last_seen_at >= ? AND status != 'dismissed'
                ORDER BY threat_score DESC, last_seen_at DESC
                LIMIT 25
                """,
                (now_iso, window_cutoff),
            ).fetchall()
            concordances = [
                {
                    "concordance_key": r["concordance_key"],
                    "zone_id": r["zone_id"],
                    "zone_label": r["zone_label"],
                    "threat_type": r["threat_type"],
                    "severity": r["severity"],
                    "threat_score": int(r["threat_score"]),
                    "title": r["title"],
                    "summary_deterministic": r["summary_deterministic"],
                    "source_refs": _safe_json_loads(r["source_refs_json"], []),
                    "flux_types": _safe_json_loads(r["flux_types_json"], []),
                    "entities": _safe_json_loads(r["entities_json"], []),
                    "state_hash": r["state_hash"],
                    "status": r["status"],
                }
                for r in rows
            ]

            all_refs: List[str] = []
            for c in concordances:
                all_refs.extend(c["source_refs"])
            valid_refs_index = load_valid_source_refs(conn, all_refs)

            state_hash = hashlib.sha256(
                ("|".join(f"{c['concordance_key']}:{c['state_hash']}" for c in concordances) + f"|{bounded_hours}").encode("utf-8")
            ).hexdigest()[:24]

            # Idempotence cache (briefing_key, window_hours, state_hash)
            cached_row = conn.execute(
                """
                SELECT * FROM jarvis_briefings
                WHERE briefing_key = ?
                  AND expires_at > ?
                  AND created_at >= ?
                """,
                (briefing_key, now_iso, raw_cutoff),
            ).fetchone()

            if (
                cached_row
                and int(cached_row["window_hours"]) == bounded_hours
                and cached_row["state_hash"] == state_hash
                and not force_refresh
            ):
                pl = _safe_json_loads(cached_row["payload_json"], {})
                if isinstance(pl, dict) and pl.get("headline"):
                    cited_refs = _safe_json_loads(cached_row["source_refs_json"], pl.get("cited_refs", []))
                    verified_sources = resolve_verified_sources(conn, cited_refs)
                    return {
                        "briefing_key": briefing_key,
                        "slot": slot,
                        "briefing_date_eat": cached_row["briefing_date_eat"],
                        "window_hours": int(cached_row["window_hours"]),
                        "llm_used": bool(cached_row["llm_used"]),
                        "cached": True,
                        "fallback_reason": pl.get("fallback_reason"),
                        "provider": cached_row["provider"] or "",
                        "model": cached_row["model"] or "",
                        "stripped_citations_count": int(pl.get("stripped_citations_count") or 0),
                        "headline": pl.get("headline", ""),
                        "executive_brief": pl.get("executive_brief", ""),
                        "priority_zones": pl.get("priority_zones", []),
                        "watchpoints_next_12h": pl.get("watchpoints_next_12h", []),
                        "cited_refs": [s["ref_id"] for s in verified_sources],
                        "verified_sources": verified_sources,
                        "created_at": cached_row["created_at"],
                        "expires_at": cached_row["expires_at"],
                    }

            allowed, block_reason, jcfg, budget = _check_llm_eligibility(
                conn, call_type=f"briefing_{slot}", is_auto=is_auto
            )
            if allowed and concordances:
                reserved_est = 0.0025
                _IN_FLIGHT_CALLS += 1
                _IN_FLIGHT_COST_USD += reserved_est
            elif allowed and not concordances:
                # Pas de concordance active -> synthèse nominale déterministe (0 token inutile)
                allowed = False
                block_reason = None

    llm_used = False
    fallback_reason: Optional[str] = block_reason
    provider = budget["provider"]
    model = budget["model"]
    stripped_cnt = 0
    in_tok = 0
    out_tok = 0
    est_cost = 0.0

    try:
        if allowed:
            try:
                sys_p, usr_p = _build_briefing_prompts(
                    slot,
                    briefing_date_eat,
                    bounded_hours,
                    concordances,
                    valid_refs_index,
                    int(jcfg.get("max_prompt_chars", 9500)),
                )
                raw_model, usage_meta = await _invoke_llm_with_usage(
                    sys_p, usr_p, JarvisBriefingAiSchema
                )
                validated = JarvisBriefingAiSchema.model_validate(raw_model.model_dump())
                cleaned_schema, verified_sources, stripped_cnt = verify_and_scrub_jarvis_citations(
                    validated, valid_refs_index
                )
                llm_used = True
                fallback_reason = None
                provider = str(usage_meta.get("provider") or provider)
                model = str(usage_meta.get("model") or model)
                in_tok = int(usage_meta.get("input_tokens") or 0)
                out_tok = int(usage_meta.get("output_tokens") or 0)
                est_cost = _compute_cost_usd(in_tok, out_tok, jcfg)
            except Exception as exc:
                logger.warning("Repli déterministe briefing %s (%s): %s", briefing_key, type(exc).__name__, exc)
                cleaned_schema, verified_sources = _deterministic_briefing(
                    slot, briefing_date_eat, bounded_hours, concordances, valid_refs_index
                )
                fallback_reason = "provider_error"
        else:
            cleaned_schema, verified_sources = _deterministic_briefing(
                slot, briefing_date_eat, bounded_hours, concordances, valid_refs_index
            )

        ttl_hours = min(24, retention_hours)
        save_now = datetime.now(timezone.utc).replace(microsecond=0)
        created_at = save_now.isoformat()
        expires_at = (save_now + timedelta(hours=ttl_hours)).isoformat()

        payload_dict = {
            **cleaned_schema.model_dump(),
            "fallback_reason": fallback_reason,
            "stripped_citations_count": stripped_cnt,
        }

        async with _JARVIS_BUDGET_LOCK:
            with get_db_connection() as conn:
                conn.execute(
                    """
                    INSERT INTO jarvis_briefings (
                        briefing_key, slot, briefing_date_eat, window_hours, state_hash,
                        llm_used, provider, model, payload_json, source_refs_json,
                        created_at, expires_at
                    )
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    ON CONFLICT(briefing_key) DO UPDATE SET
                        slot = excluded.slot,
                        briefing_date_eat = excluded.briefing_date_eat,
                        window_hours = excluded.window_hours,
                        state_hash = excluded.state_hash,
                        llm_used = excluded.llm_used,
                        provider = excluded.provider,
                        model = excluded.model,
                        payload_json = excluded.payload_json,
                        source_refs_json = excluded.source_refs_json,
                        created_at = excluded.created_at,
                        expires_at = excluded.expires_at
                    """,
                    (
                        briefing_key,
                        slot,
                        briefing_date_eat,
                        bounded_hours,
                        state_hash,
                        1 if llm_used else 0,
                        provider,
                        model,
                        json.dumps(payload_dict, ensure_ascii=False),
                        json.dumps(cleaned_schema.cited_refs, ensure_ascii=False),
                        created_at,
                        expires_at,
                    ),
                )
                if llm_used:
                    _record_ledger_entry(
                        conn,
                        call_type=f"briefing_{slot}",
                        cache_key=briefing_key,
                        provider=provider,
                        model=model,
                        input_tokens=in_tok,
                        output_tokens=out_tok,
                        est_cost_usd=est_cost,
                        is_auto=is_auto,
                        status="ok",
                    )
                conn.commit()

        return {
            "briefing_key": briefing_key,
            "slot": slot,
            "briefing_date_eat": briefing_date_eat,
            "window_hours": bounded_hours,
            "llm_used": llm_used,
            "cached": False,
            "fallback_reason": fallback_reason,
            "provider": provider,
            "model": model,
            "stripped_citations_count": stripped_cnt,
            "headline": cleaned_schema.headline,
            "executive_brief": cleaned_schema.executive_brief,
            "priority_zones": cleaned_schema.priority_zones,
            "watchpoints_next_12h": cleaned_schema.watchpoints_next_12h,
            "cited_refs": cleaned_schema.cited_refs,
            "verified_sources": verified_sources,
            "created_at": created_at,
            "expires_at": expires_at,
        }
    finally:
        if reserved_est > 0:
            async with _JARVIS_BUDGET_LOCK:
                _IN_FLIGHT_CALLS = max(0, _IN_FLIGHT_CALLS - 1)
                _IN_FLIGHT_COST_USD = max(0.0, round(_IN_FLIGHT_COST_USD - reserved_est, 6))


# ---------------------------------------------------------------------------
# COPILOTE ANALYSTE (`answer_copilot_query`)
# ---------------------------------------------------------------------------

def _build_query_prompts(
    question: str,
    zone_filter: str,
    window_hours: int,
    concordances: List[Dict[str, Any]],
    valid_refs_index: Dict[str, Dict[str, Any]],
    max_prompt_chars: int,
) -> Tuple[str, str]:
    system_prompt = (
        "Tu es Jarvis, copilote d'analyse OSINT/CTI de la SDAT (Police Nationale de Djibouti). "
        "Réponds précisément et factuellement à la question de l'analyste en français, en plaçant toujours "
        "la sécurité de Djibouti, de ses frontières et de ses infrastructures vitales au centre de l'analyse "
        "(y compris pour évaluer les risques de débordement d'une crise régionale). "
        "RÈGLE CRITIQUE : cite UNIQUEMENT les références exactes fournies dans le contexte sous la forme [type:ID]. "
        "Si le contexte ne permet pas de répondre, indique-le honnêtement."
    )
    lines = [
        f"Question analyste : {question}",
        f"Périmètre : zone={zone_filter} · fenêtre={window_hours}h",
        "",
        "Concordances actives :",
    ]
    if not concordances:
        lines.append("- Aucune concordance multi-sources active sur ce périmètre.")
    for c in concordances[:8]:
        refs_str = " ".join(f"[{r}]" for r in (c.get("source_refs") or [])[:4] if r in valid_refs_index)
        lines.append(
            f"- ({c['severity'].upper()} {c['threat_score']}/100 · {c['zone_label']}) {c['title']} {refs_str}".strip()
        )
        lines.append(f"  {c.get('summary_deterministic', '')[:240]}")

    lines.append("")
    lines.append("Sources vérifiées en base :")
    for ref_id, info in list(valid_refs_index.items())[:25]:
        lines.append(f"- [{ref_id}] ({info['source_name']} · {info['published_at']}) {info['title']}")

    user_prompt = "\n".join(lines)[: max(800, int(max_prompt_chars))]
    return system_prompt, user_prompt


async def answer_copilot_query(
    question: str,
    *,
    zone_id: Optional[str] = None,
    hours: int = 24,
    force_refresh: bool = False,
) -> Dict[str, Any]:
    """
    Répond à une requête Copilote de l'analyste avec cache `query_hash`, vérification budget,
    scrubbing strict des citations et repli déterministe Stage A.
    """
    global _IN_FLIGHT_CALLS, _IN_FLIGHT_COST_USD

    settings = get_settings()
    retention_hours = max(1, int(getattr(settings, "retention_raw_hours", 48) or 48))
    bounded_hours = max(1, min(int(hours), retention_hours))

    q_clean = re.sub(r"\s+", " ", (question or "").strip())
    if len(q_clean) < 2:
        raise ValueError("La question ne peut pas être vide.")
    q_norm = q_clean.lower()

    zone_filter = (zone_id or "all").strip() or "all"
    if zone_filter != "all" and zone_filter not in DJIBOUTI_THREAT_ZONES:
        raise ValueError(f"Zone inconnue : {zone_filter}")

    # Mettre à jour Stage A (0 token) pour que le contexte inclue les flux courants
    await asyncio.to_thread(run_deterministic_correlation, bounded_hours, True)

    now_utc = datetime.now(timezone.utc).replace(microsecond=0)
    now_iso = now_utc.isoformat()
    raw_cutoff = utc_offset_iso(hours=retention_hours)
    window_cutoff = utc_offset_iso(hours=bounded_hours)

    reserved_est = 0.0
    async with _JARVIS_BUDGET_LOCK:
        with get_db_connection() as conn:
            if zone_filter == "all":
                rows = conn.execute(
                    """
                    SELECT * FROM jarvis_concordances
                    WHERE expires_at > ? AND last_seen_at >= ? AND status != 'dismissed'
                    ORDER BY threat_score DESC, last_seen_at DESC
                    LIMIT 20
                    """,
                    (now_iso, window_cutoff),
                ).fetchall()
            else:
                rows = conn.execute(
                    """
                    SELECT * FROM jarvis_concordances
                    WHERE expires_at > ? AND last_seen_at >= ? AND status != 'dismissed' AND zone_id = ?
                    ORDER BY threat_score DESC, last_seen_at DESC
                    LIMIT 20
                    """,
                    (now_iso, window_cutoff, zone_filter),
                ).fetchall()

            concordances = [
                {
                    "concordance_key": r["concordance_key"],
                    "zone_id": r["zone_id"],
                    "zone_label": r["zone_label"],
                    "threat_type": r["threat_type"],
                    "severity": r["severity"],
                    "threat_score": int(r["threat_score"]),
                    "title": r["title"],
                    "summary_deterministic": r["summary_deterministic"],
                    "source_refs": _safe_json_loads(r["source_refs_json"], []),
                    "entities": _safe_json_loads(r["entities_json"], []),
                    "state_hash": r["state_hash"],
                }
                for r in rows
            ]

            ref_pool: List[str] = []
            for c in concordances:
                ref_pool.extend(c["source_refs"])

            # Compléter avec les signaux récents pertinents du périmètre (même hors concordance)
            raw_signals = collect_multi_flux_signals(conn, hours=bounded_hours)
            for s in raw_signals:
                if zone_filter != "all" and zone_filter not in s.zones:
                    continue
                if s.ref_id not in ref_pool:
                    ref_pool.append(s.ref_id)
                if len(ref_pool) >= 60:
                    break

            valid_refs_index = load_valid_source_refs(conn, ref_pool)
            state_tokens = [f"{c['concordance_key']}:{c['state_hash']}" for c in concordances]
            state_tokens.extend(sorted(valid_refs_index.keys())[:25])
            context_state_hash = hashlib.sha256("|".join(state_tokens).encode("utf-8")).hexdigest()[:24]

            query_hash = hashlib.sha256(
                f"{q_norm}|{zone_filter}|{bounded_hours}|{context_state_hash}".encode("utf-8")
            ).hexdigest()[:32]

            cached_row = conn.execute(
                """
                SELECT * FROM jarvis_query_cache
                WHERE query_hash = ?
                  AND expires_at > ?
                  AND created_at >= ?
                """,
                (query_hash, now_iso, raw_cutoff),
            ).fetchone()

            if cached_row and not force_refresh:
                pl = _safe_json_loads(cached_row["payload_json"], {})
                if isinstance(pl, dict) and pl.get("answer"):
                    cited_refs = _safe_json_loads(cached_row["source_refs_json"], pl.get("cited_refs", []))
                    verified_sources = resolve_verified_sources(conn, cited_refs)
                    ai_cfg = _resolve_ai_config()
                    return {
                        "query_hash": query_hash,
                        "question": q_clean,
                        "zone_filter": zone_filter,
                        "window_hours": bounded_hours,
                        "llm_used": bool(cached_row["llm_used"]),
                        "cached": True,
                        "fallback_reason": pl.get("fallback_reason"),
                        "provider": str(pl.get("provider") or ai_cfg.get("provider") or "disabled"),
                        "model": str(pl.get("model") or _active_model_name(ai_cfg)),
                        "stripped_citations_count": int(pl.get("stripped_citations_count") or 0),
                        "answer": pl.get("answer", ""),
                        "key_findings": pl.get("key_findings", []),
                        "confidence_note": pl.get("confidence_note", ""),
                        "cited_refs": [s["ref_id"] for s in verified_sources],
                        "verified_sources": verified_sources,
                        "created_at": cached_row["created_at"],
                        "expires_at": cached_row["expires_at"],
                    }

            allowed, block_reason, jcfg, budget = _check_llm_eligibility(
                conn, call_type="analyst_query", is_auto=False
            )
            if allowed:
                reserved_est = 0.002
                _IN_FLIGHT_CALLS += 1
                _IN_FLIGHT_COST_USD += reserved_est

    llm_used = False
    fallback_reason: Optional[str] = block_reason
    provider = budget["provider"]
    model = budget["model"]
    stripped_cnt = 0
    in_tok = 0
    out_tok = 0
    est_cost = 0.0

    try:
        if allowed:
            try:
                sys_p, usr_p = _build_query_prompts(
                    q_clean,
                    zone_filter,
                    bounded_hours,
                    concordances,
                    valid_refs_index,
                    int(jcfg.get("max_prompt_chars", 9500)),
                )
                raw_model, usage_meta = await _invoke_llm_with_usage(
                    sys_p, usr_p, JarvisQueryAiSchema
                )
                validated = JarvisQueryAiSchema.model_validate(raw_model.model_dump())
                cleaned_schema, verified_sources, stripped_cnt = verify_and_scrub_jarvis_citations(
                    validated, valid_refs_index
                )
                llm_used = True
                fallback_reason = None
                provider = str(usage_meta.get("provider") or provider)
                model = str(usage_meta.get("model") or model)
                in_tok = int(usage_meta.get("input_tokens") or 0)
                out_tok = int(usage_meta.get("output_tokens") or 0)
                est_cost = _compute_cost_usd(in_tok, out_tok, jcfg)
            except Exception as exc:
                logger.warning("Repli déterministe query Jarvis (%s): %s", type(exc).__name__, exc)
                cleaned_schema, verified_sources = _deterministic_query_answer(
                    q_clean, zone_filter, bounded_hours, concordances, valid_refs_index
                )
                fallback_reason = "provider_error"
        else:
            cleaned_schema, verified_sources = _deterministic_query_answer(
                q_clean, zone_filter, bounded_hours, concordances, valid_refs_index
            )

        ttl_hours = min(12, retention_hours)
        save_now = datetime.now(timezone.utc).replace(microsecond=0)
        created_at = save_now.isoformat()
        expires_at = (save_now + timedelta(hours=ttl_hours)).isoformat()

        payload_dict = {
            **cleaned_schema.model_dump(),
            "fallback_reason": fallback_reason,
            "stripped_citations_count": stripped_cnt,
            "provider": provider,
            "model": model,
        }

        async with _JARVIS_BUDGET_LOCK:
            with get_db_connection() as conn:
                conn.execute(
                    """
                    INSERT INTO jarvis_query_cache (
                        query_hash, question_norm, zone_filter, state_hash,
                        llm_used, payload_json, source_refs_json, created_at, expires_at
                    )
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                    ON CONFLICT(query_hash) DO UPDATE SET
                        question_norm = excluded.question_norm,
                        zone_filter = excluded.zone_filter,
                        state_hash = excluded.state_hash,
                        llm_used = excluded.llm_used,
                        payload_json = excluded.payload_json,
                        source_refs_json = excluded.source_refs_json,
                        created_at = excluded.created_at,
                        expires_at = excluded.expires_at
                    """,
                    (
                        query_hash,
                        q_norm,
                        zone_filter,
                        context_state_hash,
                        1 if llm_used else 0,
                        json.dumps(payload_dict, ensure_ascii=False),
                        json.dumps(cleaned_schema.cited_refs, ensure_ascii=False),
                        created_at,
                        expires_at,
                    ),
                )
                if llm_used:
                    _record_ledger_entry(
                        conn,
                        call_type="analyst_query",
                        cache_key=query_hash,
                        provider=provider,
                        model=model,
                        input_tokens=in_tok,
                        output_tokens=out_tok,
                        est_cost_usd=est_cost,
                        is_auto=False,
                        status="ok",
                    )
                conn.commit()

        return {
            "query_hash": query_hash,
            "question": q_clean,
            "zone_filter": zone_filter,
            "window_hours": bounded_hours,
            "llm_used": llm_used,
            "cached": False,
            "fallback_reason": fallback_reason,
            "provider": provider,
            "model": model,
            "stripped_citations_count": stripped_cnt,
            "answer": cleaned_schema.answer,
            "key_findings": cleaned_schema.key_findings,
            "confidence_note": cleaned_schema.confidence_note,
            "cited_refs": cleaned_schema.cited_refs,
            "verified_sources": verified_sources,
            "created_at": created_at,
            "expires_at": expires_at,
        }
    finally:
        if reserved_est > 0:
            async with _JARVIS_BUDGET_LOCK:
                _IN_FLIGHT_CALLS = max(0, _IN_FLIGHT_CALLS - 1)
                _IN_FLIGHT_COST_USD = max(0.0, round(_IN_FLIGHT_COST_USD - reserved_est, 6))


# ---------------------------------------------------------------------------
# CYCLE DE CORRÉLATION & VUE D'ENSEMBLE (`run_correlation_cycle`, `get_overview`)
# ---------------------------------------------------------------------------

def _hydrate_concordances_from_rows(
    conn: sqlite3.Connection,
    rows: List[sqlite3.Row],
) -> List[Dict[str, Any]]:
    all_refs: List[str] = []
    parsed_rows: List[Dict[str, Any]] = []
    for r in rows:
        refs = _safe_json_loads(r["source_refs_json"], [])
        all_refs.extend(refs)
        ai_raw = _safe_json_loads(r["ai_analysis_json"], None) if r["ai_analysis_json"] else None
        zcfg = DJIBOUTI_THREAT_ZONES.get(r["zone_id"], {})
        parsed_rows.append({
            "concordance_key": r["concordance_key"],
            "zone_id": r["zone_id"],
            "zone_label": r["zone_label"],
            "ring": int(zcfg.get("ring", 3)),
            "ring_label": str(zcfg.get("ring_label", "Périphérie")),
            "threat_type": r["threat_type"],
            "severity": r["severity"],
            "threat_score": int(r["threat_score"]),
            "title": r["title"],
            "summary_deterministic": r["summary_deterministic"],
            "ai_analysis": ai_raw,
            "source_refs": refs,
            "flux_types": _safe_json_loads(r["flux_types_json"], []),
            "entities": _safe_json_loads(r["entities_json"], []),
            "geo_points": _safe_json_loads(r["geo_points_json"], []),
            "state_hash": r["state_hash"],
            "llm_analyzed": bool(r["llm_analyzed"]),
            "llm_state_hash": r["llm_state_hash"] or "",
            "status": r["status"],
            "first_seen_at": r["first_seen_at"],
            "last_seen_at": r["last_seen_at"],
            "created_at": r["created_at"],
            "updated_at": r["updated_at"],
            "expires_at": r["expires_at"],
        })

    valid_index = load_valid_source_refs(conn, all_refs)
    for item in parsed_rows:
        item["verified_sources"] = [
            dict(valid_index[ref]) for ref in item["source_refs"] if ref in valid_index
        ]
    return parsed_rows


async def run_correlation_cycle(
    *,
    hours: int = 24,
    allow_auto_llm: bool = True,
) -> Dict[str, Any]:
    """
    Exécute Stage A (0 token) puis déclenche au plus 1 analyse critique Stage B si éligible.
    """
    settings = get_settings()
    retention_hours = max(1, int(getattr(settings, "retention_raw_hours", 48) or 48))
    bounded_hours = max(1, min(int(hours), retention_hours))

    stage_a = await asyncio.to_thread(run_deterministic_correlation, bounded_hours, True)
    concordances = stage_a.get("concordances") or []

    jcfg = await asyncio.to_thread(get_jarvis_settings)
    threshold = int(jcfg.get("auto_trigger_threshold", 75))

    auto_llm_triggered = False
    llm_analyzed_key: Optional[str] = None
    fallback_reason: Optional[str] = None

    if allow_auto_llm and bool(jcfg.get("auto_analyze_critical", True)):
        eligible = [
            c
            for c in concordances
            if c.get("status", "active") == "active"
            and int(c.get("threat_score", 0)) >= threshold
            and (
                int(c.get("distinct_sources_count", 0)) >= 2
                or bool(c.get("has_independent_critical_cyber"))
            )
            and c.get("llm_state_hash", "") != c.get("state_hash", "")
        ]
        if eligible:
            eligible.sort(
                key=lambda c: (
                    int(c["threat_score"]),
                    4 - int(c.get("ring", 3)),
                    c.get("last_seen_at", ""),
                ),
                reverse=True,
            )
            top_cand = eligible[0]
            res = await analyze_concordance(top_cand["concordance_key"], force_refresh=False, is_auto=True)
            auto_llm_triggered = bool(res.get("llm_used"))
            if auto_llm_triggered:
                llm_analyzed_key = top_cand["concordance_key"]
            else:
                fallback_reason = res.get("fallback_reason")

    def _reload_state() -> Tuple[List[Dict[str, Any]], Dict[str, Any]]:
        now_iso = utc_now_iso()
        window_cutoff = utc_offset_iso(hours=bounded_hours)
        with get_db_connection() as conn:
            rows = conn.execute(
                """
                SELECT * FROM jarvis_concordances
                WHERE expires_at > ? AND last_seen_at >= ?
                ORDER BY threat_score DESC, last_seen_at DESC
                LIMIT 100
                """,
                (now_iso, window_cutoff),
            ).fetchall()
            hydrated = _hydrate_concordances_from_rows(conn, rows)
            budget = get_jarvis_budget_status(conn)
            return hydrated, budget

    hydrated_concs, budget = await asyncio.to_thread(_reload_state)
    crit_count = sum(
        1
        for c in hydrated_concs
        if c.get("status") != "dismissed" and (c.get("severity") == "critical" or c.get("threat_score", 0) >= 75)
    )

    return {
        "status": "ok",
        "window_hours": bounded_hours,
        "concordances_count": len(hydrated_concs),
        "critical_count": crit_count,
        "auto_llm_triggered": auto_llm_triggered,
        "llm_analyzed_key": llm_analyzed_key,
        "fallback_reason": fallback_reason,
        "concordances": hydrated_concs,
        "budget": budget,
    }


def _load_latest_briefings(conn: sqlite3.Connection, now_iso: str, raw_cutoff: str) -> Dict[str, Optional[Dict[str, Any]]]:
    out: Dict[str, Optional[Dict[str, Any]]] = {"midday": None, "evening": None, "manual": None}
    for slot in ("midday", "evening", "manual"):
        row = conn.execute(
            """
            SELECT * FROM jarvis_briefings
            WHERE slot = ? AND expires_at > ? AND created_at >= ?
            ORDER BY created_at DESC, id DESC
            LIMIT 1
            """,
            (slot, now_iso, raw_cutoff),
        ).fetchone()
        if not row:
            continue
        pl = _safe_json_loads(row["payload_json"], {})
        if not isinstance(pl, dict):
            continue
        cited_refs = _safe_json_loads(row["source_refs_json"], pl.get("cited_refs", []))
        verified = resolve_verified_sources(conn, cited_refs)
        out[slot] = {
            "briefing_key": row["briefing_key"],
            "slot": row["slot"],
            "briefing_date_eat": row["briefing_date_eat"],
            "window_hours": int(row["window_hours"]),
            "llm_used": bool(row["llm_used"]),
            "cached": True,
            "fallback_reason": pl.get("fallback_reason"),
            "provider": row["provider"] or "",
            "model": row["model"] or "",
            "stripped_citations_count": int(pl.get("stripped_citations_count") or 0),
            "headline": pl.get("headline", ""),
            "executive_brief": pl.get("executive_brief", ""),
            "priority_zones": pl.get("priority_zones", []),
            "watchpoints_next_12h": pl.get("watchpoints_next_12h", []),
            "cited_refs": [s["ref_id"] for s in verified],
            "verified_sources": verified,
            "created_at": row["created_at"],
            "expires_at": row["expires_at"],
        }
    return out


def get_overview(
    *,
    hours: int = 24,
    zone: str = "all",
    min_score: int = 0,
) -> Dict[str, Any]:
    """
    Vue d'ensemble Cockpit Jarvis (`0` appel LLM) :
    retourne `{ generated_at, window_hours, zones, concordances, latest_briefings, budget, settings }`.
    """
    settings = get_settings()
    retention_hours = max(1, int(getattr(settings, "retention_raw_hours", 48) or 48))
    bounded_hours = max(1, min(int(hours), retention_hours))

    now_iso = utc_now_iso()
    raw_cutoff = utc_offset_iso(hours=retention_hours)
    window_cutoff = utc_offset_iso(hours=bounded_hours)
    zone_clean = (zone or "all").strip() or "all"

    with get_db_connection() as conn:
        all_rows = conn.execute(
            """
            SELECT * FROM jarvis_concordances
            WHERE expires_at > ? AND last_seen_at >= ?
            ORDER BY threat_score DESC, last_seen_at DESC
            LIMIT 200
            """,
            (now_iso, window_cutoff),
        ).fetchall()

        all_concs = _hydrate_concordances_from_rows(conn, all_rows)
        all_concs.sort(
            key=lambda c: (
                int(c.get("threat_score", 0)),
                4 - int(c.get("ring", 3)),
                c.get("last_seen_at", ""),
            ),
            reverse=True,
        )

        # Résumé des 8 zones en 3 cercles concentriques (Djibouti en pilier #1)
        zones_summary: List[Dict[str, Any]] = []
        for zid, zcfg in DJIBOUTI_THREAT_ZONES.items():
            z_concs = [
                c
                for c in all_concs
                if c["zone_id"] == zid and c.get("status", "active") != "dismissed"
            ]
            fluxes = sorted({fx for c in z_concs for fx in (c.get("flux_types") or [])})
            latest_seen = max((c["last_seen_at"] for c in z_concs), default=None)
            zones_summary.append({
                "zone_id": zid,
                "zone_label": zcfg["zone_label"],
                "ring": int(zcfg["ring"]),
                "ring_label": str(zcfg["ring_label"]),
                "concordances_count": len(z_concs),
                "critical_count": sum(1 for c in z_concs if c.get("severity") == "critical"),
                "high_count": sum(1 for c in z_concs if c.get("severity") == "high"),
                "max_score": max((int(c.get("threat_score", 0)) for c in z_concs), default=0),
                "active_fluxes": fluxes,
                "latest_seen_at": latest_seen,
            })

        filtered = [
            c
            for c in all_concs
            if (zone_clean == "all" or c["zone_id"] == zone_clean)
            and int(c.get("threat_score", 0)) >= int(min_score)
        ]

        latest_briefings = _load_latest_briefings(conn, now_iso, raw_cutoff)
        budget = get_jarvis_budget_status(conn)
        jsettings = get_jarvis_settings(conn)

    return {
        "generated_at": now_iso,
        "window_hours": bounded_hours,
        "zones": zones_summary,
        "concordances": filtered,
        "latest_briefings": latest_briefings,
        "budget": budget,
        "settings": jsettings,
    }


def update_concordance_status(
    concordance_key: str,
    new_status: str,
    *,
    actor: str = "Admin SDAT",
    role: str = "chief",
) -> Dict[str, Any]:
    if new_status not in ("active", "acknowledged", "dismissed"):
        raise ValueError(f"Statut invalide : {new_status}")

    now_iso = utc_now_iso()
    with get_db_connection() as conn:
        cur = conn.execute(
            "UPDATE jarvis_concordances SET status = ?, updated_at = ? WHERE concordance_key = ?",
            (new_status, now_iso, concordance_key),
        )
        if cur.rowcount == 0:
            raise LookupError(f"Concordance '{concordance_key}' introuvable.")
        conn.commit()

    record_audit_event(
        actor=actor,
        role=role,
        action="jarvis_concordance_status",
        target_type="jarvis_concordance",
        target_id=concordance_key,
        detail=f"status={new_status}",
    )
    return {
        "status": "ok",
        "concordance_key": concordance_key,
        "new_status": new_status,
    }
