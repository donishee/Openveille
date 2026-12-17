"""
Collecteur YouTube OSINT souverain (V6.1) — zéro clé API payante, 100 % protégé Anti-SSRF (`safe_fetch`).
1. Résout automatiquement un @handle, une URL /channel/UC... ou un flux XML officiel YouTube.
2. Ingère le flux Atom natif `https://www.youtube.com/feeds/videos.xml?channel_id=...`.
3. Tente l'extraction légère des sous-titres publics (FR / EN / AR / auto) avec repli propre sur la description.
"""

from __future__ import annotations

import html
import json
import logging
import re
import urllib.parse
from typing import Any, Dict, List, Optional, Tuple
from xml.etree import ElementTree as ET

from defusedxml import ElementTree as SafeET

from app.core.security import SSRFError, safe_fetch

logger = logging.getLogger("openveille.youtube")

YOUTUBE_CHANNEL_ID_RE = re.compile(r"^UC[A-Za-z0-9_-]{20,26}$")
ATOM_NS = {
    "atom": "http://www.w3.org/2005/Atom",
    "yt": "http://www.youtube.com/xml/schemas/2015",
    "media": "http://search.yahoo.com/mrss/",
}


async def resolve_youtube_channel(raw_input: str) -> Dict[str, Any]:
    """
    Accepte :
    - un channel_id direct (`UC...`)
    - un @handle (`@RTD_Djibouti` ou `https://www.youtube.com/@...`)
    - une URL `/channel/UC...` ou `feeds/videos.xml?channel_id=UC...`
    Retourne `{channel_id, feed_url, site_url, channel_name}`.
    """
    val = (raw_input or "").strip()
    if not val:
        raise ValueError("Identifiant ou URL de chaîne YouTube vide.")

    # Cas 1 : channel_id brut
    if YOUTUBE_CHANNEL_ID_RE.match(val):
        return {
            "channel_id": val,
            "feed_url": f"https://www.youtube.com/feeds/videos.xml?channel_id={val}",
            "site_url": f"https://www.youtube.com/channel/{val}",
            "channel_name": "",
        }

    # Cas 2 : flux RSS déjà formé
    if "youtube.com/feeds/videos.xml" in val:
        parsed = urllib.parse.urlparse(val)
        qs = urllib.parse.parse_qs(parsed.query)
        cid = (qs.get("channel_id") or [""])[0]
        if YOUTUBE_CHANNEL_ID_RE.match(cid):
            return {
                "channel_id": cid,
                "feed_url": f"https://www.youtube.com/feeds/videos.xml?channel_id={cid}",
                "site_url": f"https://www.youtube.com/channel/{cid}",
                "channel_name": "",
            }

    # Cas 3 : URL directe /channel/UC...
    m_direct = re.search(r"youtube\.com/channel/(UC[A-Za-z0-9_-]{20,26})", val)
    if m_direct:
        cid = m_direct.group(1)
        return {
            "channel_id": cid,
            "feed_url": f"https://www.youtube.com/feeds/videos.xml?channel_id={cid}",
            "site_url": f"https://www.youtube.com/channel/{cid}",
            "channel_name": "",
        }

    # Cas 4 : @handle ou URL de chaîne -> résolution HTML sécurisée via safe_fetch
    if val.startswith("@"):
        target_url = f"https://www.youtube.com/{val}"
    elif val.startswith("http://") or val.startswith("https://"):
        parsed = urllib.parse.urlparse(val)
        host = (parsed.hostname or "").lower()
        if not (host == "youtube.com" or host.endswith(".youtube.com") or host == "youtu.be"):
            raise ValueError("L'URL doit appartenir à youtube.com.")
        target_url = val
    else:
        handle = val.lstrip("@").strip()
        target_url = f"https://www.youtube.com/@{urllib.parse.quote(handle)}"

    res = await safe_fetch(
        target_url,
        timeout=12.0,
        headers={"Accept-Language": "fr-FR,fr;q=0.9,en;q=0.8"},
        cookies={"CONSENT": "YES+cb.20210328-17-p0.fr+FX+111"},
    )
    body = res.content.decode("utf-8", errors="ignore")

    cid = ""
    for pat in (
        r'"channelId"\s*:\s*"(UC[A-Za-z0-9_-]{20,26})"',
        r'"externalId"\s*:\s*"(UC[A-Za-z0-9_-]{20,26})"',
        r'channel_id=(UC[A-Za-z0-9_-]{20,26})',
        r'itemprop="identifier"\s+content="(UC[A-Za-z0-9_-]{20,26})"',
    ):
        m = re.search(pat, body)
        if m:
            cid = m.group(1)
            break

    if not cid:
        raise ValueError(
            "Impossible d'extraire l'identifiant UC... de cette chaîne YouTube. "
            "Essayez l'URL complète /channel/UC... ou l'identifiant UC directement."
        )

    title_m = re.search(r'<meta\s+property="og:title"\s+content="([^"]+)"', body)
    ch_name = html.unescape(title_m.group(1)).strip() if title_m else ""

    return {
        "channel_id": cid,
        "feed_url": f"https://www.youtube.com/feeds/videos.xml?channel_id={cid}",
        "site_url": f"https://www.youtube.com/channel/{cid}",
        "channel_name": ch_name,
    }


def _extract_caption_tracks_json(page_html: str) -> List[Dict[str, Any]]:
    """Extrait proprement le tableau JSON `captionTracks` via raw_decode (résiste aux `]` dans les libellés)."""
    marker = re.search(r'"captionTracks"\s*:\s*', page_html)
    if not marker:
        return []
    start = marker.end()
    if start >= len(page_html) or page_html[start] != "[":
        return []
    try:
        tracks, _ = json.JSONDecoder().raw_decode(page_html, start)
        return tracks if isinstance(tracks, list) else []
    except json.JSONDecodeError:
        return []


async def fetch_youtube_captions_text(video_id: str, max_chars: int = 4500) -> Tuple[str, str]:
    """
    Extrait les sous-titres publics d'une vidéo YouTube sans outil externe (priorité FR > EN > AR > premier dispo).
    Retourne `(transcript_text, lang_code)` ou `("", "")` si les sous-titres sont absents/désactivés.
    """
    if not video_id or not re.match(r"^[A-Za-z0-9_-]{6,20}$", video_id):
        return "", ""

    try:
        watch_res = await safe_fetch(
            f"https://www.youtube.com/watch?v={video_id}",
            timeout=10.0,
            headers={"Accept-Language": "fr-FR,fr;q=0.9,en;q=0.8"},
            cookies={"CONSENT": "YES+cb.20210328-17-p0.fr+FX+111"},
        )
        page_html = watch_res.content.decode("utf-8", errors="ignore")
        tracks = _extract_caption_tracks_json(page_html)
        if not tracks:
            return "", ""

        # Choisir la meilleure piste : fr -> en -> ar -> so -> am -> première disponible
        lang_priority = ("fr", "en", "ar", "am", "so")
        selected = None
        for pref in lang_priority:
            for tr in tracks:
                code = str(tr.get("languageCode") or "").lower()
                if code == pref or code.startswith(f"{pref}-"):
                    selected = tr
                    break
            if selected:
                break
        if not selected:
            selected = tracks[0]

        base_url = str(selected.get("baseUrl") or "").replace("\\u0026", "&")
        if not base_url.startswith("https://"):
            return "", ""

        cap_res = await safe_fetch(base_url, timeout=10.0)
        root = SafeET.fromstring(cap_res.content)
        lines: List[str] = []
        for elem in root.iter():
            if elem.tag.endswith("text") or elem.tag.endswith("s"):
                txt = html.unescape("".join(elem.itertext())).strip()
                txt = re.sub(r"\s+", " ", txt)
                if txt:
                    lines.append(txt)
        transcript = " ".join(lines).strip()
        return transcript[:max_chars], str(selected.get("languageCode") or "")
    except (SSRFError, Exception) as exc:
        logger.debug(f"Sous-titres indisponibles pour YouTube {video_id}: {exc}")
        return "", ""


async def fetch_youtube_channel_videos(
    feed_url: str,
    *,
    limit: int = 12,
    fetch_captions: bool = True,
) -> Dict[str, Any]:
    """
    Collecte les dernières vidéos d'une chaîne YouTube via son flux Atom officiel.
    Enrichit les 5 vidéos les plus récentes avec leurs sous-titres publics si disponibles.
    """
    try:
        res = await safe_fetch(feed_url, timeout=12.0)
        root = SafeET.fromstring(res.content)
    except Exception as exc:
        return {"success": False, "feed_url": feed_url, "error": str(exc), "count": 0, "items": []}

    channel_title = (root.findtext("atom:title", default="", namespaces=ATOM_NS) or "").strip()
    entries = root.findall("atom:entry", ATOM_NS)[:limit]
    items: List[Dict[str, Any]] = []

    for idx, entry in enumerate(entries):
        vid = (entry.findtext("yt:videoId", default="", namespaces=ATOM_NS) or "").strip()
        title = (entry.findtext("atom:title", default="", namespaces=ATOM_NS) or "").strip()
        published = (entry.findtext("atom:published", default="", namespaces=ATOM_NS) or "").strip()
        link_el = entry.find("atom:link", ATOM_NS)
        link = link_el.attrib.get("href", "") if link_el is not None else (f"https://www.youtube.com/watch?v={vid}" if vid else "")

        group = entry.find("media:group", ATOM_NS)
        desc = ""
        thumb = f"https://i.ytimg.com/vi/{vid}/hqdefault.jpg" if vid else ""
        if group is not None:
            desc = (group.findtext("media:description", default="", namespaces=ATOM_NS) or "").strip()
            th_el = group.find("media:thumbnail", ATOM_NS)
            if th_el is not None and th_el.attrib.get("url"):
                thumb = th_el.attrib["url"]

        transcript = ""
        cap_lang = ""
        if fetch_captions and vid and idx < 5:
            transcript, cap_lang = await fetch_youtube_captions_text(vid)

        body_parts = []
        if transcript:
            body_parts.append(f"[Transcription vidéo YouTube ({cap_lang or 'auto'})]\n{transcript}")
        if desc:
            body_parts.append(f"[Description de la chaîne]\n{desc[:1500]}")
        full_summary = "\n\n".join(body_parts).strip() or f"Vidéo YouTube publiée par {channel_title or 'chaîne suivie'}."

        if title and link:
            items.append({
                "video_id": vid,
                "title": f"[Vidéo] {title}",
                "link": link,
                "published": published,
                "summary": full_summary,
                "thumbnail": thumb,
                "has_captions": bool(transcript),
                "caption_lang": cap_lang,
                "channel_name": channel_title,
            })

    return {
        "success": True,
        "feed_url": feed_url,
        "channel_name": channel_title,
        "count": len(items),
        "items": items,
        "error": None,
    }
