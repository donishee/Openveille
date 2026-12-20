"""
OpenVeille V9.4 — Moniteur Passif de Pages Publiques Facebook (SOCMINT Continu).
100 % passif, 100 % légal, 0 login, 0 cookie, 0 clé API obligatoire, 100 % CPU Docker Windows.

Fonctionnement :
1. Lecture publique anonyme (SSR HTML `facebook.com/<page>` via `safe_fetch(..., prefer_curl=True)`) :
   extrait fiche officielle (nom, abonnés, bio, avatar HD) + publications publiques exposées en SSR
   (`CometFeedUnit` / `Story` : texte intégral, horodatage UTC exact, URL permanente `pfbid`,
   réactions/commentaires/partages, images HD `scontent`, hashtags, mentions, `+253`, IOCs).
2. Veille continue automatisée (APScheduler toutes les 25 min + rafraîchissement manuel) :
   capture et archive chaque nouvelle publication dans SQLite (`facebook_page_posts`) afin de bâtir
   un historique complet dans le temps malgré le plafonnement anonyme de Meta.
3. Passerelle RSS optionnelle (`rss_url` facultatif par page : RSSHub / RSS.app / FetchRSS) pour
   ingérer un historique étendu dès l'ajout si l'analyste dispose d'un flux RSS tiers.
4. Synchronisation optionnelle (`sync_to_desk`) vers le Desk OpenVeille (`articles`, `engine='facebook'`)
   + passerelles 1-clic vers Autopsie Avatar, Vérif Image Inversée, Stylométrie et Chronobiologie.
"""

from __future__ import annotations

import asyncio
import hashlib
import html as html_mod
import json
import logging
import re
import urllib.parse
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Set, Tuple

import feedparser
from bs4 import BeautifulSoup

from app.core.security import (
    DEFAULT_USER_AGENT,
    SSRFError,
    normalize_http_url,
    safe_fetch,
    validate_external_url,
)
from app.database import get_db_connection, record_audit_event, utc_now_iso
from app.services.attribution_forensics import analyze_chronobiology_sync, normalize_multilingual_text
from app.services.cti_engine import extract_iocs_from_text
from app.services.opsec import is_sovereign_strict_mode

logger = logging.getLogger("openveille.facebook_monitor")

_AT_MENTION_RE = re.compile(r"(?<![A-Za-z0-9._-])@([A-Za-z0-9_.-]{3,35})")
_HASHTAG_RE = re.compile(r"#([\w\u0600-\u06FF\u1200-\u137F]{2,40})", flags=re.UNICODE)
_PHONE_DJ_INTL_RE = re.compile(
    r"(?:\+?253[\s.\-]?(?:77|21|27)(?:[\s.\-]?\d{2}){3}"
    r"|\b77(?:[\s.\-]\d{2}){3}\b"
    r"|\+\d{1,3}[\s.\-]\d{2,4}(?:[\s.\-]\d{2,4}){2,3})"
)
_FOLLOWERS_RE = re.compile(
    r"(\d[\d\s\u202f\u00a0.,]*[kKmM]?\s*(?:followers|abonnés|abonnes|J['’]aime|likes|personnes aiment))",
    flags=re.IGNORECASE,
)
_FB_RESERVED_PATHS = {
    "login", "reg", "recover", "watch", "marketplace", "gaming", "events",
    "bookmarks", "notifications", "messages", "friends", "settings", "help",
    "policies", "privacy", "share", "sharer", "sharer.php", "plugins", "reel", "photo",
}


def normalize_facebook_page_input(raw_input: str) -> Tuple[str, str]:
    """
    Normalise une saisie utilisateur (slug `@LaNationDj`, URL `https://www.facebook.com/PresidenceDjibouti/`,
    URL mobile `m.facebook.com/...`, ou `profile.php?id=1000...`) en `(page_handle, canonical_page_url)`.
    Rejette les groupes privés (`/groups/`) et domaines non-Facebook.
    """
    raw = (raw_input or "").strip()
    if not raw or len(raw) < 2:
        raise ValueError("Saisissez le nom ou l'URL d'une page publique Facebook (ex: PresidenceDjibouti).")

    if "://" in raw or raw.lower().startswith(("facebook.com/", "www.facebook.com/", "m.facebook.com/", "fb.com/")):
        url_in = raw if "://" in raw else f"https://{raw}"
        parsed = urllib.parse.urlparse(url_in)
        host = (parsed.hostname or "").lower().rstrip(".")
        if host not in ("facebook.com", "www.facebook.com", "m.facebook.com", "web.facebook.com", "mbasic.facebook.com", "fb.com", "www.fb.com"):
            raise ValueError("L'URL doit pointer vers facebook.com (page publique).")
        segs = [s for s in parsed.path.split("/") if s]
        if not segs:
            raise ValueError("Aucune page Facebook spécifiée dans l'URL.")
        first_l = segs[0].lower()
        if first_l == "groups":
            raise ValueError("Les groupes Facebook ne sont pas pris en charge en mode passif sans compte : indiquez une Page publique.")
        if first_l == "profile.php":
            qs = urllib.parse.parse_qs(parsed.query)
            pid = (qs.get("id") or [""])[0].strip()
            if not re.fullmatch(r"\d{5,25}", pid):
                raise ValueError("Identifiant numérique `profile.php?id=...` invalide.")
            return f"id:{pid}", f"https://www.facebook.com/profile.php?id={pid}"
        if first_l == "p" and len(segs) >= 2:
            slug = re.sub(r"[^A-Za-z0-9._\-]", "", segs[1])[:120]
            if len(slug) < 2:
                raise ValueError("Slug de page Facebook invalide.")
            return f"p/{slug}", f"https://www.facebook.com/p/{slug}"
        if first_l == "pg" and len(segs) >= 2:
            slug = segs[1]
        elif first_l in _FB_RESERVED_PATHS:
            raise ValueError(f"Chemin Facebook non supporté comme page publique : /{segs[0]}")
        else:
            slug = segs[0]
    else:
        slug = raw.lstrip("@").strip("/")
        if slug.lower().startswith("id:") and re.fullmatch(r"id:\d{5,25}", slug.lower()):
            pid = slug.split(":", 1)[1]
            return f"id:{pid}", f"https://www.facebook.com/profile.php?id={pid}"

    clean_slug = re.sub(r"[^A-Za-z0-9._\-]", "", slug)[:100]
    if len(clean_slug) < 2 or clean_slug.lower() in _FB_RESERVED_PATHS:
        raise ValueError("Identifiant de page publique Facebook invalide (ex: PresidenceDjibouti, LaNationDj).")
    return clean_slug, f"https://www.facebook.com/{clean_slug}"


def _extract_entities_for_post(text: str) -> Dict[str, Any]:
    clean = normalize_multilingual_text(text or "")
    hashtags = sorted({f"#{h.lower()}" for h in _HASHTAG_RE.findall(clean)})[:20]
    mentions = sorted({f"@{m.lower()}" for m in _AT_MENTION_RE.findall(clean)})[:20]
    phones = sorted({p.strip() for p in _PHONE_DJ_INTL_RE.findall(clean)})[:12]
    iocs = [
        {"ioc_type": i["ioc_type"], "value_defanged": i["value_defanged"]}
        for i in extract_iocs_from_text(clean)[:12]
    ]
    return {
        "hashtags": hashtags,
        "mentions": mentions,
        "phones": phones,
        "iocs": iocs,
    }


def _build_post_uid(page_handle: str, post_url: str, published_at: str, text_content: str) -> str:
    clean_u = normalize_http_url(post_url)
    if clean_u and any(tok in clean_u for tok in ("pfbid", "/posts/", "/videos/", "/reel/", "/photo", "story_fbid")):
        key = f"fburl:{clean_u}"
    else:
        norm_txt = re.sub(r"\s+", " ", (text_content or "").strip().lower())[:160]
        key = f"fbtxt:{page_handle.lower()}|{published_at[:19]}|{norm_txt}"
    return hashlib.sha256(key.encode("utf-8")).hexdigest()


def _extract_story_fields(story_obj: Dict[str, Any], fallback_author: str, fallback_url: str) -> Optional[Dict[str, Any]]:
    """Extrait les champs structurés d'un nœud GraphQL `Story` / `CometFeedUnit` présent dans le SSR public."""
    creation_ts: Optional[int] = None
    post_url = ""
    author_name = fallback_author
    messages: List[str] = []
    images: List[str] = []
    seen_img_keys: Set[str] = set()
    reactions_count = 0
    comments_count = 0
    shares_count = 0

    def _walk(obj: Any, depth: int = 0) -> None:
        nonlocal creation_ts, post_url, author_name, reactions_count, comments_count, shares_count
        if depth > 14:
            return
        if isinstance(obj, dict):
            # Timestamp de publication
            ct = obj.get("creation_time")
            if isinstance(ct, int) and 1_400_000_000 < ct < 2_200_000_000:
                if creation_ts is None or ct > creation_ts:
                    creation_ts = ct

            # Auteur
            actors = obj.get("actors")
            if isinstance(actors, list) and actors and isinstance(actors[0], dict):
                nm = actors[0].get("name")
                if isinstance(nm, str) and nm.strip() and not author_name:
                    author_name = nm.strip()[:140]

            # URL permanente du post
            for uk in ("wwwURL", "permalink_url", "url"):
                uv = obj.get(uk)
                if isinstance(uv, str) and uv.startswith("http") and any(
                    tok in uv for tok in ("/posts/", "/videos/", "/reel/", "/photo", "pfbid", "story_fbid", "permalink")
                ):
                    if not post_url or "pfbid" in uv:
                        post_url = uv

            # Texte du message (ou titre/description d'un lien partagé sans commentaire)
            msg = obj.get("message")
            if isinstance(msg, dict) and isinstance(msg.get("text"), str):
                t = msg["text"].strip()
                if len(t) >= 4:
                    messages.append(t)
            for alt_k in ("title_with_entities", "description"):
                alt_v = obj.get(alt_k)
                if isinstance(alt_v, dict) and isinstance(alt_v.get("text"), str):
                    t = alt_v["text"].strip()
                    if len(t) >= 8:
                        messages.append(t)

            # Métriques d'engagement publiques
            rc = obj.get("reaction_count")
            if isinstance(rc, dict) and isinstance(rc.get("count"), int):
                reactions_count = max(reactions_count, rc["count"])
            cc = obj.get("total_comment_count")
            if isinstance(cc, int):
                comments_count = max(comments_count, cc)
            sc_obj = obj.get("share_count")
            if isinstance(sc_obj, dict) and isinstance(sc_obj.get("count"), int):
                shares_count = max(shares_count, sc_obj["count"])

            # Images HD attachées (`scontent*.fbcdn.net`) hors avatars miniatures
            uri = obj.get("uri")
            if isinstance(uri, str) and "scontent" in uri and uri.startswith("http"):
                w = obj.get("width")
                h = obj.get("height")
                # Ignorer les icônes/avatars miniatures (< 160 px) ou les vignettes 40x40
                is_large = (isinstance(w, int) and w >= 240) or (isinstance(h, int) and h >= 240) or ("t39.30808-6" in uri)
                if is_large and "p40x40" not in uri and "p50x50" not in uri and "cp0_dst-jpg_p" not in uri:
                    base_key = uri.split("?")[0]
                    if base_key not in seen_img_keys:
                        seen_img_keys.add(base_key)
                        images.append(uri)

            for v in obj.values():
                _walk(v, depth + 1)
        elif isinstance(obj, list):
            for it in obj:
                _walk(it, depth + 1)

    _walk(story_obj)

    # Choisir le message principal le plus complet
    text_content = max(messages, key=len) if messages else ""
    text_content = normalize_multilingual_text(text_content).strip()
    if not text_content and not images:
        return None

    published_at = (
        datetime.fromtimestamp(creation_ts, tz=timezone.utc).isoformat()
        if creation_ts
        else utc_now_iso()
    )
    final_url = normalize_http_url(post_url) or fallback_url
    ents = _extract_entities_for_post(text_content)

    return {
        "post_url": final_url,
        "author_name": (author_name or fallback_author or "Page Facebook")[:140],
        "text_content": text_content[:8000],
        "published_at": published_at,
        "reactions_count": reactions_count,
        "comments_count": comments_count,
        "shares_count": shares_count,
        "images": images[:6],
        "hashtags": ents["hashtags"],
        "mentions": ents["mentions"],
        "phones": ents["phones"],
        "iocs": ents["iocs"],
        "source_method": "public_ssr",
    }


def parse_facebook_public_ssr_html(html_text: str, fallback_url: str, page_handle: str) -> Dict[str, Any]:
    """
    Parse une page publique Facebook HTML (SSR sans login) :
    - Métadonnées OpenGraph (titre officiel, abonnés, bio, avatar, URL canonique)
    - Publications publiques (`Story` / `CometFeedUnit`) avec texte, date UTC, URL, métriques et images HD.
    """
    soup = BeautifulSoup(html_text or "", "lxml")

    def _og(prop: str) -> str:
        el = soup.find("meta", property=prop)
        return str(el.get("content") or "").strip() if el else ""

    og_title = _og("og:title")
    og_desc = _og("og:description")
    og_img = _og("og:image")
    og_url = _og("og:url") or fallback_url

    title_tag = (soup.title.string or "").strip() if soup.title and soup.title.string else ""
    display_name = (og_title or title_tag or page_handle).strip()
    # Nettoyer suffixes Facebook génériques
    display_name = re.sub(r"\s*[|·\-]\s*Facebook\s*$", "", display_name, flags=re.IGNORECASE).strip()

    followers_label = ""
    if og_desc:
        m_fol = _FOLLOWERS_RE.search(og_desc)
        if m_fol:
            followers_label = re.sub(r"\s+", " ", m_fol.group(1)).strip()

    raw_stories: List[Dict[str, Any]] = []

    def _find_stories(obj: Any, depth: int = 0) -> None:
        if depth > 22:
            return
        if isinstance(obj, dict):
            if obj.get("__typename") == "Story" and isinstance(obj.get("comet_sections"), dict):
                raw_stories.append(obj)
                return  # Ne pas redescendre dans les sous-stories déjà capturées par _extract_story_fields
            for v in obj.values():
                _find_stories(v, depth + 1)
        elif isinstance(obj, list):
            for it in obj:
                _find_stories(it, depth + 1)

    for sc in soup.find_all("script", attrs={"type": "application/json"}):
        txt = sc.get_text() or ""
        if '"Story"' not in txt and '"comet_sections"' not in txt:
            continue
        try:
            data = json.loads(txt)
            _find_stories(data)
        except Exception:
            continue

    posts: List[Dict[str, Any]] = []
    seen_uids: Set[str] = set()
    for st in raw_stories:
        item = _extract_story_fields(st, fallback_author=display_name, fallback_url=og_url)
        if not item:
            continue
        uid = _build_post_uid(page_handle, item["post_url"], item["published_at"], item["text_content"])
        if uid in seen_uids:
            continue
        seen_uids.add(uid)
        item["post_uid"] = uid
        posts.append(item)

    low_head = (html_text or "")[:12000].lower()
    is_unavailable = (
        not posts
        and (
            not og_title
            or og_title.lower() in ("facebook", "log into facebook", "se connecter à facebook", "error")
            or "this content isn't available" in low_head
            or "ce contenu n'est pas disponible" in low_head
        )
    )

    return {
        "available": not is_unavailable,
        "display_name": display_name[:160] or page_handle,
        "followers_label": followers_label[:80],
        "bio": og_desc[:500],
        "avatar_url": og_img[:600] if og_img.startswith("http") else "",
        "canonical_url": og_url[:500],
        "posts": posts,
    }


def parse_facebook_rss_bridge(xml_bytes: bytes, page_handle: str, display_name: str, fallback_url: str) -> List[Dict[str, Any]]:
    """Parse un flux RSS optionnel (RSSHub / RSS.app / FetchRSS) configuré par l'analyste sur une page Facebook."""
    parsed = feedparser.parse(xml_bytes)
    posts: List[Dict[str, Any]] = []
    seen_uids: Set[str] = set()

    for entry in (parsed.entries or [])[:40]:
        link = str(entry.get("link") or fallback_url).strip()
        title = str(entry.get("title") or "").strip()
        summary_html = str(entry.get("summary") or entry.get("description") or "").strip()
        content_list = entry.get("content") or []
        if content_list and isinstance(content_list[0], dict) and content_list[0].get("value"):
            summary_html = str(content_list[0]["value"])

        images: List[str] = []
        if summary_html:
            s_soup = BeautifulSoup(summary_html, "lxml")
            for img in s_soup.select("img[src]"):
                src = str(img.get("src") or "").strip()
                if src.startswith("http") and src not in images:
                    images.append(src)
            body_txt = s_soup.get_text(" ", strip=True)
        else:
            body_txt = ""

        # Enclosures média RSS
        for enc in (entry.get("enclosures") or []):
            href = str(enc.get("href") or "").strip()
            if href.startswith("http") and href not in images:
                images.append(href)

        full_text = body_txt if len(body_txt) >= len(title) else f"{title}\n{body_txt}".strip()
        full_text = normalize_multilingual_text(html_mod.unescape(full_text)).strip()
        if not full_text and not images:
            continue

        pub_struct = entry.get("published_parsed") or entry.get("updated_parsed")
        if pub_struct:
            try:
                published_at = datetime(*pub_struct[:6], tzinfo=timezone.utc).isoformat()
            except Exception:
                published_at = utc_now_iso()
        else:
            published_at = utc_now_iso()

        ents = _extract_entities_for_post(full_text)
        uid = _build_post_uid(page_handle, link, published_at, full_text)
        if uid in seen_uids:
            continue
        seen_uids.add(uid)
        posts.append({
            "post_uid": uid,
            "post_url": normalize_http_url(link) or fallback_url,
            "author_name": str(entry.get("author") or display_name or page_handle)[:140],
            "text_content": full_text[:8000],
            "published_at": published_at,
            "reactions_count": 0,
            "comments_count": 0,
            "shares_count": 0,
            "images": images[:6],
            "hashtags": ents["hashtags"],
            "mentions": ents["mentions"],
            "phones": ents["phones"],
            "iocs": ents["iocs"],
            "source_method": "rss_bridge",
        })
    return posts


def _sync_fb_post_to_desk_articles(conn: Any, page_row: Dict[str, Any], post: Dict[str, Any]) -> None:
    """Insère optionnellement une nouvelle publication Facebook dans la table principale `articles` (Desk)."""
    guid_hash = hashlib.sha256(f"fb_post:{post['post_uid']}".encode("utf-8")).hexdigest()
    exists = conn.execute("SELECT 1 FROM articles WHERE guid_hash = ?", (guid_hash,)).fetchone()
    if exists:
        return

    text = post["text_content"] or f"Publication photo/vidéo de {page_row['display_name']}"
    first_line = next((ln.strip() for ln in text.splitlines() if len(ln.strip()) >= 8), text[:120])
    title = (first_line[:160] + ("…" if len(first_line) > 160 else "")) if first_line else f"Post Facebook · {page_row['display_name']}"
    url = post["post_url"] or page_row["page_url"]
    url_hash = hashlib.sha256(normalize_http_url(url).encode("utf-8")).hexdigest() if url else ""
    img_url = post["images"][0] if post["images"] else (page_row.get("avatar_url") or "")
    source_label = f"FB · {page_row['display_name'] or page_row['page_handle']}"[:90]

    conn.execute(
        """
        INSERT OR IGNORE INTO articles (
            guid_hash, canonical_url_hash, title, url, source_name,
            published_at, summary, content_clean, image_url, engine, created_at
        )
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 'facebook', ?)
        """,
        (
            guid_hash,
            url_hash,
            title,
            url,
            source_label,
            post["published_at"],
            text[:500],
            text[:8000],
            img_url,
            utc_now_iso(),
        ),
    )


def _persist_poll_results_sync(
    page_id: int,
    *,
    meta: Dict[str, Any],
    posts: List[Dict[str, Any]],
    status: str,
    error_msg: str = "",
) -> Dict[str, Any]:
    now = utc_now_iso()
    new_posts = 0
    updated_posts = 0

    with get_db_connection() as conn:
        row = conn.execute("SELECT * FROM facebook_watched_pages WHERE id = ?", (page_id,)).fetchone()
        if not row:
            raise ValueError(f"Page Facebook #{page_id} introuvable.")
        page_dict = dict(row)

        display_name = meta.get("display_name") or page_dict["display_name"] or page_dict["page_handle"]
        followers = meta.get("followers_label") or page_dict["followers_label"] or ""
        bio = meta.get("bio") or page_dict["bio"] or ""
        avatar_url = meta.get("avatar_url") or page_dict["avatar_url"] or ""
        page_dict["display_name"] = display_name
        page_dict["avatar_url"] = avatar_url

        for post in posts:
            existing = conn.execute(
                "SELECT id, reactions_count, comments_count, shares_count FROM facebook_page_posts WHERE post_uid = ?",
                (post["post_uid"],),
            ).fetchone()
            if existing:
                conn.execute(
                    """
                    UPDATE facebook_page_posts
                    SET reactions_count = MAX(reactions_count, ?),
                        comments_count = MAX(comments_count, ?),
                        shares_count = MAX(shares_count, ?)
                    WHERE id = ?
                    """,
                    (
                        int(post.get("reactions_count") or 0),
                        int(post.get("comments_count") or 0),
                        int(post.get("shares_count") or 0),
                        existing["id"],
                    ),
                )
                updated_posts += 1
            else:
                conn.execute(
                    """
                    INSERT INTO facebook_page_posts (
                        page_id, post_uid, post_url, author_name, text_content, published_at,
                        reactions_count, comments_count, shares_count,
                        images_json, hashtags_json, mentions_json, phones_json, iocs_json,
                        source_method, captured_at
                    )
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        page_id,
                        post["post_uid"],
                        post["post_url"],
                        post["author_name"],
                        post["text_content"],
                        post["published_at"],
                        int(post.get("reactions_count") or 0),
                        int(post.get("comments_count") or 0),
                        int(post.get("shares_count") or 0),
                        json.dumps(post.get("images") or [], ensure_ascii=False),
                        json.dumps(post.get("hashtags") or [], ensure_ascii=False),
                        json.dumps(post.get("mentions") or [], ensure_ascii=False),
                        json.dumps(post.get("phones") or [], ensure_ascii=False),
                        json.dumps(post.get("iocs") or [], ensure_ascii=False),
                        post.get("source_method") or "public_ssr",
                        now,
                    ),
                )
                new_posts += 1

            if page_dict.get("sync_to_desk"):
                try:
                    _sync_fb_post_to_desk_articles(conn, page_dict, post)
                except Exception as exc:
                    logger.debug(f"Sync Desk FB post ignoré : {exc}")

        total_count = conn.execute(
            "SELECT COUNT(*) FROM facebook_page_posts WHERE page_id = ?",
            (page_id,),
        ).fetchone()[0]

        conn.execute(
            """
            UPDATE facebook_watched_pages
            SET display_name = ?, followers_label = ?, bio = ?, avatar_url = ?,
                last_polled_at = ?, last_status = ?, last_error = ?, posts_count = ?
            WHERE id = ?
            """,
            (
                display_name[:160],
                followers[:80],
                bio[:500],
                avatar_url[:600],
                now,
                status,
                error_msg[:300],
                int(total_count),
                page_id,
            ),
        )
        conn.commit()
        updated_page = dict(conn.execute("SELECT * FROM facebook_watched_pages WHERE id = ?", (page_id,)).fetchone())

    return {
        "page": updated_page,
        "new_posts": new_posts,
        "updated_posts": updated_posts,
        "total_posts": int(updated_page["posts_count"]),
        "status": status,
        "error": error_msg,
    }


async def poll_facebook_page(page_id: int) -> Dict[str, Any]:
    """Interroge passivement une page publique Facebook suivie (+ RSS optionnel) et archive les nouvelles publications."""
    with get_db_connection() as conn:
        row = conn.execute("SELECT * FROM facebook_watched_pages WHERE id = ?", (page_id,)).fetchone()
    if not row:
        raise ValueError(f"Page Facebook #{page_id} introuvable.")
    page = dict(row)

    if is_sovereign_strict_mode():
        raise ValueError("Collecte Facebook externe bloquée : Mode Souverain Strict actif.")

    all_posts: List[Dict[str, Any]] = []
    meta: Dict[str, Any] = {}
    errors: List[str] = []
    ssr_ok = False

    # 1. Lecture publique SSR Facebook (`prefer_curl=True` dans safe_fetch -> Anti-SSRF + TLS + proxy)
    try:
        res = await safe_fetch(
            page["page_url"],
            headers={
                "User-Agent": DEFAULT_USER_AGENT,
                "Accept-Language": "fr-FR,fr;q=0.9,en;q=0.8",
                "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
            },
            timeout=16.0,
            max_bytes=5 * 1024 * 1024,
            prefer_curl=True,
            use_curl_fallback=True,
        )
        if res.status_code == 200 and res.content:
            parsed = await asyncio.to_thread(
                parse_facebook_public_ssr_html,
                res.content.decode("utf-8", errors="replace"),
                page["page_url"],
                page["page_handle"],
            )
            meta = parsed
            if parsed["available"]:
                ssr_ok = True
                all_posts.extend(parsed["posts"])
            else:
                errors.append("Page privée, inexistante ou temporairement restreinte à la connexion par Meta.")
        else:
            errors.append(f"HTTP {res.status_code} retourné par Facebook.")
    except SSRFError:
        raise
    except Exception as exc:
        errors.append(f"Échec lecture publique SSR : {str(exc)[:140]}")

    # 2. Flux RSS optionnel (RSSHub / RSS.app / FetchRSS) si renseigné sur la page
    rss_url = (page.get("rss_url") or "").strip()
    rss_ok = False
    if rss_url:
        try:
            clean_rss = await validate_external_url(rss_url)
            r_rss = await safe_fetch(clean_rss, timeout=14.0, max_bytes=3 * 1024 * 1024, use_curl_fallback=True)
            if r_rss.status_code == 200 and r_rss.content:
                rss_posts = await asyncio.to_thread(
                    parse_facebook_rss_bridge,
                    r_rss.content,
                    page["page_handle"],
                    meta.get("display_name") or page["display_name"] or page["page_handle"],
                    page["page_url"],
                )
                if rss_posts:
                    rss_ok = True
                    seen = {p["post_uid"] for p in all_posts}
                    for rp in rss_posts:
                        if rp["post_uid"] not in seen:
                            seen.add(rp["post_uid"])
                            all_posts.append(rp)
            else:
                errors.append(f"Flux RSS optionnel HTTP {r_rss.status_code}.")
        except Exception as exc:
            errors.append(f"Flux RSS optionnel en erreur : {str(exc)[:120]}")

    status = "ok" if (ssr_ok or rss_ok) else "unavailable"
    err_str = "" if (ssr_ok or rss_ok) else " | ".join(errors)
    return await asyncio.to_thread(
        _persist_poll_results_sync,
        page_id,
        meta=meta,
        posts=all_posts,
        status=status,
        error_msg=err_str,
    )


async def add_and_poll_facebook_page(
    page_input: str,
    *,
    category: str = "Veille SOCMINT",
    rss_url: str = "",
    sync_to_desk: bool = True,
    actor: str = "Analyste SDAT",
    role: str = "analyst",
) -> Dict[str, Any]:
    """Ajoute une page publique Facebook à suivre (ou récupère l'existante) et lance immédiatement sa 1ère collecte."""
    handle, page_url = normalize_facebook_page_input(page_input)
    clean_rss = ""
    if (rss_url or "").strip():
        clean_rss = await validate_external_url(rss_url.strip())

    def _upsert() -> Tuple[int, bool]:
        with get_db_connection() as conn:
            ex = conn.execute(
                "SELECT id FROM facebook_watched_pages WHERE LOWER(page_handle) = LOWER(?)",
                (handle,),
            ).fetchone()
            if ex:
                conn.execute(
                    """
                    UPDATE facebook_watched_pages
                    SET category = ?, rss_url = CASE WHEN ? != '' THEN ? ELSE rss_url END,
                        sync_to_desk = ?, is_active = 1
                    WHERE id = ?
                    """,
                    (category.strip()[:60] or "Veille SOCMINT", clean_rss, clean_rss, 1 if sync_to_desk else 0, ex["id"]),
                )
                conn.commit()
                return int(ex["id"]), False
            cur = conn.execute(
                """
                INSERT INTO facebook_watched_pages (
                    page_handle, page_url, display_name, category, rss_url, sync_to_desk, is_active, created_at
                )
                VALUES (?, ?, ?, ?, ?, ?, 1, ?)
                """,
                (handle, page_url, handle, category.strip()[:60] or "Veille SOCMINT", clean_rss, 1 if sync_to_desk else 0, utc_now_iso()),
            )
            conn.commit()
            return int(cur.lastrowid), True

    page_id, created = await asyncio.to_thread(_upsert)
    if created:
        record_audit_event(actor, role, "facebook_page_added", "facebook_page", page_id, f"{handle} ({page_url})")

    if is_sovereign_strict_mode():
        with get_db_connection() as conn:
            p = dict(conn.execute("SELECT * FROM facebook_watched_pages WHERE id = ?", (page_id,)).fetchone())
        return {"page": p, "new_posts": 0, "updated_posts": 0, "total_posts": int(p["posts_count"]), "status": "sovereign_paused", "error": ""}

    return await poll_facebook_page(page_id)


async def poll_all_facebook_pages() -> Dict[str, Any]:
    """Tâche planifiée APScheduler & action manuelle : actualise toutes les pages Facebook publiques actives."""
    if is_sovereign_strict_mode():
        return {"polled": 0, "new_posts": 0, "skipped_sovereign": True}

    with get_db_connection() as conn:
        ids = [
            int(r["id"])
            for r in conn.execute("SELECT id FROM facebook_watched_pages WHERE is_active = 1 ORDER BY id ASC").fetchall()
        ]
    polled = 0
    total_new = 0
    for idx, pid in enumerate(ids):
        try:
            res = await poll_facebook_page(pid)
            polled += 1
            total_new += int(res.get("new_posts") or 0)
        except Exception as exc:
            logger.debug(f"Poll page FB #{pid} échoué : {exc}")
        if idx + 1 < len(ids):
            await asyncio.sleep(1.2)
    return {"polled": polled, "new_posts": total_new, "skipped_sovereign": False}


def list_facebook_pages_sync() -> List[Dict[str, Any]]:
    with get_db_connection() as conn:
        rows = conn.execute(
            """
            SELECT * FROM facebook_watched_pages
            ORDER BY is_active DESC, posts_count DESC, created_at DESC
            """
        ).fetchall()
    return [dict(r) for r in rows]


def update_facebook_page_sync(
    page_id: int,
    *,
    is_active: Optional[bool] = None,
    sync_to_desk: Optional[bool] = None,
    rss_url: Optional[str] = None,
    category: Optional[str] = None,
) -> Optional[Dict[str, Any]]:
    updates: List[str] = []
    params: List[Any] = []
    if is_active is not None:
        updates.append("is_active = ?")
        params.append(1 if is_active else 0)
    if sync_to_desk is not None:
        updates.append("sync_to_desk = ?")
        params.append(1 if sync_to_desk else 0)
    if rss_url is not None:
        updates.append("rss_url = ?")
        params.append(rss_url.strip()[:500])
    if category is not None:
        updates.append("category = ?")
        params.append(category.strip()[:60] or "Veille SOCMINT")
    if not updates:
        with get_db_connection() as conn:
            r = conn.execute("SELECT * FROM facebook_watched_pages WHERE id = ?", (page_id,)).fetchone()
            return dict(r) if r else None

    params.append(page_id)
    with get_db_connection() as conn:
        cur = conn.execute(f"UPDATE facebook_watched_pages SET {', '.join(updates)} WHERE id = ?", params)
        conn.commit()
        if cur.rowcount == 0:
            return None
        r = conn.execute("SELECT * FROM facebook_watched_pages WHERE id = ?", (page_id,)).fetchone()
        return dict(r) if r else None


def delete_facebook_page_sync(page_id: int, actor: str = "Analyste SDAT", role: str = "analyst") -> bool:
    with get_db_connection() as conn:
        row = conn.execute("SELECT page_handle FROM facebook_watched_pages WHERE id = ?", (page_id,)).fetchone()
        if not row:
            return False
        conn.execute("DELETE FROM facebook_watched_pages WHERE id = ?", (page_id,))
        conn.commit()
    record_audit_event(actor, role, "facebook_page_deleted", "facebook_page", page_id, row["page_handle"])
    return True


def list_facebook_posts_sync(
    *,
    page_id: Optional[int] = None,
    q: Optional[str] = None,
    limit: int = 80,
) -> Dict[str, Any]:
    """Retourne les publications archivées des pages Facebook suivies + corpus stylométrique & chronobiologie auto."""
    lim = max(1, min(200, int(limit)))
    clauses: List[str] = []
    params: List[Any] = []
    if page_id is not None:
        clauses.append("p.page_id = ?")
        params.append(int(page_id))
    if q and q.strip():
        like = f"%{q.strip()}%"
        clauses.append("(p.text_content LIKE ? OR p.author_name LIKE ? OR wp.display_name LIKE ?)")
        params.extend([like, like, like])
    where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""

    with get_db_connection() as conn:
        rows = conn.execute(
            f"""
            SELECT p.*, wp.page_handle, wp.display_name AS page_display_name,
                   wp.avatar_url AS page_avatar_url, wp.page_url AS page_home_url
            FROM facebook_page_posts p
            JOIN facebook_watched_pages wp ON wp.id = p.page_id
            {where_sql}
            ORDER BY p.published_at DESC, p.id DESC
            LIMIT ?
            """,
            [*params, lim],
        ).fetchall()

    posts: List[Dict[str, Any]] = []
    timestamps: List[str] = []
    texts: List[str] = []
    for r in rows:
        d = dict(r)
        for jf, key in (
            ("images_json", "images"),
            ("hashtags_json", "hashtags"),
            ("mentions_json", "mentions"),
            ("phones_json", "phones"),
            ("iocs_json", "iocs"),
        ):
            try:
                d[key] = json.loads(d.pop(jf) or "[]")
            except Exception:
                d[key] = []
        posts.append(d)
        if d.get("published_at"):
            timestamps.append(d["published_at"])
        if d.get("text_content"):
            texts.append(d["text_content"])

    chrono = None
    if page_id is not None and len(timestamps) >= 5:
        try:
            label = posts[0].get("page_display_name") or f"Page FB #{page_id}"
            chrono = analyze_chronobiology_sync(
                timestamps_a=timestamps,
                label_a=f"FB:{label}",
                claimed_tz_offset=3,
                input_tz_offset=0,
            )
        except Exception:
            chrono = None

    return {
        "posts_count": len(posts),
        "posts": posts,
        "stylometry_corpus_sample": "\n\n".join(texts[:30])[:6000],
        "chronobiology": chrono,
    }
