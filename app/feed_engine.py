"""
Module d'ingénierie des flux RSS & OPML 2.0 pour OpenVeille V6 :
1. Auto-discovery universel sécurisé (`safe_fetch` anti-SSRF, TLS actif, suggestion Web Feed si site sans RSS)
2. Extraction de métadonnées et favicons haute fidélité
3. Import OPML sécurisé (`defusedxml`) et Export OPML 2.0 garanti sans crash (`ElementTree.Element` avec échappement XML strict)
4. Catalogue officiel curaté des sources Corne de l'Afrique, Mer Rouge, Yémen, Érythrée & OSINT (sans UKMTO)
"""

import asyncio
import logging
import re
import urllib.parse
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from typing import Any, Dict, List, Tuple

import feedparser
from bs4 import BeautifulSoup
from defusedxml import ElementTree as DefusedET

from app.core.security import PayloadTooLargeError, SSRFError, safe_fetch, sanitize_safe_href

logger = logging.getLogger("openveille.feed_engine")

# Catalogue d'élite régional et géopolitique pré-qualifié (sans UKMTO)
CURATED_SOURCES_CATALOG: List[Dict[str, Any]] = [
    # --- PÔLE DJIBOUTI ---
    {
        "name": "La Nation Djibouti",
        "category": "Presse Nationale",
        "region": "Djibouti",
        "color": "#2563eb",
        "source_type": "officiel",
        "feed_url": "https://www.lanation.dj/feed/",
        "site_url": "https://www.lanation.dj",
        "description": "Quotidien national officiel de la République de Djibouti.",
    },
    {
        "name": "Agence Djiboutienne d'Information (ADI)",
        "category": "Presse Nationale",
        "region": "Djibouti",
        "color": "#1d4ed8",
        "source_type": "officiel",
        "feed_url": "https://www.adi.dj/rss",
        "site_url": "https://www.adi.dj",
        "description": "Agence de presse gouvernementale officielle de la République de Djibouti.",
    },
    {
        "name": "RTD (Radio Télévision de Djibouti)",
        "category": "Presse Nationale",
        "region": "Djibouti",
        "color": "#3b82f6",
        "source_type": "officiel",
        "feed_url": "https://www.rtd.dj/feed/",
        "site_url": "https://www.rtd.dj",
        "description": "Média audiovisuel public national de la République de Djibouti.",
    },
    # --- PÔLE ÉTHIOPIE ---
    {
        "name": "Addis Standard",
        "category": "Presse Régionale",
        "region": "Éthiopie",
        "color": "#f59e0b",
        "feed_url": "https://addisstandard.com/feed/",
        "site_url": "https://addisstandard.com",
        "description": "Média indépendant couvrant la politique, les conflits et l'économie en Éthiopie.",
    },
    {
        "name": "The Reporter Ethiopia (English)",
        "category": "Presse Régionale",
        "region": "Éthiopie",
        "color": "#f59e0b",
        "feed_url": "https://www.thereporterethiopia.com/feed/",
        "site_url": "https://www.thereporterethiopia.com/",
        "description": "Hebdomadaire indépendant éthiopien en anglais.",
    },
    {
        "name": "The Reporter Ethiopia (Amharic)",
        "category": "Presse Régionale",
        "region": "Éthiopie",
        "color": "#f59e0b",
        "feed_url": "https://ethiopianreporter.com/feed/",
        "site_url": "https://ethiopianreporter.com/",
        "description": "Édition amharique de The Reporter Ethiopia.",
    },
    {
        "name": "Borkena",
        "category": "Presse Régionale",
        "region": "Éthiopie",
        "color": "#d97706",
        "feed_url": "https://borkena.com/feed/",
        "site_url": "https://borkena.com",
        "description": "Actualités politiques et sécuritaires sur l'Éthiopie.",
    },
    {
        "name": "Capital Ethiopia",
        "category": "Presse Régionale",
        "region": "Éthiopie",
        "color": "#d97706",
        "feed_url": "https://www.capitalethiopia.com/feed/",
        "site_url": "https://www.capitalethiopia.com/",
        "description": "Journal économique, financier et politique à Addis-Abeba.",
    },
    {
        "name": "Addis Fortune",
        "category": "Presse Régionale",
        "region": "Éthiopie",
        "color": "#b45309",
        "feed_url": "https://addisfortune.news/feed/",
        "site_url": "https://addisfortune.news/",
        "description": "Hebdomadaire économique et d'affaires en Éthiopie.",
    },
    {
        "name": "Ethiopia Insight",
        "category": "Presse Régionale",
        "region": "Éthiopie",
        "color": "#78350f",
        "feed_url": "https://www.ethiopia-insight.com/feed/",
        "site_url": "https://www.ethiopia-insight.com/",
        "description": "Analyses approfondies sur la politique et les conflits éthiopiens.",
    },
    # --- PÔLE ÉRYTHRÉE ---
    {
        "name": "Shabait (Eritrea Ministry of Information)",
        "category": "Presse Régionale",
        "region": "Érythrée",
        "color": "#06b6d4",
        "source_type": "officiel",
        "feed_url": "https://shabait.com/feed/",
        "site_url": "https://shabait.com/",
        "description": "Portail officiel du Ministère de l'Information de l'Érythrée (Asmara).",
    },
    {
        "name": "Awate (Eritrean News & Analysis)",
        "category": "Presse Régionale",
        "region": "Érythrée",
        "color": "#0891b2",
        "feed_url": "https://awate.com/feed/",
        "site_url": "https://awate.com/",
        "description": "Média indépendant d'analyse politique et diplomatique sur l'Érythrée.",
    },
    # --- PÔLE SOMALIE & SOMALILAND ---
    {
        "name": "SONNA (English)",
        "category": "Presse Régionale",
        "region": "Somalie",
        "color": "#10b981",
        "source_type": "web_feed",
        "feed_url": "https://sonna.so/en",
        "site_url": "https://sonna.so/en",
        "description": "Agence nationale de presse somalienne (Mogadiscio) en anglais (Web Feed direct).",
    },
    {
        "name": "SONNA (Somali)",
        "category": "Presse Régionale",
        "region": "Somalie",
        "color": "#10b981",
        "source_type": "web_feed",
        "feed_url": "https://sonna.so/so",
        "site_url": "https://sonna.so/so",
        "description": "Agence nationale de presse somalienne en somali (Web Feed direct).",
    },
    {
        "name": "Garowe Online (English)",
        "category": "Presse Régionale",
        "region": "Somalie",
        "color": "#10b981",
        "feed_url": "https://www.garoweonline.com/feed/en",
        "site_url": "https://www.garoweonline.com/en",
        "description": "Actualité somalienne et du Puntland, analyses politiques et sécuritaires.",
    },
    {
        "name": "Garowe Online (Somali)",
        "category": "Presse Régionale",
        "region": "Somalie",
        "color": "#059669",
        "feed_url": "https://www.garoweonline.com/feed/so",
        "site_url": "https://www.garoweonline.com/so",
        "description": "Édition en langue somalie de Garowe Online.",
    },
    {
        "name": "Somaliland Chronicle",
        "category": "Presse Régionale",
        "region": "Somaliland",
        "color": "#ec4899",
        "feed_url": "https://somalilandchronicle.com/feed/",
        "site_url": "https://somalilandchronicle.com",
        "description": "Actualités diplomatiques, sécuritaires et portuaires du Somaliland (Berbera).",
    },
    {
        "name": "Horseed Media",
        "category": "Presse Régionale",
        "region": "Somalie",
        "color": "#047857",
        "feed_url": "https://horseedmedia.net/feed/",
        "site_url": "https://horseedmedia.net/",
        "description": "Réseau d'information indépendant somalien (Puntland, Bosaso).",
    },
    {
        "name": "Dawan Africa",
        "category": "Presse Régionale",
        "region": "Somalie",
        "color": "#065f46",
        "feed_url": "https://www.dawan.africa/rss.xml",
        "site_url": "https://www.dawan.africa/",
        "description": "Média sur la Corne de l'Afrique, Djibouti et la Somalie.",
    },
    {
        "name": "The Eastleigh Voice",
        "category": "Presse Régionale",
        "region": "Somalie",
        "color": "#10b981",
        "feed_url": "https://news.google.com/rss/search?q=site:eastleighvoice.co.ke+OR+%22Eastleigh+Voice%22&hl=en-KE&gl=KE&ceid=KE:en",
        "site_url": "https://eastleighvoice.co.ke/",
        "description": "Actualités de la communauté somalienne d'Afrique de l'Est.",
    },
    {
        "name": "Radio Dalsan",
        "category": "Presse Régionale",
        "region": "Somalie",
        "color": "#34d399",
        "feed_url": "https://www.radiodalsan.com/feed/",
        "site_url": "https://www.radiodalsan.com/",
        "description": "Dépêches en direct depuis Mogadiscio.",
    },
    {
        "name": "The Somali Digest",
        "category": "Presse Régionale",
        "region": "Somalie",
        "color": "#059669",
        "feed_url": "https://thesomalidigest.com/feed/",
        "site_url": "https://thesomalidigest.com/",
        "description": "Analyses politiques, sécurité et géopolitique de la Somalie.",
    },
    # --- PÔLE YÉMEN & MER ROUGE ---
    {
        "name": "Saba Net Sanaa (FR)",
        "category": "Presse Régionale",
        "region": "Yémen",
        "color": "#ef4444",
        "feed_url": "https://www.saba.ye/fr/rss.xml",
        "site_url": "https://www.saba.ye/fr/",
        "description": "Agence de presse yéménite (Sanaa) en français.",
    },
    {
        "name": "Saba Net Sanaa (EN)",
        "category": "Presse Régionale",
        "region": "Yémen",
        "color": "#ef4444",
        "feed_url": "https://www.saba.ye/en/rss.xml",
        "site_url": "https://www.saba.ye/en/",
        "description": "Agence de presse yéménite (Sanaa) en anglais.",
    },
    {
        "name": "South24 Center for News and Studies",
        "category": "Presse Régionale",
        "region": "Yémen",
        "color": "#dc2626",
        "feed_url": "https://south24.net/news/rss.php",
        "site_url": "https://south24.net/",
        "description": "Centre d'analyse stratégique basé à Aden (Sud-Yémen).",
    },
    {
        "name": "Sana'a Center for Strategic Studies",
        "category": "Presse Régionale",
        "region": "Yémen",
        "color": "#b91c1c",
        "feed_url": "https://sanaacenter.org/feed",
        "site_url": "https://sanaacenter.org/",
        "description": "Think tank indépendant de référence sur le Yémen et la mer Rouge.",
    },
    {
        "name": "Al-Masirah News",
        "category": "Presse Régionale",
        "region": "Yémen",
        "color": "#991b1b",
        "feed_url": "https://www.almasirah.net/rss/",
        "site_url": "https://www.almasirah.net/",
        "description": "Média du mouvement Ansar Allah (Houthis).",
    },
    {
        "name": "Al-Mashhad Al-Yemeni",
        "category": "Presse Régionale",
        "region": "Yémen",
        "color": "#ef4444",
        "feed_url": "https://almashhad-alyemeni.com/feed",
        "site_url": "https://almashhad-alyemeni.com/",
        "description": "Portail d'actualité continue politique et militaire au Yémen.",
    },
    {
        "name": "Mareb Press",
        "category": "Presse Régionale",
        "region": "Yémen",
        "color": "#f87171",
        "feed_url": "https://marebpress.net/rss.php",
        "site_url": "https://marebpress.net/",
        "description": "Actualités sur le gouvernorat de Marib et le Yémen.",
    },
    # --- PÔLE TERRORISME & CONTRE-TERRORISME ---
    {
        "name": "FDD's Long War Journal",
        "category": "Sécurité & Menaces",
        "region": "Terrorisme",
        "color": "#dc2626",
        "feed_url": "https://www.longwarjournal.org/feed",
        "site_url": "https://www.longwarjournal.org/",
        "description": "Suivi des mouvements djihadistes (Al-Shabaab, AQPA, État islamique).",
    },
    {
        "name": "The Soufan Center (IntelBrief)",
        "category": "Sécurité & Menaces",
        "region": "Terrorisme",
        "color": "#b91c1c",
        "feed_url": "https://thesoufancenter.org/feed/",
        "site_url": "https://thesoufancenter.org/",
        "description": "Briefings quotidiens de renseignement géopolitique et antiterroriste.",
    },
    {
        "name": "Militant Wire",
        "category": "Sécurité & Menaces",
        "region": "Terrorisme",
        "color": "#991b1b",
        "feed_url": "https://www.militantwire.com/feed",
        "site_url": "https://www.militantwire.com/",
        "description": "Analyses OSINT et suivi des groupes armés non-étatiques.",
    },
    {
        "name": "CTC Sentinel (West Point)",
        "category": "Sécurité & Menaces",
        "region": "Terrorisme",
        "color": "#7f1d1d",
        "source_type": "web_feed",
        "feed_url": "https://ctc.westpoint.edu/",
        "site_url": "https://ctc.westpoint.edu/",
        "description": "Publication mensuelle du Combating Terrorism Center de West Point (Web Feed).",
    },
    {
        "name": "Centre d'Analyse du Terrorisme (CAT)",
        "category": "Sécurité & Menaces",
        "region": "Terrorisme",
        "color": "#dc2626",
        "feed_url": "https://www.cat-int.org/index.php/feed/",
        "site_url": "https://www.cat-int.org/",
        "description": "Think tank français d'analyse de la menace terroriste.",
    },
    {
        "name": "Counter Extremism Project (CEP)",
        "category": "Sécurité & Menaces",
        "region": "Terrorisme",
        "color": "#b91c1c",
        "feed_url": "https://www.counterextremism.com/rss.xml",
        "site_url": "https://www.counterextremism.com/",
        "description": "Suivi international des réseaux extrémistes.",
    },
    {
        "name": "International Centre for Counter-Terrorism (ICCT)",
        "category": "Sécurité & Menaces",
        "region": "Terrorisme",
        "color": "#991b1b",
        "source_type": "web_feed",
        "feed_url": "https://icct.nl/",
        "site_url": "https://icct.nl/",
        "description": "Centre d'expertise sur la lutte antiterroriste (La Haye — Web Feed).",
    },
    # --- PÔLE TELEGRAM OSINT & TERRAIN ---
    {
        "name": "Telegram OSINT — Tikvah Ethiopia",
        "category": "Presse Régionale",
        "region": "Éthiopie",
        "color": "#f59e0b",
        "source_type": "osint_terrain",
        "feed_url": "https://t.me/s/TikvahEthiopia",
        "site_url": "https://t.me/s/TikvahEthiopia",
        "description": "Principal canal Telegram d'information rapide en Éthiopie.",
    },
    {
        "name": "Telegram OSINT — AnsarAllah Media Center (Yémen)",
        "category": "Sécurité & Menaces",
        "region": "Yémen",
        "color": "#dc2626",
        "source_type": "osint_terrain",
        "feed_url": "https://t.me/s/AnsarAllahMC",
        "site_url": "https://t.me/s/AnsarAllahMC",
        "description": "Canal Telegram de déclarations et opérations au Yémen / Mer Rouge.",
    },
    {
        "name": "Telegram OSINT — Militant Wire",
        "category": "Sécurité & Menaces",
        "region": "Terrorisme",
        "color": "#dc2626",
        "source_type": "osint_terrain",
        "feed_url": "https://t.me/s/MilitantWire",
        "site_url": "https://t.me/s/MilitantWire",
        "description": "Canal Telegram OSINT de suivi des groupes armés.",
    },
    {
        "name": "Telegram OSINT — Garowe Online Live",
        "category": "Presse Régionale",
        "region": "Somalie",
        "color": "#10b981",
        "source_type": "osint_terrain",
        "feed_url": "https://t.me/s/garoweonline",
        "site_url": "https://t.me/s/garoweonline",
        "description": "Flux Telegram direct d'alertes sécuritaires Somalie / Puntland.",
    },
    {
        "name": "Telegram OSINT — Middle East & Red Sea Spectator",
        "category": "Sécurité & Menaces",
        "region": "Yémen",
        "color": "#ef4444",
        "source_type": "osint_terrain",
        "feed_url": "https://t.me/s/Middle_East_Spectator",
        "site_url": "https://t.me/s/Middle_East_Spectator",
        "description": "Suivi OSINT temps réel Mer Rouge, Yémen et Moyen-Orient.",
    },
]


def extract_favicon_url(soup: BeautifulSoup, base_url: str) -> str:
    domain = urllib.parse.urlparse(base_url).netloc
    default_favicon = f"https://www.google.com/s2/favicons?domain={domain}&sz=64"
    if not soup:
        return default_favicon

    icon_link = soup.find(
        "link",
        rel=lambda x: x and any(r in (" ".join(x) if isinstance(x, list) else str(x)).lower() for r in ("icon", "shortcut icon", "apple-touch-icon")),
    )
    if icon_link and icon_link.get("href"):
        href = urllib.parse.urljoin(base_url, str(icon_link.get("href")).strip())
        safe_href = sanitize_safe_href(href)
        if safe_href != "#":
            return safe_href
    return default_favicon


def _extract_sample_articles(parsed_feed: Any, limit: int = 5) -> List[Dict[str, str]]:
    samples = []
    for entry in parsed_feed.entries[:limit]:
        title = entry.get("title", "Sans titre")
        link = sanitize_safe_href(entry.get("link", ""))
        published = entry.get("published", "") or entry.get("updated", "")
        summary = entry.get("summary", "")
        if summary:
            summary = re.sub(r"<[^>]+>", "", summary).strip()[:180]
        samples.append({
            "title": title,
            "link": link,
            "published": published,
            "summary": summary,
        })
    return samples


def _parse_html_for_feeds(body_text: str, final_url: str) -> Tuple[str, str, List[Tuple[str, str, str]]]:
    soup = BeautifulSoup(body_text, "html.parser")
    site_title = ""
    if soup.title and soup.title.string:
        site_title = soup.title.string.strip()
    if not site_title:
        og_name = soup.find("meta", property="og:site_name")
        if og_name and og_name.get("content"):
            site_title = str(og_name.get("content")).strip()
    if not site_title:
        site_title = urllib.parse.urlparse(final_url).netloc

    favicon_url = extract_favicon_url(soup, final_url)
    candidates: List[Tuple[str, str, str]] = []

    for link_tag in soup.find_all(
        "link",
        rel=lambda r: r and "alternate" in (" ".join(r) if isinstance(r, list) else str(r)).lower(),
    ):
        mime = str(link_tag.get("type", "")).lower()
        href = str(link_tag.get("href", "")).strip()
        title = str(link_tag.get("title", "")).strip() or site_title
        # Exclure wp-json / oembed / flux commentaires : ne garder que les vrais flux d'articles RSS / Atom
        href_l = href.lower()
        if (
            href
            and "oembed" not in mime
            and "wp-json" not in href_l
            and "/comments/feed" not in href_l
            and any(m in mime for m in ("rss", "atom", "application/xml", "text/xml"))
        ):
            full_href = urllib.parse.urljoin(final_url, href)
            if sanitize_safe_href(full_href) != "#":
                candidates.append((title, full_href, mime))

    return site_title[:160], favicon_url, candidates[:8]


async def _build_google_news_mirror_feed(domain: str, site_title: str) -> Dict[str, Any] | None:
    """Construit un flux RSS de secours Google News `site:<domaine>` lorsque Cloudflare bloque le site direct."""
    clean_dom = (domain or "").lower().removeprefix("www.").strip()
    if not clean_dom or "google.com" in clean_dom or "t.me" in clean_dom or "youtube.com" in clean_dom:
        return None
    q = urllib.parse.quote(f"site:{clean_dom}")
    gn_url = f"https://news.google.com/rss/search?q={q}&hl=en-US&gl=US&ceid=US:en"
    try:
        r = await safe_fetch(gn_url, timeout=10.0)
        if r.status_code != 200:
            return None
        parsed = await asyncio.to_thread(feedparser.parse, r.text)
        if not parsed.entries:
            return None
        label = site_title or clean_dom
        return {
            "name": f"{label} (RSS Secours Google News)",
            "feed_url": gn_url,
            "type": "google_news_mirror",
            "description": f"Flux RSS de contournement Cloudflare via Google News pour {clean_dom}.",
            "entries_count": len(parsed.entries),
            "sample_articles": _extract_sample_articles(parsed, limit=5),
        }
    except Exception:
        return None


async def discover_feeds(raw_url: str) -> Dict[str, Any]:
    """
    Découvre automatiquement les flux RSS/Atom d'un nom de domaine ou URL (ex: `addisstandard.com`).
    - Teste le flux direct, les balises <link rel="alternate">, et les chemins RSS usuels (avec curl_cffi anti-Cloudflare).
    - Si le site est bloqué par Cloudflare (403/520) ou sans RSS, propose automatiquement un flux RSS de secours
      Google News (`site:domaine`) ET/OU le mode Web Feed (site sans RSS).
    """
    target_url = (raw_url or "").strip()
    if not target_url:
        return {"success": False, "site_url": "", "message": "URL ou nom de site manquant."}
    if not target_url.startswith(("http://", "https://")):
        target_url = "https://" + target_url

    parsed_in = urllib.parse.urlparse(target_url)
    in_domain = (parsed_in.netloc or "").lower().removeprefix("www.")
    headers = {
        "Accept": "text/html,application/xhtml+xml,application/xml,application/rss+xml,application/atom+xml;q=0.9,*/*;q=0.8",
        "Accept-Language": "fr-FR,fr;q=0.9,en-US;q=0.8,en;q=0.7",
    }

    resp = None
    fetch_err: str | None = None
    try:
        resp = await safe_fetch(target_url, headers=headers, timeout=12.0, use_curl_fallback=True)
    except (SSRFError, PayloadTooLargeError) as exc:
        return {"success": False, "site_url": target_url, "message": f"Adresse refusée : {exc}"}
    except Exception as exc:
        fetch_err = str(exc)
        logger.warning(f"Accès direct impossible sur {target_url} ({exc}), tentative secours Google News...")

    final_url = resp.url if resp else target_url
    content_type = (resp.content_type if resp else "").lower()
    body_text = resp.text if resp else ""
    final_domain = (urllib.parse.urlparse(final_url).netloc or in_domain).lower().removeprefix("www.")
    favicon_fallback = f"https://www.google.com/s2/favicons?domain={final_domain}&sz=64"

    # CAS 1 : URL directement XML/RSS/Atom (HTTP 200)
    if resp and resp.status_code == 200:
        is_direct_feed = any(t in content_type for t in ("rss", "atom", "xml")) or body_text.lstrip().startswith(
            ("<?xml", "<rss", "<feed")
        )
        if is_direct_feed:
            parsed = await asyncio.to_thread(feedparser.parse, body_text)
            if parsed.entries or parsed.feed.get("title"):
                feed_title = parsed.feed.get("title") or final_domain
                site_link = sanitize_safe_href(parsed.feed.get("link") or final_url)
                if site_link == "#":
                    site_link = final_url
                domain = urllib.parse.urlparse(site_link).netloc or final_domain
                return {
                    "success": True,
                    "site_url": site_link,
                    "site_title": feed_title,
                    "favicon_url": f"https://www.google.com/s2/favicons?domain={domain}&sz=64",
                    "discovered_feeds": [
                        {
                            "name": feed_title,
                            "feed_url": final_url,
                            "type": "atom" if "atom" in content_type else "rss",
                            "description": parsed.feed.get("description", ""),
                            "entries_count": len(parsed.entries),
                            "sample_articles": _extract_sample_articles(parsed, limit=5),
                        }
                    ],
                }

    # CAS 2 : Page HTML 200 -> balises <link rel="alternate">
    site_title = final_domain
    favicon_url = favicon_fallback
    candidate_links: List[Tuple[str, str, str]] = []
    if resp and resp.status_code == 200 and body_text:
        site_title, favicon_url, candidate_links = await asyncio.to_thread(_parse_html_for_feeds, body_text, final_url)

    discovered_feeds: List[Dict[str, Any]] = []
    seen_urls = set()

    for title, f_url, mime in candidate_links:
        if f_url in seen_urls:
            continue
        seen_urls.add(f_url)
        try:
            f_resp = await safe_fetch(f_url, headers=headers, timeout=10.0, use_curl_fallback=True)
            if f_resp.status_code == 200:
                parsed = await asyncio.to_thread(feedparser.parse, f_resp.text)
                if parsed.entries:
                    discovered_feeds.append({
                        "name": parsed.feed.get("title") or title or site_title,
                        "feed_url": f_resp.url,
                        "type": "atom" if "atom" in mime else "rss",
                        "description": parsed.feed.get("description", ""),
                        "entries_count": len(parsed.entries),
                        "sample_articles": _extract_sample_articles(parsed, limit=5),
                    })
        except Exception as exc:
            logger.debug(f"Validation flux ignorée pour {f_url}: {exc}")

    # CAS 3 : Fallback heuristique chemins RSS usuels (avec curl_cffi anti-Cloudflare)
    if not discovered_feeds and not fetch_err:
        parsed_root = urllib.parse.urlparse(final_url)
        base_root = f"{parsed_root.scheme}://{parsed_root.netloc}"
        for path in ("/feed/", "/rss.xml", "/index.php/feed/", "/feed", "/rss", "/atom.xml", "/feed/en", "/?feed=rss2"):
            probe_url = urllib.parse.urljoin(base_root, path)
            if probe_url in seen_urls:
                continue
            seen_urls.add(probe_url)
            try:
                p_resp = await safe_fetch(probe_url, headers=headers, timeout=8.0, use_curl_fallback=True)
                if p_resp.status_code == 200:
                    parsed = await asyncio.to_thread(feedparser.parse, p_resp.text)
                    if parsed.entries:
                        discovered_feeds.append({
                            "name": parsed.feed.get("title") or site_title,
                            "feed_url": p_resp.url,
                            "type": "rss",
                            "description": parsed.feed.get("description", ""),
                            "entries_count": len(parsed.entries),
                            "sample_articles": _extract_sample_articles(parsed, limit=5),
                        })
                        break
            except Exception:
                continue

    # CAS 4 : Si Cloudflare bloque (403/520) ou aucun RSS direct trouvé -> proposer automatiquement Google News `site:`
    if not discovered_feeds and final_domain:
        gn_mirror = await _build_google_news_mirror_feed(final_domain, site_title)
        if gn_mirror:
            discovered_feeds.append(gn_mirror)

    if discovered_feeds:
        return {
            "success": True,
            "site_url": final_url,
            "site_title": site_title,
            "favicon_url": favicon_url,
            "web_feed_available": bool(resp and resp.status_code == 200),
            "discovered_feeds": discovered_feeds,
        }

    return {
        "success": False,
        "site_url": final_url,
        "site_title": site_title,
        "favicon_url": favicon_url,
        "web_feed_available": True,
        "message": (
            f"Aucun flux RSS direct détecté ({fetch_err or f'HTTP {resp.status_code}' if resp else 'site protégé'}). "
            "Vous pouvez surveiller cette page en mode Web Feed (site sans RSS)."
        ),
    }


def parse_opml_content(xml_text: str) -> List[Dict[str, Any]]:
    """
    Parse un fichier OPML 2.0 en toute sécurité via `defusedxml` (protection XXE / Billion Laughs)
    et valide que chaque URL utilise strictement http:// ou https://.
    """
    feeds: List[Dict[str, Any]] = []
    try:
        root = DefusedET.fromstring(xml_text)
        body = root.find("body")
        if body is None:
            body = root

        def walk_outlines(parent_element, current_category: str):
            for outline in parent_element.findall("outline"):
                xml_url = outline.get("xmlUrl") or outline.get("xmlurl")
                text = (outline.get("text") or outline.get("title") or "Source inconnue").strip()
                html_url = outline.get("htmlUrl") or outline.get("htmlurl")

                if xml_url:
                    safe_feed = sanitize_safe_href(xml_url.strip())
                    if safe_feed == "#":
                        continue
                    safe_site = sanitize_safe_href(html_url.strip()) if html_url else "#"
                    feeds.append({
                        "name": text[:160],
                        "feed_url": safe_feed,
                        "site_url": safe_site if safe_site != "#" else None,
                        "category": (current_category or "Général")[:80],
                    })
                else:
                    walk_outlines(outline, text or current_category)

        walk_outlines(body, "Général")
    except Exception as exc:
        logger.error(f"Erreur parsing OPML : {exc}")
        raise ValueError(f"Fichier OPML invalide ou corrompu : {exc}") from exc

    return feeds


def generate_opml_content(sources: List[Dict[str, Any]]) -> str:
    """
    Génère un export OPML 2.0 strictement valide via `xml.etree.ElementTree.Element`
    (échappement XML automatique de &, <, >, \", zéro crash ET.canonicalize).
    """
    now_str = datetime.now(timezone.utc).strftime("%a, %d %b %Y %H:%M:%S GMT")

    categorized: Dict[str, List[Dict[str, Any]]] = {}
    for s in sources:
        cat = (s.get("category") or "Général").strip() or "Général"
        categorized.setdefault(cat, []).append(s)

    opml = ET.Element("opml", {"version": "2.0"})
    head = ET.SubElement(opml, "head")
    ET.SubElement(head, "title").text = "OpenVeille V6 — Export des Abonnements OSINT"
    ET.SubElement(head, "dateCreated").text = now_str
    ET.SubElement(head, "docs").text = "http://opml.org/spec2.opml"

    body = ET.SubElement(opml, "body")
    for cat_name in sorted(categorized.keys()):
        cat_el = ET.SubElement(body, "outline", {"text": cat_name, "title": cat_name})
        for it in categorized[cat_name]:
            name = (it.get("name") or "Source").strip()
            xml_url = (it.get("feed_url") or "").strip()
            html_url = (it.get("site_url") or "").strip()
            if not xml_url:
                continue
            attrs = {
                "type": "rss",
                "text": name,
                "title": name,
                "xmlUrl": xml_url,
            }
            if html_url:
                attrs["htmlUrl"] = html_url
            ET.SubElement(cat_el, "outline", attrs)

    ET.indent(opml, space="  ")
    return ET.tostring(opml, encoding="unicode", xml_declaration=True)
