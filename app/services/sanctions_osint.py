"""
Criblage Sanctions ONU (100 % Offline) & Atelier Pivot / Google Dorks SDAT — OpenVeille V8.0 (Lot C).
1. Synchronise la Liste Consolidée Officielle du Conseil de Sécurité des Nations Unies (XML officiel,
   parsé via `defusedxml` anti-XXE) dans SQLite local (`sanctions_entries`).
2. Permet un criblage instantané 100 % hors-ligne d'un nom/alias ou de toutes les Cibles SDAT.
3. Atelier Pivot OSINT : à partir d'un seul identifiant (Nom, Domaine, IP, Email, Pseudo, Téléphone +253,
   Hash, Crypto), croise toute la base locale (dépêches, dossiers, IOC, sanctions), vérifie Wayback Machine
   et génère les Google Dorks SDAT & liens pivots prêts à l'emploi.
"""

from __future__ import annotations

import json
import logging
import re
import unicodedata
import urllib.parse
from typing import Any, Dict, List, Optional

import defusedxml.ElementTree as ET

from app.core.security import safe_fetch
from app.database import get_db_connection, utc_now_iso
from app.services.cti_enrichment import detect_indicator_type

logger = logging.getLogger("openveille.sanctions_osint")

UN_CONSOLIDATED_XML_URL = "https://scsanctions.un.org/resources/xml/en/consolidated.xml"
WAYBACK_AVAILABLE_URL = "https://archive.org/wayback/available"

# Socle public minimal CSNU Corne de l'Afrique / Mer Rouge (opérationnel même 100 % hors-ligne)
BASELINE_UN_SANCTIONS = [
    {
        "external_id": "SOe.001",
        "name": "AL-SHABAAB",
        "aliases": ["Harakat al-Shabaab al-Mujahideen", "Al-Shabab", "Al Shabaab", "Shabaab", "حركة الشباب"],
        "entity_type": "entity",
        "program": "Somalia (CSNU 751/1907)",
        "nationality": "Somalia",
        "remarks": "Entité sanctionnée par le Conseil de sécurité de l'ONU (Résolution 1844 / Comité Somalie).",
        "listed_on": "2010-04-12",
    },
    {
        "external_id": "YEe.001",
        "name": "HOUTHIS (ANSARALLAH)",
        "aliases": ["Ansar Allah", "Ansarallah", "Houthis", "Houthi Movement", "أنصار الله", "الحوثيون"],
        "entity_type": "entity",
        "program": "Yemen (CSNU 2140)",
        "nationality": "Yemen",
        "remarks": "Entité sanctionnée par le Conseil de sécurité de l'ONU (Résolution 2624 / Comité Yémen).",
        "listed_on": "2022-02-28",
    },
    {
        "external_id": "QDe.129",
        "name": "AL-QAIDA IN THE ARABIAN PENINSULA (AQAP)",
        "aliases": ["AQAP", "AQPA", "Al-Qaïda dans la péninsule Arabique", "Ansar al-Sharia"],
        "entity_type": "entity",
        "program": "ISIL (Da'esh) & Al-Qaida (CSNU 1267)",
        "nationality": "Yemen",
        "remarks": "Organisation inscrite sur la liste consolidée CSNU 1267.",
        "listed_on": "2010-01-19",
    },
    {
        "external_id": "QDe.163",
        "name": "ISLAMIC STATE IN SOMALIA (ISS)",
        "aliases": ["ISIS-Somalia", "Daech Somalie", "IS-Somalia", "Abnaa ul-Calipha"],
        "entity_type": "entity",
        "program": "ISIL (Da'esh) & Al-Qaida (CSNU 1267)",
        "nationality": "Somalia",
        "remarks": "Branche régionale Daech en Somalie (Puntland / Bari).",
        "listed_on": "2018-02-27",
    },
    {
        "external_id": "YEi.001",
        "name": "ABDULMALIK AL-HOUTHI",
        "aliases": ["Abdul-Malik al-Houthi", "Abdel Malek al-Houthi", "عبد الملك الحوثي"],
        "entity_type": "individual",
        "program": "Yemen (CSNU 2140)",
        "nationality": "Yemen",
        "remarks": "Chef du mouvement Houthi — inscrit Comité 2140.",
        "listed_on": "2015-04-14",
    },
]


def _normalize_text(text: str) -> str:
    nfkd = unicodedata.normalize("NFKD", (text or "").strip())
    stripped = "".join(ch for ch in nfkd if not unicodedata.combining(ch))
    return re.sub(r"\s+", " ", stripped).casefold().strip()


def ensure_baseline_sanctions_sync() -> int:
    """Amorce les entrées CSNU régionales de base si la table est encore vide."""
    now = utc_now_iso()
    inserted = 0
    with get_db_connection() as conn:
        cnt = conn.execute("SELECT COUNT(*) FROM sanctions_entries").fetchone()[0]
        if cnt > 0:
            return 0
        for item in BASELINE_UN_SANCTIONS:
            cur = conn.execute(
                """
                INSERT OR IGNORE INTO sanctions_entries (
                    source, external_id, name, name_norm, aliases_json,
                    entity_type, program, nationality, remarks, listed_on, updated_at
                )
                VALUES ('UN_SC', ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    item["external_id"],
                    item["name"],
                    _normalize_text(item["name"]),
                    json.dumps(item["aliases"], ensure_ascii=False),
                    item["entity_type"],
                    item["program"],
                    item["nationality"],
                    item["remarks"],
                    item["listed_on"],
                    now,
                ),
            )
            if cur.rowcount > 0:
                inserted += 1
        conn.commit()
    return inserted


def parse_un_sanctions_xml(xml_bytes: bytes) -> List[Dict[str, Any]]:
    """Parse de manière sécurisée (anti-XXE `defusedxml`) le fichier XML officiel CSNU."""
    root = ET.fromstring(xml_bytes)
    entries: List[Dict[str, Any]] = []

    def _txt(node: Any, tag: str) -> str:
        el = node.find(tag)
        return (el.text or "").strip() if el is not None and el.text else ""

    for ind in root.findall(".//INDIVIDUAL"):
        ref = _txt(ind, "REFERENCE_NUMBER") or _txt(ind, "DATAID")
        parts = [_txt(ind, t) for t in ("FIRST_NAME", "SECOND_NAME", "THIRD_NAME", "FOURTH_NAME")]
        name = " ".join(p for p in parts if p).strip()
        if not ref or not name:
            continue
        aliases = sorted({
            _txt(al, "ALIAS_NAME")
            for al in ind.findall("INDIVIDUAL_ALIAS")
            if _txt(al, "ALIAS_NAME")
        })
        nat = ", ".join(sorted({_txt(n, "VALUE") for n in ind.findall("NATIONALITY") if _txt(n, "VALUE")}))
        entries.append({
            "external_id": ref[:60],
            "name": name[:220],
            "aliases": aliases[:25],
            "entity_type": "individual",
            "program": _txt(ind, "UN_LIST_TYPE")[:120] or "UN_SC",
            "nationality": nat[:120],
            "remarks": _txt(ind, "COMMENTS1")[:500],
            "listed_on": _txt(ind, "LISTED_ON")[:32],
        })

    for ent in root.findall(".//ENTITY"):
        ref = _txt(ent, "REFERENCE_NUMBER") or _txt(ent, "DATAID")
        name = _txt(ent, "FIRST_NAME")
        if not ref or not name:
            continue
        aliases = sorted({
            _txt(al, "ALIAS_NAME")
            for al in ent.findall("ENTITY_ALIAS")
            if _txt(al, "ALIAS_NAME")
        })
        entries.append({
            "external_id": ref[:60],
            "name": name[:220],
            "aliases": aliases[:25],
            "entity_type": "entity",
            "program": _txt(ent, "UN_LIST_TYPE")[:120] or "UN_SC",
            "nationality": "",
            "remarks": _txt(ent, "COMMENTS1")[:500],
            "listed_on": _txt(ent, "LISTED_ON")[:32],
        })

    return entries


async def sync_un_sanctions_list() -> Dict[str, Any]:
    """Télécharge et indexe localement la Liste Consolidée complète du Conseil de Sécurité de l'ONU."""
    res = await safe_fetch(UN_CONSOLIDATED_XML_URL, timeout=30.0, max_bytes=20 * 1024 * 1024, use_curl_fallback=True)
    if res.status_code != 200 or not res.content:
        raise RuntimeError(f"Téléchargement liste ONU échoué (HTTP {res.status_code}).")

    entries = parse_un_sanctions_xml(res.content)
    if not entries:
        raise RuntimeError("Aucune entrée trouvée dans le XML consolidé ONU.")

    now = utc_now_iso()
    upserted = 0
    with get_db_connection() as conn:
        for item in entries:
            conn.execute(
                """
                INSERT INTO sanctions_entries (
                    source, external_id, name, name_norm, aliases_json,
                    entity_type, program, nationality, remarks, listed_on, updated_at
                )
                VALUES ('UN_SC', ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(source, external_id) DO UPDATE SET
                    name = excluded.name,
                    name_norm = excluded.name_norm,
                    aliases_json = excluded.aliases_json,
                    program = excluded.program,
                    nationality = excluded.nationality,
                    remarks = excluded.remarks,
                    listed_on = excluded.listed_on,
                    updated_at = excluded.updated_at
                """,
                (
                    item["external_id"],
                    item["name"],
                    _normalize_text(item["name"]),
                    json.dumps(item["aliases"], ensure_ascii=False),
                    item["entity_type"],
                    item["program"],
                    item["nationality"],
                    item["remarks"],
                    item["listed_on"],
                    now,
                ),
            )
            upserted += 1
        conn.commit()
        total = conn.execute("SELECT COUNT(*) FROM sanctions_entries").fetchone()[0]

    return {"synced": upserted, "total_in_db": int(total), "source": "UN_SC", "synced_at": now}


def search_sanctions_sync(q: str = "", program: Optional[str] = None, limit: int = 50) -> Dict[str, Any]:
    """Recherche 100 % offline dans les sanctions ONU en base locale."""
    ensure_baseline_sanctions_sync()
    lim = max(1, min(limit, 200))
    where: List[str] = []
    params: List[Any] = []

    if program and program != "all":
        where.append("program LIKE ?")
        params.append(f"%{program}%")
    if q and q.strip():
        norm = _normalize_text(q)
        like_norm = f"%{norm}%"
        like_raw = f"%{q.strip()}%"
        where.append("(name_norm LIKE ? OR aliases_json LIKE ? OR external_id LIKE ? OR remarks LIKE ?)")
        params.extend([like_norm, like_raw, like_raw, like_raw])

    where_sql = f"WHERE {' AND '.join(where)}" if where else ""
    with get_db_connection() as conn:
        rows = conn.execute(
            f"""
            SELECT id, source, external_id, name, aliases_json, entity_type,
                   program, nationality, remarks, listed_on, updated_at
            FROM sanctions_entries
            {where_sql}
            ORDER BY CASE WHEN program LIKE '%Somalia%' OR program LIKE '%Yemen%' THEN 0 ELSE 1 END,
                     name ASC
            LIMIT ?
            """,
            [*params, lim],
        ).fetchall()
        total = conn.execute("SELECT COUNT(*) FROM sanctions_entries").fetchone()[0]
        progs = [r[0] for r in conn.execute("SELECT DISTINCT program FROM sanctions_entries WHERE program != '' ORDER BY program ASC").fetchall()]

    items = []
    for r in rows:
        d = dict(r)
        try:
            d["aliases"] = json.loads(d.get("aliases_json") or "[]")
        except Exception:
            d["aliases"] = []
        d.pop("aliases_json", None)
        items.append(d)

    return {"items": items, "total_in_db": int(total), "programs": progs}


def screen_sdat_entities_sync() -> List[Dict[str, Any]]:
    """Crible automatiquement toutes les Cibles SDAT (`entity_aliases`) contre les sanctions ONU locales."""
    ensure_baseline_sanctions_sync()
    with get_db_connection() as conn:
        ent_rows = conn.execute(
            "SELECT DISTINCT canonical_name, category FROM entity_aliases ORDER BY canonical_name ASC"
        ).fetchall()
        sanc_rows = conn.execute(
            "SELECT external_id, name, name_norm, aliases_json, entity_type, program, listed_on, remarks FROM sanctions_entries"
        ).fetchall()

    # Pré-indexer les noms & alias normalisés des sanctions (>= 4 caractères pour éviter faux positifs)
    sanc_index: List[Dict[str, Any]] = []
    for sr in sanc_rows:
        try:
            als = json.loads(sr["aliases_json"] or "[]")
        except Exception:
            als = []
        terms = {_normalize_text(sr["name"])} | {_normalize_text(a) for a in als if len(a.strip()) >= 4}
        terms = {t for t in terms if len(t) >= 4}
        sanc_index.append({
            "external_id": sr["external_id"],
            "name": sr["name"],
            "entity_type": sr["entity_type"],
            "program": sr["program"],
            "listed_on": sr["listed_on"],
            "remarks": sr["remarks"],
            "terms": terms,
        })

    matches: List[Dict[str, Any]] = []
    for er in ent_rows:
        canon = str(er["canonical_name"] or "").strip()
        cnorm = _normalize_text(canon)
        if len(cnorm) < 4:
            continue
        # Découper si le nom canonique contient " / " (ex: "Houthis / Ansarallah")
        sub_terms = [t.strip() for t in re.split(r"[/()]", cnorm) if len(t.strip()) >= 4]
        for s in sanc_index:
            hit = False
            for st in sub_terms:
                if st in s["terms"] or any(st == t or (len(st) >= 6 and (st in t or t in st)) for t in s["terms"]):
                    hit = True
                    break
            if hit:
                matches.append({
                    "sdat_entity": canon,
                    "sdat_category": er["category"],
                    "sanction_id": s["external_id"],
                    "sanction_name": s["name"],
                    "program": s["program"],
                    "listed_on": s["listed_on"],
                    "remarks": s["remarks"],
                })
                break
    return matches


# -------------------------------------------------------------
# ATELIER PIVOT OSINT & GÉNÉRATEUR GOOGLE DORKS SDAT
# -------------------------------------------------------------

def _detect_pivot_kind(raw: str, explicit_kind: str = "auto") -> str:
    if explicit_kind and explicit_kind != "auto":
        return explicit_kind
    clean = (raw or "").strip()
    if re.match(r"^\+?\d[\d\s.-]{6,18}$", clean):
        return "phone"
    if clean.startswith("@") and " " not in clean:
        return "username"
    t, _ = detect_indicator_type(clean)
    if t in ("domain", "ipv4", "email", "sha256", "sha1", "md5", "crypto_btc", "crypto_eth", "crypto_tron", "cve"):
        return t
    return "person"


async def build_osint_pivot_pack(query: str, kind: str = "auto", check_wayback: bool = True) -> Dict[str, Any]:
    """
    Atelier Pivot OSINT SDAT :
    - Détecte le type d'identifiant (Nom, Domaine, IP, Email, Pseudo, Téléphone +253, Hash, Crypto).
    - Croise toute la base interne (Dépêches, Dossiers, IOC, Sanctions ONU).
    - Interroge Wayback Machine pour les domaines/URLs.
    - Génère des Google Dorks SDAT & liens pivots OSINT prêts à l'emploi.
    """
    raw_q = (query or "").strip()
    if len(raw_q) < 2:
        raise ValueError("Saisissez au moins 2 caractères pour lancer un pivot OSINT.")

    resolved_kind = _detect_pivot_kind(raw_q, kind)
    q_clean = raw_q.lstrip("@") if resolved_kind == "username" else raw_q
    q_enc = urllib.parse.quote_plus(f'"{q_clean}"')
    q_plain = urllib.parse.quote(q_clean, safe="")

    # 1. Croisement 100 % local (Articles, Dossiers, IOC, Sanctions ONU)
    ensure_baseline_sanctions_sync()
    like = f"%{q_clean}%"
    with get_db_connection() as conn:
        art_rows = conn.execute(
            """
            SELECT id, COALESCE(title_fr, title) AS title, source_name, published_at, engine, reliability_score
            FROM articles
            WHERE title LIKE ? OR title_fr LIKE ? OR summary LIKE ? OR content_clean LIKE ?
            ORDER BY published_at DESC
            LIMIT 10
            """,
            (like, like, like, like),
        ).fetchall()
        case_rows = conn.execute(
            """
            SELECT id, code_ref, title, theater, status, priority
            FROM case_files
            WHERE title LIKE ? OR summary LIKE ?
            ORDER BY updated_at DESC
            LIMIT 8
            """,
            (like, like),
        ).fetchall()
        ioc_rows = conn.execute(
            """
            SELECT id, ioc_type, value_defanged, source_name, first_seen_at
            FROM cyber_iocs
            WHERE value_raw LIKE ? OR value_defanged LIKE ? OR context_snippet LIKE ?
            ORDER BY first_seen_at DESC
            LIMIT 12
            """,
            (like, like, like),
        ).fetchall()

    sanctions_hits = search_sanctions_sync(q_clean, limit=10)["items"]

    # 2. Wayback Machine (pour domaine / URL)
    wayback: Optional[Dict[str, Any]] = None
    if check_wayback and resolved_kind == "domain":
        try:
            wb = await safe_fetch(
                f"{WAYBACK_AVAILABLE_URL}?url={urllib.parse.quote(q_clean)}",
                timeout=7.0,
                max_bytes=256 * 1024,
                use_curl_fallback=False,
            )
            if wb.status_code == 200:
                wj = json.loads(wb.text)
                snap = (wj.get("archived_snapshots") or {}).get("closest") or {}
                if snap.get("available"):
                    wayback = {
                        "available": True,
                        "url": str(snap.get("url") or ""),
                        "timestamp": str(snap.get("timestamp") or ""),
                        "status": str(snap.get("status") or ""),
                    }
                else:
                    wayback = {"available": False, "url": f"https://web.archive.org/web/*/{q_plain}"}
        except Exception:
            wayback = {"available": False, "url": f"https://web.archive.org/web/*/{q_plain}"}

    # 3. Google Dorks SDAT adaptés au type
    dorks: List[Dict[str, str]] = []
    pivots: List[Dict[str, str]] = []

    def _dork(label: str, expr: str) -> None:
        dorks.append({
            "label": label,
            "query": expr,
            "url": f"https://www.google.com/search?q={urllib.parse.quote_plus(expr)}",
        })

    if resolved_kind == "domain":
        _dork("Documents PDF / Office publiés", f"site:{q_clean} (filetype:pdf OR filetype:docx OR filetype:xlsx)")
        _dork("Sous-domaines indexés", f"site:*.{q_clean} -www")
        _dork("Pages d'administration / login", f"site:{q_clean} (inurl:admin OR inurl:login OR inurl:portal OR inurl:webmail)")
        _dork("Répertoires ouverts / configs", f'site:{q_clean} ("index of" OR filetype:env OR filetype:sql OR filetype:log)')
        pivots.extend([
            {"label": "Wayback Machine (Archives)", "url": f"https://web.archive.org/web/*/{q_plain}"},
            {"label": "crt.sh (Certificats SSL)", "url": f"https://crt.sh/?q=%25.{q_plain}"},
            {"label": "Shodan (Surface passive)", "url": f"https://www.shodan.io/search?query=hostname:{q_plain}"},
            {"label": "URLhaus (Malwares)", "url": f"https://urlhaus.abuse.ch/browse.php?search={q_plain}"},
        ])
    elif resolved_kind == "person":
        _dork("Documents PDF officiels (.dj & régional)", f'"{q_clean}" (site:.dj OR "Djibouti" OR "Corne de l\'Afrique") filetype:pdf')
        _dork("Mentions presse régionale & internationale", f'"{q_clean}" ("Djibouti" OR "Somalie" OR "Éthiopie" OR "Yémen" OR "Mer Rouge")')
        _dork("Réseaux sociaux & Telegram publics", f'"{q_clean}" (site:t.me OR site:linkedin.com OR site:facebook.com OR site:x.com)')
        _dork("Sociétés / Appels d'offres / Journaux officiels", f'"{q_clean}" ("société" OR "directeur" OR "marché" OR "décret" OR "company")')
        pivots.extend([
            {"label": "OpenCorporates (Sociétés)", "url": f"https://opencorporates.com/officers?q={q_enc}"},
            {"label": "OpenSanctions (Sanctions/PEP)", "url": f"https://www.opensanctions.org/search/?q={q_enc}"},
            {"label": "Google Scholar / Think Tanks", "url": f"https://scholar.google.com/scholar?q={q_enc}"},
        ])
    elif resolved_kind == "email":
        _dork("Expositions & documents publics", f'"{q_clean}" (filetype:pdf OR filetype:xlsx OR filetype:csv OR site:pastebin.com)')
        _dork("Profils publics & forums", f'"{q_clean}" (site:github.com OR site:t.me OR site:linkedin.com)')
        pivots.extend([
            {"label": "Have I Been Pwned (Fuites)", "url": f"https://haveibeenpwned.com/"},
            {"label": "Epieos (Pivot email)", "url": f"https://epieos.com/?q={q_plain}&t=email"},
        ])
    elif resolved_kind == "phone":
        digits = re.sub(r"[^\d+]", "", q_clean)
        _dork("Mentions exactes Web & annuaires", f'"{q_clean}" OR "{digits}"')
        _dork("Documents PDF / Annonces / Réseaux", f'("{q_clean}" OR "{digits}") (site:facebook.com OR site:t.me OR filetype:pdf)')
        pivots.extend([
            {"label": "WhatsApp / Telegram (vérif format)", "url": f"https://www.google.com/search?q={urllib.parse.quote_plus(digits)}"},
        ])
    elif resolved_kind == "username":
        _dork("Présence multi-plateformes", f'"{q_clean}" (site:t.me OR site:x.com OR site:instagram.com OR site:tiktok.com OR site:github.com OR site:reddit.com)')
        pivots.extend([
            {"label": "Telegram public", "url": f"https://t.me/s/{q_plain}"},
            {"label": "GitHub", "url": f"https://github.com/{q_plain}"},
            {"label": "X / Twitter", "url": f"https://x.com/{q_plain}"},
            {"label": "TikTok", "url": f"https://www.tiktok.com/@{q_plain}"},
        ])
    elif resolved_kind == "ipv4":
        _dork("Mentions de l'IP en sources ouvertes", f'"{q_clean}"')
        pivots.extend([
            {"label": "Shodan", "url": f"https://www.shodan.io/host/{q_plain}"},
            {"label": "AbuseIPDB", "url": f"https://www.abuseipdb.com/check/{q_plain}"},
            {"label": "Censys", "url": f"https://search.censys.io/hosts/{q_plain}"},
        ])
    else:
        _dork("Recherche OSINT exacte", f'"{q_clean}"')
        _dork("Documents PDF & rapports techniques", f'"{q_clean}" filetype:pdf')

    return {
        "query": raw_q,
        "detected_kind": resolved_kind,
        "local_hits": {
            "articles": [dict(r) for r in art_rows],
            "cases": [dict(r) for r in case_rows],
            "iocs": [dict(r) for r in ioc_rows],
            "sanctions": sanctions_hits,
        },
        "wayback": wayback,
        "dorks": dorks,
        "pivots": pivots,
    }
