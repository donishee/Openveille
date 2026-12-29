"""
OpenVeille V9.5 — Ordonnanceur léger dédié « Mode Jarvis ».

Exécute périodiquement :
1. Le moteur Stage A (`run_correlation_cycle(hours=24, allow_auto_llm=True)`) :
   0 token LLM hors seuils critiques configurés.
2. Les briefings proactifs pré-revue (`midday` à `midday_hour_eat` = 11h EAT,
   `evening` à `evening_hour_eat` = 18h EAT) avec idempotence journalière stricte
   sur `(briefing_date_eat, slot)`.

Isolé de `app/services/ai_analysis_modules.py` afin de préserver l'invariant AST
`test_app_main_has_zero_background_jobs_for_r1_to_r5`.
"""

from __future__ import annotations

import asyncio
import logging
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, Optional

from app.database import get_db_connection, utc_now_iso
from app.services.jarvis_engine import (
    generate_briefing,
    get_jarvis_settings,
    run_correlation_cycle,
)

logger = logging.getLogger("openveille.jarvis_scheduler")


def _slot_briefing_exists_today(briefing_key: str) -> bool:
    now_iso = utc_now_iso()
    with get_db_connection() as conn:
        row = conn.execute(
            """
            SELECT 1 FROM jarvis_briefings
            WHERE briefing_key = ?
              AND expires_at > ?
            LIMIT 1
            """,
            (briefing_key, now_iso),
        ).fetchone()
    return row is not None


async def run_jarvis_background_cycle(
    now_utc: Optional[datetime] = None,
) -> Dict[str, Any]:
    """
    Cycle périodique Jarvis (Stage A + au plus 1 auto-analyse critique + briefing pré-revue EAT).
    """
    result: Dict[str, Any] = {
        "correlation": None,
        "briefing_triggered": False,
        "briefing_slot": None,
        "errors": [],
    }

    try:
        corr_res = await run_correlation_cycle(hours=24, allow_auto_llm=True)
        result["correlation"] = {
            "concordances_count": corr_res.get("concordances_count", 0),
            "critical_count": corr_res.get("critical_count", 0),
            "auto_llm_triggered": corr_res.get("auto_llm_triggered", False),
            "llm_analyzed_key": corr_res.get("llm_analyzed_key"),
        }
    except Exception as exc:
        logger.error("Erreur cycle corrélation Jarvis : %s", exc)
        result["errors"].append(f"correlation: {exc}")

    try:
        jcfg = await asyncio.to_thread(get_jarvis_settings)
        if not bool(jcfg.get("proactive_briefings_enabled", True)):
            return result

        ref_utc = now_utc or datetime.now(timezone.utc)
        if ref_utc.tzinfo is None:
            ref_utc = ref_utc.replace(tzinfo=timezone.utc)
        now_eat = ref_utc.astimezone(timezone.utc) + timedelta(hours=3)
        eat_hour = now_eat.hour
        briefing_date_eat = now_eat.strftime("%Y-%m-%d")

        target_slot: Optional[str] = None
        if eat_hour == int(jcfg.get("midday_hour_eat", 11)):
            target_slot = "midday"
        elif eat_hour == int(jcfg.get("evening_hour_eat", 18)):
            target_slot = "evening"

        if target_slot:
            briefing_key = f"{briefing_date_eat}:{target_slot}"
            already_exists = await asyncio.to_thread(_slot_briefing_exists_today, briefing_key)
            if not already_exists:
                b_res = await generate_briefing(
                    slot=target_slot,
                    hours=12,
                    force_refresh=False,
                    is_auto=True,
                )
                result["briefing_triggered"] = True
                result["briefing_slot"] = target_slot
                result["briefing_key"] = b_res.get("briefing_key")
                result["briefing_llm_used"] = b_res.get("llm_used", False)
    except Exception as exc:
        logger.error("Erreur briefing proactif Jarvis : %s", exc)
        result["errors"].append(f"briefing: {exc}")

    return result
