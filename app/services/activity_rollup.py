"""
Service de comptabilité historique anti-purge (`daily_activity_metrics` — OpenVeille V6.2).

Garantie mathématique (zéro perte, zéro double-comptage) :
- Chaque article supprimé par `purge_old_articles()` est comptabilisé UNE SEULE FOIS dans la même
  transaction SQLite juste avant `DELETE FROM articles WHERE id IN (...)`.
- Pour n'importe quelle journée `YYYY-MM-DD` (ou fenêtre 14 j / mois complet) :
    volume_exact = SUM(purged_*) [daily_activity_metrics] + COUNT(*) [articles encore vivants]
- Réutilisé par :
  * T2.2 — Alertes de pics de mentions par cible (vélocité 14 j fiable non biaisée par la purge 48 h)
  * T3.2 — Rapport mensuel d'activité SDAT (volumes mensuels exacts Word/Excel)
"""

from __future__ import annotations

import json
import sqlite3
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional, Tuple

from app.database import get_db_connection, utc_now_iso


def _article_date_key(published_at: Optional[str], created_at: Optional[str]) -> str:
    raw = (published_at or created_at or "").strip()
    if len(raw) >= 10 and raw[4] == "-" and raw[7] == "-":
        return raw[:10]
    return datetime.now(timezone.utc).strftime("%Y-%m-%d")


def record_purged_articles_metrics(conn: sqlite3.Connection, article_ids: List[int]) -> int:
    """
    Agrège les compteurs des articles sur le point d'être purgés et incrémente atomiquement
    `daily_activity_metrics` dans la connexion/transaction SQLite en cours (avant DELETE).
    """
    if not article_ids:
        return 0

    # Clé : (metric_date, dimension, dimension_key) -> [total, priority, translated, nato, validated, rejected]
    deltas: Dict[Tuple[str, str, str], List[int]] = defaultdict(lambda: [0, 0, 0, 0, 0, 0])

    def _bump(date_key: str, dim: str, key: str, is_prio: int, is_tr: int, is_nato: int, is_val: int, is_rej: int) -> None:
        if not key:
            return
        acc = deltas[(date_key, dim, key[:140])]
        acc[0] += 1
        acc[1] += is_prio
        acc[2] += is_tr
        acc[3] += is_nato
        acc[4] += is_val
        acc[5] += is_rej

    for i in range(0, len(article_ids), 400):
        batch = article_ids[i : i + 400]
        ph = ",".join("?" for _ in batch)

        # Identifier les articles ayant un tag prioritaire
        prio_ids = {
            int(r[0])
            for r in conn.execute(
                f"""
                SELECT DISTINCT at.article_id
                FROM article_tags at
                JOIN tags t ON at.tag_id = t.id
                WHERE at.article_id IN ({ph})
                  AND lower(t.name) IN ('prioritaire', 'sécurité & défense', 'sécurité maritime', 'alerte')
                """,
                batch,
            ).fetchall()
        }

        rows = conn.execute(
            f"""
            SELECT id, published_at, created_at, keyword_term, source_name, engine,
                   translation_status, reliability_score, workflow_status, detected_entities_json
            FROM articles
            WHERE id IN ({ph})
            """,
            batch,
        ).fetchall()

        for r in rows:
            aid = int(r["id"])
            dkey = _article_date_key(r["published_at"], r["created_at"])
            is_prio = 1 if aid in prio_ids else 0
            tr_status = (r["translation_status"] or "none").strip().lower()
            is_tr = 1 if tr_status in ("completed", "title_only") else 0
            is_nato = 1 if (r["reliability_score"] or "").strip() else 0
            wf = (r["workflow_status"] or "raw").strip().lower()
            is_val = 1 if wf == "validated" else 0
            is_rej = 1 if wf == "rejected" else 0

            # 1. Global
            _bump(dkey, "global", "all", is_prio, is_tr, is_nato, is_val, is_rej)
            # 2. Théâtre / Mot-clé
            theater = (r["keyword_term"] or "Général").strip()
            _bump(dkey, "theater", theater, is_prio, is_tr, is_nato, is_val, is_rej)
            # 3. Source
            src = (r["source_name"] or "Source inconnue").strip()
            _bump(dkey, "source", src, is_prio, is_tr, is_nato, is_val, is_rej)
            # 4. Moteur
            eng = (r["engine"] or "google").strip()
            _bump(dkey, "engine", eng, is_prio, is_tr, is_nato, is_val, is_rej)
            # 5. Statut traduction
            _bump(dkey, "language", tr_status, is_prio, is_tr, is_nato, is_val, is_rej)
            # 6. Workflow
            _bump(dkey, "workflow", wf, is_prio, is_tr, is_nato, is_val, is_rej)
            # 7. Entités canoniques détectées (dédupliquées par article)
            raw_ents = r["detected_entities_json"]
            if raw_ents:
                try:
                    ents = json.loads(raw_ents)
                    seen_names = set()
                    for ent in ents:
                        cname = (ent.get("name") or "").strip() if isinstance(ent, dict) else ""
                        if cname and cname not in seen_names:
                            seen_names.add(cname)
                            _bump(dkey, "entity", cname, is_prio, is_tr, is_nato, is_val, is_rej)
                except Exception:
                    pass

    if not deltas:
        return 0

    now = utc_now_iso()
    conn.executemany(
        """
        INSERT INTO daily_activity_metrics (
            metric_date, dimension, dimension_key,
            purged_total, purged_priority, purged_translated,
            purged_nato_graded, purged_validated, purged_rejected, updated_at
        )
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(metric_date, dimension, dimension_key) DO UPDATE SET
            purged_total = purged_total + excluded.purged_total,
            purged_priority = purged_priority + excluded.purged_priority,
            purged_translated = purged_translated + excluded.purged_translated,
            purged_nato_graded = purged_nato_graded + excluded.purged_nato_graded,
            purged_validated = purged_validated + excluded.purged_validated,
            purged_rejected = purged_rejected + excluded.purged_rejected,
            updated_at = excluded.updated_at
        """,
        [
            (d, dim, key, vals[0], vals[1], vals[2], vals[3], vals[4], vals[5], now)
            for (d, dim, key), vals in deltas.items()
        ],
    )
    return len(deltas)


def get_exact_entity_daily_counts(canonical_name: str, days: int = 14) -> Tuple[Dict[str, int], int]:
    """
    Calcule le nombre EXACT de mentions quotidiennes d'une cible canonique sur les `days` derniers jours
    en combinant `daily_activity_metrics` (articles purgés) + `articles` vivants (zéro double-comptage).
    Retourne `(dict{YYYY-MM-DD: count}, observed_span_days)`.
    """
    now_utc = datetime.now(timezone.utc)
    start_dt = (now_utc - timedelta(days=days - 1)).replace(hour=0, minute=0, second=0, microsecond=0)
    start_date = start_dt.strftime("%Y-%m-%d")
    start_iso = start_dt.isoformat()

    counts: Dict[str, int] = {}
    for offset in range(days):
        d = (start_dt + timedelta(days=offset)).strftime("%Y-%m-%d")
        counts[d] = 0

    with get_db_connection() as conn:
        # 1. Compteurs purgés (delta atomique)
        purged_rows = conn.execute(
            """
            SELECT metric_date, purged_total
            FROM daily_activity_metrics
            WHERE dimension = 'entity' AND dimension_key = ? AND metric_date >= ?
            """,
            (canonical_name, start_date),
        ).fetchall()
        for r in purged_rows:
            d = r["metric_date"]
            if d in counts:
                counts[d] += int(r["purged_total"] or 0)

        # 2. Articles vivants (encore en base)
        like_pat = f'%"{canonical_name}"%'
        live_rows = conn.execute(
            """
            SELECT published_at, created_at, detected_entities_json
            FROM articles
            WHERE published_at >= ?
              AND detected_entities_json LIKE ?
            """,
            (start_iso, like_pat),
        ).fetchall()
        for r in live_rows:
            try:
                ents = json.loads(r["detected_entities_json"] or "[]")
                if any(isinstance(e, dict) and e.get("name") == canonical_name for e in ents):
                    d = _article_date_key(r["published_at"], r["created_at"])
                    if d in counts:
                        counts[d] += 1
            except Exception:
                continue

        # 3. Estimer l'étendue réelle observée dans la base (évite les faux pics au jour 1)
        earliest_row = conn.execute(
            """
            SELECT MIN(d) AS min_d FROM (
                SELECT MIN(metric_date) AS d FROM daily_activity_metrics WHERE dimension = 'global'
                UNION ALL
                SELECT substr(MIN(published_at), 1, 10) AS d FROM articles
            ) WHERE d IS NOT NULL AND d != ''
            """
        ).fetchone()

    observed_days = 1
    if earliest_row and earliest_row["min_d"]:
        try:
            min_dt = datetime.strptime(earliest_row["min_d"][:10], "%Y-%m-%d").replace(tzinfo=timezone.utc)
            span = (now_utc.date() - min_dt.date()).days + 1
            observed_days = max(1, min(days, span))
        except Exception:
            observed_days = 1

    return counts, observed_days


def get_exact_daily_series(dimension: str, days: int = 14) -> List[Dict[str, Any]]:
    """Retourne les volumes journaliers exacts (`purged + live`) pour une dimension (`global`, `theater`, etc.)."""
    now_utc = datetime.now(timezone.utc)
    start_dt = (now_utc - timedelta(days=days - 1)).replace(hour=0, minute=0, second=0, microsecond=0)
    start_date = start_dt.strftime("%Y-%m-%d")
    start_iso = start_dt.isoformat()

    by_date_key: Dict[Tuple[str, str], int] = defaultdict(int)

    with get_db_connection() as conn:
        for r in conn.execute(
            """
            SELECT metric_date, dimension_key, purged_total
            FROM daily_activity_metrics
            WHERE dimension = ? AND metric_date >= ?
            """,
            (dimension, start_date),
        ).fetchall():
            by_date_key[(r["metric_date"], r["dimension_key"])] += int(r["purged_total"] or 0)

        if dimension == "global":
            for r in conn.execute(
                "SELECT substr(published_at, 1, 10) AS d, COUNT(*) AS cnt FROM articles WHERE published_at >= ? GROUP BY d",
                (start_iso,),
            ).fetchall():
                if r["d"]:
                    by_date_key[(r["d"], "all")] += int(r["cnt"] or 0)
        elif dimension == "theater":
            for r in conn.execute(
                """
                SELECT substr(published_at, 1, 10) AS d, COALESCE(keyword_term, 'Général') AS k, COUNT(*) AS cnt
                FROM articles WHERE published_at >= ? GROUP BY d, k
                """,
                (start_iso,),
            ).fetchall():
                if r["d"]:
                    by_date_key[(r["d"], r["k"])] += int(r["cnt"] or 0)
        elif dimension == "source":
            for r in conn.execute(
                """
                SELECT substr(published_at, 1, 10) AS d, COALESCE(source_name, 'Source inconnue') AS k, COUNT(*) AS cnt
                FROM articles WHERE published_at >= ? GROUP BY d, k
                """,
                (start_iso,),
            ).fetchall():
                if r["d"]:
                    by_date_key[(r["d"], r["k"])] += int(r["cnt"] or 0)

    return [
        {"date": d, "key": k, "total": cnt}
        for (d, k), cnt in sorted(by_date_key.items())
    ]


def _previous_month_str(month: str) -> str:
    year, m = int(month[:4]), int(month[5:7])
    if m == 1:
        return f"{year - 1:04d}-12"
    return f"{year:04d}-{m - 1:02d}"


def _month_bounds(month: str) -> Tuple[str, str]:
    year, m = int(month[:4]), int(month[5:7])
    start = f"{year:04d}-{m:02d}-01"
    if m == 12:
        end = f"{year + 1:04d}-01-01"
    else:
        end = f"{year:04d}-{m + 1:02d}-01"
    return start, end


def _compute_single_month_global_total(conn: sqlite3.Connection, month: str) -> int:
    m_prefix = f"{month}-%"
    purged_row = conn.execute(
        "SELECT COALESCE(SUM(purged_total), 0) FROM daily_activity_metrics WHERE dimension = 'global' AND metric_date LIKE ?",
        (m_prefix,),
    ).fetchone()
    live_row = conn.execute(
        """
        SELECT COUNT(*) FROM articles
        WHERE CASE WHEN published_at != '' THEN substr(published_at, 1, 7) ELSE substr(created_at, 1, 7) END = ?
        """,
        (month,),
    ).fetchone()
    return int(purged_row[0] or 0) + int(live_row[0] or 0)


def get_monthly_activity_summary(month: Optional[str] = None) -> Dict[str, Any]:
    """
    Agrège l'activité mensuelle EXACTE SDAT (`purged_delta` dans `daily_activity_metrics` + `articles` vivants)
    avec zéro perte post-purge 48h et zéro double-comptage (T3.2).
    """
    if not month or len(month) != 7 or month[4] != "-":
        month = datetime.now(timezone.utc).strftime("%Y-%m")
    prev_month = _previous_month_str(month)
    m_prefix = f"{month}-%"
    start_date, end_date = _month_bounds(month)

    totals = {"total": 0, "priority": 0, "translated": 0, "nato_graded": 0, "validated": 0, "rejected": 0}
    daily_map: Dict[str, Dict[str, int]] = defaultdict(lambda: {"total": 0, "priority": 0, "translated": 0})
    theaters_map: Dict[str, Dict[str, int]] = defaultdict(lambda: {"total": 0, "priority": 0})
    sources_map: Dict[str, Dict[str, int]] = defaultdict(lambda: {"total": 0, "priority": 0})
    entities_map: Dict[str, int] = defaultdict(int)
    engines_map: Dict[str, int] = defaultdict(int)
    languages_map: Dict[str, int] = defaultdict(int)

    with get_db_connection() as conn:
        # 1. Compteurs purgés (delta atomique enregistré une seule fois à la purge)
        purged_rows = conn.execute(
            """
            SELECT metric_date, dimension, dimension_key,
                   purged_total, purged_priority, purged_translated,
                   purged_nato_graded, purged_validated, purged_rejected
            FROM daily_activity_metrics
            WHERE metric_date LIKE ?
            """,
            (m_prefix,),
        ).fetchall()

        for r in purged_rows:
            dim = r["dimension"]
            key = r["dimension_key"]
            d = r["metric_date"]
            pt = int(r["purged_total"] or 0)
            pp = int(r["purged_priority"] or 0)
            ptr = int(r["purged_translated"] or 0)
            pn = int(r["purged_nato_graded"] or 0)
            pv = int(r["purged_validated"] or 0)
            pr = int(r["purged_rejected"] or 0)

            if dim == "global":
                totals["total"] += pt
                totals["priority"] += pp
                totals["translated"] += ptr
                totals["nato_graded"] += pn
                totals["validated"] += pv
                totals["rejected"] += pr
                daily_map[d]["total"] += pt
                daily_map[d]["priority"] += pp
                daily_map[d]["translated"] += ptr
            elif dim == "theater":
                theaters_map[key]["total"] += pt
                theaters_map[key]["priority"] += pp
            elif dim == "source":
                sources_map[key]["total"] += pt
                sources_map[key]["priority"] += pp
            elif dim == "entity":
                entities_map[key] += pt
            elif dim == "engine":
                engines_map[key] += pt
            elif dim == "language":
                languages_map[key] += pt

        # 2. Articles encore vivants dans le mois (strictement disjoints des articles purgés)
        prio_ids = {
            int(r[0])
            for r in conn.execute(
                """
                SELECT DISTINCT at.article_id
                FROM article_tags at
                JOIN tags t ON at.tag_id = t.id
                WHERE lower(t.name) IN ('prioritaire', 'sécurité & défense', 'sécurité maritime', 'alerte')
                """
            ).fetchall()
        }

        live_rows = conn.execute(
            """
            SELECT id, published_at, created_at, keyword_term, source_name, engine,
                   translation_status, reliability_score, workflow_status, detected_entities_json
            FROM articles
            WHERE CASE WHEN published_at != '' THEN substr(published_at, 1, 7) ELSE substr(created_at, 1, 7) END = ?
            """,
            (month,),
        ).fetchall()

        for r in live_rows:
            aid = int(r["id"])
            dkey = _article_date_key(r["published_at"], r["created_at"])
            is_prio = 1 if aid in prio_ids else 0
            tr_st = (r["translation_status"] or "none").strip().lower()
            is_tr = 1 if tr_st in ("completed", "title_only") else 0
            is_nato = 1 if (r["reliability_score"] or "").strip() else 0
            wf = (r["workflow_status"] or "raw").strip().lower()

            totals["total"] += 1
            totals["priority"] += is_prio
            totals["translated"] += is_tr
            totals["nato_graded"] += is_nato
            if wf == "validated":
                totals["validated"] += 1
            elif wf == "rejected":
                totals["rejected"] += 1

            daily_map[dkey]["total"] += 1
            daily_map[dkey]["priority"] += is_prio
            daily_map[dkey]["translated"] += is_tr

            th = (r["keyword_term"] or "Général").strip()
            theaters_map[th]["total"] += 1
            theaters_map[th]["priority"] += is_prio

            src = (r["source_name"] or "Source inconnue").strip()
            sources_map[src]["total"] += 1
            sources_map[src]["priority"] += is_prio

            engines_map[(r["engine"] or "google").strip()] += 1
            languages_map[tr_st] += 1

            if r["detected_entities_json"]:
                try:
                    ents = json.loads(r["detected_entities_json"])
                    for cname in {
                        (e.get("name") or "").strip()
                        for e in ents
                        if isinstance(e, dict) and (e.get("name") or "").strip()
                    }:
                        entities_map[cname] += 1
                except Exception:
                    pass

        # 3. Mois précédent (M vs M-1)
        prev_total = _compute_single_month_global_total(conn, prev_month)
        delta_pct = (
            round(((totals["total"] - prev_total) / prev_total) * 100.0, 1)
            if prev_total > 0
            else None
        )

        # 4. Fiabilité OTAN & santé des sources
        source_grades = {
            r["name"]: (r["reliability_grade"] or "—")
            for r in conn.execute("SELECT name, reliability_grade FROM sources").fetchall()
        }
        health_events_row = conn.execute(
            """
            SELECT
                SUM(CASE WHEN status = 'auto_healed' THEN 1 ELSE 0 END) AS auto_healed_events,
                SUM(CASE WHEN status IN ('blocked', 'circuit_open', 'degraded') THEN 1 ELSE 0 END) AS error_events
            FROM source_health_events
            WHERE substr(created_at, 1, 7) = ?
            """,
            (month,),
        ).fetchone()

        # 5. Production éditoriale & dossiers traités
        bulletins = [
            dict(r)
            for r in conn.execute(
                """
                SELECT id, ref_code, edition, edition_date, articles_count, created_at
                FROM bulletin_editions
                WHERE substr(edition_date, 1, 7) = ? OR substr(created_at, 1, 7) = ?
                ORDER BY created_at DESC
                """,
                (month, month),
            ).fetchall()
        ]
        sitreps = [
            dict(r)
            for r in conn.execute(
                """
                SELECT id, ref_code, sitrep_date_eat, period_hours, sent_channels_count, created_at
                FROM sitrep_editions
                WHERE substr(sitrep_date_eat, 1, 7) = ?
                ORDER BY sitrep_date_eat DESC
                """,
                (month,),
            ).fetchall()
        ]
        cases = [
            dict(r)
            for r in conn.execute(
                """
                SELECT c.id, c.code_ref, c.title, c.theater, c.priority, c.status, c.created_at, c.updated_at,
                       (SELECT COUNT(*) FROM case_articles ca WHERE ca.case_id = c.id) AS articles_count,
                       (SELECT COUNT(*) FROM case_notes cn WHERE cn.case_id = c.id) AS notes_count
                FROM case_files c
                WHERE substr(c.created_at, 1, 7) <= ?
                  AND (c.status != 'closed' OR substr(c.updated_at, 1, 7) = ?)
                ORDER BY c.updated_at DESC
                """,
                (month, month),
            ).fetchall()
        ]
        notifs_sent = int(
            conn.execute(
                "SELECT COUNT(*) FROM notification_log WHERE status = 'sent' AND substr(sent_at, 1, 7) = ?",
                (month,),
            ).fetchone()[0]
            or 0
        )
        audit_count = int(
            conn.execute(
                "SELECT COUNT(*) FROM audit_log WHERE substr(created_at, 1, 7) = ?",
                (month,),
            ).fetchone()[0]
            or 0
        )

    daily_series = [
        {"date": d, **vals} for d, vals in sorted(daily_map.items()) if start_date <= d < end_date
    ]
    theaters_list = sorted(
        [{"name": k, **v} for k, v in theaters_map.items()],
        key=lambda x: (-x["total"], x["name"]),
    )[:15]
    sources_list = sorted(
        [
            {"name": k, **v, "reliability_grade": source_grades.get(k, "—")}
            for k, v in sources_map.items()
        ],
        key=lambda x: (-x["total"], x["name"]),
    )[:15]
    entities_list = sorted(
        [{"name": k, "total": v} for k, v in entities_map.items()],
        key=lambda x: (-x["total"], x["name"]),
    )[:15]

    return {
        "month": month,
        "prev_month": prev_month,
        "kpis": {
            **totals,
            "prev_month_total": prev_total,
            "delta_pct": delta_pct,
            "bulletins_count": len(bulletins),
            "sitreps_count": len(sitreps),
            "cases_active_count": len(cases),
            "notifications_sent": notifs_sent,
            "audit_events_count": audit_count,
            "source_auto_healed_events": int(health_events_row["auto_healed_events"] or 0) if health_events_row else 0,
            "source_error_events": int(health_events_row["error_events"] or 0) if health_events_row else 0,
        },
        "daily_series": daily_series,
        "theaters": theaters_list,
        "sources": sources_list,
        "entities": entities_list,
        "engines": dict(sorted(engines_map.items(), key=lambda kv: -kv[1])),
        "languages": dict(sorted(languages_map.items(), key=lambda kv: -kv[1])),
        "bulletins": bulletins,
        "sitreps": sitreps,
        "cases": cases,
    }
