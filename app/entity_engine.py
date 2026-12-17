r"""
Moteur de reconnaissance d'entités stratégiques et Fiches Cibles (OpenVeille V6).
- Corrige l'écrasement de catégorie par canonical_name (chaque alias porte sa propre métadonnée)
- Support complet Unicode (FR/EN/AR/AM/SO) avec vraies frontières de mots (?<!\w)...(?!\w)
- Rechargement atomique thread-safe
- Fournit les Dossiers / Fiches Cibles complètes (timeline 14j/30j, co-occurrences, sources, dépêches)
"""

import json
import logging
import re
import threading
from collections import Counter, defaultdict
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional, Tuple

from app.database import get_db_connection, utc_offset_iso

logger = logging.getLogger("openveille.entities")


class StrategicEntityMatcher:
    """Moteur singleton thread-safe de reconnaissance d'entités multilingues."""

    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._compiled_pattern: Optional[re.Pattern] = None
        self._alias_lookup: Dict[str, Dict[str, Any]] = {}
        self.is_loaded = False
        self.reload()

    def reload(self) -> None:
        """Recharge atomiquement tous les alias configurés depuis SQLite."""
        try:
            with get_db_connection() as conn:
                rows = conn.execute("""
                    SELECT id, canonical_name, alias, category, color, entity_role, description
                    FROM entity_aliases
                    ORDER BY length(alias) DESC
                """).fetchall()
        except Exception as exc:
            logger.warning(f"Impossible de charger les alias d'entités depuis la base : {exc}")
            return

        lookup: Dict[str, Dict[str, Any]] = {}
        escaped_aliases: List[str] = []

        for r in rows:
            alias = (r["alias"] or "").strip()
            canonical = (r["canonical_name"] or "").strip()
            if not alias or not canonical:
                continue
            key = alias.casefold()
            if key in lookup:
                continue
            lookup[key] = {
                "name": canonical,
                "alias": alias,
                "category": r["category"] or "Entité",
                "color": r["color"] or "#3b82f6",
                "role": r["entity_role"] or "",
            }
            escaped_aliases.append(re.escape(alias))

        pattern = None
        if escaped_aliases:
            # Frontières Unicode fiables pour Latin accentué, Arabe, Amharique et Somali
            joined = "|".join(escaped_aliases)
            pattern = re.compile(rf"(?<!\w)(?:{joined})(?!\w)", re.IGNORECASE | re.UNICODE)

        with self._lock:
            self._compiled_pattern = pattern
            self._alias_lookup = lookup
            self.is_loaded = True

        logger.info(f"Moteur d'entités Unicode initialisé avec {len(lookup)} alias stratégiques.")

    def detect_entities(self, text: Optional[str]) -> List[Dict[str, Any]]:
        """Détecte toutes les entités stratégiques mentionnées dans un texte (multilingue)."""
        if not text or not text.strip():
            return []

        with self._lock:
            pattern = self._compiled_pattern
            lookup = self._alias_lookup

        if pattern is None:
            return []

        results: List[Dict[str, Any]] = []
        seen_canonicals = set()

        for match in pattern.finditer(text):
            matched_key = match.group(0).casefold()
            meta = lookup.get(matched_key)
            if not meta:
                continue
            canon = meta["name"]
            if canon in seen_canonicals:
                continue
            seen_canonicals.add(canon)
            results.append({
                "name": canon,
                "matched_alias": meta["alias"],
                "category": meta["category"],
                "color": meta["color"],
            })

        return results


_entity_matcher: Optional[StrategicEntityMatcher] = None
_singleton_lock = threading.Lock()


def get_entity_matcher() -> StrategicEntityMatcher:
    global _entity_matcher
    if _entity_matcher is None:
        with _singleton_lock:
            if _entity_matcher is None:
                _entity_matcher = StrategicEntityMatcher()
    return _entity_matcher


def detect_article_entities(
    title: str,
    content: str,
    title_fr: Optional[str] = None,
    content_fr: Optional[str] = None,
) -> str:
    """Analyse titre + contenu (VO et VF si disponible) et retourne le JSON des entités détectées."""
    matcher = get_entity_matcher()
    parts = [title or "", content or ""]
    if title_fr and title_fr != title:
        parts.append(title_fr)
    if content_fr and content_fr != content:
        parts.append(content_fr)
    combined = "\n\n".join(p for p in parts if p)
    entities = matcher.detect_entities(combined)
    return json.dumps(entities, ensure_ascii=False)


def list_canonical_entities_summary(days: int = 14) -> List[Dict[str, Any]]:
    """Retourne le répertoire des entités canoniques enrichi du volume de mentions récentes."""
    cutoff = utc_offset_iso(days=days)
    with get_db_connection() as conn:
        alias_rows = conn.execute("""
            SELECT canonical_name, alias, category, color, entity_role, description
            FROM entity_aliases
            ORDER BY canonical_name ASC, id ASC
        """).fetchall()

        art_rows = conn.execute(
            """
            SELECT detected_entities_json, published_at
            FROM articles
            WHERE published_at >= ?
              AND detected_entities_json IS NOT NULL
              AND detected_entities_json != '[]'
            """,
            (cutoff,),
        ).fetchall()

    cutoff_24h = utc_offset_iso(hours=24)
    mentions_total: Counter = Counter()
    mentions_24h: Counter = Counter()

    for r in art_rows:
        try:
            ents = json.loads(r["detected_entities_json"] or "[]")
        except Exception:
            continue
        if not isinstance(ents, list):
            continue
        is_24h = (r["published_at"] or "") >= cutoff_24h
        seen_in_art = set()
        for e in ents:
            name = e.get("name") if isinstance(e, dict) else None
            if not name or name in seen_in_art:
                continue
            seen_in_art.add(name)
            mentions_total[name] += 1
            if is_24h:
                mentions_24h[name] += 1

    grouped: Dict[str, Dict[str, Any]] = {}
    for r in alias_rows:
        canon = r["canonical_name"]
        if canon not in grouped:
            grouped[canon] = {
                "canonical_name": canon,
                "category": r["category"] or "Entité",
                "color": r["color"] or "#3b82f6",
                "entity_role": r["entity_role"] or "",
                "description": r["description"] or "",
                "aliases": [],
                "mentions_period": mentions_total.get(canon, 0),
                "mentions_24h": mentions_24h.get(canon, 0),
            }
        grouped[canon]["aliases"].append(r["alias"])
        if not grouped[canon]["entity_role"] and r["entity_role"]:
            grouped[canon]["entity_role"] = r["entity_role"]

    items = list(grouped.values())
    items.sort(key=lambda x: (-x["mentions_24h"], -x["mentions_period"], x["canonical_name"]))
    return items


def get_entity_dossier(canonical_name: str, days: int = 14) -> Optional[Dict[str, Any]]:
    """
    Construit la Fiche Cible complète d'une entité stratégique :
    - Métadonnées & alias connus
    - Timeline quotidienne sur `days` jours (prête pour graphique Recharts)
    - Top entités co-occurrentes (réseau relationnel)
    - Top sources / médias citant cette cible
    - Clusters d'événements et dernières dépêches associées
    """
    clean_name = canonical_name.strip()
    cutoff = utc_offset_iso(days=days)
    cutoff_24h = utc_offset_iso(hours=24)

    with get_db_connection() as conn:
        alias_rows = conn.execute(
            """
            SELECT id, canonical_name, alias, category, color, entity_role, description
            FROM entity_aliases
            WHERE lower(canonical_name) = lower(?)
            ORDER BY id ASC
            """,
            (clean_name,),
        ).fetchall()

        if alias_rows:
            canon_exact = alias_rows[0]["canonical_name"]
            category = alias_rows[0]["category"] or "Entité"
            color = alias_rows[0]["color"] or "#3b82f6"
            entity_role = next((r["entity_role"] for r in alias_rows if r["entity_role"]), "")
            description = next((r["description"] for r in alias_rows if r["description"]), "")
            aliases = [r["alias"] for r in alias_rows]
        else:
            canon_exact = clean_name
            category = "Entité"
            color = "#3b82f6"
            entity_role = ""
            description = ""
            aliases = []

        # Récupérer les articles mentionnant cette entité
        rows = conn.execute(
            """
            SELECT id, title, title_fr, url, source_name, published_at, engine,
                   reliability_score, analyst_note, is_bookmarked, ai_cluster_id,
                   detected_entities_json, summary
            FROM articles
            WHERE published_at >= ?
              AND detected_entities_json LIKE ?
            ORDER BY published_at DESC
            LIMIT 300
            """,
            (cutoff, f'%"{canon_exact}"%'),
        ).fetchall()

        if not alias_rows and not rows:
            return None

    # Préparer les jours de la timeline (sans trou)
    now_utc = datetime.now(timezone.utc)
    day_buckets: Dict[str, int] = {}
    for offset in range(days - 1, -1, -1):
        day_str = (now_utc - timedelta(days=offset)).strftime("%Y-%m-%d")
        day_buckets[day_str] = 0

    co_occurrences: Counter = Counter()
    co_colors: Dict[str, Tuple[str, str]] = {}
    source_counter: Counter = Counter()
    cluster_ids = set()
    recent_articles = []
    mentions_24h = 0

    for r in rows:
        art = dict(r)
        try:
            ents = json.loads(art.get("detected_entities_json") or "[]")
        except Exception:
            ents = []

        # Vérification exacte (évite sous-chaînes LIKE)
        if not any(isinstance(e, dict) and e.get("name", "").lower() == canon_exact.lower() for e in ents):
            continue

        pub = art.get("published_at") or ""
        if pub >= cutoff_24h:
            mentions_24h += 1
        day_key = pub[:10]
        if day_key in day_buckets:
            day_buckets[day_key] += 1

        source_counter[art.get("source_name") or "Presse"] += 1
        if art.get("ai_cluster_id"):
            cluster_ids.add(art["ai_cluster_id"])

        for e in ents:
            if not isinstance(e, dict):
                continue
            ename = e.get("name")
            if ename and ename.lower() != canon_exact.lower():
                co_occurrences[ename] += 1
                co_colors[ename] = (e.get("category", "Entité"), e.get("color", "#64748b"))

        if len(recent_articles) < 25:
            recent_articles.append({
                "id": art["id"],
                "title": art["title_fr"] or art["title"],
                "source_name": art["source_name"],
                "published_at": art["published_at"],
                "engine": art["engine"],
                "reliability_score": art["reliability_score"] or "",
                "is_bookmarked": bool(art["is_bookmarked"]),
                "ai_cluster_id": art["ai_cluster_id"],
            })

    timeline = [{"date": d, "count": c} for d, c in day_buckets.items()]
    total_mentions = sum(day_buckets.values())
    avg_daily = round(total_mentions / max(days, 1), 2)
    velocity = round(mentions_24h / max(avg_daily, 0.5), 2)

    top_co = [
        {
            "name": name,
            "count": cnt,
            "category": co_colors[name][0],
            "color": co_colors[name][1],
        }
        for name, cnt in co_occurrences.most_common(12)
    ]

    top_sources = [{"source": s, "count": c} for s, c in source_counter.most_common(8)]

    return {
        "canonical_name": canon_exact,
        "category": category,
        "color": color,
        "entity_role": entity_role,
        "description": description,
        "aliases": aliases,
        "period_days": days,
        "total_mentions": total_mentions,
        "mentions_24h": mentions_24h,
        "avg_daily": avg_daily,
        "velocity_score": velocity,
        "is_surging": mentions_24h >= 3 and velocity >= 2.0,
        "timeline": timeline,
        "co_occurrences": top_co,
        "top_sources": top_sources,
        "clusters_count": len(cluster_ids),
        "recent_articles": recent_articles,
    }
