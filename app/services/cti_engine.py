"""
Moteur CTI déterministe CPU-only (OpenVeille V7 — Lot 2A).
- Extraction automatique d'IOC (CVE, IPv4 publiques, SHA-256/SHA-1/MD5, domaines défangés ou .onion,
  portefeuilles crypto BTC/ETH/TRON-USDT, emails, canaux Telegram explicites).
- Défangage systématique (`[.]`, `[@]`, `hxxp`) pour éviter tout clic accidentel par un analyste.
- Export aux standards internationaux : CSV sécurisé (anti-injection formule), STIX 2.1 Bundle, MISP Event JSON.
"""

import csv
import io
import ipaddress
import logging
import re
import uuid
from typing import Any, Dict, Iterable, List, Optional, Tuple

from app.core.security import is_ip_public_and_safe
from app.database import get_db_connection, utc_now_iso

logger = logging.getLogger("openveille.cti")

# Namespace UUID fixe pour générer des IDs STIX 2.1 déterministes par IOC
SDAT_STIX_NAMESPACE = uuid.UUID("7a41d89c-5a2d-4c88-a739-0e5b2f8d71c0")
SDAT_IDENTITY_ID = f"identity--{uuid.uuid5(SDAT_STIX_NAMESPACE, 'sdat-police-nationale-djibouti')}"

# Domaines de presse / infrastructure / CDN courants exclus de l'extraction automatique pour réduire le bruit
BENIGN_DOMAINS = {
    "google.com", "news.google.com", "googleapis.com", "gstatic.com", "googleusercontent.com",
    "bing.com", "yahoo.com", "reuters.com", "apnews.com", "afp.com", "bbc.com", "bbc.co.uk",
    "france24.com", "rfi.fr", "aljazeera.com", "aljazeera.net", "jeuneafrique.com",
    "facebook.com", "fb.com", "twitter.com", "x.com", "instagram.com", "youtube.com", "youtu.be",
    "linkedin.com", "tiktok.com", "whatsapp.com", "t.me", "telegram.me", "telegram.org",
    "wikipedia.org", "wikimedia.org", "w3.org", "schema.org", "unsplash.com", "images.unsplash.com",
    "cloudflare.com", "amazonaws.com", "cloudfront.net", "akamai.net", "fastly.net",
    "github.com", "githubusercontent.com", "apple.com", "microsoft.com", "office.com",
    "lanation.dj", "adi.dj", "rtd.dj", "addisstandard.com", "garoweonline.com",
    "hiiraan.com", "somaliguardian.com", "shabait.com", "theguardian.com", "nytimes.com",
    "washingtonpost.com", "lemonde.fr", "lefigaro.fr", "example.com", "example.org", "localhost",
}

BENIGN_EMAIL_DOMAINS = {
    "example.com", "example.org", "w3.org", "schema.org", "sentry.io", "noreply.github.com",
}

# Plages de documentation RFC 5737 à exclure des IPv4 IOC
DOC_IPV4_NETS = (
    ipaddress.ip_network("192.0.2.0/24"),
    ipaddress.ip_network("198.51.100.0/24"),
    ipaddress.ip_network("203.0.113.0/24"),
)

# Expressions régulières compilées
_CVE_RE = re.compile(r"\bCVE-(?:1999|20[0-3]\d)-\d{4,7}\b", re.IGNORECASE)
_DEFANGED_IPV4_RE = re.compile(
    r"(?<![\d.])(?:25[0-5]|2[0-4]\d|1\d\d|[1-9]?\d)(?:\[\.\]|\.)"
    r"(?:25[0-5]|2[0-4]\d|1\d\d|[1-9]?\d)(?:\[\.\]|\.)"
    r"(?:25[0-5]|2[0-4]\d|1\d\d|[1-9]?\d)(?:\[\.\]|\.)"
    r"(?:25[0-5]|2[0-4]\d|1\d\d|[1-9]?\d)(?![\d.])"
)
_SHA256_RE = re.compile(r"\b[a-fA-F0-9]{64}\b")
_SHA1_RE = re.compile(r"\b[a-fA-F0-9]{40}\b")
_MD5_RE = re.compile(r"\b[a-fA-F0-9]{32}\b")
_ETH_RE = re.compile(r"\b0x[a-fA-F0-9]{40}\b")
_BTC_BECH32_RE = re.compile(r"\bbc1[ac-hj-np-z02-9]{25,59}\b")
_BTC_BASE58_RE = re.compile(r"\b[13][a-km-zA-HJ-NP-Z1-9]{25,34}\b")
_TRON_RE = re.compile(r"\bT[1-9A-HJ-NP-Za-km-z]{33}\b")
_EMAIL_RE = re.compile(
    r"\b[a-zA-Z0-9._%+-]{2,64}(?:@|\[@\])[a-zA-Z0-9.-]+(?:\[\.\]|\.)[a-zA-Z]{2,12}\b"
)
_TG_URL_RE = re.compile(
    r"(?<![\w/])(?:hxxps?://|https?://)?(?:t(?:\[\.\]|\.)me|telegram(?:\[\.\]|\.)me)/(?:s/)?([a-zA-Z0-9_]{5,32})\b",
    re.IGNORECASE,
)
_ONION_RE = re.compile(r"\b[a-z2-7]{16,56}(?:\[\.\]|\.)onion\b", re.IGNORECASE)
_DEFANGED_DOMAIN_RE = re.compile(
    r"\b(?:[a-zA-Z0-9](?:[a-zA-Z0-9-]{0,61}[a-zA-Z0-9])?(?:\[\.\]|\.))+"
    r"(?:[a-zA-Z0-9-]{1,61})\[\.\](?:[a-zA-Z]{2,14})\b"
)
_DEFANGED_URL_HOST_RE = re.compile(
    r"\bhxxps?://([a-zA-Z0-9._\[\]-]+)", re.IGNORECASE
)
_SUSPICIOUS_TLD_DOMAIN_RE = re.compile(
    r"\b([a-zA-Z0-9](?:[a-zA-Z0-9-]{1,61}[a-zA-Z0-9])?\.(?:dj|xyz|top|ru|su|pw|cc|tk|ml|ga|cf|gq|zip|mov|icu|click|rest|monster))\b",
    re.IGNORECASE,
)

# Indice contextuel de menace cyber pour accepter les domaines suspects en texte libre
_CYBER_CONTEXT_RE = re.compile(
    r"\b(phishing|malware|ransomware|c2|command[- ]and[- ]control|ioc|botnet|trojan|stealer|"
    r"exploit|payload|backdoor|dropper|ddos|hacktivis|cybergroupe|vulnérabilité|vulnerability|"
    r"cert-fr|cisa|apt\d+|usurpation|hameçonnage|exfiltration|breach|leak)\b",
    re.IGNORECASE,
)


def _has_mixed_hex(s: str) -> bool:
    has_digit = any(c.isdigit() for c in s)
    has_alpha = any("a" <= c.lower() <= "f" for c in s)
    return has_digit and has_alpha and len(set(s.lower())) >= 6


def _has_mixed_base58(s: str) -> bool:
    has_digit = any(c.isdigit() for c in s)
    has_upper = any(c.isupper() for c in s)
    has_lower = any(c.islower() for c in s)
    return has_digit and has_upper and has_lower and len(set(s)) >= 10


def _refang(raw: str) -> str:
    return (
        raw.replace("[.]", ".")
        .replace("(.)", ".")
        .replace("[@]", "@")
        .replace("hxxps://", "https://")
        .replace("hxxp://", "http://")
        .strip(".,;:!?()[]{}<>\"'")
    )


def defang_indicator(ioc_type: str, value: str) -> str:
    """Rend un indicateur non-cliquable et sûr pour l'affichage / partage analytique."""
    clean = (value or "").strip()
    if ioc_type in ("ipv4", "domain", "url"):
        s = re.sub(r"^https://", "hxxps://", clean, flags=re.IGNORECASE)
        s = re.sub(r"^http://", "hxxp://", s, flags=re.IGNORECASE)
        return s.replace(".", "[.]")
    if ioc_type == "email":
        return clean.replace("@", "[@]").replace(".", "[.]")
    if ioc_type == "telegram_handle":
        h = clean.lstrip("@")
        return f"t[.]me/{h}"
    return clean


def _snippet(text: str, start: int, end: int, radius: int = 70) -> str:
    lo = max(0, start - radius)
    hi = min(len(text), end + radius)
    return re.sub(r"\s+", " ", text[lo:hi]).strip()[:220]


def _is_benign_domain(dom: str) -> bool:
    d = dom.lower().strip(".")
    if not d or "." not in d or len(d) < 4:
        return True
    if d in BENIGN_DOMAINS:
        return True
    for b in BENIGN_DOMAINS:
        if d.endswith("." + b):
            return True
    return False


def extract_iocs_from_text(text: str) -> List[Dict[str, str]]:
    """
    Extrait les IOC déterministes depuis un texte (titre + corps d'article / PDF / dépêche).
    Retourne une liste dédupliquée de dicts :
      {ioc_type, value_raw, value_defanged, context_snippet, confidence}
    """
    if not text or len(text) < 4:
        return []

    found: Dict[Tuple[str, str], Dict[str, str]] = {}
    has_cyber_ctx = bool(_CYBER_CONTEXT_RE.search(text))

    def _add(ioc_type: str, raw_val: str, start: int, end: int, confidence: str = "medium") -> None:
        val = _refang(raw_val)
        if not val:
            return
        norm_val = val.upper() if ioc_type == "cve" else (val.lower() if ioc_type in ("domain", "email", "sha256", "sha1", "md5", "ipv4", "telegram_handle") else val)
        key = (ioc_type, norm_val)
        if key in found:
            return
        found[key] = {
            "ioc_type": ioc_type,
            "value_raw": norm_val,
            "value_defanged": defang_indicator(ioc_type, norm_val),
            "context_snippet": _snippet(text, start, end),
            "confidence": confidence,
        }

    # 1. CVE
    for m in _CVE_RE.finditer(text):
        _add("cve", m.group(0), m.start(), m.end(), "high")

    # 2. Hashes (ordre strict : SHA256 -> ETH -> SHA1 -> MD5 pour éviter les sous-chaînes)
    sha256_vals: List[str] = []
    for m in _SHA256_RE.finditer(text):
        val = m.group(0).lower()
        if _has_mixed_hex(val):
            sha256_vals.append(val)
            _add("sha256", val, m.start(), m.end(), "high")

    eth_vals: List[str] = []
    for m in _ETH_RE.finditer(text):
        val = m.group(0)
        if _has_mixed_hex(val[2:]):
            eth_vals.append(val.lower())
            _add("crypto_eth", val, m.start(), m.end(), "high")

    sha1_vals: List[str] = []
    for m in _SHA1_RE.finditer(text):
        val = m.group(0).lower()
        # Ignorer si précédé par 0x (déjà capturé en ETH) ou inclus dans un SHA256
        if m.start() >= 2 and text[m.start() - 2 : m.start()].lower() == "0x":
            continue
        if any(val in s for s in sha256_vals):
            continue
        if _has_mixed_hex(val):
            sha1_vals.append(val)
            _add("sha1", val, m.start(), m.end(), "high")

    for m in _MD5_RE.finditer(text):
        val = m.group(0).lower()
        if any(val in s for s in sha256_vals) or any(val in s for s in sha1_vals):
            continue
        if _has_mixed_hex(val):
            _add("md5", val, m.start(), m.end(), "medium")

    # 3. IPv4 publiques (exclut privées, loopback, CGNAT, RFC 5737 et numéros de version)
    for m in _DEFANGED_IPV4_RE.finditer(text):
        raw_match = m.group(0)
        prefix = text[max(0, m.start() - 12) : m.start()].lower()
        if re.search(r"(?:ver(?:sion)?|v|rev|art(?:icle)?|section)\s*\.?\s*$", prefix):
            continue
        ip_clean = _refang(raw_match)
        if not is_ip_public_and_safe(ip_clean):
            continue
        try:
            ip_obj = ipaddress.IPv4Address(ip_clean)
            if any(ip_obj in net for net in DOC_IPV4_NETS):
                continue
        except ValueError:
            continue
        # Exiger soit un défangage explicite, soit un contexte cyber pour éviter les faux positifs numériques
        if "[.]" in raw_match or has_cyber_ctx:
            _add("ipv4", ip_clean, m.start(), m.end(), "high")

    # 4. Portefeuilles Crypto (BTC Bech32 / Base58 + TRON USDT-TRC20)
    for m in _BTC_BECH32_RE.finditer(text):
        val = m.group(0)
        if any(c.isdigit() for c in val[3:]):
            _add("crypto_btc", val, m.start(), m.end(), "high")

    for m in _BTC_BASE58_RE.finditer(text):
        val = m.group(0)
        if _has_mixed_base58(val) and not val.startswith("T"):
            _add("crypto_btc", val, m.start(), m.end(), "medium")

    for m in _TRON_RE.finditer(text):
        val = m.group(0)
        if _has_mixed_base58(val):
            _add("crypto_tron", val, m.start(), m.end(), "high")

    # 5. Emails
    for m in _EMAIL_RE.finditer(text):
        clean_em = _refang(m.group(0)).lower()
        dom = clean_em.split("@", 1)[-1]
        if dom in BENIGN_EMAIL_DOMAINS or dom.endswith((".png", ".jpg", ".svg", ".webp")):
            continue
        _add("email", clean_em, m.start(), m.end(), "medium")

    # 6. Canaux Telegram explicites (t.me/handle)
    for m in _TG_URL_RE.finditer(text):
        handle = m.group(1)
        if handle.lower() in ("joinchat", "addstickers", "share", "proxy", "socks", "iv"):
            continue
        _add("telegram_handle", handle, m.start(), m.end(), "medium")

    # 7. Domaines (.onion, domaines explicitement défangés, ou TLD cyber/régional en contexte cyber)
    for m in _ONION_RE.finditer(text):
        _add("domain", m.group(0), m.start(), m.end(), "high")

    for m in _DEFANGED_DOMAIN_RE.finditer(text):
        dom = _refang(m.group(0)).lower()
        if not _is_benign_domain(dom):
            _add("domain", dom, m.start(), m.end(), "high")

    for m in _DEFANGED_URL_HOST_RE.finditer(text):
        host = _refang(m.group(1)).split("/", 1)[0].split(":", 1)[0].lower()
        if "." in host and not _is_benign_domain(host):
            try:
                ipaddress.IPv4Address(host)
                if is_ip_public_and_safe(host):
                    _add("ipv4", host, m.start(), m.end(), "high")
            except ValueError:
                _add("domain", host, m.start(), m.end(), "high")

    if has_cyber_ctx:
        for m in _SUSPICIOUS_TLD_DOMAIN_RE.finditer(text):
            dom = m.group(1).lower()
            if not _is_benign_domain(dom):
                _add("domain", dom, m.start(), m.end(), "medium")

    return list(found.values())


def extract_and_store_article_iocs_sync(
    article_id: int,
    title: str,
    body: str,
    source_name: str = "",
    published_at: str = "",
    conn: Any = None,
) -> int:
    """Extrait les IOC d'un article et les stocke en base (`cyber_iocs` + `articles.ioc_count`)."""
    combined = f"{title or ''}\n{body or ''}"
    iocs = extract_iocs_from_text(combined)
    first_seen = published_at or utc_now_iso()

    def _write(c: Any) -> int:
        inserted = 0
        for ioc in iocs:
            cur = c.execute(
                """
                INSERT OR IGNORE INTO cyber_iocs (
                    article_id, ioc_type, value_raw, value_defanged,
                    context_snippet, source_name, confidence, first_seen_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    article_id,
                    ioc["ioc_type"],
                    ioc["value_raw"],
                    ioc["value_defanged"],
                    ioc["context_snippet"],
                    (source_name or "")[:120],
                    ioc["confidence"],
                    first_seen,
                ),
            )
            if cur.rowcount > 0:
                inserted += 1
        total_for_art = c.execute(
            "SELECT COUNT(*) FROM cyber_iocs WHERE article_id = ?", (article_id,)
        ).fetchone()[0]
        c.execute("UPDATE articles SET ioc_count = ? WHERE id = ?", (int(total_for_art), article_id))
        return inserted

    if conn is not None:
        return _write(conn)

    with get_db_connection() as own_conn:
        count = _write(own_conn)
        own_conn.commit()
        return count


def backfill_recent_iocs_sync(limit: int = 500) -> Dict[str, Any]:
    """Analyse les dépêches récentes pour peupler `cyber_iocs` sur une base existante."""
    lim = max(1, min(limit, 2000))
    scanned = 0
    new_iocs = 0

    with get_db_connection() as conn:
        rows = conn.execute(
            """
            SELECT id, title, summary, content_clean, title_fr, content_fr, source_name, published_at
            FROM articles
            ORDER BY published_at DESC
            LIMIT ?
            """,
            (lim,),
        ).fetchall()

        for r in rows:
            scanned += 1
            body = "\n".join(
                part for part in (r["summary"], r["content_clean"], r["title_fr"], r["content_fr"]) if part
            )
            new_iocs += extract_and_store_article_iocs_sync(
                article_id=int(r["id"]),
                title=r["title"] or "",
                body=body,
                source_name=r["source_name"] or "",
                published_at=r["published_at"] or "",
                conn=conn,
            )
        conn.commit()

        counts_rows = conn.execute(
            "SELECT ioc_type, COUNT(*) AS cnt FROM cyber_iocs GROUP BY ioc_type"
        ).fetchall()
        by_type = {str(x["ioc_type"]): int(x["cnt"]) for x in counts_rows}
        total = sum(by_type.values())

    return {
        "scanned_articles": scanned,
        "new_iocs_inserted": new_iocs,
        "total_iocs": total,
        "by_type": by_type,
    }


def get_article_iocs_sync(article_id: int) -> List[Dict[str, Any]]:
    with get_db_connection() as conn:
        rows = conn.execute(
            """
            SELECT id, article_id, ioc_type, value_raw, value_defanged,
                   context_snippet, source_name, confidence, first_seen_at
            FROM cyber_iocs
            WHERE article_id = ?
            ORDER BY CASE confidence WHEN 'high' THEN 0 ELSE 1 END, id ASC
            """,
            (article_id,),
        ).fetchall()
    return [dict(r) for r in rows]


def list_cyber_iocs_sync(
    ioc_type: Optional[str] = None,
    q: Optional[str] = None,
    article_id: Optional[int] = None,
    limit: int = 200,
) -> Dict[str, Any]:
    lim = max(1, min(limit, 1000))
    where: List[str] = []
    params: List[Any] = []

    if ioc_type and ioc_type != "all":
        where.append("c.ioc_type = ?")
        params.append(ioc_type)
    if article_id is not None:
        where.append("c.article_id = ?")
        params.append(article_id)
    if q and q.strip():
        like = f"%{q.strip()}%"
        where.append("(c.value_raw LIKE ? OR c.value_defanged LIKE ? OR c.context_snippet LIKE ? OR c.source_name LIKE ?)")
        params.extend([like, like, like, like])

    where_sql = f"WHERE {' AND '.join(where)}" if where else ""

    with get_db_connection() as conn:
        rows = conn.execute(
            f"""
            SELECT c.id, c.article_id, c.ioc_type, c.value_raw, c.value_defanged,
                   c.context_snippet, c.source_name, c.confidence, c.first_seen_at,
                   COALESCE(a.title_fr, a.title, '') AS article_title
            FROM cyber_iocs c
            LEFT JOIN articles a ON a.id = c.article_id
            {where_sql}
            ORDER BY c.first_seen_at DESC, c.id DESC
            LIMIT ?
            """,
            [*params, lim],
        ).fetchall()

        counts_rows = conn.execute(
            "SELECT ioc_type, COUNT(*) AS cnt FROM cyber_iocs GROUP BY ioc_type"
        ).fetchall()
        counts_by_type = {str(r["ioc_type"]): int(r["cnt"]) for r in counts_rows}

    items = [dict(r) for r in rows]
    return {
        "items": items,
        "counts_by_type": counts_by_type,
        "total": sum(counts_by_type.values()),
    }


def _safe_csv_cell(val: Any) -> str:
    s = str(val or "")
    if s and s[0] in ("=", "+", "-", "@", "\t", "\r"):
        return "'" + s
    return s


def export_iocs_csv(items: Iterable[Dict[str, Any]]) -> str:
    """Exporte les IOC défangés au format CSV UTF-8 protégé contre l'injection de formules Excel."""
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow([
        "id", "ioc_type", "value_defanged", "value_raw", "confidence",
        "source_name", "article_id", "first_seen_at", "context_snippet",
    ])
    for it in items:
        writer.writerow([
            _safe_csv_cell(it.get("id")),
            _safe_csv_cell(it.get("ioc_type")),
            _safe_csv_cell(it.get("value_defanged")),
            _safe_csv_cell(it.get("value_raw")),
            _safe_csv_cell(it.get("confidence")),
            _safe_csv_cell(it.get("source_name")),
            _safe_csv_cell(it.get("article_id")),
            _safe_csv_cell(it.get("first_seen_at")),
            _safe_csv_cell(it.get("context_snippet")),
        ])
    return buf.getvalue()


def _stix_pattern_for_ioc(ioc_type: str, value_raw: str) -> Optional[str]:
    escaped = value_raw.replace("\\", "\\\\").replace("'", "\\'")
    if ioc_type == "ipv4":
        return f"[ipv4-addr:value = '{escaped}']"
    if ioc_type == "domain":
        return f"[domain-name:value = '{escaped}']"
    if ioc_type == "sha256":
        return f"[file:hashes.'SHA-256' = '{escaped}']"
    if ioc_type == "sha1":
        return f"[file:hashes.'SHA-1' = '{escaped}']"
    if ioc_type == "md5":
        return f"[file:hashes.MD5 = '{escaped}']"
    if ioc_type == "email":
        return f"[email-addr:value = '{escaped}']"
    if ioc_type in ("crypto_btc", "crypto_eth", "crypto_tron", "telegram_handle"):
        return f"[x-sdat-observable:value = '{escaped}']"
    return None


def export_iocs_stix21(items: Iterable[Dict[str, Any]]) -> Dict[str, Any]:
    """Génère un Bundle STIX 2.1 conforme prêt à l'import dans OpenCTI, MISP ou SIEM."""
    now_iso = utc_now_iso().replace("+00:00", "Z")
    objects: List[Dict[str, Any]] = [
        {
            "type": "identity",
            "spec_version": "2.1",
            "id": SDAT_IDENTITY_ID,
            "created": now_iso,
            "modified": now_iso,
            "name": "Cellule Cyber & Veille — SDAT (Police Nationale de Djibouti)",
            "identity_class": "organization",
        }
    ]
    seen_ids = set()

    for it in items:
        t = str(it.get("ioc_type") or "")
        raw = str(it.get("value_raw") or "")
        defanged = str(it.get("value_defanged") or raw)
        first_seen = str(it.get("first_seen_at") or now_iso).replace("+00:00", "Z")

        if t == "cve":
            obj_id = f"vulnerability--{uuid.uuid5(SDAT_STIX_NAMESPACE, f'cve:{raw}')}"
            if obj_id in seen_ids:
                continue
            seen_ids.add(obj_id)
            objects.append({
                "type": "vulnerability",
                "spec_version": "2.1",
                "id": obj_id,
                "created_by_ref": SDAT_IDENTITY_ID,
                "created": first_seen,
                "modified": now_iso,
                "name": raw,
                "description": it.get("context_snippet") or f"CVE détectée par OpenVeille V7 ({it.get('source_name', '')})",
                "external_references": [{"source_name": "cve", "external_id": raw}],
            })
            continue

        pattern = _stix_pattern_for_ioc(t, raw)
        if not pattern:
            continue
        obj_id = f"indicator--{uuid.uuid5(SDAT_STIX_NAMESPACE, f'{t}:{raw}')}"
        if obj_id in seen_ids:
            continue
        seen_ids.add(obj_id)
        objects.append({
            "type": "indicator",
            "spec_version": "2.1",
            "id": obj_id,
            "created_by_ref": SDAT_IDENTITY_ID,
            "created": first_seen,
            "modified": now_iso,
            "name": f"{t.upper()}: {defanged}",
            "description": it.get("context_snippet") or "",
            "indicator_types": ["anomalous-activity"],
            "pattern": pattern,
            "pattern_type": "stix",
            "valid_from": first_seen,
            "confidence": 80 if it.get("confidence") == "high" else 55,
            "labels": ["openveille-v7", "sdat-cyber", t],
        })

    return {
        "type": "bundle",
        "id": f"bundle--{uuid.uuid4()}",
        "spec_version": "2.1",
        "objects": objects,
    }


def export_iocs_misp(items: Iterable[Dict[str, Any]]) -> Dict[str, Any]:
    """Génère un événement MISP JSON importable directement sur un serveur MISP."""
    misp_type_map = {
        "ipv4": ("ip-dst", "Network activity", True),
        "domain": ("domain", "Network activity", True),
        "sha256": ("sha256", "Payload delivery", True),
        "sha1": ("sha1", "Payload delivery", True),
        "md5": ("md5", "Payload delivery", True),
        "cve": ("vulnerability", "External analysis", False),
        "crypto_btc": ("btc", "Financial fraud", False),
        "crypto_eth": ("text", "Financial fraud", False),
        "crypto_tron": ("text", "Financial fraud", False),
        "email": ("email-src", "Payload delivery", True),
        "telegram_handle": ("text", "Social network", False),
    }
    now_iso = utc_now_iso()
    date_str = now_iso[:10]
    attributes: List[Dict[str, Any]] = []
    seen = set()

    for it in items:
        t = str(it.get("ioc_type") or "")
        raw = str(it.get("value_raw") or "")
        key = (t, raw)
        if not raw or key in seen:
            continue
        seen.add(key)
        mtype, mcat, to_ids = misp_type_map.get(t, ("text", "Other", False))
        attributes.append({
            "uuid": str(uuid.uuid5(SDAT_STIX_NAMESPACE, f"misp:{t}:{raw}")),
            "type": mtype,
            "category": mcat,
            "value": raw,
            "to_ids": to_ids,
            "comment": f"[{it.get('source_name', 'OpenVeille')}] {(it.get('context_snippet') or '')[:180]}",
        })

    return {
        "Event": {
            "uuid": str(uuid.uuid4()),
            "info": f"OpenVeille V7 SDAT — Export CTI ({len(attributes)} IOC)",
            "date": date_str,
            "threat_level_id": "2",
            "analysis": "1",
            "distribution": "0",
            "Orgc": {"name": "SDAT — Cellule Cyber (Police Nationale de Djibouti)"},
            "Tag": [{"name": "tlp:amber"}, {"name": "openveille:v7"}, {"name": "sdat:cti"}],
            "Attribute": attributes,
        }
    }
