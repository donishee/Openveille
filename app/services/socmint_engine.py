"""
OpenVeille V9.0 — Moteur SOCMINT & Démasquage de Comptes Avatars (Sockpuppet Unmasker).
100 % passif, 100 % légal, 0 clé API obligatoire, 100 % CPU, prêt Docker Windows.

Modules intégrés :
1. Chasseur de Pseudos Multi-Plateformes (62 sites + mutations + extraction bios/avatars/pivots @, style Maigret/Blackbird).
2. Autopsie Forensique d'Avatar (méthode Bellingcat StyleGAN : grille oculaire visuelle `stylegan_grid.png`,
   symétrie/FFT 2D, C2PA/EXIF, clustering multi-comptes pHash DCT + passerelle 1-clic Vérif Image V8.2).
3. Scanner SOCMINT Telegram Public (`t.me/s/` : profil, abonnés, graphe des transferts `Forwarded from`,
   mentions `@`, hashtags, liens, `+253`, IOCs & chronobiologie 24h×7j automatique).
4. Profileur de Lien Social Public (Bluesky API officielle, Reddit JSON, GitHub API, YouTube/TikTok/Facebook/X via yt-dlp).
5. Analyseur de Fil / Commentaires SOCMINT (participants, bots copiés-collés / astroturfing, `+253`, tonalité).
6. Détecteur de Campagnes Coordonnées (CIB / DISARM) sur la base interne OpenVeille + Opérateurs SOCMINT Pro.
7. Persistance SQLite (`socmint_investigations`), rattachement Dossier SDAT & Rapport d'Attribution A4 (SHA-256).
"""

from __future__ import annotations

import asyncio
import hashlib
import html
import io
import json
import logging
import re
import secrets
import shutil
import urllib.parse
from collections import Counter, defaultdict
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import httpx
import numpy as np
from bs4 import BeautifulSoup
from PIL import Image, ImageDraw, ImageOps

from app.core.config import get_settings
from app.core.security import SSRFError, safe_fetch, validate_external_url
from app.database import get_db_connection, record_audit_event, utc_now_iso
from app.services.attribution_forensics import analyze_chronobiology_sync, parse_flexible_timestamps
from app.services.cases_service import add_case_note
from app.services.cti_engine import extract_iocs_from_text
from app.services.forensics_meta import inspect_image_exif_bytes
from app.services.image_forensics import hamming_distance_hex
from app.services.media_lab_pro import (
    analyze_jpeg_dqt_and_fft_sync,
    build_wayback_links,
    check_verify_memory_sync,
    compute_multi_hashes_sync,
)
from app.services.media_verifier import scan_c2pa_and_ai_markers
from app.services.opsec import is_sovereign_strict_mode
from app.services.video_archiver import _extract_info_sync, _normalize_platform

logger = logging.getLogger("openveille.socmint")

# ---------------------------------------------------------------------------
# REGISTRE DE 62 PLATEFORMES PUBLIQUES (INSPIRÉ MAIGRET / BLACKBIRD / SHERLOCK)
# ---------------------------------------------------------------------------
# Format: (name, category, url_template, check_mode, not_found_markers)
# check_mode: "github_api" | "reddit_api" | "bsky_api" | "gravatar" | "telegram" | "html"
SOCMINT_PLATFORMS: List[Tuple[str, str, str, str, Tuple[str, ...]]] = [
    ("Telegram", "Messagerie", "https://t.me/{u}", "telegram", ("if you have telegram, you can contact @",)),
    ("GitHub", "Tech & Dev", "https://github.com/{u}", "github_api", ()),
    ("Reddit", "Forums", "https://www.reddit.com/user/{u}", "reddit_api", ()),
    ("Bluesky", "Réseaux Sociaux", "https://bsky.app/profile/{u}.bsky.social", "bsky_api", ()),
    ("Gravatar", "Identité & Bio", "https://gravatar.com/{u}", "gravatar", ()),
    ("YouTube", "Vidéo", "https://www.youtube.com/@{u}", "html", ("this page isn't available", "404 not found")),
    ("TikTok", "Vidéo", "https://www.tiktok.com/@{u}", "html", ("couldn't find this account", "page not available")),
    ("Instagram", "Réseaux Sociaux", "https://www.instagram.com/{u}/", "html", ("page isn't available", "sorry, this page")),
    ("X / Twitter", "Réseaux Sociaux", "https://x.com/{u}", "html", ("this account doesn't exist", "account suspended")),
    ("Facebook", "Réseaux Sociaux", "https://www.facebook.com/{u}", "html", ("this content isn't available", "page not found")),
    ("Threads", "Réseaux Sociaux", "https://www.threads.net/@{u}", "html", ("sorry, this page", "not found")),
    ("Twitch", "Vidéo", "https://www.twitch.tv/{u}", "html", ("sorry. unless you", "content is unavailable")),
    ("Pinterest", "Réseaux Sociaux", "https://www.pinterest.com/{u}/", "html", ("user not found", "page not found")),
    ("Medium", "Blogs & Liens", "https://medium.com/@{u}", "html", ("page not found", "404", "out of nothing, something")),
    ("Linktree", "Identité & Bio", "https://linktr.ee/{u}", "html", ("the page you’re looking for doesn’t exist", "page not found")),
    ("SoundCloud", "Audio", "https://soundcloud.com/{u}", "html", ("we can't find that user", "page not found")),
    ("Vimeo", "Vidéo", "https://vimeo.com/{u}", "html", ("sorry, we couldn’t find", "page not found")),
    ("Dailymotion", "Vidéo", "https://www.dailymotion.com/{u}", "html", ("page not found", "404")),
    ("VK", "Réseaux Sociaux", "https://vk.com/{u}", "html", ("page not found", "404")),
    ("Mastodon.social", "Réseaux Sociaux", "https://mastodon.social/@{u}", "html", ("the page you are looking for isn't here", "not found")),
    ("Substack", "Blogs & Liens", "https://{u}.substack.com", "html", ("publication not found", "page not found")),
    ("Patreon", "Blogs & Liens", "https://www.patreon.com/{u}", "html", ("page not found", "404")),
    ("Tumblr", "Blogs & Liens", "https://{u}.tumblr.com", "html", ("there's nothing here", "not found")),
    ("Flickr", "Média", "https://www.flickr.com/people/{u}/", "html", ("page not found", "404")),
    ("Quora", "Forums", "https://www.quora.com/profile/{u}", "html", ("page not found", "404")),
    ("Snapchat", "Réseaux Sociaux", "https://www.snapchat.com/add/{u}", "html", ("sorry, we couldn't find", "not found")),
    ("DeviantArt", "Média", "https://www.deviantart.com/{u}", "html", ("page not found", "404")),
    ("Behance", "Média", "https://www.behance.net/{u}", "html", ("oops! we can't find", "404")),
    ("Dribbble", "Média", "https://dribbble.com/{u}", "html", ("whoops, that page is gone", "404")),
    ("GitLab", "Tech & Dev", "https://gitlab.com/{u}", "html", ("the page could not be found", "sign in · gitlab")),
    ("Bitbucket", "Tech & Dev", "https://bitbucket.org/{u}/", "html", ("page not found", "404")),
    ("Keybase", "Identité & Bio", "https://keybase.io/{u}", "html", ("not found", "404")),
    ("HackerNews", "Tech & Dev", "https://news.ycombinator.com/user?id={u}", "html", ("no such user",)),
    ("ProductHunt", "Tech & Dev", "https://www.producthunt.com/@{u}", "html", ("page not found", "404")),
    ("Steam", "Gaming", "https://steamcommunity.com/id/{u}", "html", ("the specified profile could not be found",)),
    ("Chess.com", "Gaming", "https://www.chess.com/member/{u}", "html", ("page not found", "404")),
    ("Lichess", "Gaming", "https://lichess.org/@/{u}", "html", ("page not found", "404")),
    ("Kaggle", "Tech & Dev", "https://www.kaggle.com/{u}", "html", ("we can't find that page", "404")),
    ("HuggingFace", "Tech & Dev", "https://huggingface.co/{u}", "html", ("sorry, we can't find", "404")),
    ("Replit", "Tech & Dev", "https://replit.com/@{u}", "html", ("not found", "404")),
    ("CodePen", "Tech & Dev", "https://codepen.io/{u}", "html", ("404", "page not found")),
    ("Dev.to", "Tech & Dev", "https://dev.to/{u}", "html", ("this page does not exist", "404")),
    ("Hashnode", "Tech & Dev", "https://hashnode.com/@{u}", "html", ("page not found", "404")),
    ("WordPress", "Blogs & Liens", "https://{u}.wordpress.com", "html", ("doesn't exist", "do you want to register")),
    ("About.me", "Identité & Bio", "https://about.me/{u}", "html", ("page not found", "404")),
    ("BuyMeACoffee", "Blogs & Liens", "https://www.buymeacoffee.com/{u}", "html", ("page not found", "404")),
    ("Ko-fi", "Blogs & Liens", "https://ko-fi.com/{u}", "html", ("page not found", "404")),
    ("Blogger", "Blogs & Liens", "https://{u}.blogspot.com", "html", ("blog not found", "sorry, the blog")),
    ("SlideShare", "Documents", "https://www.slideshare.net/{u}", "html", ("page not found", "404")),
    ("Scribd", "Documents", "https://www.scribd.com/{u}", "html", ("page not found", "404")),
    ("Wattpad", "Blogs & Liens", "https://www.wattpad.com/user/{u}", "html", ("user not found", "page not found")),
    ("Goodreads", "Communautés", "https://www.goodreads.com/{u}", "html", ("page not found", "404")),
    ("Last.fm", "Audio", "https://www.last.fm/user/{u}", "html", ("page not found", "404")),
    ("Bandcamp", "Audio", "https://{u}.bandcamp.com", "html", ("sorry, that something isn't here", "not found")),
    ("Mixcloud", "Audio", "https://www.mixcloud.com/{u}/", "html", ("page not found", "404")),
    ("Genius", "Audio", "https://genius.com/{u}", "html", ("page not found", "404")),
    ("DockerHub", "Tech & Dev", "https://hub.docker.com/u/{u}", "html", ("page not found", "404")),
    ("NPM", "Tech & Dev", "https://www.npmjs.com/~{u}", "html", ("page not found", "404")),
    ("PyPI", "Tech & Dev", "https://pypi.org/user/{u}/", "html", ("page not found", "404")),
    ("Beacons.ai", "Identité & Bio", "https://beacons.ai/{u}", "html", ("page not found", "404")),
    ("Carrd", "Identité & Bio", "https://{u}.carrd.co", "html", ("page not found", "404")),
    ("Kick", "Vidéo", "https://kick.com/{u}", "html", ("page not found", "404")),
]

_HANDLE_CLEAN_RE = re.compile(r"[^A-Za-z0-9._-]")
_AT_MENTION_RE = re.compile(r"(?<![A-Za-z0-9._-])@([A-Za-z0-9_.-]{3,35})")
_HASHTAG_RE = re.compile(r"#([\w\u0600-\u06FF]{2,40})", flags=re.UNICODE)
_EMAIL_RE = re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,12}\b")
_PHONE_DJ_INTL_RE = re.compile(
    r"(?:\+?253[\s.\-]?(?:77|21|27)(?:[\s.\-]?\d{2}){3}|\b77(?:[\s.\-]?\d{2}){3}\b|\+\d{1,3}[\s.\-]?\d{2,4}(?:[\s.\-]?\d{2,4}){2,3})"
)
_URL_RE = re.compile(r"https?://[^\s<>\"'()]+")

_INFLUENCE_TONE_KEYWORDS: Dict[str, Tuple[str, ...]] = {
    "mobilisation_alerte": (
        "partagez massivement", "faites tourner", "urgent", "alerte", "descendez", "boycott",
        "share widely", "breaking", "wake up", "عاجل", "انشر", "مظاهرة", "انتفاضة",
    ),
    "hostilite_attaque": (
        "traître", "traitre", "corrompu", "dictateur", "ennemi", "menteur", "escroc",
        "traitor", "corrupt", "regime", "scammer", "خائن", "فاسد", "عدو",
    ),
    "rumeur_desinfo": (
        "source sûre", "on nous cache", "médias mentent", "vidéo censurée", "avant suppression",
        "they hide", "leaked video", "censored", "فيديو مسرب", "الحقيقة المخفية",
    ),
}


def _ensure_socmint_root() -> Path:
    d = (Path(get_settings().verify_dir).resolve() / "socmint").resolve()
    d.mkdir(parents=True, exist_ok=True)
    return d


def _clean_username(raw: str) -> str:
    s = (raw or "").strip().lstrip("@")
    if "://" in s:
        p = urllib.parse.urlparse(s).path.strip("/")
        s = p.split("/")[-1].lstrip("@") if p else s
    s = _HANDLE_CLEAN_RE.sub("", s)
    if len(s) < 2 or len(s) > 48:
        raise ValueError("Pseudo invalide (2 à 48 caractères alphanumériques, `.`, `_`, `-`).")
    return s


def generate_username_mutations(username: str) -> List[str]:
    """Génère des variantes réalistes d'un pseudo pour la chasse multi-comptes (Djibouti / international)."""
    u = _clean_username(username)
    base_no_digits = re.sub(r"\d+$", "", u).strip("._-")
    variants: List[str] = []

    def _add(cand: str) -> None:
        c = _HANDLE_CLEAN_RE.sub("", cand).strip("._-")
        if 2 <= len(c) <= 42 and c.lower() != u.lower() and c.lower() not in {v.lower() for v in variants}:
            variants.append(c)

    if "_" in u:
        _add(u.replace("_", "."))
        _add(u.replace("_", ""))
    if "." in u:
        _add(u.replace(".", "_"))
        _add(u.replace(".", ""))
    if base_no_digits and base_no_digits.lower() != u.lower():
        _add(base_no_digits)
    root = base_no_digits or u
    for suf in ("253", "_253", "dj", "_dj", "officiel", "official", "1"):
        _add(f"{root}{suf}")
    return variants[:8]


def _save_socmint_investigation_sync(
    *,
    target_handle: str,
    target_kind: str,
    risk_score: int,
    summary: str,
    data: Dict[str, Any],
    case_code: Optional[str] = None,
    avatar_asset: str = "",
    avatar_dhash: str = "",
    avatar_phash: str = "",
    actor: str = "Analyste SDAT",
    role: str = "analyst",
) -> Dict[str, Any]:
    code = case_code or f"SOC-{datetime.now(timezone.utc).strftime('%Y%m%d')}-{secrets.token_hex(3).upper()}"
    score = max(0, min(100, int(risk_score)))
    level = "critical" if score >= 75 else ("high" if score >= 55 else ("medium" if score >= 30 else "low"))
    now = utc_now_iso()

    with get_db_connection() as conn:
        cur = conn.execute(
            """
            INSERT INTO socmint_investigations (
                case_code, target_handle, target_kind, risk_score, risk_level, summary,
                avatar_asset, avatar_dhash, avatar_phash, data_json, captured_by, created_at
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                code,
                target_handle[:180],
                target_kind[:32],
                score,
                level,
                summary[:500],
                avatar_asset[:120],
                avatar_dhash[:32],
                avatar_phash[:32],
                json.dumps(data, ensure_ascii=False),
                actor[:80],
                now,
            ),
        )
        inv_id = int(cur.lastrowid)
        conn.commit()

    record_audit_event(
        actor=actor,
        role=role,
        action="socmint_investigation_created",
        target_type="socmint_investigation",
        target_id=inv_id,
        detail=f"{code} | {target_kind} | {target_handle[:60]} | risk={score}",
    )
    return get_socmint_investigation_sync(inv_id)  # type: ignore[return-value]


# ---------------------------------------------------------------------------
# MOTEUR 1 : CHASSEUR DE PSEUDOS 62 PLATEFORMES + PIVOTS RÉCURSIFS
# ---------------------------------------------------------------------------

def _extract_meta_from_html(html_text: str, url: str) -> Dict[str, Any]:
    soup = BeautifulSoup(html_text[:180_000], "lxml")
    title = ""
    og_title = soup.find("meta", property="og:title")
    if og_title and og_title.get("content"):
        title = str(og_title["content"]).strip()
    elif soup.title and soup.title.string:
        title = soup.title.string.strip()

    bio = ""
    for prop in ("og:description", "description"):
        m = soup.find("meta", property=prop) or soup.find("meta", attrs={"name": prop})
        if m and m.get("content"):
            bio = str(m["content"]).strip()
            break

    avatar_url = ""
    og_img = soup.find("meta", property="og:image")
    if og_img and og_img.get("content"):
        cand = str(og_img["content"]).strip()
        if cand.startswith(("http://", "https://")) and not any(
            skip in cand.lower() for skip in ("favicon", "default_avatar", "og-default", "logo_only")
        ):
            avatar_url = cand

    blob = f"{title}\n{bio}"
    mentions = sorted({m.lower() for m in _AT_MENTION_RE.findall(blob)})[:8]
    emails = sorted({e.lower() for e in _EMAIL_RE.findall(blob)})[:5]
    links = [u for u in _URL_RE.findall(bio) if urllib.parse.urlparse(u).netloc != urllib.parse.urlparse(url).netloc][:5]
    return {
        "display_name": title[:140],
        "bio": bio[:320],
        "avatar_url": avatar_url[:500],
        "secondary_handles": mentions,
        "emails": emails,
        "links": links,
    }


async def _probe_single_platform(
    client: httpx.AsyncClient,
    sem: asyncio.Semaphore,
    username: str,
    spec: Tuple[str, str, str, str, Tuple[str, ...]],
) -> Optional[Dict[str, Any]]:
    name, category, url_tpl, mode, not_found = spec
    profile_url = url_tpl.format(u=urllib.parse.quote(username, safe="._-"))

    async with sem:
        try:
            if mode == "github_api":
                r = await client.get(f"https://api.github.com/users/{urllib.parse.quote(username, safe='._-')}")
                if r.status_code != 200:
                    return None
                d = r.json()
                bio = str(d.get("bio") or "")
                blog = str(d.get("blog") or "")
                bio_parts = [bio]
                if d.get("location"):
                    bio_parts.append(f"Lieu: {d['location']}")
                if d.get("created_at"):
                    bio_parts.append(f"Créé: {str(d['created_at'])[:10]}")
                return {
                    "platform": name,
                    "category": category,
                    "url": d.get("html_url") or profile_url,
                    "username": username,
                    "display_name": str(d.get("name") or d.get("login") or username)[:140],
                    "bio": " | ".join(p for p in bio_parts if p)[:320],
                    "avatar_url": str(d.get("avatar_url") or "")[:500],
                    "secondary_handles": sorted({m.lower() for m in _AT_MENTION_RE.findall(bio)})[:6],
                    "emails": [str(d["email"])] if d.get("email") else [],
                    "links": [blog] if blog.startswith("http") else [],
                    "verified_method": "API officielle GitHub",
                }

            if mode == "reddit_api":
                r = await client.get(
                    f"https://www.reddit.com/user/{urllib.parse.quote(username, safe='._-')}/about.json",
                    headers={"User-Agent": "OpenVeille-SDAT-OSINT/9.0"},
                )
                if r.status_code != 200:
                    return None
                d = (r.json() or {}).get("data") or {}
                if not d.get("name") or d.get("is_suspended"):
                    return None
                sub = d.get("subreddit") or {}
                created_iso = (
                    datetime.fromtimestamp(float(d["created_utc"]), tz=timezone.utc).strftime("%Y-%m-%d")
                    if d.get("created_utc")
                    else ""
                )
                icon = str(d.get("icon_img") or sub.get("icon_img") or "").split("?")[0]
                return {
                    "platform": name,
                    "category": category,
                    "url": profile_url,
                    "username": username,
                    "display_name": str(sub.get("title") or d.get("name") or username)[:140],
                    "bio": f"{str(sub.get('public_description') or '')} | Karma: {d.get('total_karma', 0)} {f'| Créé: {created_iso}' if created_iso else ''}".strip()[:320],
                    "avatar_url": icon if icon.startswith("http") else "",
                    "secondary_handles": [],
                    "emails": [],
                    "links": [],
                    "verified_method": "JSON officiel Reddit",
                }

            if mode == "bsky_api":
                actor_q = username if "." in username else f"{username}.bsky.social"
                r = await client.get(
                    "https://public.api.bsky.app/xrpc/app.bsky.actor.getProfile",
                    params={"actor": actor_q},
                )
                if r.status_code != 200:
                    return None
                d = r.json() or {}
                if not d.get("did"):
                    return None
                bio = str(d.get("description") or "")
                return {
                    "platform": name,
                    "category": category,
                    "url": f"https://bsky.app/profile/{d.get('handle', actor_q)}",
                    "username": str(d.get("handle") or actor_q),
                    "display_name": str(d.get("displayName") or d.get("handle") or username)[:140],
                    "bio": f"{bio} | Abonnés: {d.get('followersCount', 0)} · Posts: {d.get('postsCount', 0)}".strip()[:320],
                    "avatar_url": str(d.get("avatar") or "")[:500],
                    "secondary_handles": sorted({m.lower() for m in _AT_MENTION_RE.findall(bio)})[:6],
                    "emails": sorted({e.lower() for e in _EMAIL_RE.findall(bio)})[:4],
                    "links": _URL_RE.findall(bio)[:4],
                    "verified_method": "API publique Bluesky",
                }

            if mode == "gravatar":
                r = await client.get(f"https://en.gravatar.com/{urllib.parse.quote(username, safe='._-')}.json")
                if r.status_code != 200:
                    return None
                entry = ((r.json() or {}).get("entry") or [None])[0]
                if not entry:
                    return None
                return {
                    "platform": name,
                    "category": category,
                    "url": str(entry.get("profileUrl") or profile_url),
                    "username": username,
                    "display_name": str(entry.get("displayName") or entry.get("preferredUsername") or username)[:140],
                    "bio": str(entry.get("aboutMe") or "")[:320],
                    "avatar_url": str(entry.get("thumbnailUrl") or "")[:500],
                    "secondary_handles": [],
                    "emails": [],
                    "links": [str(u.get("value") or "") for u in (entry.get("urls") or []) if u.get("value")][:5],
                    "verified_method": "JSON officiel Gravatar",
                }

            if mode == "telegram":
                r = await client.get(profile_url)
                if r.status_code != 200:
                    return None
                txt = r.text
                if "tgme_page_title" not in txt:
                    return None
                soup = BeautifulSoup(txt, "lxml")
                t_el = soup.select_one(".tgme_page_title")
                d_el = soup.select_one(".tgme_page_description")
                e_el = soup.select_one(".tgme_page_extra")
                img_el = soup.select_one("img.tgme_page_photo_image")
                title = t_el.get_text(" ", strip=True) if t_el else username
                if not title or title.lower().startswith("telegram: contact"):
                    return None
                bio = " ".join(filter(None, [d_el.get_text(" ", strip=True) if d_el else "", e_el.get_text(" ", strip=True) if e_el else ""]))
                return {
                    "platform": name,
                    "category": category,
                    "url": profile_url,
                    "username": username,
                    "display_name": title[:140],
                    "bio": bio[:320],
                    "avatar_url": str(img_el.get("src") or "")[:500] if img_el else "",
                    "secondary_handles": sorted({m.lower() for m in _AT_MENTION_RE.findall(bio)})[:6],
                    "emails": sorted({e.lower() for e in _EMAIL_RE.findall(bio)})[:4],
                    "links": _URL_RE.findall(bio)[:4],
                    "verified_method": "Page publique Telegram",
                }

            # Mode HTML standard avec garde anti-faux-positifs
            r = await client.get(profile_url)
            if r.status_code != 200:
                return None
            final_path = urllib.parse.urlparse(str(r.url)).path.lower()
            if any(bad in final_path for bad in ("/login", "/signin", "/404", "/error", "/suspended")):
                return None
            low_body = r.text[:140_000].lower()
            if any(nf in low_body for nf in not_found):
                return None
            meta = _extract_meta_from_html(r.text, str(r.url))
            # Vérification de pertinence : le pseudo ou un titre non générique doit apparaître
            generic_titles = {"instagram", "tiktok", "facebook", "x", "twitter", "youtube", "login", "sign in", "404"}
            if (meta["display_name"] or "").strip().lower() in generic_titles and username.lower() not in low_body:
                return None
            return {
                "platform": name,
                "category": category,
                "url": str(r.url),
                "username": username,
                **meta,
                "verified_method": "Probe HTML public",
            }
        except Exception:
            return None


async def run_username_hunt(
    username: str,
    *,
    include_mutations: bool = False,
    save_investigation: bool = True,
    actor: str = "Analyste SDAT",
    role: str = "analyst",
) -> Dict[str, Any]:
    """
    Chasse un pseudo (et optionnellement ses mutations) sur 62 plateformes publiques,
    extrait avatars, bios et pivots secondaires `@handles`, et persiste l'enquête.
    """
    clean_u = _clean_username(username)
    mutations = generate_username_mutations(clean_u)

    if is_sovereign_strict_mode():
        payload = {
            "username": clean_u,
            "blocked_by_sovereign_mode": True,
            "platforms_checked": 0,
            "hits_count": 0,
            "hits": [],
            "mutations_suggested": mutations,
            "discovered_pivots": {"secondary_handles": [], "emails": [], "avatars": []},
            "scanned_at": utc_now_iso(),
        }
        return payload

    proxy = (get_settings().outbound_http_proxy or "").strip() or None
    sem = asyncio.Semaphore(14)
    headers = {
        "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36",
        "Accept-Language": "fr-FR,fr;q=0.9,en;q=0.8",
    }

    hits: List[Dict[str, Any]] = []
    checked_count = 0

    async with httpx.AsyncClient(timeout=8.5, follow_redirects=True, headers=headers, proxy=proxy) as client:
        tasks = [_probe_single_platform(client, sem, clean_u, spec) for spec in SOCMINT_PLATFORMS]
        checked_count += len(tasks)
        results = await asyncio.gather(*tasks, return_exceptions=True)
        for res in results:
            if isinstance(res, dict):
                hits.append(res)

        if include_mutations and mutations:
            # Tester les 4 premières mutations sur les 8 plateformes à plus fort taux de réutilisation
            top_specs = SOCMINT_PLATFORMS[:10]
            mut_tasks = [
                _probe_single_platform(client, sem, mut, spec)
                for mut in mutations[:4]
                for spec in top_specs
            ]
            checked_count += len(mut_tasks)
            mut_res = await asyncio.gather(*mut_tasks, return_exceptions=True)
            seen_urls = {h["url"] for h in hits}
            for res in mut_res:
                if isinstance(res, dict) and res["url"] not in seen_urls:
                    res["is_mutation"] = True
                    seen_urls.add(res["url"])
                    hits.append(res)

    # Agréger les pivots récursifs découverts dans les bios
    sec_handles = sorted({h for item in hits for h in (item.get("secondary_handles") or []) if h.lower() != clean_u.lower()})[:20]
    emails = sorted({e for item in hits for e in (item.get("emails") or [])})[:12]
    avatars = [
        {"platform": item["platform"], "url": item["avatar_url"], "display_name": item["display_name"]}
        for item in hits
        if item.get("avatar_url")
    ][:12]

    # Score indicatif : 0 ou 1 seul hit sans empreinte ailleurs = plus suspect d'un compte jetable/avatar isolé
    risk_score = 65 if len(hits) <= 1 else (35 if len(hits) <= 3 else 15)
    summary = (
        f"Pseudo '{clean_u}' détecté sur {len(hits)} plateforme(s) sur {checked_count} testées"
        f"{f' · {len(sec_handles)} pivot(s) @ découvert(s)' if sec_handles else ''}"
        f"{f' · {len(avatars)} avatar(s) extractible(s)' if avatars else ''}."
    )

    payload: Dict[str, Any] = {
        "username": clean_u,
        "blocked_by_sovereign_mode": False,
        "platforms_checked": checked_count,
        "hits_count": len(hits),
        "hits": hits,
        "mutations_suggested": mutations,
        "discovered_pivots": {
            "secondary_handles": sec_handles,
            "emails": emails,
            "avatars": avatars,
        },
        "scanned_at": utc_now_iso(),
    }

    if save_investigation:
        inv = await asyncio.to_thread(
            _save_socmint_investigation_sync,
            target_handle=f"@{clean_u}",
            target_kind="username",
            risk_score=risk_score,
            summary=summary,
            data=payload,
            actor=actor,
            role=role,
        )
        payload["investigation"] = inv
    return payload


# ---------------------------------------------------------------------------
# MOTEUR 2 : AUTOPSIE FORENSIQUE D'AVATAR (STYLEGAN BELLINGCAT + CLUSTERING pHash)
# ---------------------------------------------------------------------------

def _render_stylegan_eye_grid_png(raw_bytes: bytes) -> Tuple[bytes, Dict[str, Any]]:
    """
    Superpose la grille géométrique StyleGAN (méthode Bellingcat / Graphika) :
    - Tous les visages StyleGAN / ThisPersonDoesNotExist placent les yeux exactement sur (37%, 47%) et (63%, 47%),
      le nez à y=63% et la bouche à y=78% dans un carré 1:1.
    Calcule également la symétrie bilatérale des deux zones oculaires et le score de géométrie StyleGAN.
    """
    with Image.open(io.BytesIO(raw_bytes)) as im:
        rgb = ImageOps.exif_transpose(im).convert("RGB")
        orig_w, orig_h = rgb.size
        aspect = round(orig_w / float(max(1, orig_h)), 3)
        is_square = abs(aspect - 1.0) <= 0.04
        is_ai_std_dim = orig_w in (256, 512, 768, 1024, 1536, 2048) and orig_h == orig_w

        # Mesure de symétrie / contraste autour des coordonnées fixes des yeux StyleGAN (37%, 47%) & (63%, 47%)
        work = rgb.resize((256, 256), Image.Resampling.BILINEAR).convert("L")
        g = np.asarray(work, dtype=np.float32)
        eye_y = int(256 * 0.47)
        left_x = int(256 * 0.37)
        right_x = int(256 * 0.63)
        patch_l = g[eye_y - 14 : eye_y + 14, left_x - 18 : left_x + 18]
        patch_r = np.fliplr(g[eye_y - 14 : eye_y + 14, right_x - 18 : right_x + 18])

        pl_c = patch_l - float(np.mean(patch_l))
        pr_c = patch_r - float(np.mean(patch_r))
        eye_sym = float(np.sum(pl_c * pr_c) / (np.linalg.norm(pl_c) * np.linalg.norm(pr_c) + 1e-6))
        eye_contrast = float(0.5 * (np.std(patch_l) + np.std(patch_r)))

        # Dessiner la grille visuelle Bellingcat sur un aperçu 512x512 max
        vis = rgb.copy()
        if vis.width > 560:
            ratio = 560.0 / float(vis.width)
            vis = vis.resize((560, max(1, int(vis.height * ratio))), Image.Resampling.LANCZOS)
        vw, vh = vis.size
        draw = ImageDraw.Draw(vis)

        ey = int(vh * 0.47)
        lx = int(vw * 0.37)
        rx = int(vw * 0.63)
        ny = int(vh * 0.63)
        my = int(vh * 0.78)
        cx = vw // 2

        # Ligne horizontale des yeux (cyan) + axe vertical médian + repères nez/bouche
        draw.line([(0, ey), (vw, ey)], fill="#22d3ee", width=2)
        draw.line([(cx, 0), (cx, vh)], fill="#94a3b8", width=1)
        draw.line([(int(vw * 0.30), ny), (int(vw * 0.70), ny)], fill="#facc15", width=1)
        draw.line([(int(vw * 0.30), my), (int(vw * 0.70), my)], fill="#f97316", width=1)

        # Cibles oculaires StyleGAN (rose)
        r_rad = max(12, int(vw * 0.055))
        for ex in (lx, rx):
            draw.ellipse([ex - r_rad, ey - r_rad, ex + r_rad, ey + r_rad], outline="#f43f5e", width=3)
            draw.line([(ex - r_rad - 6, ey), (ex + r_rad + 6, ey)], fill="#f43f5e", width=2)
            draw.line([(ex, ey - r_rad - 6), (ex, ey + r_rad + 6)], fill="#f43f5e", width=2)

        buf = io.BytesIO()
        vis.save(buf, format="PNG", optimize=True)
        return buf.getvalue(), {
            "width": orig_w,
            "height": orig_h,
            "aspect_ratio": aspect,
            "is_square": is_square,
            "is_ai_standard_dim": is_ai_std_dim,
            "eye_symmetry_corr": round(eye_sym, 3),
            "eye_zone_contrast": round(eye_contrast, 1),
        }


def _find_avatar_cluster_matches_sync(hashes: Dict[str, str], exclude_code: str = "") -> List[Dict[str, Any]]:
    """Recherche si cet avatar (normal, miroir, pHash DCT) a déjà été vu sur d'autres comptes ou vérifications SDAT."""
    matches: List[Dict[str, Any]] = []
    dh = hashes["dhash_hex"]
    dhm = hashes["dhash_mirror_hex"]
    ph = hashes["phash_hex"]
    phm = hashes["phash_mirror_hex"]

    with get_db_connection() as conn:
        rows = conn.execute(
            """
            SELECT id, case_code, target_handle, target_kind, risk_score, avatar_dhash, avatar_phash, created_at
            FROM socmint_investigations
            WHERE avatar_dhash != '' AND case_code != ?
            ORDER BY created_at DESC
            LIMIT 2000
            """,
            (exclude_code,),
        ).fetchall()

    for r in rows:
        rd = r["avatar_dhash"] or ""
        rp = r["avatar_phash"] or ""
        dist = 99
        kind = ""
        if len(rd) == 16:
            d0 = hamming_distance_hex(dh, rd)
            dm = hamming_distance_hex(dhm, rd)
            if min(d0, dm) <= 7:
                dist = min(d0, dm)
                kind = "Miroir (dHash)" if dm < d0 else "Avatar identique (dHash)"
        if len(rp) == 16:
            p0 = hamming_distance_hex(ph, rp)
            pm = hamming_distance_hex(phm, rp)
            if min(p0, pm) <= 8 and min(p0, pm) < dist:
                dist = min(p0, pm)
                kind = "Avatar recadré/filtré miroir (pHash)" if pm < p0 else "Avatar recadré/filtré (pHash DCT)"
        if dist <= 8:
            matches.append({
                "source": "Enquête SOCMINT SDAT",
                "id": int(r["id"]),
                "ref_code": r["case_code"],
                "target": r["target_handle"],
                "distance": dist,
                "match_kind": kind,
                "created_at": r["created_at"],
            })

    # Croiser aussi avec la mémoire Vérif Média V8.2 (`verify_fingerprints`)
    vm = check_verify_memory_sync(hashes)
    if vm:
        matches.append({
            "source": "Labo Vérif Média V8.2",
            "id": vm["verify_id"],
            "ref_code": vm["verify_code"],
            "target": vm["title"],
            "distance": vm["distance"],
            "match_kind": vm["match_kind"],
            "created_at": vm["created_at"],
        })

    return matches[:15]


async def analyze_avatar_forensics(
    *,
    raw_bytes: Optional[bytes] = None,
    avatar_url: str = "",
    target_handle: str = "Avatar suspect",
    actor: str = "Analyste SDAT",
    role: str = "analyst",
) -> Dict[str, Any]:
    """
    Autopsie complète d'une photo de profil (fichier uploadé ou URL publique) :
    - Grille d'alignement oculaire StyleGAN (Bellingcat)
    - Spectre FFT 2D, Tables JPEG DQT, EXIF, C2PA / marqueurs IA
    - Clustering pHash/dHash contre tous les comptes déjà enquêtés par la SDAT
    """
    clean_url = ""
    if raw_bytes is None:
        if not avatar_url.strip():
            raise ValueError("Fournissez une image d'avatar ou une URL publique.")
        clean_url = await validate_external_url(avatar_url.strip())
        res = await safe_fetch(clean_url, timeout=12.0, max_bytes=12 * 1024 * 1024, use_curl_fallback=True)
        if res.status_code >= 400 or not res.content:
            raise ValueError(f"Impossible de télécharger l'avatar (HTTP {res.status_code}).")
        raw_bytes = res.content

    try:
        with Image.open(io.BytesIO(raw_bytes)) as im:
            im.verify()
    except Exception as exc:
        raise ValueError(f"Fichier image avatar invalide : {exc}")

    case_code = f"SOC-{datetime.now(timezone.utc).strftime('%Y%m%d')}-{secrets.token_hex(3).upper()}"
    session_dir = _ensure_socmint_root() / case_code
    session_dir.mkdir(parents=True, exist_ok=True)

    def _cpu_autopsy() -> Dict[str, Any]:
        (session_dir / "avatar.jpg").write_bytes(raw_bytes)
        grid_png, geom = _render_stylegan_eye_grid_png(raw_bytes)
        (session_dir / "stylegan_grid.png").write_bytes(grid_png)

        exif = inspect_image_exif_bytes(raw_bytes, None)
        c2pa = scan_c2pa_and_ai_markers(raw_bytes)
        dqt_fft = analyze_jpeg_dqt_and_fft_sync(raw_bytes)
        hashes = compute_multi_hashes_sync(raw_bytes)
        cluster_matches = _find_avatar_cluster_matches_sync(hashes, exclude_code=case_code)
        sha256 = hashlib.sha256(raw_bytes).hexdigest()

        # Calcul transparent du score Visage IA / Compte Avatar (0..100)
        ai_score = 0
        signals: List[str] = []

        if c2pa["has_ai_marker"]:
            ai_score += 55
            signals.append(f"Signature IA explicite dans les métadonnées : {', '.join(c2pa['markers'])}")
        if c2pa["has_c2pa"]:
            ai_score += 20
            signals.append("Conteneur C2PA Content Credentials présent.")
        if geom["is_ai_standard_dim"]:
            ai_score += 22
            signals.append(f"Dimension exacte standard générateur IA ({geom['width']}×{geom['height']} px, ratio 1:1).")
        elif geom["is_square"]:
            ai_score += 8
            signals.append(f"Format carré exact 1:1 ({geom['width']}×{geom['height']} px) — vérifiez si les yeux tombent au centre des cibles roses StyleGAN.")
        if geom["is_square"] and geom["eye_symmetry_corr"] >= 0.42 and geom["eye_zone_contrast"] >= 16.0:
            ai_score += 18
            signals.append(f"Forte symétrie bilatérale sur les coordonnées oculaires StyleGAN (corr={geom['eye_symmetry_corr']}).")
        if not exif.get("has_exif"):
            ai_score += 10
            signals.append("Aucune métadonnée appareil photo EXIF (nettoyée par réseau social ou générée synthétiquement).")
        if dqt_fft.get("fft_hf_ratio") is not None and float(dqt_fft["fft_hf_ratio"]) < 10.5:
            ai_score += 15
            signals.append(f"Spectre FFT très lissé ({dqt_fft['fft_hf_ratio']}% hautes fréquences — typique diffusion/IA).")
        if cluster_matches:
            signals.append(f"ALERTE MULTI-COMPTES : avatar déjà détecté sur {len(cluster_matches)} autre(s) enquête(s) SDAT !")

        ai_score = min(100, ai_score)
        overall_risk = min(100, max(ai_score, 75 if cluster_matches else ai_score))

        if cluster_matches:
            verdict = f"ALERTE MULTI-COMPTES ({overall_risk}/100) : cet avatar est déjà lié à {cluster_matches[0]['ref_code']} ({cluster_matches[0]['target']}) !"
        elif ai_score >= 60:
            verdict = f"FORTE SUSPICION VISAGE IA / STYLEGAN ({ai_score}/100) : inspectez la grille oculaire et lancez une recherche inversée."
        elif ai_score >= 30:
            verdict = f"INDICES MIXTES ({ai_score}/100) : vérifiez si les pupilles s'alignent sur les cibles StyleGAN et testez l'avatar sur TinEye/Yandex."
        else:
            verdict = f"Profil technique naturel ({ai_score}/100) : testez tout de même l'avatar en recherche inversée pour vérifier qu'il n'est pas volé."

        return {
            "sha256": sha256,
            "avatar_url": clean_url,
            "avatar_asset": "avatar.jpg",
            "grid_asset": "stylegan_grid.png",
            "geometry": geom,
            "exif": exif,
            "c2pa": c2pa,
            "dqt_fft": dqt_fft,
            "hashes": hashes,
            "cluster_matches": cluster_matches,
            "ai_face_score": ai_score,
            "overall_risk": overall_risk,
            "signals": signals,
            "verdict": verdict,
        }

    report = await asyncio.to_thread(_cpu_autopsy)
    inv = await asyncio.to_thread(
        _save_socmint_investigation_sync,
        target_handle=target_handle[:160],
        target_kind="avatar",
        risk_score=report["overall_risk"],
        summary=report["verdict"],
        data=report,
        case_code=case_code,
        avatar_asset="avatar.jpg",
        avatar_dhash=report["hashes"]["dhash_hex"],
        avatar_phash=report["hashes"]["phash_hex"],
        actor=actor,
        role=role,
    )
    report["investigation"] = inv
    return report


# ---------------------------------------------------------------------------
# MOTEUR 3 : SOCMINT TELEGRAM DEEP SCAN + PROFILAGE URL + FIL/CIB + DORKS
# ---------------------------------------------------------------------------

async def scan_telegram_channel_socmint(
    channel_input: str,
    *,
    claimed_tz_offset: int = 3,
    actor: str = "Analyste SDAT",
    role: str = "analyst",
) -> Dict[str, Any]:
    """
    Scanne en profondeur un canal Telegram public (`t.me/s/<canal>`, 0 clé API) :
    - Profil, bio, abonnés, avatar
    - Graphe des transferts (`Forwarded from`) et mentions `@` (qui relaye qui)
    - Top #hashtags, liens, numéros `+253`, IOCs
    - Chronobiologie 24h×7j & inférence du fuseau horaire réel automatique !
    """
    handle = _clean_username(channel_input)
    if is_sovereign_strict_mode():
        raise ValueError("Scan Telegram externe bloqué : Mode Souverain Strict actif.")

    url = f"https://t.me/s/{handle}"
    res = await safe_fetch(url, timeout=15.0, max_bytes=4 * 1024 * 1024, use_curl_fallback=True)
    if res.status_code >= 400 or not res.content:
        raise ValueError(f"Canal public Telegram '@{handle}' inaccessible ou inexistant (HTTP {res.status_code}).")

    def _parse_tg(html_str: str) -> Dict[str, Any]:
        soup = BeautifulSoup(html_str, "lxml")
        title_el = soup.select_one(".tgme_channel_info_header_title") or soup.select_one(".tgme_page_title")
        bio_el = soup.select_one(".tgme_channel_info_description") or soup.select_one(".tgme_page_description")
        sub_el = soup.select_one(".tgme_channel_info_counter .counter_value")
        avatar_el = soup.select_one(".tgme_channel_info_header .tgme_page_photo_image img") or soup.select_one("img.tgme_page_photo_image")

        title = title_el.get_text(" ", strip=True) if title_el else f"@{handle}"
        bio = bio_el.get_text(" ", strip=True) if bio_el else ""
        subscribers = sub_el.get_text(" ", strip=True) if sub_el else ""
        avatar_url = str(avatar_el.get("src") or "") if avatar_el else ""

        posts: List[Dict[str, Any]] = []
        forwards: Counter[str] = Counter()
        mentions: Counter[str] = Counter()
        hashtags: Counter[str] = Counter()
        ext_links: Counter[str] = Counter()
        phones = set()
        timestamps: List[str] = []
        all_texts: List[str] = [bio]

        for wrap in soup.select(".tgme_widget_message_wrap"):
            txt_el = wrap.select_one(".tgme_widget_message_text")
            text = txt_el.get_text(" ", strip=True) if txt_el else ""
            time_el = wrap.select_one("time[datetime]")
            dt_iso = str(time_el["datetime"]) if time_el and time_el.get("datetime") else ""
            views_el = wrap.select_one(".tgme_widget_message_views")
            views = views_el.get_text(strip=True) if views_el else ""
            fwd_el = wrap.select_one(".tgme_widget_message_forwarded_from_name")
            fwd_name = fwd_el.get_text(" ", strip=True) if fwd_el else ""
            fwd_href = str(fwd_el.get("href") or "") if fwd_el and fwd_el.name == "a" else ""

            if fwd_name:
                fwd_key = fwd_href.replace("https://t.me/", "@").split("/")[0] if fwd_href.startswith("https://t.me/") else fwd_name
                forwards[fwd_key] += 1
            if dt_iso:
                timestamps.append(dt_iso)
            if text:
                all_texts.append(text)
                for m in _AT_MENTION_RE.findall(text):
                    if m.lower() != handle.lower():
                        mentions[f"@{m.lower()}"] += 1
                for ht in _HASHTAG_RE.findall(text):
                    hashtags[f"#{ht.lower()}"] += 1
                for ph in _PHONE_DJ_INTL_RE.findall(text):
                    phones.add(ph.strip())
                for u in _URL_RE.findall(text):
                    dom = urllib.parse.urlparse(u).netloc.lower()
                    if dom and "t.me" not in dom:
                        ext_links[dom] += 1

            if text or fwd_name:
                posts.append({
                    "datetime": dt_iso,
                    "text": text[:320],
                    "views": views,
                    "forwarded_from": fwd_name,
                })

        joined = "\n".join(all_texts)
        iocs = [{"ioc_type": i["ioc_type"], "value_defanged": i["value_defanged"]} for i in extract_iocs_from_text(joined)[:15]]

        chrono = None
        if len(timestamps) >= 5:
            try:
                chrono = analyze_chronobiology_sync(
                    timestamps_a=timestamps,
                    label_a=f"@{handle}",
                    claimed_tz_offset=claimed_tz_offset,
                )
            except Exception:
                chrono = None

        fwd_ratio = round(sum(forwards.values()) / float(max(1, len(posts))) * 100.0, 1)
        risk = 20
        if fwd_ratio >= 50:
            risk += 30
        if chrono and chrono["profile_a"]["tz_mismatch_alert"]:
            risk += 30
        if chrono and chrono["profile_a"]["bot_score"] >= 55:
            risk += 25
        risk = min(100, risk)

        return {
            "handle": handle,
            "channel_url": f"https://t.me/{handle}",
            "title": title[:160],
            "bio": bio[:500],
            "subscribers": subscribers,
            "avatar_url": avatar_url,
            "posts_analyzed": len(posts),
            "forward_ratio_pct": fwd_ratio,
            "top_forwarded_sources": [{"source": k, "count": v} for k, v in forwards.most_common(12)],
            "top_mentions": [{"handle": k, "count": v} for k, v in mentions.most_common(15)],
            "top_hashtags": [{"tag": k, "count": v} for k, v in hashtags.most_common(15)],
            "top_external_domains": [{"domain": k, "count": v} for k, v in ext_links.most_common(10)],
            "phones_found": sorted(phones)[:12],
            "iocs": iocs,
            "recent_posts": posts[-15:][::-1],
            "stylometry_corpus_sample": "\n".join(p["text"] for p in posts[-20:] if p["text"])[:4500],
            "chronobiology": chrono,
            "risk_score": risk,
            "scanned_at": utc_now_iso(),
        }

    parsed = await asyncio.to_thread(_parse_tg, res.content.decode("utf-8", errors="replace"))
    summary = (
        f"Canal Telegram @{handle} ({parsed['title']}, {parsed['subscribers'] or '?'} abonnés) : "
        f"{parsed['posts_analyzed']} posts, {parsed['forward_ratio_pct']}% transferts, "
        f"{len(parsed['top_forwarded_sources'])} source(s) relayée(s)."
    )
    inv = await asyncio.to_thread(
        _save_socmint_investigation_sync,
        target_handle=f"tg:@{handle}",
        target_kind="telegram",
        risk_score=parsed["risk_score"],
        summary=summary,
        data=parsed,
        actor=actor,
        role=role,
    )
    parsed["investigation"] = inv
    return parsed


async def profile_social_url_socmint(
    url: str,
    *,
    actor: str = "Analyste SDAT",
    role: str = "analyst",
) -> Dict[str, Any]:
    """Profile un lien social public (TikTok, YouTube, Facebook, X, Instagram, Bluesky, Reddit, Telegram) sans téléchargement lourd."""
    clean_url = await validate_external_url(url)
    if is_sovereign_strict_mode():
        raise ValueError("Profilage URL sociale bloqué : Mode Souverain Strict actif.")

    parsed_u = urllib.parse.urlparse(clean_url)
    host = parsed_u.netloc.lower()

    if "t.me" in host:
        seg = [p for p in parsed_u.path.split("/") if p and p != "s"]
        if seg:
            return await scan_telegram_channel_socmint(seg[0], actor=actor, role=role)

    # Extraction métadonnées publiques rapides via yt-dlp (`download=False`) avec fallback HTML OpenGraph
    profile: Dict[str, Any] = {
        "url": clean_url,
        "platform": _normalize_platform("", clean_url),
        "title": "",
        "author": "",
        "handle": "",
        "upload_date": "",
        "description": "",
        "view_count": None,
        "like_count": None,
        "comment_count": None,
        "thumbnail": "",
        "hashtags": [],
        "mentions": [],
        "phones": [],
        "iocs": [],
        "archive_links": build_wayback_links(clean_url),
        "profiled_at": utc_now_iso(),
    }

    try:
        info = await asyncio.to_thread(_extract_info_sync, clean_url, False, None)
        if info:
            profile["platform"] = _normalize_platform(str(info.get("extractor") or info.get("extractor_key") or ""), clean_url)
            profile["title"] = str(info.get("title") or "")[:240]
            profile["author"] = str(info.get("uploader") or info.get("channel") or "")[:140]
            profile["handle"] = str(info.get("uploader_id") or info.get("channel_id") or "")[:100]
            ud = str(info.get("upload_date") or "")
            profile["upload_date"] = f"{ud[:4]}-{ud[4:6]}-{ud[6:8]}" if len(ud) == 8 and ud.isdigit() else ud
            profile["description"] = str(info.get("description") or "")[:1200]
            profile["view_count"] = info.get("view_count")
            profile["like_count"] = info.get("like_count")
            profile["comment_count"] = info.get("comment_count")
            profile["thumbnail"] = str(info.get("thumbnail") or "")[:500]
    except Exception:
        # Repli HTML OpenGraph sécurisé
        res = await safe_fetch(clean_url, timeout=12.0, max_bytes=3 * 1024 * 1024, use_curl_fallback=True)
        if res.status_code < 400 and res.content:
            meta = _extract_meta_from_html(res.content.decode("utf-8", errors="replace"), clean_url)
            profile["title"] = meta["display_name"]
            profile["description"] = meta["bio"]
            profile["thumbnail"] = meta["avatar_url"]

    blob = f"{profile['title']}\n{profile['description']}"
    profile["hashtags"] = sorted({f"#{h.lower()}" for h in _HASHTAG_RE.findall(blob)})[:20]
    profile["mentions"] = sorted({f"@{m.lower()}" for m in _AT_MENTION_RE.findall(blob)})[:20]
    profile["phones"] = sorted(set(_PHONE_DJ_INTL_RE.findall(blob)))[:12]
    profile["iocs"] = [{"ioc_type": i["ioc_type"], "value_defanged": i["value_defanged"]} for i in extract_iocs_from_text(blob)[:12]]

    inv = await asyncio.to_thread(
        _save_socmint_investigation_sync,
        target_handle=profile["handle"] or profile["author"] or clean_url[:90],
        target_kind="social_url",
        risk_score=25,
        summary=f"Profilage {profile['platform']} : {profile['author'] or profile['title'][:80]} ({profile['upload_date'] or 'date N/A'}).",
        data=profile,
        actor=actor,
        role=role,
    )
    profile["investigation"] = inv
    return profile


def analyze_social_thread_sync(
    raw_text: str,
    platform: str = "facebook",
    *,
    save_investigation: bool = True,
    actor: str = "Analyste SDAT",
    role: str = "analyst",
) -> Dict[str, Any]:
    """
    Analyse un fil de posts/commentaires copié depuis Facebook, TikTok, X, WhatsApp ou Telegram :
    - Participants (`@handles` + auteurs en début de ligne), #hashtags, liens, numéros `+253`, emails, IOCs
    - Détection d'astroturfing / commentaires copiés-collés en meute (similarité Jaccard >= 0.72)
    - Marqueurs d'influence / propagande / mobilisation (FR/EN/AR)
    - Extraction chronobiologique automatique si >= 5 horodatages présents.
    """
    text = (raw_text or "").strip()
    if len(text) < 20:
        raise ValueError("Collez un fil de commentaires ou de publications d'au moins 20 caractères.")

    lines = [ln.strip() for ln in text.splitlines() if len(ln.strip()) >= 3]
    mentions = Counter(f"@{m.lower()}" for m in _AT_MENTION_RE.findall(text))
    hashtags = Counter(f"#{h.lower()}" for h in _HASHTAG_RE.findall(text))
    urls = sorted(set(_URL_RE.findall(text)))[:25]
    phones = sorted(set(p.strip() for p in _PHONE_DJ_INTL_RE.findall(text)))[:20]
    emails = sorted(set(e.lower() for e in _EMAIL_RE.findall(text)))[:15]
    iocs = [{"ioc_type": i["ioc_type"], "value_defanged": i["value_defanged"]} for i in extract_iocs_from_text(text)[:20]]

    # Extraire les auteurs potentiels en début de ligne ("Nom Prénom : message" ou "Pseudo - message")
    authors: Counter[str] = Counter()
    messages: List[str] = []
    for ln in lines:
        m_auth = re.match(r"^(?:\[[^\]]+\]\s*)?([@A-Za-zÀ-ÿ\u0600-\u06FF0-9_.\- ]{2,36})\s*[:\-–]\s+(.{6,})$", ln)
        if m_auth:
            auth = m_auth.group(1).strip()
            msg = m_auth.group(2).strip()
            if not auth.lower().startswith(("http", "www")):
                authors[auth] += 1
            messages.append(msg)
        elif len(ln) >= 18:
            messages.append(ln)

    # Détection de commentaires copiés-collés / meute coordonnée (Jaccard mots >= 0.72)
    token_sets = [
        (msg, set(re.findall(r"[\w\u0600-\u06FF]{3,}", msg.lower())))
        for msg in messages[:300]
        if len(msg) >= 22
    ]
    used = set()
    spam_clusters: List[Dict[str, Any]] = []
    for i in range(len(token_sets)):
        if i in used or len(token_sets[i][1]) < 3:
            continue
        group = [token_sets[i][0]]
        for j in range(i + 1, len(token_sets)):
            if j in used or len(token_sets[j][1]) < 3:
                continue
            inter = len(token_sets[i][1] & token_sets[j][1])
            union = len(token_sets[i][1] | token_sets[j][1])
            if union > 0 and (inter / float(union)) >= 0.72:
                used.add(j)
                group.append(token_sets[j][0])
        if len(group) >= 2:
            used.add(i)
            spam_clusters.append({"count": len(group), "sample_text": group[0][:220]})
    spam_clusters.sort(key=lambda c: c["count"], reverse=True)

    # Marqueurs d'influence / tonalité
    low_all = text.lower()
    tone_hits: Dict[str, List[str]] = {}
    for cat, kws in _INFLUENCE_TONE_KEYWORDS.items():
        found = [kw for kw in kws if kw in low_all]
        if found:
            tone_hits[cat] = found

    # Chronobiologie si horodatages détectés
    chrono = None
    dts = parse_flexible_timestamps(text)
    if len(dts) >= 5:
        try:
            chrono = analyze_chronobiology_sync(timestamps_a=text, label_a=f"Fil {platform}")
        except Exception:
            chrono = None

    risk = min(100, len(spam_clusters) * 28 + len(tone_hits) * 15 + (15 if phones else 0))
    summary = (
        f"Analyse fil {platform} ({len(lines)} lignes) : {len(authors) + len(mentions)} compte(s), "
        f"{len(spam_clusters)} cluster(s) copié-collé/astroturfing, {len(phones)} n° tél, {len(iocs)} IOC."
    )

    result: Dict[str, Any] = {
        "platform": platform,
        "lines_count": len(lines),
        "top_authors": [{"name": k, "count": v} for k, v in authors.most_common(20)],
        "top_mentions": [{"handle": k, "count": v} for k, v in mentions.most_common(20)],
        "top_hashtags": [{"tag": k, "count": v} for k, v in hashtags.most_common(20)],
        "urls": urls,
        "phones": phones,
        "emails": emails,
        "iocs": iocs,
        "copypaste_clusters": spam_clusters[:12],
        "influence_tone_hits": tone_hits,
        "chronobiology": chrono,
        "risk_score": risk,
        "summary": summary,
        "analyzed_at": utc_now_iso(),
    }

    if save_investigation:
        inv = _save_socmint_investigation_sync(
            target_handle=f"Fil {platform} ({len(lines)} msgs)",
            target_kind="thread",
            risk_score=risk,
            summary=summary,
            data=result,
            actor=actor,
            role=role,
        )
        result["investigation"] = inv
    return result


def detect_internal_cib_campaigns_sync(hours: int = 72, window_minutes: int = 35) -> Dict[str, Any]:
    """
    Détecte les campagnes coordonnées / amplifications rapides (CIB — DISARM) directement dans la base OpenVeille :
    repère les événements ou récits publiés par >= 3 sources/canaux distincts dans une fenêtre serrée (<= 35 min)
    et identifie le Patient Zéro.
    """
    hrs = max(6, min(720, int(hours)))
    cutoff = (datetime.now(timezone.utc) - timedelta(hours=hrs)).isoformat()

    with get_db_connection() as conn:
        rows = conn.execute(
            """
            SELECT id, title, title_fr, source_name, engine, url, published_at, ai_cluster_id, image_recycled_flag
            FROM articles
            WHERE published_at >= ?
            ORDER BY published_at ASC
            LIMIT 1200
            """,
            (cutoff,),
        ).fetchall()

    # Grouper par ai_cluster_id OU empreinte lexicale normalisée des 5 mots les plus longs du titre
    groups: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
    for r in rows:
        d = dict(r)
        if d.get("ai_cluster_id"):
            key = f"cluster:{d['ai_cluster_id']}"
        else:
            t = (d.get("title_fr") or d.get("title") or "").lower()
            toks = sorted({w for w in re.findall(r"[\w\u0600-\u06FF]{4,}", t)})
            if len(toks) < 3:
                continue
            key = "sig:" + "|".join(toks[:4])
        groups[key].append(d)

    campaigns: List[Dict[str, Any]] = []
    for key, items in groups.items():
        # Trier par date et chercher la rafale la plus dense sur <= window_minutes
        parsed: List[Tuple[datetime, Dict[str, Any]]] = []
        for it in items:
            try:
                dt = datetime.fromisoformat(str(it["published_at"]).replace("Z", "+00:00"))
                parsed.append((dt, it))
            except ValueError:
                continue
        parsed.sort(key=lambda x: x[0])
        if len(parsed) < 3:
            continue

        best_burst: List[Tuple[datetime, Dict[str, Any]]] = []
        for i in range(len(parsed)):
            t0 = parsed[i][0]
            burst = [parsed[i]]
            seen_src = {str(parsed[i][1]["source_name"]).lower()}
            for j in range(i + 1, len(parsed)):
                if (parsed[j][0] - t0).total_seconds() <= window_minutes * 60:
                    sn = str(parsed[j][1]["source_name"]).lower()
                    if sn not in seen_src:
                        seen_src.add(sn)
                        burst.append(parsed[j])
                else:
                    break
            if len(burst) > len(best_burst):
                best_burst = burst

        if len(best_burst) >= 3:
            span_min = round((best_burst[-1][0] - best_burst[0][0]).total_seconds() / 60.0, 1)
            has_tg = any(b[1]["engine"] == "telegram" for b in best_burst)
            has_recycled = any(b[1].get("image_recycled_flag") for b in best_burst)
            coord_score = min(100, 45 + len(best_burst) * 10 + (15 if span_min <= 15 else 0) + (15 if has_recycled else 0))
            disarm_tags = ["T0049 — Amplification coordonnée multi-sources"]
            if has_tg:
                disarm_tags.append("T0104 — Relais Telegram rapide")
            if has_recycled:
                disarm_tags.append("T0085 — Recyclage visuel hors contexte")

            p0 = best_burst[0][1]
            campaigns.append({
                "campaign_key": key,
                "headline": p0.get("title_fr") or p0.get("title") or "",
                "patient_zero_source": p0["source_name"],
                "patient_zero_at": p0["published_at"],
                "patient_zero_article_id": int(p0["id"]),
                "distinct_sources_count": len(best_burst),
                "burst_span_minutes": span_min,
                "coordination_score": coord_score,
                "disarm_tags": disarm_tags,
                "amplifiers": [
                    {
                        "article_id": int(b[1]["id"]),
                        "source": b[1]["source_name"],
                        "engine": b[1]["engine"],
                        "published_at": b[1]["published_at"],
                        "delay_min": round((b[0] - best_burst[0][0]).total_seconds() / 60.0, 1),
                    }
                    for b in best_burst[:12]
                ],
            })

    campaigns.sort(key=lambda c: (c["coordination_score"], c["distinct_sources_count"]), reverse=True)
    return {
        "hours_analyzed": hrs,
        "window_minutes": window_minutes,
        "campaigns_detected": len(campaigns),
        "campaigns": campaigns[:20],
        "analyzed_at": utc_now_iso(),
    }


def build_socmint_dorks(
    query: str,
    city: str = "Djibouti",
    date_from: str = "",
    date_to: str = "",
) -> Dict[str, Any]:
    """Génère des opérateurs SOCMINT de précision prêts à cliquer sur les 8 grands réseaux sociaux."""
    q = (query or "").strip()
    if len(q) < 2:
        raise ValueError("Saisissez un mot-clé, un nom, un pseudo ou un numéro.")
    date_part = ""
    if re.match(r"^\d{4}-\d{2}-\d{2}$", date_from or ""):
        date_part += f" after:{date_from}"
    if re.match(r"^\d{4}-\d{2}-\d{2}$", date_to or ""):
        date_part += f" before:{date_to}"
    city_part = f' "{city.strip()}"' if city.strip() else ""

    def _g(expr: str) -> str:
        return f"https://www.google.com/search?q={urllib.parse.quote(expr.strip())}"

    dorks = [
        {"platform": "Facebook (Posts & Pages)", "query": f'site:facebook.com "{q}"{city_part}{date_part}', "url": _g(f'site:facebook.com "{q}"{city_part}{date_part}')},
        {"platform": "Facebook (Groupes & Commentaires)", "query": f'site:facebook.com/groups "{q}"{city_part}{date_part}', "url": _g(f'site:facebook.com/groups "{q}"{city_part}{date_part}')},
        {"platform": "TikTok (Profils & Vidéos)", "query": f'site:tiktok.com "{q}"{city_part}{date_part}', "url": _g(f'site:tiktok.com "{q}"{city_part}{date_part}')},
        {"platform": "X / Twitter (Posts & Réponses)", "query": f'site:x.com "{q}"{city_part}{date_part}', "url": _g(f'site:x.com "{q}"{city_part}{date_part}')},
        {"platform": "Telegram (Canaux & Messages)", "query": f'site:t.me "{q}"{date_part}', "url": _g(f'site:t.me "{q}"{date_part}')},
        {"platform": "Instagram (Bios & Publications)", "query": f'site:instagram.com "{q}"{city_part}{date_part}', "url": _g(f'site:instagram.com "{q}"{city_part}{date_part}')},
        {"platform": "LinkedIn (Profils & Postes)", "query": f'site:linkedin.com/in "{q}"{city_part}', "url": _g(f'site:linkedin.com/in "{q}"{city_part}')},
        {"platform": "YouTube (Chaînes & Commentaires)", "query": f'site:youtube.com "{q}"{city_part}{date_part}', "url": _g(f'site:youtube.com "{q}"{city_part}{date_part}')},
        {"platform": "Sites .dj & Documents PDF/DOCX", "query": f'(site:.dj OR filetype:pdf OR filetype:docx) "{q}"{date_part}', "url": _g(f'(site:.dj OR filetype:pdf OR filetype:docx) "{q}"{date_part}')},
    ]
    return {"query": q, "city": city, "date_from": date_from, "date_to": date_to, "dorks": dorks}


# ---------------------------------------------------------------------------
# PERSISTANCE, CONSULTATION, RATTACHEMENT DOSSIER & RAPPORT A4 SHA-256
# ---------------------------------------------------------------------------

def list_socmint_investigations_sync(limit: int = 40) -> List[Dict[str, Any]]:
    lim = max(1, min(limit, 150))
    with get_db_connection() as conn:
        rows = conn.execute(
            """
            SELECT id, case_code, target_handle, target_kind, risk_score, risk_level,
                   summary, avatar_asset, case_id, captured_by, created_at
            FROM socmint_investigations
            ORDER BY created_at DESC, id DESC
            LIMIT ?
            """,
            (lim,),
        ).fetchall()
    return [dict(r) for r in rows]


def get_socmint_investigation_sync(inv_id: int) -> Optional[Dict[str, Any]]:
    with get_db_connection() as conn:
        row = conn.execute("SELECT * FROM socmint_investigations WHERE id = ?", (inv_id,)).fetchone()
    if not row:
        return None
    d = dict(row)
    try:
        d["data"] = json.loads(d.get("data_json") or "{}")
    except Exception:
        d["data"] = {}
    d.pop("data_json", None)
    return d


def resolve_socmint_asset_sync(inv_id: int, filename: str) -> Tuple[Path, str]:
    clean = Path(filename).name
    if not clean or clean != filename or ".." in clean:
        raise ValueError("Nom de fichier invalide.")
    inv = get_socmint_investigation_sync(inv_id)
    if not inv:
        raise ValueError("Enquête SOCMINT introuvable.")
    root = _ensure_socmint_root()
    sdir = (root / inv["case_code"]).resolve()
    target = (sdir / clean).resolve()
    if not str(target).startswith(str(sdir)) or not target.is_file():
        raise ValueError("Asset SOCMINT introuvable.")
    mime = "image/png" if target.suffix.lower() == ".png" else "image/jpeg"
    return target, mime


def attach_socmint_to_case_sync(
    inv_id: int,
    case_id: int,
    note: str = "",
    actor: str = "Analyste SDAT",
    role: str = "analyst",
) -> Dict[str, Any]:
    inv = get_socmint_investigation_sync(inv_id)
    if not inv:
        raise ValueError(f"Enquête SOCMINT #{inv_id} introuvable.")
    with get_db_connection() as conn:
        c_row = conn.execute("SELECT id, code_ref FROM case_files WHERE id = ?", (case_id,)).fetchone()
        if not c_row:
            raise ValueError(f"Dossier #{case_id} introuvable.")
        conn.execute("UPDATE socmint_investigations SET case_id = ? WHERE id = ?", (case_id, inv_id))
        conn.commit()

    body = [
        f"[SOCMINT / ANTI-AVATAR {inv['case_code']}] Cible : {inv['target_handle']} ({inv['target_kind'].upper()})",
        f"Score d'alerte : {inv['risk_score']}/100 ({inv['risk_level']})",
        f"Synthèse : {inv['summary']}",
    ]
    if note.strip():
        body.append(f"Note analyste : {note.strip()[:500]}")
    add_case_note(case_id, "\n".join(body), author=actor)
    record_audit_event(actor, role, "socmint_attached_case", "socmint_investigation", inv_id, f"{inv['case_code']} -> {c_row['code_ref']}")
    return get_socmint_investigation_sync(inv_id)  # type: ignore[return-value]


def delete_socmint_investigation_sync(inv_id: int, actor: str = "Analyste SDAT", role: str = "analyst") -> bool:
    with get_db_connection() as conn:
        row = conn.execute("SELECT case_code FROM socmint_investigations WHERE id = ?", (inv_id,)).fetchone()
        if not row:
            return False
        conn.execute("DELETE FROM socmint_investigations WHERE id = ?", (inv_id,))
        conn.commit()
    try:
        sdir = (_ensure_socmint_root() / row["case_code"]).resolve()
        if str(sdir).startswith(str(_ensure_socmint_root())) and sdir.is_dir():
            shutil.rmtree(sdir, ignore_errors=True)
    except OSError:
        pass
    record_audit_event(actor, role, "socmint_deleted", "socmint_investigation", inv_id, row["case_code"])
    return True


def render_socmint_report_html(inv_id: int) -> str:
    inv = get_socmint_investigation_sync(inv_id)
    if not inv:
        raise ValueError("Enquête SOCMINT introuvable.")
    e = html.escape
    payload_json = json.dumps(inv.get("data") or {}, ensure_ascii=False, sort_keys=True)
    sha256 = hashlib.sha256(payload_json.encode("utf-8")).hexdigest()
    badge_col = "#991b1b" if inv["risk_score"] >= 55 else ("#92400e" if inv["risk_score"] >= 30 else "#065f46")
    d = inv.get("data") or {}

    details_rows = ""
    if inv["target_kind"] == "username":
        for h in (d.get("hits") or [])[:30]:
            details_rows += f"<tr><td>{e(str(h.get('platform')))}</td><td>{e(str(h.get('display_name') or ''))}</td><td>{e(str(h.get('bio') or '')[:140])}</td><td style='word-break:break-all;'>{e(str(h.get('url') or ''))}</td></tr>"
    elif inv["target_kind"] == "stylometry":
        for r in (d.get("rankings") or [])[:10]:
            details_rows += f"<tr><td><strong>{e(str(r.get('candidate_name')))}</strong></td><td><strong>{r.get('score_pct')}%</strong></td><td>N-gram {r.get('char_ngram_pct')}% · Burrows {r.get('burrows_delta_pct')}%</td><td>{e(', '.join(r.get('shared_tics') or []))}</td></tr>"
    elif inv["target_kind"] == "avatar":
        for s in (d.get("signals") or []):
            details_rows += f"<tr><td>Signal Avatar</td><td colspan='3'>{e(str(s))}</td></tr>"
    elif inv["target_kind"] == "telegram":
        for f in (d.get("top_forwarded_sources") or [])[:12]:
            details_rows += f"<tr><td>Transfert Telegram</td><td>{e(str(f.get('source')))}</td><td>{f.get('count')} fois</td><td>Canal relayé</td></tr>"
    elif inv["target_kind"] == "chronobiology":
        pa = d.get("profile_a") or {}
        details_rows += f"<tr><td>Sommeil détecté</td><td>{e(str(pa.get('sleep_window_eat') or ''))}</td><td>Fuseau probable : {e(str(pa.get('inferred_tz_label') or ''))}</td><td>Score Bot : {pa.get('bot_score')}/100</td></tr>"
    if not details_rows:
        details_rows = f"<tr><td colspan='4'>{e(str(inv['summary']))}</td></tr>"

    return f"""<!DOCTYPE html>
<html lang="fr"><head><meta charset="utf-8" />
<title>Rapport SOCMINT &amp; Attribution SDAT — {e(inv['case_code'])}</title>
<style>
  @page {{ size: A4; margin: 16mm; }}
  body {{ font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif; color: #0f172a; padding: 24px; }}
  .hdr {{ border-bottom: 3px solid #0f172a; padding-bottom: 12px; margin-bottom: 16px; }}
  .banner {{ background: {badge_col}; color: #fff; padding: 12px 14px; border-radius: 6px; margin-bottom: 14px; font-weight: 700; font-size: 13px; }}
  .hash {{ font-family: ui-monospace, Menlo, monospace; font-size: 11px; word-break: break-all; background: #0f172a; color: #38bdf8; padding: 8px 10px; border-radius: 4px; }}
  table {{ width: 100%; border-collapse: collapse; font-size: 11.5px; margin-top: 10px; }}
  th, td {{ border: 1px solid #cbd5e1; padding: 6px 8px; text-align: left; vertical-align: top; }}
  th {{ background: #e2e8f0; }}
  @media print {{ .no-print {{ display: none; }} body {{ padding: 0; }} }}
</style></head><body>
  <div class="no-print" style="text-align:right;margin-bottom:10px;">
    <button onclick="window.print()" style="background:#0f172a;color:#fff;border:none;padding:8px 14px;border-radius:6px;cursor:pointer;font-weight:600;">Imprimer / Enregistrer en PDF</button>
  </div>
  <div class="hdr">
    <div style="font-size:11px;text-transform:uppercase;color:#475569;font-weight:700;">Police Nationale de Djibouti — SDAT · Centre SOCMINT &amp; Anti-Avatar V9.0</div>
    <h1 style="margin:4px 0 0;font-size:20px;">Rapport d'Attribution &amp; Renseignement Social ({e(inv['target_kind'].upper())})</h1>
    <div style="font-size:12px;color:#334155;">Référence : <strong>{e(inv['case_code'])}</strong> · Cible : <strong>{e(inv['target_handle'])}</strong> · {e(str(inv['created_at']))} par {e(str(inv['captured_by']))}</div>
  </div>
  <div class="banner">Score d'alerte : {inv['risk_score']}/100 ({e(inv['risk_level'].upper())}) — {e(inv['summary'])}</div>
  <div class="hash">Empreinte d'intégrité SHA-256 : {sha256}</div>
  <table>
    <thead><tr><th>Élément / Plateforme</th><th>Valeur / Identité</th><th>Indice / Métrique</th><th>Détail / Lien</th></tr></thead>
    <tbody>{details_rows}</tbody>
  </table>
</body></html>"""
