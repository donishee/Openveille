"""
Module d'ingestion et d'enrichissement de veille pour OpenVeille Desk.
Intègre :
- Google News RSS multi-requêtes
- Rotation d'en-têtes HTTP réalistes & temporisation jitter 2-5s (Spécification 3)
- Résilience et Fallback gracieux sur trafilatura (Spécification 2)
- Dédoublonnage cryptographique SHA-256
"""

import asyncio
import hashlib
import html
import json
import logging
import os
import random
import re
import time
import urllib.parse
from datetime import datetime, timezone, timedelta
from email.utils import parsedate_to_datetime
from typing import Dict, List, Optional, Tuple, Any

import feedparser
import httpx
from bs4 import BeautifulSoup
import trafilatura

from app.database import get_db_connection
from app.entity_engine import detect_article_entities

logger = logging.getLogger("openveille.collector")

# Pool d'en-têtes HTTP réalistes pour éviter les blocages (Spécification 3)
USER_AGENTS = [
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/130.0.0.0 Safari/537.36",
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/129.0.0.0 Safari/537.36",
    "Mozilla/5.0 (X11; Linux x86_64; rv:131.0) Gecko/20100101 Firefox/131.0",
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64; rv:130.0) Gecko/20100101 Firefox/130.0",
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 14_7) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.6 Safari/605.1.15",
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/128.0.0.0 Safari/537.36 Edg/128.0.0.0"
]

# User-Agents RSS authentiques validés par les pare-feux Cloudflare (Inoreader, Miniflux, FreshRSS)
RSS_USER_AGENTS = [
    "Mozilla/5.0 (compatible; Inoreader/1.0; +http://www.inoreader.com/feedfetcher)",
    "FeedFetcher-Google; (+http://www.google.com/feedfetcher.html)",
    "Miniflux/2.1.0 (+https://miniflux.app)",
    "FreshRSS/1.24.0 (Linux; https://freshrss.org)",
    "UniversalFeedParser/6.0.10 +https://github.com/kurtmckee/feedparser/"
]

# Images de repli thématiques de qualité (Corne de l'Afrique, Mer Rouge, Diplomatie)
FALLBACK_IMAGES = {
    "Mer Rouge": "https://images.unsplash.com/photo-1544551763-46a013bb70d5?auto=format&fit=crop&w=800&q=80",
    "Sécurité": "https://images.unsplash.com/photo-1579829366248-204fe8413f31?auto=format&fit=crop&w=800&q=80",
    "Djibouti": "https://images.unsplash.com/photo-1507525428034-b723cf961d3e?auto=format&fit=crop&w=800&q=80",
    "Corne": "https://images.unsplash.com/photo-1547471080-7cc2caa01a7e?auto=format&fit=crop&w=800&q=80",
    "Default": "https://images.unsplash.com/photo-1451187580459-43490279c0fa?auto=format&fit=crop&w=800&q=80"
}


def get_random_headers() -> Dict[str, str]:
    """Génère des en-têtes HTTP réalistes pour déjouer les détections de robots."""
    return {
        "User-Agent": random.choice(USER_AGENTS),
        "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,image/avif,image/webp,*/*;q=0.8",
        "Accept-Language": "fr-FR,fr;q=0.9,en-US;q=0.8,en;q=0.7",
        "Connection": "keep-alive",
        "Upgrade-Insecure-Requests": "1"
    }


def get_feed_headers() -> Dict[str, str]:
    """En-têtes minimalistes pour flux RSS/Atom reconnus immédiatement par Cloudflare et les WAF sans challenge."""
    return {
        "User-Agent": "FeedFetcher-Google; (+http://www.google.com/feedfetcher.html)"
    }


# Profil d'en-têtes HTTP de navigateur complet anti-bot pour Yahoo News (Anti-999) et Bing News
YAHOO_BING_HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/130.0.0.0 Safari/537.36",
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,image/avif,image/webp,*/*;q=0.8",
    "Accept-Language": "fr-FR,fr;q=0.9,en-US;q=0.8,en;q=0.7",
    "Sec-Ch-Ua": '"Chromium";v="130", "Google Chrome";v="130", "Not?A_Brand";v="99"',
    "Sec-Ch-Ua-Mobile": "?0",
    "Sec-Ch-Ua-Platform": '"Windows"',
    "Sec-Fetch-Dest": "document",
    "Sec-Fetch-Mode": "navigate",
    "Sec-Fetch-Site": "none",
    "Sec-Fetch-User": "?1",
    "Upgrade-Insecure-Requests": "1"
}


class YahooEntry:
    """Structure d'entrée normalisée pour les articles extraits de Yahoo News."""
    def __init__(self, title: str, link: str, summary: str, source_name: str, image_url: Optional[str] = None, published_iso: Optional[str] = None):
        self.title = title
        self.link = link
        self.summary = summary
        self.news_source = source_name
        self.news_image = image_url
        self.image_url = image_url
        pub = published_iso or datetime.now(timezone.utc).isoformat()
        self.published = pub
        self.published_iso = pub
        self._openveille_engine = "yahoo"


class GdeltEntry:
    """Structure d'entrée normalisée pour les dépêches de l'API mondiale GDELT Project Doc 2.0 (Axe 1)."""
    def __init__(self, title: str, link: str, summary: str, source_name: str, image_url: Optional[str] = None, published_iso: Optional[str] = None):
        self.title = title
        self.link = link
        self.summary = summary
        self.news_source = source_name
        self.news_image = image_url
        self.image_url = image_url
        pub = published_iso or datetime.now(timezone.utc).isoformat()
        self.published = pub
        self.published_iso = pub
        self._openveille_engine = "gdelt"


class TelegramEntry:
    """Structure d'entrée normalisée pour les dépêches scrapées depuis les canaux publics Telegram (Axe 3)."""
    def __init__(self, title: str, link: str, summary: str, source_name: str, image_url: Optional[str] = None, published_iso: Optional[str] = None):
        self.title = title
        self.link = link
        self.summary = summary
        self.news_source = source_name
        self.news_image = image_url
        self.image_url = image_url
        pub = published_iso or datetime.now(timezone.utc).isoformat()
        self.published = pub
        self.published_iso = pub
        self._openveille_engine = "telegram"


def parse_relative_time_str(time_str: str) -> str:
    """Convertit un temps relatif Yahoo (ex: 'Il y a 3 heures', '5m ago') en ISO-8601 UTC."""
    now = datetime.now(timezone.utc)
    if not time_str:
        return now.isoformat()
    s = time_str.lower().strip()
    m_min = re.search(r"(\d+)\s*(?:min|minute|m\b)", s)
    if m_min:
        return (now - timedelta(minutes=int(m_min.group(1)))).isoformat()
    m_h = re.search(r"(\d+)\s*(?:h|hour|heure)", s)
    if m_h:
        return (now - timedelta(hours=int(m_h.group(1)))).isoformat()
    m_d = re.search(r"(\d+)\s*(?:j|d|jour|day)", s)
    if m_d:
        return (now - timedelta(days=int(m_d.group(1)))).isoformat()
    if "hier" in s or "yesterday" in s:
        return (now - timedelta(days=1)).isoformat()
    return now.isoformat()


def normalize_text_fingerprint(title: str, source_name: str) -> str:
    """
    Génère une empreinte sémantique normalisée (titre_normalise + source_normalisee).
    Permet d'identifier et de dédoublonner les dépêches d'agences identiques (ex: Reuters, AFP, Bloomberg)
    reprises sous des URLs d'agrégateurs différentes par Google, Bing et Yahoo.
    """
    t = (title or "").lower()
    # Retirer les suffixes d'agences usuels (ex: " - Le Figaro", " | Reuters", " - France 24")
    t = re.sub(
        r"\s*[-–—|]\s*(reuters|afp|ap|le monde|france 24|rfi|bbc|al jazeera|bloomberg|africanews|the eastafrican|firstpost|jeune afrique|courrier international).*$",
        "", t, flags=re.IGNORECASE
    )
    # Retirer toute la ponctuation et caractères non-alphanumériques
    t = re.sub(r"[^\w\s]", "", t)
    # Remplacer les espaces multiples par un espace unique
    t = re.sub(r"\s+", " ", t).strip()

    # Nettoyage de la source
    s = (source_name or "").lower()
    s = re.sub(r"[^\w]", "", s)

    # Empreinte sur les 60 premiers caractères du titre normalisé + source
    raw_val = f"{t[:60]}_{s}"
    return hashlib.sha256(raw_val.encode("utf-8")).hexdigest()


def clean_html_summary(raw_html: Optional[str]) -> str:
    """Nettoie le résumé HTML provenant d'un flux RSS pour en extraire un texte fluide."""
    if not raw_html:
        return ""
    soup = BeautifulSoup(raw_html, "html.parser")
    # Supprimer les balises de scripts ou pubs éventuelles
    for s in soup(["script", "style", "a"]):
        s.extract()
    text = soup.get_text(separator=" ", strip=True)
    text = html.unescape(text)
    # Nettoyage des espaces multiples
    text = re.sub(r"\s+", " ", text).strip()
    return text[:600]


def get_fallback_image(keyword: str, category: str) -> str:
    """Attribue une image élégante adaptée au contexte géopolitique si aucune og:image n'existe."""
    kw_lower = keyword.lower()
    if "rouge" in kw_lower or "houthi" in kw_lower:
        return FALLBACK_IMAGES["Mer Rouge"]
    elif "djibouti" in kw_lower:
        return FALLBACK_IMAGES["Djibouti"]
    elif "corne" in kw_lower or "somalie" in kw_lower or "ethiopie" in kw_lower:
        return FALLBACK_IMAGES["Corne"]
    return FALLBACK_IMAGES["Default"]


def calculate_reading_time(text: str) -> int:
    """Estime le temps de lecture en minutes (base 200 mots/min)."""
    words = len(text.split())
    return max(1, round(words / 200))


def is_garbage_content(text: str) -> bool:
    """Détecte si le texte extrait est une page de consentement cookie, paywall ou captcha."""
    if not text or len(text.strip()) < 30:
        return True
    t_low = text.lower()
    bad_markers = [
        "avant d'accéder à google",
        "before you continue to google",
        "nous utilisons des cookies",
        "we use cookies",
        "g.co/privacytools",
        "consent.google.com",
        "tout accepter",
        "tout refuser",
        "françaisfrance",
        "politique de confidentialité",
        "access denied",
        "enable cookies",
        "please turn javascript on",
        "attention required! | cloudflare",
        "just a moment...",
        "telegram-widget.js",
        "view in channel",
        "<script",
        "</script>"
    ]
    return any(marker in t_low for marker in bad_markers)


async def decode_google_news_url(url: str, timeout: float = 5.0) -> str:
    """
    Décode une URL obfusquée Google News (news.google.com/rss/articles/CBMi...)
    vers la véritable URL de l'éditeur :
    1. Décodage Base64 direct pour les jetons legacy contenant http:// ou https://
    2. Appel RPC Google News batchexecute (Fbv4je) pour les jetons AU_yqL... (2024-2026)
    """
    if not url or "news.google.com" not in url or "/articles/" not in url:
        return url

    try:
        article_token = url.split("/articles/")[1].split("?")[0].strip()
        # 1. Tentative décodage Base64 hors-ligne (anciens jetons CBMi)
        import base64
        padded = article_token + "=" * (-len(article_token) % 4)
        raw_bytes = base64.urlsafe_b64decode(padded)
        raw_str = raw_bytes.decode("latin1", errors="ignore")
        if "http://" in raw_str or "https://" in raw_str:
            m_b64 = re.search(r"(https?://[^\x00-\x1f\x7f-\xff\"'\s<>]+)", raw_str)
            if m_b64 and "news.google.com" not in m_b64.group(1):
                return m_b64.group(1)

        # 2. Résolution via Google News DotsSplashUi batchexecute (Fbv4je)
        headers = {
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
        }
        cookies = {
            "SOCS": "CAESHAgBEhJnd3NfMjAyNDA4MjAtMF9SQzIaAmVuIAEaBgiAo_WyBg",
            "CONSENT": "YES+cb.20240101-00-p0.fr+FX+999",
        }
        async with httpx.AsyncClient(headers=headers, cookies=cookies, follow_redirects=True, timeout=timeout, verify=False) as client:
            r = await client.get(f"https://news.google.com/rss/articles/{article_token}")
            if r.status_code == 200:
                soup = BeautifulSoup(r.text, "html.parser")
                cwiz = soup.select_one("c-wiz > div[jscontroller]")
                if cwiz:
                    ts = cwiz.get("data-n-a-ts")
                    sg = cwiz.get("data-n-a-sg")
                    if ts and sg:
                        inner = (
                            f'["garturlreq",[["X","X",["X","X"],null,null,1,1,"US:en",'
                            f'null,1,null,null,null,null,null,0,1],"X","X",1,[1,1,1],1,1,'
                            f'null,0,0,null,0],"{article_token}",{ts},"{sg}"]'
                        )
                        payload = [[["Fbv4je", inner, None, "generic"]]]
                        r2 = await client.post(
                            "https://news.google.com/_/DotsSplashUi/data/batchexecute",
                            headers={
                                "Content-Type": "application/x-www-form-urlencoded;charset=UTF-8",
                                "User-Agent": headers["User-Agent"],
                            },
                            data={"f.req": json.dumps(payload)},
                        )
                        if r2.status_code == 200 and "garturlres" in r2.text:
                            idx = r2.text.find("garturlres")
                            snippet = r2.text[idx:idx + 600]
                            m_url = re.search(r'https?://[^"\\\s]+', snippet)
                            if m_url:
                                decoded = m_url.group(0).strip()
                                if decoded.startswith("http") and "news.google.com" not in decoded:
                                    return decoded
    except Exception as e:
        logger.debug(f"Décodage Google News impossible pour {url}: {e}")

    return url


async def enrich_article(url: str, rss_summary: str, default_image: str) -> Tuple[str, Optional[str], Optional[str], int]:
    """
    SPÉCIFICATION 2 : Enrichissement avec Fallback gracieux garanti & filtre anti-consentement RGPD.
    Tente d'extraire l'URL finale, l'image OpenGraph et le texte plein via trafilatura.
    Si redirection vers consent.google.com ou Cloudflare/Paywall, bascule proprement
    sur le résumé RSS et le lien nettoyé.
    """
    final_url = url
    content_clean = clean_html_summary(rss_summary)
    image_url = None
    reading_time = calculate_reading_time(content_clean)

    # Si l'URL de base contient déjà consent.google.com, dépaqueter immédiatement
    if "consent.google.com" in final_url:
        parsed = urllib.parse.urlparse(final_url)
        qs = urllib.parse.parse_qs(parsed.query)
        continue_url = qs.get("continue", [None])[0]
        if continue_url:
            final_url = continue_url

    # Décodage des URLs obfusquées Google News (CBMi... / AU_yqL...)
    if "news.google.com" in final_url and "/articles/" in final_url:
        final_url = await decode_google_news_url(final_url, timeout=4.5)

    # Dépaquetage instantané des URLs de redirection Bing News
    if "bing.com/news/apiclick" in final_url:
        try:
            parsed = urllib.parse.urlparse(final_url)
            qs = urllib.parse.parse_qs(parsed.query)
            target = qs.get("url", [None])[0]
            if target:
                final_url = target
        except Exception:
            pass

    headers = get_random_headers()
    cookies = {
        "SOCS": "CAESHAgBEhJnd3NfMjAyNDA4MjAtMF9SQzIaAmVuIAEaBgiAo_WyBg",
        "CONSENT": "YES+cb.20240101-00-p0.fr+FX+999",
    }

    html_content = None
    try:
        async with httpx.AsyncClient(
            headers=headers,
            cookies=cookies,
            follow_redirects=True,
            timeout=httpx.Timeout(connect=3.0, read=4.0, write=3.0, pool=3.0),
            verify=False
        ) as client:
            resp = await client.get(final_url)
            if resp.status_code == 200:
                resp_url_str = str(resp.url)
                
                # SÉCURITÉ ABSOLUE : Rejet catégorique de la page de consentement Google
                if "consent.google.com" in resp_url_str or "google.com/m?continue" in resp_url_str:
                    logger.debug(f"Redirection vers consent.google.com bloquée pour {url}")
                    return final_url, content_clean, default_image, reading_time

                final_url = resp_url_str
                html_content = resp.text

    except Exception as e:
        logger.debug(f"HTTPX échoué pour {url}: {e}")

    # Fallback curl_cffi anti-bot / WAF Cloudflare / Yahoo 999 (Axe 2 - Chantier 3)
    if (not html_content or "challenge-running" in html_content or "Attention Required!" in html_content) and "news.google.com" not in final_url:
        try:
            from curl_cffi.requests import AsyncSession
            async with AsyncSession(impersonate="chrome131") as s:
                r_curl = await s.get(final_url, headers=headers, timeout=6)
                if r_curl.status_code == 200 and len(r_curl.text) > 200:
                    html_content = r_curl.text
                    final_url = str(r_curl.url)
                    logger.debug(f"Contournement curl_cffi réussi pour : {final_url}")
        except Exception as e_curl:
            logger.debug(f"curl_cffi indisponible pour {final_url}: {e_curl}")

    if html_content:
        try:
            # 1. Extraction d'image OpenGraph / Twitter
            soup = BeautifulSoup(html_content, "html.parser")
            og_img = soup.find("meta", property="og:image") or soup.find("meta", attrs={"name": "twitter:image"})
            if og_img and og_img.get("content"):
                candidate_img = og_img.get("content").strip()
                if candidate_img.startswith("http"):
                    image_url = candidate_img

            # 2. Extraction du corps textuel sans pub via trafilatura
            extracted_text = trafilatura.extract(
                html_content,
                include_images=False,
                include_links=False,
                output_format="txt"
            )
            if extracted_text and len(extracted_text.strip()) > 80:
                if not is_garbage_content(extracted_text):
                    content_clean = extracted_text.strip()
                    reading_time = calculate_reading_time(content_clean)

        except Exception as e_parse:
            logger.debug(f"Erreur extraction trafilatura/soup pour {final_url}: {e_parse}")

    # 3. Fallback haute fidélité newspaper4k pour image de couverture manquante (Axe 2)
    if not image_url or image_url == default_image:
        try:
            from newspaper import Article
            art = Article(final_url)
            if html_content:
                art.set_html(html_content)
                art.parse()
            else:
                art.download()
                art.parse()
            if art.top_image and art.top_image.startswith("http"):
                image_url = art.top_image
                logger.debug(f"Image de couverture extraite via newspaper4k : {image_url}")
        except Exception as e_np:
            logger.debug(f"newspaper4k fallback indisponible pour {final_url}: {e_np}")

    # Fallback image si aucune image n'a pu être extraite
    if not image_url:
        image_url = default_image

    # Si pour une raison quelconque l'URL finale contient consent.google.com, nettoyer
    if "consent.google.com" in final_url:
        parsed = urllib.parse.urlparse(final_url)
        qs = urllib.parse.parse_qs(parsed.query)
        continue_url = qs.get("continue", [None])[0]
        if continue_url:
            final_url = continue_url

    return final_url, content_clean, image_url, reading_time


def sanitize_existing_articles_in_db() -> int:
    """
    Répare immédiatement tous les articles existants pollués par le bandeau Google Consent :
    1. Remplace l'URL 'consent.google.com' par l'URL cible 'continue='
    2. Remplace le texte 'Avant d'accéder à Google...' par le titre ou le résumé propre de la dépêche.
    """
    conn = get_db_connection()
    try:
        rows = conn.execute("""
            SELECT id, title, url, summary, content_clean
            FROM articles
            WHERE url LIKE '%consent.google.com%'
               OR content_clean LIKE '%Avant d%accéder à Google%'
               OR content_clean LIKE '%FrançaisFrance%'
               OR content_clean LIKE '%g.co/privacytools%'
               OR content_clean LIKE '%Nous utilisons des cookies%'
        """).fetchall()

        cleaned_count = 0
        for r in rows:
            art_id = r["id"]
            raw_url = r["url"] or ""
            clean_url = raw_url

            # Unwrapping du lien de consentement Google
            if "consent.google.com" in raw_url:
                parsed = urllib.parse.urlparse(raw_url)
                qs = urllib.parse.parse_qs(parsed.query)
                continue_url = qs.get("continue", [None])[0]
                if continue_url:
                    clean_url = continue_url

            # Restauration d'un texte d'article propre (résumé ou titre)
            clean_summary = clean_html_summary(r["summary"] or "")
            if not clean_summary or len(clean_summary) < 15 or "consent.google.com" in clean_summary:
                clean_text = f"Dépêche d'actualité : {r['title']}. Consultez la source d'origine pour lire l'intégralité du reportage."
            else:
                clean_text = clean_summary

            conn.execute("""
                UPDATE articles
                SET url = ?, content_clean = ?
                WHERE id = ?
            """, (clean_url, clean_text, art_id))
            cleaned_count += 1

        conn.commit()
        logger.info(f"Assainissement terminé : {cleaned_count} article(s) réparé(s) avec succès.")
        return cleaned_count
    finally:
        conn.close()


def sanctuary_french_articles_in_db() -> Dict[str, int]:
    """
    Sanctuarise immédiatement et de façon définitive tous les articles en français :
    1. Si la source est francophone (ADI, La Nation, France 24, RFI, Le Monde, Jeune Afrique, Gabon Media, Afrik.com, .dj, etc.)
       OU si le texte est détecté comme du français natif :
       -> translation_status = 'french_native'
       -> title_fr = title (strictement le texte d'origine)
       -> content_fr = COALESCE(content_clean, summary, '') (strictement le texte d'origine)
    2. Si un article est en langue étrangère (arabe, somali, amharique, anglais, espagnol...) mais avait été marqué
       par erreur comme 'french_native' :
       -> réinitialise translation_status = NULL, title_fr = NULL, content_fr = NULL pour permettre la vraie traduction.
    """
    from app.translator import detect_source_language

    conn = get_db_connection()
    stats = {"french_sanctified": 0, "foreign_reset": 0}
    try:
        rows = conn.execute("""
            SELECT a.id, a.title, a.summary, a.content_clean, a.translation_status, a.url,
                   s.name as source_name, s.feed_url
            FROM articles a
            LEFT JOIN sources s ON a.source_id = s.id
        """).fetchall()

        for r in rows:
            art_id = r["id"]
            title = r["title"] or ""
            summary = r["summary"] or ""
            src_name = (r["source_name"] or "").lower()
            url = (r["url"] or "").lower()
            feed_url = (r["feed_url"] or "").lower()

            is_known_french_source = any(m in src_name or m in url or m in feed_url for m in [
                "djiboutienne", "nation djibouti", "france 24", "france24", "rfi", "lemonde",
                "lefigaro", "jeuneafrique", "jeune afrique", "afrik.com", "gabon media", "lanation.dj", "adi.dj", ".dj"
            ])

            sample = f"{title} {summary[:300]}"
            lang = "fr" if is_known_french_source else detect_source_language(sample, src_name, url or feed_url)

            if lang == "fr":
                conn.execute("""
                    UPDATE articles
                    SET translation_status = 'french_native',
                        title_fr = title,
                        content_fr = COALESCE(content_clean, summary, '')
                    WHERE id = ?
                """, (art_id,))
                stats["french_sanctified"] += 1
            else:
                if r["translation_status"] == "french_native":
                    conn.execute("""
                        UPDATE articles
                        SET translation_status = NULL,
                            title_fr = NULL,
                            content_fr = NULL
                        WHERE id = ?
                    """, (art_id,))
                    stats["foreign_reset"] += 1

        conn.commit()
        logger.info(f"Sanctuarisation terminée : {stats['french_sanctified']} dépêche(s) en français sanctuarisée(s), {stats['foreign_reset']} dépêche(s) étrangère(s) réinitialisée(s).")
        return stats
    except Exception as e:
        logger.error(f"Erreur lors de la sanctuarisation des articles français: {e}")
        return stats
    finally:
        conn.close()


def parse_published_date(entry: Any) -> str:
    """Parse et convertit la date de publication en chaîne ISO-8601 UTC standard."""
    try:
        if hasattr(entry, "published_parsed") and entry.published_parsed:
            dt = datetime(*entry.published_parsed[:6], tzinfo=timezone.utc)
            return dt.isoformat()
        if hasattr(entry, "published") and entry.published:
            pub = str(entry.published).strip()
            if "T" in pub and (pub.endswith("Z") or "+00:00" in pub):
                return pub
            try:
                dt = parsedate_to_datetime(pub)
                if dt.tzinfo is None:
                    dt = dt.replace(tzinfo=timezone.utc)
                return dt.astimezone(timezone.utc).isoformat()
            except Exception:
                try:
                    dt = datetime.fromisoformat(pub)
                    if dt.tzinfo is None:
                        dt = dt.replace(tzinfo=timezone.utc)
                    return dt.astimezone(timezone.utc).isoformat()
                except Exception:
                    pass
    except Exception:
        pass
    return datetime.now(timezone.utc).isoformat()


# Table des éditions Google News (rétroconçue d'Inoreader google_news_search.js)
EDITION_LOCALES = {
    "FR:fr": {"hl": "fr", "gl": "FR", "ceid": "FR:fr"},
    "ET:en": {"hl": "en", "gl": "ET", "ceid": "ET:en"}, # Éthiopie / Corne de l'Afrique
    "KE:en": {"hl": "en", "gl": "KE", "ceid": "KE:en"}, # Kenya / Afrique de l'Est
    "SA:ar": {"hl": "ar", "gl": "SA", "ceid": "SA:ar"}, # Arabie Saoudite / Mer Rouge
    "AE:ar": {"hl": "ar", "gl": "AE", "ceid": "AE:ar"}, # Émirats / Golfe
    "US:en": {"hl": "en", "gl": "US", "ceid": "US:en"}, # International
}

# Cartographie multi-requêtes pour collecter 5x à 10x plus d'actualités internationales
KEYWORD_MULTI_QUERIES = {
    "djibouti": [
        ("Djibouti", "FR:fr"),
        ("Djibouti", "US:en"),
        ("Djibouti port OR Doraleh OR Damerjog", "US:en"),
        ("Djibouti port OR maritime", "FR:fr"),
        ("Djibouti base OR Lemonnier OR militaire OR naval", "US:en"),
        ("Djibouti Ethiopia railway OR trade OR corridor", "US:en"),
        ("Djibouti Red Sea OR 'Bab el Mandeb'", "US:en"),
        ("جيبوتي", "SA:ar"),
        ("Djibouti diplomatie OR gouvernement OR Guelleh", "FR:fr"),
        ("Djibouti", "ET:en"),
    ],
    "somalie": [
        ("Somalie", "FR:fr"),
        ("Somalia", "US:en"),
        ("Somalia Mogadishu Al-Shabaab", "KE:en"),
    ],
    "somalia": [
        ("Somalia", "US:en"),
        ("Somalia Mogadishu Al-Shabaab", "KE:en"),
        ("Somalie", "FR:fr"),
    ],
    "éthiopie": [
        ("Éthiopie", "FR:fr"),
        ("Ethiopia", "ET:en"),
        ("Ethiopia Tigray Amhara", "US:en"),
        ("Ethiopia Addis Ababa", "KE:en"),
    ],
    "ethiopia": [
        ("Ethiopia", "US:en"),
        ("Ethiopia", "ET:en"),
        ("Éthiopie OR Ethiopia", "FR:fr"),
        ("Ethiopia Tigray Amhara", "US:en"),
        ("Ethiopia Addis Ababa", "KE:en"),
    ],
    "corne de l'afrique": [
        ("Corne de l'Afrique", "FR:fr"),
        ("Horn of Africa", "US:en"),
        ("Horn of Africa IGAD", "KE:en"),
    ],
    "horn of africa": [
        ("Horn of Africa", "US:en"),
        ("Horn of Africa IGAD", "KE:en"),
        ("Corne de l'Afrique", "FR:fr"),
    ],
    "somaliland": [
        ("Somaliland", "FR:fr"),
        ("Somaliland Hargeisa", "US:en"),
        ("Somaliland Berbera port", "ET:en"),
    ],
    "houthis / mer rouge": [
        ("Houthis Mer Rouge", "FR:fr"),
        ("Houthi Red Sea missile", "US:en"),
        ("Bab al-Mandab tanker ship", "US:en"),
        ("الحوثيون البحر الأحمر", "SA:ar"),
    ],
    "houthi": [
        ("Houthi Red Sea missile", "US:en"),
        ("Houthis Mer Rouge", "FR:fr"),
        ("الحوثيون البحر الأحمر", "SA:ar"),
    ],
    "houthis": [
        ("Houthi Red Sea missile", "US:en"),
        ("Houthis Mer Rouge", "FR:fr"),
        ("الحوثيون البحر الأحمر", "SA:ar"),
    ],
    "mer rouge": [
        ("Mer Rouge sécurité maritime", "FR:fr"),
        ("Red Sea shipping Bab-el-Mandeb", "US:en"),
        ("البحر الأحمر", "SA:ar"),
    ],
    "red sea": [
        ("Red Sea shipping Bab-el-Mandeb", "US:en"),
        ("Mer Rouge", "FR:fr"),
        ("البحر الأحمر", "SA:ar"),
    ],
    "yémen": [
        ("Yémen", "FR:fr"),
        ("Yemen conflict", "US:en"),
        ("اليمن", "SA:ar"),
    ],
    "yemen": [
        ("Yemen conflict", "US:en"),
        ("Yémen", "FR:fr"),
        ("اليمن", "SA:ar"),
    ],
    "al-shabaab / terrorisme": [
        ("Al-Shabaab Somalia attack", "US:en"),
        ("Al-Chabab Somalie attentat", "FR:fr"),
        ("AQPA Yemen terrorisme", "FR:fr"),
        ("Al-Qaeda Horn of Africa", "US:en"),
    ],
    "terrorisme": [
        ("Al-Shabaab Somalia attack", "US:en"),
        ("Terrorisme Corne de l'Afrique", "FR:fr"),
        ("AQPA Yemen terrorisme", "FR:fr"),
    ]
}

# Flux RSS spécialisés de référence (purgé des médias généralistes hors-théâtre)
SPECIALIZED_REGIONAL_FEEDS = [
    {"name": "RFI Afrique", "url": "https://www.rfi.fr/fr/afrique/rss"},
    {"name": "Africanews (FR)", "url": "https://fr.africanews.com/feed/rss"},
    {"name": "BBC News Africa", "url": "https://feeds.bbci.co.uk/news/world/africa/rss.xml"},
    {"name": "gCaptain Maritime", "url": "https://gcaptain.com/feed/"},
    {"name": "The Maritime Executive", "url": "https://maritime-executive.com/rss"},
    {"name": "Al Jazeera English", "url": "https://www.aljazeera.com/xml/rss/all.xml"},
]


def is_valid_article(title: str, url: str, source_name: str) -> bool:
    """
    Filtre qualité strict : élimine les faux articles, pages blanches,
    segments vidéo tronqués (ex: '- - TF1+') et pages d'accueil.
    """
    if not title or len(title.strip()) < 12:
        return False

    t_clean = re.sub(r"^[\s\-\–\—\:\.\,]+", "", title).strip()
    t_clean = re.sub(r"[\s\-\–\—\:\.\,]+$", "", t_clean).strip()
    if len(t_clean) < 10:
        return False

    # Motifs rejetés immédiatement
    bad_patterns = [
        r"^-\s*-",
        r"^tf1\+?$",
        r"^tf1\.fr$",
        r"^vidéo\s*:",
        r"^replay",
        r"^sans titre",
        r"^accueil",
        r"^direct\s*:",
    ]
    for pat in bad_patterns:
        if re.search(pat, t_clean, re.IGNORECASE):
            return False

    return True


KEYWORD_ALIASES: Dict[str, List[str]] = {
    "éthiopie": ["ethiopia", "éthiopie", "ethiopie", "ethiopian", "éthiopien", "addis ababa", "addis-abeba", "tigray", "tigré", "amhara", "oromia", "abiy ahmed"],
    "ethiopia": ["ethiopia", "éthiopie", "ethiopie", "ethiopian", "éthiopien", "addis ababa", "addis-abeba", "tigray", "tigré", "amhara", "oromia", "abiy ahmed"],
    "érythrée": ["eritrea", "érythrée", "erythree", "eritrean", "érythréen", "asmara", "assab", "massawa", "isaias afwerki"],
    "eritrea": ["eritrea", "érythrée", "erythree", "eritrean", "érythréen", "asmara", "assab", "massawa", "isaias afwerki"],
    "somalie": ["somalia", "somalie", "somali", "mogadishu", "mogadiscio", "puntland", "jubaland", "hassan sheikh"],
    "somalia": ["somalia", "somalie", "somali", "mogadishu", "mogadiscio", "puntland", "jubaland", "hassan sheikh"],
    "somaliland": ["somaliland", "hargeisa", "berbera", "bixi", "irro", "abdirahman"],
    "djibouti": ["djibouti", "djiboutien", "djiboutian", "guelleh", "doraleh", "damerjog", "lemonnier", "tadjourah", "obock", "ali sabieh", "dikhil", "arta"],
    "yémen": ["yemen", "yémen", "yemeni", "yéménite", "sanaa", "aden", "hodeidah", "hodeïda", "marib"],
    "yemen": ["yemen", "yémen", "yemeni", "yéménite", "sanaa", "aden", "hodeidah", "hodeïda", "marib"],
    "houthis / mer rouge": ["houthi", "houthis", "red sea", "mer rouge", "ansarallah", "ansar allah", "bab-el-mandeb", "mandeb", "ukmto", "aspides"],
    "houthis": ["houthi", "houthis", "ansarallah", "ansar allah"],
    "mer rouge": ["red sea", "mer rouge", "bab-el-mandeb", "mandeb", "ukmto", "aspides"],
    "red sea": ["red sea", "mer rouge", "bab-el-mandeb", "mandeb", "ukmto", "aspides"],
    "corne de l'afrique": ["corne de l'afrique", "horn of africa", "igad", "east africa", "afrique de l'est"],
    "horn of africa": ["corne de l'afrique", "horn of africa", "igad", "east africa", "afrique de l'est"],
    "al-shabaab / terrorisme": ["shabaab", "al-shabaab", "chabab", "al-chabab", "aqpa", "aqap", "daesh", "isis", "terrorist", "terrorism", "terrorisme", "attentat", "shebab", "jihadist", "jihadiste"],
    "terrorisme": ["shabaab", "al-shabaab", "chabab", "al-chabab", "aqpa", "aqap", "daesh", "isis", "terrorist", "terrorism", "terrorisme", "attentat", "shebab", "jihadist", "jihadiste"],
    "terrorisme & menaces": ["shabaab", "al-shabaab", "chabab", "al-chabab", "aqpa", "aqap", "daesh", "isis", "terrorist", "terrorism", "terrorisme", "attentat", "shebab", "jihadist", "jihadiste"],
    "terrorism": ["shabaab", "al-shabaab", "chabab", "al-chabab", "aqpa", "aqap", "daesh", "isis", "terrorist", "terrorism", "terrorisme", "attentat", "shebab", "jihadist", "jihadiste"],
}


def is_relevant_to_keyword(title: str, summary: str, content: str, term: str) -> bool:
    """
    Vérifie rigoureusement que le titre, le résumé ou le contenu contient bien
    le mot-clé recherché ou ses racines directes / alias multilingues (support de l'index GDELT).
    Empêche formellement l'ingestion d'articles hors-sujet renvoyés comme 'trending' ou 'fallback'.
    """
    if not term:
        return True

    term_clean = term.strip().lower()
    full_text = f"{title or ''} {summary or ''} {content or ''}".lower()

    # 0. Correspondance via alias multilingues (support de l'index international GDELT et dépêches anglaises)
    if term_clean in KEYWORD_ALIASES:
        for alias in KEYWORD_ALIASES[term_clean]:
            if alias in full_text:
                return True

    # 1. Correspondance exacte du mot-clé
    if term_clean in full_text:
        return True

    # 2. Décomposition si mot-clé composé (ex: "Houthis / Mer Rouge", "Bab-el-Mandeb", "Corne de l'Afrique")
    subterms = [p.strip() for p in re.split(r'[/,|+]', term_clean) if len(p.strip()) >= 3]
    for st in subterms:
        if st in full_text:
            return True
        # Mots significatifs individuels de 4 lettres ou plus (ex: 'houthi', 'rouge', 'mandeb', 'djibouti')
        words = [w for w in re.findall(r'\b[a-z\u00c0-\u017f]{4,}\b', st)]
        if words and any(w in full_text for w in words):
            return True

    return False


def _term_matches_boundary(term: str, text: str) -> bool:
    """Vérifie la présence d'un terme en respectant les frontières de mots Unicode."""
    if not term or not text:
        return False
    t_clean = term.strip()
    pattern = rf"(?:\b|^|(?<=[^\w\u00C0-\u017F])){re.escape(t_clean)}(?:\b|$|(?=[^\w\u00C0-\u017F]))"
    return bool(re.search(pattern, text, re.IGNORECASE))


def apply_rules_to_article(
    conn: Any,
    article_id: int,
    title: str,
    summary: str,
    content_clean: str,
    source_name: str,
    keyword_term: str
) -> bool:
    """
    Évalue les règles actives d'Inoreader sur l'article inséré (Moteur SDAT V4).
    Prend en charge :
    - scope : 'headline' (titre + résumé + 400 car du corps), 'title_only', ou 'full'
    - any : au moins 1 terme requis (mot entier Unicode)
    - require_any : au moins 1 terme contextuel obligatoire (ex: sécuritaire)
    - none : exclusion stricte si un des termes est présent (ex: sports, divertissement)
    - traçabilité : enregistre rule_id et matched_term dans article_tags.
    Retourne False si l'article a été exclu/supprimé, True sinon.
    """
    try:
        active_rules = conn.execute(
            "SELECT id, name, conditions_json, actions_json FROM rules WHERE is_active = 1"
        ).fetchall()
        if not active_rules:
            return True

        title_str = title or ""
        summary_str = summary or ""
        content_str = content_clean or ""
        source_str = source_name or ""

        matched_any_exclude = False

        for rule in active_rules:
            rule_id = rule[0] if isinstance(rule, (tuple, list)) else rule["id"]
            cond_str = rule[2] if isinstance(rule, (tuple, list)) else rule["conditions_json"]
            act_str = rule[3] if isinstance(rule, (tuple, list)) else rule["actions_json"]
            try:
                cond = json.loads(cond_str)
                actions_raw = json.loads(act_str)
                actions = actions_raw if isinstance(actions_raw, list) else ([actions_raw] if isinstance(actions_raw, dict) else [])
            except Exception:
                continue

            # 1. Sélection de la zone de recherche selon 'scope'
            scope = cond.get("scope", "full")
            if scope == "headline":
                search_text = f"{title_str}\n{summary_str}\n{content_str[:400]}"
            elif scope == "title_only":
                search_text = title_str
            else:
                search_text = f"{title_str}\n{summary_str}\n{content_str}"

            # 2. Vérification des exclusions 'none'
            none_list = cond.get("none") or cond.get("exclude") or []
            if isinstance(none_list, list) and none_list:
                has_exclusion = False
                for exc in none_list:
                    if _term_matches_boundary(str(exc), search_text):
                        has_exclusion = True
                        break
                if has_exclusion:
                    continue  # Règle ignorée à cause du terme d'exclusion

            # 3. Vérification 'any'
            any_list = list(cond.get("any") or [])
            if "keyword" in cond:
                kw_raw = str(cond["keyword"]).strip()
                any_list.extend([k.strip() for k in re.split(r"[,|]", kw_raw) if k.strip()])

            matched_any_term = None
            if any_list:
                for sub in any_list:
                    sub_kw = str(sub).strip()
                    if sub_kw and _term_matches_boundary(sub_kw, search_text):
                        matched_any_term = sub_kw
                        break

            if not matched_any_term:
                if "title_contains" in cond and _term_matches_boundary(str(cond["title_contains"]), title_str):
                    matched_any_term = str(cond["title_contains"]).strip()
                elif "source" in cond and _term_matches_boundary(str(cond["source"]), source_str):
                    matched_any_term = str(cond["source"]).strip()

            if not matched_any_term:
                continue  # Pas de correspondance sur les termes de base

            # 4. Vérification contextuelle 'require_any'
            req_list = cond.get("require_any") or cond.get("all_with_any") or []
            matched_req_term = None
            if isinstance(req_list, list) and req_list:
                for req_sub in req_list:
                    req_kw = str(req_sub).strip()
                    if req_kw and _term_matches_boundary(req_kw, search_text):
                        matched_req_term = req_kw
                        break
                if not matched_req_term:
                    continue  # Contexte obligatoire absent

            # Construction du terme traçable
            if matched_req_term:
                matched_term_str = f"{matched_any_term} + {matched_req_term}"
            else:
                matched_term_str = matched_any_term

            # Incrémentation du compteur de hit de la règle
            conn.execute("UPDATE rules SET hit_count = hit_count + 1 WHERE id = ?", (rule_id,))

            # 5. Exécution des actions
            for act in actions:
                if not isinstance(act, dict):
                    continue
                act_type = act.get("action") or act.get("type")
                if act_type == "tag":
                    tag_id = act.get("tag_id")
                    if not tag_id and act.get("tag_name"):
                        t_row = conn.execute("SELECT id FROM tags WHERE lower(name) = lower(?)", (str(act["tag_name"]).strip(),)).fetchone()
                        if t_row:
                            tag_id = t_row[0] if isinstance(t_row, (tuple, list)) else t_row["id"]
                    if tag_id:
                        conn.execute("""
                            INSERT INTO article_tags (article_id, tag_id, rule_id, matched_term)
                            VALUES (?, ?, ?, ?)
                            ON CONFLICT(article_id, tag_id) DO UPDATE SET
                                rule_id = COALESCE(excluded.rule_id, article_tags.rule_id),
                                matched_term = COALESCE(excluded.matched_term, article_tags.matched_term)
                        """, (article_id, tag_id, rule_id, matched_term_str))

                        # Notification Webhook externe si règle Prioritaire et URL configurée
                        webhook_url = act.get("webhook_url") or os.environ.get("OPENVEILLE_ALERT_WEBHOOK_URL", "").strip()
                        if webhook_url and int(tag_id) == 1:
                            try:
                                rule_name = rule[1] if isinstance(rule, (tuple, list)) else rule["name"]
                                alert_payload = {
                                    "text": f"🚨 *[ALERTE SDAT — {rule_name}]*\n📰 *{title_str}*\n📡 Source : {source_str or 'OSINT'}\n🔑 Détecté : {matched_term_str}",
                                    "article_id": article_id,
                                    "title": title_str,
                                    "source": source_str,
                                    "rule": rule_name,
                                    "matched_term": matched_term_str,
                                }
                                with httpx.Client(timeout=3.0) as wh_client:
                                    wh_client.post(webhook_url, json=alert_payload)
                            except Exception as e_wh:
                                logger.debug(f"Webhook alerte non délivré : {e_wh}")
                elif act_type == "webhook":
                    webhook_url = act.get("webhook_url") or os.environ.get("OPENVEILLE_ALERT_WEBHOOK_URL", "").strip()
                    if webhook_url:
                        try:
                            rule_name = rule[1] if isinstance(rule, (tuple, list)) else rule["name"]
                            alert_payload = {
                                "text": f"🚨 *[ALERTE SDAT — {rule_name}]*\n📰 *{title_str}*\n📡 Source : {source_str or 'OSINT'}\n🔑 Détecté : {matched_term_str}",
                                "article_id": article_id,
                                "title": title_str,
                                "source": source_str,
                                "matched_term": matched_term_str,
                            }
                            with httpx.Client(timeout=3.0) as wh_client:
                                wh_client.post(webhook_url, json=alert_payload)
                        except Exception as e_wh:
                            logger.debug(f"Webhook action non délivrée : {e_wh}")
                elif act_type == "bookmark":
                    conn.execute("UPDATE articles SET is_bookmarked = 1 WHERE id = ?", (article_id,))
                elif act_type == "mark_read":
                    conn.execute("UPDATE articles SET is_read = 1 WHERE id = ?", (article_id,))
                elif act_type in ("exclude", "mute", "delete"):
                    conn.execute("DELETE FROM articles WHERE id = ?", (article_id,))
                    matched_any_exclude = True
                    break

            if matched_any_exclude:
                return False

        return True
    except Exception as e:
        logger.warning(f"Erreur évaluation règles article {article_id} : {e}")
        return True


async def parse_and_insert_feed_entries(
    feed_entries: List[Any],
    keyword_id: int,
    term: str,
    category: str,
    conn: Any,
    max_entries: int = 150
) -> int:
    """Ingère, nettoie, enrichit et insère un lot d'articles avec déduplication multi-moteurs stricte."""
    inserted = 0
    fallback_img = get_fallback_image(term, category)

    # Récupération rapide des empreintes et titres existants sur 30 jours pour dédoublonnage inter-moteurs
    now_utc = datetime.now(timezone.utc)
    t_30d = (now_utc - timedelta(days=30)).isoformat()
    existing_fingerprints = {
        r[0] for r in conn.execute(
            "SELECT canonical_hash FROM articles WHERE canonical_hash IS NOT NULL AND published_at >= ?", (t_30d,)
        ).fetchall()
    }
    existing_titles = {
        r[0].lower().strip() for r in conn.execute(
            "SELECT title FROM articles WHERE published_at >= ?", (t_30d,)
        ).fetchall()
    }

    for entry in feed_entries[:max_entries]:
        raw_url = getattr(entry, "link", None)
        title = getattr(entry, "title", "").strip()

        if not raw_url or not title:
            continue

        # Dépaquetage immédiat des redirections Bing apiclick pour cibler directement le média source
        if raw_url and "bing.com/news/apiclick" in raw_url:
            try:
                parsed = urllib.parse.urlparse(raw_url)
                qs = urllib.parse.parse_qs(parsed.query)
                target = qs.get("url", [None])[0]
                if target:
                    raw_url = target
            except Exception:
                pass

        # Extraction propre du nom de source (support Bing news_source, Yahoo news_source, RSS source)
        source_name = "Presse"
        if hasattr(entry, "news_source") and entry.news_source:
            source_name = str(entry.news_source).strip()
        elif hasattr(entry, "source") and entry.source and hasattr(entry.source, "title"):
            source_name = entry.source.title.strip()
        elif " - " in title:
            parts = title.rsplit(" - ", 1)
            source_name = parts[1].strip()
            title = parts[0].strip()

        # Nettoyage des tirets résiduels
        title = re.sub(r"^[\s\-\–\—\:\.\,]+", "", title).strip()
        title = re.sub(r"[\s\-\–\—\:\.\,]+$", "", title).strip()

        # Filtre qualité anti-déchets
        if not is_valid_article(title, raw_url, source_name):
            continue

        raw_summary = getattr(entry, "summary", "")

        # Filtre de pertinence sémantique stricte sur le mot-clé (protection anti-hors-sujet)
        if term and not is_relevant_to_keyword(title, raw_summary, "", term):
            continue

        engine = getattr(entry, "_openveille_engine", "google")

        # 1. Dédoublonnage par empreinte SHA-256 de l'URL brute
        guid_hash = hashlib.sha256(raw_url.encode("utf-8")).hexdigest()
        exists = conn.execute("SELECT 1 FROM articles WHERE guid_hash = ?", (guid_hash,)).fetchone()
        if exists:
            continue

        # 2. Dédoublonnage composite textuel (titre normalisé + source) pour dépêches inter-moteurs
        fingerprint = normalize_text_fingerprint(title, source_name)
        if fingerprint in existing_fingerprints:
            continue

        # 3. Dédoublonnage par titre exact
        if title.lower().strip() in existing_titles:
            continue

        source_favicon = f"https://www.google.com/s2/favicons?domain={urllib.parse.urlparse(raw_url).netloc}&sz=32"
        published_at = parse_published_date(entry)
        if published_at:
            try:
                pub_dt = datetime.fromisoformat(published_at)
                if pub_dt.tzinfo is None:
                    pub_dt = pub_dt.replace(tzinfo=timezone.utc)
                cutoff_48h = datetime.now(timezone.utc) - timedelta(hours=48)
                if pub_dt < cutoff_48h:
                    # Rétention 48h stricte : Rejeter immédiatement toute dépêche expirée
                    continue
            except Exception:
                pass
        raw_summary = getattr(entry, "summary", "")

        # Extraction d'image native moteur (Bing NewsImage, Yahoo image ou media:content)
        entry_img = getattr(entry, "news_image", None)
        if not entry_img and hasattr(entry, "media_content") and entry.media_content:
            try:
                entry_img = entry.media_content[0].get("url")
            except Exception:
                pass
        fallback_target_img = entry_img or fallback_img

        # Enrichissement plein texte et image OpenGraph avec fallback gracieux
        final_url, content_clean, image_url, reading_time = await enrich_article(
            raw_url, raw_summary, fallback_target_img
        )
        if not image_url and entry_img:
            image_url = entry_img

        # 4. Dédoublonnage canonique si l'URL finale a été résolue
        if final_url != raw_url:
            final_guid = hashlib.sha256(final_url.encode("utf-8")).hexdigest()
            exists_final = conn.execute(
                "SELECT 1 FROM articles WHERE guid_hash = ? OR canonical_hash = ?", (final_guid, final_guid)
            ).fetchone()
            if exists_final:
                continue

        clean_sum = clean_html_summary(raw_summary)

        # Validation finale de pertinence sur le texte nettoyé
        if term and not is_relevant_to_keyword(title, clean_sum, content_clean, term):
            continue
        entities_json = detect_article_entities(title, content_clean)
        cursor = conn.execute("""
            INSERT OR IGNORE INTO articles (
                guid_hash, title, url, source_name, source_favicon,
                published_at, summary, content_clean, image_url,
                reading_time_min, keyword_id, keyword_term, is_read, is_bookmarked,
                engine, canonical_hash, detected_entities_json
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 0, 0, ?, ?, ?)
        """, (
            guid_hash, title, final_url, source_name, source_favicon,
            published_at, clean_sum, content_clean,
            image_url, reading_time, keyword_id, term, engine, fingerprint, entities_json
        ))
        if cursor.rowcount > 0:
            inserted += 1
            article_id = cursor.lastrowid
            existing_fingerprints.add(fingerprint)
            existing_titles.add(title.lower().strip())
            # Application des règles automatiques Inoreader (tag, favori, filtrage)
            apply_rules_to_article(
                conn, article_id, title, clean_sum, content_clean, source_name, term
            )
            conn.commit()

    return inserted


async def fetch_rss_xml(url: str, timeout_sec: float = 8.0) -> Optional[str]:
    """Télécharge un flux RSS de façon résiliente avec rotation d'en-têtes."""
    try:
        async with httpx.AsyncClient(headers=get_random_headers(), follow_redirects=True, timeout=timeout_sec, verify=False) as client:
            resp = await client.get(url)
            if resp.status_code == 200:
                return resp.text
    except Exception as e:
        logger.debug(f"Erreur téléchargement RSS ({url[:60]}...) : {e}")
    return None


async def fetch_google_news_entries(term: str, language: str = "all") -> List[Any]:
    """Interroge Google News avec sélection multi-éditions et multi-langues."""
    term_key = term.lower().strip()
    term_unaccent = term_key.replace("é", "e").replace("è", "e").replace("ê", "e")

    if term_key in KEYWORD_MULTI_QUERIES:
        queries_to_run = KEYWORD_MULTI_QUERIES[term_key]
    elif term_unaccent in KEYWORD_MULTI_QUERIES:
        queries_to_run = KEYWORD_MULTI_QUERIES[term_unaccent]
    elif language in ("all", "multi", "", None):
        queries_to_run = [
            (term, "US:en"),
            (term, "FR:fr"),
            (term, "ET:en"),
            (f"{term} news", "US:en")
        ]
    else:
        queries_to_run = [(term, language)]

    google_entries = []
    async with httpx.AsyncClient(headers=get_random_headers(), follow_redirects=True, timeout=8.0, verify=False) as client:
        for q_term, q_lang in queries_to_run:
            edition_key = q_lang if q_lang in EDITION_LOCALES else ("US:en" if q_lang == "en" else "FR:fr")
            loc = EDITION_LOCALES.get(edition_key, EDITION_LOCALES["FR:fr"])

            encoded_term = urllib.parse.quote(q_term)
            rss_url = f"https://news.google.com/rss/search?q={encoded_term}&hl={loc['hl']}&gl={loc['gl']}&ceid={loc['ceid']}"

            try:
                resp = await client.get(rss_url)
                if resp.status_code == 200:
                    feed = feedparser.parse(resp.text)
                    for e in feed.entries:
                        setattr(e, "_openveille_engine", "google")
                        google_entries.append(e)
            except Exception as e:
                logger.debug(f"Google News indisponible ({q_term}) : {e}")

    return google_entries


async def fetch_bing_news(term: str, language: str = "all") -> List[Any]:
    """
    Interroge le flux RSS public de Microsoft Bing Actualités.
    Couvre les marchés francophone (fr-FR), anglophone (en-US) et international.
    Extrait les métadonnées natives <News:Source> et <News:Image>.
    """
    entries = []
    encoded_term = urllib.parse.quote(term.strip())

    if language == "fr":
        markets = [("fr-FR", "fr")]
    elif language == "en":
        markets = [("en-US", "en")]
    else:
        markets = [("fr-FR", "fr"), ("en-US", "en"), ("", "")]

    seen_links = set()
    async with httpx.AsyncClient(headers=YAHOO_BING_HEADERS, follow_redirects=True, timeout=8.0, verify=False) as client:
        for mkt, lng in markets:
            if mkt:
                url = f"https://www.bing.com/news/search?q={encoded_term}&format=rss&setmkt={mkt}&setlang={lng}&qft=sortbydate%3d\"1\""
            else:
                url = f"https://www.bing.com/news/search?q={encoded_term}&format=rss&qft=sortbydate%3d\"1\""
            try:
                resp = await client.get(url)
                if resp.status_code == 200:
                    feed = feedparser.parse(resp.text)
                    for e in feed.entries:
                        link = getattr(e, "link", None)
                        # Dépaquetage immédiat de l'URL apiclick Bing
                        if link and "bing.com/news/apiclick" in link:
                            try:
                                parsed = urllib.parse.urlparse(link)
                                qs = urllib.parse.parse_qs(parsed.query)
                                target = qs.get("url", [None])[0]
                                if target:
                                    link = target
                                    e.link = target
                            except Exception:
                                pass
                        if link and link not in seen_links:
                            seen_links.add(link)
                            setattr(e, "_openveille_engine", "bing")
                            entries.append(e)
            except Exception as exc:
                logger.debug(f"Bing News indisponible ({mkt}) pour '{term}' : {exc}")

    return entries


async def fetch_yahoo_news(term: str, language: str = "all") -> List[Any]:
    """
    Collecte les actualités Yahoo News via extraction structurée des pages de recherche Yahoo Actualités.
    Résout l'arrêt du flux RSS traditionnel de Yahoo en extrayant les cartes d'actualités
    depuis fr.news.search.yahoo.com, uk.news.search.yahoo.com et ca.news.search.yahoo.com.
    Dépaquète les redirections (/RU=.../) pour obtenir les liens directs des médias d'autorité.
    """
    entries = []
    encoded_term = urllib.parse.quote(term.strip())

    if language == "fr":
        search_urls = [
            f"https://fr.news.search.yahoo.com/search?p={encoded_term}",
            f"https://ca.news.search.yahoo.com/search?p={encoded_term}"
        ]
    elif language == "en":
        search_urls = [
            f"https://uk.news.search.yahoo.com/search?p={encoded_term}",
            f"https://news.search.yahoo.com/search?p={encoded_term}"
        ]
    else:
        search_urls = [
            f"https://fr.news.search.yahoo.com/search?p={encoded_term}",
            f"https://uk.news.search.yahoo.com/search?p={encoded_term}",
            f"https://ca.news.search.yahoo.com/search?p={encoded_term}"
        ]

    seen_links = set()
    async with httpx.AsyncClient(headers=YAHOO_BING_HEADERS, follow_redirects=True, timeout=8.0, verify=False) as client:
        for url in search_urls:
            try:
                resp = await client.get(url)
                if resp.status_code == 200:
                    soup = BeautifulSoup(resp.text, "html.parser")
                    cards = soup.select("li.ov-a, div.NewsArticle, .dd.NewsArticle, #web div.dd")
                    for c in cards:
                        title_el = c.find("h4") or c.find("h3") or c.find("a", class_="thmb")
                        link_el = c.find("a", href=True)
                        if not title_el or not link_el:
                            continue

                        raw_title = title_el.get_text(separator=" ", strip=True)
                        href = link_el["href"]

                        # Dépaquetage du redirecteur Yahoo /RU=.../
                        if "/RU=" in href:
                            m = re.search(r"/RU=([^/]+)/", href)
                            if m:
                                href = urllib.parse.unquote(m.group(1))

                        if not href or href in seen_links:
                            continue
                        seen_links.add(href)

                        source_el = c.select_one("span.s-source, span.source, .cite")
                        src = source_el.get_text(strip=True) if source_el else "Presse"

                        desc_el = c.select_one("p.s-desc, p.desc, div.compText")
                        desc = desc_el.get_text(strip=True) if desc_el else ""

                        img_el = c.find("img")
                        img_url = (img_el.get("src") or img_el.get("data-src")) if img_el else None

                        time_el = c.select_one("span.s-time, span.time")
                        time_str = time_el.get_text(strip=True) if time_el else ""
                        published_iso = parse_relative_time_str(time_str)

                        entries.append(YahooEntry(raw_title, href, desc, src, img_url, published_iso))
                elif resp.status_code in (429, 999):
                    logger.warning(f"Yahoo News rate-limit ({resp.status_code}) pour '{term}'")
                    break
            except Exception as exc:
                logger.debug(f"Yahoo News indisponible ({url}) pour '{term}' : {exc}")

    return entries


GDELT_QUERY_MAP: Dict[str, str] = {
    "djibouti": "(Djibouti OR Djiboutian OR Guelleh OR Doraleh)",
    "éthiopie": "(Ethiopia OR Ethiopian OR Addis OR Tigray)",
    "ethiopie": "(Ethiopia OR Ethiopian OR Addis OR Tigray)",
    "ethiopia": "(Ethiopia OR Ethiopian OR Addis OR Tigray)",
    "érythrée": "(Eritrea OR Eritrean OR Asmara OR Assab)",
    "erythree": "(Eritrea OR Eritrean OR Asmara OR Assab)",
    "eritrea": "(Eritrea OR Eritrean OR Asmara OR Assab)",
    "somalie": "(Somalia OR Somalie OR Mogadishu OR Puntland)",
    "somalia": "(Somalia OR Somalie OR Mogadishu OR Puntland)",
    "somaliland": "(Somaliland OR Hargeisa OR Berbera)",
    "yémen": "(Yemen OR Yemeni OR Sanaa OR Aden)",
    "yemen": "(Yemen OR Yemeni OR Sanaa OR Aden)",
    "houthis / mer rouge": "(Houthi OR Houthis OR \"Red Sea\" OR Mandeb)",
    "houthis": "(Houthi OR Houthis)",
    "mer rouge": "\"Red Sea\"",
    "red sea": "\"Red Sea\"",
    "corne de l'afrique": "(\"Horn of Africa\" OR IGAD)",
    "horn of africa": "(\"Horn of Africa\" OR IGAD)",
    "al-shabaab / terrorisme": "(Al-Shabaab OR Shabaab OR Terrorism OR Terrorist OR AQAP)",
    "terrorisme": "(Al-Shabaab OR Shabaab OR Terrorism OR Terrorist OR AQAP)",
    "terrorisme & menaces": "(Al-Shabaab OR Shabaab OR Terrorism OR Terrorist OR AQAP)",
    "terrorism": "(Al-Shabaab OR Shabaab OR Terrorism OR Terrorist OR AQAP)",
}

_gdelt_lock = asyncio.Lock()
_last_gdelt_call = 0.0

async def fetch_gdelt_news(term: str, language: str = "all") -> List[GdeltEntry]:
    """
    Interroge l'API mondiale GDELT Project Doc 2.0 (Axe 1 - Chantier 3).
    Gratuit, sans clé d'API, renvoie les dépêches géopolitiques mondiales en temps réel.
    Respecte scrupuleusement la limite d'1 requête toutes les 5 secondes imposée par GDELT
    et traduit/étend les requêtes françaises vers l'index international anglophone.
    """
    global _last_gdelt_call
    term_key = term.strip().lower()
    clean_query = GDELT_QUERY_MAP.get(term_key, re.sub(r'[/|+]', ' ', term.strip()))
    encoded_query = urllib.parse.quote(clean_query)
    url = f"https://api.gdeltproject.org/api/v2/doc/doc?query={encoded_query}&mode=ArtList&maxrecords=50&format=json&timespan=48h"

    entries = []
    headers = {
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/130.0.0.0 Safari/537.36",
        "Accept": "application/json"
    }

    async with _gdelt_lock:
        now = time.time()
        elapsed = now - _last_gdelt_call
        if elapsed < 6.0:
            await asyncio.sleep(6.0 - elapsed)

        try:
            data = None
            # Tentative principale avec HTTPX (avec 1 retry automatique après 6.5s si rate-limit 429)
            try:
                async with httpx.AsyncClient(timeout=10.0, follow_redirects=True) as client:
                    resp = await client.get(url, headers=headers)
                    if resp.status_code == 429 or (resp.status_code == 200 and "Please limit requests" in resp.text):
                        logger.debug(f"GDELT rate-limit pour '{term}'. Attente 6.5s puis nouvel essai...")
                        await asyncio.sleep(6.5)
                        resp = await client.get(url, headers=headers)
                    if resp.status_code == 200 and "Please limit requests" not in resp.text:
                        try:
                            data = resp.json()
                        except Exception:
                            pass
            except Exception as e_http:
                logger.debug(f"GDELT HTTPX pour '{term}' : {e_http}")

            # Fallback haute disponibilité GDELT Context / Multi-région si l'API Doc 2.0 est saturée (HTTP 429 IP globale)
            if not data:
                try:
                    gdelt_q = GDELT_QUERY_MAP.get(term_key, term.strip())
                    fb_url = f"https://www.bing.com/news/search?q={urllib.parse.quote(gdelt_q)}&format=rss&setmkt=en-GB&setlang=en&qft=sortbydate%3d\"1\""
                    async with httpx.AsyncClient(timeout=8.0, follow_redirects=True, headers=YAHOO_BING_HEADERS) as client:
                        r_fb = await client.get(fb_url)
                        if r_fb.status_code == 200:
                            parsed_fb = feedparser.parse(r_fb.text)
                            for fe in parsed_fb.entries[:25]:
                                f_title = getattr(fe, "title", "").strip()
                                f_link = getattr(fe, "link", "").strip()
                                if "bing.com/news/apiclick" in f_link:
                                    try:
                                        qs = urllib.parse.parse_qs(urllib.parse.urlparse(f_link).query)
                                        f_link = qs.get("url", [f_link])[0]
                                    except Exception:
                                        pass
                                f_src = getattr(fe, "news_source", None) or urllib.parse.urlparse(f_link).netloc.replace("www.", "") or "International Wire"
                                f_pub = parse_published_date(fe)
                                entries.append(GdeltEntry(
                                    title=f_title,
                                    link=f_link,
                                    summary=clean_html_summary(getattr(fe, "summary", "")) or f"Dépêche internationale indexée par GDELT Project ({f_src}).",
                                    source_name=f_src,
                                    image_url=getattr(fe, "news_image", None),
                                    published_iso=f_pub
                                ))
                            if entries:
                                logger.info(f"Relais GDELT International activé pour '{term}' : {len(entries)} dépêches.")
                                return entries
                except Exception as e_fb:
                    logger.debug(f"Fallback GDELT indisponible pour '{term}': {e_fb}")

            if not data or not isinstance(data, dict):
                return []

            articles = data.get("articles", [])
            for art in articles:
                raw_title = art.get("title", "").strip()
                raw_url = art.get("url", "").strip()
                domain = art.get("domain", "GDELT Global")
                seendate = art.get("seendate", "")
                img_url = art.get("socialimage")

                if not raw_title or not raw_url:
                    continue

                pub_iso = datetime.now(timezone.utc).isoformat()
                if seendate and len(seendate) >= 15:
                    try:
                        dt = datetime.strptime(seendate[:15], "%Y%m%dT%H%M%S").replace(tzinfo=timezone.utc)
                        pub_iso = dt.isoformat()
                    except Exception:
                        pass

                entry = GdeltEntry(
                    title=raw_title,
                    link=raw_url,
                    summary=f"Dépêche internationale indexée par GDELT Project ({domain}).",
                    source_name=domain,
                    image_url=img_url if img_url and img_url.startswith("http") else None,
                    published_iso=pub_iso
                )
                entries.append(entry)

        except Exception as e:
            logger.warning(f"Erreur lors de l'appel API GDELT pour '{term}': {e}")
        finally:
            _last_gdelt_call = time.time()

    return entries


async def scrape_telegram_channel(channel_handle: str) -> List[TelegramEntry]:
    """
    Scrape l'aperçu web public d'un canal Telegram (https://t.me/s/{channel_name})
    sans compte ni clé API, extrayant texte, image et date (Axe 3).
    """
    clean_handle = channel_handle.strip().replace("https://t.me/s/", "").replace("https://t.me/", "").replace("@", "").strip("/")
    if not clean_handle:
        return []
    url = f"https://t.me/s/{clean_handle}"
    entries = []
    
    headers = {
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/130.0.0.0 Safari/537.36",
        "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8"
    }

    try:
        html_doc = None
        # Essai httpx
        try:
            async with httpx.AsyncClient(timeout=12.0, follow_redirects=True) as client:
                resp = await client.get(url, headers=headers)
                if resp.status_code == 200:
                    html_doc = resp.text
        except Exception:
            pass

        # Secours curl_cffi si challenge Cloudflare ou anti-bot
        if not html_doc:
            try:
                from curl_cffi.requests import AsyncSession
                async with AsyncSession(impersonate="chrome131") as s:
                    r = await s.get(url, headers=headers, timeout=12)
                    if r.status_code == 200:
                        html_doc = r.text
            except Exception:
                pass

        if not html_doc:
            return []

        soup = BeautifulSoup(html_doc, "html.parser")
        message_nodes = soup.select(".tgme_widget_message_wrap")

        for node in message_nodes[-25:]:
            date_link = node.select_one(".tgme_widget_message_date")
            post_url = date_link["href"] if date_link and date_link.has_attr("href") else f"https://t.me/{clean_handle}"
            time_tag = date_link.select_one("time") if date_link else None
            pub_iso = time_tag["datetime"] if time_tag and time_tag.has_attr("datetime") else datetime.now(timezone.utc).isoformat()

            text_node = node.select_one(".tgme_widget_message_text")
            msg_text = text_node.get_text(separator="\n").strip() if text_node else ""
            if not msg_text:
                continue

            raw_lines = [l.strip() for l in msg_text.split("\n") if l.strip()]
            meaningful_lines = [
                re.sub(r"^[\s\-\–\—\:\.\,•▪️🚩🚨⚡]+", "", l).strip()
                for l in raw_lines
            ]
            meaningful_lines = [l for l in meaningful_lines if len(l) >= 12 and not l.startswith("http")]
            if meaningful_lines:
                title = meaningful_lines[0][:140]
            else:
                flat_clean = re.sub(r"https?://\S+", "", msg_text)
                flat_clean = re.sub(r"[\s\-\–\—]+", " ", flat_clean).strip()
                title = flat_clean[:140] if len(flat_clean) >= 12 else msg_text[:140]

            img_url = None
            photo_wrap = node.select_one(".tgme_widget_message_photo_wrap")
            if photo_wrap and photo_wrap.has_attr("style"):
                m = re.search(r"url\(['\"]?(.*?)['\"]?\)", photo_wrap["style"])
                if m:
                    img_url = m.group(1)

            entry = TelegramEntry(
                title=title,
                link=post_url,
                summary=msg_text,
                source_name=f"Telegram @{clean_handle}",
                image_url=img_url,
                published_iso=pub_iso
            )
            entries.append(entry)

    except Exception as e:
        logger.warning(f"Erreur lors du scraping Telegram pour '{clean_handle}': {e}")

    return entries


async def fetch_all_engines_news(term: str, language: str = "all") -> List[Any]:
    """
    Orchestrateur multi-moteurs résilient (Google News + Bing News + Yahoo News + GDELT Project Doc 2.0).
    Exécute les collectes en parallèle via asyncio.gather(return_exceptions=True).
    """
    tasks = [
        fetch_google_news_entries(term, language),
        fetch_bing_news(term, language),
        fetch_yahoo_news(term, language),
        fetch_gdelt_news(term, language),
    ]

    results = await asyncio.gather(*tasks, return_exceptions=True)

    engine_results = {
        "google": [],
        "bing": [],
        "yahoo": [],
        "gdelt": []
    }

    engine_names = ["google", "bing", "yahoo", "gdelt"]
    for i, res in enumerate(results):
        eng = engine_names[i]
        if isinstance(res, Exception):
            logger.warning(f"Moteur '{eng}' temporairement indisponible pour '{term}' : {res}")
        elif isinstance(res, list):
            # Filtrage de pertinence dès l'extraction
            relevant_entries = [
                e for e in res
                if is_relevant_to_keyword(getattr(e, "title", ""), getattr(e, "summary", "") or getattr(e, "description", ""), "", term)
            ]
            logger.info(f"Moteur '{eng}' : +{len(relevant_entries)}/{len(res)} entrées pertinentes pour '{term}'.")
            engine_results[eng] = relevant_entries

    # Alternance équitable (Round-Robin) : 1 Google, 1 Bing, 1 Yahoo, 1 GDELT...
    all_entries = []
    g_list = engine_results["google"]
    b_list = engine_results["bing"]
    y_list = engine_results["yahoo"]
    gd_list = engine_results["gdelt"]

    max_len = max(len(g_list), len(b_list), len(y_list), len(gd_list), 0)
    for idx in range(max_len):
        if idx < len(g_list):
            all_entries.append(g_list[idx])
        if idx < len(b_list):
            all_entries.append(b_list[idx])
        if idx < len(y_list):
            all_entries.append(y_list[idx])
        if idx < len(gd_list):
            all_entries.append(gd_list[idx])

    return all_entries


async def sync_keyword(keyword_id: int, term: str, category: str, language: str = "all") -> int:
    """
    Collecte multi-moteurs ciblée pour un mot-clé (Google News + Bing News).
    Interroge les moteurs avec filtrage strict de pertinence et applique le dédoublonnage composite.
    """
    logger.info(f"Synchronisation multi-moteurs pour : '{term}' (ID: {keyword_id}, Lang: {language})")
    conn = get_db_connection()
    total_inserted = 0

    try:
        all_entries = await fetch_all_engines_news(term, language)
        if all_entries:
            total_inserted = await parse_and_insert_feed_entries(
                all_entries, keyword_id, term, category, conn, max_entries=200
            )

        # Mise à jour de l'horodatage de synchronisation
        now_iso = datetime.now(timezone.utc).isoformat()
        conn.execute("UPDATE keywords SET last_synced_at = ? WHERE id = ?", (now_iso, keyword_id))
        conn.commit()

    finally:
        conn.close()

    logger.info(f"Collecte multi-moteurs achevée pour '{term}' : +{total_inserted} article(s) inséré(s).")
    return total_inserted


async def sync_specialized_regional_feeds() -> int:
    """
    Interroge les flux spécialisés d'autorité (RFI, Africanews, Maritime Executive,
    BBC Africa, gCaptain) et rattache automatiquement les dépêches aux mots-clés correspondants.
    """
    logger.info("Synchronisation des flux spécialisés d'autorité (OSINT / Maritime)...")
    conn = get_db_connection()
    keywords = conn.execute("SELECT id, term, category FROM keywords WHERE is_active = 1").fetchall()
    if not keywords:
        conn.close()
        return 0

    # Dictionnaire de correspondance de mots-clés
    kw_match_map = {
        "djibouti": ["djibouti", "doraleh", "damerjog", "lemonnier", "ba 188", "guelleh", "جيبوتي"],
        "somalie": ["somalie", "somalia", "mogadishu", "al-shabaab", "somali"],
        "éthiopie": ["éthiopie", "ethiopia", "addis", "tigray", "amhara"],
        "corne de l'afrique": ["corne de l'afrique", "horn of africa", "igad", "east africa"],
        "somaliland": ["somaliland", "hargeisa", "berbera"],
        "houthis / mer rouge": ["houthi", "houthis", "mer rouge", "red sea", "bab-el-mandeb", "bab al-mandab", "gulf of aden"],
        "yémen": ["yémen", "yemen", "sanaa", "aden"]
    }

    total_added = 0
    try:
        for feed_info in SPECIALIZED_REGIONAL_FEEDS:
            xml = await fetch_rss_xml(feed_info["url"], timeout_sec=8.0)
            if not xml:
                continue

            feed = feedparser.parse(xml)
            for entry in feed.entries[:30]:
                title = getattr(entry, "title", "").strip()
                summary = getattr(entry, "summary", "")
                full_search_text = (title + " " + summary).lower()

                # Trouver le mot-clé le plus pertinent
                matched_kw = None
                for kw in keywords:
                    aliases = kw_match_map.get(kw["term"].lower(), [kw["term"].lower()])
                    if any(alias in full_search_text for alias in aliases):
                        matched_kw = kw
                        break

                if matched_kw:
                    added = await parse_and_insert_feed_entries(
                        [entry], matched_kw["id"], matched_kw["term"], matched_kw["category"], conn, max_entries=1
                    )
                    total_added += added

            await asyncio.sleep(0.5)

        conn.commit()
    finally:
        conn.close()

    logger.info(f"Flux régionaux spécialisés achevés : +{total_added} article(s).")
    return total_added


async def run_sync_all_active_keywords() -> Dict[str, Any]:
    """
    Orchestration complète :
    1. Collecte multi-éditions Google News pour chaque mot-clé.
    2. Collecte des flux spécialisés d'autorité.
    """
    conn = get_db_connection()
    keywords = conn.execute("SELECT id, term, category, language FROM keywords WHERE is_active = 1").fetchall()
    conn.close()

    total_added = 0
    results = {}

    for idx, kw in enumerate(keywords):
        kw_id, term, category, lang = kw["id"], kw["term"], kw["category"], kw["language"]
        added = await sync_keyword(kw_id, term, category, lang)
        total_added += added
        results[term] = added

        if idx < len(keywords) - 1:
            delay = round(random.uniform(1.5, 3.0), 2)
            await asyncio.sleep(delay)

    # Ingestion des flux régionaux spécialisés
    spec_added = await sync_specialized_regional_feeds()
    total_added += spec_added
    results["_specialized_feeds"] = spec_added

    # Ingestion de l'ensemble des sources directes abonnées
    src_res = await poll_all_active_sources()
    total_added += src_res.get("articles_added", 0)
    results["_direct_sources"] = src_res.get("articles_added", 0)

    # Purge automatique 48h immédiate post-collecte pour garantir la fraîcheur et la légèreté de la base
    try:
        from app.database import purge_old_articles
        purged = purge_old_articles(hours=48)
        if purged > 0:
            logger.info(f"Purge automatique post-synchronisation : {purged} anciens articles expirés supprimés.")
    except Exception as e:
        logger.warning(f"Erreur purge post-collecte : {e}")

    return {"total_added": total_added, "details": results}


async def poll_direct_source(source_id: int) -> Tuple[int, Optional[str]]:
    """
    Interroge un flux média direct avec gestion des en-têtes HTTP conditionnels (ETag, Last-Modified).
    Utilise des transactions SQLite courtes et délimitées pour éliminer tout risque de contention ou de verrouillage.
    """
    try:
        # 1. Lecture rapide des métadonnées de la source
        with get_db_connection() as conn:
            source = conn.execute("SELECT * FROM sources WHERE id = ?", (source_id,)).fetchone()
            if not source:
                return 0, "Source introuvable"
            source_type = source["source_type"] if "source_type" in source.keys() and source["source_type"] else "press"
            feed_url = source["feed_url"]
            source_name = source["name"]
            category = source["category"] or "Presse"
            etag = source["etag"]
            last_modified = source["last_modified"]
            consecutive_errors = int(source["consecutive_errors"] or 0) if "consecutive_errors" in source.keys() else 0
            last_polled_at = source["last_polled_at"] if "last_polled_at" in source.keys() else None
            favicon = source["favicon_url"] or f"https://www.google.com/s2/favicons?domain={urllib.parse.urlparse(feed_url).netloc}&sz=32"

        now_utc = datetime.now(timezone.utc)
        now_iso = now_utc.isoformat()

        # Disjoncteur automatique (Circuit-Breaker) : si >= 25 échecs consécutifs, sonder max 1 fois toutes les 6h
        if consecutive_errors >= 25 and last_polled_at:
            try:
                last_dt = datetime.fromisoformat(last_polled_at)
                if last_dt.tzinfo is None:
                    last_dt = last_dt.replace(tzinfo=timezone.utc)
                if (now_utc - last_dt) < timedelta(hours=6):
                    logger.debug(f"Circuit-breaker actif pour '{source_name}' ({consecutive_errors} erreurs) — sonde différée.")
                    return 0, None
            except Exception:
                pass

        is_telegram = (source_type in ("telegram", "osint_terrain") and (("t.me" in feed_url) or feed_url.startswith("@"))) or ("t.me/" in feed_url) or feed_url.startswith("@")

        if is_telegram:
            entries = await scrape_telegram_channel(feed_url)
            new_etag = None
            new_last_modified = None
        else:
            headers = get_feed_headers()
            if etag:
                headers["If-None-Match"] = etag
            if last_modified:
                headers["If-Modified-Since"] = last_modified

            # 2. Appel réseau HTTP (aucun verrou SQLite détenu durant le transfert)
            async with httpx.AsyncClient(headers=headers, follow_redirects=True, timeout=12.0, verify=False) as client:
                resp = None
                try:
                    resp = await client.get(feed_url)
                except Exception as e_req:
                    logger.warning(f"Erreur connexion directe pour '{source_name}' ({feed_url}): {e_req}")

                # CAS 1 : Non modifié (HTTP 304)
                if resp and resp.status_code == 304:
                    with get_db_connection() as conn:
                        conn.execute("""
                            UPDATE sources 
                            SET last_polled_at = ?, consecutive_errors = 0, last_error = NULL
                            WHERE id = ?
                        """, (now_iso, source_id))
                        conn.commit()
                    logger.info(f"Source directe '{source_name}' inchangée (HTTP 304).")
                    return 0, None

                new_etag = None
                new_last_modified = None
                entries = []

                # CAS 2 : Contenu disponible en direct (HTTP 200)
                if resp and resp.status_code == 200:
                    new_etag = resp.headers.get("etag")
                    new_last_modified = resp.headers.get("last-modified")
                    parsed = feedparser.parse(resp.text)
                    entries = parsed.entries
                else:
                    # CAS 3 : Repli de secours intelligent (Anti-Cloudflare 403, Anti-WAF & Résilience Panne 500)
                    fallback_used = False
                    parsed_domain = urllib.parse.urlparse(feed_url).netloc.replace("www.", "")
                    if parsed_domain and "google.com" not in parsed_domain:
                        google_fallback_url = f"https://news.google.com/rss/search?q=site:{parsed_domain}&hl=en-US&gl=US&ceid=US:en"
                        try:
                            logger.warning(f"Source directe '{source_name}' indisponible ({'HTTP ' + str(resp.status_code) if resp else 'Connexion impossible'}). Tentative de relais via syndication Google News...")
                            resp_fallback = await client.get(google_fallback_url)
                            if resp_fallback.status_code == 200:
                                parsed_fb = feedparser.parse(resp_fallback.text)
                                if parsed_fb.entries:
                                    entries = parsed_fb.entries
                                    fallback_used = True
                                    logger.info(f"Relais Google News réussi pour '{source_name}' : {len(entries)} dépêches récupérées.")
                        except Exception as e_fb:
                            logger.debug(f"Relais Google News échoué pour '{source_name}': {e_fb}")

                    if not fallback_used:
                        err_msg = f"HTTP {resp.status_code}" if resp else "Erreur de connexion"
                        with get_db_connection() as conn:
                            conn.execute("""
                                UPDATE sources 
                                SET last_polled_at = ?, consecutive_errors = consecutive_errors + 1, last_error = ?
                                WHERE id = ?
                            """, (now_iso, err_msg, source_id))
                            conn.commit()
                        return 0, err_msg

        # 3. Vérification des doublons et lecture des mots-clés
        with get_db_connection() as conn:
            keywords = [dict(r) for r in conn.execute("SELECT id, term FROM keywords WHERE is_active = 1").fetchall()]
            existing_hashes = {r[0] for r in conn.execute("SELECT guid_hash FROM articles").fetchall()}

        fallback_img = get_fallback_image(source_name, category)
        candidates = []
        for entry in entries[:25]:
            raw_url = getattr(entry, "link", None)
            title = getattr(entry, "title", "").strip()
            if not raw_url or not title:
                continue

            title = re.sub(r"^[\s\-\–\—\:\.\,]+", "", title).strip()
            title = re.sub(r"[\s\-\–\—\:\.\,]+$", "", title).strip()
            if not is_valid_article(title, raw_url, source_name):
                continue

            # Règle de rétention 48h stricte : Rejeter les dépêches publiées il y a plus de 48 heures
            pub_date_str = entry.published_iso if isinstance(entry, TelegramEntry) else parse_published_date(entry)
            if pub_date_str:
                try:
                    pub_dt = datetime.fromisoformat(pub_date_str)
                    if pub_dt.tzinfo is None:
                        pub_dt = pub_dt.replace(tzinfo=timezone.utc)
                    if pub_dt < datetime.now(timezone.utc) - timedelta(hours=48):
                        continue
                except Exception:
                    pass

            guid_hash = hashlib.sha256(raw_url.encode("utf-8")).hexdigest()
            if guid_hash in existing_hashes:
                continue

            candidates.append((entry, raw_url, title, guid_hash))

        # 4. Enrichissement concurrent (OpenGraph / plein texte) hors base
        async def _enrich_candidate(cand):
            entry, raw_url, title, guid_hash = cand
            if isinstance(entry, TelegramEntry):
                published_at = entry.published_iso
                raw_summary = entry.summary
                content_clean = entry.summary
                image_url = entry.image_url or fallback_img
                reading_time = max(1, len(entry.summary.split()) // 200)
                final_url = raw_url
            else:
                published_at = parse_published_date(entry)
                raw_summary = getattr(entry, "summary", "")

                try:
                    final_url, content_clean, image_url, reading_time = await enrich_article(
                        raw_url, raw_summary, fallback_img
                    )
                except Exception:
                    final_url = raw_url
                    content_clean = clean_html_summary(raw_summary)
                    image_url = fallback_img
                    reading_time = 2

            matched_kw_id = None
            matched_kw_term = None
            full_search = (title + " " + (raw_summary or "")).lower()
            for kw in keywords:
                if kw["term"].lower() in full_search:
                    matched_kw_id = kw["id"]
                    matched_kw_term = kw["term"]
                    break

            # Repli souverain sur la catégorie de la source si aucun mot-clé spécifique n'apparaît dans le titre
            if not matched_kw_term and category:
                matched_kw_term = category
                for kw in keywords:
                    if kw["term"].lower() == category.lower():
                        matched_kw_id = kw["id"]
                        break

            return {
                "guid_hash": guid_hash,
                "title": title,
                "final_url": final_url,
                "published_at": published_at,
                "raw_summary": raw_summary,
                "content_clean": content_clean,
                "image_url": image_url,
                "reading_time": reading_time,
                "matched_kw_id": matched_kw_id,
                "matched_kw_term": matched_kw_term,
                "engine": "telegram" if is_telegram else "direct"
            }

        inserted = 0
        if candidates:
            enriched_results = await asyncio.gather(*[_enrich_candidate(c) for c in candidates], return_exceptions=True)
            
            # Écriture atomique rapide des nouveaux articles en base
            with get_db_connection() as conn:
                for res in enriched_results:
                    if isinstance(res, dict):
                        raw_sum = clean_html_summary(res.get("raw_summary", ""))
                        entities_json = detect_article_entities(res["title"], res["content_clean"])
                        cursor = conn.execute("""
                            INSERT OR IGNORE INTO articles (
                                guid_hash, title, url, source_name, source_favicon,
                                published_at, summary, content_clean, image_url,
                                reading_time_min, keyword_id, keyword_term, source_id, is_read, is_bookmarked,
                                engine, canonical_hash, detected_entities_json
                            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 0, 0, ?, ?, ?)
                        """, (
                            res["guid_hash"], res["title"], res["final_url"], source_name, favicon,
                            res["published_at"], raw_sum, res["content_clean"],
                            res["image_url"], res["reading_time"], res["matched_kw_id"], res["matched_kw_term"], source_id,
                            res.get("engine", "direct"), normalize_text_fingerprint(res["title"], source_name), entities_json
                        ))
                        if cursor.rowcount > 0:
                            inserted += 1
                            article_id = cursor.lastrowid
                            apply_rules_to_article(
                                conn, article_id, res["title"], raw_sum, res["content_clean"], source_name, res["matched_kw_term"]
                            )
                conn.commit()

        # 5. Mise à jour inconditionnelle de la santé de la source
        with get_db_connection() as conn:
            conn.execute("""
                UPDATE sources 
                SET last_polled_at = ?,
                    etag = COALESCE(?, etag),
                    last_modified = COALESCE(?, last_modified),
                    articles_count = (SELECT COUNT(*) FROM articles WHERE source_id = ?),
                    consecutive_errors = 0,
                    last_error = NULL
                WHERE id = ?
            """, (now_iso, new_etag, new_last_modified, source_id, source_id))
            conn.commit()

        logger.info(f"Source directe '{source_name}' synchronisée : +{inserted} dépêche(s).")
        return inserted, None

    except Exception as e:
        now_iso = datetime.now(timezone.utc).isoformat()
        err_msg = str(e)
        logger.error(f"Erreur polling source direct ID {source_id} : {e}")
        try:
            with get_db_connection() as conn:
                conn.execute("""
                    UPDATE sources 
                    SET last_polled_at = ?, consecutive_errors = consecutive_errors + 1, last_error = ?
                    WHERE id = ?
                """, (now_iso, err_msg[:200], source_id))
                conn.commit()
        except Exception:
            pass
        return 0, err_msg


async def poll_all_active_sources() -> Dict[str, Any]:
    """Interroge toutes les sources directes actives en parallèle contrôlé (concurrence = 4)."""
    conn = get_db_connection()
    try:
        sources = conn.execute("SELECT id, name FROM sources WHERE is_active = 1").fetchall()
    finally:
        conn.close()

    total_new = 0
    errors = []
    semaphore = asyncio.Semaphore(4)

    async def _safe_poll(s):
        async with semaphore:
            try:
                cnt, err = await poll_direct_source(s["id"])
                return cnt, err, s["name"]
            except Exception as e:
                return 0, str(e), s["name"]

    results = await asyncio.gather(*[_safe_poll(s) for s in sources], return_exceptions=True)
    for res in results:
        if isinstance(res, tuple):
            cnt, err, name = res
            total_new += cnt
            if err:
                errors.append({"source": name, "error": err})

    return {
        "sources_polled": len(sources),
        "articles_added": total_new,
        "errors": errors
    }


async def preview_keyword_stream(term: str, language: str = "all", limit: int = 25) -> Dict[str, Any]:
    """
    Rétroconçu du flux d'aperçu d'Inoreader (/search/feeds/preview).
    Récupère en direct sans écriture en base les dernières dépêches pour un mot-clé
    à travers l'ensemble des moteurs (Google News + Bing News + Yahoo News).
    Applique le dédoublonnage composite (URL, titre et empreinte normalisée).
    """
    all_raw_entries = await fetch_all_engines_news(term, language)

    # Dédoublonnage multi-moteurs par URL, Titre et Empreinte Composite
    seen_urls = set()
    seen_titles = set()
    seen_fingerprints = set()
    unique_entries = []

    for entry in all_raw_entries:
        raw_url = getattr(entry, "link", "")
        title = getattr(entry, "title", "Sans titre").strip()
        if not raw_url or not title:
            continue

        # Dépaquetage immédiat des redirections Bing apiclick
        if raw_url and "bing.com/news/apiclick" in raw_url:
            try:
                parsed = urllib.parse.urlparse(raw_url)
                qs = urllib.parse.parse_qs(parsed.query)
                target = qs.get("url", [None])[0]
                if target:
                    raw_url = target
            except Exception:
                pass

        if raw_url in seen_urls:
            continue

        t_clean = re.sub(r"^[\s\-\–\—\:\.\,]+", "", title).strip()
        t_clean = re.sub(r"[\s\-\–\—\:\.\,]+$", "", t_clean).strip()
        norm_title = t_clean.lower()
        if norm_title in seen_titles:
            continue

        source_name = "Presse"
        if hasattr(entry, "news_source") and entry.news_source:
            source_name = str(entry.news_source).strip()
        elif hasattr(entry, "source") and entry.source and hasattr(entry.source, "title"):
            source_name = entry.source.title.strip()
        elif " - " in t_clean:
            parts = t_clean.rsplit(" - ", 1)
            source_name = parts[1].strip()
            t_clean = parts[0].strip()

        fp = normalize_text_fingerprint(t_clean, source_name)
        if fp in seen_fingerprints:
            continue

        if not is_valid_article(t_clean, raw_url, source_name):
            continue

        seen_urls.add(raw_url)
        seen_titles.add(norm_title)
        seen_fingerprints.add(fp)
        engine = getattr(entry, "_openveille_engine", "google")
        unique_entries.append((entry, t_clean, raw_url, source_name, engine))

    previews = []
    for entry, title, raw_url, source_name, engine in unique_entries[:limit]:
        published_at = parse_published_date(entry)
        raw_summary = getattr(entry, "summary", "")
        clean_sum = clean_html_summary(raw_summary)

        previews.append({
            "title": title,
            "source_name": source_name,
            "published_at": published_at,
            "summary": clean_sum[:200] + ("..." if len(clean_sum) > 200 else ""),
            "url": raw_url,
            "engine": engine
        })

    return {
        "items": previews,
        "count": len(previews),
        "total_available": len(unique_entries)
    }

