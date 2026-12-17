"""
Moteur de géolocalisation tactique 100 % offline — Corne de l'Afrique, Mer Rouge & Péninsule Arabique.
Associe automatiquement chaque dépêche (FR / EN / AR / AM / SO) aux points stratégiques
(ports, capitales, corridors, postes frontières, foyers opérationnels) pour la Carte Tactique SDAT.
"""

from __future__ import annotations

import json
import logging
import re
from collections import defaultdict
from typing import Any, Dict, List, Optional, Tuple

from app.database import get_db_connection, utc_offset_iso

logger = logging.getLogger("openveille.geo")

# Référentiel géostratégique curaté (nom canonique, lat, lon, pays, type, couleur, alias multilingues)
STRATEGIC_LOCATIONS: List[Dict[str, Any]] = [
    # --- DJIBOUTI ---
    {"name": "Djibouti-Ville", "lat": 11.5880, "lon": 43.1450, "country": "Djibouti", "geo_type": "capitale", "color": "#3b82f6",
     "aliases": ["Djibouti-Ville", "Djibouti City", "Djibouti", "جيبوتي", "ጂቡቲ", "Jabuuti"]},
    {"name": "Port de Doraleh", "lat": 11.5960, "lon": 43.0760, "country": "Djibouti", "geo_type": "port", "color": "#0ea5e9",
     "aliases": ["Doraleh", "DMP", "SGTD", "Doraleh Multipurpose Port", "دوراليه", "ዶራሌ"]},
    {"name": "Obock", "lat": 11.9631, "lon": 43.2906, "country": "Djibouti", "geo_type": "littoral", "color": "#0284c7",
     "aliases": ["Obock", "أوبوك"]},
    {"name": "Tadjourah", "lat": 11.7853, "lon": 42.8844, "country": "Djibouti", "geo_type": "port", "color": "#0284c7",
     "aliases": ["Tadjourah", "Tadjoura", "تاجورة"]},
    {"name": "Ali Sabieh", "lat": 11.1558, "lon": 42.7125, "country": "Djibouti", "geo_type": "frontiere", "color": "#38bdf8",
     "aliases": ["Ali Sabieh", "Ali-Sabieh", "علي صبيح"]},
    {"name": "Dikhil", "lat": 11.1086, "lon": 42.3739, "country": "Djibouti", "geo_type": "frontiere", "color": "#38bdf8",
     "aliases": ["Dikhil", "دخيل"]},
    {"name": "Arta", "lat": 11.5264, "lon": 42.8519, "country": "Djibouti", "geo_type": "region", "color": "#38bdf8",
     "aliases": ["Arta", "أرتا"]},
    {"name": "Galafi", "lat": 11.7372, "lon": 41.8350, "country": "Djibouti", "geo_type": "corridor", "color": "#06b6d4",
     "aliases": ["Galafi", "غالافي", "ጋላፊ"]},
    {"name": "Loyada", "lat": 11.4611, "lon": 43.2528, "country": "Djibouti", "geo_type": "frontiere", "color": "#06b6d4",
     "aliases": ["Loyada", "Lowya Caddo", "لويادا"]},
    {"name": "Damerjog", "lat": 11.4950, "lon": 43.1860, "country": "Djibouti", "geo_type": "port", "color": "#0ea5e9",
     "aliases": ["Damerjog", "داميرجوج"]},
    {"name": "Ras Doumeira", "lat": 12.7114, "lon": 43.1333, "country": "Djibouti", "geo_type": "frontiere", "color": "#f59e0b",
     "aliases": ["Ras Doumeira", "Doumeira", "Dumeira", "رأس دميرة"]},

    # --- MER ROUGE & CORRIDOR ---
    {"name": "Détroit de Bab el-Mandeb", "lat": 12.5833, "lon": 43.3333, "country": "Mer Rouge", "geo_type": "detroit", "color": "#dc2626",
     "aliases": ["Bab el-Mandeb", "Bab al-Mandab", "Bab el Mandeb", "Bab-el-Mandeb", "باب المندب"]},
    {"name": "Mer Rouge", "lat": 16.5000, "lon": 40.5000, "country": "Mer Rouge", "geo_type": "mer", "color": "#ef4444",
     "aliases": ["Mer Rouge", "Red Sea", "البحر الأحمر", "ቀይ ባሕር", "Badda Cas"]},
    {"name": "Golfe d'Aden", "lat": 12.2000, "lon": 46.5000, "country": "Mer Rouge", "geo_type": "mer", "color": "#f97316",
     "aliases": ["Golfe d'Aden", "Gulf of Aden", "خليج عدن"]},
    {"name": "Canal de Suez", "lat": 30.0000, "lon": 32.5500, "country": "Égypte", "geo_type": "corridor", "color": "#0ea5e9",
     "aliases": ["Canal de Suez", "Suez Canal", "قناة السويس"]},

    # --- ÉTHIOPIE ---
    {"name": "Addis-Abeba", "lat": 9.0192, "lon": 38.7525, "country": "Éthiopie", "geo_type": "capitale", "color": "#f59e0b",
     "aliases": ["Addis-Abeba", "Addis Ababa", "أديس أبابا", "አዲስ አበባ"]},
    {"name": "Dire Dawa", "lat": 9.6009, "lon": 41.8501, "country": "Éthiopie", "geo_type": "corridor", "color": "#f59e0b",
     "aliases": ["Dire Dawa", "Dire-Dawa", "ድሬዳዋ"]},
    {"name": "Mekelle (Tigré)", "lat": 13.4967, "lon": 39.4753, "country": "Éthiopie", "geo_type": "zone_tension", "color": "#d97706",
     "aliases": ["Mekelle", "Mekele", "Tigré", "Tigray", "تيغراي", "መቀሌ", "ትግራይ"]},
    {"name": "Bahir Dar (Amhara)", "lat": 11.5742, "lon": 37.3614, "country": "Éthiopie", "geo_type": "zone_tension", "color": "#ea580c",
     "aliases": ["Bahir Dar", "Amhara", "أمهرة", "ባህር ዳር", "አማራ"]},
    {"name": "Gondar", "lat": 12.6030, "lon": 37.4521, "country": "Éthiopie", "geo_type": "zone_tension", "color": "#ea580c",
     "aliases": ["Gondar", "Gonder", "ጎንደር"]},
    {"name": "Dessie / Wollo", "lat": 11.1333, "lon": 39.6333, "country": "Éthiopie", "geo_type": "zone_tension", "color": "#f59e0b",
     "aliases": ["Dessie", "Kombolcha", "Wollo", "ደሴ"]},
    {"name": "Oromia / Adama", "lat": 8.5400, "lon": 39.2700, "country": "Éthiopie", "geo_type": "zone_tension", "color": "#d97706",
     "aliases": ["Oromia", "Oromiya", "Adama", "Nekemte", "أوروميا", "ኦሮሚያ"]},
    {"name": "Semera (Afar)", "lat": 11.7924, "lon": 41.0086, "country": "Éthiopie", "geo_type": "corridor", "color": "#f59e0b",
     "aliases": ["Semera", "Afar", "عفار", "ሰመራ", "አፋር"]},
    {"name": "Jijiga (Région Somali)", "lat": 9.3500, "lon": 42.8000, "country": "Éthiopie", "geo_type": "frontiere", "color": "#f59e0b",
     "aliases": ["Jijiga", "Jigjiga", "Ogaden", "ጅጅጋ"]},
    {"name": "Barrage GERD (Benishangul)", "lat": 11.2144, "lon": 35.0933, "country": "Éthiopie", "geo_type": "infrastructure", "color": "#0284c7",
     "aliases": ["GERD", "Grand Ethiopian Renaissance Dam", "Barrage de la Renaissance", "سد النهضة", "ሕዳሴ ግድብ"]},

    # --- ÉRYTHRÉE ---
    {"name": "Asmara", "lat": 15.3229, "lon": 38.9251, "country": "Érythrée", "geo_type": "capitale", "color": "#06b6d4",
     "aliases": ["Asmara", "أسمرة", "አስመራ"]},
    {"name": "Port d'Assab", "lat": 13.0092, "lon": 42.7394, "country": "Érythrée", "geo_type": "port", "color": "#0891b2",
     "aliases": ["Assab", "Aseb", "عصب", "አሰብ"]},
    {"name": "Port de Massawa", "lat": 15.6081, "lon": 39.4746, "country": "Érythrée", "geo_type": "port", "color": "#0891b2",
     "aliases": ["Massawa", "Mitsiwa", "مصوع", "ምጽዋ"]},

    # --- SOMALIE & SOMALILAND ---
    {"name": "Mogadiscio", "lat": 2.0469, "lon": 45.3182, "country": "Somalie", "geo_type": "capitale", "color": "#10b981",
     "aliases": ["Mogadiscio", "Mogadishu", "Muqdisho", "مقديشو", "ሞቃዲሾ"]},
    {"name": "Hargeisa (Somaliland)", "lat": 9.5600, "lon": 44.0650, "country": "Somaliland", "geo_type": "capitale", "color": "#ec4899",
     "aliases": ["Hargeisa", "Hargeysa", "Somaliland", "هرجيسا", "أرض الصومال", "ሶማሊላንድ"]},
    {"name": "Port de Berbera", "lat": 10.4396, "lon": 45.0143, "country": "Somaliland", "geo_type": "port", "color": "#db2777",
     "aliases": ["Berbera", "بربرة", "በርበራ"]},
    {"name": "Las Anod (SSC-Khatumo)", "lat": 8.4774, "lon": 47.3597, "country": "Somalie", "geo_type": "zone_tension", "color": "#ec4899",
     "aliases": ["Las Anod", "Laascaanood", "SSC-Khatumo", "Khatumo", "لاس عانود"]},
    {"name": "Garowe (Puntland)", "lat": 8.4021, "lon": 48.4828, "country": "Somalie", "geo_type": "region", "color": "#059669",
     "aliases": ["Garowe", "Garoowe", "Puntland", "بونتلاند"]},
    {"name": "Port de Bosaso", "lat": 11.2842, "lon": 49.1816, "country": "Somalie", "geo_type": "port", "color": "#059669",
     "aliases": ["Bosaso", "Bossaso", "Boosaaso", "بوصاصو"]},
    {"name": "Kismayo (Jubaland)", "lat": -0.3582, "lon": 42.5454, "country": "Somalie", "geo_type": "port", "color": "#10b981",
     "aliases": ["Kismayo", "Kismaayo", "Jubaland", "Jubbaland", "كيسمايو"]},
    {"name": "Beledweyne (Hirshabelle)", "lat": 4.7358, "lon": 45.2036, "country": "Somalie", "geo_type": "zone_tension", "color": "#dc2626",
     "aliases": ["Beledweyne", "Hirshabelle", "Hiiraan", "Hiran", "Jowhar", "بلدوين"]},
    {"name": "Baidoa (Sud-Ouest)", "lat": 3.1138, "lon": 43.6498, "country": "Somalie", "geo_type": "zone_tension", "color": "#10b981",
     "aliases": ["Baidoa", "Baydhabo", "بيدوا"]},
    {"name": "Dhusamareb (Galmudug)", "lat": 5.5359, "lon": 46.3867, "country": "Somalie", "geo_type": "zone_tension", "color": "#10b981",
     "aliases": ["Dhusamareb", "Dhuusamareeb", "Galmudug", "Galkayo", "جالمودوج"]},
    {"name": "Zeila / Saylac", "lat": 11.3539, "lon": 43.4731, "country": "Somaliland", "geo_type": "frontiere", "color": "#ec4899",
     "aliases": ["Zeila", "Saylac", "زيلع"]},

    # --- YÉMEN ---
    {"name": "Sanaa", "lat": 15.3694, "lon": 44.1910, "country": "Yémen", "geo_type": "capitale", "color": "#ef4444",
     "aliases": ["Sanaa", "Sana'a", "صنعاء"]},
    {"name": "Aden", "lat": 12.7855, "lon": 45.0187, "country": "Yémen", "geo_type": "port", "color": "#ef4444",
     "aliases": ["Aden", "عدن"]},
    {"name": "Port d'Hodeida", "lat": 14.7979, "lon": 42.9530, "country": "Yémen", "geo_type": "zone_tension", "color": "#dc2626",
     "aliases": ["Hodeida", "Hodeidah", "Al Hudaydah", "Hudaydah", "الحديدة"]},
    {"name": "Mokha / Taïz", "lat": 13.3167, "lon": 43.2500, "country": "Yémen", "geo_type": "port", "color": "#f97316",
     "aliases": ["Mokha", "Mocha", "Al-Makha", "Taïz", "Taiz", "المخا", "تعز"]},
    {"name": "Marib", "lat": 15.4620, "lon": 45.3258, "country": "Yémen", "geo_type": "zone_tension", "color": "#ef4444",
     "aliases": ["Marib", "Ma'rib", "مأرب"]},
    {"name": "Socotra", "lat": 12.4634, "lon": 53.8237, "country": "Yémen", "geo_type": "littoral", "color": "#f97316",
     "aliases": ["Socotra", "سقطرى"]},
    {"name": "Île de Périm (Mayyun)", "lat": 12.6560, "lon": 43.4180, "country": "Yémen", "geo_type": "detroit", "color": "#dc2626",
     "aliases": ["Mayyun", "Perim", "Périm", "ميون"]},

    # --- SOUDAN ---
    {"name": "Khartoum", "lat": 15.5007, "lon": 32.5599, "country": "Soudan", "geo_type": "capitale", "color": "#8b5cf6",
     "aliases": ["Khartoum", "Omdurman", "Omdourman", "الخرطوم", "أم درمان"]},
    {"name": "Port-Soudan", "lat": 19.6158, "lon": 37.2164, "country": "Soudan", "geo_type": "port", "color": "#7c3aed",
     "aliases": ["Port-Soudan", "Port Sudan", "بورتسودان"]},
    {"name": "El-Fasher (Darfour)", "lat": 13.6279, "lon": 25.3494, "country": "Soudan", "geo_type": "zone_tension", "color": "#9333ea",
     "aliases": ["El-Fasher", "Al-Fashir", "Darfour", "Darfur", "Nyala", "الفاشر", "دارفور"]},
    {"name": "Kassala / Gedaref", "lat": 15.4510, "lon": 36.4000, "country": "Soudan", "geo_type": "frontiere", "color": "#8b5cf6",
     "aliases": ["Kassala", "Gedaref", "Al-Qadarif", "Wad Madani", "كسلا", "القضارف"]},

    # --- VOISINS & ACTEURS RÉGIONAUX ---
    {"name": "Nairobi", "lat": -1.2921, "lon": 36.8219, "country": "Kenya", "geo_type": "capitale", "color": "#22c55e",
     "aliases": ["Nairobi", "نيروبي"]},
    {"name": "Mombasa / Lamu", "lat": -4.0435, "lon": 39.6682, "country": "Kenya", "geo_type": "port", "color": "#16a34a",
     "aliases": ["Mombasa", "Lamu", "Mandera", "Garissa", "مومباسا"]},
    {"name": "Djeddah / Riyad", "lat": 21.4858, "lon": 39.1925, "country": "Arabie Saoudite", "geo_type": "port", "color": "#14b8a6",
     "aliases": ["Djeddah", "Jeddah", "Riyad", "Riyadh", "جدة", "الرياض"]},
    {"name": "Abou Dabi / Dubaï", "lat": 24.4539, "lon": 54.3773, "country": "EAU", "geo_type": "capitale", "color": "#14b8a6",
     "aliases": ["Abou Dabi", "Abu Dhabi", "Dubaï", "Dubai", "أبوظبي", "دبي"]},
    {"name": "Le Caire", "lat": 30.0444, "lon": 31.2357, "country": "Égypte", "geo_type": "capitale", "color": "#0284c7",
     "aliases": ["Le Caire", "Cairo", "القاهرة"]},
]

# Corridors stratégiques tracés sur la carte tactique
STRATEGIC_CORRIDORS: List[Dict[str, Any]] = [
    {
        "id": "corridor-djibouti-addis",
        "name": "Corridor ferroviaire & routier Djibouti–Addis-Abeba",
        "color": "#38bdf8",
        "points": [[11.5960, 43.0760], [11.1558, 42.7125], [9.6009, 41.8501], [8.5400, 39.2700], [9.0192, 38.7525]],
    },
    {
        "id": "corridor-galafi-semera",
        "name": "Axe Nord Galafi–Semera (Afar)",
        "color": "#22d3ee",
        "points": [[11.5880, 43.1450], [11.1086, 42.3739], [11.7372, 41.8350], [11.7924, 41.0086]],
    },
    {
        "id": "corridor-mer-rouge",
        "name": "Couloir stratégique Mer Rouge – Bab el-Mandeb – Golfe d'Aden",
        "color": "#f87171",
        "points": [[19.6158, 37.2164], [15.6081, 39.4746], [14.7979, 42.9530], [12.5833, 43.3333], [12.2000, 46.5000]],
    },
    {
        "id": "corridor-berbera-ethiopia",
        "name": "Axe Berbera – Hargeisa – Jijiga",
        "color": "#f472b6",
        "points": [[10.4396, 45.0143], [9.5600, 44.0650], [9.3500, 42.8000]],
    },
]


class StrategicGeoMatcher:
    """Matcher Unicode compilé pour géolocaliser instantanément les dépêches hors-ligne."""

    def __init__(self) -> None:
        self._lookup: Dict[str, Dict[str, Any]] = {}
        aliases_sorted: List[str] = []
        for loc in STRATEGIC_LOCATIONS:
            for al in loc["aliases"]:
                key = al.strip().lower()
                if len(key) < 3:
                    continue
                self._lookup[key] = loc
                aliases_sorted.append(al.strip())

        aliases_sorted.sort(key=len, reverse=True)
        escaped = [re.escape(a) for a in aliases_sorted]
        self._pattern = re.compile(r"(?<!\w)(" + "|".join(escaped) + r")(?!\w)", re.IGNORECASE | re.UNICODE)

    def detect(self, text: str) -> List[Dict[str, Any]]:
        if not text:
            return []
        found: Dict[str, Dict[str, Any]] = {}
        counts: Dict[str, int] = defaultdict(int)
        for m in self._pattern.finditer(text):
            key = m.group(1).lower()
            loc = self._lookup.get(key)
            if not loc:
                continue
            cname = loc["name"]
            counts[cname] += 1
            if cname not in found:
                found[cname] = {
                    "name": cname,
                    "lat": loc["lat"],
                    "lon": loc["lon"],
                    "country": loc["country"],
                    "geo_type": loc["geo_type"],
                    "color": loc["color"],
                }
        res = []
        for cname, info in found.items():
            item = dict(info)
            item["count"] = counts[cname]
            res.append(item)
        res.sort(key=lambda x: (-x["count"], x["name"]))
        return res


_geo_matcher: Optional[StrategicGeoMatcher] = None


def get_geo_matcher() -> StrategicGeoMatcher:
    global _geo_matcher
    if _geo_matcher is None:
        _geo_matcher = StrategicGeoMatcher()
    return _geo_matcher


def detect_article_geolocations(
    title: str,
    content: str = "",
    title_fr: Optional[str] = None,
    content_fr: Optional[str] = None,
) -> str:
    """Retourne le JSON des lieux géostratégiques détectés dans la dépêche."""
    parts = [title or "", (content or "")[:2500]]
    if title_fr and title_fr != title:
        parts.append(title_fr)
    if content_fr and content_fr != content:
        parts.append(content_fr[:2500])
    combined = "\n".join(p for p in parts if p)
    locs = get_geo_matcher().detect(combined)
    return json.dumps(locs, ensure_ascii=False)


def backfill_geolocations(limit: int = 500) -> int:
    """Géolocalise les dépêches existantes qui n'ont pas encore de `geo_mentions_json`."""
    updated = 0
    with get_db_connection() as conn:
        rows = conn.execute(
            """
            SELECT id, title, summary, content_clean, title_fr, content_fr
            FROM articles
            WHERE geo_mentions_json IS NULL
            ORDER BY published_at DESC
            LIMIT ?
            """,
            (limit,),
        ).fetchall()
        for r in rows:
            geo_json = detect_article_geolocations(
                r["title"] or "",
                r["content_clean"] or r["summary"] or "",
                r["title_fr"],
                r["content_fr"],
            )
            conn.execute("UPDATE articles SET geo_mentions_json = ? WHERE id = ?", (geo_json, r["id"]))
            updated += 1
        if updated:
            conn.commit()
    return updated


def get_tactical_map_data(
    hours: int = 48,
    country: Optional[str] = None,
    urgent_only: bool = False,
) -> Dict[str, Any]:
    """Agrège les foyers géolocalisés sur la fenêtre demandée pour la Carte Tactique SDAT."""
    # Backfill rapide au vol des dépêches récentes non géolocalisées
    backfill_geolocations(limit=250)

    cutoff = utc_offset_iso(hours=hours)
    with get_db_connection() as conn:
        rows = conn.execute(
            """
            SELECT a.id, a.title, a.title_fr, a.source_name, a.published_at, a.engine,
                   a.reliability_score, a.is_bookmarked, a.geo_mentions_json,
                   a.detected_entities_json, a.workflow_status,
                   EXISTS (
                     SELECT 1 FROM article_tags at
                     JOIN tags t ON at.tag_id = t.id
                     WHERE at.article_id = a.id
                       AND lower(t.name) IN ('prioritaire', 'urgent', 'sécurité & défense', 'alerte')
                   ) AS is_urgent
            FROM articles a
            WHERE a.published_at >= ?
            ORDER BY a.published_at DESC
            LIMIT 2000
            """,
            (cutoff,),
        ).fetchall()

    hotspots: Dict[str, Dict[str, Any]] = {}
    countries_count: Dict[str, int] = defaultdict(int)
    total_geolocated = 0

    for r in rows:
        is_urg = bool(r["is_urgent"])
        if urgent_only and not is_urg:
            continue
        try:
            locs = json.loads(r["geo_mentions_json"] or "[]")
        except Exception:
            locs = []
        if not locs:
            continue

        matched_any = False
        for loc in locs:
            if country and loc.get("country", "").lower() != country.lower():
                continue
            matched_any = True
            name = loc["name"]
            if name not in hotspots:
                hotspots[name] = {
                    "name": name,
                    "lat": loc["lat"],
                    "lon": loc["lon"],
                    "country": loc["country"],
                    "geo_type": loc["geo_type"],
                    "color": loc["color"],
                    "articles_count": 0,
                    "urgent_count": 0,
                    "starred_count": 0,
                    "latest_at": r["published_at"],
                    "articles": [],
                }
            hp = hotspots[name]
            hp["articles_count"] += 1
            if is_urg:
                hp["urgent_count"] += 1
            if r["is_bookmarked"]:
                hp["starred_count"] += 1
            if len(hp["articles"]) < 12:
                hp["articles"].append({
                    "id": r["id"],
                    "title": r["title_fr"] or r["title"],
                    "source_name": r["source_name"],
                    "published_at": r["published_at"],
                    "engine": r["engine"],
                    "reliability_score": r["reliability_score"] or "",
                    "is_urgent": is_urg,
                    "is_bookmarked": bool(r["is_bookmarked"]),
                })
            countries_count[loc["country"]] += 1

        if matched_any:
            total_geolocated += 1

    sorted_hotspots = sorted(
        hotspots.values(),
        key=lambda h: (-h["urgent_count"], -h["articles_count"], h["name"]),
    )

    return {
        "hours": hours,
        "total_geolocated_articles": total_geolocated,
        "hotspots_count": len(sorted_hotspots),
        "hotspots": sorted_hotspots,
        "corridors": STRATEGIC_CORRIDORS,
        "by_country": sorted(
            [{"country": k, "mentions": v} for k, v in countries_count.items()],
            key=lambda x: -x["mentions"],
        ),
    }
