"""
Moteur de Clustering d'Événements Persistant, Détection de Signaux Faibles & Tendances (OpenVeille V6).
Remplace les 3 copier-coller de clustering ad-hoc dans main.py par un moteur unique qui :
- Tokenise en Unicode (FR/EN/AR/AM/SO) et conserve les sigles stratégiques >= 2 car. (UA, ONU, FAD, RSF, UAV, TPLF, OLA, IGAD, DPFZA)
- Combine chevauchement lexical (Jaccard) + entités nommées partagées
- Persiste les clusters dans `event_clusters` et renseigne `articles.ai_cluster_id`
- Calcule les tendances multi-jours par théâtre et détecte les signaux faibles (anomalies de vélocité)
"""

import hashlib
import json
import logging
import re
from collections import Counter, defaultdict
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Set, Tuple

from app.database import get_db_connection, utc_now_iso, utc_offset_iso

logger = logging.getLogger("openveille.clustering")

STOPWORDS = {
    "avec", "pour", "dans", "plus", "vous", "nous", "mais", "cette", "sont", "entre",
    "apres", "après", "avant", "contre", "sous", "sans", "tout", "tous", "leur", "leurs",
    "comme", "vers", "selon", "deux", "trois", "avoir", "etre", "être", "fait", "faire",
    "that", "this", "with", "from", "have", "been", "were", "will", "would", "could",
    "about", "after", "over", "into", "their", "they", "more", "than", "says", "said",
    "news", "press", "report", "update", "video", "photo", "live",
}

STRATEGIC_ACRONYMS = {
    "UA", "AU", "UN", "ONU", "FAD", "RSF", "SAF", "UAV", "USV", "IED", "RPG",
    "TPLF", "OLA", "FANO", "IGAD", "GERD", "SGTD", "DMP", "DPFZA", "AQPA", "AQAP",
    "ATMIS", "AUSSOM", "STC", "PLC", "FMI", "IMF", "USA", "UAE", "EAU", "RTD", "ADI",
}

_TOKEN_RE = re.compile(
    r"[a-zA-Z\u00C0-\u024F\u0600-\u06FF\u1200-\u137F]{2,}",
    re.UNICODE,
)


def extract_semantic_tokens(title: str) -> Set[str]:
    """Extrait les tokens significatifs d'un titre (Unicode + sigles stratégiques courts)."""
    if not title:
        return set()
    tokens: Set[str] = set()
    for raw in _TOKEN_RE.findall(title):
        upper = raw.upper()
        if upper in STRATEGIC_ACRONYMS:
            tokens.add(upper.lower())
            continue
        low = raw.casefold()
        # Conserver les mots >= 4 car. (ou >= 3 pour scripts arabe/amharique plus denses)
        is_non_latin = bool(re.search(r"[\u0600-\u06FF\u1200-\u137F]", low))
        min_len = 3 if is_non_latin else 4
        if len(low) >= min_len and low not in STOPWORDS:
            tokens.add(low)
    return tokens


def extract_entity_names(entities_json: str) -> Set[str]:
    if not entities_json:
        return set()
    try:
        items = json.loads(entities_json)
        if not isinstance(items, list):
            return set()
        return {str(e.get("name")).casefold() for e in items if isinstance(e, dict) and e.get("name")}
    except Exception:
        return set()


def _similarity_score(
    tok_a: Set[str],
    tok_b: Set[str],
    ent_a: Set[str],
    ent_b: Set[str],
) -> Tuple[float, int]:
    """Calcule un score de proximité [0..1] combinant tokens + entités partagées."""
    if not tok_a or not tok_b:
        return 0.0, 0
    common_tokens = tok_a.intersection(tok_b)
    overlap = len(common_tokens)
    union_len = len(tok_a.union(tok_b))
    jaccard = overlap / union_len if union_len else 0.0

    common_ents = ent_a.intersection(ent_b)
    ent_bonus = min(0.25, 0.12 * len(common_ents))
    return jaccard + ent_bonus, overlap


def rebuild_recent_clusters(hours: int = 72) -> Dict[str, Any]:
    """
    Regroupe les dépêches des dernières `hours` heures en événements persistants (`event_clusters`)
    et met à jour `articles.ai_cluster_id` (en O(1) ensuite pour l'API et le SITREP).
    """
    cutoff = utc_offset_iso(hours=hours)
    now_iso = utc_now_iso()

    with get_db_connection() as conn:
        rows = conn.execute(
            """
            SELECT id, title, title_fr, source_name, keyword_term, published_at, detected_entities_json
            FROM articles
            WHERE published_at >= ?
            ORDER BY published_at DESC
            LIMIT 600
            """,
            (cutoff,),
        ).fetchall()

        if not rows:
            return {"clusters_created": 0, "articles_clustered": 0}

        prepared = []
        for r in rows:
            display_title = (r["title_fr"] or r["title"] or "").strip()
            toks = extract_semantic_tokens(display_title)
            if not toks and r["title"]:
                toks = extract_semantic_tokens(r["title"])
            ents = extract_entity_names(r["detected_entities_json"] or "")
            prepared.append({
                "id": r["id"],
                "title": display_title,
                "source_name": (r["source_name"] or "Presse").strip(),
                "theater": (r["keyword_term"] or "").strip(),
                "published_at": r["published_at"] or now_iso,
                "tokens": toks,
                "entities": ents,
            })

        # Regroupement glouton déterministe sur fenêtre temporelle
        groups: List[Dict[str, Any]] = []
        for item in prepared:
            if len(item["tokens"]) < 2:
                continue

            best_group = None
            best_score = 0.0

            for g in groups:
                score, overlap = _similarity_score(
                    item["tokens"], g["rep_tokens"], item["entities"], g["rep_entities"]
                )
                # Critère robuste : soit >= 3 mots communs, soit >= 2 mots + score combiné >= 0.42
                if (overlap >= 3 and score >= 0.25) or (overlap >= 2 and score >= 0.42):
                    if score > best_score:
                        best_score = score
                        best_group = g

            if best_group is not None:
                best_group["items"].append(item)
                best_group["sources"].add(item["source_name"].lower())
                best_group["rep_entities"].update(item["entities"])
            else:
                groups.append({
                    "rep_tokens": set(item["tokens"]),
                    "rep_entities": set(item["entities"]),
                    "items": [item],
                    "sources": {item["source_name"].lower()},
                })

        # Persister les clusters multi-dépêches (>= 2 articles)
        clusters_saved = 0
        articles_clustered = 0
        active_keys: List[str] = []

        for g in groups:
            # Exiger une réelle corroboration multi-sources (>= 2 articles ET >= 2 sources distinctes)
            if len(g["items"]) < 2 or len(g["sources"]) < 2:
                continue

            # Clé stable construite à partir des top tokens triés
            top_toks = sorted(g["rep_tokens"])[:5]
            cluster_key = "evt_" + hashlib.sha1("_".join(top_toks).encode("utf-8")).hexdigest()[:12]
            active_keys.append(cluster_key)

            items_sorted = sorted(g["items"], key=lambda x: x["published_at"])
            first_seen = items_sorted[0]["published_at"]
            last_seen = items_sorted[-1]["published_at"]
            lead_title = items_sorted[-1]["title"]
            theaters = Counter(it["theater"] for it in items_sorted if it["theater"])
            main_theater = theaters.most_common(1)[0][0] if theaters else ""

            art_count = len(items_sorted)
            src_count = len(g["sources"])

            # Calcul vélocité (densité horaire sur fenêtre du cluster)
            try:
                t0 = datetime.fromisoformat(first_seen.replace("Z", "+00:00"))
                t1 = datetime.fromisoformat(last_seen.replace("Z", "+00:00"))
                span_hours = max(1.0, (t1 - t0).total_seconds() / 3600.0)
            except Exception:
                span_hours = 6.0
            velocity = round((art_count * (1 + 0.3 * src_count)) / span_hours, 2)
            # Signal faible : au moins 2 sources indépendantes mais volume encore modéré (2-4 dépêches récentes)
            is_weak = 1 if (src_count >= 2 and art_count <= 4 and velocity >= 0.4) else 0

            conn.execute(
                """
                INSERT INTO event_clusters (
                    cluster_key, title, theater, article_count, sources_count,
                    velocity_score, is_weak_signal, first_seen_at, last_seen_at, updated_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(cluster_key) DO UPDATE SET
                    title = excluded.title,
                    theater = excluded.theater,
                    article_count = excluded.article_count,
                    sources_count = excluded.sources_count,
                    velocity_score = excluded.velocity_score,
                    is_weak_signal = excluded.is_weak_signal,
                    first_seen_at = MIN(event_clusters.first_seen_at, excluded.first_seen_at),
                    last_seen_at = MAX(event_clusters.last_seen_at, excluded.last_seen_at),
                    updated_at = excluded.updated_at
                """,
                (cluster_key, lead_title, main_theater, art_count, src_count, velocity, is_weak, first_seen, last_seen, now_iso),
            )

            ids = [it["id"] for it in items_sorted]
            placeholders = ",".join("?" for _ in ids)
            conn.execute(
                f"UPDATE articles SET ai_cluster_id = ? WHERE id IN ({placeholders})",
                [cluster_key, *ids],
            )
            clusters_saved += 1
            articles_clustered += len(ids)

        # Purger les anciens clusters hors fenêtre de 10 jours et les anciens clusters mono-source
        old_cutoff = utc_offset_iso(days=10)
        conn.execute("DELETE FROM event_clusters WHERE last_seen_at < ? OR sources_count < 2", (old_cutoff,))
        conn.execute(
            "UPDATE articles SET ai_cluster_id = NULL WHERE ai_cluster_id IS NOT NULL AND ai_cluster_id NOT IN (SELECT cluster_key FROM event_clusters)"
        )
        conn.commit()

    logger.info(f"Clustering persistant achevé : {clusters_saved} cluster(s), {articles_clustered} dépêche(s) reliée(s).")
    return {"clusters_created": clusters_saved, "articles_clustered": articles_clustered}


def get_cluster_articles(cluster_key: str, exclude_article_id: int = 0) -> List[Dict[str, Any]]:
    """Retourne les dépêches appartenant à un cluster persistant donné."""
    if not cluster_key:
        return []
    with get_db_connection() as conn:
        rows = conn.execute(
            """
            SELECT id, title, title_fr, url, source_name, published_at, engine, reliability_score
            FROM articles
            WHERE ai_cluster_id = ? AND id != ?
            ORDER BY published_at DESC
            LIMIT 20
            """,
            (cluster_key, exclude_article_id),
        ).fetchall()
        return [
            {
                "id": r["id"],
                "title": r["title_fr"] or r["title"],
                "url": r["url"],
                "source_name": r["source_name"],
                "published_at": r["published_at"],
                "engine": r["engine"],
                "reliability_score": r["reliability_score"] or "",
            }
            for r in rows
        ]


def get_recent_clusters(hours: int = 24, min_sources: int = 2, limit: int = 20) -> List[Dict[str, Any]]:
    """Retourne les clusters actifs triés par corroboration et vélocité, avec leurs dépêches."""
    cutoff = utc_offset_iso(hours=hours)
    with get_db_connection() as conn:
        rows = conn.execute(
            """
            SELECT cluster_key, title, theater, summary_ai, article_count, sources_count,
                   velocity_score, is_weak_signal, first_seen_at, last_seen_at
            FROM event_clusters
            WHERE last_seen_at >= ? AND sources_count >= ?
            ORDER BY sources_count DESC, velocity_score DESC, last_seen_at DESC
            LIMIT ?
            """,
            (cutoff, min_sources, limit),
        ).fetchall()

        results = []
        for r in rows:
            item = dict(r)
            arts = conn.execute(
                """
                SELECT id, title, title_fr, url, source_name, published_at, engine, reliability_score
                FROM articles
                WHERE ai_cluster_id = ?
                ORDER BY published_at DESC
                LIMIT 12
                """,
                (item["cluster_key"],),
            ).fetchall()
            item["articles"] = [
                {
                    "id": a["id"],
                    "title": a["title_fr"] or a["title"],
                    "url": a["url"],
                    "source_name": a["source_name"],
                    "published_at": a["published_at"],
                    "engine": a["engine"],
                    "reliability_score": a["reliability_score"] or "",
                }
                for a in arts
            ]
            item["sources"] = sorted({a["source_name"] for a in arts if a["source_name"]})
            results.append(item)
        return results


def get_multiday_trends(days: int = 14) -> Dict[str, Any]:
    """
    Calcule les courbes de tendances multi-jours (par jour × théâtre) et détecte
    les signaux faibles / pics de tension anormaux (volume 24h vs moyenne glissante).
    """
    days = max(3, min(days, 60))
    now_utc = datetime.now(timezone.utc)
    cutoff = utc_offset_iso(days=days)
    cutoff_24h = utc_offset_iso(hours=24)

    with get_db_connection() as conn:
        rows = conn.execute(
            """
            SELECT published_at, COALESCE(NULLIF(trim(keyword_term), ''), 'Autre') AS theater,
                   is_bookmarked
            FROM articles
            WHERE published_at >= ?
            """,
            (cutoff,),
        ).fetchall()

        prio_rows = conn.execute(
            """
            SELECT a.published_at
            FROM articles a
            JOIN article_tags at ON a.id = at.article_id
            JOIN tags t ON at.tag_id = t.id
            WHERE a.published_at >= ?
              AND lower(t.name) IN ('prioritaire', 'sécurité & défense', 'sécurité maritime')
            """,
            (cutoff,),
        ).fetchall()

    day_keys = [(now_utc - timedelta(days=i)).strftime("%Y-%m-%d") for i in range(days - 1, -1, -1)]
    daily_total: Dict[str, int] = {d: 0 for d in day_keys}
    daily_priority: Dict[str, int] = {d: 0 for d in day_keys}
    daily_by_theater: Dict[str, Dict[str, int]] = {d: defaultdict(int) for d in day_keys}
    theater_totals: Counter = Counter()
    theater_24h: Counter = Counter()

    for r in rows:
        pub = r["published_at"] or ""
        dkey = pub[:10]
        th = r["theater"]
        if dkey in daily_total:
            daily_total[dkey] += 1
            daily_by_theater[dkey][th] += 1
            theater_totals[th] += 1
        if pub >= cutoff_24h:
            theater_24h[th] += 1

    for pr in prio_rows:
        dkey = (pr["published_at"] or "")[:10]
        if dkey in daily_priority:
            daily_priority[dkey] += 1

    top_theaters = [t for t, _ in theater_totals.most_common(6)]
    series = []
    for d in day_keys:
        point: Dict[str, Any] = {
            "date": d,
            "total": daily_total[d],
            "priority": daily_priority[d],
        }
        for th in top_theaters:
            point[th] = daily_by_theater[d].get(th, 0)
        series.append(point)

    # Détection d'anomalies / signaux faibles par théâtre
    weak_signals = []
    for th, tot in theater_totals.items():
        avg_day = tot / max(days, 1)
        vol_24h = theater_24h.get(th, 0)
        ratio = round(vol_24h / max(avg_day, 0.5), 2)
        if vol_24h >= 2 and ratio >= 1.75:
            weak_signals.append({
                "theater": th,
                "volume_24h": vol_24h,
                "avg_daily": round(avg_day, 2),
                "acceleration_ratio": ratio,
                "severity": "high" if ratio >= 2.5 else "medium",
            })
    weak_signals.sort(key=lambda x: -x["acceleration_ratio"])

    return {
        "days": days,
        "top_theaters": top_theaters,
        "series": series,
        "weak_signals": weak_signals[:8],
    }
