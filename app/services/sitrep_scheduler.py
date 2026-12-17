"""
Ordonnanceur & générateur du SITREP Automatique du Matin à 07h00 EAT (T3.1 — OpenVeille V6.3).

Caractéristiques :
- Distinct et complémentaire de la Revue de Presse SDAT (diffusion autonome sur canaux `trigger_sitrep = 1`)
- Synthèse exécutive par IA locale si active, ou moteur extractif déterministe garanti 100 % hors-IA
- Carte tactique PNG 100 % offline (`geo_map_render.py`) envoyée sur Telegram (`sendPhoto`) et jointe par Email
- Idempotence journalière stricte sur `sitrep_date_eat` (`YYYY-MM-DD` UTC+3) : zéro doublon en cas de redémarrage
- Heure EAT dynamique lue depuis `app_settings["sitrep_schedule"]` (jamais codée en dur)
"""

from __future__ import annotations

import asyncio
import html
import json
import logging
import os
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

from jinja2 import Environment, FileSystemLoader, select_autoescape

from app.core.config import get_settings
from app.database import get_app_setting, get_db_connection, set_app_setting, utc_now_iso
from app.routers.intelligence import _build_sitrep_sync
from app.routers.sources import _get_sources_health_sync
from app.services.entity_alerts import list_entity_watch_rules_sync
from app.services.geo_engine import get_tactical_map_data
from app.services.geo_map_render import render_tactical_map_png, render_tactical_map_svg
from app.services.notifier import _record_notification_log, dispatch_channel

logger = logging.getLogger("openveille.sitrep_morning")

SITREP_SETTINGS_KEY = "sitrep_schedule"
_TEMPLATES_DIR = Path(__file__).resolve().parent.parent / "templates"
_JINJA_ENV = Environment(
    loader=FileSystemLoader(str(_TEMPLATES_DIR)),
    autoescape=select_autoescape(["html", "xml"]),
)


def get_morning_sitrep_settings() -> Dict[str, Any]:
    stored = get_app_setting(SITREP_SETTINGS_KEY)
    base = {
        "enabled": False,
        "hour_eat": 7,
        "period_hours": 24,
    }
    if isinstance(stored, dict):
        base["enabled"] = bool(stored.get("enabled", False))
        base["hour_eat"] = max(0, min(23, int(stored.get("hour_eat", 7))))
        base["period_hours"] = max(6, min(72, int(stored.get("period_hours", 24))))
    return base


def update_morning_sitrep_settings(updates: Dict[str, Any]) -> Dict[str, Any]:
    cur = get_morning_sitrep_settings()
    if "enabled" in updates and updates["enabled"] is not None:
        cur["enabled"] = bool(updates["enabled"])
    if "hour_eat" in updates and updates["hour_eat"] is not None:
        cur["hour_eat"] = max(0, min(23, int(updates["hour_eat"])))
    if "period_hours" in updates and updates["period_hours"] is not None:
        cur["period_hours"] = max(6, min(72, int(updates["period_hours"])))
    set_app_setting(SITREP_SETTINGS_KEY, cur)
    return cur


def _build_extractive_summary(
    sitrep_data: Dict[str, Any],
    target_spikes: List[Dict[str, Any]],
    sources_kpis: Dict[str, Any],
    period_hours: int,
) -> str:
    kpis = sitrep_data.get("kpis") or {}
    theaters = sorted(sitrep_data.get("theaters_pressure") or [], key=lambda x: -(x.get("count_24h") or 0))
    top_th = ", ".join(f"{t['name']} ({t['count_24h']})" for t in theaters[:4] if (t.get("count_24h") or 0) > 0)
    weak = (sitrep_data.get("trends") or {}).get("weak_signals") or []
    clusters = sitrep_data.get("clusters") or []

    lines = [
        f"Sur les {period_hours} dernières heures, la cellule a collecté {kpis.get('total_period', 0)} dépêche(s), "
        f"dont {kpis.get('priority_alerts_count', 0)} alerte(s) prioritaire(s) et {kpis.get('clusters_count', 0)} événement(s) corroboré(s) multi-sources.",
    ]
    if top_th:
        lines.append(f"Théâtres les plus actifs : {top_th}.")
    if target_spikes:
        sp_txt = ", ".join(f"{s['canonical_name']} (×{s['velocity_ratio']})" for s in target_spikes[:4])
        lines.append(f"Pics d'activité sur cibles surveillées : {sp_txt}.")
    if weak:
        ws_txt = ", ".join(f"{w['theater']} (×{w['acceleration_ratio']})" for w in weak[:3])
        lines.append(f"Signaux faibles régionaux en accélération : {ws_txt}.")
    if clusters:
        top_c = clusters[0]
        lines.append(f"Événement dominant corroboré : « {top_c.get('title', '')[:120]} » ({top_c.get('sources_count', 0)} sources).")
    if (sources_kpis.get("failing_count") or 0) > 0:
        lines.append(f"Vigilance technique : {sources_kpis['failing_count']} source(s) en panne ou coupe-circuit.")
    return "\n".join(lines)


async def generate_and_dispatch_morning_sitrep(
    *,
    force: bool = False,
    period_hours: Optional[int] = None,
    dispatch: bool = True,
) -> Dict[str, Any]:
    """Génère, archive et diffuse le SITREP Matinal SDAT (avec carte PNG offline et idempotence journalière)."""
    settings = get_settings()
    settings.ensure_directories()
    cfg = get_morning_sitrep_settings()
    hours = int(period_hours if period_hours is not None else cfg["period_hours"])

    now_utc = datetime.now(timezone.utc)
    now_eat = now_utc + timedelta(hours=3)
    sitrep_date_eat = now_eat.strftime("%Y-%m-%d")

    # Contrôle idempotence journalier (évite tout doublon sur redémarrage serveur)
    if not force:
        with get_db_connection() as conn:
            existing = conn.execute(
                "SELECT id, ref_code FROM sitrep_editions WHERE sitrep_date_eat = ?",
                (sitrep_date_eat,),
            ).fetchone()
        if existing:
            return {
                "skipped": True,
                "reason": "already_generated_today",
                "id": existing["id"],
                "ref_code": existing["ref_code"],
                "sitrep_date_eat": sitrep_date_eat,
            }

    sitrep_data = await asyncio.to_thread(_build_sitrep_sync, hours)
    map_data = await asyncio.to_thread(get_tactical_map_data, hours)
    watch_rules = await asyncio.to_thread(list_entity_watch_rules_sync)
    target_spikes = [r for r in watch_rules if r.get("is_active") and r.get("is_surging_now")]
    health_data = await asyncio.to_thread(_get_sources_health_sync)
    sources_kpis = health_data["kpis"]

    # Synthèse exécutive IA si disponible, sinon moteur extractif déterministe
    executive_summary = ""
    try:
        from app.services.ai_engine import generate_sitrep_brief_with_ai, get_ai_status

        ai_st = await get_ai_status()
        if ai_st.get("available"):
            ai_res = await generate_sitrep_brief_with_ai(sitrep_data)
            executive_summary = (ai_res.get("executive_summary") or "").strip()
    except Exception as exc:
        logger.debug(f"Synthèse IA SITREP ignorée (repli extractif) : {exc}")

    if not executive_summary:
        executive_summary = _build_extractive_summary(sitrep_data, target_spikes, sources_kpis, hours)

    ref_code = f"SITREP-{now_eat.strftime('%Y%m%d-%H%M')}"
    map_png_bytes = await asyncio.to_thread(
        render_tactical_map_png,
        map_data,
        hours=hours,
        title=f"SITREP MATINAL SDAT — {now_eat.strftime('%d/%m/%Y')} ({hours}h)",
    )
    map_svg = await asyncio.to_thread(render_tactical_map_svg, map_data, hours=hours)

    map_png_path = os.path.join(settings.bulletins_dir, f"{ref_code}_map.png")
    await asyncio.to_thread(lambda: open(map_png_path, "wb").write(map_png_bytes))

    weak_signals = (sitrep_data.get("trends") or {}).get("weak_signals") or []
    top_clusters = (sitrep_data.get("clusters") or [])[:6]
    theaters_pressure = (sitrep_data.get("theaters_pressure") or [])[:8]

    template = _JINJA_ENV.get_template("sitrep_morning_a4.html")
    html_snapshot = template.render(
        ref_code=ref_code,
        sitrep_date_eat=sitrep_date_eat,
        generated_eat=now_eat.strftime("%H:%M EAT"),
        period_hours=hours,
        kpis=sitrep_data.get("kpis") or {},
        executive_summary=executive_summary,
        map_svg=map_svg,
        weak_signals=weak_signals,
        target_spikes=target_spikes,
        theaters_pressure=theaters_pressure,
        top_clusters=top_clusters,
        sources_health=sources_kpis,
    )

    summary_payload = {
        "executive_summary": executive_summary,
        "kpis": sitrep_data.get("kpis") or {},
        "weak_signals": weak_signals,
        "target_spikes": target_spikes,
        "sources_health": sources_kpis,
        "hotspots_count": len(map_data.get("hotspots") or []),
    }

    def _save_edition() -> int:
        with get_db_connection() as conn:
            conn.execute(
                """
                INSERT INTO sitrep_editions (
                    ref_code, sitrep_date_eat, period_hours, summary_json,
                    map_png_path, html_snapshot, sent_channels_count, created_at
                )
                VALUES (?, ?, ?, ?, ?, ?, 0, ?)
                ON CONFLICT(sitrep_date_eat) DO UPDATE SET
                    ref_code = excluded.ref_code,
                    period_hours = excluded.period_hours,
                    summary_json = excluded.summary_json,
                    map_png_path = excluded.map_png_path,
                    html_snapshot = excluded.html_snapshot,
                    created_at = excluded.created_at
                """,
                (
                    ref_code,
                    sitrep_date_eat,
                    hours,
                    json.dumps(summary_payload, ensure_ascii=False),
                    map_png_path,
                    html_snapshot,
                    utc_now_iso(),
                ),
            )
            row = conn.execute("SELECT id FROM sitrep_editions WHERE sitrep_date_eat = ?", (sitrep_date_eat,)).fetchone()
            conn.commit()
            return int(row["id"])

    edition_id = await asyncio.to_thread(_save_edition)

    # Diffusion vers les canaux abonnés `trigger_sitrep = 1`
    sent_count = 0
    errors: List[str] = []
    if dispatch:
        with get_db_connection() as conn:
            channels = [
                dict(r)
                for r in conn.execute(
                    "SELECT * FROM notification_channels WHERE is_active = 1 AND COALESCE(trigger_sitrep, 0) = 1"
                ).fetchall()
            ]

        base_url = settings.app_base_url.rstrip("/")
        html_link = f"{base_url}/api/sitrep/morning/{edition_id}/html"
        subject = f"🛰️ SITREP Matinal SDAT — {now_eat.strftime('%d/%m/%Y')} ({hours}h)"

        tg_lines = [
            f"🛰️ <b>SITREP MATINAL SDAT — {html.escape(now_eat.strftime('%d/%m/%Y'))}</b>",
            f"<i>Réf. {html.escape(ref_code)} • Fenêtre {hours}h</i>",
            "",
            html.escape(executive_summary[:2600]),
        ]
        if target_spikes:
            tg_lines.append("")
            tg_lines.append("🔥 <b>Pics cibles :</b> " + ", ".join(html.escape(s["canonical_name"]) for s in target_spikes[:5]))
        if weak_signals:
            tg_lines.append("⚠️ <b>Signaux faibles :</b> " + ", ".join(f"{html.escape(w['theater'])} (×{w['acceleration_ratio']})" for w in weak_signals[:4]))
        tg_lines.append("")
        tg_lines.append(f'📄 <a href="{html.escape(html_link)}">Ouvrir le SITREP A4 complet</a>')
        telegram_html = "\n".join(tg_lines)

        caption_html = (
            f"🗺️ <b>Carte Tactique SITREP SDAT — {html.escape(now_eat.strftime('%d/%m/%Y'))}</b>\n"
            f"{map_data.get('total_geolocated_articles', 0)} dépêches géolocalisées • {len(map_data.get('hotspots') or [])} foyers"
        )
        wh_payload = {
            "event": "OPENVEILLE_MORNING_SITREP",
            "edition_id": edition_id,
            "ref_code": ref_code,
            "sitrep_date_eat": sitrep_date_eat,
            "summary": summary_payload,
            "html_url": html_link,
            "timestamp": utc_now_iso(),
        }

        for ch in channels:
            ok, info = await dispatch_channel(
                ch,
                subject=subject,
                text_body=executive_summary,
                html_body=html_snapshot,
                telegram_html=telegram_html,
                webhook_payload=wh_payload,
                image_bytes=map_png_bytes,
                image_filename=f"{ref_code}_carte.png",
                image_caption_html=caption_html,
            )
            _record_notification_log(ch["id"], "morning_sitrep", "sent" if ok else "failed", error_msg=None if ok else info)
            if ok:
                sent_count += 1
            else:
                errors.append(f"{ch['name']}: {info}")

        with get_db_connection() as conn:
            conn.execute("UPDATE sitrep_editions SET sent_channels_count = ? WHERE id = ?", (sent_count, edition_id))
            conn.commit()

    return {
        "skipped": False,
        "id": edition_id,
        "ref_code": ref_code,
        "sitrep_date_eat": sitrep_date_eat,
        "sent_channels_count": sent_count,
        "errors": errors,
        "summary": summary_payload,
    }


def list_sitrep_editions_sync(limit: int = 30) -> List[Dict[str, Any]]:
    with get_db_connection() as conn:
        rows = conn.execute(
            """
            SELECT id, ref_code, sitrep_date_eat, period_hours, summary_json,
                   map_png_path, sent_channels_count, created_at
            FROM sitrep_editions
            ORDER BY sitrep_date_eat DESC, id DESC
            LIMIT ?
            """,
            (limit,),
        ).fetchall()
    out = []
    for r in rows:
        d = dict(r)
        try:
            d["summary"] = json.loads(d.pop("summary_json") or "{}")
        except Exception:
            d["summary"] = {}
        out.append(d)
    return out


def get_sitrep_edition_sync(edition_id: int) -> Optional[Dict[str, Any]]:
    with get_db_connection() as conn:
        row = conn.execute("SELECT * FROM sitrep_editions WHERE id = ?", (edition_id,)).fetchone()
    return dict(row) if row else None


async def scheduled_morning_sitrep_check() -> None:
    """Job horaire dynamique (minute=0) vérifiant l'heure EAT configurée sans jamais la coder en dur."""
    cfg = get_morning_sitrep_settings()
    if not cfg["enabled"]:
        return
    now_eat = datetime.now(timezone.utc) + timedelta(hours=3)
    if now_eat.hour != int(cfg["hour_eat"]):
        return
    try:
        res = await generate_and_dispatch_morning_sitrep(force=False, period_hours=cfg["period_hours"], dispatch=True)
        if not res.get("skipped"):
            logger.info(f"SITREP Matinal {res['ref_code']} généré et diffusé ({res['sent_channels_count']} canal/canaux).")
    except Exception as exc:
        logger.error(f"Erreur job SITREP Matinal : {exc}")
