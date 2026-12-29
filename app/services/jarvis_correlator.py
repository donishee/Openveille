"""
OpenVeille V9.6 — Étage A : Moteur Déterministe « Djibouti-First » (Doctrine des 3 Cercles SDAT).

Caractéristiques strictes :
- 100 % CPU, 0 appel réseau, 0 token LLM.
- Architecture centrée sur Djibouti (Police Nationale — SDAT) en 3 cercles concentriques (8 zones) :
  * Cercle 1 · Djibouti (pilier national) :
      1. `djibouti_interieur` (Territoire National, Sécurité Intérieure, Douanes, Ordre Public, SOCMINT Djibouti)
      2. `ports_bases_djibouti` (Ports, Infrastructures Vitales & Bases Militaires à Djibouti)
      3. `cyber_surface_dj` (Surface Cyber .dj, Lookalikes, Parc National & IOCs qualifiés)
  * Cercle 2 · Frontières Immédiates :
      4. `corridor_ethiopie` (Galafi, Guelileh, Afar, Addis–Djibouti)
      5. `frontiere_somalie_somaliland` (Loyada, Zeila, Awdal, Berbera)
      6. `frontiere_erythree` (Ras Doumeira, Obock nord, Assab)
  * Cercle 3 · Périphérie & Effets de Débordement :
      7. `maritime_mer_rouge_yemen` (Bab el-Mandeb, Mer Rouge, Golfe d'Aden, Yémen)
      8. `terrorisme_trafics_desinfo` (Terrorisme régional, Trafics transfrontaliers & Désinformation)
- Clustering événementiel de précision (centré sur graine, sans chaînage transitif « boule de neige »,
  plafonné à 30 signaux/concordance) : chaque menace correspond à un événement cohérent.
- Anti-auto-corroboration stricte (`parent_article_id`), exclusion des faux IOCs éditoriaux
  (`telegram_handle`, `email`) et purge automatique des clés obsolètes de la fenêtre active.
"""

from __future__ import annotations

import hashlib
import json
import logging
import re
import sqlite3
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, Iterable, List, Optional, Set, Tuple

from app.core.config import get_settings
from app.database import get_db_connection, utc_now_iso, utc_offset_iso
from app.entity_engine import get_entity_matcher
from app.services.clustering import extract_entity_names, extract_semantic_tokens
from app.services.geo_engine import STRATEGIC_LOCATIONS, get_geo_matcher

logger = logging.getLogger("openveille.jarvis_correlator")

VALID_REF_PREFIXES = (
    "article",
    "fb_post",
    "fb_event",
    "ioc",
    "surface",
    "advisory",
    "threat_feed",
    "diff",
)

# Types IOC réellement cyber (exclut `email` et `telegram_handle` qui polluent les flux presse/Telegram)
_TRUE_CYBER_IOC_TYPES: Set[str] = {
    "ipv4",
    "ipv6",
    "ip",
    "domain",
    "url",
    "sha256",
    "sha1",
    "md5",
    "cve",
    "hash",
}

_RING_LABELS: Dict[int, str] = {
    1: "Djibouti",
    2: "Frontière",
    3: "Périphérie",
}

# ---------------------------------------------------------------------------
# RÉFÉRENTIEL GÉOSTRATÉGIQUE « 3 CERCLES DJIBOUTI » (`DJIBOUTI_THREAT_ZONES`)
# ---------------------------------------------------------------------------

_LOCATION_BY_NAME: Dict[str, Dict[str, Any]] = {
    loc["name"]: loc for loc in STRATEGIC_LOCATIONS
}

_EXTRA_STRATEGIC_POINTS: Dict[str, Dict[str, Any]] = {
    "Guelileh": {
        "name": "Guelileh",
        "lat": 11.0764,
        "lon": 42.6331,
        "country": "Djibouti",
        "geo_type": "frontiere",
        "color": "#06b6d4",
    },
    "Camp Lemonnier": {
        "name": "Camp Lemonnier",
        "lat": 11.5473,
        "lon": 43.1595,
        "country": "Djibouti",
        "geo_type": "base_militaire",
        "color": "#1d4ed8",
    },
    "Chabelley": {
        "name": "Chabelley",
        "lat": 11.5194,
        "lon": 43.0628,
        "country": "Djibouti",
        "geo_type": "base_militaire",
        "color": "#1d4ed8",
    },
    "Balbala": {
        "name": "Balbala",
        "lat": 11.5594,
        "lon": 43.1066,
        "country": "Djibouti",
        "geo_type": "ville",
        "color": "#2563eb",
    },
    "Arta": {
        "name": "Arta",
        "lat": 11.5236,
        "lon": 42.8492,
        "country": "Djibouti",
        "geo_type": "ville",
        "color": "#2563eb",
    },
}

_ZONE_PATTERNS_RAW: List[Dict[str, Any]] = [
    # ======================== CERCLE 1 : CŒUR DJIBOUTI ========================
    {
        "zone_id": "djibouti_interieur",
        "zone_label": "Djibouti — Territoire National & Sécurité Intérieure",
        "ring": 1,
        "default_threat_type": "securite_interieure",
        "is_direct_djibouti": True,
        "direct_djibouti_terms": [
            "djibouti", "djibouti-ville", "djibouti city", "balbala", "boulaos", "ras dika",
            "ambouli", "pk12", "hodan", "arta", "ali sabieh", "ali-sabieh", "dikhil",
            "tadjourah", "tadjoura", "obock", "police nationale", "sdat", "gendarmerie",
            "garde-côtes", "fad", "forces armées djiboutiennes", "douanes",
            "ismail omar guelleh", "ismaïl omar guelleh", "guelleh",
            "mahamoud ali youssouf", "abdoulkader kamil", "djiboutien", "djiboutiens",
            "djiboutienne", "jabuuti", "جيبوتي", "جيبتي", "تاجورة", "أوبوك", "دخيل",
            "علي صبيح", "إسماعيل عمر جيله", "ጂቡቲ",
        ],
        "anchor_geo_names": ["Djibouti-Ville", "Balbala", "Tadjourah", "Obock", "Dikhil"],
        "terms": [
            "Djibouti", "Djibouti-Ville", "Djibouti City", "Balbala", "Boulaos", "Ras Dika",
            "PK12", "Hodan", "Arta", "Ali Sabieh", "Ali-Sabieh", "Dikhil", "Tadjourah",
            "Tadjoura", "Obock", "Police Nationale", "SDAT", "Gendarmerie", "Garde-Côtes",
            "FAD", "Forces Armées Djiboutiennes", "Douanes Djibouti", "contrôles douaniers",
            "Ismail Omar Guelleh", "Ismaïl Omar Guelleh", "Guelleh",
            "Mahamoud Ali Youssouf", "Abdoulkader Kamil Mohamed", "CNDHD",
            "Patriotes Djiboutiens", "Djiboutien", "Djiboutiens", "Djiboutienne",
            "Jabuuti", "جيبوتي", "تاجورة", "أوبوك", "دخيل", "علي صبيح", "إسماعيل عمر جيله", "ጂቡቲ",
        ],
        "locations": [
            "djibouti", "djibouti-ville", "balbala", "boulaos", "arta", "ali sabieh",
            "dikhil", "tadjourah", "obock", "جيبوتي", "تاجورة", "أوبوك",
        ],
    },
    {
        "zone_id": "ports_bases_djibouti",
        "zone_label": "Ports, Infrastructures Vitales & Bases (Djibouti)",
        "ring": 1,
        "default_threat_type": "infrastructure",
        "is_direct_djibouti": True,
        "direct_djibouti_terms": [
            "doraleh", "damerjog", "sgtd", "dmp", "dpfza", "camp lemonnier", "lemonnier",
            "chabelley", "ba 188", "ffdj", "djibouti telecom", "ambouli", "pôle logistique",
            "zone de libre-échange", "interconnexion électrique", "djibouti", "دوراليه", "داميرجوج",
        ],
        "anchor_geo_names": ["Port de Doraleh", "Damerjog", "Camp Lemonnier", "Chabelley", "Djibouti-Ville"],
        "terms": [
            "Port de Doraleh", "Doraleh", "SGTD", "DMP", "DPFZA", "Damerjog",
            "Port de Tadjourah", "Port de Goubet", "zone de libre-échange", "zone franche",
            "pôle logistique", "site logistique", "Camp Lemonnier", "Lemonnier",
            "Chabelley", "BA 188", "FFDj", "base aérienne", "base militaire", "base navale",
            "Aéroport Ambouli", "Ambouli", "Djibouti Telecom", "interconnexion électrique",
            "Ethio-Djibouti Railway", "câble sous-marin", "submarine cable", "subsea cable",
            "ODDEG", "EDD", "دوراليه", "داميرجوج",
        ],
        "locations": [
            "doraleh", "port de doraleh", "damerjog", "camp lemonnier", "lemonnier",
            "chabelley", "ambouli", "ba 188", "دوراليه", "داميرجوج",
        ],
    },
    {
        "zone_id": "cyber_surface_dj",
        "zone_label": "Cybermenaces Surface .dj & Infrastructures Critiques",
        "ring": 1,
        "default_threat_type": "cyber",
        "is_direct_djibouti": True,
        "direct_djibouti_terms": [
            ".dj", "djiboutitelecom", "presidence.dj", "police.dj", "evisa.gouv.dj",
            "lanation.dj", "gouv.dj", "intnet.dj", "cndhd.dj", "bcimr", "salaamabank",
            "doraleh", "djibouti",
        ],
        "anchor_geo_names": ["Djibouti-Ville", "Port de Doraleh"],
        "terms": [
            "djiboutitelecom", "presidence.dj", "police.dj", "evisa.gouv.dj", "lanation.dj",
            "intnet.dj", "gouv.dj", "cndhd.dj", "dpfza", "bcimr", "salaamabank",
            "ransomware", "rançongiciel", "phishing", "hameçonnage", "ddos", "exfiltration",
            "apt", "sabotage câble", "cable sabotage", "cable cut", "data breach",
            "fuite de données", "typosquatting", "lookalike", "zero-day", "cve-",
        ],
        "extra_regex": r"(?:(?<!\w)\.dj(?!\w)|\bCVE-(?:1999|20[0-3]\d)-\d{4,7}\b)",
        "locations": [],
    },
    # =================== CERCLE 2 : FRONTIÈRES IMMÉDIATES ===================
    {
        "zone_id": "corridor_ethiopie",
        "zone_label": "Corridor Éthiopie (Galafi, Guelileh, Afar, Addis–Djibouti)",
        "ring": 2,
        "default_threat_type": "frontalier",
        "is_direct_djibouti": False,
        "direct_djibouti_terms": [
            "galafi", "guelileh", "dikhil", "ali sabieh", "ali-sabieh",
            "corridor addis-djibouti", "addis-djibouti", "ethio-djibouti", "djibouti",
            "غالافي", "ጋላፊ",
        ],
        "anchor_geo_names": ["Galafi", "Guelileh", "Semera (Afar)", "Dire Dawa", "Addis-Abeba"],
        "terms": [
            "Addis-Abeba", "Addis Ababa", "corridor Addis-Djibouti", "Addis-Djibouti",
            "Galafi", "Guelileh", "Dire Dawa", "Dire-Dawa", "Semera", "Afar", "Amhara",
            "Bahir Dar", "Gondar", "Mekelle", "Mekele", "Tigré", "Tigray", "Oromia",
            "Oromiya", "Jijiga", "Jigjiga", "Galabat", "Éthiopie", "Ethiopie", "Ethiopia",
            "Ethio-Djibouti Railway", "EDR", "Abiy Ahmed", "FANO", "TPLF", "OLA", "OLF-Shene",
            "غالافي", "أديس أبابا", "ጋላፊ", "አዲስ አበባ", "ትግራይ", "አማራ", "አፋር",
        ],
        "locations": [
            "galafi", "guelileh", "addis-abeba", "addis ababa", "dire dawa", "semera",
            "afar", "amhara", "bahir dar", "gondar", "mekelle", "tigré", "tigray",
            "oromia", "jijiga", "galabat", "غالافي", "ጋላፊ",
        ],
    },
    {
        "zone_id": "frontiere_somalie_somaliland",
        "zone_label": "Frontière Somalie & Somaliland (Loyada, Zeila, Awdal, Berbera)",
        "ring": 2,
        "default_threat_type": "frontalier",
        "is_direct_djibouti": False,
        "direct_djibouti_terms": [
            "loyada", "lowya caddo", "zeila", "saylac", "awdal", "djibouti", "لويادا", "زيلع",
        ],
        "anchor_geo_names": ["Loyada", "Zeila / Saylac", "Port de Berbera", "Hargeisa (Somaliland)", "Mogadiscio"],
        "terms": [
            "Loyada", "Lowya Caddo", "Zeila", "Saylac", "Awdal", "Berbera", "Hargeisa",
            "Hargeysa", "Somaliland", "Somalie", "Somalia", "Mogadiscio", "Mogadishu",
            "Muqdisho", "Las Anod", "Laascaanood", "Puntland", "Bosaso", "Bossaso",
            "Garowe", "Kismayo", "Kismaayo", "Galmudug", "Marka", "Jubaland",
            "Al-Shabaab", "Al-Chabab", "Al-Shabab", "Hassan Sheikh Mohamud",
            "Hassan Sheikh", "Xasan Sheekh", "AUSSOM", "ATMIS", "NISA",
            "لويادا", "زيلع", "بربرة", "هرجيسا", "مقديشو", "الصومال", "حركة الشباب",
        ],
        "locations": [
            "loyada", "lowya caddo", "zeila", "saylac", "awdal", "berbera", "hargeisa",
            "las anod", "puntland", "bosaso", "garowe", "kismayo", "mogadiscio",
            "mogadishu", "marka", "galmudug", "لويادا", "زيلع", "بربرة",
        ],
    },
    {
        "zone_id": "frontiere_erythree",
        "zone_label": "Frontière Érythrée (Ras Doumeira, Obock, Assab)",
        "ring": 2,
        "default_threat_type": "frontalier",
        "is_direct_djibouti": False,
        "direct_djibouti_terms": [
            "ras doumeira", "doumeira", "dumeira", "moulhoule", "obock", "djibouti", "رأس دميرة",
        ],
        "anchor_geo_names": ["Ras Doumeira", "Port d'Assab", "Obock", "Asmara"],
        "terms": [
            "Ras Doumeira", "Doumeira", "Dumeira", "Moulhoule", "Assab", "Aseb",
            "Massawa", "Mitsiwa", "Asmara", "Érythrée", "Erythree", "Eritrea",
            "Isaias Afwerki", "رأس دميرة", "عصب", "أسمرة", "አሰብ", "አስመራ",
        ],
        "locations": [
            "ras doumeira", "doumeira", "dumeira", "moulhoule", "assab", "aseb",
            "massawa", "asmara", "رأس دميرة", "عصب",
        ],
    },
    # =============== CERCLE 3 : PÉRIPHÉRIE & DÉBORDEMENT ===============
    {
        "zone_id": "maritime_mer_rouge_yemen",
        "zone_label": "Mer Rouge, Détroit de Bab el-Mandeb & Yémen",
        "ring": 3,
        "default_threat_type": "maritime",
        "is_direct_djibouti": False,
        "direct_djibouti_terms": [
            "au large de djibouti", "près de djibouti", "côtes de djibouti", "off djibouti",
            "bab el-mandeb", "bab-el-mandeb", "bab al-mandab", "périm", "mayyun",
            "câble sous-marin", "submarine cable", "subsea cable", "باب المندب",
        ],
        "anchor_geo_names": ["Détroit de Bab el-Mandeb", "Île de Périm (Mayyun)", "Mer Rouge", "Golfe d'Aden", "Port d'Hodeida"],
        "terms": [
            "Bab el-Mandeb", "Bab-el-Mandeb", "Bab al-Mandab", "Bab el Mandeb",
            "Mer Rouge", "Red Sea", "Golfe d'Aden", "Gulf of Aden", "Périm", "Perim", "Mayyun",
            "Hodeïda", "Hodeida", "Hodeidah", "Al Hudaydah", "Mokha", "Mocha", "Taiz",
            "Lahj", "Aden", "Sanaa", "Sana'a", "Yémen", "Yemen", "Marib", "Hadramaut",
            "câble sous-marin", "submarine cable", "subsea cable",
            "Houthis", "Houthi", "Ansar Allah", "Yahya Saree", "EUNAVFOR Aspides", "Aspides",
            "AQPA", "AQAP",
            "باب المندب", "البحر الأحمر", "خليج عدن", "الحديدة", "الحوثيون", "أنصار الله", "اليمن", "تعز", "لحج",
        ],
        "locations": [
            "bab el-mandeb", "bab-el-mandeb", "bab al-mandab", "mer rouge", "red sea",
            "golfe d'aden", "gulf of aden", "périm", "mayyun", "hodeïda", "hodeida",
            "hodeidah", "mokha", "taiz", "lahj", "aden", "sanaa", "باب المندب", "البحر الأحمر",
        ],
    },
    {
        "zone_id": "terrorisme_trafics_desinfo",
        "zone_label": "Terrorisme, Trafics Transfrontaliers & Désinformation",
        "ring": 3,
        "default_threat_type": "terrorisme",
        "is_direct_djibouti": False,
        "direct_djibouti_terms": [
            "djibouti", "galafi", "guelileh", "loyada", "doraleh", "obock", "ras doumeira",
        ],
        "anchor_geo_names": ["Djibouti-Ville", "Loyada", "Galafi"],
        "terms": [
            "al-shabaab", "al-chabab", "al-shabab", "aqpa", "aqap",
            "attentat", "ied", "suicide bombing", "missile", "drone", "frappe",
            "embuscade", "ambush", "otage", "hostage", "cellule terroriste", "terrorist cell",
            "trafic d'armes", "arms smuggling", "contrebande", "smuggling",
            "trafic de migrants", "passeurs", "human trafficking",
            "stupéfiants", "khat", "saisie douanière", "seizure", "blanchiment", "money laundering",
            "campagne coordonnée", "rumeur", "rumor", "deepfake", "propagande", "propaganda",
            "manipulation", "désinformation", "disinformation", "fake news", "infox",
        ],
        "locations": [],
    },
]


def _compile_zone_regex(terms: List[str], extra_regex: Optional[str] = None) -> re.Pattern:
    sorted_terms = sorted({t.strip() for t in terms if t and len(t.strip()) >= 2}, key=len, reverse=True)
    escaped = [re.escape(t) for t in sorted_terms]
    core = rf"(?<!\w)(?:{'|'.join(escaped)})(?!\w)" if escaped else ""
    if extra_regex and core:
        pattern_str = f"(?:{core}|{extra_regex})"
    else:
        pattern_str = extra_regex or core
    return re.compile(pattern_str, re.IGNORECASE | re.UNICODE)


DJIBOUTI_THREAT_ZONES: Dict[str, Dict[str, Any]] = {}
for _z in _ZONE_PATTERNS_RAW:
    ring_num = int(_z["ring"])
    DJIBOUTI_THREAT_ZONES[_z["zone_id"]] = {
        "zone_id": _z["zone_id"],
        "zone_label": _z["zone_label"],
        "ring": ring_num,
        "ring_label": _RING_LABELS.get(ring_num, "Périphérie"),
        "default_threat_type": _z["default_threat_type"],
        "is_direct_djibouti": _z["is_direct_djibouti"],
        "anchor_geo_names": list(_z["anchor_geo_names"]),
        "pattern": _compile_zone_regex(_z["terms"], _z.get("extra_regex")),
        "direct_pattern": _compile_zone_regex(_z["direct_djibouti_terms"]),
        "location_terms": set(_z["locations"]),
    }

# Détecteurs spécialisés pour le routage Djibouti-First
_DJIBOUTI_CORE_RE = _compile_zone_regex([
    "djibouti", "djibouti-ville", "djibouti city", "balbala", "boulaos", "ras dika",
    "ambouli", "pk12", "arta", "ali sabieh", "ali-sabieh", "dikhil", "tadjourah",
    "tadjoura", "obock", "doraleh", "damerjog", "douanes djibouti", "contrôles douaniers",
    "police nationale", "sdat", "djiboutien", "djiboutiens", "djiboutienne",
    "patriotes djiboutiens", "jabuuti", "جيبوتي", "تاجورة", "أوبوك", "دخيل", "علي صبيح", "ጂቡቲ",
])

_DJIBOUTI_INFRA_RE = _compile_zone_regex([
    "doraleh", "port de doraleh", "damerjog", "sgtd", "dmp", "dpfza",
    "zone de libre-échange", "zone franche", "pôle logistique", "site logistique",
    "camp lemonnier", "lemonnier", "chabelley", "ba 188", "ffdj",
    "base aérienne", "base militaire", "base navale",
    "djibouti telecom", "interconnexion électrique", "ethio-djibouti railway",
    "chemin de fer", "câble sous-marin", "submarine cable", "subsea cable",
    "aéroport ambouli", "oddeg", "دوراليه", "داميرجوج",
])

_DJIBOUTI_OFFSHORE_RE = _compile_zone_regex([
    "au large de djibouti", "près de djibouti", "côtes de djibouti",
    "off djibouti", "near djibouti", "djibouti coast",
])

_DIRECT_BORDER_ETH_RE = _compile_zone_regex([
    "galafi", "guelileh", "corridor addis-djibouti", "addis-djibouti",
    "ethio-djibouti", "غالافي", "ጋላፊ",
])
_DIRECT_BORDER_SOM_RE = _compile_zone_regex([
    "loyada", "lowya caddo", "zeila", "saylac", "لويادا", "زيلع",
])
_DIRECT_BORDER_ERI_RE = _compile_zone_regex([
    "ras doumeira", "doumeira", "dumeira", "moulhoule", "رأس دميرة",
])

_DJIBOUTI_CYBER_RE = _compile_zone_regex(
    [
        "djiboutitelecom", "presidence.dj", "police.dj", "evisa.gouv.dj",
        "lanation.dj", "gouv.dj", "intnet.dj", "cndhd.dj", "bcimr", "salaamabank",
    ],
    extra_regex=r"(?<!\w)\.dj(?!\w)",
)

_HORN_CYBER_RE = _compile_zone_regex(
    [
        "djibouti", "djiboutitelecom", "presidence", "doraleh", "lanation",
        "ethiopia", "ethiopie", "éthiopie", "somalia", "somalie", "somaliland",
        "eritrea", "érythrée", "erythree", "yemen", "yémen", "kenya", "sudan", "soudan",
        "(dj)", "(et)", "(so)", "(er)", "(ye)", "(ke)", "(sd)",
    ],
    extra_regex=r"(?<!\w)\.dj(?!\w)",
)

# Exclusions bruit non-sécuritaire (sport, divertissement, faits divers bénins, hors-théâtre)
_NOISE_ARTICLE_RE = _compile_zone_regex([
    "championnat national", "football", "sofascore", "scores en direct", "h2h",
    "garde-cotes fc", "garde-côtes fc", "as tadjourah", "as port", "guelleh batal",
    "star academy", "koh-lanta", "12 coups de midi", "pâtissière",
    "dialogue parents-école", "réussite scolaire", "parc dédié à la biodiversité",
    "travaux de bitumage", "british council", "concours pour les emplois",
    "concours de la fonction publique", "inspection du travail", "gestion et au management",
    "droit de la famille", "interdit définitivement aux hommes",
    "catégories de femmes", "top 2 des tribus", "virage requin-baleine",
    "rencontre l'ambassadeur", "meets djibouti ambassador", "coopération médiatique",
    "directeur général de qna", "directeur général de l'anq", "agence de presse du qatar",
    "médicaments et du matériel médical", "salon du livre",
])

_OUT_OF_THEATER_TITLE_RE = _compile_zone_regex([
    "cuba", "la havane", "havana", "cracovie", "pologne", "poland", "ukraine",
    "russie", "russia", "canada", "rgpd", "e-evidence", "antisémitisme",
    "europe", "kacper rekawek", "groenland",
])

# Signaux de menace / sécurité (`threat_cue`)
_CUE_TERRORISME_RE = _compile_zone_regex([
    "al-shabaab", "al-chabab", "al-shabab", "aqpa", "aqap", "houthis", "ansar allah",
    "attentat", "ied", "suicide bombing", "missile", "drone", "frappe", "airstrike",
    "embuscade", "ambush", "otage", "hostage", "cellule terroriste", "terrorist cell",
    "terrorisme", "terrorism", "attaque", "attack", "explosion", "kamikaze",
    "avions de guerre", "combattants", "milice", "milices", "khawarij",
])
_CUE_CYBER_RE = _compile_zone_regex(
    [
        "ransomware", "rançongiciel", "phishing", "hameçonnage", "ddos", "exfiltration",
        "apt", "sabotage câble", "cable sabotage", "cable cut", "data breach",
        "fuite de données", "typosquatting", "lookalike", "zero-day", "cyberattaque", "cyberattack",
    ],
    extra_regex=r"(?:(?<!\w)\.dj(?!\w)|\bCVE-(?:1999|20[0-3]\d)-\d{4,7}\b)",
)
_CUE_MARITIME_RE = _compile_zone_regex([
    "bab el-mandeb", "bab-el-mandeb", "bab al-mandab", "mer rouge", "red sea",
    "golfe d'aden", "gulf of aden", "câble sous-marin", "submarine cable", "subsea cable",
    "navire", "tanker", "cargo", "vessel", "maritime", "marin", "marins", "aspides",
    "piraterie", "piracy", "détournement", "hijack",
])
_CUE_FRONTALIER_RE = _compile_zone_regex([
    "galafi", "guelileh", "loyada", "lowya caddo", "ras doumeira", "doumeira", "dumeira",
    "zeila", "saylac", "assab", "galabat", "frontière", "border", "transfrontalières",
    "incursion", "accrochage", "tirs", "clashes", "déploiement", "renforts",
    "fermeture frontière", "border closure", "ferme le poste frontière", "fermeture du passage",
    "rappelle l'ambassadeur", "état agresseur",
])
_CUE_TRAFICS_RE = _compile_zone_regex([
    "trafic d'armes", "arms smuggling", "contrebande", "smuggling",
    "chaîne d'approvisionnement", "chaîne d’approvisionnement", "réseau secret",
    "composants d'armes", "composants d’armes", "contrôles douaniers", "contourne les contrôles",
    "trafic de migrants", "passeurs", "human trafficking",
    "stupéfiants", "khat", "saisie douanière", "seizure", "blanchiment", "money laundering",
    "interdire les transferts", "transferts de fonds",
])
_CUE_DESINFO_RE = _compile_zone_regex([
    "campagne coordonnée", "rumeur", "rumor", "deepfake", "propagande", "propaganda",
    "manipulation", "désinformation", "disinformation", "fake news", "infox",
    "commerce politique", "ingérence", "neutralité",
])
_CUE_SECURITE_INTERIEURE_RE = _compile_zone_regex([
    "pression migratoire", "pressions migratoires", "réfugiés", "afflux",
    "police nationale", "sdat", "gendarmerie", "garde-côtes", "chef d'état-major",
    "chef d’état-major", "ministre de la défense", "armée", "sécurité nationale",
    "manifestation", "émeute", "arrestation", "interpellation", "crise", "tension",
    "tensions", "alerte sécurité", "porté disparu", "portés disparus", "blessés",
    "neutralité de djibouti", "contrôles douaniers", "mouvement awdal", "patriotes djiboutiens",
])
_CUE_INFRA_VITALE_RE = _compile_zone_regex([
    "doraleh", "damerjog", "sgtd", "dpfza", "pôle logistique", "site logistique",
    "zone de libre-échange", "interconnexion électrique", "base aérienne", "ba 188",
    "camp lemonnier", "base militaire", "câble sous-marin", "port sur la mer rouge",
])

_THREAT_CUE_WEIGHTS: Dict[str, int] = {
    "terrorisme": 20,
    "cyber": 18,
    "trafics": 17,
    "securite_interieure": 16,
    "maritime": 15,
    "frontalier": 15,
    "infrastructure_vitale": 13,
    "desinformation": 12,
}

_EXTRA_LOC_RE = _compile_zone_regex(["Guelileh", "Camp Lemonnier", "Chabelley", "Lemonnier", "Balbala", "Arta"])
_IOC_TOKEN_RE = re.compile(
    r"(?:\bCVE-(?:1999|20[0-3]\d)-\d{4,7}\b"
    r"|\b[a-zA-Z0-9][a-zA-Z0-9-]{1,61}\.dj\b"
    r"|\b(?:25[0-5]|2[0-4]\d|1\d\d|[1-9]?\d)(?:\[\.\]|\.){1}(?:25[0-5]|2[0-4]\d|1\d\d|[1-9]?\d)(?:\[\.\]|\.){1}(?:25[0-5]|2[0-4]\d|1\d\d|[1-9]?\d)(?:\[\.\]|\.){1}(?:25[0-5]|2[0-4]\d|1\d\d|[1-9]?\d)\b"
    r"|\b[a-fA-F0-9]{32,64}\b)",
    re.IGNORECASE,
)
_THREAT_CLAIM_ARTICLE_RE = re.compile(r"^ARTICLE-(\d+):", re.IGNORECASE)
_FB_DRIFT_EVENT_TYPES = {
    "name_changed",
    "avatar_changed",
    "bio_changed",
    "followers_spike",
    "page_unavailable",
    "page_restored",
    "post_edited",
    "post_deleted",
    "post_restored",
}

# Entités/lieux trop larges qui créaient des fusions « boule de neige » entre événements sans lien
_BROAD_ANCHORS: Set[str] = {
    "djibouti",
    "djibouti-ville",
    "djibouti city",
    "éthiopie",
    "ethiopie",
    "ethiopia",
    "somalie",
    "somalia",
    "somaliland",
    "érythrée",
    "erythree",
    "eritrea",
    "yémen",
    "yemen",
    "mer rouge",
    "red sea",
    "golfe d'aden",
    "gulf of aden",
    "mer rouge / bab-el-mandeb",
    "corne de l'afrique",
    "afrique de l'est",
    "soudan",
    "sudan",
    "arabie saoudite",
    "saudi arabia",
    "états-unis",
    "united states",
    "chine",
    "china",
    "france",
    "qatar",
    "turquie",
    "houthis",
    "houthi",
    "houthis / ansar allah",
    "ansar allah",
    "al-shabaab",
    "al-chabab",
    "al-shabab",
    "aussom / atmis",
    "igad",
    "onu",
    "union africaine",
    "ismail omar guelleh",
    "ismaïl omar guelleh",
    "abiy ahmed",
    "hassan sheikh mohamud",
    "isaias afwerki",
    "milice fano",
    "ola / olf-shene",
    "sanaa",
    "mogadiscio",
    "mogadishu",
    "addis-abeba",
    "addis ababa",
}

# Mots trop génériques dans les titres (pour éviter qu'un seul mot commun fusionne 200 dépêches)
_BROAD_TITLE_TOKENS: Set[str] = {
    "djibouti", "djiboutien", "djiboutiens", "djiboutienne",
    "somalie", "somalia", "somaliland", "somali", "somalienne",
    "ethiopie", "éthiopie", "ethiopia", "ethiopien", "éthiopien",
    "yemen", "yémen", "yemenite", "yéménite", "yemenites", "yéménites",
    "erythree", "érythrée", "eritrea", "soudan", "sudan", "soudanais",
    "houthis", "houthi", "ansar", "allah", "shabaab", "chabab", "shabab",
    "afrique", "corne", "region", "région", "regional", "régional",
    "armee", "armée", "forces", "militaire", "militaires", "securite", "sécurité",
    "gouvernement", "ministre", "ministere", "ministère", "president", "président",
    "etat", "état", "pays", "national", "nationale", "local", "locales",
    "actualites", "actualités", "guerre", "attaque", "attaques", "frappe", "frappes",
    "contre", "alors", "face", "lors", "dans", "pour", "avec", "entre", "apres", "après",
    "selon", "plus", "vers", "sous", "cette", "sont", "tout", "tous", "leur", "leurs",
    "comme", "nouveau", "nouvelle", "nouveaux", "journal", "dawan", "africa",
    "nation", "online", "times", "standard", "voice", "media", "news",
    "saoudite", "arabie", "riyad", "etats", "états", "unis", "chine",
    "milice", "milices", "combats", "tensions", "crise", "alerte", "urgence",
    "urgent", "mise", "jour", "suite", "fait", "faire", "appel", "appelle",
}

_CORRIDOR_GEO_POINTS_FALLBACK: Dict[str, Dict[str, Any]] = {
    name: loc for name, loc in _LOCATION_BY_NAME.items()
}
_CORRIDOR_GEO_POINTS_FALLBACK.update(_EXTRA_STRATEGIC_POINTS)

_DJIBOUTI_SOURCE_RE = re.compile(
    r"(?:djibouti|la nation|rtd|agence djiboutienne|\badi\b|\.dj\b|douanes djibouti|patriotes djiboutiens)",
    re.IGNORECASE,
)


# ---------------------------------------------------------------------------
# MODÈLE INTERNE DE SIGNAL MULTI-FLUX
# ---------------------------------------------------------------------------

@dataclass
class SignalRecord:
    ref_id: str
    source_type: str  # article | fb_post | fb_event | ioc | surface | advisory | threat_feed | diff
    source_id: int
    flux_type: str    # article | socmint_fb | cyber | page_diff
    source_name: str
    source_key: str
    title: str
    text_blob: str
    published_at: str
    url: str = ""
    parent_article_id: Optional[int] = None
    ai_cluster_id: Optional[str] = None
    entities: Set[str] = field(default_factory=set)
    locations: Set[str] = field(default_factory=set)
    iocs: Set[str] = field(default_factory=set)
    tokens: Set[str] = field(default_factory=set)
    title_tokens: Set[str] = field(default_factory=set)
    specific_anchors: Set[str] = field(default_factory=set)
    zones: Set[str] = field(default_factory=set)
    primary_zone: Optional[str] = None
    cues: Set[str] = field(default_factory=set)
    geo_points: Dict[str, Dict[str, Any]] = field(default_factory=dict)
    is_direct_djibouti: bool = False
    is_direct_in_title: bool = False
    is_djibouti_source: bool = False
    is_independent_critical_cyber: bool = False
    force_desinfo_cue: bool = False
    fb_page_key: Optional[str] = None
    meta: Dict[str, Any] = field(default_factory=dict)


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


def _extract_geo_and_locations(
    text_blob: str,
    existing_geo_json: Optional[str] = None,
) -> Tuple[Set[str], Dict[str, Dict[str, Any]]]:
    loc_names: Set[str] = set()
    points: Dict[str, Dict[str, Any]] = {}

    if existing_geo_json:
        parsed = _safe_json_loads(existing_geo_json, [])
        if isinstance(parsed, list):
            for p in parsed:
                if isinstance(p, dict) and p.get("name"):
                    cname = str(p["name"])
                    loc_names.add(cname.casefold())
                    if "lat" in p and "lon" in p:
                        points[cname] = {
                            "name": cname,
                            "lat": float(p["lat"]),
                            "lon": float(p["lon"]),
                            "country": str(p.get("country") or ""),
                            "geo_type": str(p.get("geo_type") or ""),
                            "color": str(p.get("color") or "#3b82f6"),
                        }

    detected = get_geo_matcher().detect(text_blob)
    for loc in detected:
        cname = loc["name"]
        loc_names.add(cname.casefold())
        points.setdefault(
            cname,
            {
                "name": cname,
                "lat": float(loc["lat"]),
                "lon": float(loc["lon"]),
                "country": loc.get("country", ""),
                "geo_type": loc.get("geo_type", ""),
                "color": loc.get("color", "#3b82f6"),
            },
        )

    for m in _EXTRA_LOC_RE.finditer(text_blob or ""):
        raw = m.group(0).casefold()
        if "guelileh" in raw:
            cname = "Guelileh"
        elif "chabelley" in raw:
            cname = "Chabelley"
        elif "balbala" in raw:
            cname = "Balbala"
        elif "arta" in raw:
            cname = "Arta"
        else:
            cname = "Camp Lemonnier"
        loc_names.add(cname.casefold())
        if cname in _EXTRA_STRATEGIC_POINTS:
            points.setdefault(cname, dict(_EXTRA_STRATEGIC_POINTS[cname]))

    return loc_names, points


def _extract_iocs_tokens(text_blob: str, extra_values: Iterable[str] = ()) -> Set[str]:
    out: Set[str] = set()
    for val in extra_values:
        v = str(val or "").strip().replace("[.]", ".").casefold()
        if len(v) >= 3 and "@" not in v and not v.startswith("t.me/"):
            out.add(v)
    for m in _IOC_TOKEN_RE.finditer(text_blob or ""):
        v = m.group(0).strip().replace("[.]", ".").casefold()
        if len(v) >= 4:
            out.add(v)
    return out


def _determine_primary_zone(sig: SignalRecord) -> Optional[str]:
    """
    Détermine la zone primaire unique d'un signal selon la doctrine des 3 cercles SDAT :
    1. Cyber `.dj` / parc national (Cercle 1)
    2. Postes frontières directs Djibouti : Galafi/Guelileh, Loyada/Zeila, Ras Doumeira (Cercle 2 prioritaire)
    3. Ports, infrastructures vitales & bases à Djibouti (Cercle 1)
    4. Mer Rouge / attaque maritime au large de Djibouti (Cercle 3 à impact direct Djibouti)
    5. Djibouti Territoire National & Sécurité Intérieure (Cercle 1 — Pilier #1)
    6. Corridors & périphérie régionale (scoring titre prioritaire sur le corps pour éviter les dérives)
    """
    title_l = sig.title or ""
    lead_blob = f"{title_l}\n{sig.text_blob[:650]}"

    # 1. Cyber .dj & parc critique
    if sig.flux_type == "cyber":
        is_dj_cyber = bool(
            _DJIBOUTI_CYBER_RE.search(lead_blob)
            or _DJIBOUTI_CORE_RE.search(lead_blob)
            or sig.source_type in ("surface", "advisory")
        )
        sig.is_direct_djibouti = sig.is_direct_djibouti or is_dj_cyber
        sig.is_direct_in_title = sig.is_direct_in_title or is_dj_cyber
        return "cyber_surface_dj"
    if "cyber" in sig.cues and (_DJIBOUTI_CYBER_RE.search(lead_blob) or _DJIBOUTI_CORE_RE.search(lead_blob)):
        sig.is_direct_djibouti = True
        sig.is_direct_in_title = True
        return "cyber_surface_dj"

    # 2. Postes frontières directs (Galafi / Loyada / Ras Doumeira)
    if _DIRECT_BORDER_ETH_RE.search(title_l) or (
        _DIRECT_BORDER_ETH_RE.search(lead_blob) and "frontalier" in sig.cues
    ):
        sig.is_direct_djibouti = True
        sig.is_direct_in_title = bool(_DIRECT_BORDER_ETH_RE.search(title_l)) or sig.flux_type != "article"
        return "corridor_ethiopie"
    if _DIRECT_BORDER_SOM_RE.search(title_l) or (
        _DIRECT_BORDER_SOM_RE.search(lead_blob) and bool(sig.cues & {"frontalier", "terrorisme"})
    ):
        sig.is_direct_djibouti = True
        sig.is_direct_in_title = bool(_DIRECT_BORDER_SOM_RE.search(title_l)) or sig.flux_type != "article"
        return "frontiere_somalie_somaliland"
    if _DIRECT_BORDER_ERI_RE.search(lead_blob):
        sig.is_direct_djibouti = True
        sig.is_direct_in_title = bool(_DIRECT_BORDER_ERI_RE.search(title_l)) or sig.flux_type != "article"
        return "frontiere_erythree"

    # 3. Ports, bases militaires & infrastructures vitales à Djibouti (Cercle 1)
    has_dj_in_lead = bool(_DJIBOUTI_CORE_RE.search(lead_blob)) or sig.is_djibouti_source
    if _DJIBOUTI_INFRA_RE.search(title_l) and has_dj_in_lead:
        sig.is_direct_djibouti = True
        sig.is_direct_in_title = True
        return "ports_bases_djibouti"
    if _DJIBOUTI_INFRA_RE.search(lead_blob) and bool(_DJIBOUTI_CORE_RE.search(title_l)):
        # Si le titre porte explicitement sur la contrebande / douanes / réfugiés / SOCMINT, priorité Sécurité Intérieure
        if not bool(sig.cues & {"trafics", "desinformation"}) and "réfugié" not in title_l.casefold():
            sig.is_direct_djibouti = True
            sig.is_direct_in_title = True
            return "ports_bases_djibouti"

    # 4. Attaque maritime explicitement au large de Djibouti / Bab el-Mandeb
    if _DJIBOUTI_OFFSHORE_RE.search(title_l) or (
        "maritime" in sig.cues
        and bool(DJIBOUTI_THREAT_ZONES["maritime_mer_rouge_yemen"]["direct_pattern"].search(title_l))
        and not bool(sig.cues & {"trafics"})
    ):
        sig.is_direct_djibouti = True
        sig.is_direct_in_title = True
        return "maritime_mer_rouge_yemen"

    # 5. CŒUR NATIONAL : DJIBOUTI (Territoire National, Sécurité Intérieure, Douanes, SOCMINT)
    if _DJIBOUTI_CORE_RE.search(title_l) or (
        sig.flux_type in ("socmint_fb", "page_diff") and has_dj_in_lead
    ):
        sig.is_direct_djibouti = True
        sig.is_direct_in_title = True
        return "djibouti_interieur"
    if sig.is_djibouti_source and has_dj_in_lead and not _OUT_OF_THEATER_TITLE_RE.search(title_l):
        other_title_zones = [
            zid
            for zid in ("corridor_ethiopie", "frontiere_somalie_somaliland", "frontiere_erythree", "maritime_mer_rouge_yemen")
            if DJIBOUTI_THREAT_ZONES[zid]["pattern"].search(title_l)
        ]
        if not other_title_zones:
            sig.is_direct_djibouti = True
            sig.is_direct_in_title = True
            return "djibouti_interieur"

    # 6. Routage régional précis : titre d'abord (évite qu'un footer ou une mention incidente déplace le pays)
    regional_order = (
        "corridor_ethiopie",
        "frontiere_somalie_somaliland",
        "frontiere_erythree",
        "maritime_mer_rouge_yemen",
        "terrorisme_trafics_desinfo",
    )
    title_scores: Dict[str, int] = {}
    for zid in regional_order:
        matches = DJIBOUTI_THREAT_ZONES[zid]["pattern"].findall(title_l)
        if matches:
            title_scores[zid] = len(matches)
    if title_scores:
        # Préférer les zones géographiques aux catch-all `terrorisme_trafics_desinfo`
        best = max(
            title_scores.keys(),
            key=lambda z: (1 if z != "terrorisme_trafics_desinfo" else 0, title_scores[z]),
        )
        return best

    lead_scores: Dict[str, int] = {}
    for zid in regional_order:
        matches = DJIBOUTI_THREAT_ZONES[zid]["pattern"].findall(lead_blob)
        if matches:
            lead_scores[zid] = len(matches)
    if lead_scores:
        best = max(
            lead_scores.keys(),
            key=lambda z: (1 if z != "terrorisme_trafics_desinfo" else 0, lead_scores[z]),
        )
        return best

    if "djibouti_interieur" in sig.zones:
        sig.is_direct_djibouti = True
        return "djibouti_interieur"

    return next(iter(sorted(sig.zones)), None)


def _classify_zones_and_cues(sig: SignalRecord) -> None:
    lead_blob = f"{sig.title}\n{sig.text_blob[:750]}"
    sig.is_djibouti_source = bool(_DJIBOUTI_SOURCE_RE.search(sig.source_name or ""))

    for zid, zcfg in DJIBOUTI_THREAT_ZONES.items():
        matched = False
        if zcfg["pattern"].search(lead_blob):
            matched = True
        elif zid == "cyber_surface_dj" and sig.flux_type == "cyber":
            if sig.source_type in ("surface", "advisory", "threat_feed") or sig.iocs:
                matched = True
        elif zid == "terrorisme_trafics_desinfo" and sig.force_desinfo_cue:
            matched = True

        if matched:
            sig.zones.add(zid)
            if zcfg["direct_pattern"].search(lead_blob):
                sig.is_direct_djibouti = True

    if _CUE_TERRORISME_RE.search(lead_blob):
        sig.cues.add("terrorisme")
    if _CUE_CYBER_RE.search(lead_blob) or sig.flux_type == "cyber":
        sig.cues.add("cyber")
    if _CUE_MARITIME_RE.search(lead_blob):
        sig.cues.add("maritime")
    if _CUE_FRONTALIER_RE.search(lead_blob):
        sig.cues.add("frontalier")
    if _CUE_TRAFICS_RE.search(lead_blob):
        sig.cues.add("trafics")
    if sig.force_desinfo_cue or _CUE_DESINFO_RE.search(lead_blob):
        sig.cues.add("desinformation")
    if _CUE_SECURITE_INTERIEURE_RE.search(lead_blob):
        sig.cues.add("securite_interieure")
    if _CUE_INFRA_VITALE_RE.search(lead_blob):
        sig.cues.add("infrastructure_vitale")

    sig.primary_zone = _determine_primary_zone(sig)
    if sig.primary_zone:
        sig.zones.add(sig.primary_zone)
        if DJIBOUTI_THREAT_ZONES[sig.primary_zone]["ring"] == 1:
            sig.is_direct_djibouti = True


def _stem_title_tokens(tokens: Set[str]) -> Set[str]:
    """Normalisation légère de pluriels/variantes FR/EN pour fusionner les doublons d'un même sujet."""
    out: Set[str] = set()
    for t in tokens:
        if len(t) >= 6 and t.endswith(("ations", "ition", "tions")):
            out.add(t[:6])
        elif len(t) >= 5 and t.endswith(("es", "ts", "rs", "ns", "is")):
            out.add(t[:-1])
        elif len(t) >= 5 and t.endswith("s"):
            out.add(t[:-1])
        else:
            out.add(t)
    return out


def _enrich_signal(
    sig: SignalRecord,
    *,
    existing_entities_json: Optional[str] = None,
    existing_geo_json: Optional[str] = None,
    extra_iocs: Iterable[str] = (),
) -> SignalRecord:
    lead_blob = f"{sig.title}\n{sig.text_blob[:750]}"

    ents = extract_entity_names(existing_entities_json or "")
    if not ents:
        for e in get_entity_matcher().detect_entities(lead_blob):
            if e.get("name"):
                ents.add(str(e["name"]).casefold())
    sig.entities = ents

    locs, points = _extract_geo_and_locations(lead_blob, existing_geo_json=existing_geo_json)
    sig.locations = locs
    sig.geo_points = points
    sig.iocs = _extract_iocs_tokens(lead_blob, extra_iocs)
    sig.tokens = extract_semantic_tokens(f"{sig.title} {sig.text_blob[:500]}")
    sig.title_tokens = _stem_title_tokens(extract_semantic_tokens(sig.title) - _BROAD_TITLE_TOKENS)
    sig.specific_anchors = ((sig.entities | sig.locations) - _BROAD_ANCHORS) | sig.iocs

    _classify_zones_and_cues(sig)
    return sig


def _is_non_security_noise(title: str, flux_type: str) -> bool:
    """Filtre les articles manifestement non-sécuritaires (sport, TV, école, hors-théâtre)."""
    if flux_type != "article":
        return False
    t = (title or "").strip()
    if not t:
        return True
    if _NOISE_ARTICLE_RE.search(t):
        return True
    if _OUT_OF_THEATER_TITLE_RE.search(t):
        return True
    return False


# ---------------------------------------------------------------------------
# COLLECTE MULTI-FLUX UNIFIÉE & DÉDUPLICATION INTER-TABLES (FENÊTRE <= 48H)
# ---------------------------------------------------------------------------

def collect_multi_flux_signals(conn: sqlite3.Connection, hours: int = 24) -> List[SignalRecord]:
    """
    Collecte et normalise l'ensemble des flux SQLite sur `min(hours, retention_raw_hours)` (max 48h).
    100 % déterministe, 0 appel réseau, 0 token LLM.
    """
    settings = get_settings()
    max_hours = max(1, int(getattr(settings, "retention_raw_hours", 48) or 48))
    bounded_hours = max(1, min(int(hours), max_hours))
    retention_cutoff = utc_offset_iso(hours=bounded_hours)

    signals: List[SignalRecord] = []
    article_by_guid: Dict[str, SignalRecord] = {}
    monitor_diff_articles: List[Tuple[str, Optional[datetime]]] = []

    # 1. Articles (presse / RSS / Telegram / Facebook synchronisé / Page Monitor)
    art_rows = conn.execute(
        """
        SELECT a.id, a.guid_hash, a.title, a.title_fr, a.url, a.source_name,
               a.published_at, a.summary, a.content_clean, a.content_fr,
               a.engine, a.keyword_term, a.detected_entities_json, a.geo_mentions_json,
               a.ai_cluster_id, a.image_recycled_flag
        FROM articles a
        WHERE a.published_at >= ?
        ORDER BY a.published_at DESC
        LIMIT 2500
        """,
        (retention_cutoff,),
    ).fetchall()

    for r in art_rows:
        aid = int(r["id"])
        eng = (r["engine"] or "google").strip().lower()
        if eng == "facebook":
            flux_type = "socmint_fb"
        elif eng == "monitor":
            flux_type = "page_diff"
        else:
            flux_type = "article"

        display_title = (r["title_fr"] or r["title"] or "").strip()
        if _is_non_security_noise(display_title, flux_type):
            continue

        body = (r["content_fr"] or r["content_clean"] or r["summary"] or "").strip()
        src_name = (r["source_name"] or "Presse").strip()
        recycled = bool(int(r["image_recycled_flag"] or 0) == 1)

        fb_pk: Optional[str] = None
        if flux_type == "socmint_fb":
            clean_fb = re.sub(r"^(?:facebook\s*[•·\-]\s*|fb\s*[•·\-]\s*)", "", src_name, flags=re.IGNORECASE).strip()
            fb_pk = f"fb_page:{clean_fb.casefold()}"

        sig = SignalRecord(
            ref_id=f"article:{aid}",
            source_type="article",
            source_id=aid,
            flux_type=flux_type,
            source_name=src_name,
            source_key=fb_pk or src_name.casefold(),
            title=display_title or f"Dépêche #{aid}",
            text_blob=f"{display_title}\n{r['title'] or ''}\n{body[:1200]}",
            published_at=r["published_at"] or retention_cutoff,
            url=r["url"] or "",
            ai_cluster_id=r["ai_cluster_id"] or None,
            force_desinfo_cue=recycled,
            fb_page_key=fb_pk,
            meta={"engine": eng, "image_recycled_flag": recycled, "guid_hash": r["guid_hash"] or ""},
        )
        _enrich_signal(
            sig,
            existing_entities_json=r["detected_entities_json"],
            existing_geo_json=r["geo_mentions_json"],
        )
        signals.append(sig)
        if r["guid_hash"]:
            article_by_guid[str(r["guid_hash"])] = sig

        if eng == "monitor" and "#diff-" in (r["url"] or "") and src_name.startswith("Diff • "):
            monitor_diff_articles.append((src_name, _parse_iso_dt(r["published_at"])))

    # 2. Posts SOCMINT Facebook (déduplication contre `articles.guid_hash`)
    fb_post_rows = conn.execute(
        """
        SELECT p.id, p.page_id, p.post_uid, p.post_url, p.author_name, p.text_content,
               p.published_at, p.is_deleted, p.deleted_detected_at,
               p.is_edited, p.edited_detected_at, p.iocs_json, p.phones_json,
               p.hashtags_json, p.mentions_json,
               wp.page_handle, wp.display_name AS page_display_name, wp.page_url
        FROM facebook_page_posts p
        JOIN facebook_watched_pages wp ON wp.id = p.page_id
        WHERE wp.is_active = 1
          AND (
              p.published_at >= ?
              OR (p.deleted_detected_at IS NOT NULL AND p.deleted_detected_at >= ?)
              OR (p.edited_detected_at IS NOT NULL AND p.edited_detected_at >= ?)
          )
        ORDER BY p.published_at DESC
        LIMIT 400
        """,
        (retention_cutoff, retention_cutoff, retention_cutoff),
    ).fetchall()

    for r in fb_post_rows:
        post_uid = str(r["post_uid"] or "")
        fb_guid = hashlib.sha256(f"fb_post:{post_uid}".encode("utf-8")).hexdigest()
        is_deleted = bool(int(r["is_deleted"] or 0) == 1)
        is_edited = bool(int(r["is_edited"] or 0) == 1)
        fb_iocs_raw = _safe_json_loads(r["iocs_json"], [])
        fb_phones_raw = _safe_json_loads(r["phones_json"], [])
        fb_iocs_vals = [
            (item.get("value_raw") or item.get("value") or str(item)) if isinstance(item, dict) else str(item)
            for item in (fb_iocs_raw if isinstance(fb_iocs_raw, list) else [])
        ]

        page_label = (r["page_display_name"] or r["page_handle"] or r["author_name"] or "Page Facebook").strip()
        page_handle_key = f"fb_page:{(r['page_handle'] or page_label).strip().casefold()}"
        synced_article = article_by_guid.get(fb_guid)
        if synced_article is not None:
            synced_article.source_key = page_handle_key
            synced_article.fb_page_key = page_handle_key
            synced_article.meta["is_deleted"] = is_deleted
            synced_article.meta["is_edited"] = is_edited
            synced_article.meta["iocs_json"] = fb_iocs_raw
            synced_article.meta["phones_json"] = fb_phones_raw
            if is_deleted or is_edited:
                synced_article.force_desinfo_cue = True
                synced_article.cues.add("desinformation")
            for val in fb_iocs_vals:
                v = str(val or "").strip().replace("[.]", ".").casefold()
                if len(v) >= 3 and "@" not in v:
                    synced_article.iocs.add(v)
            continue

        pid = int(r["id"])
        src_name = f"FB · {page_label}"
        text = (r["text_content"] or "").strip()
        first_line = next((ln.strip() for ln in text.splitlines() if len(ln.strip()) >= 6), text[:120])
        title = first_line[:160] if first_line else f"Post Facebook · {page_label}"
        eff_ts = max(
            [ts for ts in (r["published_at"], r["deleted_detected_at"], r["edited_detected_at"]) if ts]
            or [retention_cutoff]
        )

        sig = SignalRecord(
            ref_id=f"fb_post:{pid}",
            source_type="fb_post",
            source_id=pid,
            flux_type="socmint_fb",
            source_name=src_name,
            source_key=page_handle_key,
            title=title,
            text_blob=f"{page_label} {r['page_handle']} {text[:1200]}",
            published_at=eff_ts,
            url=r["post_url"] or r["page_url"] or "",
            force_desinfo_cue=(is_deleted or is_edited),
            fb_page_key=page_handle_key,
            meta={
                "page_handle": r["page_handle"],
                "is_deleted": is_deleted,
                "is_edited": is_edited,
                "iocs_json": fb_iocs_raw,
                "phones_json": fb_phones_raw,
            },
        )
        _enrich_signal(sig, extra_iocs=fb_iocs_vals)
        signals.append(sig)

    # 3. Événements SOCMINT Facebook (Identity Drift / éditions / suppressions)
    fb_ev_rows = conn.execute(
        """
        SELECT e.id, e.page_id, e.event_type, e.severity, e.title, e.old_value, e.new_value,
               e.post_id, e.detected_at,
               wp.page_handle, wp.display_name AS page_display_name, wp.page_url
        FROM facebook_page_events e
        JOIN facebook_watched_pages wp ON wp.id = e.page_id
        WHERE wp.is_active = 1
          AND e.detected_at >= ?
        ORDER BY e.detected_at DESC
        LIMIT 300
        """,
        (retention_cutoff,),
    ).fetchall()

    for r in fb_ev_rows:
        ev_id = int(r["id"])
        ev_type = (r["event_type"] or "").strip()
        page_label = (r["page_display_name"] or r["page_handle"] or "Page Facebook").strip()
        page_handle_key = f"fb_page:{(r['page_handle'] or page_label).strip().casefold()}"
        src_name = f"FB Drift · {page_label}"
        blob = (
            f"{page_label} {r['page_handle']} {ev_type} {r['title'] or ''} "
            f"{r['old_value'] or ''} {r['new_value'] or ''}"
        )
        sig = SignalRecord(
            ref_id=f"fb_event:{ev_id}",
            source_type="fb_event",
            source_id=ev_id,
            flux_type="socmint_fb",
            source_name=src_name,
            source_key=page_handle_key,
            title=(r["title"] or f"Événement Facebook ({ev_type}) · {page_label}")[:200],
            text_blob=blob[:1500],
            published_at=r["detected_at"] or retention_cutoff,
            url=r["page_url"] or "",
            force_desinfo_cue=(ev_type in _FB_DRIFT_EVENT_TYPES),
            fb_page_key=page_handle_key,
            meta={"event_type": ev_type, "severity": r["severity"], "post_id": r["post_id"]},
        )
        _enrich_signal(sig)
        signals.append(sig)

    # 4a. Cyber IOCs qualifiés (exclut `email` et `telegram_handle` non-cyber !)
    ioc_rows = conn.execute(
        """
        SELECT id, article_id, ioc_type, value_raw, value_defanged, context_snippet,
               source_name, confidence, first_seen_at
        FROM cyber_iocs
        WHERE first_seen_at >= ?
        ORDER BY first_seen_at DESC
        LIMIT 400
        """,
        (retention_cutoff,),
    ).fetchall()

    for r in ioc_rows:
        itype = (r["ioc_type"] or "").strip().lower()
        if itype not in _TRUE_CYBER_IOC_TYPES:
            continue
        iid = int(r["id"])
        val_raw = (r["value_raw"] or "").strip()
        val_def = (r["value_defanged"] or val_raw).strip()
        src_name = (r["source_name"] or "CTI IOC").strip()
        parent_aid = int(r["article_id"]) if r["article_id"] is not None else None
        sig = SignalRecord(
            ref_id=f"ioc:{iid}",
            source_type="ioc",
            source_id=iid,
            flux_type="cyber",
            source_name=src_name,
            source_key=f"cyber:{src_name.casefold()}",
            title=f"IOC [{r['ioc_type']}] {val_def}",
            text_blob=f"{r['ioc_type']} {val_raw} {r['context_snippet'] or ''} {src_name}",
            published_at=r["first_seen_at"] or retention_cutoff,
            parent_article_id=parent_aid,
            meta={"ioc_type": r["ioc_type"], "value_raw": val_raw, "confidence": r["confidence"]},
        )
        _enrich_signal(sig, extra_iocs=[val_raw])
        signals.append(sig)

    # 4b. Cyber Surface Alerts (`crt_lookalike` .dj + `threat_claim` pertinents Djibouti/Corne uniquement)
    surf_rows = conn.execute(
        """
        SELECT id, alert_type, brand_name, indicator, indicator_defanged,
               issuer_or_group, severity, detail, status, detected_at
        FROM cyber_surface_alerts
        WHERE detected_at >= ?
        ORDER BY detected_at DESC
        LIMIT 300
        """,
        (retention_cutoff,),
    ).fetchall()

    for r in surf_rows:
        sid = int(r["id"])
        atype = (r["alert_type"] or "").strip()
        indicator = (r["indicator"] or "").strip()
        brand = (r["brand_name"] or "").strip()
        sev = (r["severity"] or "high").strip().lower()
        blob = f"{atype} {brand} {indicator} {r['issuer_or_group'] or ''} {r['detail'] or ''}"

        parent_aid: Optional[int] = None
        if atype == "threat_claim":
            m_art = _THREAT_CLAIM_ARTICLE_RE.match(indicator)
            if m_art:
                parent_aid = int(m_art.group(1))
            elif not _HORN_CYBER_RE.search(blob):
                # Exclut les revendications ransomware hors Djibouti/Corne (ex: AE, US, EU)
                continue

        indep_crit = atype == "crt_lookalike" and sev == "critical"
        src_label = (r["issuer_or_group"] or f"Surface {atype}").strip()
        title = f"[{atype}] {brand or 'Surface .dj'} — {r['indicator_defanged'] or indicator}"[:200]

        sig = SignalRecord(
            ref_id=f"surface:{sid}",
            source_type="surface",
            source_id=sid,
            flux_type="cyber",
            source_name=src_label,
            source_key=f"surface:{atype}:{brand.casefold() or sid}",
            title=title,
            text_blob=blob[:1500],
            published_at=r["detected_at"] or retention_cutoff,
            parent_article_id=parent_aid,
            is_independent_critical_cyber=indep_crit,
            meta={"alert_type": atype, "severity": sev, "status": r["status"], "brand_name": brand},
        )
        _enrich_signal(sig, extra_iocs=[indicator] if atype == "crt_lookalike" else ())
        signals.append(sig)

    # 4c. Cyber Advisories (CISA KEV / CERT-FR matchés au parc)
    adv_rows = conn.execute(
        """
        SELECT id, source, advisory_id, title, cve_ids_json, severity, is_kev,
               published_at, url, summary, matched_techs_json
        FROM cyber_advisories
        WHERE published_at >= ?
          AND matched_techs_json IS NOT NULL
          AND matched_techs_json != '[]'
          AND trim(matched_techs_json) != ''
        ORDER BY published_at DESC
        LIMIT 200
        """,
        (retention_cutoff,),
    ).fetchall()

    for r in adv_rows:
        adv_pk = int(r["id"])
        cves = _safe_json_loads(r["cve_ids_json"], [])
        techs = _safe_json_loads(r["matched_techs_json"], [])
        is_kev = bool(int(r["is_kev"] or 0) == 1)
        src_name = f"Radar {r['source']}"
        blob = f"{r['advisory_id']} {r['title'] or ''} {r['summary'] or ''} {' '.join(str(t) for t in techs)} {' '.join(str(c) for c in cves)}"
        sig = SignalRecord(
            ref_id=f"advisory:{adv_pk}",
            source_type="advisory",
            source_id=adv_pk,
            flux_type="cyber",
            source_name=src_name,
            source_key=f"advisory:{r['source']}",
            title=(r["title"] or r["advisory_id"])[:200],
            text_blob=blob[:1500],
            published_at=r["published_at"] or retention_cutoff,
            url=r["url"] or "",
            is_independent_critical_cyber=is_kev,
            meta={"advisory_id": r["advisory_id"], "is_kev": is_kev, "matched_techs": techs},
        )
        _enrich_signal(sig, extra_iocs=[str(c) for c in cves])
        signals.append(sig)

    # 4d. Cyber Threat Feeds régionaux (filtrés Djibouti / Corne)
    tf_rows = conn.execute(
        """
        SELECT id, feed_source, entry_key, title, actor_or_family, country, sector,
               indicator, indicator_defanged, severity, url, published_at, is_regional, detail
        FROM cyber_threat_feeds
        WHERE published_at >= ?
          AND is_regional = 1
        ORDER BY published_at DESC
        LIMIT 200
        """,
        (retention_cutoff,),
    ).fetchall()

    for r in tf_rows:
        blob = (
            f"{r['title'] or ''} {r['actor_or_family'] or ''} {r['country'] or ''} "
            f"{r['sector'] or ''} {r['indicator'] or ''} {r['detail'] or ''}"
        )
        if not _HORN_CYBER_RE.search(blob):
            continue
        tf_id = int(r["id"])
        sev = (r["severity"] or "high").strip().lower()
        src_name = f"Feed {r['feed_source']}"
        sig = SignalRecord(
            ref_id=f"threat_feed:{tf_id}",
            source_type="threat_feed",
            source_id=tf_id,
            flux_type="cyber",
            source_name=src_name,
            source_key=f"threat_feed:{r['feed_source']}",
            title=(r["title"] or r["entry_key"])[:200],
            text_blob=blob[:1500],
            published_at=r["published_at"] or retention_cutoff,
            url=r["url"] or "",
            is_independent_critical_cyber=(sev == "critical"),
            meta={"feed_source": r["feed_source"], "severity": sev, "actor": r["actor_or_family"]},
        )
        _enrich_signal(sig, extra_iocs=[r["indicator"]] if r["indicator"] else ())
        signals.append(sig)

    # 5. Page Monitor Events (déduplication ±10 min contre articles `engine='monitor'`)
    diff_rows = conn.execute(
        """
        SELECT e.id, e.monitor_id, e.diff_text, e.detected_pdfs_json, e.created_at,
               m.name AS monitor_name, m.url AS monitor_url, m.category
        FROM page_monitor_events e
        JOIN page_monitors m ON m.id = e.monitor_id
        WHERE e.created_at >= ?
        ORDER BY e.created_at DESC
        LIMIT 200
        """,
        (retention_cutoff,),
    ).fetchall()

    for r in diff_rows:
        mon_name = (r["monitor_name"] or "Moniteur").strip()
        expected_art_src = f"Diff • {mon_name}"
        ev_dt = _parse_iso_dt(r["created_at"])

        is_dup_with_article = False
        for art_src, art_dt in monitor_diff_articles:
            if art_src != expected_art_src:
                continue
            if ev_dt is None or art_dt is None:
                is_dup_with_article = True
                break
            if abs((ev_dt - art_dt).total_seconds()) <= 600.0:
                is_dup_with_article = True
                break
        if is_dup_with_article:
            continue

        did = int(r["id"])
        diff_txt = (r["diff_text"] or "").strip()
        title = f"[Changement Officiel] {mon_name}"
        sig = SignalRecord(
            ref_id=f"diff:{did}",
            source_type="diff",
            source_id=did,
            flux_type="page_diff",
            source_name=expected_art_src,
            source_key=f"monitor:{mon_name.casefold()}",
            title=title,
            text_blob=f"{mon_name} {r['category'] or ''} {diff_txt[:1200]}",
            published_at=r["created_at"] or retention_cutoff,
            url=r["monitor_url"] or "",
            meta={"monitor_id": r["monitor_id"]},
        )
        _enrich_signal(sig)
        signals.append(sig)

    return signals


# ---------------------------------------------------------------------------
# CLUSTERING ÉVÉNEMENTIEL DE PRÉCISION (SANS CHAÎNAGE TRANSITIF « BOULE DE NEIGE »)
# ---------------------------------------------------------------------------

_ZONE_SPECIFICITY_ORDER: Dict[str, int] = {
    "cyber_surface_dj": 8,
    "djibouti_interieur": 7,
    "ports_bases_djibouti": 6,
    "corridor_ethiopie": 5,
    "frontiere_somalie_somaliland": 4,
    "frontiere_erythree": 3,
    "maritime_mer_rouge_yemen": 2,
    "terrorisme_trafics_desinfo": 1,
}

_MAX_CLUSTER_SIGNALS = 30


@dataclass
class _EventCluster:
    seed: SignalRecord
    primary_zone: str
    members: List[SignalRecord]
    seed_dt: Optional[datetime]
    core_title_tokens: Set[str]
    core_specific_anchors: Set[str]
    core_iocs: Set[str]
    fb_page_keys: Set[str]


def _cluster_match_score(sig: SignalRecord, cluster: _EventCluster) -> float:
    """
    Évalue l'affinité directe entre un signal `sig` et la graine d'un cluster (ZÉRO transitivité).
    Retourne 0.0 si incompatible, > 0.0 si le signal appartient au même événement.
    """
    if len(cluster.members) >= _MAX_CLUSTER_SIGNALS:
        return 0.0

    # Contrainte temporelle : alignée sur la rétention stricte 48h
    sig_dt = _parse_iso_dt(sig.published_at)
    if sig_dt is not None and cluster.seed_dt is not None:
        if abs((sig_dt - cluster.seed_dt).total_seconds()) > 48 * 3600:
            return 0.0

    # 1. Même cluster sémantique déjà calculé par clustering.py
    if sig.ai_cluster_id and sig.ai_cluster_id == cluster.seed.ai_cluster_id:
        return 1.0

    # 2. Même IOC cyber exact (CVE, domaine .dj, IP, hash)
    shared_iocs = sig.iocs & cluster.core_iocs
    if shared_iocs:
        return 0.95

    # 3. Même page Facebook surveillée (ex: post + event page_restored / post_edited)
    if sig.fb_page_key and sig.fb_page_key in cluster.fb_page_keys:
        return 0.90

    # 4. Compatibilité de zone stricte (même zone primaire ou deux flux Cercle 1 sur une cible exacte)
    same_zone = sig.primary_zone == cluster.primary_zone
    both_ring1 = (
        sig.primary_zone is not None
        and DJIBOUTI_THREAT_ZONES[sig.primary_zone]["ring"] == 1
        and DJIBOUTI_THREAT_ZONES[cluster.primary_zone]["ring"] == 1
    )
    if not same_zone and not (both_ring1 and sig.flux_type != cluster.seed.flux_type):
        return 0.0

    # 5. Similarité forte sur les tokens spécifiques du titre (contre la graine uniquement)
    common_title = sig.title_tokens & cluster.core_title_tokens
    union_title = sig.title_tokens | cluster.core_title_tokens
    title_jaccard = (len(common_title) / len(union_title)) if union_title else 0.0

    if len(common_title) >= 3:
        return 0.70 + min(0.25, title_jaccard)
    if len(common_title) >= 2 and title_jaccard >= 0.18:
        return 0.55 + title_jaccard

    # 5b. Nexus Djibouti Cercle 1 (regroupe proprement un dossier national multi-angles ex:
    # contrebande/douanes Houthis à Djibouti, réfugiés yéménites à Djibouti, pôle logistique saoudien)
    if same_zone and DJIBOUTI_THREAT_ZONES[cluster.primary_zone]["ring"] == 1:
        sig_t = sig.title.casefold()
        seed_t = cluster.seed.title.casefold()
        if "houthi" in sig_t and "houthi" in seed_t and bool(sig.cues & {"trafics", "terrorisme", "securite_interieure"}):
            return 0.68
        if ("réfugié" in sig_t or "migratoir" in sig_t) and ("réfugié" in seed_t or "migratoir" in seed_t):
            return 0.72
        if "12 hectares" in sig_t and "12 hectares" in seed_t:
            return 0.85

    # 6. Corroboration multi-flux (ex: FB post / Page Diff / Surface .dj corroborant un article presse)
    if sig.flux_type != cluster.seed.flux_type:
        shared_anchors = sig.specific_anchors & cluster.core_specific_anchors
        common_body = (sig.tokens & cluster.seed.tokens) - _BROAD_TITLE_TOKENS
        if shared_anchors and len(common_body) >= 1:
            return 0.65 + min(0.2, 0.05 * len(common_body))
        if len(common_body) >= 3:
            return 0.60

    return 0.0


def _select_primary_zone(group: List[SignalRecord]) -> str:
    counts: Counter = Counter()
    for s in group:
        if s.primary_zone:
            counts[s.primary_zone] += 2
        for z in s.zones:
            counts[z] += 1
    if not counts:
        return "djibouti_interieur"

    has_cyber_flux = any(s.flux_type == "cyber" for s in group)
    has_only_terror_cues = all(z == "terrorisme_trafics_desinfo" for z in counts)

    def _rank(zid: str) -> Tuple[int, int, int, int]:
        cnt = counts[zid]
        non_catchall = 1 if (zid != "terrorisme_trafics_desinfo" or has_only_terror_cues) else 0
        cyber_prio = 1 if (zid == "cyber_surface_dj" and has_cyber_flux) else 0
        specificity = _ZONE_SPECIFICITY_ORDER.get(zid, 0)
        return (cnt, non_catchall, cyber_prio, specificity)

    return max(sorted(counts.keys()), key=_rank)


def _compute_independent_counts(group: List[SignalRecord]) -> Tuple[int, int, List[str]]:
    """
    Calcule `distinct_flux_count` et `distinct_sources_count` en excluant toute
    auto-corroboration par signaux cyber dérivés d'un même `parent_article_id`.
    """
    origin_buckets: Dict[str, List[SignalRecord]] = defaultdict(list)
    for s in group:
        if s.parent_article_id is not None:
            okey = f"article:{s.parent_article_id}"
        else:
            okey = s.ref_id
        origin_buckets[okey].append(s)

    distinct_fluxes: Set[str] = set()
    distinct_sources: Set[str] = set()

    for items in origin_buckets.values():
        rep = next((it for it in items if it.source_type == "article"), items[0])
        distinct_fluxes.add(rep.flux_type)
        distinct_sources.add(rep.source_key)

    return len(distinct_fluxes), len(distinct_sources), sorted(distinct_fluxes)


def _score_group(
    group: List[SignalRecord],
    zone_id: str,
    distinct_flux_count: int,
    distinct_sources_count: int,
    now_dt: datetime,
) -> Tuple[int, str, str]:
    """
    Calcule `(threat_score [0..100], severity, threat_type)` selon la doctrine Djibouti-First :
    - Cercle 1 (Djibouti National, Ports/Bases, Cyber .dj) : base 30
    - Cercle 2 (Frontières directes Galafi/Loyada/Ras Doumeira) : base 24 si direct, sinon 14
    - Cercle 3 (Périphérie Mer Rouge/Yémen/Régional) : base 24 si impact direct Djibouti/Bab el-Mandeb,
      sinon base 10 et plafond 72 afin de ne jamais noyer les menaces directes sur Djibouti.
    """
    zcfg = DJIBOUTI_THREAT_ZONES[zone_id]
    ring = int(zcfg["ring"])
    direct_title_hits = sum(1 for s in group if s.is_direct_in_title)
    is_direct = bool(
        ring == 1
        or (direct_title_hits >= 1 and (len(group) <= 2 or direct_title_hits * 2 >= len(group)))
    )

    if ring == 1:
        base_zone = 32
    elif ring == 2:
        base_zone = 24 if is_direct else 14
    else:
        base_zone = 24 if is_direct else 10

    corroboration_flux = min(36, 15 * max(0, distinct_flux_count - 1)) + min(
        16, 4 * min(max(0, distinct_sources_count - 1), 4)
    )

    all_cues: Set[str] = set()
    for s in group:
        all_cues.update(s.cues)

    cue_sum = sum(_THREAT_CUE_WEIGHTS.get(c, 0) for c in all_cues)
    threat_cue = min(32, cue_sum)

    last_dt: Optional[datetime] = None
    for s in group:
        dt = _parse_iso_dt(s.published_at)
        if dt is not None and (last_dt is None or dt > last_dt):
            last_dt = dt
    recency_boost = 0
    if last_dt is not None:
        age_hours = max(0.0, (now_dt - last_dt).total_seconds() / 3600.0)
        if age_hours <= 6.0:
            recency_boost = 8
        elif age_hours <= 12.0:
            recency_boost = 4

    raw_score = base_zone + corroboration_flux + threat_cue + recency_boost
    # Garde-fou anti-noyade : un événement purement périphérique (sans impact direct Djibouti/frontière)
    # reste en veille élevée/alerte précoce sans jamais éclipser une menace directe sur Djibouti.
    if ring == 3 and not is_direct:
        raw_score = min(raw_score, 68)
    elif ring == 2 and not is_direct:
        raw_score = min(raw_score, 70)

    threat_score = max(0, min(100, int(raw_score)))

    if threat_score >= 75:
        severity = "critical"
    elif threat_score >= 55:
        severity = "high"
    elif threat_score >= 35:
        severity = "medium"
    else:
        severity = "low"

    for preferred in (
        "terrorisme",
        "cyber",
        "trafics",
        "securite_interieure",
        "maritime",
        "frontalier",
        "infrastructure_vitale",
        "desinformation",
    ):
        if preferred in all_cues:
            threat_type = preferred
            break
    else:
        threat_type = zcfg["default_threat_type"]

    return threat_score, severity, threat_type


def _build_deterministic_summary(
    group: List[SignalRecord],
    zone_label: str,
    ring_label: str,
    flux_types: List[str],
    distinct_sources_count: int,
    threat_score: int,
    entities: List[str],
) -> str:
    sorted_sigs = sorted(group, key=lambda s: s.published_at, reverse=True)
    flux_str = ", ".join(flux_types)
    ent_str = f" · Entités : {', '.join(entities[:5])}" if entities else ""
    highlights = " | ".join(f"[{s.ref_id}] {s.title[:110]}" for s in sorted_sigs[:3])
    return (
        f"[{ring_label}] {zone_label} — score {threat_score}/100 ({len(group)} signal(aux), "
        f"{distinct_sources_count} source(s) indépendante(s), flux : {flux_str}{ent_str}). "
        f"Éléments clés : {highlights}"
    )[:1200]


def _build_concordance_dict(
    group: List[SignalRecord],
    now_dt: datetime,
    retention_raw_hours: int,
) -> Optional[Dict[str, Any]]:
    zone_id = _select_primary_zone(group)
    zcfg = DJIBOUTI_THREAT_ZONES[zone_id]
    ring = int(zcfg["ring"])
    ring_label = str(zcfg["ring_label"])

    distinct_flux_count, distinct_sources_count, flux_types = _compute_independent_counts(group)
    threat_score, severity, threat_type = _score_group(
        group, zone_id, distinct_flux_count, distinct_sources_count, now_dt
    )
    has_indep_crit_cyber = any(s.is_independent_critical_cyber for s in group)
    has_socmint_or_diff = any(s.flux_type in ("socmint_fb", "page_diff") for s in group)
    all_cues: Set[str] = {c for s in group for c in s.cues}

    # Filtrage anti-bruit strict : exige un vrai signal sécuritaire/stratégique, cyber ou SOCMINT/Diff
    if not all_cues and not has_indep_crit_cyber and not has_socmint_or_diff:
        return None

    is_corroborated = distinct_sources_count >= 2 or distinct_flux_count >= 2
    is_direct_border_or_dj = ring == 1 or any(s.is_direct_in_title for s in group)
    is_mono_flux_priority = (
        has_indep_crit_cyber
        or (ring == 1 and has_socmint_or_diff)
        or (ring == 1 and threat_score >= 46 and bool(all_cues))
        or (is_direct_border_or_dj and threat_score >= 52 and bool(all_cues & {"terrorisme", "cyber", "trafics", "maritime", "frontalier"}))
    )
    if not (is_corroborated or is_mono_flux_priority):
        return None
    # En périphérie non directe (Cercle 2/3 hors Djibouti), exiger au moins 3 sources indépendantes pour éviter le bruit
    if not is_direct_border_or_dj and not has_indep_crit_cyber and distinct_sources_count < 3:
        return None

    # Ancres stables d'événement pour `concordance_key` (basées sur le titre & ancres spécifiques)
    tok_counts = Counter(t for s in group for t in s.title_tokens)
    specific_all = sorted({a for s in group for a in s.specific_anchors})
    anchor_pool: List[str] = []
    for tok, _ in tok_counts.most_common(4):
        if tok not in anchor_pool:
            anchor_pool.append(tok)
    for anc in specific_all:
        if anc not in anchor_pool:
            anchor_pool.append(anc)
        if len(anchor_pool) >= 4:
            break
    anchor_tokens = sorted(set(anchor_pool))[:4] or [zone_id]

    concordance_key = "jrv_" + hashlib.sha1(
        f"{zone_id}|{'_'.join(anchor_tokens)}".encode("utf-8")
    ).hexdigest()[:12]

    source_refs = sorted({s.ref_id for s in group})
    state_hash = hashlib.sha256(
        ("|".join(source_refs) + f"|{threat_score}").encode("utf-8")
    ).hexdigest()[:24]

    geo_map: Dict[str, Dict[str, Any]] = {}
    for s in group:
        for k, pt in s.geo_points.items():
            geo_map.setdefault(k, pt)
    if not geo_map:
        for gname in zcfg["anchor_geo_names"]:
            if gname in _CORRIDOR_GEO_POINTS_FALLBACK:
                geo_map[gname] = dict(_CORRIDOR_GEO_POINTS_FALLBACK[gname])
                break
    geo_points = list(geo_map.values())[:8]

    timestamps = sorted(s.published_at for s in group if s.published_at)
    first_seen_at = timestamps[0] if timestamps else utc_now_iso()
    last_seen_at = timestamps[-1] if timestamps else utc_now_iso()

    last_dt = _parse_iso_dt(last_seen_at) or now_dt
    max_exp_now = now_dt + timedelta(hours=retention_raw_hours)
    max_exp_sig = last_dt + timedelta(hours=retention_raw_hours)
    expires_at = min(max_exp_now, max_exp_sig).replace(microsecond=0).isoformat()

    sorted_by_prio = sorted(
        group,
        key=lambda s: (
            1 if s.is_independent_critical_cyber else 0,
            1 if s.source_type == "article" else 0,
            len(s.cues),
            s.published_at,
        ),
        reverse=True,
    )
    lead_title = sorted_by_prio[0].title[:200]
    entities_all = sorted({e for s in group for e in s.entities})
    entities_display = sorted({e.title() if e.islower() else e for e in entities_all})[:12]

    summary_det = _build_deterministic_summary(
        group,
        zcfg["zone_label"],
        ring_label,
        flux_types,
        distinct_sources_count,
        threat_score,
        entities_display,
    )

    return {
        "concordance_key": concordance_key,
        "zone_id": zone_id,
        "zone_label": zcfg["zone_label"],
        "ring": ring,
        "ring_label": ring_label,
        "threat_type": threat_type,
        "severity": severity,
        "threat_score": threat_score,
        "title": lead_title,
        "summary_deterministic": summary_det,
        "source_refs": source_refs,
        "flux_types": flux_types,
        "distinct_flux_count": distinct_flux_count,
        "distinct_sources_count": distinct_sources_count,
        "has_independent_critical_cyber": has_indep_crit_cyber,
        "entities": entities_display,
        "geo_points": geo_points,
        "state_hash": state_hash,
        "first_seen_at": first_seen_at,
        "last_seen_at": last_seen_at,
        "expires_at": expires_at,
        "signals_count": len(group),
    }


def correlate_signals_list(
    signals: List[SignalRecord],
    *,
    now_dt: Optional[datetime] = None,
    retention_raw_hours: int = 48,
) -> List[Dict[str, Any]]:
    """
    Regroupe les signaux par clustering centré sur graine (zéro transitivité « boule de neige »)
    et trie les concordances en priorisant Djibouti (Cercle 1) à score égal.
    """
    if not signals:
        return []

    ref_now = now_dt or datetime.now(timezone.utc)

    # 1. Rattacher d'abord les signaux dérivés (`parent_article_id`) à leur article parent
    derived_by_parent: Dict[int, List[SignalRecord]] = defaultdict(list)
    root_signals: List[SignalRecord] = []
    present_article_ids = {s.source_id for s in signals if s.source_type == "article"}

    for s in signals:
        if s.parent_article_id is not None and s.parent_article_id in present_article_ids:
            derived_by_parent[s.parent_article_id].append(s)
        else:
            root_signals.append(s)

    # 2. Ordonner les graines candidates : Cercle 1 Djibouti & cyber critique & multi-cues d'abord
    def _seed_sort_key(s: SignalRecord) -> Tuple[int, int, int, int, str]:
        ring_prio = 4 - DJIBOUTI_THREAT_ZONES[s.primary_zone]["ring"] if s.primary_zone else 0
        flux_prio = 2 if s.flux_type in ("article", "cyber") else 1
        return (
            ring_prio,
            1 if s.is_independent_critical_cyber else 0,
            len(s.cues),
            flux_prio,
            s.published_at,
        )

    ordered_roots = sorted(
        [s for s in root_signals if s.primary_zone is not None],
        key=_seed_sort_key,
        reverse=True,
    )

    clusters: List[_EventCluster] = []
    for sig in ordered_roots:
        best_cluster: Optional[_EventCluster] = None
        best_score = 0.0
        for cl in clusters:
            sc = _cluster_match_score(sig, cl)
            if sc > best_score:
                best_score = sc
                best_cluster = cl

        if best_cluster is not None:
            best_cluster.members.append(sig)
            if sig.fb_page_key:
                best_cluster.fb_page_keys.add(sig.fb_page_key)
            if sig.iocs:
                best_cluster.core_iocs.update(sig.iocs)
        else:
            clusters.append(
                _EventCluster(
                    seed=sig,
                    primary_zone=sig.primary_zone or "djibouti_interieur",
                    members=[sig],
                    seed_dt=_parse_iso_dt(sig.published_at),
                    core_title_tokens=set(sig.title_tokens),
                    core_specific_anchors=set(sig.specific_anchors),
                    core_iocs=set(sig.iocs),
                    fb_page_keys={sig.fb_page_key} if sig.fb_page_key else set(),
                )
            )

    # 3. Réinjecter les signaux dérivés dans le cluster de leur article parent
    concordances_by_key: Dict[str, Dict[str, Any]] = {}
    for cl in clusters:
        expanded: List[SignalRecord] = []
        for m in cl.members:
            expanded.append(m)
            if m.source_type == "article" and m.source_id in derived_by_parent:
                expanded.extend(derived_by_parent[m.source_id])

        conc = _build_concordance_dict(expanded, ref_now, retention_raw_hours)
        if conc is None:
            continue
        ckey = conc["concordance_key"]
        if ckey in concordances_by_key:
            existing = concordances_by_key[ckey]
            merged_refs = sorted(set(existing["source_refs"]) | set(conc["source_refs"]))
            existing["source_refs"] = merged_refs
            existing["threat_score"] = max(existing["threat_score"], conc["threat_score"])
            existing["last_seen_at"] = max(existing["last_seen_at"], conc["last_seen_at"])
            existing["first_seen_at"] = min(existing["first_seen_at"], conc["first_seen_at"])
            existing["expires_at"] = max(existing["expires_at"], conc["expires_at"])
            existing["state_hash"] = hashlib.sha256(
                ("|".join(merged_refs) + f"|{existing['threat_score']}").encode("utf-8")
            ).hexdigest()[:24]
        else:
            concordances_by_key[ckey] = conc

    out = list(concordances_by_key.values())
    # Tri final : score décroissant, puis Cercle 1 (Djibouti) prioritaire, puis sources indépendantes, puis récence
    out.sort(
        key=lambda c: (
            c["threat_score"],
            4 - int(c.get("ring", 3)),
            c["distinct_sources_count"],
            c["last_seen_at"],
        ),
        reverse=True,
    )
    return out


def run_deterministic_correlation(
    hours: int = 24,
    persist: bool = True,
    conn: Optional[sqlite3.Connection] = None,
) -> Dict[str, Any]:
    """
    Exécute le moteur Stage A complet (0 token LLM, 0 réseau), persiste dans `jarvis_concordances`
    et purge les concordances actives obsolètes de la fenêtre courante.
    """
    settings = get_settings()
    retention_raw_hours = max(1, int(getattr(settings, "retention_raw_hours", 48) or 48))
    bounded_hours = max(1, min(int(hours), retention_raw_hours))
    now_dt = datetime.now(timezone.utc).replace(microsecond=0)
    now_iso = now_dt.isoformat()
    window_cutoff = (now_dt - timedelta(hours=bounded_hours)).isoformat()

    def _run(c: sqlite3.Connection) -> Dict[str, Any]:
        signals = collect_multi_flux_signals(c, hours=bounded_hours)
        concordances = correlate_signals_list(
            signals,
            now_dt=now_dt,
            retention_raw_hours=retention_raw_hours,
        )

        if persist:
            fresh_keys: List[str] = []
            for conc in concordances:
                fresh_keys.append(conc["concordance_key"])
                c.execute(
                    """
                    INSERT INTO jarvis_concordances (
                        concordance_key, zone_id, zone_label, threat_type, severity, threat_score,
                        title, summary_deterministic, source_refs_json, flux_types_json,
                        entities_json, geo_points_json, state_hash,
                        first_seen_at, last_seen_at, created_at, updated_at, expires_at
                    )
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    ON CONFLICT(concordance_key) DO UPDATE SET
                        zone_id = excluded.zone_id,
                        zone_label = excluded.zone_label,
                        threat_type = excluded.threat_type,
                        severity = excluded.severity,
                        threat_score = excluded.threat_score,
                        title = excluded.title,
                        summary_deterministic = excluded.summary_deterministic,
                        source_refs_json = excluded.source_refs_json,
                        flux_types_json = excluded.flux_types_json,
                        entities_json = excluded.entities_json,
                        geo_points_json = excluded.geo_points_json,
                        state_hash = excluded.state_hash,
                        first_seen_at = MIN(jarvis_concordances.first_seen_at, excluded.first_seen_at),
                        last_seen_at = MAX(jarvis_concordances.last_seen_at, excluded.last_seen_at),
                        updated_at = excluded.updated_at,
                        expires_at = excluded.expires_at
                    """,
                    (
                        conc["concordance_key"],
                        conc["zone_id"],
                        conc["zone_label"],
                        conc["threat_type"],
                        conc["severity"],
                        conc["threat_score"],
                        conc["title"],
                        conc["summary_deterministic"],
                        json.dumps(conc["source_refs"], ensure_ascii=False),
                        json.dumps(conc["flux_types"], ensure_ascii=False),
                        json.dumps(conc["entities"], ensure_ascii=False),
                        json.dumps(conc["geo_points"], ensure_ascii=False),
                        conc["state_hash"],
                        conc["first_seen_at"],
                        conc["last_seen_at"],
                        now_iso,
                        now_iso,
                        conc["expires_at"],
                    ),
                )

            # Purge des concordances actives obsolètes / remplacées dans la fenêtre + expirées
            if fresh_keys:
                ph = ",".join("?" for _ in fresh_keys)
                c.execute(
                    f"""
                    DELETE FROM jarvis_concordances
                    WHERE status = 'active'
                      AND last_seen_at >= ?
                      AND concordance_key NOT IN ({ph})
                    """,
                    [window_cutoff, *fresh_keys],
                )
            else:
                c.execute(
                    "DELETE FROM jarvis_concordances WHERE status = 'active' AND last_seen_at >= ?",
                    (window_cutoff,),
                )

            c.execute("DELETE FROM jarvis_concordances WHERE expires_at < ?", (now_iso,))
            c.commit()

        if persist and concordances:
            keys = [conc["concordance_key"] for conc in concordances]
            placeholders = ",".join("?" for _ in keys)
            db_rows = c.execute(
                f"""
                SELECT concordance_key, status, llm_analyzed, llm_state_hash, ai_analysis_json
                FROM jarvis_concordances
                WHERE concordance_key IN ({placeholders})
                """,
                keys,
            ).fetchall()
            db_map = {row["concordance_key"]: dict(row) for row in db_rows}
            for conc in concordances:
                meta = db_map.get(conc["concordance_key"])
                if meta:
                    conc["status"] = meta["status"]
                    conc["llm_analyzed"] = bool(meta["llm_analyzed"])
                    conc["llm_state_hash"] = meta["llm_state_hash"] or ""
                    conc["ai_analysis"] = (
                        _safe_json_loads(meta["ai_analysis_json"], None)
                        if meta["ai_analysis_json"]
                        else None
                    )
                else:
                    conc["status"] = "active"
                    conc["llm_analyzed"] = False
                    conc["llm_state_hash"] = ""
                    conc["ai_analysis"] = None
        else:
            for conc in concordances:
                conc.setdefault("status", "active")
                conc.setdefault("llm_analyzed", False)
                conc.setdefault("llm_state_hash", "")
                conc.setdefault("ai_analysis", None)

        zones_summary: List[Dict[str, Any]] = []
        for zid, zcfg in DJIBOUTI_THREAT_ZONES.items():
            z_concs = [
                x for x in concordances if x["zone_id"] == zid and x.get("status", "active") != "dismissed"
            ]
            zones_summary.append({
                "zone_id": zid,
                "zone_label": zcfg["zone_label"],
                "ring": zcfg["ring"],
                "ring_label": zcfg["ring_label"],
                "concordances_count": len(z_concs),
                "critical_count": sum(1 for x in z_concs if x["severity"] == "critical"),
                "max_score": max((x["threat_score"] for x in z_concs), default=0),
            })

        return {
            "hours": bounded_hours,
            "signals_collected": len(signals),
            "concordances_count": len(concordances),
            "concordances": concordances,
            "zones": zones_summary,
            "generated_at": now_iso,
        }

    if conn is not None:
        return _run(conn)

    with get_db_connection() as own_conn:
        return _run(own_conn)


# ---------------------------------------------------------------------------
# RÉSOLUTION & VÉRIFICATION DES RÉFÉRENCES CONTRE SQLITE (`valid_refs_index`)
# ---------------------------------------------------------------------------

def load_valid_source_refs(conn: sqlite3.Connection, ref_ids: Iterable[str]) -> Dict[str, Dict[str, Any]]:
    """
    Charge et vérifie depuis SQLite chaque référence canonique (`article:ID`, `fb_post:ID`,
    `fb_event:ID`, `ioc:ID`, `surface:ID`, `advisory:ID`, `threat_feed:ID`, `diff:ID`).
    Retourne un index `{ref_id: JarvisSourceRefDict}` ne contenant QUE les lignes réellement présentes en base.
    """
    ids_by_type: Dict[str, List[int]] = defaultdict(list)
    ordered_refs: List[str] = []
    seen: Set[str] = set()

    for raw in ref_ids:
        s = str(raw or "").strip()
        if ":" not in s:
            continue
        stype, raw_id = s.split(":", 1)
        stype = stype.strip().lower()
        if stype not in VALID_REF_PREFIXES:
            continue
        try:
            num_id = int(raw_id.strip())
        except ValueError:
            continue
        if num_id <= 0:
            continue
        canon = f"{stype}:{num_id}"
        if canon in seen:
            continue
        seen.add(canon)
        ordered_refs.append(canon)
        ids_by_type[stype].append(num_id)

    index: Dict[str, Dict[str, Any]] = {}

    if ids_by_type["article"]:
        ids = ids_by_type["article"]
        ph = ",".join("?" for _ in ids)
        for r in conn.execute(
            f"SELECT id, title, title_fr, source_name, published_at, url FROM articles WHERE id IN ({ph})",
            ids,
        ).fetchall():
            ref = f"article:{int(r['id'])}"
            index[ref] = {
                "ref_id": ref,
                "source_type": "article",
                "source_id": int(r["id"]),
                "title": (r["title_fr"] or r["title"] or f"Article #{r['id']}")[:200],
                "source_name": (r["source_name"] or "Presse")[:120],
                "published_at": r["published_at"] or "",
                "url": r["url"] or "",
            }

    if ids_by_type["fb_post"]:
        ids = ids_by_type["fb_post"]
        ph = ",".join("?" for _ in ids)
        for r in conn.execute(
            f"""
            SELECT p.id, p.text_content, p.published_at, p.post_url, wp.display_name, wp.page_handle
            FROM facebook_page_posts p
            LEFT JOIN facebook_watched_pages wp ON wp.id = p.page_id
            WHERE p.id IN ({ph})
            """,
            ids,
        ).fetchall():
            ref = f"fb_post:{int(r['id'])}"
            page_lbl = (r["display_name"] or r["page_handle"] or "Facebook").strip()
            txt = (r["text_content"] or "").strip()
            index[ref] = {
                "ref_id": ref,
                "source_type": "fb_post",
                "source_id": int(r["id"]),
                "title": (txt[:140] if txt else f"Post Facebook · {page_lbl}"),
                "source_name": f"FB · {page_lbl}"[:120],
                "published_at": r["published_at"] or "",
                "url": r["post_url"] or "",
            }

    if ids_by_type["fb_event"]:
        ids = ids_by_type["fb_event"]
        ph = ",".join("?" for _ in ids)
        for r in conn.execute(
            f"""
            SELECT e.id, e.title, e.event_type, e.detected_at, wp.display_name, wp.page_handle, wp.page_url
            FROM facebook_page_events e
            LEFT JOIN facebook_watched_pages wp ON wp.id = e.page_id
            WHERE e.id IN ({ph})
            """,
            ids,
        ).fetchall():
            ref = f"fb_event:{int(r['id'])}"
            page_lbl = (r["display_name"] or r["page_handle"] or "Facebook").strip()
            index[ref] = {
                "ref_id": ref,
                "source_type": "fb_event",
                "source_id": int(r["id"]),
                "title": (r["title"] or f"Événement {r['event_type']}")[:200],
                "source_name": f"FB Drift · {page_lbl}"[:120],
                "published_at": r["detected_at"] or "",
                "url": r["page_url"] or "",
            }

    if ids_by_type["ioc"]:
        ids = ids_by_type["ioc"]
        ph = ",".join("?" for _ in ids)
        for r in conn.execute(
            f"SELECT id, ioc_type, value_defanged, source_name, first_seen_at FROM cyber_iocs WHERE id IN ({ph})",
            ids,
        ).fetchall():
            ref = f"ioc:{int(r['id'])}"
            index[ref] = {
                "ref_id": ref,
                "source_type": "ioc",
                "source_id": int(r["id"]),
                "title": f"IOC [{r['ioc_type']}] {r['value_defanged']}"[:200],
                "source_name": (r["source_name"] or "CTI IOC")[:120],
                "published_at": r["first_seen_at"] or "",
                "url": "",
            }

    if ids_by_type["surface"]:
        ids = ids_by_type["surface"]
        ph = ",".join("?" for _ in ids)
        for r in conn.execute(
            f"""
            SELECT id, alert_type, brand_name, indicator_defanged, issuer_or_group, detected_at
            FROM cyber_surface_alerts WHERE id IN ({ph})
            """,
            ids,
        ).fetchall():
            ref = f"surface:{int(r['id'])}"
            index[ref] = {
                "ref_id": ref,
                "source_type": "surface",
                "source_id": int(r["id"]),
                "title": f"[{r['alert_type']}] {r['brand_name'] or 'Surface .dj'} — {r['indicator_defanged']}"[:200],
                "source_name": (r["issuer_or_group"] or "Surface .dj")[:120],
                "published_at": r["detected_at"] or "",
                "url": "",
            }

    if ids_by_type["advisory"]:
        ids = ids_by_type["advisory"]
        ph = ",".join("?" for _ in ids)
        for r in conn.execute(
            f"SELECT id, source, advisory_id, title, published_at, url FROM cyber_advisories WHERE id IN ({ph})",
            ids,
        ).fetchall():
            ref = f"advisory:{int(r['id'])}"
            index[ref] = {
                "ref_id": ref,
                "source_type": "advisory",
                "source_id": int(r["id"]),
                "title": (r["title"] or r["advisory_id"])[:200],
                "source_name": f"Radar {r['source']}"[:120],
                "published_at": r["published_at"] or "",
                "url": r["url"] or "",
            }

    if ids_by_type["threat_feed"]:
        ids = ids_by_type["threat_feed"]
        ph = ",".join("?" for _ in ids)
        for r in conn.execute(
            f"SELECT id, feed_source, title, published_at, url FROM cyber_threat_feeds WHERE id IN ({ph})",
            ids,
        ).fetchall():
            ref = f"threat_feed:{int(r['id'])}"
            index[ref] = {
                "ref_id": ref,
                "source_type": "threat_feed",
                "source_id": int(r["id"]),
                "title": (r["title"] or f"Threat Feed #{r['id']}")[:200],
                "source_name": f"Feed {r['feed_source']}"[:120],
                "published_at": r["published_at"] or "",
                "url": r["url"] or "",
            }

    if ids_by_type["diff"]:
        ids = ids_by_type["diff"]
        ph = ",".join("?" for _ in ids)
        for r in conn.execute(
            f"""
            SELECT e.id, e.created_at, m.name AS monitor_name, m.url AS monitor_url
            FROM page_monitor_events e
            LEFT JOIN page_monitors m ON m.id = e.monitor_id
            WHERE e.id IN ({ph})
            """,
            ids,
        ).fetchall():
            ref = f"diff:{int(r['id'])}"
            mname = (r["monitor_name"] or "Page Officielle").strip()
            index[ref] = {
                "ref_id": ref,
                "source_type": "diff",
                "source_id": int(r["id"]),
                "title": f"[Changement Officiel] {mname}"[:200],
                "source_name": f"Diff • {mname}"[:120],
                "published_at": r["created_at"] or "",
                "url": r["monitor_url"] or "",
            }

    return {ref: index[ref] for ref in ordered_refs if ref in index}


def resolve_verified_sources(conn: sqlite3.Connection, ref_ids: Iterable[str]) -> List[Dict[str, Any]]:
    """Retourne la liste ordonnée des objets `JarvisSourceRef` vérifiés contre SQLite."""
    index = load_valid_source_refs(conn, ref_ids)
    out: List[Dict[str, Any]] = []
    seen: Set[str] = set()
    for raw in ref_ids:
        canon = str(raw or "").strip().lower()
        if canon in index and canon not in seen:
            seen.add(canon)
            out.append(index[canon])
    return out
