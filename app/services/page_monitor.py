"""
Surveillance de Pages Officielles & Ingestion de PDF Institutionnels (Diff Tracker — V6.1).
- Détecte les modifications silencieuses d'une page officielle (ministères, DPFZA, IGAD, ONU)
  via hash SHA-256 + diff lisible `difflib`.
- Détecte et extrait le texte des nouveaux documents `.pdf` officiels via `pypdf` (100 % protégé `safe_fetch`).
- Injecte automatiquement les changements significatifs et nouveaux PDF dans `articles` (`engine = 'monitor'`)
  afin qu'ils passent par FTS5, NER, Carte Tactique, Auto-FR et Alertes SDAT.
"""

from __future__ import annotations

import difflib
import hashlib
import io
import json
import logging
import re
import urllib.parse
from typing import Any, Dict, List, Optional, Tuple

from bs4 import BeautifulSoup
from pypdf import PdfReader

from app.core.security import SSRFError, safe_fetch
from app.database import get_db_connection, utc_now_iso
from app.entity_engine import detect_article_entities
from app.services.dedup import compute_title_fingerprint, compute_url_hash
from app.services.geo_engine import detect_article_geolocations
from app.services.notifier import notify_priority_article

logger = logging.getLogger("openveille.page_monitor")


def extract_pdf_text_bytes(pdf_bytes: bytes, max_pages: int = 12, max_chars: int = 12000) -> str:
    """Extrait proprement le texte d'un PDF institutionnel en mémoire (sans écriture disque)."""
    reader = PdfReader(io.BytesIO(pdf_bytes))
    chunks: List[str] = []
    total = 0
    for page in reader.pages[:max_pages]:
        txt = (page.extract_text() or "").strip()
        txt = re.sub(r"[ \t]+", " ", txt)
        txt = re.sub(r"\n{3,}", "\n\n", txt)
        if txt:
            chunks.append(txt)
            total += len(txt)
            if total >= max_chars:
                break
    return "\n\n".join(chunks)[:max_chars].strip()


def _extract_page_text_and_pdfs(html_bytes: bytes, base_url: str, css_selector: Optional[str] = None) -> Tuple[str, List[Dict[str, str]]]:
    soup = BeautifulSoup(html_bytes, "html.parser")
    for tag in soup(["script", "style", "noscript", "svg", "nav", "footer"]):
        tag.decompose()

    target = soup
    if css_selector and css_selector.strip():
        selected = soup.select(css_selector.strip())
        if selected:
            text = "\n".join(el.get_text(" ", strip=True) for el in selected)
        else:
            text = soup.get_text("\n", strip=True)
    else:
        main_el = soup.find("main") or soup.find("article") or soup.body or soup
        text = main_el.get_text("\n", strip=True)

    # Normaliser les lignes pour des diffs stables (ignorer compteurs horaires triviaux)
    lines = [re.sub(r"\s+", " ", ln).strip() for ln in text.splitlines()]
    lines = [ln for ln in lines if len(ln) >= 4]
    clean_text = "\n".join(lines)[:40000]

    pdfs: List[Dict[str, str]] = []
    seen_pdf: set[str] = set()
    for a in target.find_all("a", href=True):
        href = str(a.get("href") or "").strip()
        if not href:
            continue
        abs_url = urllib.parse.urljoin(base_url, href)
        parsed = urllib.parse.urlparse(abs_url)
        if parsed.scheme not in ("http", "https"):
            continue
        if parsed.path.lower().endswith(".pdf") or ".pdf?" in abs_url.lower():
            if abs_url in seen_pdf:
                continue
            seen_pdf.add(abs_url)
            label = a.get_text(" ", strip=True) or urllib.parse.unquote(parsed.path.rsplit("/", 1)[-1])
            pdfs.append({"title": label[:180], "url": abs_url})
            if len(pdfs) >= 20:
                break

    return clean_text, pdfs


def _compute_readable_diff(old_text: str, new_text: str, max_lines: int = 40) -> str:
    old_lines = (old_text or "").splitlines()
    new_lines = (new_text or "").splitlines()
    diff = list(difflib.unified_diff(old_lines, new_lines, lineterm="", n=1))
    meaningful = [ln for ln in diff if (ln.startswith("+") or ln.startswith("-")) and not ln.startswith(("+++", "---"))]
    return "\n".join(meaningful[:max_lines])


def _insert_monitor_article(
    title: str,
    url: str,
    source_name: str,
    content: str,
    category: str,
) -> Optional[int]:
    uhash = compute_url_hash(url)
    fp = compute_title_fingerprint(title, source_name)
    now_iso = utc_now_iso()
    ents = detect_article_entities(title, content)
    geos = detect_article_geolocations(title, content)

    with get_db_connection() as conn:
        exists = conn.execute(
            "SELECT id FROM articles WHERE guid_hash = ? OR canonical_url_hash = ? LIMIT 1",
            (uhash, uhash),
        ).fetchone()
        if exists:
            return None
        cur = conn.execute(
            """
            INSERT INTO articles (
                guid_hash, canonical_url_hash, canonical_hash, title, url, source_name,
                published_at, summary, content_clean, reading_time_min, keyword_term,
                engine, detected_entities_json, geo_mentions_json, translation_status
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'monitor', ?, ?, 'none')
            """,
            (
                uhash,
                uhash,
                fp,
                title[:280],
                url,
                source_name[:120],
                now_iso,
                content[:600],
                content[:15000],
                max(1, len(content.split()) // 200),
                category or "Veille Officielle",
                ents,
                geos,
            ),
        )
        art_id = cur.lastrowid
        # Évaluer les règles automatiques SDAT sur le document officiel / changement détecté
        try:
            from app.collector import apply_rules_to_article
            apply_rules_to_article(
                conn,
                article_id=art_id,
                title=title[:280],
                summary=content[:600],
                content_clean=content[:15000],
                source_name=source_name[:120],
                keyword_term=category or "Veille Officielle",
            )
        except Exception as exc_r:
            logger.debug(f"Règles SDAT monitor ignorées ({art_id}): {exc_r}")
        conn.commit()
        return art_id


async def check_single_page_monitor(monitor_id: int) -> Dict[str, Any]:
    """Exécute un cycle de vérification (diff texte + nouveaux PDF) sur un moniteur officiel."""
    with get_db_connection() as conn:
        row = conn.execute("SELECT * FROM page_monitors WHERE id = ?", (monitor_id,)).fetchone()
    if not row:
        return {"ok": False, "error": "Moniteur introuvable"}

    mon = dict(row)
    now_iso = utc_now_iso()
    url = mon["url"]

    try:
        res = await safe_fetch(url, timeout=15.0)
        is_direct_pdf = (
            "application/pdf" in (res.content_type or "").lower()
            or urllib.parse.urlparse(url).path.lower().endswith(".pdf")
            or mon.get("monitor_type") == "pdf_watch" and res.content[:4] == b"%PDF"
        )

        if is_direct_pdf:
            clean_text = extract_pdf_text_bytes(res.content)
            pdfs: List[Dict[str, str]] = [{"title": mon["name"], "url": url}]
        else:
            clean_text, pdfs = _extract_page_text_and_pdfs(res.content, url, mon.get("css_selector"))

        new_hash = hashlib.sha256(clean_text.encode("utf-8", errors="ignore")).hexdigest()
        old_hash = mon.get("last_hash")
        old_text = mon.get("last_snapshot_text") or ""

        changed = False
        diff_summary = ""
        ingested_articles = 0

        if old_hash is None:
            # Premier instantané de référence
            diff_summary = f"Instantané initial capturé ({len(clean_text)} caractères, {len(pdfs)} PDF détecté(s))."
            if is_direct_pdf and clean_text:
                if _insert_monitor_article(f"[PDF Officiel] {mon['name']}", url, f"Veille PDF • {mon['name']}", clean_text, mon["category"]):
                    ingested_articles += 1
        elif new_hash != old_hash:
            changed = True
            diff_summary = _compute_readable_diff(old_text, clean_text)
            if not diff_summary:
                diff_summary = "Modification structurelle détectée sur la page suivie."

            # Enregistrer l'événement de changement
            with get_db_connection() as conn:
                conn.execute(
                    """
                    INSERT INTO page_monitor_events (monitor_id, diff_text, detected_pdfs_json, created_at)
                    VALUES (?, ?, ?, ?)
                    """,
                    (monitor_id, diff_summary[:6000], json.dumps(pdfs, ensure_ascii=False), now_iso),
                )
                conn.commit()

            # Créer une dépêche d'alerte de modification dans le flux principal + notification proactive
            change_url = f"{url}#diff-{new_hash[:10]}"
            body = f"Modification détectée sur la page officielle « {mon['name']} » ({url}).\n\nExtraits des changements :\n{diff_summary}"
            new_art_id = _insert_monitor_article(f"[Changement Officiel] {mon['name']}", change_url, f"Diff • {mon['name']}", body, mon["category"])
            if new_art_id:
                ingested_articles += 1
                try:
                    await notify_priority_article(
                        article_id=new_art_id,
                        title=f"[Changement Officiel] {mon['name']}",
                        source_name=f"Diff • {mon['name']}",
                        url=url,
                        rule_name="Veille Page Officielle (Diff)",
                        tag_name="Prioritaire",
                    )
                except Exception as exc_n:
                    logger.debug(f"Notification diff ignorée: {exc_n}")

        # Ingérer les nouveaux PDF liés sur une page HTML (jusqu'à 3 nouveaux par cycle)
        if not is_direct_pdf and pdfs:
            ingested_pdfs = 0
            for pdf_item in pdfs:
                if ingested_pdfs >= 3:
                    break
                pdf_url = pdf_item["url"]
                uhash = compute_url_hash(pdf_url)
                with get_db_connection() as conn:
                    already = conn.execute("SELECT 1 FROM articles WHERE guid_hash = ? LIMIT 1", (uhash,)).fetchone()
                if already:
                    continue
                try:
                    pdf_res = await safe_fetch(pdf_url, timeout=15.0)
                    if pdf_res.content[:4] == b"%PDF":
                        pdf_txt = extract_pdf_text_bytes(pdf_res.content)
                        if len(pdf_txt) >= 80:
                            art_id = _insert_monitor_article(
                                f"[PDF] {pdf_item['title']}",
                                pdf_url,
                                f"PDF Officiel • {mon['name']}",
                                pdf_txt,
                                mon["category"],
                            )
                            if art_id:
                                ingested_articles += 1
                                ingested_pdfs += 1
                                try:
                                    await notify_priority_article(
                                        article_id=art_id,
                                        title=f"[PDF Officiel] {pdf_item['title']}",
                                        source_name=f"PDF Officiel • {mon['name']}",
                                        url=pdf_url,
                                        rule_name="Nouveau PDF Officiel",
                                        tag_name="Prioritaire",
                                    )
                                except Exception:
                                    pass
                except Exception as exc:
                    logger.debug(f"Extraction PDF ignorée ({pdf_url}): {exc}")

        with get_db_connection() as conn:
            conn.execute(
                """
                UPDATE page_monitors
                SET last_hash = ?,
                    last_snapshot_text = ?,
                    last_diff_summary = CASE WHEN ? != '' THEN ? ELSE last_diff_summary END,
                    last_changed_at = CASE WHEN ? = 1 THEN ? ELSE last_changed_at END,
                    last_checked_at = ?,
                    last_error = NULL
                WHERE id = ?
                """,
                (new_hash, clean_text, diff_summary, diff_summary[:1200], 1 if changed else 0, now_iso, now_iso, monitor_id),
            )
            conn.commit()

        return {
            "ok": True,
            "monitor_id": monitor_id,
            "changed": changed,
            "pdfs_found": len(pdfs),
            "ingested_articles": ingested_articles,
            "diff_summary": diff_summary,
        }
    except (SSRFError, Exception) as exc:
        err_msg = str(exc)[:300]
        with get_db_connection() as conn:
            conn.execute(
                "UPDATE page_monitors SET last_checked_at = ?, last_error = ? WHERE id = ?",
                (now_iso, err_msg, monitor_id),
            )
            conn.commit()
        return {"ok": False, "monitor_id": monitor_id, "error": err_msg}


async def run_all_page_monitors() -> Dict[str, int]:
    with get_db_connection() as conn:
        rows = conn.execute("SELECT id FROM page_monitors WHERE is_active = 1").fetchall()
    checked = 0
    changed = 0
    ingested = 0
    for r in rows:
        res = await check_single_page_monitor(r["id"])
        checked += 1
        if res.get("changed"):
            changed += 1
        ingested += int(res.get("ingested_articles") or 0)
    return {"checked": checked, "changed": changed, "ingested": ingested}
