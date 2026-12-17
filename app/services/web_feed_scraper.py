"""
Moteur Web Feeds (Scraper Virtuel pour Sites Institutionnels sans Flux RSS) — OpenVeille V6.
Permet de surveiller des pages officielles (ministères, présidence, autorités portuaires,
états-majors, communiqués) en extrayant automatiquement les nouvelles publications
via sélecteur CSS personnalisé ou détection heuristique (<article>, cartes, h2/h3 > a).
"""

import asyncio
import logging
import re
import urllib.parse
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from bs4 import BeautifulSoup

from app.core.security import PayloadTooLargeError, SSRFError, normalize_http_url, safe_fetch

logger = logging.getLogger("openveille.web_feed")

# Chemins typiquement non-éditoriaux à exclure de l'heuristique
_SKIP_PATH_PATTERNS = re.compile(
    r"/(?:login|signin|signup|register|contact|about|a-propos|privacy|terms|mentions-legales|"
    r"cookies|search|recherche|tag|tags|category|categorie|author|auteur|wp-login|cart|shop|faq)(?:/|$)",
    re.IGNORECASE,
)

# Sélecteurs heuristiques ordonnés du plus précis au plus générique
_HEURISTIC_SELECTORS = [
    "article a[href]",
    ".post a[href], .news-item a[href], .article-item a[href], .press-release a[href]",
    ".card a[href], .entry-title a[href], .post-title a[href]",
    "main h2 a[href], main h3 a[href], section h2 a[href], section h3 a[href]",
    "h2 a[href], h3 a[href]",
]


def _extract_links_from_html(
    html_text: str,
    base_url: str,
    css_selector: Optional[str] = None,
    limit: int = 25,
) -> List[Dict[str, Any]]:
    """Extraction synchrone BS4 exécutée dans un thread dédié."""
    soup = BeautifulSoup(html_text, "html.parser")
    base_parsed = urllib.parse.urlparse(base_url)
    base_host = base_parsed.netloc.lower()

    # Retirer navigation, pied de page et scripts pour éviter le bruit
    for noisy in soup.find_all(["nav", "footer", "script", "style", "noscript", "aside"]):
        noisy.decompose()

    candidates = []
    if css_selector and css_selector.strip():
        try:
            raw_nodes = soup.select(css_selector.strip())
            for node in raw_nodes:
                if node.name == "a" and node.get("href"):
                    candidates.append((node, node.parent))
                else:
                    link = node.find("a", href=True)
                    if link:
                        candidates.append((link, node))
        except Exception as exc:
            logger.warning(f"Sélecteur CSS invalide ({css_selector}): {exc}")

    if not candidates:
        for sel in _HEURISTIC_SELECTORS:
            found = soup.select(sel)
            if len(found) >= 2:
                candidates = [(a, a.find_parent(["article", "div", "li"]) or a.parent) for a in found]
                break

    if not candidates:
        # Dernier recours : tous les liens internes avec texte >= 24 caractères
        for a in soup.find_all("a", href=True):
            txt = a.get_text(" ", strip=True)
            if len(txt) >= 24:
                candidates.append((a, a.parent))

    items: List[Dict[str, Any]] = []
    seen_urls = set()
    now_iso = datetime.now(timezone.utc).replace(microsecond=0).isoformat()

    for link_el, container in candidates:
        href = (link_el.get("href") or "").strip()
        if not href or href.startswith(("#", "javascript:", "mailto:", "tel:")):
            continue

        full_url = urllib.parse.urljoin(base_url, href)
        norm_url = normalize_http_url(full_url)
        if not norm_url or norm_url in seen_urls or norm_url == normalize_http_url(base_url):
            continue

        parsed = urllib.parse.urlparse(norm_url)
        # Rester sur le même domaine (ou sous-domaine direct) sauf si sélecteur explicite
        if not css_selector:
            if parsed.netloc.lower() != base_host and not parsed.netloc.lower().endswith("." + base_host):
                continue
        if _SKIP_PATH_PATTERNS.search(parsed.path):
            continue

        # Extraction du titre
        title = link_el.get_text(" ", strip=True)
        if len(title) < 12 and container is not None:
            heading = container.find(["h1", "h2", "h3", "h4"])
            if heading:
                title = heading.get_text(" ", strip=True)
        if not title or len(title) < 12:
            continue
        title = re.sub(r"\s+", " ", title).strip()[:280]

        # Extraction résumé & image éventuelle depuis la carte parente
        summary = ""
        image_url = None
        if container is not None:
            p_el = container.find("p")
            if p_el:
                summary = re.sub(r"\s+", " ", p_el.get_text(" ", strip=True))[:400]
            img_el = container.find("img")
            if img_el:
                src = img_el.get("src") or img_el.get("data-src") or img_el.get("data-lazy-src")
                if src and not src.startswith("data:"):
                    image_url = urllib.parse.urljoin(base_url, src.strip())

        seen_urls.add(norm_url)
        items.append({
            "title": title,
            "link": norm_url,
            "summary": summary,
            "image_url": image_url,
            "published_at": now_iso,
        })
        if len(items) >= limit:
            break

    return items


async def scrape_web_feed(
    page_url: str,
    css_selector: Optional[str] = None,
    limit: int = 25,
) -> Dict[str, Any]:
    """
    Télécharge une page web institutionnelle (SSRF-safe) et en extrait un flux virtuel d'articles.
    """
    try:
        res = await safe_fetch(
            page_url,
            headers={"Accept": "text/html,application/xhtml+xml;q=0.9,*/*;q=0.8"},
            timeout=15.0,
            use_curl_fallback=True,
        )
    except (SSRFError, PayloadTooLargeError) as exc:
        return {"success": False, "url": page_url, "items": [], "error": str(exc)}
    except Exception as exc:
        return {"success": False, "url": page_url, "items": [], "error": f"Erreur réseau : {exc}"}

    if res.status_code != 200 or not res.content:
        return {
            "success": False,
            "url": res.url,
            "items": [],
            "error": f"HTTP {res.status_code}",
        }

    html_text = res.text
    items = await asyncio.to_thread(_extract_links_from_html, html_text, res.url, css_selector, limit)

    # Extraire titre du site
    site_title = urllib.parse.urlparse(res.url).netloc
    try:
        title_match = re.search(r"<title[^>]*>(.*?)</title>", html_text, re.IGNORECASE | re.DOTALL)
        if title_match:
            cleaned = re.sub(r"\s+", " ", title_match.group(1)).strip()
            if cleaned:
                site_title = cleaned[:120]
    except Exception:
        pass

    return {
        "success": len(items) > 0,
        "url": res.url,
        "site_title": site_title,
        "count": len(items),
        "items": items,
        "error": None if items else "Aucun lien d'article détecté (essayez de préciser un sélecteur CSS).",
    }
