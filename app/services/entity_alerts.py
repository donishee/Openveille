"""
Moteur d'alertes de surveillance par cible sur Telegram / Email / Webhook (T2.2 — OpenVeille V6.2).

Fonctionnalités :
- Règles persistantes `entity_watch_rules` par cible canonique (compatible noms contenant `/`, ex. `Houthis / Ansar Allah`)
- Calcul de ligne de base 14 jours exact (`daily_activity_metrics` purgés + `articles` vivants) : immunisé contre la purge 48 h
- Corroboration multi-sources obligatoire (`min_distinct_sources >= 2` par défaut)
- Anti-spam par fenêtre `cooldown_hours` + journal `notification_log`
- Message HTML Telegram strictement conforme (`<b>`, `<i>`, `<a href>`) avec lien profond `?entity=<nom>`
"""

from __future__ import annotations

import asyncio
import html
import json
import logging
import urllib.parse
from collections import Counter
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional

from app.core.config import get_settings
from app.database import get_db_connection, utc_now_iso, utc_offset_iso
from app.services.activity_rollup import get_exact_entity_daily_counts
from app.services.notifier import _record_notification_log, dispatch_channel

logger = logging.getLogger("openveille.entity_alerts")


def _compute_entity_live_metrics(canonical_name: str) -> Dict[str, Any]:
    """Calcule les métriques 24 h + ligne de base exacte 14 j pour une cible canonique."""
    cutoff_24h = utc_offset_iso(hours=24)
    like_pat = f'%"{canonical_name}"%'

    with get_db_connection() as conn:
        meta = conn.execute(
            """
            SELECT category, color, entity_role
            FROM entity_aliases
            WHERE canonical_name = ?
            LIMIT 1
            """,
            (canonical_name,),
        ).fetchone()

        rows_24h = conn.execute(
            """
            SELECT id, title, title_fr, source_name, published_at, detected_entities_json
            FROM articles
            WHERE published_at >= ?
              AND detected_entities_json LIKE ?
            ORDER BY published_at DESC
            LIMIT 300
            """,
            (cutoff_24h, like_pat),
        ).fetchall()

    matched_24h: List[Dict[str, Any]] = []
    sources_set = set()
    co_counter: Counter = Counter()

    for r in rows_24h:
        try:
            ents = json.loads(r["detected_entities_json"] or "[]")
        except Exception:
            continue
        names = [e.get("name") for e in ents if isinstance(e, dict) and e.get("name")]
        if canonical_name not in names:
            continue
        matched_24h.append(dict(r))
        src_key = (r["source_name"] or "").strip().casefold()
        if src_key:
            sources_set.add(src_key)
        for n in set(names):
            if n != canonical_name:
                co_counter[n] += 1

    mentions_24h = len(matched_24h)
    distinct_sources = len(sources_set)

    # Ligne de base exacte sur 14 jours (purgés + vivants)
    daily_counts, observed_days = get_exact_entity_daily_counts(canonical_name, days=14)
    today_key = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    hist_values = [cnt for d, cnt in daily_counts.items() if d != today_key]

    if observed_days >= 2 and hist_values:
        # Moyenne des jours historiques réellement observés (hors jour courant)
        prior_days = max(1, min(len(hist_values), observed_days - 1))
        # Prendre les `prior_days` jours les plus récents avant aujourd'hui
        recent_hist = [daily_counts[d] for d in sorted(daily_counts.keys()) if d != today_key][-prior_days:]
        avg_daily = sum(recent_hist) / float(prior_days)
    else:
        # Phase d'amorçage (J+1) : base prudente pour éviter des faux pics sur une seule journée
        avg_daily = max(1.0, mentions_24h * 0.5)

    velocity = round(mentions_24h / max(avg_daily, 0.5), 2) if mentions_24h > 0 else 0.0

    top_articles = [
        {
            "id": a["id"],
            "title": (a.get("title_fr") or a.get("title") or "").strip(),
            "source_name": a.get("source_name") or "",
            "published_at": a.get("published_at") or "",
        }
        for a in matched_24h[:3]
    ]
    top_co = [name for name, _ in co_counter.most_common(3)]

    return {
        "canonical_name": canonical_name,
        "category": meta["category"] if meta else "Cible",
        "color": meta["color"] if meta else "#3b82f6",
        "entity_role": meta["entity_role"] if meta else "",
        "mentions_24h": mentions_24h,
        "distinct_sources": distinct_sources,
        "avg_daily_14d": round(avg_daily, 2),
        "observed_days": observed_days,
        "velocity_ratio": velocity,
        "top_articles": top_articles,
        "top_co_occurrences": top_co,
    }


def list_entity_watch_rules_sync() -> List[Dict[str, Any]]:
    with get_db_connection() as conn:
        rows = [
            dict(r)
            for r in conn.execute(
                "SELECT * FROM entity_watch_rules ORDER BY is_active DESC, canonical_name ASC"
            ).fetchall()
        ]

    out: List[Dict[str, Any]] = []
    for r in rows:
        metrics = _compute_entity_live_metrics(r["canonical_name"])
        try:
            ch_ids = json.loads(r.get("channel_ids_json") or "[]")
            if not isinstance(ch_ids, list):
                ch_ids = []
        except Exception:
            ch_ids = []

        is_surging = (
            metrics["mentions_24h"] >= int(r["min_mentions_24h"])
            and metrics["velocity_ratio"] >= float(r["min_velocity_ratio"])
            and metrics["distinct_sources"] >= int(r["min_distinct_sources"])
        )
        out.append(
            {
                "id": r["id"],
                "canonical_name": r["canonical_name"],
                "is_active": bool(r["is_active"]),
                "min_mentions_24h": int(r["min_mentions_24h"]),
                "min_velocity_ratio": float(r["min_velocity_ratio"]),
                "min_distinct_sources": int(r["min_distinct_sources"]),
                "cooldown_hours": int(r["cooldown_hours"]),
                "channel_ids": [int(x) for x in ch_ids if str(x).isdigit()],
                "last_alert_at": r.get("last_alert_at"),
                "last_peak_value": int(r.get("last_peak_value") or 0),
                "category": metrics["category"],
                "color": metrics["color"],
                "entity_role": metrics["entity_role"],
                "mentions_24h": metrics["mentions_24h"],
                "distinct_sources": metrics["distinct_sources"],
                "avg_daily_14d": metrics["avg_daily_14d"],
                "velocity_ratio": metrics["velocity_ratio"],
                "is_surging_now": is_surging,
            }
        )
    return out


def upsert_entity_watch_rule_sync(
    *,
    canonical_name: str,
    is_active: bool = True,
    min_mentions_24h: int = 4,
    min_velocity_ratio: float = 2.0,
    min_distinct_sources: int = 2,
    cooldown_hours: int = 6,
    channel_ids: Optional[List[int]] = None,
) -> Dict[str, Any]:
    clean_name = canonical_name.strip()
    now = utc_now_iso()
    ch_json = json.dumps([int(c) for c in (channel_ids or [])])

    with get_db_connection() as conn:
        conn.execute(
            """
            INSERT INTO entity_watch_rules (
                canonical_name, is_active, min_mentions_24h, min_velocity_ratio,
                min_distinct_sources, cooldown_hours, channel_ids_json, created_at, updated_at
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(canonical_name) DO UPDATE SET
                is_active = excluded.is_active,
                min_mentions_24h = excluded.min_mentions_24h,
                min_velocity_ratio = excluded.min_velocity_ratio,
                min_distinct_sources = excluded.min_distinct_sources,
                cooldown_hours = excluded.cooldown_hours,
                channel_ids_json = excluded.channel_ids_json,
                updated_at = excluded.updated_at
            """,
            (
                clean_name,
                1 if is_active else 0,
                min_mentions_24h,
                min_velocity_ratio,
                min_distinct_sources,
                cooldown_hours,
                ch_json,
                now,
                now,
            ),
        )
        row = conn.execute("SELECT * FROM entity_watch_rules WHERE canonical_name = ?", (clean_name,)).fetchone()
        conn.commit()

    return dict(row) if row else {"canonical_name": clean_name}


def delete_entity_watch_rule_sync(rule_id: int) -> bool:
    with get_db_connection() as conn:
        cur = conn.execute("DELETE FROM entity_watch_rules WHERE id = ?", (rule_id,))
        conn.commit()
        return cur.rowcount > 0


def _is_in_cooldown(last_alert_at: Optional[str], cooldown_hours: int) -> bool:
    if not last_alert_at:
        return False
    try:
        dt = datetime.fromisoformat(last_alert_at.replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return datetime.now(timezone.utc) - dt < timedelta(hours=max(1, cooldown_hours))
    except Exception:
        return False


def _format_entity_spike_messages(metrics: Dict[str, Any]) -> Dict[str, Any]:
    settings = get_settings()
    cname = metrics["canonical_name"]
    role_str = f" — {metrics['entity_role']}" if metrics.get("entity_role") else ""
    entity_link = f"{settings.app_base_url.rstrip('/')}/?entity={urllib.parse.quote(cname, safe='')}"

    subject = (
        f"🔥 [PIC CIBLE SDAT] {cname} — {metrics['mentions_24h']} mentions/24h "
        f"(×{metrics['velocity_ratio']})"
    )

    lines_tg = [
        f"🔥 <b>ALERTE PIC D'ACTIVITÉ — CIBLE SURVEILLÉE</b>",
        "",
        f"🎯 <b>{html.escape(cname)}</b> (<i>{html.escape(metrics['category'])}{html.escape(role_str)}</i>)",
        f"📊 Volume 24h : <b>{metrics['mentions_24h']} mentions</b> vs moy. 14j : {metrics['avg_daily_14d']}/j (<b>×{metrics['velocity_ratio']}</b>)",
        f"📡 Corroboration : <b>{metrics['distinct_sources']} source(s) distincte(s)</b>",
    ]
    if metrics["top_co_occurrences"]:
        co_str = ", ".join(metrics["top_co_occurrences"])
        lines_tg.append(f"🔗 Co-occurrences : <i>{html.escape(co_str)}</i>")

    if metrics["top_articles"]:
        lines_tg.append("")
        lines_tg.append("<b>Dernières dépêches :</b>")
        for art in metrics["top_articles"][:3]:
            lines_tg.append(
                f"• [{html.escape(art['source_name'])}] {html.escape(art['title'][:115])}"
            )

    lines_tg.append("")
    lines_tg.append(f'🔎 <a href="{html.escape(entity_link)}">Ouvrir la Fiche Cible sur OpenVeille</a>')
    telegram_html = "\n".join(lines_tg)

    text_body = (
        f"ALERTE PIC CIBLE SDAT : {cname}\n"
        f"Volume 24h : {metrics['mentions_24h']} (moy 14j : {metrics['avg_daily_14d']}/j, x{metrics['velocity_ratio']})\n"
        f"Sources distinctes : {metrics['distinct_sources']}\n"
        f"Lien : {entity_link}"
    )
    email_html = f"<pre>{html.escape(text_body)}</pre>"
    wh_payload = {
        "event": "OPENVEILLE_ENTITY_SPIKE",
        "canonical_name": cname,
        "category": metrics["category"],
        "mentions_24h": metrics["mentions_24h"],
        "avg_daily_14d": metrics["avg_daily_14d"],
        "velocity_ratio": metrics["velocity_ratio"],
        "distinct_sources": metrics["distinct_sources"],
        "top_co_occurrences": metrics["top_co_occurrences"],
        "top_articles": metrics["top_articles"],
        "entity_url": entity_link,
        "timestamp": utc_now_iso(),
    }
    return {
        "subject": subject,
        "text_body": text_body,
        "email_html": email_html,
        "telegram_html": telegram_html,
        "webhook_payload": wh_payload,
    }


async def evaluate_entity_watch_rules(dry_run: bool = False) -> Dict[str, Any]:
    """
    Évalue toutes les règles actives de surveillance par cible et diffuse les alertes Telegram/Email/Webhook
    si les seuils (mentions 24h, vélocité, sources distinctes) sont franchis hors période de cooldown.
    """
    with get_db_connection() as conn:
        rules = [
            dict(r)
            for r in conn.execute("SELECT * FROM entity_watch_rules WHERE is_active = 1").fetchall()
        ]
        all_channels = [
            dict(r)
            for r in conn.execute("SELECT * FROM notification_channels WHERE is_active = 1").fetchall()
        ]

    evaluated = 0
    triggered: List[Dict[str, Any]] = []
    skipped_cooldown: List[str] = []
    alerts_sent = 0

    for rule in rules:
        evaluated += 1
        cname = rule["canonical_name"]
        metrics = await asyncio.to_thread(_compute_entity_live_metrics, cname)

        meets_thresholds = (
            metrics["mentions_24h"] >= int(rule["min_mentions_24h"])
            and metrics["velocity_ratio"] >= float(rule["min_velocity_ratio"])
            and metrics["distinct_sources"] >= int(rule["min_distinct_sources"])
        )
        if not meets_thresholds:
            continue

        in_cd = _is_in_cooldown(rule.get("last_alert_at"), int(rule["cooldown_hours"]))
        if in_cd:
            skipped_cooldown.append(cname)
            continue

        triggered_item = {
            "rule_id": rule["id"],
            "canonical_name": cname,
            "mentions_24h": metrics["mentions_24h"],
            "avg_daily_14d": metrics["avg_daily_14d"],
            "velocity_ratio": metrics["velocity_ratio"],
            "distinct_sources": metrics["distinct_sources"],
            "sent_channels": 0,
        }

        if dry_run:
            triggered.append(triggered_item)
            continue

        try:
            configured_ids = set(json.loads(rule.get("channel_ids_json") or "[]"))
        except Exception:
            configured_ids = set()

        if configured_ids:
            targets = [ch for ch in all_channels if ch["id"] in configured_ids]
        else:
            targets = [ch for ch in all_channels if int(ch.get("trigger_priority") or 0) == 1]

        msgs = _format_entity_spike_messages(metrics)
        cluster_key = f"entity:{cname}"
        sent_for_rule = 0
        for ch in targets:
            ok, info = await dispatch_channel(
                ch,
                subject=msgs["subject"],
                text_body=msgs["text_body"],
                html_body=msgs["email_html"],
                telegram_html=msgs["telegram_html"],
                webhook_payload=msgs["webhook_payload"],
            )
            _record_notification_log(
                ch["id"],
                "entity_spike",
                "sent" if ok else "failed",
                cluster_key=cluster_key,
                error_msg=None if ok else info,
            )
            if ok:
                sent_for_rule += 1
                alerts_sent += 1

        if sent_for_rule > 0:
            now = utc_now_iso()
            with get_db_connection() as conn:
                conn.execute(
                    """
                    UPDATE entity_watch_rules
                    SET last_alert_at = ?, last_peak_value = ?, updated_at = ?
                    WHERE id = ?
                    """,
                    (now, metrics["mentions_24h"], now, rule["id"]),
                )
                conn.commit()

        triggered_item["sent_channels"] = sent_for_rule
        triggered.append(triggered_item)

    if alerts_sent > 0:
        logger.info(f"Alertes pics par cible : {alerts_sent} notification(s) diffusée(s) ({len(triggered)} cible(s)).")

    return {
        "dry_run": dry_run,
        "rules_evaluated": evaluated,
        "triggered_count": len(triggered),
        "alerts_sent": alerts_sent,
        "skipped_cooldown": skipped_cooldown,
        "triggered": triggered,
    }
