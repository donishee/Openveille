"""
Moteur d'ingestion OSINT multi-sources pour OpenVeille V6.
Pipeline complet :
1. Multi-moteurs d'actualités : Google News (FR/EN/AR/ET/KE/US), Bing News, Yahoo News, GDELT Doc 2.0
2. Flux régionaux spécialisés & Sources RSS/Atom directes (ETag / If-Modified-Since / 304)
3. Canaux publics Telegram OSINT (t.me/s/{handle})
4. Web Feeds : Scraper virtuel pour sites institutionnels/ministériels sans RSS
5. Décodeur Google News Fbv4je JSON strict (/articles/ et /read/) + Bouclier Anti-Consent RGPD
6. Déduplication canonique unifiée (URL nettoyée sans UTM + empreinte titre normalisée)
7. Pertinence multilingue Unicode (FR/EN/AR/AM/SO) + Moteur de règles SDAT + Alertes asynchrones
"""

import asyncio
import base64
import email.utils
import json
import logging
import re
import sqlite3
import time
import urllib.parse
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional, Tuple

import feedparser
import trafilatura
import warnings
from bs4 import BeautifulSoup, MarkupResemblesLocatorWarning

warnings.filterwarnings("ignore", category=MarkupResemblesLocatorWarning)

from app.core.config import get_settings
from app.core.security import (
    DEFAULT_USER_AGENT,
    PayloadTooLargeError,
    SSRFError,
    normalize_http_url,
    safe_fetch,
    sanitize_safe_href,
)
from app.database import get_db_connection, get_priority_tag_ids, utc_now_iso, utc_offset_iso
from app.entity_engine import detect_article_entities
from app.services.dedup import compute_title_fingerprint, compute_url_hash, normalize_title_for_dedup
from app.services.cti_engine import extract_and_store_article_iocs_sync
from app.services.geo_engine import detect_article_geolocations
from app.services.web_feed_scraper import scrape_web_feed
from app.services.youtube_collector import fetch_youtube_channel_videos

logger = logging.getLogger("openveille.collector")

ENRICH_SEMAPHORE = asyncio.Semaphore(6)
GOOGLE_CONSENT_COOKIES = {
    "SOCS": "CAISHAgCEhJnd3NfMjAyNDA4MTUtMF9SQzIaAmZyIAEaBgiA-uC1Bg",
    "CONSENT": "YES+cb.20240815-0-RC2.fr+FX+111",
}

FALLBACK_IMAGES: Dict[str, str] = {
    "djibouti": "https://images.unsplash.com/photo-1580674285054-bed31e145f59?auto=format&fit=crop&w=800&q=80",
    "mer rouge": "https://images.unsplash.com/photo-1559128010-7c1ad6e8b6a9?auto=format&fit=crop&w=800&q=80",
    "houthis": "https://images.unsplash.com/photo-1559128010-7c1ad6e8b6a9?auto=format&fit=crop&w=800&q=80",
    "somalie": "https://images.unsplash.com/photo-1523805009345-7448845a9e53?auto=format&fit=crop&w=800&q=80",
    "somaliland": "https://images.unsplash.com/photo-1523805009345-7448845a9e53?auto=format&fit=crop&w=800&q=80",
    "éthiopie": "https://images.unsplash.com/photo-1547471080-7cc2caa01a7e?auto=format&fit=crop&w=800&q=80",
    "érythrée": "https://images.unsplash.com/photo-1519074069444-1ba4fff66d16?auto=format&fit=crop&w=800&q=80",
    "yémen": "https://images.unsplash.com/photo-1548013146-72479768bada?auto=format&fit=crop&w=800&q=80",
    "corne": "https://images.unsplash.com/photo-1489392191049-fc10c97e64b6?auto=format&fit=crop&w=800&q=80",
    "default": "https://images.unsplash.com/photo-1451187580459-43490279c0fa?auto=format&fit=crop&w=800&q=80",
}

EDITION_LOCALES = {
    "FR:fr": {"hl": "fr", "gl": "FR", "ceid": "FR:fr"},
    "ET:en": {"hl": "en", "gl": "ET", "ceid": "ET:en"},
    "KE:en": {"hl": "en", "gl": "KE", "ceid": "KE:en"},
    "SA:ar": {"hl": "ar", "gl": "SA", "ceid": "SA:ar"},
    "AE:ar": {"hl": "ar", "gl": "AE", "ceid": "AE:ar"},
    "US:en": {"hl": "en", "gl": "US", "ceid": "US:en"},
}

KEYWORD_MULTI_QUERIES: Dict[str, List[Tuple[str, str]]] = {
    "djibouti": [
        ("Djibouti", "FR:fr"),
        ("Djibouti", "US:en"),
        ("Djibouti port OR Doraleh OR Damerjog", "US:en"),
        ("Djibouti diplomatie OR gouvernement OR Guelleh", "FR:fr"),
        ("Djibouti base OR Lemonnier OR military", "US:en"),
        ("جيبوتي", "SA:ar"),
        ("Djibouti", "ET:en"),
    ],
    "éthiopie": [
        ("Éthiopie", "FR:fr"),
        ("Ethiopia", "ET:en"),
        ("Ethiopia Tigray Amhara Fano", "US:en"),
        ("إثيوبيا", "SA:ar"),
    ],
    "ethiopie": [
        ("Éthiopie", "FR:fr"),
        ("Ethiopia", "ET:en"),
        ("Ethiopia Tigray Amhara", "US:en"),
        ("إثيوبيا", "SA:ar"),
    ],
    "érythrée": [
        ("Érythrée", "FR:fr"),
        ("Eritrea Asmara Afwerki", "US:en"),
        ("Eritrea Ethiopia Red Sea", "ET:en"),
        ("إريتريا", "SA:ar"),
    ],
    "erythree": [
        ("Érythrée", "FR:fr"),
        ("Eritrea Asmara", "US:en"),
        ("إريتريا", "SA:ar"),
    ],
    "eritrea": [
        ("Eritrea Asmara", "US:en"),
        ("Érythrée", "FR:fr"),
        ("إريتريا", "SA:ar"),
    ],
    "somalie": [
        ("Somalie", "FR:fr"),
        ("Somalia Mogadishu Al-Shabaab", "US:en"),
        ("Somalia", "KE:en"),
        ("الصومال", "SA:ar"),
    ],
    "somaliland": [
        ("Somaliland", "FR:fr"),
        ("Somaliland Hargeisa Berbera", "US:en"),
        ("أرض الصومال", "SA:ar"),
    ],
    "yémen": [
        ("Yémen", "FR:fr"),
        ("Yemen conflict Sanaa Aden", "US:en"),
        ("اليمن", "SA:ar"),
    ],
    "houthis / mer rouge": [
        ("Houthis Mer Rouge", "FR:fr"),
        ("Houthi Red Sea Bab-el-Mandeb", "US:en"),
        ("الحوثيون البحر الأحمر", "SA:ar"),
    ],
    "corne de l'afrique": [
        ("Corne de l'Afrique", "FR:fr"),
        ("Horn of Africa IGAD", "US:en"),
        ("القرن الأفريقي", "SA:ar"),
    ],
    "al-shabaab / terrorisme": [
        ("Al-Shabaab Somalia attack", "US:en"),
        ("Al-Chabab Somalie attentat", "FR:fr"),
        ("AQPA Yemen terrorisme", "FR:fr"),
        ("حركة الشباب الصومال", "SA:ar"),
    ],
}

# Alias multilingues complets (FR/EN/AR/AM/SO) avec matching par frontières Unicode (zéro faux positif)
KEYWORD_ALIASES: Dict[str, List[str]] = {
    "djibouti": [
        "djibouti", "djiboutien", "djiboutienne", "djiboutian", "doraleh", "damerjog",
        "guelleh", "tadjourah", "obock", "ali-sabieh", "dikhil", "lemonnier", "dpfza", "sgtd",
        "جيبوتي", "دوراليه", "جيله", "jabuuti", "ጅቡቲ",
    ],
    "éthiopie": [
        "éthiopie", "ethiopie", "ethiopia", "ethiopian", "addis-abeba", "addis ababa",
        "abiy ahmed", "tigré", "tigray", "amhara", "oromia", "fano", "tplf", "gerd",
        "إثيوبيا", "أديس أبابا", "تيغراي", "ኢትዮጵያ", "አዲስ አበባ", "itoobiya",
    ],
    "ethiopie": [
        "éthiopie", "ethiopie", "ethiopia", "ethiopian", "addis-abeba", "addis ababa",
        "abiy ahmed", "tigray", "amhara", "إثيوبيا", "ኢትዮጵያ",
    ],
    "érythrée": [
        "érythrée", "erythree", "eritrea", "eritrean", "asmara", "assab", "massawa",
        "afwerki", "shabait", "إريتريا", "أسمرة", "ኤርትራ", "አስመራ",
    ],
    "erythree": [
        "érythrée", "erythree", "eritrea", "asmara", "assab", "afwerki", "إريتريا", "ኤርትራ",
    ],
    "somalie": [
        "somalie", "somalia", "somali", "mogadiscio", "mogadishu", "puntland", "jubaland",
        "kismayo", "baidoa", "bosaso", "garowe", "aussom", "atmis", "hassan sheikh",
        "الصومال", "مقديشو", "soomaaliya", "muqdisho", "ሶማሊያ",
    ],
    "somaliland": [
        "somaliland", "hargeisa", "berbera", "burao", "borama", "las anod",
        "أرض الصومال", "هرجيسا", "بربرة", "soomaaliland",
    ],
    "yémen": [
        "yémen", "yemen", "yemeni", "sanaa", "aden", "marib", "taïz", "taiz",
        "hodeïda", "hodeidah", "hadramaout", "hadhramaut", "socotra", "al-masirah",
        "اليمن", "صنعاء", "عدن", "الحديدة", "مأرب",
    ],
    "houthis / mer rouge": [
        "houthi", "houthis", "ansar allah", "ansarallah", "mer rouge", "red sea",
        "bab-el-mandeb", "bab el mandeb", "bab al-mandab", "mandab", "aspides",
        "golfe d'aden", "gulf of aden", "yahya saree",
        "الحوثي", "الحوثيون", "أنصار الله", "البحر الأحمر", "باب المندب", "خليج عدن",
    ],
    "corne de l'afrique": [
        "corne de l'afrique", "horn of africa", "igad", "afrique de l'est", "east africa",
        "djibouti", "ethiopia", "éthiopie", "somalia", "somalie", "eritrea", "érythrée", "somaliland",
        "القرن الأفريقي", "إيغاد",
    ],
    "al-shabaab / terrorisme": [
        "al-shabaab", "al-chabab", "al-shabab", "shabaab", "aqpa", "aqap",
        "al-qaïda", "al-qaeda", "daech", "isis-somalia", "terrorisme", "terrorism", "jihadist", "djihadiste",
        "حركة الشباب", "القاعدة", "إرهاب", "داعش",
    ],
}

# Flux régionaux spécialisés (sans flux purement maritimes/UKMTO)
SPECIALIZED_REGIONAL_FEEDS = [
    {"name": "RFI Afrique", "url": "https://www.rfi.fr/fr/afrique/rss"},
    {"name": "Africanews (FR)", "url": "https://fr.africanews.com/feed/rss"},
    {"name": "BBC News Africa", "url": "https://feeds.bbci.co.uk/news/world/africa/rss.xml"},
    {"name": "Al Jazeera English", "url": "https://www.aljazeera.com/xml/rss/all.xml"},
]

GDELT_QUERY_MAP: Dict[str, str] = {
    "djibouti": "(Djibouti OR Djiboutian OR Guelleh OR Doraleh)",
    "éthiopie": "(Ethiopia OR Ethiopian OR Addis OR Tigray OR Amhara)",
    "ethiopie": "(Ethiopia OR Ethiopian OR Addis OR Tigray)",
    "érythrée": "(Eritrea OR Eritrean OR Asmara OR Assab)",
    "erythree": "(Eritrea OR Eritrean OR Asmara OR Assab)",
    "eritrea": "(Eritrea OR Eritrean OR Asmara OR Assab)",
    "somalie": "(Somalia OR Somalie OR Mogadishu OR Puntland)",
    "somaliland": "(Somaliland OR Hargeisa OR Berbera)",
    "yémen": "(Yemen OR Yemeni OR Sanaa OR Aden OR Hodeidah)",
    "houthis / mer rouge": '(Houthi OR Houthis OR "Red Sea" OR Mandeb)',
    "corne de l'afrique": '("Horn of Africa" OR IGAD)',
    "al-shabaab / terrorisme": "(Al-Shabaab OR Shabaab OR Terrorism OR AQAP)",
}

_gdelt_lock = asyncio.Lock()
_last_gdelt_call = 0.0


class GenericFeedEntry(dict):
    """Entrée normalisée compatible avec les accès attributaires/dictionnaire de feedparser."""

    def __init__(
        self,
        title: str,
        link: str,
        summary: str = "",
        source_name: str = "Presse",
        published_iso: Optional[str] = None,
        image_url: Optional[str] = None,
        engine: str = "direct",
    ):
        super().__init__(
            title=title,
            link=link,
            summary=summary,
            published=published_iso or utc_now_iso(),
        )
        self.title = title
        self.link = link
        self.summary = summary
        self.news_source = source_name
        self.news_image = image_url
        self.published = published_iso or utc_now_iso()
        self._openveille_engine = engine


# Alias rétrocompatibles
YahooEntry = GenericFeedEntry
GdeltEntry = GenericFeedEntry
TelegramEntry = GenericFeedEntry


def get_feed_headers() -> Dict[str, str]:
    return {
        "User-Agent": DEFAULT_USER_AGENT,
        "Accept": "application/rss+xml, application/atom+xml, application/xml, text/xml;q=0.9, */*;q=0.8",
        "Accept-Language": "fr-FR,fr;q=0.9,en-US;q=0.8,ar;q=0.7",
    }


def get_fallback_image(keyword: str, category: str = "") -> str:
    combined = f"{keyword or ''} {category or ''}".casefold()
    for key, url in FALLBACK_IMAGES.items():
        if key != "default" and key in combined:
            return url
    return FALLBACK_IMAGES["default"]


def calculate_reading_time(text: str) -> int:
    words = len((text or "").split())
    return max(1, round(words / 200))


def normalize_text_fingerprint(title: str, source_name: str = "") -> str:
    """Délègue au service unifié de déduplication (indépendant des variations de source)."""
    return compute_title_fingerprint(title, source_name)


def clean_html_summary(raw_html: Optional[str]) -> str:
    """
    Nettoie un résumé RSS HTML tout en PRÉSERVANT le texte des liens `<a>` (via `.unwrap()` au lieu de `.extract()`).
    Corrige la perte des résumés Google News et des mots hyperliés.
    """
    if not raw_html:
        return ""
    soup = BeautifulSoup(raw_html, "html.parser")
    for tag in soup.find_all(["script", "style", "iframe", "noscript"]):
        tag.decompose()
    for a in soup.find_all("a"):
        a.unwrap()
    text = re.sub(r"\s+", " ", soup.get_text(" ", strip=True)).strip()
    return text[:650]


def is_garbage_content(text: Optional[str]) -> bool:
    """Filtre sémantique anti-pollution (bannières RGPD Google, captchas Cloudflare, pages vides)."""
    if not text or len(text.strip()) < 60:
        return True
    low = text.strip().lower()
    # Vérifier uniquement les signaux forts de blocage/consentement (évite faux positifs sur longs articles)
    if len(low) < 900:
        hard_markers = (
            "avant d'accéder à google",
            "before you continue to google",
            "consent.google.com",
            "just a moment...",
            "checking your browser before accessing",
            "verify you are human",
            "enable javascript and cookies to continue",
            "access denied",
            "403 forbidden",
            "please complete the security check",
            "g-recaptcha",
            "cloudflare ray id",
        )
        if any(m in low for m in hard_markers):
            return True
    else:
        if "avant d'accéder à google" in low[:350] or "before you continue to google" in low[:350]:
            return True
    return False


def parse_relative_time_str(time_str: str) -> str:
    """
    Parse une date relative FR/EN (ex: 'il y a 3 heures', '2 days ago', '45m', '2 weeks ago')
    avec frontières de mots strictes (évite de confondre '12 décembre' avec '12 jours').
    """
    now = datetime.now(timezone.utc).replace(microsecond=0)
    if not time_str:
        return now.isoformat()

    s = time_str.strip().lower()
    patterns = [
        (r"\b(\d+)\s*(?:min|minute|minutes|m)\b", "minutes"),
        (r"\b(\d+)\s*(?:h|hr|hrs|hour|hours|heure|heures)\b", "hours"),
        (r"\b(\d+)\s*(?:j|d|jour|jours|day|days)\b", "days"),
        (r"\b(\d+)\s*(?:sem|semaine|semaines|wk|week|weeks)\b", "weeks"),
        (r"\b(\d+)\s*(?:mois|month|months)\b", "months"),
    ]
    for pat, unit in patterns:
        m = re.search(pat, s)
        if m:
            val = int(m.group(1))
            if unit == "minutes":
                return (now - timedelta(minutes=val)).isoformat()
            if unit == "hours":
                return (now - timedelta(hours=val)).isoformat()
            if unit == "days":
                return (now - timedelta(days=val)).isoformat()
            if unit == "weeks":
                return (now - timedelta(weeks=val)).isoformat()
            if unit == "months":
                return (now - timedelta(days=val * 30)).isoformat()

    if "hier" in s or "yesterday" in s:
        return (now - timedelta(days=1)).isoformat()

    return now.isoformat()


def parse_published_date(entry: Any) -> str:
    """
    Extrait la date de publication (RSS pubDate ou Atom updated) et la normalise STRICTEMENT
    en ISO-8601 UTC sans microsecondes (`YYYY-MM-DDTHH:MM:SS+00:00`).
    """
    try:
        for attr in ("published_parsed", "updated_parsed"):
            parsed_struct = entry.get(attr) if isinstance(entry, dict) else getattr(entry, attr, None)
            if parsed_struct:
                dt = datetime(*parsed_struct[:6], tzinfo=timezone.utc)
                return dt.replace(microsecond=0).isoformat()

        for attr in ("published", "updated"):
            raw_str = entry.get(attr) if isinstance(entry, dict) else getattr(entry, attr, None)
            if raw_str and isinstance(raw_str, str):
                raw_clean = raw_str.strip()
                # Format ISO-8601
                if re.match(r"^\d{4}-\d{2}-\d{2}[T ]", raw_clean):
                    iso_cand = raw_clean.replace("Z", "+00:00").replace(" ", "T")
                    try:
                        dt = datetime.fromisoformat(iso_cand)
                        if dt.tzinfo is None:
                            dt = dt.replace(tzinfo=timezone.utc)
                        return dt.astimezone(timezone.utc).replace(microsecond=0).isoformat()
                    except ValueError:
                        pass
                # Format RFC 2822
                try:
                    dt = email.utils.parsedate_to_datetime(raw_clean)
                    if dt.tzinfo is None:
                        dt = dt.replace(tzinfo=timezone.utc)
                    return dt.astimezone(timezone.utc).replace(microsecond=0).isoformat()
                except Exception:
                    pass
                # Format GDELT YYYYMMDDTHHMMSSZ
                m_gdelt = re.match(r"^(\d{4})(\d{2})(\d{2})T(\d{2})(\d{2})(\d{2})Z?$", raw_clean)
                if m_gdelt:
                    dt = datetime(*[int(x) for x in m_gdelt.groups()], tzinfo=timezone.utc)
                    return dt.isoformat()
    except Exception:
        pass
    return utc_now_iso()


def _unwrap_aggregator_redirect(url: str) -> str:
    """Dépaquette instantanément les redirections consent.google.com et bing.com/news/apiclick."""
    if not url:
        return ""
    try:
        parsed = urllib.parse.urlparse(url)
        host = (parsed.hostname or "").lower()
        qs = urllib.parse.parse_qs(parsed.query)

        if "consent.google.com" in host and "continue" in qs:
            return sanitize_safe_href(qs["continue"][0]) or url
        if "bing.com" in host and "apiclick" in parsed.path and "url" in qs:
            return sanitize_safe_href(qs["url"][0]) or url
        if "google." in host and parsed.path == "/url" and ("url" in qs or "q" in qs):
            cand = (qs.get("url") or qs.get("q") or [""])[0]
            return sanitize_safe_href(cand) or url
    except Exception:
        pass
    return url


def _extract_url_from_batchexecute_response(resp_text: str) -> Optional[str]:
    """
    Parse proprement l'enveloppe JSON Google batchexecute (Fbv4je / garturlres)
    pour éviter la troncature des caractères échappés \\u0026 (&) et \\u003d (=).
    """
    if not resp_text:
        return None
    for line in resp_text.splitlines():
        line = line.strip()
        if not line.startswith("["):
            continue
        try:
            outer = json.loads(line)
        except json.JSONDecodeError:
            continue
        if not isinstance(outer, list):
            continue
        for item in outer:
            if not isinstance(item, list) or len(item) < 3:
                continue
            if item[0] == "wrb.fr" and item[1] == "Fbv4je" and isinstance(item[2], str):
                try:
                    inner = json.loads(item[2])
                    if isinstance(inner, list) and len(inner) >= 2 and isinstance(inner[1], str):
                        cand = inner[1].strip()
                        if cand.startswith(("http://", "https://")) and "news.google.com" not in cand:
                            return cand
                except json.JSONDecodeError:
                    continue
    return None


async def decode_google_news_url(url: str, timeout: float = 6.0) -> str:
    """
    Décode une URL Google News (`/articles/...` ou `/read/...`) vers l'URL éditeur réelle :
    1. Tokens legacy `CBMi...` (Base64 URL-safe)
    2. Tokens modernes `AU_yqL...` (RPC batchexecute Fbv4je avec parsing JSON strict)
    """
    if not url or "news.google.com" not in url:
        return url

    m_tok = re.search(r"/(?:articles|read)/([A-Za-z0-9_-]+)", url)
    if not m_tok:
        return url
    token = m_tok.group(1)

    # 1. Décodage Base64 direct (ancien format CBMi)
    try:
        padded = token + "=" * ((4 - len(token) % 4) % 4)
        decoded_bytes = base64.urlsafe_b64decode(padded)
        decoded_str = decoded_bytes.decode("latin-1", errors="ignore")
        # Le préfixe protobuf peut être suivi d'octets de contrôle ou 0xd2/0x01
        m_url = re.search(r"(https?://[A-Za-z0-9\-._~:/?#\[\]@!$&'()*+,;=%]+)", decoded_str)
        if m_url:
            cand = m_url.group(1)
            if "news.google.com" not in cand and "google.com" not in cand and len(cand) > 15:
                return cand
    except Exception:
        pass

    # 2. RPC batchexecute Fbv4je (format AU_yqL...) via safe_fetch
    try:
        page_url = f"https://news.google.com/rss/articles/{token}"
        r1 = await safe_fetch(
            page_url,
            headers={"Accept": "text/html,application/xhtml+xml"},
            cookies=GOOGLE_CONSENT_COOKIES,
            timeout=timeout,
            max_bytes=2 * 1024 * 1024,
        )
        if r1.status_code != 200:
            return url

        def _extract_sig(html_doc: str) -> Tuple[Optional[str], Optional[str]]:
            soup = BeautifulSoup(html_doc, "html.parser")
            node = soup.select_one("c-wiz > div[jscontroller]") or soup.find(attrs={"data-n-a-sg": True})
            if not node:
                return None, None
            return node.get("data-n-a-ts"), node.get("data-n-a-sg")

        ts, sg = await asyncio.to_thread(_extract_sig, r1.text)
        if not ts or not sg:
            return url

        # Construction JSON stricte (zéro f-string fragile)
        gart_payload = [
            "garturlreq",
            [["fr", "FR", ["FINANCE_TOP_INDICES", "WEB_TEST_1_0_0"], None, None, 1, 1, "FR:fr", None, 180, None, None, None, None, None, 0, None, None, [1608992183, 723341000]], "fr", "FR", 1, [2, 3, 4, 8], 1, 0, "655000234", 0, 0, None, 0],
            token,
            int(ts) if str(ts).isdigit() else ts,
            sg,
        ]
        f_req = json.dumps([[["Fbv4je", json.dumps(gart_payload), None, "generic"]]])

        r2 = await safe_fetch(
            "https://news.google.com/_/DotsSplashUi/data/batchexecute",
            method="POST",
            headers={"Content-Type": "application/x-www-form-urlencoded;charset=UTF-8"},
            cookies=GOOGLE_CONSENT_COOKIES,
            data={"f.req": f_req},
            timeout=timeout,
            max_bytes=1 * 1024 * 1024,
        )
        if r2.status_code == 200:
            decoded_url = _extract_url_from_batchexecute_response(r2.text)
            if decoded_url:
                return decoded_url
    except Exception as exc:
        logger.debug(f"Décodage Fbv4je échoué pour {token[:20]}: {exc}")

    return url


def _extract_text_and_image_sync(html_text: str, final_url: str) -> Tuple[str, Optional[str]]:
    """Exécute BeautifulSoup + Trafilatura dans un thread séparé (ne bloque jamais l'event-loop)."""
    image_url: Optional[str] = None
    try:
        soup = BeautifulSoup(html_text, "html.parser")
        for prop in ("og:image", "twitter:image", "twitter:image:src"):
            meta = soup.find("meta", property=prop) or soup.find("meta", attrs={"name": prop})
            if meta and meta.get("content"):
                cand = urllib.parse.urljoin(final_url, str(meta["content"]).strip())
                safe = sanitize_safe_href(cand)
                if safe != "#" and "google" not in safe.lower():
                    image_url = safe
                    break
    except Exception:
        pass

    extracted = ""
    try:
        res = trafilatura.extract(
            html_text,
            url=final_url,
            include_comments=False,
            include_tables=False,
            output_format="txt",
        )
        if res and not is_garbage_content(res):
            extracted = res.strip()
    except Exception:
        pass

    return extracted, image_url


async def enrich_article(
    url: str,
    rss_summary: str,
    default_image: str,
) -> Tuple[str, Optional[str], Optional[str], int]:
    """
    Enrichit une dépêche de façon asynchrone, bornée et sécurisée (Anti-SSRF + TLS + no event-loop block).
    Retourne `(content_clean, image_url, final_url, reading_time_min)`.
    """
    clean_summary = clean_html_summary(rss_summary)
    target_url = _unwrap_aggregator_redirect(url)

    if "news.google.com" in target_url:
        target_url = await decode_google_news_url(target_url)

    final_url = target_url
    extracted_text = ""
    image_url: Optional[str] = None

    try:
        async with ENRICH_SEMAPHORE:
            res = await safe_fetch(
                target_url,
                headers={"Accept": "text/html,application/xhtml+xml;q=0.9,*/*;q=0.8"},
                cookies=GOOGLE_CONSENT_COOKIES if "google." in target_url else None,
                timeout=10.0,
                use_curl_fallback=True,
            )

        final_url = _unwrap_aggregator_redirect(res.url)
        if "consent.google.com" not in final_url.lower() and res.status_code == 200 and res.content:
            extracted_text, image_url = await asyncio.to_thread(
                _extract_text_and_image_sync, res.text, final_url
            )
    except (SSRFError, PayloadTooLargeError) as exc:
        logger.warning(f"[SEC] Enrichissement bloqué pour {target_url[:80]}: {exc}")
    except Exception as exc:
        logger.debug(f"Enrichissement ignoré pour {target_url[:80]}: {exc}")

    best_content = extracted_text if len(extracted_text) >= max(120, len(clean_summary)) else clean_summary
    best_image = image_url or default_image
    reading_time = calculate_reading_time(best_content)
    return best_content, best_image, final_url, reading_time


def is_valid_article(title: str, url: str = "", source_name: str = "") -> bool:
    """Élimine les faux articles, fragments vidéos tronqués et titres vides."""
    if not title or len(title.strip()) < 12:
        return False
    t_low = title.strip().lower()
    bad_patterns = (
        r"^-\s*-?$",
        r"tf1\+",
        r"tf1\.fr",
        r"replay\s+vidéo",
        r"^avant d'accéder à google",
        r"^before you continue to google",
        r"^just a moment",
        r"^access denied$",
    )
    if any(re.search(pat, t_low) for pat in bad_patterns):
        return False
    if url and sanitize_safe_href(url) == "#":
        return False
    return True


def _term_matches_boundary(term: str, text: str) -> bool:
    """Matching insensible à la casse avec frontières de mots Unicode (?<!\\w)...(?!\\w)."""
    if not term or not text:
        return False
    escaped = re.escape(term.strip())
    return bool(re.search(rf"(?<!\w){escaped}(?!\w)", text, re.IGNORECASE | re.UNICODE))


def is_relevant_to_keyword(title: str, summary: str, content: str, term: str) -> bool:
    """
    Vérifie la pertinence multilingue (FR/EN/AR/AM/SO) avec frontières Unicode.
    Corrige le rejet des 100 % d'articles arabes et les faux positifs sous-chaînes (arta/partage, igad/brigade).
    """
    if not term or not term.strip():
        return True

    full_text = f"{title or ''} {summary or ''} {(content or '')[:600]}"
    key = term.strip().casefold()

    aliases = KEYWORD_ALIASES.get(key)
    if aliases:
        return any(_term_matches_boundary(alias, full_text) for alias in aliases)

    # Fallback générique multilingue sur les mots significatifs du terme (supporte Latin, Arabe, Amharique)
    words = [w for w in re.findall(r"[\w\u00C0-\u024F\u0600-\u06FF\u1200-\u137F]{3,}", term, re.UNICODE)]
    if not words:
        return True
    return any(_term_matches_boundary(w, full_text) for w in words)


def apply_rules_to_article(
    conn: sqlite3.Connection,
    article_id: int,
    title: str,
    summary: str,
    content_clean: str,
    source_name: str,
    keyword_term: str = "",
    active_rules: Optional[List[Dict[str, Any]]] = None,
    pending_notifications: Optional[List[Dict[str, Any]]] = None,
    article_url: str = "",
) -> bool:
    """
    Évalue les règles SDAT sur une dépêche.
    - Retourne `False` si une règle d'exclusion supprime l'article (avant tout envoi de notification !)
    - N'effectue AUCUN appel HTTP bloquant : empile les alertes dans `pending_notifications`
      pour diffusion asynchrone hors transaction SQLite.
    """
    if active_rules is None:
        active_rules = [
            dict(r)
            for r in conn.execute(
                "SELECT id, name, conditions_json, actions_json FROM rules WHERE is_active = 1"
            ).fetchall()
        ]
    if not active_rules:
        return True

    prio_tag_ids = set(get_priority_tag_ids(conn))
    title_txt = title or ""
    headline_txt = f"{title_txt} {(summary or '')[:350]}"
    full_txt = f"{title_txt} {summary or ''} {content_clean or ''}"
    src_l = (source_name or "").lower()

    matched_rules: List[Tuple[Dict[str, Any], List[Dict[str, Any]], str]] = []

    for rule in active_rules:
        try:
            cond = json.loads(rule["conditions_json"] or "{}")
            actions = json.loads(rule["actions_json"] or "[]")
        except Exception:
            continue

        scope = (cond.get("scope") or "headline").lower()
        target_text = title_txt if scope == "title_only" else (full_txt if scope == "full" else headline_txt)

        # 1. Filtre source optionnel
        req_source = (cond.get("source") or "").strip().lower()
        if req_source and req_source not in src_l:
            continue

        # 2. Exclusions (`none` / `exclude_keyword`)
        none_terms = cond.get("none") or cond.get("exclude_keyword") or []
        if isinstance(none_terms, str):
            none_terms = [t.strip() for t in none_terms.split(",") if t.strip()]
        if any(_term_matches_boundary(t, target_text) for t in none_terms if t):
            continue

        # 3. Termes principaux (`any` / `keyword` / `title_contains`)
        any_terms = cond.get("any") or cond.get("keyword") or cond.get("title_contains") or []
        if isinstance(any_terms, str):
            any_terms = [t.strip() for t in any_terms.split(",") if t.strip()]

        matched_term = ""
        if any_terms:
            search_in = title_txt if cond.get("title_contains") else target_text
            for t in any_terms:
                if t and _term_matches_boundary(t, search_in):
                    matched_term = t
                    break
            if not matched_term:
                continue

        # 4. Double verrou optionnel (`require_any`)
        req_any = cond.get("require_any") or []
        if isinstance(req_any, str):
            req_any = [t.strip() for t in req_any.split(",") if t.strip()]
        if req_any and not any(_term_matches_boundary(t, target_text) for t in req_any if t):
            continue

        matched_rules.append((rule, actions, matched_term))

    # Vérifier d'abord si une règle exclut/supprime la dépêche (prioritaire sur alertes/tags)
    for rule, actions, _ in matched_rules:
        if any((a.get("action") or "").lower() in ("exclude", "mute", "delete") for a in actions):
            conn.execute("UPDATE rules SET hit_count = hit_count + 1 WHERE id = ?", (rule["id"],))
            conn.execute("DELETE FROM articles WHERE id = ?", (article_id,))
            return False

    # Exécuter les autres actions (tags, bookmark, mark_read, file d'alertes asynchrones)
    for rule, actions, matched_term in matched_rules:
        conn.execute("UPDATE rules SET hit_count = hit_count + 1 WHERE id = ?", (rule["id"],))
        for act in actions:
            atype = (act.get("action") or "").lower()
            if atype == "tag" and act.get("tag_id"):
                tid = int(act["tag_id"])
                conn.execute(
                    """
                    INSERT OR IGNORE INTO article_tags (article_id, tag_id, rule_id, matched_term)
                    VALUES (?, ?, ?, ?)
                    """,
                    (article_id, tid, rule["id"], matched_term or None),
                )
                if tid in prio_tag_ids and pending_notifications is not None:
                    pending_notifications.append({
                        "article_id": article_id,
                        "title": title_txt,
                        "source_name": source_name,
                        "url": article_url,
                        "rule_name": rule["name"],
                        "matched_term": matched_term,
                        "extra_webhook_url": act.get("webhook_url"),
                    })
            elif atype == "bookmark":
                conn.execute("UPDATE articles SET is_bookmarked = 1 WHERE id = ?", (article_id,))
            elif atype == "mark_read":
                conn.execute("UPDATE articles SET is_read = 1 WHERE id = ?", (article_id,))
            elif atype == "webhook" and act.get("webhook_url") and pending_notifications is not None:
                pending_notifications.append({
                    "article_id": article_id,
                    "title": title_txt,
                    "source_name": source_name,
                    "url": article_url,
                    "rule_name": rule["name"],
                    "matched_term": matched_term,
                    "extra_webhook_url": act["webhook_url"],
                })

    return True


async def _dispatch_pending_notifications(pending: List[Dict[str, Any]]) -> None:
    """Envoie les alertes prioritaires en asynchrone hors transaction SQLite."""
    if not pending:
        return
    try:
        from app.services.notifier import notify_priority_article

        for item in pending:
            try:
                await notify_priority_article(**item)
            except Exception as exc:
                logger.debug(f"Échec diffusion alerte #{item.get('article_id')}: {exc}")
    except Exception as exc:
        logger.debug(f"Notifier indisponible : {exc}")


async def parse_and_insert_feed_entries(
    entries: List[Any],
    keyword_id: Optional[int],
    keyword_term: str,
    category: str = "Géopolitique",
    source_id: Optional[int] = None,
    max_entries: int = 80,
    enforce_relevance: bool = True,
) -> int:
    """
    Filtre, dédoublonne (URL + canonical_url_hash + empreinte titre), enrichit en parallèle borné
    puis insère les nouvelles dépêches sans jamais tenir une transaction SQLite ouverte durant le réseau.
    """
    if not entries:
        return 0

    # Fenêtre 48 h pour la veille générique par mots-clés, mais 14 jours pour les sources abonnées directes
    # (indispensable pour hebdomadaires/institutionnels comme RTD, Addis Fortune, Awate, Somaliland Chronicle, CEP)
    cutoff_age = utc_offset_iso(days=14) if source_id is not None else utc_offset_iso(hours=48)
    cutoff_30d = utc_offset_iso(days=30)

    # 1. Lecture rapide des ensembles existants (connexion fermée immédiatement avant le réseau !)
    with get_db_connection() as conn:
        existing_guids = {
            r[0] for r in conn.execute("SELECT guid_hash FROM articles WHERE published_at >= ?", (cutoff_30d,)).fetchall()
        }
        existing_url_hashes = {
            r[0]
            for r in conn.execute(
                "SELECT canonical_url_hash FROM articles WHERE canonical_url_hash IS NOT NULL AND published_at >= ?",
                (cutoff_30d,),
            ).fetchall()
        }
        existing_fingerprints = {
            r[0]
            for r in conn.execute(
                "SELECT canonical_hash FROM articles WHERE canonical_hash IS NOT NULL AND published_at >= ?",
                (cutoff_30d,),
            ).fetchall()
        }
        active_rules = [
            dict(r)
            for r in conn.execute("SELECT id, name, conditions_json, actions_json FROM rules WHERE is_active = 1").fetchall()
        ]

    # 2. Pré-filtrage rapide en mémoire
    candidates = []
    batch_guids = set()
    batch_fps = set()

    for entry in entries:
        if len(candidates) >= max_entries:
            break
        title = (entry.get("title") if isinstance(entry, dict) else getattr(entry, "title", "")) or ""
        link = (entry.get("link") if isinstance(entry, dict) else getattr(entry, "link", "")) or ""
        title = title.strip()
        link = link.strip()
        if not title or not link or not is_valid_article(title, link):
            continue

        pub_iso = parse_published_date(entry)
        if pub_iso < cutoff_age:
            continue

        raw_summary = (entry.get("summary") if isinstance(entry, dict) else getattr(entry, "summary", "")) or ""
        clean_sum = clean_html_summary(raw_summary)
        if enforce_relevance and keyword_term and not is_relevant_to_keyword(title, clean_sum, "", keyword_term):
            continue

        # Extraction source
        src_obj = entry.get("source") if isinstance(entry, dict) else getattr(entry, "source", None)
        if hasattr(entry, "news_source") and getattr(entry, "news_source"):
            source_name = str(getattr(entry, "news_source")).strip()
        elif isinstance(src_obj, dict) and src_obj.get("title"):
            source_name = str(src_obj["title"]).strip()
        elif " - " in title and len(title.rsplit(" - ", 1)[1]) < 45:
            source_name = title.rsplit(" - ", 1)[1].strip()
        else:
            source_name = urllib.parse.urlparse(link).netloc.replace("www.", "") or "Presse"

        guid_hash = compute_url_hash(link)
        fp = compute_title_fingerprint(title, source_name)
        if guid_hash in existing_guids or guid_hash in existing_url_hashes or guid_hash in batch_guids:
            continue
        if fp in existing_fingerprints or fp in batch_fps:
            continue

        batch_guids.add(guid_hash)
        batch_fps.add(fp)
        engine = getattr(entry, "_openveille_engine", "google")
        pre_img = getattr(entry, "news_image", None)
        candidates.append({
            "title": title,
            "link": link,
            "summary": clean_sum,
            "source_name": source_name[:120],
            "published_at": pub_iso,
            "guid_hash": guid_hash,
            "fingerprint": fp,
            "engine": engine,
            "pre_img": pre_img,
        })

    if not candidates:
        return 0

    # 3. Enrichissement réseau parallèle borné (hors connexion SQLite)
    fallback_img = get_fallback_image(keyword_term, category)

    async def _enrich_one(cand: Dict[str, Any]) -> Dict[str, Any]:
        # Pour Telegram et YouTube, le texte/transcription et la miniature sont déjà complets
        if cand["engine"] in ("telegram", "youtube"):
            final_url = cand["link"]
            content_clean = cand["summary"]
            img_url = cand["pre_img"] or fallback_img
            read_min = calculate_reading_time(content_clean)
        else:
            content_clean, img_url, final_url, read_min = await enrich_article(
                cand["link"], cand["summary"], cand["pre_img"] or fallback_img
            )
            final_url = final_url or cand["link"]

        domain = urllib.parse.urlparse(final_url).netloc
        favicon = f"https://www.google.com/s2/favicons?domain={domain}&sz=32" if domain else ""
        entities_json = detect_article_entities(cand["title"], content_clean)
        geo_json = detect_article_geolocations(cand["title"], content_clean)
        cand.update({
            "final_url": final_url,
            "canonical_url_hash": compute_url_hash(final_url),
            "content_clean": content_clean,
            "image_url": img_url,
            "source_favicon": favicon,
            "reading_time_min": read_min,
            "entities_json": entities_json,
            "geo_json": geo_json,
        })
        return cand

    enriched = await asyncio.gather(*(_enrich_one(c) for c in candidates), return_exceptions=True)

    # 4. Insertion atomique en base + évaluation règles SDAT
    inserted = 0
    pending_notifications: List[Dict[str, Any]] = []
    inserted_for_cti: List[Tuple[int, str, str, str, str]] = []

    with get_db_connection() as conn:
        cursor = conn.cursor()
        for item in enriched:
            if isinstance(item, Exception):
                continue

            # Déduplication couche 4 sur l'URL finale résolue (après décodage Google News / redirections)
            dup = cursor.execute(
                "SELECT 1 FROM articles WHERE guid_hash = ? OR canonical_url_hash = ? OR canonical_hash = ? LIMIT 1",
                (item["guid_hash"], item["canonical_url_hash"], item["fingerprint"]),
            ).fetchone()
            if dup:
                continue

            try:
                cursor.execute(
                    """
                    INSERT INTO articles (
                        guid_hash, canonical_hash, canonical_url_hash, title, url, original_resolved_url,
                        source_name, source_favicon, published_at, summary, content_clean, image_url,
                        reading_time_min, keyword_id, keyword_term, source_id, engine,
                        detected_entities_json, geo_mentions_json
                    )
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        item["guid_hash"],
                        item["fingerprint"],
                        item["canonical_url_hash"],
                        item["title"],
                        item["final_url"],
                        item["final_url"] if item["final_url"] != item["link"] else None,
                        item["source_name"],
                        item["source_favicon"],
                        item["published_at"],
                        item["summary"] or item["content_clean"][:400],
                        item["content_clean"],
                        item["image_url"],
                        item["reading_time_min"],
                        keyword_id,
                        keyword_term,
                        source_id,
                        item["engine"],
                        item["entities_json"],
                        item.get("geo_json"),
                    ),
                )
                art_id = cursor.lastrowid
                kept = apply_rules_to_article(
                    conn,
                    article_id=art_id,
                    title=item["title"],
                    summary=item["summary"],
                    content_clean=item["content_clean"],
                    source_name=item["source_name"],
                    keyword_term=keyword_term,
                    active_rules=active_rules,
                    pending_notifications=pending_notifications,
                    article_url=item["final_url"],
                )
                if kept:
                    inserted += 1
                    inserted_for_cti.append((
                        int(art_id),
                        item["title"],
                        f"{item['summary'] or ''}\n{item['content_clean'] or ''}",
                        item["source_name"],
                        item["published_at"],
                    ))
            except sqlite3.IntegrityError:
                continue
        conn.commit()

    # Extraction CTI IOC déterministe hors transaction d'ingestion
    if inserted_for_cti:
        try:
            with get_db_connection() as cti_conn:
                for aid, atitle, abody, asrc, apub in inserted_for_cti:
                    extract_and_store_article_iocs_sync(aid, atitle, abody, asrc, apub, conn=cti_conn)
                cti_conn.commit()
        except Exception as exc:
            logger.debug(f"Extraction IOC post-ingestion ignorée : {exc}")

    if pending_notifications:
        asyncio.create_task(_dispatch_pending_notifications(pending_notifications))

    return inserted


async def fetch_rss_xml(url: str, timeout_sec: float = 10.0) -> Optional[str]:
    try:
        res = await safe_fetch(url, headers=get_feed_headers(), timeout=timeout_sec)
        if res.status_code == 200:
            return res.text
    except Exception as exc:
        logger.debug(f"fetch_rss_xml échoué ({url[:80]}): {exc}")
    return None


async def fetch_google_news_entries(term: str, language: str = "all") -> List[Any]:
    key = (term or "").strip().casefold()
    queries = KEYWORD_MULTI_QUERIES.get(key)
    if not queries:
        clean_q = term.replace(" / ", " OR ")
        if language == "fr":
            queries = [(clean_q, "FR:fr"), (clean_q, "US:en")]
        elif language == "ar":
            queries = [(clean_q, "SA:ar"), (clean_q, "US:en")]
        else:
            queries = [(clean_q, "FR:fr"), (clean_q, "US:en"), (clean_q, "ET:en")]

    entries: List[Any] = []
    seen_links = set()

    for q_text, locale_key in queries:
        loc = EDITION_LOCALES.get(locale_key, EDITION_LOCALES["US:en"])
        params = urllib.parse.urlencode({
            "q": f"{q_text} when:2d",
            "hl": loc["hl"],
            "gl": loc["gl"],
            "ceid": loc["ceid"],
        })
        url = f"https://news.google.com/rss/search?{params}"
        xml = await fetch_rss_xml(url, timeout_sec=10.0)
        if not xml:
            continue
        parsed = await asyncio.to_thread(feedparser.parse, xml)
        for e in parsed.entries:
            link = e.get("link")
            if link and link not in seen_links:
                seen_links.add(link)
                setattr(e, "_openveille_engine", "google")
                entries.append(e)
        await asyncio.sleep(0.15)  # Courtoisie anti-ban

    return entries


async def fetch_bing_news(term: str, language: str = "all") -> List[Any]:
    clean_q = (term or "").replace(" / ", " OR ").strip()
    markets = [("fr-FR", "fr")] if language == "fr" else [("fr-FR", "fr"), ("en-US", "en")]
    entries: List[Any] = []
    seen = set()

    for mkt, lang in markets:
        params = urllib.parse.urlencode({
            "q": clean_q,
            "format": "rss",
            "setmkt": mkt,
            "setlang": lang,
            "qft": 'interval="7"+sortbydate="1"',
        })
        url = f"https://www.bing.com/news/search?{params}"
        xml = await fetch_rss_xml(url, timeout_sec=10.0)
        if not xml:
            continue
        parsed = await asyncio.to_thread(feedparser.parse, xml)
        for e in parsed.entries:
            raw_link = e.get("link", "")
            unwrapped = _unwrap_aggregator_redirect(raw_link)
            if unwrapped and unwrapped not in seen:
                seen.add(unwrapped)
                e["link"] = unwrapped
                setattr(e, "_openveille_engine", "bing")
                entries.append(e)

    return entries


async def fetch_yahoo_news(term: str, language: str = "all") -> List[Any]:
    clean_q = (term or "").replace(" / ", " OR ").strip()
    encoded = urllib.parse.quote(clean_q)
    urls = (
        [f"https://fr.news.search.yahoo.com/search?p={encoded}"]
        if language == "fr"
        else [
            f"https://fr.news.search.yahoo.com/search?p={encoded}",
            f"https://uk.news.search.yahoo.com/search?p={encoded}",
        ]
    )

    def _parse_yahoo_html(html_doc: str) -> List[GenericFeedEntry]:
        out: List[GenericFeedEntry] = []
        soup = BeautifulSoup(html_doc, "html.parser")
        for card in soup.select("li.ov-a, div.NewsArticle, .dd.NewsArticle, #web div.dd"):
            heading = card.find("h4") or card.find("h3")
            link_el = (heading.find("a", href=True) if heading else None) or card.find("a", href=True)
            if not link_el:
                continue
            title = (heading.get_text(" ", strip=True) if heading else link_el.get_text(" ", strip=True)).strip()
            href = link_el["href"]
            if "/RU=" in href:
                m = re.search(r"/RU=([^/]+)/", href)
                if m:
                    href = urllib.parse.unquote(m.group(1))
            if sanitize_safe_href(href) == "#":
                continue
            src_el = card.select_one("span.s-source, span.source, .cite")
            src = src_el.get_text(strip=True) if src_el else "Presse"
            desc_el = card.select_one("p.s-desc, p.desc, div.compText")
            desc = desc_el.get_text(" ", strip=True) if desc_el else ""
            img_el = card.find("img")
            img = (img_el.get("src") or img_el.get("data-src")) if img_el else None
            tm_el = card.select_one("span.s-time, span.time")
            pub_iso = parse_relative_time_str(tm_el.get_text(strip=True) if tm_el else "")
            out.append(GenericFeedEntry(title, href, desc, src, pub_iso, img, engine="yahoo"))
        return out

    entries: List[Any] = []
    seen = set()
    for url in urls:
        try:
            res = await safe_fetch(url, timeout=10.0)
            if res.status_code == 200 and "guce.yahoo.com" not in res.url.lower():
                parsed_items = await asyncio.to_thread(_parse_yahoo_html, res.text)
                for it in parsed_items:
                    if it.link not in seen:
                        seen.add(it.link)
                        entries.append(it)
        except Exception as exc:
            logger.debug(f"Yahoo News ignoré ({url[:60]}): {exc}")
    return entries


async def fetch_gdelt_news(term: str, language: str = "all") -> List[GenericFeedEntry]:
    """Interroge GDELT Doc 2.0 en respectant strictement la cadence >= 6s (sans faux fallback Bing)."""
    global _last_gdelt_call
    key = (term or "").strip().casefold()
    query = GDELT_QUERY_MAP.get(key) or f'"{term.replace(" / ", " OR ")}"'
    params = urllib.parse.urlencode({
        "query": query,
        "mode": "ArtList",
        "maxrecords": "40",
        "timespan": "48h",
        "format": "json",
        "sort": "DateDesc",
    })
    url = f"https://api.gdeltproject.org/api/v2/doc/doc?{params}"

    async with _gdelt_lock:
        elapsed = time.monotonic() - _last_gdelt_call
        if elapsed < 6.0:
            await asyncio.sleep(6.0 - elapsed)
        _last_gdelt_call = time.monotonic()

        try:
            res = await safe_fetch(url, timeout=12.0)
            if res.status_code == 429 or "please limit requests" in res.text.lower():
                logger.debug(f"GDELT 429 pour '{term}', abandon propre de ce cycle.")
                return []
            if res.status_code != 200 or not res.content:
                return []
            data = json.loads(res.text)
        except Exception as exc:
            logger.debug(f"GDELT indisponible pour '{term}': {exc}")
            return []

    articles = data.get("articles") or []
    entries: List[GenericFeedEntry] = []
    for art in articles:
        title = (art.get("title") or "").strip()
        link = sanitize_safe_href(art.get("url") or "")
        if not title or link == "#":
            continue
        pub_iso = parse_published_date({"published": art.get("seendate", "")})
        src = (art.get("domain") or "GDELT").strip()
        img = sanitize_safe_href(art.get("socialimage") or "")
        entries.append(
            GenericFeedEntry(
                title=title,
                link=link,
                summary="",
                source_name=src,
                published_iso=pub_iso,
                image_url=img if img != "#" else None,
                engine="gdelt",
            )
        )
    return entries


async def scrape_telegram_channel(channel_handle: str) -> Tuple[List[GenericFeedEntry], Optional[str]]:
    """
    Scrape un canal public Telegram (`https://t.me/s/{handle}`) via `safe_fetch`.
    Retourne `(entries, error_msg)` pour que les erreurs remontent au coupe-circuit !
    """
    handle = re.sub(r"^https?://(?:t\.me|telegram\.me)/(?:s/)?", "", channel_handle.strip(), flags=re.I)
    handle = handle.lstrip("@").split("/")[0].split("?")[0]
    url = f"https://t.me/s/{handle}"

    try:
        res = await safe_fetch(url, timeout=12.0, use_curl_fallback=True)
        if res.status_code != 200:
            return [], f"Telegram HTTP {res.status_code}"
    except Exception as exc:
        return [], f"Erreur Telegram ({handle}): {exc}"

    def _parse_tg(html_doc: str) -> List[GenericFeedEntry]:
        soup = BeautifulSoup(html_doc, "html.parser")
        out: List[GenericFeedEntry] = []
        channel_title_el = soup.select_one(".tgme_channel_info_header_title")
        channel_name = channel_title_el.get_text(" ", strip=True) if channel_title_el else f"Telegram @{handle}"

        for msg in soup.select(".tgme_widget_message"):
            text_el = msg.select_one(".tgme_widget_message_text")
            if not text_el:
                continue
            body = text_el.get_text("\n", strip=True)
            if len(body) < 20:
                continue
            first_line = next((ln.strip() for ln in body.splitlines() if len(ln.strip()) >= 10), body[:140])
            title = first_line[:220]

            date_link = msg.select_one("a.tgme_widget_message_date")
            post_url = date_link["href"] if date_link and date_link.get("href") else url
            time_el = msg.select_one("time[datetime]")
            pub_iso = parse_published_date({"published": time_el["datetime"]}) if time_el and time_el.get("datetime") else utc_now_iso()

            img_url = None
            photo_el = msg.select_one("a.tgme_widget_message_photo_wrap")
            if photo_el and photo_el.get("style"):
                m_bg = re.search(r"url\(['\"]?(https?://[^'\")]+)['\"]?\)", photo_el["style"])
                if m_bg:
                    img_url = sanitize_safe_href(m_bg.group(1))
                    if img_url == "#":
                        img_url = None

            out.append(
                GenericFeedEntry(
                    title=title,
                    link=post_url,
                    summary=body[:1800],
                    source_name=channel_name,
                    published_iso=pub_iso,
                    image_url=img_url,
                    engine="telegram",
                )
            )
        return out

    entries = await asyncio.to_thread(_parse_tg, res.text)
    if not entries:
        return [], "Aucun message public extrait (canal privé ou sélecteur modifié)."
    return entries, None


async def fetch_all_engines_news(term: str, language: str = "all") -> List[Any]:
    results = await asyncio.gather(
        fetch_google_news_entries(term, language=language),
        fetch_bing_news(term, language=language),
        fetch_yahoo_news(term, language=language),
        fetch_gdelt_news(term, language=language),
        return_exceptions=True,
    )
    merged: List[Any] = []
    for r in results:
        if isinstance(r, list):
            merged.extend(r)
    return merged


async def sync_keyword(keyword_id: int, term: str, category: str, language: str = "all") -> int:
    entries = await fetch_all_engines_news(term, language=language)
    inserted = await parse_and_insert_feed_entries(
        entries,
        keyword_id=keyword_id,
        keyword_term=term,
        category=category,
        max_entries=80,
        enforce_relevance=True,
    )
    with get_db_connection() as conn:
        conn.execute("UPDATE keywords SET last_synced_at = ? WHERE id = ?", (utc_now_iso(), keyword_id))
        conn.commit()
    return inserted


async def sync_specialized_regional_feeds() -> int:
    """Polle par lot les 4 flux régionaux spécialisés avec attribution correcte (engine='rss_regional')."""
    with get_db_connection() as conn:
        active_kws = [
            dict(r)
            for r in conn.execute("SELECT id, term, category FROM keywords WHERE is_active = 1").fetchall()
        ]
    if not active_kws:
        return 0

    total_inserted = 0
    for feed_info in SPECIALIZED_REGIONAL_FEEDS:
        xml = await fetch_rss_xml(feed_info["url"], timeout_sec=10.0)
        if not xml:
            continue
        parsed = await asyncio.to_thread(feedparser.parse, xml)
        grouped_by_kw: Dict[int, Tuple[Dict[str, Any], List[Any]]] = {}

        for entry in parsed.entries[:35]:
            title = (entry.get("title") or "").strip()
            summary = clean_html_summary(entry.get("summary") or "")
            for kw in active_kws:
                if is_relevant_to_keyword(title, summary, "", kw["term"]):
                    setattr(entry, "_openveille_engine", "rss_regional")
                    setattr(entry, "news_source", feed_info["name"])
                    grouped_by_kw.setdefault(kw["id"], (kw, []))[1].append(entry)
                    break

        for kw_id, (kw_obj, kw_entries) in grouped_by_kw.items():
            total_inserted += await parse_and_insert_feed_entries(
                kw_entries,
                keyword_id=kw_id,
                keyword_term=kw_obj["term"],
                category=kw_obj["category"],
                max_entries=len(kw_entries),
                enforce_relevance=False,
            )

    return total_inserted


async def _auto_heal_rss_via_google_news(feed_url: str, site_url: Optional[str], source_name: str) -> List[Any]:
    """
    Auto-guérison RSS (V6.2) : lorsqu'un média régional bloque les flux directs (Cloudflare 403/520, 404, HTTP/2 reset),
    interroge proprement Google News `site:<domaine>` afin de maintenir la couverture Érythrée/Éthiopie/Somalie/Yémen.
    """
    candidate = (site_url or feed_url or "").strip()
    domain = (urllib.parse.urlparse(candidate).hostname or "").lower().removeprefix("www.")
    if not domain or "google.com" in domain or "t.me" in domain or "youtube.com" in domain:
        return []
    q = urllib.parse.quote(f"site:{domain}")
    gn_url = f"https://news.google.com/rss/search?q={q}&hl=en-US&gl=US&ceid=US:en"
    try:
        res = await safe_fetch(gn_url, headers=get_feed_headers(), timeout=12.0)
        if res.status_code != 200:
            return []
        parsed = await asyncio.to_thread(feedparser.parse, res.text)
        healed: List[Any] = []
        for e in parsed.entries[:20]:
            setattr(e, "_openveille_engine", "direct")
            setattr(e, "news_source", source_name)
            healed.append(e)
        return healed
    except Exception as exc:
        logger.debug(f"Auto-Heal Google News échoué pour {domain}: {exc}")
        return []


_AUTO_HEAL_ERROR_TOKENS = (
    "403",
    "404",
    "520",
    "521",
    "522",
    "502",
    "http/2",
    "curl: (92)",
    "curl: (56)",
    "curl: (28)",
    "timed out",
    "connection closed",
    "résolution dns",
    "pas un flux rss",
)
_HTTP_STATUS_EXTRACT_RE = re.compile(r"\bHTTP\s+([1-5]\d{2})\b", re.IGNORECASE)


async def _try_auto_repair_moved_rss(source_id: int, old_feed_url: str, site_url: Optional[str], source_name: str) -> Tuple[List[Any], Optional[str]]:
    """
    Auto-réparation permanente (Tier 1) : si un flux direct renvoie 404 ou du HTML,
    recherche la nouvelle URL RSS officielle du site et met à jour `sources.feed_url` en base.
    """
    target_site = (site_url or "").strip()
    if not target_site and old_feed_url:
        p = urllib.parse.urlparse(old_feed_url)
        if p.scheme and p.netloc:
            target_site = f"{p.scheme}://{p.netloc}/"
    if not target_site or "news.google.com" in target_site:
        return [], None

    try:
        from app.feed_engine import discover_feeds

        disc = await discover_feeds(target_site)
        if not disc.get("success"):
            return [], None
        for cand in disc.get("discovered_feeds") or []:
            cand_url = (cand.get("feed_url") or "").strip()
            if not cand_url or cand_url == old_feed_url or cand.get("type") == "google_news_mirror":
                continue
            r = await safe_fetch(cand_url, headers=get_feed_headers(), timeout=10.0, use_curl_fallback=True)
            if r.status_code != 200:
                continue
            parsed = await asyncio.to_thread(feedparser.parse, r.text)
            if parsed.entries:
                entries_out: List[Any] = []
                for e in parsed.entries[:30]:
                    setattr(e, "_openveille_engine", "direct")
                    setattr(e, "news_source", source_name)
                    entries_out.append(e)
                with get_db_connection() as conn:
                    exists = conn.execute(
                        "SELECT 1 FROM sources WHERE feed_url = ? AND id != ?",
                        (cand_url, source_id),
                    ).fetchone()
                    if not exists:
                        conn.execute(
                            "UPDATE sources SET feed_url = ?, etag = NULL, last_modified = NULL WHERE id = ?",
                            (cand_url, source_id),
                        )
                        conn.commit()
                logger.info(f"Auto-réparation RSS permanente pour « {source_name} » : {old_feed_url} -> {cand_url}")
                return entries_out, cand_url
    except Exception as exc:
        logger.debug(f"Auto-réparation RSS ignorée pour {source_name}: {exc}")
    return [], None


def _extract_http_status(error_text: Optional[str]) -> Optional[int]:
    if not error_text:
        return None
    m = _HTTP_STATUS_EXTRACT_RE.search(error_text)
    if m:
        try:
            return int(m.group(1))
        except ValueError:
            return None
    return None


def _record_source_health_event(
    conn: sqlite3.Connection,
    source_id: int,
    status: str,
    http_status: Optional[int],
    latency_ms: Optional[int],
    articles_added: int,
    detail: str,
) -> None:
    try:
        conn.execute(
            """
            INSERT INTO source_health_events (source_id, status, http_status, latency_ms, articles_added, detail, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (source_id, status, http_status, latency_ms, articles_added, (detail or "")[:300], utc_now_iso()),
        )
    except Exception as exc:
        logger.debug(f"Écriture source_health_events ignorée #{source_id}: {exc}")


async def poll_direct_source(source_id: int) -> Tuple[int, Optional[str]]:
    """
    Polle une source abonnée (RSS/Atom direct, Canal Telegram OSINT, YouTube ou Web Feed sans RSS).
    - Ne masque plus les erreurs via fallback silencieux
    - Respecte ETag / Last-Modified (HTTP 304)
    - Applique le coupe-circuit (>= 25 erreurs consécutives -> pause 6h)
    - Instrumente la santé complète (T2.3 : latence, HTTP status, Auto-Heal tracé, last_article_at)
    """
    with get_db_connection() as conn:
        row = conn.execute("SELECT * FROM sources WHERE id = ?", (source_id,)).fetchone()
        active_kws = [
            dict(r)
            for r in conn.execute("SELECT id, term, category FROM keywords WHERE is_active = 1").fetchall()
        ]
    if not row:
        return 0, "Source introuvable"

    src = dict(row)
    if not src["is_active"]:
        return 0, "Source désactivée"

    prev_health = (src.get("health_status") or "unknown").lower()

    # Coupe-circuit (sauf si Auto-Heal est éligible sur une erreur HTTP 403/404/520/521/522/502/HTTP2)
    last_err_str = (src.get("last_error") or "").lower()
    auto_heal_eligible = any(code in last_err_str for code in _AUTO_HEAL_ERROR_TOKENS)
    if (src.get("consecutive_errors") or 0) >= 25 and src.get("last_polled_at") and not auto_heal_eligible:
        try:
            last_dt = datetime.fromisoformat(src["last_polled_at"].replace("Z", "+00:00"))
            if datetime.now(timezone.utc) - last_dt < timedelta(hours=6):
                return 0, "Circuit-breaker actif (pause 6h après 25 échecs)"
        except Exception:
            pass

    t0 = time.monotonic()
    feed_url = (src["feed_url"] or "").strip()
    source_type = (src.get("source_type") or "").lower()
    entries: List[Any] = []
    new_etag = src.get("etag")
    new_last_mod = src.get("last_modified")
    poll_error: Optional[str] = None
    http_status: Optional[int] = None
    was_auto_healed = False
    auto_heal_reason: Optional[str] = None

    # 1. Canal Telegram OSINT
    if "t.me/" in feed_url or "telegram.me/" in feed_url:
        entries, poll_error = await scrape_telegram_channel(feed_url)
        http_status = 200 if not poll_error else _extract_http_status(poll_error)

    # 2. Chaîne YouTube officielle (+ extraction sous-titres)
    elif source_type == "youtube" or "youtube.com/feeds/videos.xml" in feed_url:
        yt = await fetch_youtube_channel_videos(feed_url, limit=12, fetch_captions=True)
        if not yt["success"]:
            poll_error = yt.get("error") or "Échec collecte YouTube"
            http_status = _extract_http_status(poll_error)
        else:
            http_status = 200
            for item in yt["items"]:
                entries.append(
                    GenericFeedEntry(
                        title=item["title"],
                        link=item["link"],
                        summary=item.get("summary") or "",
                        source_name=src["name"],
                        published_iso=item.get("published") or utc_now_iso(),
                        image_url=item.get("thumbnail"),
                        engine="youtube",
                    )
                )

    # 3. Web Feed (Site institutionnel sans RSS)
    elif source_type == "web_feed":
        wf = await scrape_web_feed(feed_url, css_selector=src.get("css_selector"), limit=25)
        if not wf["success"]:
            poll_error = wf.get("error") or "Échec Web Feed"
            http_status = _extract_http_status(poll_error)
        else:
            http_status = 200
            for item in wf["items"]:
                entries.append(
                    GenericFeedEntry(
                        title=item["title"],
                        link=item["link"],
                        summary=item.get("summary") or "",
                        source_name=src["name"],
                        published_iso=item.get("published_at") or utc_now_iso(),
                        image_url=item.get("image_url"),
                        engine="web_feed",
                    )
                )

    # 4. Flux RSS / Atom direct avec HTTP conditionnel (ETag / If-Modified-Since)
    else:
        headers = get_feed_headers()
        # Ne pas envoyer If-None-Match/If-Modified-Since tant que last_article_at est inconnu
        has_history = bool(src.get("last_article_at"))
        if has_history and src.get("etag"):
            headers["If-None-Match"] = src["etag"]
        if has_history and src.get("last_modified"):
            headers["If-Modified-Since"] = src["last_modified"]

        try:
            res = await safe_fetch(feed_url, headers=headers, timeout=12.0, use_curl_fallback=True)
            http_status = res.status_code
            if res.status_code == 304:
                latency_ms = int((time.monotonic() - t0) * 1000)
                now_304 = utc_now_iso()
                with get_db_connection() as conn:
                    conn.execute(
                        """
                        UPDATE sources
                        SET last_polled_at = ?, last_success_at = ?, consecutive_errors = 0, last_error = NULL,
                            health_status = 'healthy', last_http_status = 304, last_latency_ms = ?
                        WHERE id = ?
                        """,
                        (now_304, now_304, latency_ms, source_id),
                    )
                    if prev_health != "healthy":
                        _record_source_health_event(conn, source_id, "healthy", 304, latency_ms, 0, "HTTP 304 Not Modified")
                    conn.commit()
                return 0, None
            if res.status_code != 200:
                poll_error = f"HTTP {res.status_code}"
            else:
                new_etag = res.headers.get("etag") or new_etag
                new_last_mod = res.headers.get("last-modified") or new_last_mod
                parsed = await asyncio.to_thread(feedparser.parse, res.text)
                if not parsed.entries:
                    head_low = (res.text or "").lstrip()[:400].lower()
                    if ("<html" in head_low or "<!doctype html" in head_low) and not any(
                        tag in head_low for tag in ("<rss", "<feed", "<rdf:rdf")
                    ):
                        poll_error = "Réponse HTML (pas un flux RSS)"
                else:
                    for e in parsed.entries[:30]:
                        setattr(e, "_openveille_engine", "direct")
                        setattr(e, "news_source", src["name"])
                        entries.append(e)
        except Exception as exc:
            poll_error = str(exc)[:240]
            http_status = _extract_http_status(poll_error)

        # Auto-Heal 3 niveaux : (1) réparation RSS permanente sur 404/HTML -> (2) Google News site: -> (3) Web Feed
        if poll_error and "news.google.com" not in feed_url:
            err_l = poll_error.lower()
            if any(tok in err_l for tok in _AUTO_HEAL_ERROR_TOKENS):
                if "404" in err_l or "pas un flux rss" in err_l:
                    repaired_entries, new_url = await _try_auto_repair_moved_rss(
                        source_id, feed_url, src.get("site_url"), src["name"]
                    )
                    if repaired_entries and new_url:
                        entries.extend(repaired_entries)
                        http_status = 200
                        poll_error = None

                if poll_error:
                    healed_entries = await _auto_heal_rss_via_google_news(feed_url, src.get("site_url"), src["name"])
                    if healed_entries:
                        logger.info(f"Auto-Heal RSS réussi pour « {src['name']} » via Google News site: ({len(healed_entries)} dépêches).")
                        entries.extend(healed_entries)
                        was_auto_healed = True
                        auto_heal_reason = f"{poll_error} → secours Google News"[:240]
                        poll_error = None
                    elif src.get("site_url") and ("404" in err_l or "pas un flux rss" in err_l):
                        wf_fb = await scrape_web_feed(src["site_url"], limit=20)
                        if wf_fb.get("success") and wf_fb.get("items"):
                            for item in wf_fb["items"]:
                                entries.append(
                                    GenericFeedEntry(
                                        title=item["title"],
                                        link=item["link"],
                                        summary=item.get("summary") or "",
                                        source_name=src["name"],
                                        published_iso=item.get("published_at") or utc_now_iso(),
                                        image_url=item.get("image_url"),
                                        engine="web_feed",
                                    )
                                )
                            was_auto_healed = True
                            auto_heal_reason = f"{poll_error} → secours Web Feed DOM"[:240]
                            poll_error = None

    latency_ms = int((time.monotonic() - t0) * 1000)
    now_iso = utc_now_iso()
    if poll_error:
        new_errs = int(src.get("consecutive_errors") or 0) + 1
        err_status = "circuit_open" if new_errs >= 25 else ("blocked" if new_errs >= 5 else "degraded")
        with get_db_connection() as conn:
            conn.execute(
                """
                UPDATE sources
                SET last_polled_at = ?, consecutive_errors = ?, last_error = ?,
                    health_status = ?, last_http_status = ?, last_latency_ms = ?
                WHERE id = ?
                """,
                (now_iso, new_errs, poll_error[:240], err_status, http_status, latency_ms, source_id),
            )
            _record_source_health_event(conn, source_id, err_status, http_status, latency_ms, 0, poll_error[:240])
            conn.commit()
        return 0, poll_error

    # Déterminer le meilleur théâtre / keyword_term pour chaque dépêche directe via alias multilingues
    default_term = src.get("category") or "Presse Directe"
    grouped: Dict[Tuple[Optional[int], str], List[Any]] = {}
    for e in entries:
        t_str = (e.get("title") if isinstance(e, dict) else getattr(e, "title", "")) or ""
        s_str = clean_html_summary((e.get("summary") if isinstance(e, dict) else getattr(e, "summary", "")) or "")
        matched_kw = None
        for kw in active_kws:
            if is_relevant_to_keyword(t_str, s_str, "", kw["term"]):
                matched_kw = kw
                break
        key = (matched_kw["id"], matched_kw["term"]) if matched_kw else (None, default_term)
        grouped.setdefault(key, []).append(e)

    inserted = 0
    for (kw_id, kw_term), group_entries in grouped.items():
        inserted += await parse_and_insert_feed_entries(
            group_entries,
            keyword_id=kw_id,
            keyword_term=kw_term,
            category=src.get("category") or "Presse Directe",
            source_id=source_id,
            max_entries=len(group_entries),
            enforce_relevance=False,
        )

    # Calculer la vraie date de la publication la plus récente vue dans le flux
    # (évite les faux "Silencieuse >7j" quand les articles existent déjà via Telegram ou un cycle précédent)
    latest_entry_pub_iso: Optional[str] = None
    for e in entries:
        try:
            ep = parse_published_date(e)
            if ep and (latest_entry_pub_iso is None or ep > latest_entry_pub_iso):
                latest_entry_pub_iso = ep
        except Exception:
            continue
    effective_last_art = now_iso if inserted > 0 else latest_entry_pub_iso

    final_status = "auto_healed" if was_auto_healed else "healthy"
    with get_db_connection() as conn:
        if was_auto_healed:
            conn.execute(
                """
                UPDATE sources
                SET last_polled_at = ?, last_success_at = ?, etag = ?, last_modified = ?,
                    consecutive_errors = 0, last_error = NULL,
                    health_status = 'auto_healed', last_http_status = ?, last_latency_ms = ?,
                    auto_healed_at = ?, auto_heal_count = COALESCE(auto_heal_count, 0) + 1,
                    auto_heal_reason = ?,
                    last_article_at = CASE
                        WHEN ? IS NOT NULL AND (last_article_at IS NULL OR ? > last_article_at) THEN ?
                        ELSE last_article_at
                    END,
                    articles_count = (SELECT COUNT(*) FROM articles WHERE source_id = ?)
                WHERE id = ?
                """,
                (
                    now_iso, now_iso, new_etag, new_last_mod,
                    http_status, latency_ms,
                    now_iso, auto_heal_reason,
                    effective_last_art, effective_last_art, effective_last_art,
                    source_id, source_id,
                ),
            )
            _record_source_health_event(
                conn, source_id, "auto_healed", http_status, latency_ms, inserted, auto_heal_reason or "Auto-Heal Google News"
            )
        else:
            conn.execute(
                """
                UPDATE sources
                SET last_polled_at = ?, last_success_at = ?, etag = ?, last_modified = ?,
                    consecutive_errors = 0, last_error = NULL,
                    health_status = 'healthy', last_http_status = ?, last_latency_ms = ?,
                    last_article_at = CASE
                        WHEN ? IS NOT NULL AND (last_article_at IS NULL OR ? > last_article_at) THEN ?
                        ELSE last_article_at
                    END,
                    articles_count = (SELECT COUNT(*) FROM articles WHERE source_id = ?)
                WHERE id = ?
                """,
                (
                    now_iso, now_iso, new_etag, new_last_mod,
                    http_status, latency_ms,
                    effective_last_art, effective_last_art, effective_last_art,
                    source_id, source_id,
                ),
            )
            if prev_health != "healthy":
                _record_source_health_event(conn, source_id, "healthy", http_status, latency_ms, inserted, "Source rétablie")
        conn.commit()

    return inserted, None


async def poll_all_active_sources() -> Dict[str, Any]:
    with get_db_connection() as conn:
        source_ids = [r["id"] for r in conn.execute("SELECT id FROM sources WHERE is_active = 1").fetchall()]

    sem = asyncio.Semaphore(4)

    async def _poll(sid: int) -> Tuple[int, Optional[str]]:
        async with sem:
            return await poll_direct_source(sid)

    results = await asyncio.gather(*(_poll(sid) for sid in source_ids), return_exceptions=True)
    total_added = 0
    errors = 0
    for r in results:
        if isinstance(r, Exception):
            errors += 1
        else:
            total_added += r[0]
            if r[1]:
                errors += 1

    return {"sources_polled": len(source_ids), "articles_added": total_added, "errors": errors}


async def run_sync_all_active_keywords() -> Dict[str, Any]:
    """Cycle complet d'ingestion : sources directes/Telegram/Web Feeds + flux régionaux + mots-clés + clustering."""
    from app.services.clustering import rebuild_recent_clusters

    direct_stats = await poll_all_active_sources()
    regional_added = await sync_specialized_regional_feeds()

    with get_db_connection() as conn:
        kws = [
            dict(r)
            for r in conn.execute("SELECT id, term, category, language FROM keywords WHERE is_active = 1").fetchall()
        ]

    kw_added = 0
    for kw in kws:
        try:
            kw_added += await sync_keyword(kw["id"], kw["term"], kw["category"], kw.get("language") or "all")
        except Exception as exc:
            logger.warning(f"Erreur sync mot-clé '{kw['term']}': {exc}")

    # Mettre à jour les clusters persistants et lancer un premier lot de traduction FR
    cluster_stats = await asyncio.to_thread(rebuild_recent_clusters, 72)
    try:
        from app.translator import auto_translate_pending_batch
        await asyncio.to_thread(auto_translate_pending_batch, 30)
    except Exception as exc:
        logger.debug(f"Auto-traduction post-collecte ignorée : {exc}")

    return {
        "direct_sources": direct_stats,
        "regional_added": regional_added,
        "keywords_added": kw_added,
        "total_added": direct_stats["articles_added"] + regional_added + kw_added,
        "clusters": cluster_stats,
    }


def sanitize_existing_articles_in_db() -> int:
    """Assainit les URLs consent.google.com et supprime les résidus textuels RGPD en base."""
    cleaned = 0
    with get_db_connection() as conn:
        rows = conn.execute("""
            SELECT id, url, summary, content_clean FROM articles
            WHERE url LIKE '%consent.google.com%'
               OR content_clean LIKE '%Avant d''accéder à Google%'
               OR content_clean LIKE '%Before you continue to Google%'
        """).fetchall()
        for r in rows:
            new_url = _unwrap_aggregator_redirect(r["url"])
            new_content = r["summary"] or "" if is_garbage_content(r["content_clean"]) else r["content_clean"]
            conn.execute(
                "UPDATE articles SET url = ?, content_clean = ? WHERE id = ?",
                (new_url, new_content, r["id"]),
            )
            cleaned += 1
        conn.commit()
    return cleaned


def sanctuary_french_articles_in_db() -> Dict[str, int]:
    """Identifie et sanctuarise proprement les dépêches nativement francophones sans toucher EN/AR."""
    from app.translator import detect_source_language

    marked = 0
    with get_db_connection() as conn:
        rows = conn.execute("""
            SELECT id, title, url, summary, content_clean, source_name
            FROM articles
            WHERE translation_status IS NULL OR translation_status IN ('none', 'pending')
            LIMIT 400
        """).fetchall()
        for r in rows:
            sample = f"{r['title'] or ''} {(r['content_clean'] or r['summary'] or '')[:300]}"
            if detect_source_language(sample, r["source_name"] or "", r["url"] or "") == "fr":
                conn.execute(
                    """
                    UPDATE articles
                    SET title_fr = title, content_fr = COALESCE(content_clean, summary, ''), translation_status = 'french_native'
                    WHERE id = ?
                    """,
                    (r["id"],),
                )
                marked += 1
        conn.commit()
    return {"french_native_marked": marked}


async def preview_keyword_stream(term: str, language: str = "all", limit: int = 25) -> Dict[str, Any]:
    entries = await fetch_all_engines_news(term, language=language)
    items = []
    seen = set()
    for e in entries:
        title = (e.get("title") if isinstance(e, dict) else getattr(e, "title", "")) or ""
        link = (e.get("link") if isinstance(e, dict) else getattr(e, "link", "")) or ""
        if not title or not link or not is_valid_article(title, link):
            continue
        fp = compute_title_fingerprint(title)
        if fp in seen:
            continue
        seen.add(fp)
        src_obj = e.get("source") if isinstance(e, dict) else getattr(e, "source", None)
        src_name = (
            getattr(e, "news_source", None)
            or (src_obj.get("title") if isinstance(src_obj, dict) else None)
            or urllib.parse.urlparse(link).netloc
        )
        items.append({
            "title": title,
            "url": sanitize_safe_href(link),
            "source_name": src_name,
            "published_at": parse_published_date(e),
            "engine": getattr(e, "_openveille_engine", "google"),
        })
        if len(items) >= limit:
            break
    return {
        "term": term,
        "language": language,
        "count": len(items),
        "total_available": len(entries),
        "items": items,
    }
