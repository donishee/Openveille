"""
Enrichisseur Technique 1-Clic (TECHINT Passif), Feeds Menaces (Ransomware.live + URLhaus/Abuse.ch)
& Corrélation Unifiée Multi-Dossiers — OpenVeille V8.0 (Lot B + Lot D).
- 100 % passif, sans scan intrusif, protégé Anti-SSRF (`safe_fetch`), zéro clé API obligatoire.
- Cache SQLite 24h dans `cyber_enrichments`.
"""

from __future__ import annotations

import asyncio
import csv
import io
import json
import logging
import re
import socket
import urllib.parse
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional, Tuple

from app.core.config import get_settings
from app.core.security import is_ip_public_and_safe, safe_fetch
from app.database import get_db_connection, utc_now_iso
from app.services.cti_engine import defang_indicator

logger = logging.getLogger("openveille.cti_enrichment")

RANSOMWARE_LIVE_URL = "https://api.ransomware.live/v2/recentvictims"
OPENPHISH_FEED_URL = "https://openphish.com/feed.txt"
FEODO_C2_CSV_URL = "https://feodotracker.abuse.ch/downloads/ipblocklist.csv"
URLHAUS_HOST_API = "https://urlhaus-api.abuse.ch/v1/host/"
MALWAREBAZAAR_API = "https://mb-api.abuse.ch/api/v1/"

REGIONAL_COUNTRIES = {"DJ", "ET", "SO", "ER", "KE", "YE", "SD", "SA", "AE", "EG", "OM", "UG", "TZ"}
_REGIONAL_WORDS_RE = re.compile(
    r"\b(djibouti|ethiopia|somalia|somaliland|eritrea|kenya|yemen|sudan|red sea|horn of africa|east africa)\b",
    re.IGNORECASE,
)


def detect_indicator_type(raw: str) -> Tuple[str, str]:
    """Détecte automatiquement le type d'indicateur saisi (supporte les valeurs défangées)."""
    val = (
        (raw or "")
        .strip()
        .replace("[.]", ".")
        .replace("(.)", ".")
        .replace("[@]", "@")
        .replace("hxxps://", "https://")
        .replace("hxxp://", "http://")
    )
    if re.match(r"^https?://", val, re.I):
        parsed = urllib.parse.urlparse(val)
        if parsed.hostname:
            val = parsed.hostname
    if re.match(r"^CVE-(?:1999|20[0-3]\d)-\d{4,7}$", val, re.I):
        return "cve", val.upper()
    if re.match(r"^(?:\d{1,3}\.){3}\d{1,3}$", val):
        return "ipv4", val
    if re.match(r"^[a-fA-F0-9]{64}$", val):
        return "sha256", val.lower()
    if re.match(r"^0x[a-fA-F0-9]{40}$", val):
        return "crypto_eth", val
    if re.match(r"^[a-fA-F0-9]{40}$", val):
        return "sha1", val.lower()
    if re.match(r"^[a-fA-F0-9]{32}$", val):
        return "md5", val.lower()
    if re.match(r"^(?:bc1[a-z0-9]{25,59}|[13][a-km-zA-HJ-NP-Z1-9]{25,34})$", val):
        return "crypto_btc", val
    if re.match(r"^T[1-9A-HJ-NP-Za-km-z]{33}$", val):
        return "crypto_tron", val
    if re.match(r"^[^@\s]+@[^@\s]+\.[a-zA-Z]{2,}$", val):
        return "email", val.lower()
    if "." in val and " " not in val and len(val) <= 253:
        return "domain", val.lower().strip(".")
    return "keyword", val


def _parse_iso_dt(raw: str) -> Optional[datetime]:
    if not raw:
        return None
    try:
        dt = datetime.fromisoformat(str(raw).replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.astimezone(timezone.utc)
    except Exception:
        return None


def _risk_level_from_score(score: int) -> str:
    if score >= 70:
        return "critical"
    if score >= 45:
        return "high"
    if score >= 20:
        return "medium"
    if score > 0:
        return "low"
    return "info"


async def _doh_lookup(domain: str, rtype: str) -> List[str]:
    url = f"https://cloudflare-dns.com/dns-query?name={urllib.parse.quote(domain)}&type={rtype}"
    try:
        res = await safe_fetch(url, timeout=6.0, max_bytes=256 * 1024, headers={"Accept": "application/dns-json"}, use_curl_fallback=False)
        if res.status_code == 200:
            data = json.loads(res.text)
            answers = data.get("Answer") or []
            return [str(a.get("data") or "").strip().strip('"') for a in answers if a.get("data")][:10]
    except Exception:
        pass
    return []


async def enrich_indicator(ioc_type: str, value: str, force: bool = False) -> Dict[str, Any]:
    """
    Enrichit passivement un indicateur cyber (Domaine, IPv4, Hash, Crypto, CVE) :
    - DNS / DoH + RDAP/WHOIS (âge du domaine, registrar, ASN, pays)
    - Croisement Abuse.ch (URLhaus / MalwareBazaar) + base interne (IOC, KEV, Threat Feeds)
    - Score de risque 0–100 + mise en cache 24h en SQLite.
    """
    if not ioc_type or ioc_type == "auto":
        ioc_type, norm_val = detect_indicator_type(value)
    else:
        _, norm_val = detect_indicator_type(value)
        if ioc_type == "cve":
            norm_val = norm_val.upper()

    if not norm_val:
        raise ValueError("Indicateur vide ou invalide.")

    # Cache 24h
    if not force:
        with get_db_connection() as conn:
            cached = conn.execute(
                "SELECT * FROM cyber_enrichments WHERE ioc_type = ? AND value_raw = ?",
                (ioc_type, norm_val),
            ).fetchone()
            if cached:
                dt = _parse_iso_dt(cached["enriched_at"])
                if dt and (datetime.now(timezone.utc) - dt) < timedelta(hours=24):
                    try:
                        parsed_data = json.loads(cached["data_json"] or "{}")
                    except Exception:
                        parsed_data = {}
                    return {
                        "ioc_type": ioc_type,
                        "value_raw": norm_val,
                        "value_defanged": defang_indicator(ioc_type, norm_val),
                        "risk_score": int(cached["risk_score"] or 0),
                        "risk_level": cached["risk_level"] or "info",
                        "summary": cached["summary"] or "",
                        "data": parsed_data,
                        "enriched_at": cached["enriched_at"],
                        "cached": True,
                    }

    risk = 0
    findings: List[str] = []
    details: Dict[str, Any] = {"explorers": [], "signals": []}

    # Croisement interne immédiat (base OpenVeille)
    with get_db_connection() as conn:
        local_ioc_cnt = conn.execute(
            "SELECT COUNT(*) FROM cyber_iocs WHERE LOWER(value_raw) = LOWER(?)", (norm_val,)
        ).fetchone()[0]
        local_feed_hits = conn.execute(
            "SELECT feed_source, title, actor_or_family, severity FROM cyber_threat_feeds WHERE LOWER(indicator) LIKE ? LIMIT 5",
            (f"%{norm_val.lower()}%",),
        ).fetchall()
    details["local_ioc_occurrences"] = int(local_ioc_cnt)
    if local_feed_hits:
        risk += 45
        details["local_threat_feed_hits"] = [dict(r) for r in local_feed_hits]
        findings.append(f"Présent dans {len(local_feed_hits)} flux menace local (Threat Feeds).")

    # --- DOMAINE ---
    if ioc_type == "domain":
        details["explorers"] = [
            {"label": "crt.sh", "url": f"https://crt.sh/?q={urllib.parse.quote(norm_val)}"},
            {"label": "Wayback Machine", "url": f"https://web.archive.org/web/*/{urllib.parse.quote(norm_val)}"},
            {"label": "URLhaus", "url": f"https://urlhaus.abuse.ch/browse.php?search={urllib.parse.quote(norm_val)}"},
        ]
        # DNS A / MX / NS / TXT
        a_recs, mx_recs, ns_recs, txt_recs = await asyncio.gather(
            _doh_lookup(norm_val, "A"),
            _doh_lookup(norm_val, "MX"),
            _doh_lookup(norm_val, "NS"),
            _doh_lookup(norm_val, "TXT"),
        )
        details["dns"] = {"A": a_recs, "MX": mx_recs, "NS": ns_recs, "TXT": txt_recs[:5]}

        # RDAP / WHOIS (âge du domaine & registrar)
        try:
            rdap = await safe_fetch(f"https://rdap.org/domain/{urllib.parse.quote(norm_val)}", timeout=8.0, max_bytes=512 * 1024, use_curl_fallback=False)
            if rdap.status_code == 200:
                rj = json.loads(rdap.text)
                created_str = ""
                for ev in rj.get("events") or []:
                    if str(ev.get("eventAction") or "").lower() == "registration":
                        created_str = str(ev.get("eventDate") or "")
                        break
                registrar = ""
                for ent in rj.get("entities") or []:
                    if "registrar" in (ent.get("roles") or []):
                        vcard = ent.get("vcardArray") or []
                        if len(vcard) > 1 and isinstance(vcard[1], list):
                            for prop in vcard[1]:
                                if isinstance(prop, list) and len(prop) >= 4 and prop[0] == "fn":
                                    registrar = str(prop[3])
                                    break
                age_days: Optional[int] = None
                cdt = _parse_iso_dt(created_str)
                if cdt:
                    age_days = max(0, (datetime.now(timezone.utc) - cdt).days)
                    if age_days < 30:
                        risk += 45
                        findings.append(f"Domaine très récent ({age_days} j) — fort indice de phishing/typosquatting.")
                    elif age_days < 90:
                        risk += 20
                        findings.append(f"Domaine récent ({age_days} j).")
                details["rdap"] = {
                    "created_at": created_str,
                    "domain_age_days": age_days,
                    "registrar": registrar,
                    "status": (rj.get("status") or [])[:5],
                }
        except Exception as exc:
            details["rdap_note"] = f"RDAP indisponible ({type(exc).__name__})"

        # URLhaus host check (gratuit)
        try:
            uh = await safe_fetch(URLHAUS_HOST_API, method="POST", data={"host": norm_val}, timeout=7.0, max_bytes=256 * 1024, use_curl_fallback=False)
            if uh.status_code == 200:
                uj = json.loads(uh.text)
                if uj.get("query_status") == "ok" and int(uj.get("url_count") or 0) > 0:
                    risk += 55
                    cnt = int(uj.get("url_count") or 0)
                    details["urlhaus"] = {"listed": True, "url_count": cnt, "blacklists": uj.get("blacklists") or {}}
                    findings.append(f"Répertorié malveillant sur URLhaus ({cnt} URL(s) malveillantes).")
                else:
                    details["urlhaus"] = {"listed": False, "url_count": 0}
        except Exception:
            pass

    # --- IPv4 ---
    elif ioc_type == "ipv4":
        if not is_ip_public_and_safe(norm_val):
            raise ValueError(f"IP non publique / interne refusée pour l'enrichissement externe : {norm_val}")
        details["explorers"] = [
            {"label": "AbuseIPDB", "url": f"https://www.abuseipdb.com/check/{norm_val}"},
            {"label": "Shodan", "url": f"https://www.shodan.io/host/{norm_val}"},
            {"label": "BGPView", "url": f"https://bgpview.io/ip/{norm_val}"},
        ]
        # Reverse DNS
        try:
            ptr = await asyncio.to_thread(socket.gethostbyaddr, norm_val)
            details["ptr"] = ptr[0]
        except Exception:
            details["ptr"] = ""

        # RDAP IP (ASN / Pays / Réseau)
        try:
            rdap = await safe_fetch(f"https://rdap.org/ip/{norm_val}", timeout=8.0, max_bytes=512 * 1024, use_curl_fallback=False)
            if rdap.status_code == 200:
                rj = json.loads(rdap.text)
                details["rdap"] = {
                    "network_name": str(rj.get("name") or ""),
                    "country": str(rj.get("country") or ""),
                    "start_address": str(rj.get("startAddress") or ""),
                    "end_address": str(rj.get("endAddress") or ""),
                    "handle": str(rj.get("handle") or ""),
                }
        except Exception:
            pass

        # URLhaus host check
        try:
            uh = await safe_fetch(URLHAUS_HOST_API, method="POST", data={"host": norm_val}, timeout=7.0, max_bytes=256 * 1024, use_curl_fallback=False)
            if uh.status_code == 200:
                uj = json.loads(uh.text)
                if uj.get("query_status") == "ok" and int(uj.get("url_count") or 0) > 0:
                    risk += 60
                    details["urlhaus"] = {"listed": True, "url_count": int(uj.get("url_count") or 0)}
                    findings.append(f"IP listée sur URLhaus ({uj.get('url_count')} payload(s)).")
                else:
                    details["urlhaus"] = {"listed": False, "url_count": 0}
        except Exception:
            pass

    # --- HASH ---
    elif ioc_type in ("sha256", "sha1", "md5"):
        details["explorers"] = [
            {"label": "MalwareBazaar", "url": f"https://bazaar.abuse.ch/sample/{norm_val}/"},
            {"label": "VirusTotal", "url": f"https://www.virustotal.com/gui/file/{norm_val}"},
        ]
        try:
            mb = await safe_fetch(
                MALWAREBAZAAR_API,
                method="POST",
                data={"query": "get_info", "hash": norm_val},
                timeout=8.0,
                max_bytes=512 * 1024,
                use_curl_fallback=False,
            )
            if mb.status_code == 200:
                mj = json.loads(mb.text)
                if mj.get("query_status") == "ok" and mj.get("data"):
                    sample = mj["data"][0]
                    sig = str(sample.get("signature") or "Malware connu")
                    risk += 85
                    details["malwarebazaar"] = {
                        "found": True,
                        "signature": sig,
                        "file_type": str(sample.get("file_type") or ""),
                        "first_seen": str(sample.get("first_seen") or ""),
                        "tags": (sample.get("tags") or [])[:8],
                    }
                    findings.append(f"Malware confirmé dans MalwareBazaar : {sig}")
                else:
                    details["malwarebazaar"] = {"found": False}
        except Exception:
            pass

        # VirusTotal optionnel uniquement si clé configurée
        vt_key = (get_settings().virustotal_api_key or "").strip()
        if vt_key:
            try:
                vt = await safe_fetch(
                    f"https://www.virustotal.com/api/v3/files/{norm_val}",
                    timeout=8.0,
                    max_bytes=512 * 1024,
                    headers={"x-apikey": vt_key},
                    use_curl_fallback=False,
                )
                if vt.status_code == 200:
                    vj = json.loads(vt.text)
                    stats = ((vj.get("data") or {}).get("attributes") or {}).get("last_analysis_stats") or {}
                    mal = int(stats.get("malicious") or 0)
                    details["virustotal"] = stats
                    if mal > 0:
                        risk = max(risk, min(100, 40 + mal * 3))
                        findings.append(f"VirusTotal : {mal} moteur(s) antivirus détectent ce fichier.")
            except Exception:
                pass

    # --- CRYPTO ---
    elif ioc_type in ("crypto_btc", "crypto_eth", "crypto_tron"):
        if ioc_type == "crypto_btc":
            details["explorers"] = [{"label": "Blockstream", "url": f"https://blockstream.info/address/{norm_val}"}]
            try:
                bs = await safe_fetch(f"https://blockstream.info/api/address/{norm_val}", timeout=8.0, max_bytes=256 * 1024, use_curl_fallback=False)
                if bs.status_code == 200:
                    bj = json.loads(bs.text)
                    cs = bj.get("chain_stats") or {}
                    funded = int(cs.get("funded_txo_sum") or 0)
                    spent = int(cs.get("spent_txo_sum") or 0)
                    tx_cnt = int(cs.get("tx_count") or 0)
                    details["blockchain"] = {
                        "tx_count": tx_cnt,
                        "total_received_btc": round(funded / 1e8, 8),
                        "balance_btc": round((funded - spent) / 1e8, 8),
                    }
                    if tx_cnt > 0:
                        risk += 25
                        findings.append(f"Portefeuille BTC actif : {tx_cnt} transaction(s), total reçu {round(funded / 1e8, 6)} BTC.")
            except Exception:
                pass
        elif ioc_type == "crypto_eth":
            details["explorers"] = [{"label": "Etherscan", "url": f"https://etherscan.io/address/{norm_val}"}]
        else:
            details["explorers"] = [{"label": "Tronscan (USDT-TRC20)", "url": f"https://tronscan.org/#/address/{norm_val}"}]

    # --- CVE ---
    elif ioc_type == "cve":
        details["explorers"] = [
            {"label": "NVD NIST", "url": f"https://nvd.nist.gov/vuln/detail/{norm_val}"},
            {"label": "CERT-FR", "url": f"https://www.cert.ssi.gouv.fr/?s={norm_val}"},
        ]
        with get_db_connection() as conn:
            advs = conn.execute(
                "SELECT source, advisory_id, title, is_kev, severity, due_date, matched_techs_json FROM cyber_advisories WHERE cve_ids_json LIKE ? LIMIT 5",
                (f"%{norm_val}%",),
            ).fetchall()
        if advs:
            details["advisories"] = [dict(a) for a in advs]
            if any(a["is_kev"] for a in advs):
                risk += 90
                findings.append("Vulnérabilité activement exploitée — inscrite au catalogue CISA KEV !")
            else:
                risk += 55
                findings.append(f"Référencée dans {len(advs)} avis CERT-FR / Radar CVE.")

    risk = min(100, risk)
    level = _risk_level_from_score(risk)
    summary = " ".join(findings) if findings else f"Fiche technique passive générée pour {ioc_type.upper()} ({defang_indicator(ioc_type, norm_val)})."
    details["signals"] = findings
    now_iso = utc_now_iso()

    with get_db_connection() as conn:
        conn.execute(
            """
            INSERT INTO cyber_enrichments (ioc_type, value_raw, risk_score, risk_level, summary, data_json, enriched_at)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(ioc_type, value_raw) DO UPDATE SET
                risk_score = excluded.risk_score,
                risk_level = excluded.risk_level,
                summary = excluded.summary,
                data_json = excluded.data_json,
                enriched_at = excluded.enriched_at
            """,
            (ioc_type, norm_val, risk, level, summary[:500], json.dumps(details, ensure_ascii=False), now_iso),
        )
        conn.commit()

    return {
        "ioc_type": ioc_type,
        "value_raw": norm_val,
        "value_defanged": defang_indicator(ioc_type, norm_val),
        "risk_score": risk,
        "risk_level": level,
        "summary": summary,
        "data": details,
        "enriched_at": now_iso,
        "cached": False,
    }


# -------------------------------------------------------------
# FLUX MENACES TEMPS RÉEL : RANSOMWARE.LIVE + URLHAUS (ABUSE.CH)
# -------------------------------------------------------------

async def sync_threat_feeds() -> Dict[str, Any]:
    """Synchronise les victimes ransomware récentes (Ransomware.live) + URLs malveillantes (URLhaus)."""
    ransom_inserted = 0
    urlhaus_inserted = 0
    regional_hits = 0
    errors: List[str] = []
    now_iso = utc_now_iso()

    # 1. Ransomware.live (victimes récentes gratuites sans clé)
    try:
        res = await safe_fetch(RANSOMWARE_LIVE_URL, timeout=15.0, max_bytes=4 * 1024 * 1024, use_curl_fallback=True)
        if res.status_code == 200:
            victims = json.loads(res.text)
            if isinstance(victims, list):
                with get_db_connection() as conn:
                    for v in victims[:100]:
                        vname = str(v.get("victim") or v.get("post_title") or "").strip()
                        group = str(v.get("group") or v.get("group_name") or "Inconnu").strip()
                        country = str(v.get("country") or "").strip().upper()[:10]
                        sector = str(v.get("activity") or v.get("sector") or "").strip()[:80]
                        desc = str(v.get("description") or "").strip()[:300]
                        pub = str(v.get("attackdate") or v.get("discovered") or now_iso)[:32]
                        url = str(v.get("permalink") or v.get("claim_url") or "")[:400]
                        if not vname:
                            continue
                        is_reg = 1 if (country in REGIONAL_COUNTRIES or bool(_REGIONAL_WORDS_RE.search(f"{vname} {desc}"))) else 0
                        if is_reg:
                            regional_hits += 1
                        key = f"rl:{group.lower()}:{vname.lower()[:80]}"
                        cur = conn.execute(
                            """
                            INSERT OR IGNORE INTO cyber_threat_feeds (
                                feed_source, entry_key, title, actor_or_family, country, sector,
                                indicator, indicator_defanged, severity, url, published_at, is_regional, detail
                            )
                            VALUES ('ransomware_live', ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                            """,
                            (
                                key,
                                f"[{group}] {vname}"[:220],
                                group[:80],
                                country,
                                sector,
                                vname[:160],
                                defang_indicator("domain", vname[:160]) if "." in vname else vname[:160],
                                "critical" if is_reg else "high",
                                url,
                                pub,
                                is_reg,
                                desc or f"Revendication ransomware par {group} ({country or 'N/A'} · {sector or 'Secteur non précisé'}).",
                            ),
                        )
                        if cur.rowcount > 0:
                            ransom_inserted += 1
                            if is_reg:
                                conn.execute(
                                    """
                                    INSERT OR IGNORE INTO cyber_surface_alerts (
                                        alert_type, brand_name, indicator, indicator_defanged,
                                        issuer_or_group, severity, detail, status, detected_at
                                    )
                                    VALUES ('threat_claim', ?, ?, ?, ?, 'critical', ?, 'open', ?)
                                    """,
                                    (
                                        f"Ransomware ({country or 'Région'})",
                                        f"RL:{group}:{vname}"[:140],
                                        f"{group} -> {vname}"[:140],
                                        f"Ransomware.live ({group})",
                                        f"Victime régionale revendiquée : {vname} ({sector}) — {desc[:200]}",
                                        now_iso,
                                    ),
                                )
                    conn.commit()
        else:
            errors.append(f"Ransomware.live HTTP {res.status_code}")
    except Exception as exc:
        logger.debug(f"Sync Ransomware.live échouée : {exc}")
        errors.append(f"Ransomware.live : {exc}")

    # 2. OpenPhish flux public temps réel (URLs phishing actives, 100 % gratuit sans clé)
    try:
        res = await safe_fetch(OPENPHISH_FEED_URL, timeout=15.0, max_bytes=2 * 1024 * 1024, use_curl_fallback=False)
        if res.status_code == 200:
            phish_urls = [ln.strip() for ln in res.text.splitlines() if ln.strip().startswith(("http://", "https://"))][:80]
            with get_db_connection() as conn:
                for p_url in phish_urls:
                    parsed_host = urllib.parse.urlparse(p_url).hostname or p_url[:80]
                    is_reg = 1 if (parsed_host.endswith(".dj") or bool(_REGIONAL_WORDS_RE.search(p_url))) else 0
                    key = f"op:{p_url[:140]}"
                    cur = conn.execute(
                        """
                        INSERT OR IGNORE INTO cyber_threat_feeds (
                            feed_source, entry_key, title, actor_or_family, country, sector,
                            indicator, indicator_defanged, severity, url, published_at, is_regional, detail
                        )
                        VALUES ('openphish', ?, ?, 'Phishing actif', '', 'Web', ?, ?, ?, '', ?, ?, ?)
                        """,
                        (
                            key,
                            f"[OpenPhish] Phishing actif — {parsed_host}"[:220],
                            parsed_host[:160],
                            defang_indicator("url", p_url[:180]),
                            "critical" if is_reg else "high",
                            now_iso,
                            is_reg,
                            f"URL d'hameçonnage confirmée active sur OpenPhish ({parsed_host}).",
                        ),
                    )
                    if cur.rowcount > 0:
                        urlhaus_inserted += 1
                conn.commit()
        else:
            errors.append(f"OpenPhish HTTP {res.status_code}")
    except Exception as exc:
        logger.debug(f"Sync OpenPhish échouée : {exc}")
        errors.append(f"OpenPhish : {exc}")

    # 3. Abuse.ch Feodo Tracker Botnet C2 IP Blocklist (gratuit sans clé)
    try:
        res = await safe_fetch(FEODO_C2_CSV_URL, timeout=12.0, max_bytes=1 * 1024 * 1024, use_curl_fallback=False)
        if res.status_code == 200:
            lines = [ln for ln in res.text.splitlines() if ln and not ln.startswith("#")]
            reader = csv.reader(io.StringIO("\n".join(lines[:60])))
            with get_db_connection() as conn:
                for row in reader:
                    if len(row) < 6 or row[0].strip().lower() == "first_seen_utc":
                        continue
                    first_seen, dst_ip, dst_port, c2_status, _last_on, malware = row[:6]
                    ip_clean = dst_ip.strip()
                    if not ip_clean or not is_ip_public_and_safe(ip_clean):
                        continue
                    key = f"feodo:{ip_clean}:{dst_port.strip()}"
                    cur = conn.execute(
                        """
                        INSERT OR IGNORE INTO cyber_threat_feeds (
                            feed_source, entry_key, title, actor_or_family, country, sector,
                            indicator, indicator_defanged, severity, url, published_at, is_regional, detail
                        )
                        VALUES ('feodo_c2', ?, ?, ?, '', ?, ?, ?, 'high', '', ?, 0, ?)
                        """,
                        (
                            key,
                            f"[Feodo C2] {malware.strip() or 'Botnet'} — {defang_indicator('ipv4', ip_clean)}:{dst_port.strip()}"[:220],
                            (malware.strip() or "Botnet C2")[:80],
                            c2_status.strip()[:40],
                            ip_clean,
                            defang_indicator("ipv4", ip_clean),
                            first_seen.strip()[:32] or now_iso,
                            f"Serveur C2 botnet {malware.strip()} actif sur port {dst_port.strip()} ({c2_status.strip()}).",
                        ),
                    )
                    if cur.rowcount > 0:
                        urlhaus_inserted += 1
                conn.commit()
    except Exception as exc:
        logger.debug(f"Sync Feodo Tracker échouée : {exc}")

    return {
        "ransomware_inserted": ransom_inserted,
        "urlhaus_inserted": urlhaus_inserted,
        "regional_hits": regional_hits,
        "errors": errors,
        "synced_at": now_iso,
    }


def list_threat_feeds_sync(
    feed_source: Optional[str] = None,
    regional_only: bool = False,
    limit: int = 100,
) -> Dict[str, Any]:
    lim = max(1, min(limit, 300))
    where: List[str] = []
    params: List[Any] = []
    if feed_source and feed_source != "all":
        where.append("feed_source = ?")
        params.append(feed_source)
    if regional_only:
        where.append("is_regional = 1")
    where_sql = f"WHERE {' AND '.join(where)}" if where else ""

    with get_db_connection() as conn:
        rows = conn.execute(
            f"""
            SELECT id, feed_source, title, actor_or_family, country, sector,
                   indicator, indicator_defanged, severity, url, published_at, is_regional, detail
            FROM cyber_threat_feeds
            {where_sql}
            ORDER BY is_regional DESC, published_at DESC, id DESC
            LIMIT ?
            """,
            [*params, lim],
        ).fetchall()
        total = conn.execute("SELECT COUNT(*) FROM cyber_threat_feeds").fetchone()[0]
        reg_total = conn.execute("SELECT COUNT(*) FROM cyber_threat_feeds WHERE is_regional = 1").fetchone()[0]

    items = []
    for r in rows:
        d = dict(r)
        d["is_regional"] = bool(d.get("is_regional"))
        items.append(d)
    return {"items": items, "total": int(total), "regional_total": int(reg_total)}


# -------------------------------------------------------------
# CORRÉLATION UNIFIÉE MULTI-AFFAIRES (IOC <-> DOSSIERS <-> SOURCES)
# -------------------------------------------------------------

def build_unified_correlation_sync(limit: int = 40) -> Dict[str, Any]:
    """
    Détecte automatiquement les liens cachés entre Dossiers d'enquête, Sources et IOC :
    - IOC présents dans >= 2 dossiers d'enquête distincts (`cross_case_iocs`)
    - IOC présents dans >= 2 sources distinctes (`multi_source_iocs`)
    - Cibles (entités) partagées entre >= 2 dossiers (`cross_case_entities`)
    """
    with get_db_connection() as conn:
        # 1. IOC partagés entre plusieurs dossiers
        cc_iocs = conn.execute(
            """
            SELECT ci.ioc_type, ci.value_raw, ci.value_defanged,
                   COUNT(DISTINCT ca.case_id) AS cases_count,
                   GROUP_CONCAT(DISTINCT cf.code_ref || ' — ' || cf.title) AS cases_list
            FROM cyber_iocs ci
            JOIN case_articles ca ON ca.article_id = ci.article_id
            JOIN case_files cf ON cf.id = ca.case_id
            GROUP BY ci.ioc_type, ci.value_raw
            HAVING COUNT(DISTINCT ca.case_id) >= 2
            ORDER BY cases_count DESC
            LIMIT ?
            """,
            (limit,),
        ).fetchall()

        # 2. IOC récurrents sur >= 2 sources distinctes (indicateurs persistants)
        ms_iocs = conn.execute(
            """
            SELECT ioc_type, value_raw, value_defanged,
                   COUNT(DISTINCT article_id) AS articles_count,
                   COUNT(DISTINCT source_name) AS sources_count,
                   GROUP_CONCAT(DISTINCT source_name) AS sources_list,
                   MAX(first_seen_at) AS last_seen_at
            FROM cyber_iocs
            WHERE article_id IS NOT NULL
            GROUP BY ioc_type, value_raw
            HAVING COUNT(DISTINCT source_name) >= 2 OR COUNT(DISTINCT article_id) >= 3
            ORDER BY sources_count DESC, articles_count DESC
            LIMIT ?
            """,
            (limit,),
        ).fetchall()

        # 3. Entités (Cibles) communes entre >= 2 dossiers
        case_art_rows = conn.execute(
            """
            SELECT cf.id AS case_id, cf.code_ref, cf.title AS case_title, a.detected_entities_json
            FROM case_articles ca
            JOIN case_files cf ON cf.id = ca.case_id
            JOIN articles a ON a.id = ca.article_id
            WHERE a.detected_entities_json IS NOT NULL AND a.detected_entities_json != '[]'
            """
        ).fetchall()

    ent_to_cases: Dict[str, Dict[int, str]] = {}
    for r in case_art_rows:
        try:
            ents = json.loads(r["detected_entities_json"] or "[]")
        except Exception:
            continue
        label = f"{r['code_ref']} — {r['case_title']}"
        for e in ents:
            name = str(e.get("name") or "").strip()
            if name:
                ent_to_cases.setdefault(name, {})[int(r["case_id"])] = label

    cross_case_entities = [
        {
            "entity_name": name,
            "cases_count": len(cmap),
            "cases": list(cmap.values()),
        }
        for name, cmap in ent_to_cases.items()
        if len(cmap) >= 2
    ]
    cross_case_entities.sort(key=lambda x: x["cases_count"], reverse=True)

    return {
        "cross_case_iocs": [dict(r) for r in cc_iocs],
        "multi_source_iocs": [dict(r) for r in ms_iocs],
        "cross_case_entities": cross_case_entities[:limit],
        "stats": {
            "cross_case_iocs_count": len(cc_iocs),
            "multi_source_iocs_count": len(ms_iocs),
            "cross_case_entities_count": len(cross_case_entities),
        },
    }
