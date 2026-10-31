"""
Module d'ingénierie des flux RSS pour OpenVeille Desk.
Fournit :
1. Découverte automatique universelle de flux (RSS Auto-Discovery) inspirée de Miniflux & FreshRSS
2. Extraction de métadonnées et favicons haute fidélité
3. Parser et Générateur de listes OPML 2.0 (compatible Inoreader, Feedly)
4. Catalogue officiel des sources stratégiques de la Corne de l'Afrique & Mer Rouge
"""

import logging
import re
import urllib.parse
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Tuple

import feedparser
import httpx
from bs4 import BeautifulSoup

logger = logging.getLogger("openveille.feed_engine")

USER_AGENT = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/130.0.0.0 Safari/537.36 OpenVeille/1.2"

# Catalogue d'élite régional et géopolitique pré-qualifié
CURATED_SOURCES_CATALOG = [
    # --- PÔLE DJIBOUTI (Presse Nationale & Officielle) ---
    {
        "name": "La Nation Djibouti",
        "category": "Presse Nationale",
        "region": "Djibouti",
        "color": "#2563eb",
        "feed_url": "https://www.lanation.dj/feed/",
        "site_url": "https://www.lanation.dj",
        "description": "Quotidien national officiel de la République de Djibouti."
    },
    {
        "name": "Agence Djiboutienne d'Information (ADI)",
        "category": "Presse Nationale",
        "region": "Djibouti",
        "color": "#1d4ed8",
        "feed_url": "https://www.adi.dj/rss",
        "site_url": "https://www.adi.dj",
        "description": "Agence de presse gouvernementale officielle de la République de Djibouti (dépêches d'État, décrets, diplomatie)."
    },
    {
        "name": "RTD (Radio Télévision de Djibouti)",
        "category": "Presse Nationale",
        "region": "Djibouti",
        "color": "#3b82f6",
        "feed_url": "https://www.rtd.dj/feed/",
        "site_url": "https://www.rtd.dj",
        "description": "Média audiovisuel public national de la République de Djibouti."
    },
    # --- PÔLE SOMALIE & SOMALILAND ---
    {
        "name": "Garowe Online",
        "category": "Presse Régionale",
        "region": "Somalie",
        "color": "#10b981",
        "feed_url": "https://garoweonline.com/en/feed",
        "site_url": "https://garoweonline.com",
        "description": "Portail d'actualité somalienne et du Puntland, analyses politiques et sécuritaires."
    },
    {
        "name": "Somaliland Chronicle",
        "category": "Presse Régionale",
        "region": "Somaliland",
        "color": "#ec4899",
        "feed_url": "https://somalilandchronicle.com/feed/",
        "site_url": "https://somalilandchronicle.com",
        "description": "Journalisme d'investigation et actualités diplomatiques et portuaires du Somaliland (Berbera)."
    },
    {
        "name": "Borkena",
        "category": "Presse Régionale",
        "region": "Éthiopie",
        "color": "#d97706",
        "feed_url": "https://borkena.com/feed/",
        "site_url": "https://borkena.com",
        "description": "Actualités politiques et de sécurité sur l'Éthiopie et la diaspora."
    },
    # --- PÔLE ÉTHIOPIE ---
    {
        "name": "Addis Standard",
        "category": "Presse Régionale",
        "region": "Éthiopie",
        "color": "#f59e0b",
        "feed_url": "https://addisstandard.com/feed/",
        "site_url": "https://addisstandard.com",
        "description": "Média de référence indépendant couvrant la politique, les conflits et l'économie en Éthiopie."
    },
    {
        "name": "The Reporter Ethiopia (English)",
        "category": "Presse Régionale",
        "region": "Éthiopie",
        "color": "#f59e0b",
        "feed_url": "https://www.thereporterethiopia.com/feed/",
        "site_url": "https://www.thereporterethiopia.com/",
        "description": "Hebdomadaire indépendant éthiopien de premier plan en langue anglaise."
    },
    {
        "name": "The Reporter Ethiopia (Amharic)",
        "category": "Presse Régionale",
        "region": "Éthiopie",
        "color": "#f59e0b",
        "feed_url": "https://ethiopianreporter.com/feed/",
        "site_url": "https://ethiopianreporter.com/",
        "description": "Édition amharique du journal de référence The Reporter Ethiopia."
    },
    {
        "name": "Capital Ethiopia",
        "category": "Presse Régionale",
        "region": "Éthiopie",
        "color": "#d97706",
        "feed_url": "https://www.capitalethiopia.com/feed/",
        "site_url": "https://www.capitalethiopia.com/",
        "description": "Journal économique, financier et politique de référence à Addis-Abeba."
    },
    {
        "name": "Addis Fortune",
        "category": "Presse Régionale",
        "region": "Éthiopie",
        "color": "#b45309",
        "feed_url": "https://addisfortune.news/feed/",
        "site_url": "https://addisfortune.news/",
        "description": "Premier hebdomadaire économique et d'affaires en Éthiopie."
    },
    {
        "name": "Ethiopia Insight",
        "category": "Presse Régionale",
        "region": "Éthiopie",
        "color": "#78350f",
        "feed_url": "https://www.ethiopia-insight.com/feed/",
        "site_url": "https://www.ethiopia-insight.com/",
        "description": "Plateforme indépendante d'analyses approfondies sur la politique et les conflits éthiopiens."
    },
    # --- PÔLE YÉMEN & MER ROUGE ---
    {
        "name": "Saba Net Sanaa (FR)",
        "category": "Presse Régionale",
        "region": "Yémen",
        "color": "#ef4444",
        "feed_url": "https://www.saba.ye/fr/rss.xml",
        "site_url": "https://www.saba.ye/fr/",
        "description": "Agence de presse yéménite officielle (Sanaa) en langue française."
    },
    {
        "name": "Saba Net Sanaa (EN)",
        "category": "Presse Régionale",
        "region": "Yémen",
        "color": "#ef4444",
        "feed_url": "https://www.saba.ye/en/rss.xml",
        "site_url": "https://www.saba.ye/en/",
        "description": "Agence de presse yéménite officielle (Sanaa) en langue anglaise."
    },
    {
        "name": "South24 Center for News and Studies",
        "category": "Presse Régionale",
        "region": "Yémen",
        "color": "#dc2626",
        "feed_url": "https://south24.net/news/rss.php",
        "site_url": "https://south24.net/",
        "description": "Centre d'analyse stratégique et d'information indépendant basé à Aden (Sud-Yémen)."
    },
    {
        "name": "Sana'a Center for Strategic Studies",
        "category": "Presse Régionale",
        "region": "Yémen",
        "color": "#b91c1c",
        "feed_url": "https://sanaacenter.org/feed",
        "site_url": "https://sanaacenter.org/",
        "description": "Think tank international indépendant de premier rang sur le Yémen et la mer Rouge."
    },
    {
        "name": "Al-Masirah News",
        "category": "Presse Régionale",
        "region": "Yémen",
        "color": "#991b1b",
        "feed_url": "https://www.almasirah.net/rss/",
        "site_url": "https://www.almasirah.net/",
        "description": "Chaîne d'information du mouvement Ansar Allah (Houthis)."
    },
    {
        "name": "Al-Mashhad Al-Yemeni",
        "category": "Presse Régionale",
        "region": "Yémen",
        "color": "#ef4444",
        "feed_url": "https://almashhad-alyemeni.com/feed",
        "site_url": "https://almashhad-alyemeni.com/",
        "description": "Grand portail d'actualité continue sur les évolutions politiques et militaires au Yémen."
    },
    {
        "name": "Mareb Press",
        "category": "Presse Régionale",
        "region": "Yémen",
        "color": "#f87171",
        "feed_url": "https://marebpress.net/rss.php",
        "site_url": "https://marebpress.net/",
        "description": "Journal d'investigation et d'actualités sur le gouvernorat stratégique de Marib et le Yémen."
    },
    # --- PÔLE SOMALIE & CORNE ---
    {
        "name": "SONNA (English)",
        "category": "Presse Régionale",
        "region": "Somalie",
        "color": "#10b981",
        "feed_url": "https://sonna.so/en/feed/",
        "site_url": "https://sonna.so/en/",
        "description": "Agence nationale de presse somalienne officielle (Mogadiscio) en langue anglaise."
    },
    {
        "name": "SONNA (Somali)",
        "category": "Presse Régionale",
        "region": "Somalie",
        "color": "#10b981",
        "feed_url": "https://sonna.so/so/feed/",
        "site_url": "https://sonna.so/so/",
        "description": "Agence nationale de presse somalienne officielle en langue somalie."
    },
    {
        "name": "Garowe Online (Somali)",
        "category": "Presse Régionale",
        "region": "Somalie",
        "color": "#059669",
        "feed_url": "https://garoweonline.com/so/rss/feeds",
        "site_url": "https://garoweonline.com/so/",
        "description": "Édition en langue somalie du média d'actualité Garowe Online (Puntland)."
    },
    {
        "name": "Horseed Media",
        "category": "Presse Régionale",
        "region": "Somalie",
        "color": "#047857",
        "feed_url": "https://horseedmedia.net/feed/",
        "site_url": "https://horseedmedia.net/",
        "description": "Réseau d'information indépendant somalien (Puntland, Bosaso)."
    },
    {
        "name": "Dawan Africa",
        "category": "Presse Régionale",
        "region": "Somalie",
        "color": "#065f46",
        "feed_url": "https://dawan.africa/feed/",
        "site_url": "https://dawan.africa/",
        "description": "Média francophone d'information et d'analyses sur la Corne de l'Afrique et la Somalie."
    },
    {
        "name": "The Eastleigh Voice",
        "category": "Presse Régionale",
        "region": "Somalie",
        "color": "#10b981",
        "feed_url": "https://news.google.com/rss/search?q=site:eastleighvoice.co.ke+OR+\"Eastleigh+Voice\"&hl=en-KE&gl=KE&ceid=KE:en",
        "site_url": "https://eastleighvoice.co.ke/",
        "description": "Voix de la communauté somalienne d'Afrique de l'Est et du hub économique d'Eastleigh."
    },
    {
        "name": "Radio Dalsan",
        "category": "Presse Régionale",
        "region": "Somalie",
        "color": "#34d399",
        "feed_url": "https://www.radiodalsan.com/feed/",
        "site_url": "https://www.radiodalsan.com/",
        "description": "Radio d'information et dépêches en direct depuis Mogadiscio."
    },
    {
        "name": "The Somali Digest",
        "category": "Presse Régionale",
        "region": "Somalie",
        "color": "#059669",
        "feed_url": "https://thesomalidigest.com/feed/",
        "site_url": "https://thesomalidigest.com/",
        "description": "Analyses politiques, sécurité et géopolitique de la Somalie et de la région."
    },
    # --- PÔLE TERRORISME & SÉCURITÉ ---
    {
        "name": "FDD's Long War Journal",
        "category": "Sécurité Maritime",
        "region": "Global",
        "color": "#dc2626",
        "feed_url": "https://www.longwarjournal.org/feed",
        "site_url": "https://www.longwarjournal.org/",
        "description": "Suivi des mouvements djihadistes mondiaux, Al-Shabaab, Al-Qaïda dans la péninsule arabique (AQPA)."
    },
    {
        "name": "The Soufan Center (IntelBrief)",
        "category": "Sécurité Maritime",
        "region": "Global",
        "color": "#b91c1c",
        "feed_url": "https://thesoufancenter.org/feed/",
        "site_url": "https://thesoufancenter.org/",
        "description": "Briefings quotidiens de renseignement et d'analyse géopolitique et antiterroriste."
    },
    {
        "name": "Militant Wire",
        "category": "Sécurité Maritime",
        "region": "Global",
        "color": "#991b1b",
        "feed_url": "https://www.militantwire.com/feed",
        "site_url": "https://www.militantwire.com/",
        "description": "Analyses OSINT et suivi des groupes armés, milices et organisations non-étatiques."
    },
    {
        "name": "CTC Sentinel (West Point)",
        "category": "Sécurité Maritime",
        "region": "Global",
        "color": "#7f1d1d",
        "feed_url": "https://ctc.westpoint.edu/feed/",
        "site_url": "https://ctc.westpoint.edu/",
        "description": "Publication mensuelle de référence du Combating Terrorism Center de West Point."
    },
    {
        "name": "Centre d'Analyse du Terrorisme (CAT)",
        "category": "Sécurité Maritime",
        "region": "Global",
        "color": "#dc2626",
        "feed_url": "https://cat-int.org/feed/",
        "site_url": "https://cat-int.org/",
        "description": "Think tank indépendant français d'analyse et de recherche sur la menace terroriste."
    },
    {
        "name": "Counter Extremism Project (CEP)",
        "category": "Sécurité Maritime",
        "region": "Global",
        "color": "#b91c1c",
        "feed_url": "https://www.counterextremism.com/rss.xml",
        "site_url": "https://www.counterextremism.com/",
        "description": "Organisation politique internationale de lutte contre les réseaux extrémistes."
    },
    {
        "name": "International Centre for Counter-Terrorism (ICCT)",
        "category": "Sécurité Maritime",
        "region": "Global",
        "color": "#991b1b",
        "feed_url": "https://icct.nl/feed/",
        "site_url": "https://icct.nl/",
        "description": "Centre d'expertise international basé à La Haye sur la lutte antiterroriste."
    },
    {
        "name": "European Eye on Radicalization",
        "category": "Sécurité Maritime",
        "region": "Global",
        "color": "#ef4444",
        "feed_url": "https://eeradicalization.com/feed/",
        "site_url": "https://eeradicalization.com/",
        "description": "Analyses européennes indépendantes sur les dynamiques de radicalisation et de sécurité."
    },
    # --- PÔLE ÉRYTHRÉE (Presse Officielle & Indépendante) ---
    {
        "name": "Shabait (Eritrea Ministry of Information)",
        "category": "Presse Régionale",
        "region": "Érythrée",
        "color": "#06b6d4",
        "feed_url": "https://shabait.com/feed/",
        "site_url": "https://shabait.com/",
        "description": "Portail officiel du Ministère de l'Information de l'État d'Érythrée (Asmara)."
    },
    {
        "name": "Awate (Eritrean News & Analysis)",
        "category": "Presse Régionale",
        "region": "Érythrée",
        "color": "#0891b2",
        "feed_url": "https://awate.com/feed/",
        "site_url": "https://awate.com/",
        "description": "Média indépendant d'analyse politique et diplomatique sur l'Érythrée et la mer Rouge."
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
        "description": "Principal canal Telegram d'information rapide en Éthiopie (Addis-Abeba)."
    },
    {
        "name": "Telegram OSINT — AnsarAllah Media Center (Yémen)",
        "category": "Sécurité Maritime",
        "region": "Yémen",
        "color": "#dc2626",
        "source_type": "osint_terrain",
        "feed_url": "https://t.me/s/AnsarAllahMC",
        "site_url": "https://t.me/s/AnsarAllahMC",
        "description": "Canal Telegram de déclarations et opérations en Mer Rouge / Yémen."
    },
    {
        "name": "Telegram OSINT — Militant Wire",
        "category": "Sécurité & Menaces",
        "region": "Global",
        "color": "#dc2626",
        "source_type": "osint_terrain",
        "feed_url": "https://t.me/s/MilitantWire",
        "site_url": "https://t.me/s/MilitantWire",
        "description": "Canal Telegram OSINT de suivi des groupes armés et menaces asymétriques."
    },
    {
        "name": "Telegram OSINT — Garowe Online Live",
        "category": "Presse Régionale",
        "region": "Somalie",
        "color": "#10b981",
        "source_type": "osint_terrain",
        "feed_url": "https://t.me/s/garoweonline",
        "site_url": "https://t.me/s/garoweonline",
        "description": "Flux Telegram direct d'alertes sécuritaires et politiques Somalie / Puntland."
    },
    {
        "name": "Telegram OSINT — Middle East & Red Sea Spectator",
        "category": "Sécurité Maritime",
        "region": "Yémen",
        "color": "#ef4444",
        "source_type": "osint_terrain",
        "feed_url": "https://t.me/s/Middle_East_Spectator",
        "site_url": "https://t.me/s/Middle_East_Spectator",
        "description": "Suivi OSINT temps réel des opérations en Mer Rouge, Yémen et Moyen-Orient."
    }
]


def extract_favicon_url(soup: BeautifulSoup, base_url: str) -> str:
    """Extrait l'URL du favicon depuis le HTML ou utilise le service haute résolution Google S2."""
    domain = urllib.parse.urlparse(base_url).netloc
    default_favicon = f"https://www.google.com/s2/favicons?domain={domain}&sz=64"
    if not soup:
        return default_favicon

    icon_link = soup.find("link", rel=lambda x: x and any(r in x.lower() for r in ["icon", "shortcut icon", "apple-touch-icon"]))
    if icon_link and icon_link.get("href"):
        href = icon_link.get("href").strip()
        return urllib.parse.urljoin(base_url, href)

    return default_favicon


async def discover_feeds(raw_url: str) -> Dict[str, Any]:
    """
    Découvre automatiquement les flux RSS/Atom à partir de n'importe quelle adresse web.
    Inspiré de Miniflux POST /v1/discover :
    1. Teste si l'URL est directement un flux
    2. Sinon parse le HTML pour trouver les balises <link rel="alternate">
    3. Si absentes, teste les chemins heuristiques (/feed, /rss, /rss.xml, /atom.xml)
    4. Récupère un échantillon des 5 derniers articles pour prévisualisation immédiate
    """
    target_url = raw_url.strip()
    if not target_url.startswith(("http://", "https://")):
        target_url = "https://" + target_url

    headers = {
        "User-Agent": USER_AGENT,
        "Accept": "text/html,application/xhtml+xml,application/xml,application/rss+xml,application/atom+xml;q=0.9,*/*;q=0.8",
        "Accept-Language": "fr-FR,fr;q=0.9,en-US;q=0.8,en;q=0.7",
    }

    try:
        async with httpx.AsyncClient(headers=headers, timeout=12.0, follow_redirects=True, verify=False) as client:
            resp = await client.get(target_url)
            final_url = str(resp.url)
            content_type = resp.headers.get("content-type", "").lower()
            body_text = resp.text

            # CAS 1 : L'URL pointait déjà directement vers un flux XML/RSS
            is_direct_feed = any(t in content_type for t in ["rss", "atom", "xml"]) or body_text.strip().startswith(("<?xml", "<rss", "<feed"))
            if is_direct_feed:
                parsed = feedparser.parse(body_text)
                if parsed.entries or parsed.feed.get("title"):
                    feed_title = parsed.feed.get("title", urllib.parse.urlparse(final_url).netloc)
                    feed_desc = parsed.feed.get("description", "")
                    site_link = parsed.feed.get("link", final_url)
                    sample = _extract_sample_articles(parsed, limit=5)
                    domain = urllib.parse.urlparse(site_link).netloc
                    return {
                        "success": True,
                        "site_url": site_link,
                        "site_title": feed_title,
                        "favicon_url": f"https://www.google.com/s2/favicons?domain={domain}&sz=64",
                        "discovered_feeds": [
                            {
                                "name": feed_title,
                                "feed_url": final_url,
                                "type": "rss",
                                "description": feed_desc,
                                "entries_count": len(parsed.entries),
                                "sample_articles": sample
                            }
                        ]
                    }

            # CAS 2 : C'est une page HTML -> Découverte via balises <link rel="alternate">
            soup = BeautifulSoup(body_text, "html.parser")
            site_title = ""
            if soup.title and soup.title.string:
                site_title = soup.title.string.strip()
            if not site_title:
                og_name = soup.find("meta", property="og:site_name")
                if og_name and og_name.get("content"):
                    site_title = og_name.get("content").strip()
            if not site_title:
                site_title = urllib.parse.urlparse(final_url).netloc

            favicon_url = extract_favicon_url(soup, final_url)

            # Recherche des liens de flux dans le DOM
            candidate_links: List[Tuple[str, str, str]] = []
            for link_tag in soup.find_all("link", rel=lambda r: r and "alternate" in r.lower()):
                mime = link_tag.get("type", "").lower()
                href = link_tag.get("href", "").strip()
                title = link_tag.get("title", "").strip() or site_title
                if any(m in mime for m in ["rss", "atom", "xml", "json"]):
                    full_href = urllib.parse.urljoin(final_url, href)
                    candidate_links.append((title, full_href, mime))

            # CAS 3 : Fallback heuristique si aucune balise <link> n'est déclarée
            if not candidate_links:
                heuristic_paths = ["/feed", "/feed/", "/rss", "/rss.xml", "/atom.xml", "/?feed=rss2"]
                base_root = f"{urllib.parse.urlparse(final_url).scheme}://{urllib.parse.urlparse(final_url).netloc}"
                for path in heuristic_paths:
                    test_feed_url = urllib.parse.urljoin(base_root, path)
                    try:
                        probe_resp = await client.get(test_feed_url)
                        if probe_resp.status_code == 200:
                            probe_parsed = feedparser.parse(probe_resp.text)
                            if probe_parsed.entries or probe_parsed.feed.get("title"):
                                title = probe_parsed.feed.get("title", site_title)
                                candidate_links.append((title, test_feed_url, "rss"))
                                break
                    except Exception:
                        continue

            # Validation de chaque flux trouvé et extraction des échantillons
            discovered_feeds = []
            seen_feed_urls = set()

            for title, f_url, mime in candidate_links:
                if f_url in seen_feed_urls:
                    continue
                seen_feed_urls.add(f_url)

                try:
                    f_resp = await client.get(f_url)
                    if f_resp.status_code == 200:
                        parsed = feedparser.parse(f_resp.text)
                        if parsed.entries or parsed.feed.get("title"):
                            actual_title = parsed.feed.get("title") or title or site_title
                            sample = _extract_sample_articles(parsed, limit=5)
                            discovered_feeds.append({
                                "name": actual_title,
                                "feed_url": f_url,
                                "type": "atom" if "atom" in mime else "rss",
                                "description": parsed.feed.get("description", ""),
                                "entries_count": len(parsed.entries),
                                "sample_articles": sample
                            })
                except Exception as e:
                    logger.debug(f"Erreur validation flux {f_url} : {e}")

            if discovered_feeds:
                return {
                    "success": True,
                    "site_url": final_url,
                    "site_title": site_title,
                    "favicon_url": favicon_url,
                    "discovered_feeds": discovered_feeds
                }
            else:
                return {
                    "success": False,
                    "site_url": final_url,
                    "site_title": site_title,
                    "message": "Aucun flux RSS ou Atom détecté sur cette adresse web."
                }

    except Exception as e:
        logger.error(f"Échec auto-discovery sur {target_url} : {e}")
        return {
            "success": False,
            "site_url": target_url,
            "message": f"Impossible d'interroger le site web : {str(e)}"
        }


def _extract_sample_articles(parsed_feed: Any, limit: int = 5) -> List[Dict[str, str]]:
    """Extrait les derniers articles pour alimenter la vue de prévisualisation instantanée."""
    samples = []
    for entry in parsed_feed.entries[:limit]:
        title = entry.get("title", "Sans titre")
        link = entry.get("link", "")
        published = entry.get("published", "")
        summary = entry.get("summary", "")
        if summary:
            # Nettoyer un peu le HTML sommaire
            summary = re.sub(r"<[^>]+>", "", summary).strip()[:180]
        samples.append({
            "title": title,
            "link": link,
            "published": published,
            "summary": summary
        })
    return samples


def parse_opml_content(xml_text: str) -> List[Dict[str, Any]]:
    """
    Parse un fichier OPML 2.0 (exporté d'Inoreader ou Feedly).
    Extrait tous les flux <outline type="rss" xmlUrl="..."> en conservant les dossiers/catégories.
    """
    feeds = []
    try:
        root = ET.fromstring(xml_text)
        body = root.find("body")
        if body is None:
            body = root

        def walk_outlines(parent_element, current_category: str):
            for outline in parent_element.findall("outline"):
                xml_url = outline.get("xmlUrl") or outline.get("xmlurl")
                text = outline.get("text") or outline.get("title") or "Source inconnue"
                html_url = outline.get("htmlUrl") or outline.get("htmlurl")

                if xml_url:
                    feeds.append({
                        "name": text,
                        "feed_url": xml_url.strip(),
                        "site_url": html_url.strip() if html_url else None,
                        "category": current_category
                    })
                else:
                    # C'est un dossier / une catégorie parente
                    cat_name = text or current_category
                    walk_outlines(outline, cat_name)

        walk_outlines(body, "Général")
    except Exception as e:
        logger.error(f"Erreur lors du parsing OPML : {e}")
        raise ValueError(f"Fichier OPML invalide ou corrompu : {str(e)}")

    return feeds


def generate_opml_content(sources: List[Dict[str, Any]]) -> str:
    """Génère un export standard OPML 2.0 à partir des sources configurées dans OpenVeille."""
    now_str = datetime.now(timezone.utc).strftime("%a, %d %b %Y %H:%M:%S GMT")
    
    # Regrouper par catégorie
    categorized: Dict[str, List[Dict[str, Any]]] = {}
    for s in sources:
        cat = s.get("category") or "Général"
        categorized.setdefault(cat, []).append(s)

    lines = [
        '<?xml version="1.0" encoding="UTF-8"?>',
        '<opml version="2.0">',
        '  <head>',
        '    <title>OpenVeille — Export des Abonnements et Flux de Renseignement</title>',
        f'    <dateCreated>{now_str}</dateCreated>',
        '    <docs>http://opml.org/spec2.opml</docs>',
        '  </head>',
        '  <body>'
    ]

    for cat_name, items in categorized.items():
        lines.append(f'    <outline text="{ET.canonicalize(cat_name) if hasattr(ET, "canonicalize") else cat_name}" title="{cat_name}">')
        for it in items:
            title = it.get("name", "Source").replace('"', '&quot;')
            xml_url = (it.get("feed_url") or "").replace('"', '&quot;')
            html_url = (it.get("site_url") or "").replace('"', '&quot;')
            lines.append(f'      <outline type="rss" text="{title}" title="{title}" xmlUrl="{xml_url}" htmlUrl="{html_url}"/>')
        lines.append('    </outline>')

    lines.append('  </body>')
    lines.append('</opml>')
    return "\n".join(lines)
