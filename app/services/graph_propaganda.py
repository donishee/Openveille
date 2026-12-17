"""
Moteur d'Analyse Relationnelle, « Patient Zéro » & Détection de Campagnes Coordonnées (V6.1) :
1. Graphe interactif des co-occurrences entre Cibles (Acteurs, Groupes, Lieux, Organisations).
2. Traçabilité « Patient Zéro » par cluster d'événement : identifie la source primo-émettrice
   et la chaîne chronologique de propagation.
3. Détection de campagnes de copié-collé / amplification coordonnée sur fenêtre courte (<= 6h).
4. Classement de fiabilité opérationnelle des sources (couplé au grade OTAN A..F).
"""

from __future__ import annotations

import json
import re
from collections import Counter, defaultdict
from datetime import datetime
from difflib import SequenceMatcher
from itertools import combinations
from typing import Any, Dict, List, Tuple

from app.database import get_db_connection, utc_offset_iso


def _parse_ts(iso_str: str) -> float:
    try:
        return datetime.fromisoformat((iso_str or "").replace("Z", "+00:00")).timestamp()
    except Exception:
        return 0.0


def _norm_copy_text(text: str) -> str:
    clean = re.sub(r"https?://\S+", " ", text or "")
    clean = re.sub(r"[^\w\s\u00C0-\u024F\u0600-\u06FF\u1200-\u137F]", " ", clean.lower())
    clean = re.sub(r"\s+", " ", clean).strip()
    return clean[:320]


def build_entity_relationship_graph(
    days: int = 14,
    min_weight: int = 1,
    limit_nodes: int = 32,
) -> Dict[str, Any]:
    """Construit le graphe pondéré des relations (co-occurrences) entre entités stratégiques."""
    cutoff = utc_offset_iso(days=days)
    cutoff_24h = utc_offset_iso(hours=24)

    with get_db_connection() as conn:
        rows = conn.execute(
            """
            SELECT id, published_at, detected_entities_json
            FROM articles
            WHERE published_at >= ?
              AND detected_entities_json IS NOT NULL
              AND detected_entities_json != '[]'
            ORDER BY published_at DESC
            LIMIT 1200
            """,
            (cutoff,),
        ).fetchall()

    node_meta: Dict[str, Dict[str, Any]] = {}
    node_mentions: Counter[str] = Counter()
    node_24h: Counter[str] = Counter()
    edge_weights: Counter[Tuple[str, str]] = Counter()
    edge_articles: Dict[Tuple[str, str], List[int]] = defaultdict(list)

    for r in rows:
        try:
            ents = json.loads(r["detected_entities_json"] or "[]")
        except Exception:
            continue
        uniq: Dict[str, Dict[str, Any]] = {}
        for e in ents:
            name = (e.get("name") or "").strip()
            if not name:
                continue
            uniq[name] = e
            if name not in node_meta:
                node_meta[name] = {
                    "category": e.get("category") or "Entité",
                    "color": e.get("color") or "#3b82f6",
                }
        names = sorted(uniq.keys())
        is_24h = (r["published_at"] or "") >= cutoff_24h
        for n in names:
            node_mentions[n] += 1
            if is_24h:
                node_24h[n] += 1
        for a, b in combinations(names, 2):
            pair = (a, b)
            edge_weights[pair] += 1
            if len(edge_articles[pair]) < 5:
                edge_articles[pair].append(r["id"])

    top_names = [n for n, _ in node_mentions.most_common(limit_nodes)]
    top_set = set(top_names)

    nodes = []
    for n in top_names:
        m_total = node_mentions[n]
        m_24 = node_24h[n]
        avg_daily = max(0.25, m_total / max(1, days))
        velocity = round(m_24 / avg_daily, 2)
        nodes.append({
            "id": n,
            "label": n,
            "category": node_meta[n]["category"],
            "color": node_meta[n]["color"],
            "mentions": m_total,
            "mentions_24h": m_24,
            "velocity": velocity,
            "is_surging": m_24 >= 3 and velocity >= 1.8,
        })

    edges = []
    for (a, b), w in edge_weights.most_common(120):
        if a in top_set and b in top_set and w >= min_weight:
            edges.append({
                "source": a,
                "target": b,
                "weight": w,
                "sample_article_ids": edge_articles[(a, b)],
            })

    return {
        "days": days,
        "nodes_count": len(nodes),
        "edges_count": len(edges),
        "nodes": nodes,
        "edges": edges,
    }


def analyze_patient_zero_and_propaganda(hours: int = 72) -> Dict[str, Any]:
    """
    Analyse de propagation & intégrité informationnelle :
    1. Patient Zéro par cluster (source primo-émettrice + délais de reprise).
    2. Campagnes de copié-collé / amplification coordonnée (similarité >= 0.78 en <= 6h sur >= 2 sources distinctes).
    3. Scoreboard des sources (grade OTAN, nombre de scoops Patient Zéro, volume).
    """
    cutoff = utc_offset_iso(hours=hours)

    with get_db_connection() as conn:
        cluster_rows = conn.execute(
            """
            SELECT a.id, a.title, a.title_fr, a.summary, a.source_name, a.published_at,
                   a.engine, a.ai_cluster_id, a.reliability_score,
                   ec.title AS cluster_label
            FROM articles a
            LEFT JOIN event_clusters ec ON ec.cluster_key = a.ai_cluster_id
            WHERE a.published_at >= ?
            ORDER BY a.published_at ASC
            LIMIT 700
            """,
            (cutoff,),
        ).fetchall()

        src_grades = {
            r["name"]: r["reliability_grade"] or ""
            for r in conn.execute("SELECT name, reliability_grade FROM sources").fetchall()
        }

    # 1. Patient Zéro sur les clusters multi-sources
    by_cluster: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
    for r in cluster_rows:
        if r["ai_cluster_id"]:
            by_cluster[r["ai_cluster_id"]].append(dict(r))

    patient_zero_chains: List[Dict[str, Any]] = []
    pz_wins: Counter[str] = Counter()

    for ckey, arts in by_cluster.items():
        # Trier du plus ancien (Patient Zéro) au plus récent
        arts.sort(key=lambda x: _parse_ts(x["published_at"]))
        distinct_sources = []
        seen_src = set()
        for a in arts:
            if a["source_name"] not in seen_src:
                seen_src.add(a["source_name"])
                distinct_sources.append(a)
        if len(distinct_sources) < 2:
            continue

        first = distinct_sources[0]
        first_ts = _parse_ts(first["published_at"])
        pz_wins[first["source_name"]] += 1

        chain_steps = []
        for idx, st in enumerate(distinct_sources[:8]):
            delta_min = max(0, int((_parse_ts(st["published_at"]) - first_ts) // 60)) if idx > 0 else 0
            chain_steps.append({
                "article_id": st["id"],
                "source_name": st["source_name"],
                "source_grade": src_grades.get(st["source_name"], ""),
                "engine": st["engine"],
                "title": st["title_fr"] or st["title"],
                "published_at": st["published_at"],
                "delay_minutes": delta_min,
                "is_patient_zero": idx == 0,
            })

        patient_zero_chains.append({
            "cluster_key": ckey,
            "label": first.get("cluster_label") or (first["title_fr"] or first["title"])[:90],
            "sources_count": len(distinct_sources),
            "patient_zero_source": first["source_name"],
            "patient_zero_grade": src_grades.get(first["source_name"], ""),
            "first_seen_at": first["published_at"],
            "propagation_span_min": chain_steps[-1]["delay_minutes"],
            "chain": chain_steps,
        })

    patient_zero_chains.sort(key=lambda c: (-c["sources_count"], c["first_seen_at"]), reverse=False)
    patient_zero_chains.sort(key=lambda c: -c["sources_count"])

    # 2. Détection de campagnes de copié-collé / amplification coordonnée (VO + VF inter-langues, <= 6h, >= 2 sources)
    recent_list = [dict(r) for r in cluster_rows[-350:]]
    norm_texts = [
        (
            a,
            _norm_copy_text(f"{a['title']} {(a.get('summary') or '')[:160]}"),
            _norm_copy_text(f"{a.get('title_fr') or a['title']} {(a.get('summary') or '')[:160]}"),
        )
        for a in recent_list
    ]
    visited_ids: set[int] = set()
    coordinated_campaigns: List[Dict[str, Any]] = []

    for i in range(len(norm_texts)):
        art_i, txt_i, fr_i = norm_texts[i]
        if art_i["id"] in visited_ids or (len(txt_i) < 40 and len(fr_i) < 40):
            continue
        ts_i = _parse_ts(art_i["published_at"])
        group = [art_i]
        group_sources = {art_i["source_name"]}
        max_sim = 0.0

        for j in range(i + 1, len(norm_texts)):
            art_j, txt_j, fr_j = norm_texts[j]
            if art_j["id"] in visited_ids or (len(txt_j) < 40 and len(fr_j) < 40):
                continue
            if art_j["source_name"] in group_sources:
                continue
            ts_j = _parse_ts(art_j["published_at"])
            if abs(ts_j - ts_i) > 6 * 3600:
                continue

            best_pair_sim = 0.0
            for left_s, right_s in ((txt_i, txt_j), (fr_i, fr_j)):
                if len(left_s) < 35 or len(right_s) < 35:
                    continue
                tok_l = set(left_s.split())
                tok_r = set(right_s.split())
                if not tok_l or not tok_r:
                    continue
                if len(tok_l & tok_r) / max(1, min(len(tok_l), len(tok_r))) < 0.65:
                    continue
                s = SequenceMatcher(None, left_s, right_s).ratio()
                if s > best_pair_sim:
                    best_pair_sim = s

            if best_pair_sim >= 0.78:
                group.append(art_j)
                group_sources.add(art_j["source_name"])
                max_sim = max(max_sim, best_pair_sim)

        if len(group) >= 2:
            for g in group:
                visited_ids.add(g["id"])
            group.sort(key=lambda x: _parse_ts(x["published_at"]))
            span_min = max(0, int((_parse_ts(group[-1]["published_at"]) - _parse_ts(group[0]["published_at"])) // 60))
            has_telegram = any(g["engine"] == "telegram" for g in group)
            coordinated_campaigns.append({
                "fingerprint_sample": (group[0]["title_fr"] or group[0]["title"])[:130],
                "similarity_pct": int(round(max_sim * 100)),
                "channels_count": len(group),
                "burst_minutes": span_min,
                "severity": "high" if (len(group) >= 3 or (has_telegram and span_min <= 90)) else "medium",
                "signal_label": (
                    "Amplification coordonnée rapide (Telegram / Multi-canaux)"
                    if has_telegram
                    else "Reprise quasi identique multi-sources (dépêche d'agence ou campagne)"
                ),
                "items": [
                    {
                        "id": g["id"],
                        "source_name": g["source_name"],
                        "engine": g["engine"],
                        "published_at": g["published_at"],
                        "title": g["title_fr"] or g["title"],
                    }
                    for g in group[:8]
                ],
            })

    coordinated_campaigns.sort(key=lambda c: (-c["channels_count"], c["burst_minutes"]))

    # 3. Classement des sources primo-émettrices
    source_volumes = Counter(r["source_name"] for r in cluster_rows)
    source_ranking = [
        {
            "source_name": src,
            "articles_count": cnt,
            "patient_zero_hits": pz_wins.get(src, 0),
            "reliability_grade": src_grades.get(src, ""),
        }
        for src, cnt in source_volumes.most_common(15)
    ]

    return {
        "hours": hours,
        "patient_zero_chains": patient_zero_chains[:15],
        "coordinated_campaigns": coordinated_campaigns[:12],
        "source_ranking": source_ranking,
    }
