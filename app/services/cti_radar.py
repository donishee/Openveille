"""
Radar Cyber V7 — Vulnérabilités CISA KEV + CERT-FR & Surveillance passive surface .dj (Lot 2B).
1. Synchronise le catalogue CISA KEV (JSON officiel) et les flux RSS CERT-FR (Alertes & Avis).
2. Croise chaque vulnérabilité avec le parc technologique surveillé (`cyber_watch_stack`)
   pour prioriser immédiatement les alertes touchant les infrastructures de Djibouti / Corne de l'Afrique.
3. Surveille passivement l'usurpation de noms de domaines (`.dj` / institutions / banques / ports)
   via Certificate Transparency (`crt.sh`) SANS aucun scan actif intrusif.
4. Détecte dans les dépêches ingérées les revendications ransomware / hacktivistes / sabotage câbles sous-marins.
"""

import asyncio
import email.utils
import json
import logging
import re
import urllib.parse
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

import feedparser

from app.core.security import safe_fetch
from app.database import get_db_connection, record_audit_event, utc_now_iso, utc_offset_iso
from app.services.cti_engine import defang_indicator

logger = logging.getLogger("openveille.cti_radar")

CISA_KEV_URL = "https://www.cisa.gov/sites/default/files/feeds/known_exploited_vulnerabilities.json"
CERT_FR_ALERTE_RSS = "https://www.cert.ssi.gouv.fr/alerte/feed/"
CERT_FR_AVIS_RSS = "https://www.cert.ssi.gouv.fr/avis/feed/"
CRT_SH_URL_TEMPLATE = "https://crt.sh/?q=%25{kw}%25&output=json"

_CVE_RE = re.compile(r"\bCVE-(?:1999|20[0-3]\d)-\d{4,7}\b", re.IGNORECASE)
_PHISHING_CUES_RE = re.compile(
    r"(login|signin|secure|verify|verif|auth|webmail|mail|vpn|portal|portail|"
    r"admin|account|compte|support|update|billing|pay|bank|gov|gouv|sso|pass)",
    re.IGNORECASE,
)

# Motifs revendications cyber visant Djibouti / Corne de l'Afrique / câbles sous-marins
_REGIONAL_TARGET_RE = re.compile(
    r"\b(djibouti|djiboutien|doraleh|damerjog|bab el[- ]mandeb|mer rouge|red sea|"
    r"ethiopia|éthiopie|somalia|somalie|somaliland|eritrea|érythrée|\.dj\b|djibouti telecom|"
    r"addis ababa|mogadishu|hargeisa|câble sous-marin|subsea cable|submarine cable)\b",
    re.IGNORECASE,
)
_CYBER_THREAT_ACTOR_RE = re.compile(
    r"\b(ransomware|rançongiciel|lockbit|ransomhub|akira|play ransomware|blackcat|alphv|cl0p|"
    r"anonymous sudan|killnet|noname057|cyberav3ngers|handala|hacktivist|hacktiviste|"
    r"cyberattaque|cyberattack|cyber-attaque|data breach|fuite de données|exfiltration|"
    r"ddos|defacement|défiguration|défacement|sabotage.{0,25}câble|cable.{0,25}cut|"
    r"cable.{0,25}sabotage|zero[- ]day|apt\d+)\b",
    re.IGNORECASE,
)


def _parse_pub_date(raw: Optional[str]) -> str:
    if not raw:
        return utc_now_iso()
    s = str(raw).strip()
    # Format YYYY-MM-DD (CISA KEV)
    if re.match(r"^\d{4}-\d{2}-\d{2}$", s):
        return f"{s}T00:00:00+00:00"
    try:
        dt = email.utils.parsedate_to_datetime(s)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.astimezone(timezone.utc).isoformat(timespec="seconds")
    except Exception:
        pass
    try:
        dt = datetime.fromisoformat(s.replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.astimezone(timezone.utc).isoformat(timespec="seconds")
    except Exception:
        return utc_now_iso()


def list_watch_stack_sync() -> List[Dict[str, Any]]:
    with get_db_connection() as conn:
        rows = conn.execute(
            """
            SELECT id, name, vendor, category, keywords_json, is_active, created_at
            FROM cyber_watch_stack
            ORDER BY category ASC, name ASC
            """
        ).fetchall()
    out: List[Dict[str, Any]] = []
    for r in rows:
        item = dict(r)
        try:
            item["keywords"] = json.loads(item.get("keywords_json") or "[]")
        except Exception:
            item["keywords"] = []
        item["is_active"] = bool(item.get("is_active"))
        out.append(item)
    return out


def _match_text_against_stack(text: str, stack: List[Dict[str, Any]]) -> List[str]:
    low = (text or "").lower()
    matched: List[str] = []
    for item in stack:
        if not item.get("is_active", True):
            continue
        kws = item.get("keywords") or []
        for kw in kws:
            k = str(kw or "").strip().lower()
            if len(k) < 2:
                continue
            if re.search(rf"(?<![a-z0-9]){re.escape(k)}(?![a-z0-9])", low):
                matched.append(str(item["name"]))
                break
    return matched


def rematch_advisories_against_stack_sync() -> int:
    """Recalcule les correspondances de parc technologique sur tous les avis CVE en base."""
    stack = list_watch_stack_sync()
    updated = 0
    with get_db_connection() as conn:
        rows = conn.execute("SELECT id, title, summary FROM cyber_advisories").fetchall()
        for r in rows:
            matches = _match_text_against_stack(f"{r['title'] or ''} {r['summary'] or ''}", stack)
            conn.execute(
                "UPDATE cyber_advisories SET matched_techs_json = ? WHERE id = ?",
                (json.dumps(matches, ensure_ascii=False), int(r["id"])),
            )
            updated += 1
        conn.commit()
    return updated


def add_watch_stack_item_sync(
    name: str,
    vendor: str,
    category: str,
    keywords: List[str],
    actor: str = "Chef de Service",
    role: str = "chief",
) -> Dict[str, Any]:
    clean_name = name.strip()[:100]
    clean_kws = [k.strip() for k in keywords if k and k.strip()][:20]
    if not clean_kws:
        clean_kws = [clean_name.lower()]
    with get_db_connection() as conn:
        cur = conn.execute(
            """
            INSERT INTO cyber_watch_stack (name, vendor, category, keywords_json, is_active)
            VALUES (?, ?, ?, ?, 1)
            ON CONFLICT(name) DO UPDATE SET
                vendor = excluded.vendor,
                category = excluded.category,
                keywords_json = excluded.keywords_json,
                is_active = 1
            """,
            (clean_name, vendor.strip()[:80], category.strip()[:60] or "Infrastructure", json.dumps(clean_kws, ensure_ascii=False)),
        )
        conn.commit()
        row = conn.execute(
            "SELECT id, name, vendor, category, keywords_json, is_active, created_at FROM cyber_watch_stack WHERE name = ?",
            (clean_name,),
        ).fetchone()
    rematch_advisories_against_stack_sync()
    record_audit_event(actor, role, "cyber_stack_upsert", "cyber_watch_stack", row["id"], clean_name)
    out = dict(row)
    out["keywords"] = clean_kws
    out["is_active"] = bool(out["is_active"])
    return out


def delete_watch_stack_item_sync(item_id: int, actor: str = "Chef de Service", role: str = "chief") -> bool:
    with get_db_connection() as conn:
        cur = conn.execute("DELETE FROM cyber_watch_stack WHERE id = ?", (item_id,))
        conn.commit()
        deleted = cur.rowcount > 0
    if deleted:
        rematch_advisories_against_stack_sync()
        record_audit_event(actor, role, "cyber_stack_delete", "cyber_watch_stack", item_id, "")
    return deleted


async def sync_cyber_advisories() -> Dict[str, Any]:
    """Synchronise CISA KEV + CERT-FR (Alertes & Avis) et croise avec le parc `cyber_watch_stack`."""
    stack = list_watch_stack_sync()
    collected: List[Dict[str, Any]] = []
    errors: List[str] = []

    # 1. CISA KEV (JSON officiel)
    try:
        res = await safe_fetch(CISA_KEV_URL, timeout=18.0, max_bytes=12 * 1024 * 1024, use_curl_fallback=True)
        if res.status_code == 200:
            payload = json.loads(res.text)
            vulns = payload.get("vulnerabilities") or []
            vulns.sort(key=lambda v: str(v.get("dateAdded") or ""), reverse=True)
            kept_kev = 0
            for v in vulns:
                cve_id = str(v.get("cveID") or "").strip().upper()
                if not cve_id:
                    continue
                vendor = str(v.get("vendorProject") or "").strip()
                product = str(v.get("product") or "").strip()
                vname = str(v.get("vulnerabilityName") or "").strip()
                desc = str(v.get("shortDescription") or "").strip()
                ransomware_use = str(v.get("knownRansomwareCampaignUse") or "").strip()
                title = f"{cve_id} — {vendor} {product} : {vname}"[:260]
                summary = desc
                if ransomware_use.lower() == "known":
                    summary = f"[RANSOMWARE CONNU] {summary}"
                matched = _match_text_against_stack(f"{title} {vendor} {product} {summary}", stack)
                # Garder les 80 plus récents + tout KEV correspondant à notre parc technologique (jusqu'à 200)
                if kept_kev < 80 or matched:
                    collected.append({
                        "source": "cisa_kev",
                        "advisory_id": f"CISA-KEV-{cve_id}",
                        "title": title,
                        "cve_ids": [cve_id],
                        "severity": "critical",
                        "is_kev": 1,
                        "published_at": _parse_pub_date(v.get("dateAdded")),
                        "due_date": str(v.get("dueDate") or ""),
                        "url": f"https://nvd.nist.gov/vuln/detail/{cve_id}",
                        "summary": summary[:1200],
                        "matched_techs": matched,
                    })
                    kept_kev += 1
                    if kept_kev >= 220:
                        break
        else:
            errors.append(f"CISA KEV HTTP {res.status_code}")
    except Exception as exc:
        logger.warning(f"Sync CISA KEV échouée : {exc}")
        errors.append(f"CISA KEV : {exc}")

    # 2. CERT-FR Alertes & Avis RSS
    for src_code, feed_url, default_sev in (
        ("cert_fr_alerte", CERT_FR_ALERTE_RSS, "critical"),
        ("cert_fr_avis", CERT_FR_AVIS_RSS, "high"),
    ):
        try:
            res = await safe_fetch(feed_url, timeout=15.0, max_bytes=4 * 1024 * 1024, use_curl_fallback=True)
            if res.status_code == 200:
                parsed = await asyncio.to_thread(feedparser.parse, res.text)
                for entry in (parsed.entries or [])[:40]:
                    link = str(entry.get("link") or "").strip()
                    title = str(entry.get("title") or "").strip()
                    summary = re.sub(r"<[^>]+>", " ", str(entry.get("summary") or entry.get("description") or ""))
                    summary = re.sub(r"\s+", " ", summary).strip()
                    if not title:
                        continue
                    # Extraire référence CERTFR-YYYY-ALE-NNN / CERTFR-YYYY-AVI-NNN
                    ref_m = re.search(r"CERTFR-\d{4}-[A-Z]{3}-\d+", f"{title} {link}", re.IGNORECASE)
                    adv_id = ref_m.group(0).upper() if ref_m else f"{src_code.upper()}-{abs(hash(link or title))}"
                    cves = sorted({m.upper() for m in _CVE_RE.findall(f"{title} {summary}")})
                    matched = _match_text_against_stack(f"{title} {summary}", stack)
                    collected.append({
                        "source": src_code,
                        "advisory_id": adv_id,
                        "title": title[:260],
                        "cve_ids": cves,
                        "severity": default_sev,
                        "is_kev": 0,
                        "published_at": _parse_pub_date(entry.get("published") or entry.get("updated")),
                        "due_date": "",
                        "url": link,
                        "summary": summary[:1200],
                        "matched_techs": matched,
                    })
            else:
                errors.append(f"{src_code} HTTP {res.status_code}")
        except Exception as exc:
            logger.warning(f"Sync {src_code} échouée : {exc}")
            errors.append(f"{src_code} : {exc}")

    # 3. Persistance atomique
    inserted = 0
    matched_count = 0
    with get_db_connection() as conn:
        for adv in collected:
            if adv["matched_techs"]:
                matched_count += 1
            exists = conn.execute(
                "SELECT id FROM cyber_advisories WHERE advisory_id = ?", (adv["advisory_id"],)
            ).fetchone()
            conn.execute(
                """
                INSERT INTO cyber_advisories (
                    source, advisory_id, title, cve_ids_json, severity, is_kev,
                    published_at, due_date, url, summary, matched_techs_json
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(advisory_id) DO UPDATE SET
                    title = excluded.title,
                    cve_ids_json = excluded.cve_ids_json,
                    severity = excluded.severity,
                    is_kev = excluded.is_kev,
                    due_date = excluded.due_date,
                    url = excluded.url,
                    summary = excluded.summary,
                    matched_techs_json = excluded.matched_techs_json
                """,
                (
                    adv["source"],
                    adv["advisory_id"],
                    adv["title"],
                    json.dumps(adv["cve_ids"]),
                    adv["severity"],
                    adv["is_kev"],
                    adv["published_at"],
                    adv["due_date"],
                    adv["url"],
                    adv["summary"],
                    json.dumps(adv["matched_techs"], ensure_ascii=False),
                ),
            )
            if not exists:
                inserted += 1
        conn.commit()

    return {
        "fetched": len(collected),
        "inserted": inserted,
        "matched_stack_count": matched_count,
        "errors": errors,
        "synced_at": utc_now_iso(),
    }


def list_cyber_advisories_sync(
    source: Optional[str] = None,
    matched_only: bool = False,
    kev_only: bool = False,
    q: Optional[str] = None,
    limit: int = 100,
) -> Dict[str, Any]:
    lim = max(1, min(limit, 400))
    where: List[str] = []
    params: List[Any] = []

    if source and source != "all":
        where.append("source = ?")
        params.append(source)
    if matched_only:
        where.append("matched_techs_json != '[]' AND matched_techs_json IS NOT NULL")
    if kev_only:
        where.append("is_kev = 1")
    if q and q.strip():
        like = f"%{q.strip()}%"
        where.append("(advisory_id LIKE ? OR title LIKE ? OR summary LIKE ? OR cve_ids_json LIKE ?)")
        params.extend([like, like, like, like])

    where_sql = f"WHERE {' AND '.join(where)}" if where else ""
    with get_db_connection() as conn:
        rows = conn.execute(
            f"""
            SELECT id, source, advisory_id, title, cve_ids_json, severity, is_kev,
                   published_at, due_date, url, summary, matched_techs_json, created_at
            FROM cyber_advisories
            {where_sql}
            ORDER BY CASE WHEN matched_techs_json != '[]' THEN 0 ELSE 1 END,
                     is_kev DESC,
                     published_at DESC
            LIMIT ?
            """,
            [*params, lim],
        ).fetchall()
        total = conn.execute("SELECT COUNT(*) FROM cyber_advisories").fetchone()[0]
        kev_total = conn.execute("SELECT COUNT(*) FROM cyber_advisories WHERE is_kev = 1").fetchone()[0]
        matched_total = conn.execute(
            "SELECT COUNT(*) FROM cyber_advisories WHERE matched_techs_json != '[]' AND matched_techs_json IS NOT NULL"
        ).fetchone()[0]

    items: List[Dict[str, Any]] = []
    for r in rows:
        it = dict(r)
        try:
            it["cve_ids"] = json.loads(it.get("cve_ids_json") or "[]")
        except Exception:
            it["cve_ids"] = []
        try:
            it["matched_techs"] = json.loads(it.get("matched_techs_json") or "[]")
        except Exception:
            it["matched_techs"] = []
        it["is_kev"] = bool(it.get("is_kev"))
        items.append(it)

    return {
        "items": items,
        "total": int(total),
        "kev_total": int(kev_total),
        "matched_total": int(matched_total),
    }


# -------------------------------------------------------------
# SURVEILLANCE PASSIVE SURFACE .DJ & ANTI-PHISHING (crt.sh)
# -------------------------------------------------------------

def list_brand_watch_sync() -> List[Dict[str, Any]]:
    with get_db_connection() as conn:
        rows = conn.execute(
            """
            SELECT id, name, keyword, official_domains_json, category, is_active, created_at
            FROM cyber_brand_watch
            ORDER BY category ASC, name ASC
            """
        ).fetchall()
    out: List[Dict[str, Any]] = []
    for r in rows:
        it = dict(r)
        try:
            it["official_domains"] = json.loads(it.get("official_domains_json") or "[]")
        except Exception:
            it["official_domains"] = []
        it["is_active"] = bool(it.get("is_active"))
        out.append(it)
    return out


def add_brand_watch_sync(
    name: str,
    keyword: str,
    official_domains: List[str],
    category: str = "Institution",
    actor: str = "Chef de Service",
    role: str = "chief",
) -> Dict[str, Any]:
    clean_name = name.strip()[:100]
    clean_kw = re.sub(r"[^a-zA-Z0-9._-]", "", keyword.strip().lower())[:60]
    clean_doms = [d.strip().lower().lstrip("*.") for d in official_domains if d and d.strip()][:20]
    with get_db_connection() as conn:
        conn.execute(
            """
            INSERT INTO cyber_brand_watch (name, keyword, official_domains_json, category, is_active)
            VALUES (?, ?, ?, ?, 1)
            ON CONFLICT(name) DO UPDATE SET
                keyword = excluded.keyword,
                official_domains_json = excluded.official_domains_json,
                category = excluded.category,
                is_active = 1
            """,
            (clean_name, clean_kw, json.dumps(clean_doms), category.strip()[:60] or "Institution"),
        )
        conn.commit()
        row = conn.execute(
            "SELECT id, name, keyword, official_domains_json, category, is_active, created_at FROM cyber_brand_watch WHERE name = ?",
            (clean_name,),
        ).fetchone()
    record_audit_event(actor, role, "cyber_brand_upsert", "cyber_brand_watch", row["id"], f"{clean_name} ({clean_kw})")
    out = dict(row)
    out["official_domains"] = clean_doms
    out["is_active"] = bool(out["is_active"])
    return out


def delete_brand_watch_sync(brand_id: int, actor: str = "Chef de Service", role: str = "chief") -> bool:
    with get_db_connection() as conn:
        cur = conn.execute("DELETE FROM cyber_brand_watch WHERE id = ?", (brand_id,))
        conn.commit()
        deleted = cur.rowcount > 0
    if deleted:
        record_audit_event(actor, role, "cyber_brand_delete", "cyber_brand_watch", brand_id, "")
    return deleted


def _is_official_domain(domain: str, official_domains: List[str]) -> bool:
    d = domain.lower().strip().lstrip("*.")
    for off in official_domains:
        o = off.lower().strip().lstrip("*.")
        if not o:
            continue
        if d == o or d.endswith("." + o):
            return True
    return False


def scan_local_threat_claims_sync(days: int = 14) -> int:
    """Détecte dans les dépêches locales les revendications ransomware/hacktivistes/câbles sous-marins."""
    cutoff = utc_offset_iso(days=days)
    inserted = 0
    with get_db_connection() as conn:
        rows = conn.execute(
            """
            SELECT id, title, summary, content_clean, source_name, url, published_at
            FROM articles
            WHERE published_at >= ?
            ORDER BY published_at DESC
            LIMIT 600
            """,
            (cutoff,),
        ).fetchall()

        for r in rows:
            blob = f"{r['title'] or ''} {r['summary'] or ''} {(r['content_clean'] or '')[:800]}"
            reg_m = _REGIONAL_TARGET_RE.search(blob)
            thr_m = _CYBER_THREAT_ACTOR_RE.search(blob)
            if not (reg_m and thr_m):
                continue
            indicator = f"ARTICLE-{r['id']}:{(r['title'] or '')[:90]}"
            actor_label = thr_m.group(0)
            target_label = reg_m.group(0)
            sev = "critical" if re.search(r"ransomware|rançongiciel|sabotage|zero[- ]day|data breach|fuite", actor_label, re.I) else "high"
            cur = conn.execute(
                """
                INSERT OR IGNORE INTO cyber_surface_alerts (
                    alert_type, brand_name, indicator, indicator_defanged,
                    issuer_or_group, severity, detail, status, detected_at
                )
                VALUES ('threat_claim', ?, ?, ?, ?, ?, ?, 'open', ?)
                """,
                (
                    target_label[:80],
                    indicator,
                    defang_indicator("url", r["url"] or indicator),
                    f"{actor_label} ({r['source_name'] or 'OSINT'})"[:120],
                    sev,
                    f"{r['title'] or ''} — {(r['summary'] or '')[:220]}"[:400],
                    r["published_at"] or utc_now_iso(),
                ),
            )
            if cur.rowcount > 0:
                inserted += 1
        conn.commit()
    return inserted


async def scan_brand_surface_alerts(run_crt_sh: bool = True) -> Dict[str, Any]:
    """
    Exécute la veille passive anti-phishing (`crt.sh` Certificate Transparency) pour chaque institution
    surveillée (`cyber_brand_watch`) + scan local des revendications ransomware/hacktivistes.
    """
    brands = [b for b in list_brand_watch_sync() if b.get("is_active")]
    crt_inserted = 0
    errors: List[str] = []

    if run_crt_sh:
        for b in brands[:10]:
            kw = str(b.get("keyword") or "").strip()
            if len(kw) < 3:
                continue
            url = CRT_SH_URL_TEMPLATE.format(kw=urllib.parse.quote(kw, safe=""))
            try:
                res = await safe_fetch(url, timeout=12.0, max_bytes=4 * 1024 * 1024, use_curl_fallback=False)
                if res.status_code != 200:
                    errors.append(f"crt.sh ({b['name']}): HTTP {res.status_code}")
                    continue
                try:
                    entries = json.loads(res.text)
                except Exception:
                    errors.append(f"crt.sh ({b['name']}): JSON invalide")
                    continue
                if not isinstance(entries, list):
                    continue

                seen_domains = set()
                off_doms = b.get("official_domains") or []
                candidates: List[Dict[str, Any]] = []
                for entry in entries[:250]:
                    name_val = str(entry.get("name_value") or entry.get("common_name") or "")
                    issuer = str(entry.get("issuer_name") or "")
                    not_before = _parse_pub_date(entry.get("not_before") or entry.get("entry_timestamp"))
                    for line in name_val.splitlines():
                        dom = line.strip().lower().lstrip("*.")
                        if not dom or "." not in dom or " " in dom or dom in seen_domains:
                            continue
                        seen_domains.add(dom)
                        if _is_official_domain(dom, off_doms):
                            continue
                        # Ne retenir que les domaines contenant effectivement le mot-clé surveillé
                        if kw.lower() not in dom:
                            continue
                        sev = "critical" if _PHISHING_CUES_RE.search(dom) else "high"
                        candidates.append({
                            "brand_name": b["name"],
                            "domain": dom,
                            "issuer": issuer[:120],
                            "severity": sev,
                            "detected_at": not_before,
                        })
                        if len(candidates) >= 25:
                            break
                    if len(candidates) >= 25:
                        break

                if candidates:
                    with get_db_connection() as conn:
                        for c in candidates:
                            cur = conn.execute(
                                """
                                INSERT OR IGNORE INTO cyber_surface_alerts (
                                    alert_type, brand_name, indicator, indicator_defanged,
                                    issuer_or_group, severity, detail, status, detected_at
                                )
                                VALUES ('crt_lookalike', ?, ?, ?, ?, ?, ?, 'open', ?)
                                """,
                                (
                                    c["brand_name"],
                                    c["domain"],
                                    defang_indicator("domain", c["domain"]),
                                    c["issuer"] or "Certificate Transparency (crt.sh)",
                                    c["severity"],
                                    f"Certificat TLS détecté hors domaines officiels de {c['brand_name']}.",
                                    c["detected_at"],
                                ),
                            )
                            if cur.rowcount > 0:
                                crt_inserted += 1
                        conn.commit()
            except Exception as exc:
                logger.debug(f"crt.sh échec pour {b['name']}: {exc}")
                errors.append(f"crt.sh ({b['name']}): {exc}")
            await asyncio.sleep(0.35)

    threat_claims_inserted = await asyncio.to_thread(scan_local_threat_claims_sync, 14)

    return {
        "brands_scanned": len(brands[:10]) if run_crt_sh else 0,
        "crt_alerts_inserted": crt_inserted,
        "threat_claims_inserted": threat_claims_inserted,
        "errors": errors,
        "scanned_at": utc_now_iso(),
    }


def list_surface_alerts_sync(
    status: Optional[str] = None,
    alert_type: Optional[str] = None,
    limit: int = 150,
) -> Dict[str, Any]:
    lim = max(1, min(limit, 500))
    where: List[str] = []
    params: List[Any] = []
    if status and status != "all":
        where.append("status = ?")
        params.append(status)
    if alert_type and alert_type != "all":
        where.append("alert_type = ?")
        params.append(alert_type)
    where_sql = f"WHERE {' AND '.join(where)}" if where else ""

    with get_db_connection() as conn:
        rows = conn.execute(
            f"""
            SELECT id, alert_type, brand_name, indicator, indicator_defanged,
                   issuer_or_group, severity, detail, status, detected_at, created_at
            FROM cyber_surface_alerts
            {where_sql}
            ORDER BY CASE status WHEN 'open' THEN 0 WHEN 'confirmed' THEN 1 ELSE 2 END,
                     CASE severity WHEN 'critical' THEN 0 WHEN 'high' THEN 1 ELSE 2 END,
                     detected_at DESC
            LIMIT ?
            """,
            [*params, lim],
        ).fetchall()
        open_count = conn.execute("SELECT COUNT(*) FROM cyber_surface_alerts WHERE status = 'open'").fetchone()[0]
        total = conn.execute("SELECT COUNT(*) FROM cyber_surface_alerts").fetchone()[0]

    return {
        "items": [dict(r) for r in rows],
        "open_count": int(open_count),
        "total": int(total),
    }


def update_surface_alert_status_sync(
    alert_id: int,
    status: str,
    actor: str = "Analyste SDAT",
    role: str = "analyst",
) -> bool:
    if status not in ("open", "confirmed", "false_positive", "dismissed"):
        raise ValueError("Statut invalide (open, confirmed, false_positive, dismissed).")
    with get_db_connection() as conn:
        cur = conn.execute("UPDATE cyber_surface_alerts SET status = ? WHERE id = ?", (status, alert_id))
        conn.commit()
        ok = cur.rowcount > 0
    if ok:
        record_audit_event(actor, role, "cyber_surface_alert_status", "cyber_surface_alert", alert_id, status)
    return ok
