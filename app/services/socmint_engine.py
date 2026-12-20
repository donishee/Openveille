"""
OpenVeille V9.3 — Moteur SOCMINT & Démasquage de Comptes Avatars (Sockpuppet Unmasker).
100 % passif, 100 % légal, 0 clé API obligatoire, 100 % CPU, prêt Docker Windows, 0 UKMTO.

Modules intégrés et durcis (V9.1 -> V9.3) :
1. Chasseur de Pseudos Multi-Signaux (62 plateformes, standard Maigret/WhatsMyName) :
   - Routage complet via `safe_fetch` (anti-SSRF par saut 301/302, TLS, proxy SOCKS5/HTTP, `curl_cffi`)
   - Zéro fuite OPSEC (UA neutre `DEFAULT_USER_AGENT`), support Gravatar par hash SHA-256/MD5 d'e-mail,
     validation DNS sous-domaines, `Accept-Language: en-US`, télémétrie honnête WAF/rate-limit.
2. Autopsie Forensique d'Avatar Nouvelle Génération :
   - Détection faciale et 5 points repères réels via **YuNet ONNX CPU** (`face_detection_yunet_2023mar.onnx`),
     hook optionnel classifieur ONNX INT8 CPU, grille Bellingcat sur vraies coordonnées oculaires
   - FFT 2D à résolution native (fenêtre de Hann 2D, pics périodiques GAN/VAE, pente radiale) + résidu bruit SRM 3×3
   - Sémantique C2PA/JUMBF réelle (`digitalCapture` authentique vs `trainedAlgorithmicMedia` IA) + PNG zTXt/iTXt + IPTC/XMP
   - Clustering Multi-Index Hashing O(1) (`phash_q0..q3`) + `center_dhash` (masques circulaires / recadrages).
3. Scanner Telegram Public Paginé (`t.me/s/?before=...`) + Graphe transferts corrigé (`@s` éliminé) + Profileur URL durci.
4. Analyseur de Fils Multi-Formats (WhatsApp Android/iOS/+253, JSON, multi-lignes FB/TikTok/X) + NLP Corne de l'Afrique
   (FR / AR normalisé / Somali / Amharique / EN) + SimHash 64-bits O(N) avec unicité d'auteur.
5. Détecteur interne CIB / DISARM Multi-Signaux (CooRnet / CIB-Mango-Tree) : tri récent DESC, tokens sémantiques
   partagés, filtre anti-faux-positifs syndication presse grade A/B, taxonomie DISARM exacte (T0049/T0084/T0086/T0104).
6. Chaîne Probante Immuable : bundle JSON canonique sur disque (`EVIDENCE_DIR/socmint/`), SHA-256 figé,
   scellé `evidence_seals` lors du rattachement Dossier SDAT, endpoint `/verify` & Rapport A4 complet.
"""

from __future__ import annotations

import asyncio
import base64
import hashlib
import hmac
import html
import io
import json
import logging
import math
import random
import re
import secrets
import shutil
import threading
import urllib.parse
from collections import Counter, defaultdict
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Set, Tuple

import numpy as np
from bs4 import BeautifulSoup
from PIL import Image, ImageDraw, ImageOps

from app.core.config import get_settings
from app.core.security import (
    DEFAULT_USER_AGENT,
    PayloadTooLargeError,
    SSRFError,
    safe_fetch,
    sanitize_telegram_handle,
    validate_external_url,
)
from app.database import get_db_connection, record_audit_event, utc_now_iso, verify_audit_chain_sync
from app.services.attribution_forensics import (
    analyze_chronobiology_sync,
    normalize_arabic_text,
    normalize_multilingual_text,
    parse_flexible_timestamps,
)
from app.services.cases_service import add_case_note
from app.services.clustering import extract_semantic_tokens
from app.services.cti_engine import extract_iocs_from_text
from app.services.forensics_meta import _ensure_evidence_dir, inspect_image_exif_bytes
from app.services.image_forensics import hamming_distance_hex
from app.services.media_lab_pro import (
    analyze_jpeg_dqt_and_fft_sync,
    build_wayback_links,
    check_verify_memory_sync,
    compute_multi_hashes_sync,
    generate_noise_residual_png_sync,
)
from app.services.media_verifier import scan_c2pa_and_ai_markers
from app.services.opsec import is_sovereign_strict_mode, sanitize_image_bytes_to_jpeg
from app.services.video_archiver import _extract_info_sync, _normalize_platform

logger = logging.getLogger("openveille.socmint")

# ---------------------------------------------------------------------------
# REGISTRE DE 62 PLATEFORMES PUBLIQUES (STANDARD MAIGRET / WHATSMYNAME)
# ---------------------------------------------------------------------------
# Format: (name, category, url_template, check_mode, absence_markers)
# Note : Aucun marqueur "404" nu sur-permissif ; apostrophes normalisées en ASCII `'`.
SOCMINT_PLATFORMS: List[Tuple[str, str, str, str, Tuple[str, ...]]] = [
    ("Telegram", "Messagerie", "https://t.me/{u}", "telegram", ("if you have telegram, you can contact @",)),
    ("GitHub", "Tech & Dev", "https://github.com/{u}", "github_api", ()),
    ("Reddit", "Forums", "https://www.reddit.com/user/{u}", "reddit_api", ()),
    ("Bluesky", "Réseaux Sociaux", "https://bsky.app/profile/{u}.bsky.social", "bsky_api", ()),
    ("Gravatar", "Identité & Bio", "https://gravatar.com/{u}", "gravatar", ()),
    ("YouTube", "Vidéo", "https://www.youtube.com/@{u}", "html", ("this page isn't available", "cette page n'est pas disponible", "404 not found")),
    ("TikTok", "Vidéo", "https://www.tiktok.com/@{u}", "html", ("couldn't find this account", "page not available", "impossible de trouver ce compte")),
    ("Instagram", "Réseaux Sociaux", "https://www.instagram.com/{u}/", "html", ("page isn't available", "sorry, this page", "cette page n'est malheureusement pas disponible")),
    ("X / Twitter", "Réseaux Sociaux", "https://x.com/{u}", "html", ("this account doesn't exist", "account suspended", "ce compte n'existe pas")),
    ("Facebook", "Réseaux Sociaux", "https://www.facebook.com/{u}", "html", ("this content isn't available", "ce contenu n'est pas disponible", "page not found")),
    ("Threads", "Réseaux Sociaux", "https://www.threads.net/@{u}", "html", ("sorry, this page", "page isn't available", "cette page n'est pas disponible")),
    ("Twitch", "Vidéo", "https://www.twitch.tv/{u}", "html", ("sorry. unless you've got a time machine", "content is unavailable")),
    ("Pinterest", "Réseaux Sociaux", "https://www.pinterest.com/{u}/", "html", ("user not found", "page not found", "we couldn't find that page")),
    ("Medium", "Blogs & Liens", "https://medium.com/@{u}", "html", ("page not found", "out of nothing, something")),
    ("Linktree", "Identité & Bio", "https://linktr.ee/{u}", "html", ("the page you're looking for doesn't exist", "page not found")),
    ("SoundCloud", "Audio", "https://soundcloud.com/{u}", "html", ("we can't find that user", "page not found")),
    ("Vimeo", "Vidéo", "https://vimeo.com/{u}", "html", ("sorry, we couldn't find that page", "page not found")),
    ("Dailymotion", "Vidéo", "https://www.dailymotion.com/{u}", "html", ("page not found", "page introuvable")),
    ("VK", "Réseaux Sociaux", "https://vk.com/{u}", "html", ("page not found", "profile is deleted")),
    ("Mastodon.social", "Réseaux Sociaux", "https://mastodon.social/@{u}", "html", ("the page you are looking for isn't here", "page not found")),
    ("Substack", "Blogs & Liens", "https://{u}.substack.com", "html", ("publication not found", "page not found")),
    ("Patreon", "Blogs & Liens", "https://www.patreon.com/{u}", "html", ("page not found", "we couldn't find that page")),
    ("Tumblr", "Blogs & Liens", "https://{u}.tumblr.com", "html", ("there's nothing here", "couldn't find the page")),
    ("Flickr", "Média", "https://www.flickr.com/people/{u}/", "html", ("page not found", "oops! we couldn't find")),
    ("Quora", "Forums", "https://www.quora.com/profile/{u}", "html", ("page not found", "profile not found")),
    ("Snapchat", "Réseaux Sociaux", "https://www.snapchat.com/add/{u}", "html", ("sorry, we couldn't find", "page not found")),
    ("DeviantArt", "Média", "https://www.deviantart.com/{u}", "html", ("page not found", "llama not found")),
    ("Behance", "Média", "https://www.behance.net/{u}", "html", ("oops! we can't find that page", "page not found")),
    ("Dribbble", "Média", "https://dribbble.com/{u}", "html", ("whoops, that page is gone", "page not found")),
    ("GitLab", "Tech & Dev", "https://gitlab.com/{u}", "html", ("the page could not be found", "sign in · gitlab")),
    ("Bitbucket", "Tech & Dev", "https://bitbucket.org/{u}/", "html", ("page not found", "resource not found")),
    ("Keybase", "Identité & Bio", "https://keybase.io/{u}", "html", ("not a keybase user", "page not found")),
    ("HackerNews", "Tech & Dev", "https://news.ycombinator.com/user?id={u}", "html", ("no such user",)),
    ("ProductHunt", "Tech & Dev", "https://www.producthunt.com/@{u}", "html", ("page not found", "we seem to have lost this page")),
    ("Steam", "Gaming", "https://steamcommunity.com/id/{u}", "html", ("the specified profile could not be found",)),
    ("Chess.com", "Gaming", "https://www.chess.com/member/{u}", "html", ("page not found", "member not found")),
    ("Lichess", "Gaming", "https://lichess.org/@/{u}", "html", ("page not found", "this account is closed")),
    ("Kaggle", "Tech & Dev", "https://www.kaggle.com/{u}", "html", ("we can't find that page", "page not found")),
    ("HuggingFace", "Tech & Dev", "https://huggingface.co/{u}", "html", ("sorry, we can't find the page", "page not found")),
    ("Replit", "Tech & Dev", "https://replit.com/@{u}", "html", ("user not found", "page not found")),
    ("CodePen", "Tech & Dev", "https://codepen.io/{u}", "html", ("page not found", "we couldn't find that page")),
    ("Dev.to", "Tech & Dev", "https://dev.to/{u}", "html", ("this page does not exist", "page not found")),
    ("Hashnode", "Tech & Dev", "https://hashnode.com/@{u}", "html", ("page not found", "we couldn't find")),
    ("WordPress", "Blogs & Liens", "https://{u}.wordpress.com", "html", ("doesn't exist", "do you want to register")),
    ("About.me", "Identité & Bio", "https://about.me/{u}", "html", ("page not found", "we couldn't find")),
    ("BuyMeACoffee", "Blogs & Liens", "https://www.buymeacoffee.com/{u}", "html", ("page not found", "couldn't find that page")),
    ("Ko-fi", "Blogs & Liens", "https://ko-fi.com/{u}", "html", ("page not found", "sorry, we couldn't find")),
    ("Blogger", "Blogs & Liens", "https://{u}.blogspot.com", "html", ("blog not found", "sorry, the blog you were looking for")),
    ("SlideShare", "Documents", "https://www.slideshare.net/{u}", "html", ("page not found", "we couldn't find")),
    ("Scribd", "Documents", "https://www.scribd.com/{u}", "html", ("page not found", "sorry, this page")),
    ("Wattpad", "Blogs & Liens", "https://www.wattpad.com/user/{u}", "html", ("user not found", "page not found")),
    ("Goodreads", "Communautés", "https://www.goodreads.com/{u}", "html", ("page not found", "sorry, we couldn't find")),
    ("Last.fm", "Audio", "https://www.last.fm/user/{u}", "html", ("page not found", "user not found")),
    ("Bandcamp", "Audio", "https://{u}.bandcamp.com", "html", ("sorry, that something isn't here", "page not found")),
    ("Mixcloud", "Audio", "https://www.mixcloud.com/{u}/", "html", ("page not found", "user not found")),
    ("Genius", "Audio", "https://genius.com/{u}", "html", ("page not found", "oops! page not found")),
    ("DockerHub", "Tech & Dev", "https://hub.docker.com/u/{u}", "html", ("page not found", "user does not exist")),
    ("NPM", "Tech & Dev", "https://www.npmjs.com/~{u}", "html", ("page not found", "cannot find user")),
    ("PyPI", "Tech & Dev", "https://pypi.org/user/{u}/", "html", ("page not found", "we looked everywhere")),
    ("Beacons.ai", "Identité & Bio", "https://beacons.ai/{u}", "html", ("page not found", "this page doesn't exist")),
    ("Carrd", "Identité & Bio", "https://{u}.carrd.co", "html", ("page not found", "site not found")),
    ("Kick", "Vidéo", "https://kick.com/{u}", "html", ("page not found", "channel not found")),
]

# Plateformes prioritaires à haute fiabilité publique pour les mutations de pseudos
_MUTATION_HIGH_SIGNAL_PLATFORMS = {
    "Telegram", "GitHub", "Reddit", "Bluesky", "Gravatar",
    "Mastodon.social", "GitLab", "Medium", "Dev.to", "Linktree",
}

_SUBDOMAIN_LABEL_RE = re.compile(r"^[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?$")
_HANDLE_CLEAN_RE = re.compile(r"[^A-Za-z0-9._-]")
_AT_MENTION_RE = re.compile(r"(?<![A-Za-z0-9._-])@([A-Za-z0-9_.-]{3,35})")
_HASHTAG_RE = re.compile(r"#([\w\u0600-\u06FF\u1200-\u137F]{2,40})", flags=re.UNICODE)
_EMAIL_RE = re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,12}\b")
# Durci : évite les faux positifs sur suites brutes `77123456` sans `+253` ni séparateur
_PHONE_DJ_INTL_RE = re.compile(
    r"(?:\+?253[\s.\-]?(?:77|21|27)(?:[\s.\-]?\d{2}){3}"
    r"|\b77(?:[\s.\-]\d{2}){3}\b"
    r"|\+\d{1,3}[\s.\-]\d{2,4}(?:[\s.\-]\d{2,4}){2,3})"
)
_URL_RE = re.compile(r"https?://[^\s<>\"'()]+")

# Lexiques multilingues Corne de l'Afrique (FR / EN / AR normalisé / Somali / Amharique)
_INFLUENCE_TONE_KEYWORDS: Dict[str, Tuple[str, ...]] = {
    "mobilisation_alerte": (
        # FR / EN
        "partagez massivement", "faites tourner", "urgent", "alerte", "descendez", "boycott",
        "share widely", "breaking", "wake up", "mobilisation",
        # AR (forme normalisée sans hamza/tashkeel)
        "عاجل", "انشر", "مظاهره", "انتفاضه", "شاركوا", "نزلوا",
        # Somali (SO)
        "war degdeg ah", "degdeg", "faafi", "kacdoon", "banaanbax", "wadaaga",
        # Amharique (AM)
        "አስቸኳይ", "ሰበር ዜና", "አጋሩ", "ተቃውሞ",
    ),
    "hostilite_attaque": (
        # FR / EN
        "traître", "traitre", "corrompu", "dictateur", "ennemi", "menteur", "escroc",
        "traitor", "corrupt", "regime", "scammer",
        # AR normalisé
        "خاين", "فاسد", "عدو", "كذاب", "عميل",
        # Somali (SO)
        "musuqmaasuq", "khaa'in", "qabyaalad", "cadow", "beenaale", "tuug",
        # Amharique (AM)
        "ሙስና", "ከዳተኛ", "ጠላት", "ውሸታም",
    ),
    "rumeur_desinfo": (
        # FR / EN
        "source sûre", "source sure", "on nous cache", "médias mentent", "medias mentent",
        "vidéo censurée", "video censuree", "avant suppression",
        "they hide", "leaked video", "censored", "before deleted",
        # AR normalisé
        "فيديو مسرب", "الحقيقه المخفيه", "قبل الحذف", "اشاعه",
        # Somali (SO)
        "been abuur", "xog qarsoon", "muuqaal sir ah", "intan la tirtirin",
        # Amharique (AM)
        "ሐሰተኛ", "የተደበቀ", "የተሰረዘ",
    ),
}

_GENERIC_HTML_TITLES = {
    "instagram", "tiktok", "tiktok - make your day", "facebook", "log into facebook",
    "log in or sign up", "x", "twitter", "youtube", "login", "log in", "sign in",
    "sign up", "404", "not found", "page not found", "just a moment...", "attention required!",
    "access denied", "cloudflare", "error", "threads", "snapchat",
}
_BAD_FINAL_PATHS = (
    "/login", "/signin", "/sign_in", "/auth", "/checkpoint", "/challenge",
    "/signup", "/register", "/404", "/error", "/suspended", "/accounts/login",
)

# Modèles CPU embarqués
_YUNET_MODEL_PATH = Path(__file__).resolve().parent.parent / "data" / "models" / "face_detection_yunet_2023mar.onnx"
_ONNX_AI_CLASSIFIER_PATH = Path(__file__).resolve().parent.parent / "data" / "models" / "ai_face_detector.onnx"
_YUNET_LOCK = threading.Lock()
_ONNX_SESSION_CACHE: Optional[Any] = None
_ONNX_SESSION_CHECKED = False


def _ensure_socmint_root() -> Path:
    d = (Path(get_settings().verify_dir).resolve() / "socmint").resolve()
    d.mkdir(parents=True, exist_ok=True)
    return d


def _ensure_socmint_evidence_root() -> Path:
    d = (_ensure_evidence_dir() / "socmint").resolve()
    d.mkdir(parents=True, exist_ok=True)
    return d


def _extract_handle_from_url(raw: str) -> str:
    """Extrait proprement un handle depuis une URL sociale complète (gère /user/X/comments, /s/canal/42, /@X/videos)."""
    parsed = urllib.parse.urlparse(raw)
    segs = [s for s in parsed.path.split("/") if s]
    if not segs:
        return raw
    host = (parsed.hostname or "").lower()
    # Telegram : /s/<canal>/<msg_id> ou /<canal>/<msg_id>
    if host in ("t.me", "telegram.me") or host.endswith(".t.me"):
        if segs[0].lower() == "s" and len(segs) >= 2:
            return segs[1].lstrip("@")
        return segs[0].lstrip("@")
    # Reddit : /user/<u/>/comments ou /u/<u>
    if "reddit.com" in host and len(segs) >= 2 and segs[0].lower() in ("user", "u"):
        return segs[1].lstrip("@")
    # Bluesky : /profile/<handle>/post/...
    if "bsky.app" in host and len(segs) >= 2 and segs[0].lower() == "profile":
        return segs[1].lstrip("@")
    # YouTube / TikTok / Threads / Mastodon : /@handle/...
    for seg in segs:
        if seg.startswith("@") and len(seg) >= 3:
            return seg.lstrip("@")
    # GitHub / X / Instagram / Facebook : premier segment hors mots réservés
    reserved = {"in", "people", "member", "add", "profile", "user", "u", "c", "channel"}
    if segs[0].lower() in reserved and len(segs) >= 2:
        return segs[1].lstrip("@")
    return segs[0].lstrip("@")


def _clean_username(raw: str) -> str:
    s = (raw or "").strip()
    if "://" in s:
        s = _extract_handle_from_url(s)
    s = s.lstrip("@")
    s = _HANDLE_CLEAN_RE.sub("", s)
    if len(s) < 2 or len(s) > 48:
        raise ValueError("Pseudo invalide (2 à 48 caractères alphanumériques, `.`, `_`, `-`).")
    return s


def _is_valid_email_input(raw: str) -> Optional[str]:
    s = (raw or "").strip().lower()
    if re.fullmatch(r"[a-z0-9._%+-]+@[a-z0-9.-]+\.[a-z]{2,12}", s):
        return s
    return None


def generate_username_mutations(username: str) -> List[str]:
    """Génère des variantes réalistes d'un pseudo pour la chasse multi-comptes (Djibouti / international)."""
    email_in = _is_valid_email_input(username)
    u = _clean_username(email_in.split("@")[0] if email_in else username)
    base_no_digits = re.sub(r"\d+$", "", u).strip("._-")
    variants: List[str] = []

    def _add(cand: str) -> None:
        c = _HANDLE_CLEAN_RE.sub("", cand).strip("._-")
        if 2 <= len(c) <= 42 and c.lower() != u.lower() and c.lower() not in {v.lower() for v in variants}:
            variants.append(c)

    if "_" in u:
        _add(u.replace("_", "."))
        _add(u.replace("_", "-"))
        _add(u.replace("_", ""))
    if "." in u:
        _add(u.replace(".", "_"))
        _add(u.replace(".", "-"))
        _add(u.replace(".", ""))
    if "-" in u:
        _add(u.replace("-", "_"))
        _add(u.replace("-", "."))
        _add(u.replace("-", ""))
    if base_no_digits and base_no_digits.lower() != u.lower():
        _add(base_no_digits)
    root = base_no_digits or u
    for pref in ("real_", "off_"):
        _add(f"{pref}{root}")
    for suf in ("253", "_253", "dj", "_dj", "officiel", "official", "1"):
        _add(f"{root}{suf}")
    return variants[:10]


def _split_phash_bands(phash_hex: str) -> Tuple[str, str, str, str]:
    ph = (phash_hex or "").strip().lower()
    if len(ph) != 16:
        return "", "", "", ""
    return ph[0:4], ph[4:8], ph[8:12], ph[12:16]


def _write_immutable_socmint_bundle(
    *,
    case_code: str,
    target_handle: str,
    target_kind: str,
    risk_score: int,
    risk_level: str,
    summary: str,
    captured_by: str,
    created_at: str,
    data: Dict[str, Any],
) -> Tuple[str, str]:
    """
    Écrit le bundle JSON canonique immuable dans `EVIDENCE_DIR/socmint/<case_code>.bundle.json`
    et retourne `(bundle_sha256, str(bundle_path))`.
    """
    ev_dir = _ensure_socmint_evidence_root()
    bundle_obj = {
        "schema": "openveille-sdat-socmint-bundle/v1",
        "case_code": case_code,
        "target_handle": target_handle,
        "target_kind": target_kind,
        "risk_score": risk_score,
        "risk_level": risk_level,
        "summary": summary,
        "captured_by": captured_by,
        "created_at": created_at,
        "data": data,
    }
    raw_bytes = json.dumps(bundle_obj, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")
    bundle_sha = hashlib.sha256(raw_bytes).hexdigest()
    bundle_path = (ev_dir / f"{case_code}.bundle.json").resolve()
    bundle_path.write_bytes(raw_bytes)
    return bundle_sha, str(bundle_path)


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
    avatar_center_dhash: str = "",
    actor: str = "Analyste SDAT",
    role: str = "analyst",
) -> Dict[str, Any]:
    code = case_code or f"SOC-{datetime.now(timezone.utc).strftime('%Y%m%d')}-{secrets.token_hex(3).upper()}"
    score = max(0, min(100, int(risk_score)))
    level = "critical" if score >= 75 else ("high" if score >= 55 else ("medium" if score >= 30 else "low"))
    now = utc_now_iso()
    q0, q1, q2, q3 = _split_phash_bands(avatar_phash)

    bundle_sha, bundle_path = _write_immutable_socmint_bundle(
        case_code=code,
        target_handle=target_handle[:180],
        target_kind=target_kind[:32],
        risk_score=score,
        risk_level=level,
        summary=summary[:500],
        captured_by=actor[:80],
        created_at=now,
        data=data,
    )

    with get_db_connection() as conn:
        cur = conn.execute(
            """
            INSERT INTO socmint_investigations (
                case_code, target_handle, target_kind, risk_score, risk_level, summary,
                avatar_asset, avatar_dhash, avatar_phash, avatar_center_dhash,
                phash_q0, phash_q1, phash_q2, phash_q3,
                bundle_sha256, bundle_path,
                data_json, captured_by, created_at
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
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
                avatar_center_dhash[:32],
                q0,
                q1,
                q2,
                q3,
                bundle_sha,
                bundle_path,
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
        detail=f"{code} | {target_kind} | {target_handle[:60]} | risk={score} | sha256={bundle_sha[:16]}",
    )
    return get_socmint_investigation_sync(inv_id)  # type: ignore[return-value]


# ---------------------------------------------------------------------------
# MOTEUR 1 : CHASSEUR DE PSEUDOS 62 PLATEFORMES (MAIGRET / WHATSMYNAME + SAFE_FETCH)
# ---------------------------------------------------------------------------

def _normalize_html_for_markers(html_text: str) -> str:
    """Normalise entités HTML et apostrophes typographiques (`’` -> `'`) avant test des marqueurs."""
    sample = html.unescape((html_text or "")[:140_000]).lower()
    return sample.replace("\u2019", "'").replace("\u2018", "'").replace("\u02bc", "'")


def _extract_meta_from_html(html_text: str, url: str) -> Dict[str, Any]:
    soup = BeautifulSoup(html_text[:180_000], "lxml")
    title = ""
    og_title = soup.find("meta", property="og:title")
    if og_title and og_title.get("content"):
        title = str(og_title["content"]).strip()
    elif soup.title and soup.title.string:
        title = soup.title.string.strip()

    og_type_el = soup.find("meta", property="og:type")
    og_type = str(og_type_el.get("content") or "").strip().lower() if og_type_el else ""

    canonical_el = soup.find("link", rel="canonical")
    canonical_url = str(canonical_el.get("href") or "").strip() if canonical_el else ""

    has_person_ld = False
    for sc in soup.find_all("script", attrs={"type": "application/ld+json"})[:6]:
        txt = sc.get_text() or ""
        if '"Person"' in txt or '"ProfilePage"' in txt:
            has_person_ld = True
            break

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
        "_og_type": og_type,
        "_canonical": canonical_url,
        "_has_person_ld": has_person_ld,
    }


def _classify_http_non200(status_code: int, headers: Dict[str, str], body_low: str = "") -> str:
    if status_code == 429:
        return "rate_limited"
    if status_code == 403:
        if headers.get("x-ratelimit-remaining") == "0" or "rate limit" in body_low:
            return "rate_limited"
        if any(k in body_low for k in ("cloudflare", "datadome", "just a moment", "captcha", "access denied", "perimeterx")):
            return "waf_blocked"
        return "waf_blocked"
    if status_code in (404, 410):
        return "not_found"
    return "network_error"


async def _probe_single_platform(
    sem: asyncio.Semaphore,
    username: str,
    spec: Tuple[str, str, str, str, Tuple[str, ...]],
    *,
    email_input: Optional[str] = None,
    jitter: bool = True,
) -> Dict[str, Any]:
    """
    Sonde une plateforme via `safe_fetch` (Anti-SSRF par redirection, UA neutre OPSEC, proxy SOCKS/HTTP).
    Retourne systématiquement `{status: 'found'|'not_found'|'rate_limited'|'waf_blocked'|'skipped'|'network_error', hit: Optional[dict]}`.
    """
    name, category, url_tpl, mode, absence_markers = spec

    # Valider la compatibilité DNS si {u} est injecté en sous-domaine (Substack, Tumblr, WordPress, etc.)
    is_subdomain_tpl = url_tpl.startswith("https://{u}.")
    if is_subdomain_tpl and not _SUBDOMAIN_LABEL_RE.match(username.lower()):
        return {"status": "skipped", "platform": name, "hit": None}

    profile_url = url_tpl.format(u=urllib.parse.quote(username, safe="._-"))
    req_headers = {
        "User-Agent": DEFAULT_USER_AGENT,
        "Accept-Language": "en-US,en;q=0.9",
        "Accept": "text/html,application/xhtml+xml,application/json;q=0.9,*/*;q=0.8",
    }

    async with sem:
        if jitter:
            await asyncio.sleep(random.uniform(0.01, 0.06))
        try:
            if mode == "github_api":
                r = await safe_fetch(
                    f"https://api.github.com/users/{urllib.parse.quote(username, safe='._-')}",
                    headers={**req_headers, "Accept": "application/vnd.github+json"},
                    timeout=8.5,
                    max_bytes=512 * 1024,
                )
                if r.status_code != 200:
                    return {"status": _classify_http_non200(r.status_code, r.headers, r.text[:400].lower()), "platform": name, "hit": None}
                d = json.loads(r.text)
                bio = str(d.get("bio") or "")
                blog = str(d.get("blog") or "")
                bio_parts = [bio]
                if d.get("location"):
                    bio_parts.append(f"Lieu: {d['location']}")
                if d.get("created_at"):
                    bio_parts.append(f"Créé: {str(d['created_at'])[:10]}")
                return {
                    "status": "found",
                    "platform": name,
                    "hit": {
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
                    },
                }

            if mode == "reddit_api":
                # OPSEC : User-Agent navigateur neutre (aucune mention SDAT / OSINT / OpenVeille)
                r = await safe_fetch(
                    f"https://www.reddit.com/user/{urllib.parse.quote(username, safe='._-')}/about.json",
                    headers={**req_headers, "Accept": "application/json"},
                    timeout=8.5,
                    max_bytes=512 * 1024,
                )
                if r.status_code != 200:
                    return {"status": _classify_http_non200(r.status_code, r.headers, r.text[:400].lower()), "platform": name, "hit": None}
                d = (json.loads(r.text) or {}).get("data") or {}
                if not d.get("name") or d.get("is_suspended"):
                    return {"status": "not_found", "platform": name, "hit": None}
                sub = d.get("subreddit") or {}
                created_iso = (
                    datetime.fromtimestamp(float(d["created_utc"]), tz=timezone.utc).strftime("%Y-%m-%d")
                    if d.get("created_utc")
                    else ""
                )
                icon = str(d.get("icon_img") or sub.get("icon_img") or "").split("?")[0]
                return {
                    "status": "found",
                    "platform": name,
                    "hit": {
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
                        "verified_method": "JSON public Reddit",
                    },
                }

            if mode == "bsky_api":
                actor_q = username if "." in username else f"{username}.bsky.social"
                qs = urllib.parse.urlencode({"actor": actor_q})
                r = await safe_fetch(
                    f"https://public.api.bsky.app/xrpc/app.bsky.actor.getProfile?{qs}",
                    headers={**req_headers, "Accept": "application/json"},
                    timeout=8.5,
                    max_bytes=512 * 1024,
                )
                if r.status_code != 200:
                    return {"status": _classify_http_non200(r.status_code, r.headers, r.text[:400].lower()), "platform": name, "hit": None}
                d = json.loads(r.text) or {}
                if not d.get("did"):
                    return {"status": "not_found", "platform": name, "hit": None}
                bio = str(d.get("description") or "")
                return {
                    "status": "found",
                    "platform": name,
                    "hit": {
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
                    },
                }

            if mode == "gravatar":
                # Support natif par hash SHA-256 / MD5 d'e-mail + pseudo direct
                candidates_g = []
                if email_input:
                    em_norm = email_input.strip().lower().encode("utf-8")
                    candidates_g.append(hashlib.sha256(em_norm).hexdigest())
                    candidates_g.append(hashlib.md5(em_norm).hexdigest())
                candidates_g.append(urllib.parse.quote(username, safe="._-"))

                for cand_id in candidates_g:
                    r = await safe_fetch(
                        f"https://en.gravatar.com/{cand_id}.json",
                        headers={**req_headers, "Accept": "application/json"},
                        timeout=8.5,
                        max_bytes=512 * 1024,
                    )
                    if r.status_code != 200:
                        continue
                    entry = ((json.loads(r.text) or {}).get("entry") or [None])[0]
                    if not entry:
                        continue
                    return {
                        "status": "found",
                        "platform": name,
                        "hit": {
                            "platform": name,
                            "category": category,
                            "url": str(entry.get("profileUrl") or profile_url),
                            "username": str(entry.get("preferredUsername") or username),
                            "display_name": str(entry.get("displayName") or entry.get("preferredUsername") or username)[:140],
                            "bio": str(entry.get("aboutMe") or "")[:320],
                            "avatar_url": str(entry.get("thumbnailUrl") or "")[:500],
                            "secondary_handles": [],
                            "emails": [email_input] if email_input else [],
                            "links": [str(u.get("value") or "") for u in (entry.get("urls") or []) if u.get("value")][:5],
                            "verified_method": "JSON Gravatar (hash e-mail)" if email_input else "JSON public Gravatar",
                        },
                    }
                return {"status": "not_found", "platform": name, "hit": None}

            if mode == "telegram":
                r = await safe_fetch(profile_url, headers=req_headers, timeout=8.5, max_bytes=512 * 1024)
                if r.status_code != 200:
                    return {"status": _classify_http_non200(r.status_code, r.headers), "platform": name, "hit": None}
                txt = r.text
                low_txt = _normalize_html_for_markers(txt)
                if "tgme_page_title" not in txt or any(nf in low_txt for nf in absence_markers):
                    return {"status": "not_found", "platform": name, "hit": None}
                soup = BeautifulSoup(txt, "lxml")
                t_el = soup.select_one(".tgme_page_title")
                d_el = soup.select_one(".tgme_page_description")
                e_el = soup.select_one(".tgme_page_extra")
                img_el = soup.select_one("img.tgme_page_photo_image")
                title = t_el.get_text(" ", strip=True) if t_el else username
                if not title or title.lower().startswith("telegram: contact"):
                    return {"status": "not_found", "platform": name, "hit": None}
                bio = " ".join(filter(None, [d_el.get_text(" ", strip=True) if d_el else "", e_el.get_text(" ", strip=True) if e_el else ""]))
                return {
                    "status": "found",
                    "platform": name,
                    "hit": {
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
                    },
                }

            # Mode HTML multi-signaux (standard WhatsMyName / Maigret)
            r = await safe_fetch(profile_url, headers=req_headers, timeout=8.5, max_bytes=1024 * 1024)
            if r.status_code != 200:
                return {"status": _classify_http_non200(r.status_code, r.headers, r.text[:600].lower()), "platform": name, "hit": None}

            final_path = urllib.parse.urlparse(str(r.url)).path.lower()
            if any(bad in final_path for bad in _BAD_FINAL_PATHS):
                return {"status": "not_found", "platform": name, "hit": None}

            low_body = _normalize_html_for_markers(r.text)
            if any(k in low_body[:4000] for k in ("just a moment...", "attention required! | cloudflare", "cf-browser-verification")):
                return {"status": "waf_blocked", "platform": name, "hit": None}
            if any(nf in low_body for nf in absence_markers):
                return {"status": "not_found", "platform": name, "hit": None}

            meta = _extract_meta_from_html(r.text, str(r.url))
            title_l = (meta["display_name"] or "").strip().lower()
            if title_l in _GENERIC_HTML_TITLES:
                # Rejet si titre générique de mur de connexion sans signal de présence profil
                if not meta["_has_person_ld"] and username.lower() not in (meta["_canonical"] or "").lower():
                    return {"status": "not_found", "platform": name, "hit": None}

            # Vérification positive de présence (Maigret `presenceStrs`) :
            u_low = username.lower()
            has_presence = (
                u_low in title_l
                or u_low in (meta["bio"] or "").lower()
                or u_low in (meta["_canonical"] or "").lower()
                or meta["_has_person_ld"]
                or (meta["_og_type"] == "profile" and bool(title_l) and title_l not in _GENERIC_HTML_TITLES)
                or (bool(title_l) and title_l not in _GENERIC_HTML_TITLES and u_low in low_body)
            )
            if not has_presence:
                return {"status": "not_found", "platform": name, "hit": None}

            clean_meta = {k: v for k, v in meta.items() if not k.startswith("_")}
            return {
                "status": "found",
                "platform": name,
                "hit": {
                    "platform": name,
                    "category": category,
                    "url": str(r.url),
                    "username": username,
                    **clean_meta,
                    "verified_method": "Probe HTML multi-signaux",
                },
            }
        except SSRFError:
            return {"status": "waf_blocked", "platform": name, "hit": None}
        except Exception:
            return {"status": "network_error", "platform": name, "hit": None}


async def run_username_hunt(
    username: str,
    *,
    include_mutations: bool = False,
    save_investigation: bool = True,
    actor: str = "Analyste SDAT",
    role: str = "analyst",
) -> Dict[str, Any]:
    """
    Chasse un pseudo (ou un e-mail pour Gravatar + partie locale) et ses mutations sur 62 plateformes
    publiques via `safe_fetch`, extrait avatars/bios/pivots `@handles` et produit une télémétrie honnête.
    """
    email_in = _is_valid_email_input(username)
    clean_u = _clean_username(email_in.split("@")[0] if email_in else username)
    mutations = generate_username_mutations(clean_u)

    if is_sovereign_strict_mode():
        return {
            "username": clean_u,
            "email_input": email_in or "",
            "blocked_by_sovereign_mode": True,
            "platforms_checked": 0,
            "hits_count": 0,
            "hits": [],
            "telemetry": {"found": 0, "not_found": 0, "rate_limited": 0, "waf_blocked": 0, "network_errors": 0, "skipped": 0},
            "mutations_suggested": mutations,
            "discovered_pivots": {"secondary_handles": [], "emails": [], "avatars": []},
            "scanned_at": utc_now_iso(),
        }

    sem = asyncio.Semaphore(10)
    hits: List[Dict[str, Any]] = []
    telemetry = Counter()
    checked_count = 0

    tasks = [_probe_single_platform(sem, clean_u, spec, email_input=email_in) for spec in SOCMINT_PLATFORMS]
    checked_count += len(tasks)
    results = await asyncio.gather(*tasks, return_exceptions=True)
    for res in results:
        if isinstance(res, dict):
            st = res.get("status", "network_error")
            telemetry[st] += 1
            if st == "found" and isinstance(res.get("hit"), dict):
                hits.append(res["hit"])
        else:
            telemetry["network_error"] += 1

    if include_mutations and mutations:
        # Cibler les plateformes à haute fiabilité publique (API / faible WAF)
        top_specs = [s for s in SOCMINT_PLATFORMS if s[0] in _MUTATION_HIGH_SIGNAL_PLATFORMS]
        mut_tasks = [
            _probe_single_platform(sem, mut, spec, email_input=None)
            for mut in mutations[:4]
            for spec in top_specs
        ]
        checked_count += len(mut_tasks)
        mut_res = await asyncio.gather(*mut_tasks, return_exceptions=True)
        seen_urls = {h["url"] for h in hits}
        for res in mut_res:
            if isinstance(res, dict):
                st = res.get("status", "network_error")
                telemetry[st] += 1
                hit = res.get("hit")
                if st == "found" and isinstance(hit, dict) and hit["url"] not in seen_urls:
                    hit["is_mutation"] = True
                    seen_urls.add(hit["url"])
                    hits.append(hit)
            else:
                telemetry["network_error"] += 1

    sec_handles = sorted({h for item in hits for h in (item.get("secondary_handles") or []) if h.lower() != clean_u.lower()})[:20]
    emails = sorted({e for item in hits for e in (item.get("emails") or [])})[:12]
    avatars = [
        {"platform": item["platform"], "url": item["avatar_url"], "display_name": item["display_name"]}
        for item in hits
        if item.get("avatar_url")
    ][:12]

    telem_dict = {
        "found": int(telemetry["found"]),
        "not_found": int(telemetry["not_found"]),
        "rate_limited": int(telemetry["rate_limited"]),
        "waf_blocked": int(telemetry["waf_blocked"]),
        "network_errors": int(telemetry["network_error"]),
        "skipped": int(telemetry["skipped"]),
    }
    blocked_or_err = telem_dict["rate_limited"] + telem_dict["waf_blocked"] + telem_dict["network_errors"]
    degraded_network = checked_count > 0 and (blocked_or_err / float(checked_count)) >= 0.50

    if len(hits) == 0 and degraded_network:
        risk_score = 0
        summary = (
            f"Scan dégradé pour '{clean_u}' ({blocked_or_err}/{checked_count} blocages WAF/rate-limit/réseau) — "
            f"résultat non concluant."
        )
    else:
        risk_score = 60 if len(hits) <= 1 else (35 if len(hits) <= 3 else 15)
        summary = (
            f"Pseudo '{clean_u}' détecté sur {len(hits)} plateforme(s) sur {checked_count} testées"
            f"{f' ({blocked_or_err} WAF/429/err)' if blocked_or_err else ''}"
            f"{f' · {len(sec_handles)} pivot(s) @' if sec_handles else ''}"
            f"{f' · {len(avatars)} avatar(s)' if avatars else ''}."
        )

    payload: Dict[str, Any] = {
        "username": clean_u,
        "email_input": email_in or "",
        "blocked_by_sovereign_mode": False,
        "platforms_checked": checked_count,
        "hits_count": len(hits),
        "hits": hits,
        "telemetry": telem_dict,
        "network_degraded": degraded_network,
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
            target_handle=email_in or f"@{clean_u}",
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
# MOTEUR 2 : AUTOPSIE FORENSIQUE D'AVATAR (YUNET ONNX + FFT HANN + C2PA + MIH pHash)
# ---------------------------------------------------------------------------

def _detect_face_landmarks_yunet(rgb_img: Image.Image) -> Dict[str, Any]:
    """
    Détecte le visage principal et ses 5 repères biométriques réels via **YuNet ONNX CPU** (`cv2.FaceDetectorYN`).
    Temps CPU : < 15 ms/image, 0 GPU, 0 clé API.
    Retourne les coordonnées normalisées [0..1] des yeux, nez, bouche et l'écart exact au gabarit FFHQ/StyleGAN.
    """
    out: Dict[str, Any] = {
        "yunet_active": False,
        "face_detected": False,
        "face_confidence": 0.0,
        "face_bbox_norm": None,
        "landmarks_norm": None,
        "stylegan_eye_alignment_err": None,
        "eye_tilt_deg": None,
    }
    if not _YUNET_MODEL_PATH.is_file():
        return out
    try:
        import cv2  # type: ignore

        out["yunet_active"] = True
        w0, h0 = rgb_img.size
        # Limiter la taille d'inférence à 640 px max tout en préservant le ratio exact
        scale = min(1.0, 640.0 / float(max(1, max(w0, h0))))
        inf_w = max(32, int(round(w0 * scale)))
        inf_h = max(32, int(round(h0 * scale)))
        resized = rgb_img.resize((inf_w, inf_h), Image.Resampling.LANCZOS) if scale < 1.0 else rgb_img
        bgr = np.asarray(resized, dtype=np.uint8)[:, :, ::-1].copy()

        with _YUNET_LOCK:
            detector = cv2.FaceDetectorYN.create(str(_YUNET_MODEL_PATH), "", (inf_w, inf_h), 0.55, 0.3, 100)
            _ok, faces = detector.detect(bgr)

        if faces is None or len(faces) == 0:
            return out

        # Sélectionner le visage principal (aire × confiance maximale)
        best_f = max(faces, key=lambda f: float(f[2] * f[3]) * float(f[14]))
        fx, fy, fw, fh = [float(x) for x in best_f[0:4]]
        # YuNet landmarks: 4-5=oeil droit sujet (gauche image), 6-7=oeil gauche sujet (droite image), 8-9=nez, 10-13=bouche
        e1x, e1y = float(best_f[4]) / inf_w, float(best_f[5]) / inf_h
        e2x, e2y = float(best_f[6]) / inf_w, float(best_f[7]) / inf_h
        # Ordonner gauche-image / droite-image
        if e1x <= e2x:
            lx, ly, rx, ry = e1x, e1y, e2x, e2y
        else:
            lx, ly, rx, ry = e2x, e2y, e1x, e1y

        nx, ny = float(best_f[8]) / inf_w, float(best_f[9]) / inf_h
        m1x, m1y = float(best_f[10]) / inf_w, float(best_f[11]) / inf_h
        m2x, m2y = float(best_f[12]) / inf_w, float(best_f[13]) / inf_h
        conf = float(best_f[14])

        # Distance euclidienne moyenne aux coordonnées canoniques FFHQ/StyleGAN ((0.37, 0.47), (0.63, 0.47))
        err_l = math.hypot(lx - 0.37, ly - 0.47)
        err_r = math.hypot(rx - 0.63, ry - 0.47)
        align_err = round(0.5 * (err_l + err_r), 4)
        tilt_deg = round(math.degrees(math.atan2(ry - ly, max(1e-5, rx - lx))), 2)

        out.update({
            "face_detected": True,
            "face_confidence": round(conf, 3),
            "face_bbox_norm": [round(fx / inf_w, 4), round(fy / inf_h, 4), round(fw / inf_w, 4), round(fh / inf_h, 4)],
            "landmarks_norm": {
                "left_eye": [round(lx, 4), round(ly, 4)],
                "right_eye": [round(rx, 4), round(ry, 4)],
                "nose": [round(nx, 4), round(ny, 4)],
                "mouth_left": [round(m1x, 4), round(m1y, 4)],
                "mouth_right": [round(m2x, 4), round(m2y, 4)],
            },
            "stylegan_eye_alignment_err": align_err,
            "eye_tilt_deg": tilt_deg,
        })
    except Exception as exc:
        logger.debug(f"YuNet détection faciale indisponible : {exc}")
    return out


def _run_optional_onnx_ai_classifier(rgb_img: Image.Image) -> Tuple[bool, Optional[float]]:
    """
    Exécute un classifieur ONNX INT8 CPU optionnel (`app/data/models/ai_face_detector.onnx`)
    via `onnxruntime` s'il est embarqué dans l'image Docker. Retourne `(active, ai_prob_0_1)`.
    """
    global _ONNX_SESSION_CACHE, _ONNX_SESSION_CHECKED
    if not _ONNX_SESSION_CHECKED:
        _ONNX_SESSION_CHECKED = True
        if _ONNX_AI_CLASSIFIER_PATH.is_file():
            try:
                import onnxruntime as ort  # type: ignore

                _ONNX_SESSION_CACHE = ort.InferenceSession(
                    str(_ONNX_AI_CLASSIFIER_PATH), providers=["CPUExecutionProvider"]
                )
            except Exception as exc:
                logger.debug(f"Modèle ONNX IA non chargé : {exc}")
                _ONNX_SESSION_CACHE = None

    if _ONNX_SESSION_CACHE is None:
        return False, None

    try:
        inp = _ONNX_SESSION_CACHE.get_inputs()[0]
        arr = np.asarray(rgb_img.resize((224, 224), Image.Resampling.LANCZOS), dtype=np.float32) / 255.0
        mean = np.array([0.485, 0.456, 0.406], dtype=np.float32)
        std = np.array([0.229, 0.224, 0.225], dtype=np.float32)
        tensor = ((arr - mean) / std).transpose(2, 0, 1)[None, :, :, :]
        outputs = _ONNX_SESSION_CACHE.run(None, {inp.name: tensor})
        logits = np.asarray(outputs[0]).ravel()
        if len(logits) == 1:
            prob = float(1.0 / (1.0 + math.exp(-float(logits[0]))))
        else:
            ex = np.exp(logits - np.max(logits))
            prob = float(ex[1] / np.sum(ex))
        return True, round(max(0.0, min(1.0, prob)), 4)
    except Exception:
        return True, None


def _render_stylegan_eye_grid_png(raw_bytes: bytes) -> Tuple[bytes, Dict[str, Any]]:
    """
    Superpose la grille géométrique StyleGAN Bellingcat + les **vrais repères faciaux YuNet ONNX** :
    - Mesure l'écart exact entre les pupilles détectées et le gabarit FFHQ `(37%, 47%) / (63%, 47%)`
    - Calcule la symétrie oculaire autour des VRAIES coordonnées détectées (ou gabarit si dessin/visage stylisé)
    - Trace les repères détectés (vert/cyan) sur la grille de référence (rose) pour inspection visuelle SDAT.
    """
    with Image.open(io.BytesIO(raw_bytes)) as im:
        rgb = ImageOps.exif_transpose(im).convert("RGB")
        orig_w, orig_h = rgb.size
        aspect = round(orig_w / float(max(1, orig_h)), 3)
        is_square = abs(aspect - 1.0) <= 0.04
        is_ai_std_dim = orig_w in (256, 512, 768, 1024, 1536, 2048) and orig_h == orig_w

        face_info = _detect_face_landmarks_yunet(rgb)
        onnx_active, onnx_ai_prob = _run_optional_onnx_ai_classifier(rgb)

        # Symétrie oculaire mesurée sur les vraies pupilles détectées (ou fallback 37/63% uniquement si non détecté)
        work = rgb.resize((256, 256), Image.Resampling.LANCZOS).convert("L")
        g = np.asarray(work, dtype=np.float32)
        if face_info["face_detected"] and face_info["landmarks_norm"]:
            lm = face_info["landmarks_norm"]
            lx_n, ly_n = lm["left_eye"]
            rx_n, ry_n = lm["right_eye"]
            left_x = max(20, min(235, int(round(lx_n * 256))))
            right_x = max(20, min(235, int(round(rx_n * 256))))
            left_y = max(16, min(239, int(round(ly_n * 256))))
            right_y = max(16, min(239, int(round(ry_n * 256))))
        else:
            left_x, right_x = int(256 * 0.37), int(256 * 0.63)
            left_y = right_y = int(256 * 0.47)

        patch_l = g[left_y - 14 : left_y + 14, left_x - 18 : left_x + 18]
        patch_r = np.fliplr(g[right_y - 14 : right_y + 14, right_x - 18 : right_x + 18])
        if patch_l.shape == patch_r.shape and patch_l.size > 0:
            pl_c = patch_l - float(np.mean(patch_l))
            pr_c = patch_r - float(np.mean(patch_r))
            eye_sym = float(np.sum(pl_c * pr_c) / (np.linalg.norm(pl_c) * np.linalg.norm(pr_c) + 1e-6))
            eye_contrast = float(0.5 * (np.std(patch_l) + np.std(patch_r)))
        else:
            eye_sym, eye_contrast = 0.0, 0.0

        # Dessiner la grille Bellingcat + repères YuNet réels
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

        draw.line([(0, ey), (vw, ey)], fill="#22d3ee", width=2)
        draw.line([(cx, 0), (cx, vh)], fill="#94a3b8", width=1)
        draw.line([(int(vw * 0.30), ny), (int(vw * 0.70), ny)], fill="#facc15", width=1)
        draw.line([(int(vw * 0.30), my), (int(vw * 0.70), my)], fill="#f97316", width=1)

        r_rad = max(12, int(vw * 0.055))
        for ex in (lx, rx):
            draw.ellipse([ex - r_rad, ey - r_rad, ex + r_rad, ey + r_rad], outline="#f43f5e", width=3)
            draw.line([(ex - r_rad - 6, ey), (ex + r_rad + 6, ey)], fill="#f43f5e", width=2)
            draw.line([(ex, ey - r_rad - 6), (ex, ey + r_rad + 6)], fill="#f43f5e", width=2)

        # Overlay des vrais repères YuNet (vert émeraude) s'ils ont été détectés
        if face_info["face_detected"] and face_info["face_bbox_norm"] and face_info["landmarks_norm"]:
            bx, by, bw, bh = face_info["face_bbox_norm"]
            draw.rectangle(
                [int(bx * vw), int(by * vh), int((bx + bw) * vw), int((by + bh) * vh)],
                outline="#10b981",
                width=2,
            )
            for _k, (px, py) in face_info["landmarks_norm"].items():
                ix, iy = int(px * vw), int(py * vh)
                draw.ellipse([ix - 5, iy - 5, ix + 5, iy + 5], fill="#10b981", outline="#064e3b", width=1)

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
            "yunet_active": face_info["yunet_active"],
            "face_detected": face_info["face_detected"],
            "face_confidence": face_info["face_confidence"],
            "stylegan_eye_alignment_err": face_info["stylegan_eye_alignment_err"],
            "eye_tilt_deg": face_info["eye_tilt_deg"],
            "landmarks_norm": face_info["landmarks_norm"],
            "onnx_classifier_active": onnx_active,
            "onnx_ai_probability": onnx_ai_prob,
        }


def _find_avatar_cluster_matches_sync(hashes: Dict[str, str], exclude_code: str = "") -> List[Dict[str, Any]]:
    """
    Recherche O(1) par Multi-Index Hashing (4 bandes de 16 bits `phash_q0..q3`) + `center_dhash`
    pour détecter les réutilisations d'avatars (normal, miroir, recadré / masque circulaire).
    """
    matches: List[Dict[str, Any]] = []
    dh = hashes["dhash_hex"]
    dhm = hashes["dhash_mirror_hex"]
    ph = hashes["phash_hex"]
    phm = hashes["phash_mirror_hex"]
    cdh = hashes.get("center_dhash_hex") or ""

    q0, q1, q2, q3 = _split_phash_bands(ph)
    qm0, qm1, qm2, qm3 = _split_phash_bands(phm)

    with get_db_connection() as conn:
        # Passe 1 : Index MIH O(1) sur les 4 bandes de 16 bits (principe des tiroirs) + dHash exact
        mih_rows = conn.execute(
            """
            SELECT id, case_code, target_handle, target_kind, risk_score,
                   avatar_dhash, avatar_phash, avatar_center_dhash, created_at
            FROM socmint_investigations
            WHERE case_code != ?
              AND avatar_dhash != ''
              AND (
                  phash_q0 IN (?, ?) OR phash_q1 IN (?, ?)
                  OR phash_q2 IN (?, ?) OR phash_q3 IN (?, ?)
                  OR avatar_dhash IN (?, ?)
              )
            ORDER BY created_at DESC
            LIMIT 500
            """,
            (exclude_code, q0, qm0, q1, qm1, q2, qm2, q3, qm3, dh, dhm),
        ).fetchall()

        # Passe 2 : 400 enquêtes les plus récentes pour attraper recadrages (center_dhash) ou Hamming 4..8 hors bande
        recent_rows = conn.execute(
            """
            SELECT id, case_code, target_handle, target_kind, risk_score,
                   avatar_dhash, avatar_phash, avatar_center_dhash, created_at
            FROM socmint_investigations
            WHERE case_code != ? AND avatar_dhash != ''
            ORDER BY created_at DESC
            LIMIT 400
            """,
            (exclude_code,),
        ).fetchall()

    seen_ids: Set[int] = set()
    rows = []
    for r in list(mih_rows) + list(recent_rows):
        rid = int(r["id"])
        if rid not in seen_ids:
            seen_ids.add(rid)
            rows.append(r)

    for r in rows:
        rd = r["avatar_dhash"] or ""
        rp = r["avatar_phash"] or ""
        rc = r["avatar_center_dhash"] or ""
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
        if len(rc) == 16 and len(cdh) == 16:
            c0 = hamming_distance_hex(cdh, rc)
            if c0 <= 6 and c0 < dist:
                dist = c0
                kind = "Avatar recadré / masque circulaire (center dHash)"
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

    matches.sort(key=lambda m: m["distance"])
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
    Autopsie forensique complète d'une photo de profil (fichier uploadé ou URL publique) :
    - Détection faciale & 5 repères réels YuNet ONNX CPU + grille Bellingcat
    - FFT 2D native avec fenêtre de Hann + pics périodiques GAN/VAE + bruit résiduel SRM 3×3
    - Sémantique C2PA/JUMBF/IPTC/PNG zTXt (authentic_capture vs ai_generated)
    - Clustering Multi-Index Hashing O(1) + center_dhash contre tous les avatars SDAT
    - Stockage d'un JPEG propre ré-encodé pour l'affichage (anti-polyglotte) après analyse des octets bruts.
    """
    clean_url = ""
    if raw_bytes is None:
        if not avatar_url.strip():
            raise ValueError("Fournissez une image d'avatar ou une URL publique.")
        if is_sovereign_strict_mode():
            raise ValueError("Téléchargement d'avatar externe bloqué : Mode Souverain Strict actif.")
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
        # 1. Analyser les octets BRUTS originaux (EXIF, C2PA, PNG zTXt, DQT, FFT native, SHA-256 original)
        sha256 = hashlib.sha256(raw_bytes).hexdigest()
        grid_png, geom = _render_stylegan_eye_grid_png(raw_bytes)
        (session_dir / "stylegan_grid.png").write_bytes(grid_png)

        # 2. Ré-encoder un JPEG propre sans EXIF pour le service HTTP `/asset/avatar.jpg` (anti-polyglotte)
        safe_jpeg = sanitize_image_bytes_to_jpeg(raw_bytes)
        (session_dir / "avatar.jpg").write_bytes(safe_jpeg)

        # 3. Générer la carte de bruit capteur / résidu SRM visuelle
        noise_asset = ""
        try:
            noise_png = generate_noise_residual_png_sync(raw_bytes)
            (session_dir / "noise_residual.png").write_bytes(noise_png)
            noise_asset = "noise_residual.png"
        except Exception:
            noise_asset = ""

        exif = inspect_image_exif_bytes(raw_bytes, None)
        c2pa = scan_c2pa_and_ai_markers(raw_bytes)
        dqt_fft = analyze_jpeg_dqt_and_fft_sync(raw_bytes)
        hashes = compute_multi_hashes_sync(raw_bytes)
        cluster_matches = _find_avatar_cluster_matches_sync(hashes, exclude_code=case_code)

        # 4. Calcul calibré du score Visage IA / Synthétique (0..100) — zéro faux positif CDN social 512x512 sans EXIF !
        ai_score = 0
        signals: List[str] = []

        c2pa_verdict = c2pa.get("c2pa_verdict", "none")
        if c2pa["has_ai_marker"] or c2pa_verdict == "ai_generated":
            ai_score += 65
            signals.append(f"Provenance IA prouvée dans les métadonnées : {', '.join(c2pa['markers'][:4])}")
        elif c2pa_verdict == "authentic_capture":
            ai_score = max(0, ai_score - 25)
            signals.append("Preuve d'authenticité C2PA / IPTC : capture appareil photo réelle (digitalCapture) — suspicion IA réduite.")
        elif c2pa["has_c2pa"]:
            signals.append("Conteneur C2PA Content Credentials présent (action non classifiée — neutre).")

        if exif.get("software_edited_alert"):
            ai_score += 15
            signals.append(f"Logiciel de retouche / génération signalé en EXIF/XMP : {exif.get('software') or 'détecté'}.")

        # Classifieur ONNX optionnel si embarqué
        if geom.get("onnx_classifier_active") and geom.get("onnx_ai_probability") is not None:
            p_ai = float(geom["onnx_ai_probability"])
            if p_ai >= 0.75:
                ai_score += 45
                signals.append(f"Classifieur ONNX CPU : forte probabilité d'image synthétique ({int(p_ai * 100)}%).")
            elif p_ai >= 0.55:
                ai_score += 20
                signals.append(f"Classifieur ONNX CPU : indice modéré de génération IA ({int(p_ai * 100)}%).")

        # Géométrie StyleGAN réelle via YuNet ONNX (ne tire PLUS à l'aveugle sans détection faciale !)
        if geom.get("face_detected"):
            err = geom.get("stylegan_eye_alignment_err")
            tilt = abs(float(geom.get("eye_tilt_deg") or 0.0))
            if geom["is_square"] and err is not None and err <= 0.048 and tilt <= 3.5:
                ai_score += 34
                signals.append(
                    f"Verrouillage oculaire FFHQ/StyleGAN détecté par YuNet (erreur={err:.3f}, inclinaison={tilt:.1f}°, "
                    f"confiance visage {int(geom['face_confidence'] * 100)}%)."
                )
                if geom["eye_symmetry_corr"] >= 0.55:
                    ai_score += 12
                    signals.append(f"Symétrie inter-pupillaire très élevée (corr={geom['eye_symmetry_corr']}).")
            else:
                signals.append(
                    f"Visage détecté par YuNet (conf={int(geom['face_confidence'] * 100)}%, écart FFHQ={err}) : "
                    f"cadrage compatible avec un portrait naturel ou un modèle Diffusion libre."
                )
        else:
            signals.append("Aucun visage réaliste détecté par YuNet (logo, objet, dessin ou profil fortement occlus) — test FFHQ désactivé.")

        # Signaux spectraux FFT 2D natifs (sans redimensionnement bilinéaire destructeur) + SRM 3x3 (Diffusion / Flux / GAN)
        peak_z = dqt_fft.get("fft_periodic_peak_z")
        hf_ratio = dqt_fft.get("fft_hf_ratio")
        srm_std = dqt_fft.get("srm_noise_std")
        srm_corr = dqt_fft.get("srm_rgb_corr")

        if peak_z is not None and float(peak_z) >= 4.2:
            ai_score += 24
            signals.append(f"Pics spectraux périodiques FFT 2D (z={peak_z}) : signature typique d'un upsampler GAN / VAE.")
        if hf_ratio is not None and float(hf_ratio) < 9.5:
            ai_score += 16
            signals.append(f"Spectre FFT natif fortement lissé ({hf_ratio}% hautes fréquences — typique Diffusion/lissage IA).")
        if srm_std is not None and float(srm_std) < 1.35:
            ai_score += 16
            signals.append(f"Résidu de bruit capteur SRM anormalement lisse (σ={srm_std}) : absence de grain capteur naturel.")
        if srm_corr is not None and srm_std is not None and float(srm_std) >= 1.35 and (float(srm_corr) >= 0.92 or float(srm_corr) <= 0.12):
            ai_score += 14
            signals.append(f"Corrélation inter-canaux RGB du bruit SRM atypique (r={srm_corr}) vs capteur Bayer standard.")

        if exif.get("camera_make") or exif.get("camera_model"):
            ai_score = max(0, ai_score - 15)
            signals.append(f"Empreinte boîtier EXIF présente ({exif.get('camera_make')} {exif.get('camera_model')}).".strip())

        if cluster_matches:
            signals.append(f"ALERTE MULTI-COMPTES : avatar déjà détecté sur {len(cluster_matches)} autre(s) enquête(s) SDAT !")

        ai_score = max(0, min(100, ai_score))
        overall_risk = min(100, max(ai_score, 75 if cluster_matches else ai_score))

        if cluster_matches:
            verdict = f"ALERTE MULTI-COMPTES ({overall_risk}/100) : cet avatar est déjà lié à {cluster_matches[0]['ref_code']} ({cluster_matches[0]['target']}) !"
        elif c2pa_verdict == "authentic_capture" and ai_score < 30:
            verdict = f"CAPTURE AUTHENTIFIÉE C2PA ({ai_score}/100) : provenance appareil photo déclarée (vérifiez tout de même qu'elle n'est pas volée en recherche inversée)."
        elif ai_score >= 60:
            verdict = f"FORTE SUSPICION VISAGE IA / SYNTHÉTIQUE ({ai_score}/100) : inspectez les repères YuNet, la carte bruit SRM et lancez une recherche inversée."
        elif ai_score >= 30:
            verdict = f"INDICES MIXTES ({ai_score}/100) : croisez avec la recherche inversée TinEye/Yandex et le profil du compte."
        else:
            verdict = f"Profil technique naturel ({ai_score}/100) : testez tout de même l'avatar en recherche inversée pour vérifier qu'il n'est pas volé."

        return {
            "sha256": sha256,
            "avatar_url": clean_url,
            "avatar_asset": "avatar.jpg",
            "grid_asset": "stylegan_grid.png",
            "noise_asset": noise_asset,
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
        avatar_center_dhash=report["hashes"].get("center_dhash_hex", ""),
        actor=actor,
        role=role,
    )
    report["investigation"] = inv
    return report


# ---------------------------------------------------------------------------
# MOTEUR 3 : SCANNER TELEGRAM PAGINÉ + PROFILEUR URL SOCIAL DURCI
# ---------------------------------------------------------------------------

def _normalize_telegram_forward_key(fwd_href: str, fwd_name: str) -> str:
    """Corrige le bug `@s` sur les liens `https://t.me/s/<canal>/<id>` et normalise `telegram.me` en minuscules."""
    if fwd_href:
        try:
            p = urllib.parse.urlparse(fwd_href.strip())
            host = (p.hostname or "").lower()
            if host in ("t.me", "telegram.me") or host.endswith(".t.me"):
                segs = [s for s in p.path.split("/") if s]
                if segs and segs[0].lower() == "s":
                    segs = segs[1:]
                if segs and re.match(r"^[A-Za-z0-9_]{3,64}$", segs[0]):
                    return f"@{segs[0].lower()}"
        except Exception:
            pass
    return (fwd_name or "").strip()


async def scan_telegram_channel_socmint(
    channel_input: str,
    *,
    claimed_tz_offset: int = 3,
    max_pages: int = 5,
    actor: str = "Analyste SDAT",
    role: str = "analyst",
) -> Dict[str, Any]:
    """
    Scanne en profondeur un canal Telegram public (`t.me/s/<canal>`, 0 clé API, pagination `?before=` bornée) :
    - Détecte proprement les liens d'invitation privés (`t.me/+...` / `joinchat`) et canaux privés/inexistants
    - Pagine sur `max_pages` (jusqu'à ~100 messages) pour une chronobiologie statistiquement fiable
    - Extrait bio, abonnés, graphe des transferts normalisé (bug `@s` corrigé), liens HTML cachés & boutons inline,
      mentions `@`, hashtags, numéros `+253`, IOCs & centralité d'amplification.
    """
    raw_in = (channel_input or "").strip()
    if re.search(r"t\.me/(?:\+|joinchat/)", raw_in, flags=re.IGNORECASE):
        raise ValueError("Lien d'invitation Telegram privé détecté (`t.me/+...` / `joinchat`) : OpenVeille scanne uniquement les canaux publics.")

    handle = sanitize_telegram_handle(raw_in)
    if is_sovereign_strict_mode():
        raise ValueError("Scan Telegram externe bloqué : Mode Souverain Strict actif.")

    pages_limit = max(1, min(10, int(max_pages)))
    pages_html: List[str] = []
    next_before: Optional[str] = None

    for page_idx in range(pages_limit):
        url = f"https://t.me/s/{handle}" + (f"?before={next_before}" if next_before else "")
        res = await safe_fetch(url, timeout=15.0, max_bytes=4 * 1024 * 1024, use_curl_fallback=True)
        if res.status_code >= 400 or not res.content:
            if page_idx == 0:
                raise ValueError(f"Canal public Telegram '@{handle}' inaccessible ou inexistant (HTTP {res.status_code}).")
            break

        # Vérifier que Telegram n'a pas redirigé hors `/s/` (canal privé, compte personnel ou aperçu web désactivé)
        final_path = urllib.parse.urlparse(str(res.url)).path.lower()
        body_str = res.content.decode("utf-8", errors="replace")
        if page_idx == 0 and (not final_path.startswith("/s/") or ("tgme_channel_info" not in body_str and "tgme_widget_message_wrap" not in body_str)):
            raise ValueError(
                f"Canal Telegram '@{handle}' privé, compte personnel, aperçu web désactivé ou inexistant "
                f"(aucun flux public sur t.me/s/{handle})."
            )

        pages_html.append(body_str)

        # Extraire le lien de pagination `data-before` / `?before=<id>` pour la page précédente
        m_prev = re.search(r'href="/s/[^"?]+\?before=(\d+)"', body_str)
        if not m_prev:
            m_prev = re.search(r'data-before="(\d+)"', body_str)
        if not m_prev or m_prev.group(1) == next_before:
            break
        next_before = m_prev.group(1)
        if page_idx + 1 < pages_limit:
            await asyncio.sleep(0.30)

    def _parse_tg_pages(html_list: List[str]) -> Dict[str, Any]:
        first_soup = BeautifulSoup(html_list[0], "lxml")
        title_el = first_soup.select_one(".tgme_channel_info_header_title") or first_soup.select_one(".tgme_page_title")
        bio_el = first_soup.select_one(".tgme_channel_info_description") or first_soup.select_one(".tgme_page_description")
        sub_el = first_soup.select_one(".tgme_channel_info_counter .counter_value")
        avatar_el = first_soup.select_one(".tgme_channel_info_header .tgme_page_photo_image img") or first_soup.select_one("img.tgme_page_photo_image")

        title = title_el.get_text(" ", strip=True) if title_el else f"@{handle}"
        bio = bio_el.get_text(" ", strip=True) if bio_el else ""
        subscribers = sub_el.get_text(" ", strip=True) if sub_el else ""
        avatar_url = str(avatar_el.get("src") or "") if avatar_el else ""

        posts: List[Dict[str, Any]] = []
        seen_post_ids: Set[str] = set()
        forwards: Counter[str] = Counter()
        mentions: Counter[str] = Counter()
        hashtags: Counter[str] = Counter()
        ext_links: Counter[str] = Counter()
        phones: Set[str] = set()
        timestamps: List[str] = []
        all_texts: List[str] = []
        total_wraps = 0

        def _extract_entities_from_blob(blob: str, hrefs: List[str]) -> None:
            if blob:
                all_texts.append(blob)
                for m in _AT_MENTION_RE.findall(blob):
                    if m.lower() != handle.lower():
                        mentions[f"@{m.lower()}"] += 1
                for ht in _HASHTAG_RE.findall(blob):
                    hashtags[f"#{ht.lower()}"] += 1
                for ph in _PHONE_DJ_INTL_RE.findall(blob):
                    phones.add(ph.strip())
                for u in _URL_RE.findall(blob):
                    dom = (urllib.parse.urlparse(u).hostname or "").lower()
                    if dom and dom not in ("t.me", "telegram.me") and not dom.endswith(".t.me"):
                        ext_links[dom] += 1
            for href in hrefs:
                if href.startswith(("http://", "https://")):
                    dom = (urllib.parse.urlparse(href).hostname or "").lower()
                    if dom and dom not in ("t.me", "telegram.me") and not dom.endswith(".t.me"):
                        ext_links[dom] += 1

        # Extraire aussi les mentions/hashtags/liens présents dans la BIO du canal
        bio_hrefs = [str(a.get("href") or "") for a in (bio_el.select("a[href]") if bio_el else [])]
        _extract_entities_from_blob(bio, bio_hrefs)

        for html_str in html_list:
            soup = first_soup if html_str is html_list[0] else BeautifulSoup(html_str, "lxml")
            for wrap in soup.select(".tgme_widget_message_wrap"):
                msg_el = wrap.select_one(".tgme_widget_message[data-post]")
                post_id = str(msg_el.get("data-post") or "") if msg_el else ""
                if post_id and post_id in seen_post_ids:
                    continue
                if post_id:
                    seen_post_ids.add(post_id)

                total_wraps += 1
                txt_el = wrap.select_one(".tgme_widget_message_text")
                text = txt_el.get_text(" ", strip=True) if txt_el else ""
                time_el = wrap.select_one("time[datetime]")
                dt_iso = str(time_el["datetime"]) if time_el and time_el.get("datetime") else ""
                views_el = wrap.select_one(".tgme_widget_message_views")
                views = views_el.get_text(strip=True) if views_el else ""
                fwd_el = wrap.select_one(".tgme_widget_message_forwarded_from_name")
                fwd_name = fwd_el.get_text(" ", strip=True) if fwd_el else ""
                fwd_href = str(fwd_el.get("href") or "") if fwd_el and fwd_el.name == "a" else ""

                # Extraire les liens cachés <a href="..."> et boutons inline
                wrap_hrefs: List[str] = []
                if txt_el:
                    wrap_hrefs.extend(str(a.get("href") or "") for a in txt_el.select("a[href]"))
                for btn in wrap.select("a.tgme_widget_message_inline_button[href]"):
                    wrap_hrefs.append(str(btn.get("href") or ""))

                fwd_key = ""
                if fwd_name:
                    fwd_key = _normalize_telegram_forward_key(fwd_href, fwd_name)
                    forwards[fwd_key] += 1
                if dt_iso:
                    timestamps.append(dt_iso)
                _extract_entities_from_blob(text, wrap_hrefs)

                posts.append({
                    "post_id": post_id,
                    "datetime": dt_iso,
                    "text": (text or "[Média sans légende]")[:320],
                    "views": views,
                    "forwarded_from": fwd_key or fwd_name,
                })

        # Trier chronologiquement croissant puis renverser pour recent_posts
        posts.sort(key=lambda p: p.get("datetime") or "")
        joined = "\n".join(all_texts)
        iocs = [{"ioc_type": i["ioc_type"], "value_defanged": i["value_defanged"]} for i in extract_iocs_from_text(joined)[:15]]

        chrono = None
        if len(timestamps) >= 5:
            try:
                chrono = analyze_chronobiology_sync(
                    timestamps_a=timestamps,
                    label_a=f"@{handle}",
                    claimed_tz_offset=claimed_tz_offset,
                    input_tz_offset=0,
                )
            except Exception:
                chrono = None

        # Calculer forward_ratio_pct sur TOUS les messages (y compris médias seuls)
        denom_msgs = max(1, total_wraps)
        total_fwds = sum(forwards.values())
        fwd_ratio = round((total_fwds / float(denom_msgs)) * 100.0, 1)
        top_fwd_concentration = round((forwards.most_common(1)[0][1] / float(max(1, total_fwds))) * 100.0, 1) if forwards else 0.0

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
            "pages_fetched": len(html_list),
            "posts_analyzed": total_wraps,
            "forward_ratio_pct": fwd_ratio,
            "amplification_centrality": {
                "unique_forwarded_sources": len(forwards),
                "top_source_share_pct": top_fwd_concentration,
            },
            "top_forwarded_sources": [{"source": k, "count": v} for k, v in forwards.most_common(12)],
            "top_mentions": [{"handle": k, "count": v} for k, v in mentions.most_common(15)],
            "top_hashtags": [{"tag": k, "count": v} for k, v in hashtags.most_common(15)],
            "top_external_domains": [{"domain": k, "count": v} for k, v in ext_links.most_common(10)],
            "phones_found": sorted(phones)[:12],
            "iocs": iocs,
            "recent_posts": posts[-20:][::-1],
            "stylometry_corpus_sample": "\n".join(p["text"] for p in posts[-30:] if p["text"] and p["text"] != "[Média sans légende]")[:6000],
            "chronobiology": chrono,
            "risk_score": risk,
            "scanned_at": utc_now_iso(),
        }

    parsed = await asyncio.to_thread(_parse_tg_pages, pages_html)
    summary = (
        f"Canal Telegram @{handle} ({parsed['title']}, {parsed['subscribers'] or '?'} abonnés) : "
        f"{parsed['posts_analyzed']} posts ({parsed['pages_fetched']} page(s)), {parsed['forward_ratio_pct']}% transferts, "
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


# Extracteurs publics autorisés pour le profileur passif `yt-dlp` (exclut explicitement `generic` anti-SSRF)
_SAFE_YTDLP_EXTRACTORS = [
    "youtube", "youtube:tab", "tiktok", "tiktok:user", "facebook",
    "twitter", "instagram", "vimeo", "dailymotion", "reddit", "twitch:vod",
]


async def profile_social_url_socmint(
    url: str,
    *,
    actor: str = "Analyste SDAT",
    role: str = "analyst",
) -> Dict[str, Any]:
    """
    Profile un lien social public (TikTok, YouTube, Facebook, X, Instagram, Bluesky, Reddit, GitHub, Telegram) :
    - Garantit un contrat de réponse homogène `SocialProfileUrlResponse` (même pour `t.me/` via `telegram_scan` imbriqué)
    - Route GitHub / Reddit / Bluesky vers les API JSON publiques dédiées
    - Durcit `yt-dlp` : extracteur `generic` interdit, `extract_flat="in_playlist"`, `playlist_items="1"`,
      `use_cookies=False` et timeout global `asyncio.wait_for(..., 22.0)`
    - Échoue proprement au lieu d'enregistrer une enquête vide en cas d'échec total.
    """
    clean_url = await validate_external_url(url)
    if is_sovereign_strict_mode():
        raise ValueError("Profilage URL sociale bloqué : Mode Souverain Strict actif.")

    parsed_u = urllib.parse.urlparse(clean_url)
    host = (parsed_u.hostname or "").lower().rstrip(".")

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
        "emails": [],
        "links": [],
        "phones": [],
        "iocs": [],
        "archive_links": build_wayback_links(clean_url),
        "telegram_scan": None,
        "profiled_at": utc_now_iso(),
    }

    # 1. Liens Telegram exacts (`t.me` ou `telegram.me`, jamais `about.me`) -> encapsulé dans le schéma unifié
    if host in ("t.me", "telegram.me") or host.endswith(".t.me"):
        tg_res = await scan_telegram_channel_socmint(clean_url, actor=actor, role=role)
        profile.update({
            "platform": "Telegram",
            "title": tg_res["title"],
            "author": tg_res["title"],
            "handle": f"@{tg_res['handle']}",
            "description": tg_res["bio"],
            "thumbnail": tg_res["avatar_url"],
            "hashtags": [h["tag"] for h in tg_res["top_hashtags"]],
            "mentions": [m["handle"] for m in tg_res["top_mentions"]],
            "phones": tg_res["phones_found"],
            "iocs": tg_res["iocs"],
            "telegram_scan": tg_res,
            "investigation": tg_res.get("investigation"),
        })
        return profile

    extracted_ok = False
    sem = asyncio.Semaphore(1)

    # 2. Routage direct API JSON publique pour GitHub / Reddit / Bluesky
    api_target: Optional[Tuple[str, str]] = None
    if host in ("github.com", "www.github.com"):
        api_target = ("GitHub", _extract_handle_from_url(clean_url))
    elif host in ("reddit.com", "www.reddit.com", "old.reddit.com") and "/user/" in parsed_u.path.lower():
        api_target = ("Reddit", _extract_handle_from_url(clean_url))
    elif host in ("bsky.app", "www.bsky.app") and "/profile/" in parsed_u.path.lower():
        api_target = ("Bluesky", _extract_handle_from_url(clean_url))

    if api_target:
        spec = next((s for s in SOCMINT_PLATFORMS if s[0] == api_target[0]), None)
        if spec:
            pr = await _probe_single_platform(sem, api_target[1], spec, jitter=False)
            if pr.get("status") == "found" and pr.get("hit"):
                h = pr["hit"]
                profile["platform"] = h["platform"]
                profile["title"] = h["display_name"]
                profile["author"] = h["display_name"]
                profile["handle"] = f"@{h['username']}"
                profile["description"] = h["bio"]
                profile["thumbnail"] = h["avatar_url"]
                profile["emails"] = h.get("emails") or []
                profile["links"] = h.get("links") or []
                extracted_ok = True

    # 3. Extraction yt-dlp durcie (sans generic, sans cookies, bornée à 1 item et 22 s)
    if not extracted_ok:
        yt_opts = {
            "extract_flat": "in_playlist",
            "playlist_items": "1",
            "allowed_extractors": _SAFE_YTDLP_EXTRACTORS,
            "socket_timeout": 12,
            "retries": 1,
        }
        try:
            info = await asyncio.wait_for(
                asyncio.to_thread(_extract_info_sync, clean_url, False, yt_opts, False),
                timeout=22.0,
            )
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
                extracted_ok = bool(profile["title"] or profile["author"] or profile["description"])
        except Exception:
            pass

    # 4. Repli HTML OpenGraph sécurisé via `safe_fetch`
    if not extracted_ok:
        res = await safe_fetch(clean_url, timeout=12.0, max_bytes=3 * 1024 * 1024, use_curl_fallback=True)
        if res.status_code >= 400 or not res.content:
            raise ValueError(f"Impossible d'extraire les métadonnées publiques de cette URL (HTTP {res.status_code}).")
        meta = _extract_meta_from_html(res.content.decode("utf-8", errors="replace"), str(res.url))
        profile["title"] = meta["display_name"]
        profile["description"] = meta["bio"]
        profile["thumbnail"] = meta["avatar_url"]
        profile["emails"] = meta["emails"]
        profile["links"] = meta["links"]
        profile["mentions"] = [f"@{m}" for m in meta["secondary_handles"]]
        extracted_ok = bool(profile["title"] or profile["description"])

    if not extracted_ok:
        raise ValueError("Aucune métadonnée publique exploitable trouvée sur cette URL (page protégée ou vide).")

    blob = f"{profile['title']}\n{profile['description']}"
    profile["hashtags"] = sorted({f"#{h.lower()}" for h in _HASHTAG_RE.findall(blob)})[:20]
    all_mentions = set(profile.get("mentions") or []) | {f"@{m.lower()}" for m in _AT_MENTION_RE.findall(blob)}
    profile["mentions"] = sorted(all_mentions)[:20]
    profile["phones"] = sorted(set(_PHONE_DJ_INTL_RE.findall(blob)))[:12]
    profile["emails"] = sorted(set(profile.get("emails") or []) | {e.lower() for e in _EMAIL_RE.findall(blob)})[:12]
    profile["iocs"] = [{"ioc_type": i["ioc_type"], "value_defanged": i["value_defanged"]} for i in extract_iocs_from_text(blob)[:12]]

    dyn_risk = min(100, 15 + len(profile["iocs"]) * 15 + len(profile["phones"]) * 12)
    inv = await asyncio.to_thread(
        _save_socmint_investigation_sync,
        target_handle=profile["handle"] or profile["author"] or clean_url[:90],
        target_kind="social_url",
        risk_score=dyn_risk,
        summary=f"Profilage {profile['platform']} : {profile['author'] or profile['title'][:80]} ({profile['upload_date'] or 'date N/A'}).",
        data=profile,
        actor=actor,
        role=role,
    )
    profile["investigation"] = inv
    return profile


# ---------------------------------------------------------------------------
# MOTEUR 4 : ANALYSEUR DE FIL MULTI-FORMATS & MULTILINGUE (FR / AR / SO / AM / EN)
# ---------------------------------------------------------------------------

_WA_ANDROID_RE = re.compile(
    r"^(\d{1,2}[/.]\d{1,2}[/.](?:20)?\d{2})[,\s]+(\d{1,2}:\d{2}(?::\d{2})?(?:\s*[AaPp][Mm])?)\s*[-–]\s*([^:]{1,48}?):\s*(.+)$"
)
_WA_IOS_RE = re.compile(
    r"^\[(\d{1,2}[/.]\d{1,2}[/.](?:20)?\d{2})[,\s]+(\d{1,2}:\d{2}(?::\d{2})?(?:\s*[AaPp][Mm])?)\]\s*([^:]{1,48}?):\s*(.+)$"
)
_GENERIC_AUTH_RE = re.compile(
    r"^(?:\[[^\]]+\]\s*)?([@+A-Za-zÀ-ÿ\u0600-\u06FF\u1200-\u137F0-9_.'’\- ]{2,42})\s*[:\-–]\s+(.{4,})$"
)
_FALSE_AUTHOR_PREFIXES = {
    "http", "https", "www", "urgent", "alerte", "breaking", "source", "note",
    "info", "rappel", "important", "attention", "video", "vidéo", "photo",
}


def _simhash64_tokens(tokens: Set[str]) -> int:
    """Calcule une empreinte SimHash 64-bits déterministe O(|tokens|) pour regroupement linéaire copypasta."""
    v = [0] * 64
    for tok in tokens:
        h = int.from_bytes(hashlib.blake2b(tok.encode("utf-8"), digest_size=8).digest(), "little")
        for b in range(64):
            v[b] += 1 if (h >> b) & 1 else -1
    out = 0
    for b in range(64):
        if v[b] > 0:
            out |= 1 << b
    return out


def _parse_thread_messages(raw_text: str) -> Tuple[str, List[Dict[str, str]], List[str]]:
    """
    Détecte automatiquement le format du fil collé :
    - `json_export` (liste/objet JSON structuré)
    - `whatsapp_export` (Android `DD/MM/YYYY, HH:MM - Auteur: msg` & iOS `[DD/MM/YYYY, HH:MM:SS] +253...: msg`)
    - `text_thread` (Facebook / TikTok / X multi-lignes avec rattachement des lignes orphelines).
    """
    text = normalize_multilingual_text(raw_text or "").strip()
    timestamps_found: List[str] = []

    # 1. Tentative export JSON structuré
    if text.startswith(("[", "{")):
        try:
            obj = json.loads(text)
            items = obj if isinstance(obj, list) else (obj.get("messages") or obj.get("comments") or [])
            if isinstance(items, list) and items and isinstance(items[0], dict):
                parsed_json: List[Dict[str, str]] = []
                for it in items:
                    auth = str(it.get("author") or it.get("from") or it.get("user") or it.get("username") or "").strip()[:60]
                    msg = str(it.get("text") or it.get("message") or it.get("body") or it.get("content") or "").strip()
                    ts = str(it.get("date") or it.get("timestamp") or it.get("created_at") or "").strip()
                    if ts:
                        timestamps_found.append(ts)
                    if msg:
                        parsed_json.append({"author": auth, "text": msg, "timestamp": ts})
                if parsed_json:
                    return "json_export", parsed_json, timestamps_found
        except Exception:
            pass

    lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
    wa_hits = sum(1 for ln in lines[:40] if _WA_ANDROID_RE.match(ln) or _WA_IOS_RE.match(ln))
    detected_format = "whatsapp_export" if wa_hits >= 2 else "text_thread"

    records: List[Dict[str, str]] = []
    for ln in lines:
        m_wa = _WA_ANDROID_RE.match(ln) or _WA_IOS_RE.match(ln)
        if m_wa:
            ts_s = f"{m_wa.group(1)} {m_wa.group(2)}"
            auth = m_wa.group(3).strip()
            msg = m_wa.group(4).strip()
            timestamps_found.append(ts_s)
            records.append({"author": auth, "text": msg, "timestamp": ts_s})
            continue

        if detected_format == "whatsapp_export" and records:
            # Ligne de continuation d'un message WhatsApp multi-lignes
            records[-1]["text"] = f"{records[-1]['text']}\n{ln}"
            continue

        m_auth = _GENERIC_AUTH_RE.match(ln)
        if m_auth:
            auth = m_auth.group(1).strip()
            msg = m_auth.group(2).strip()
            first_word = auth.lower().split()[0] if auth else ""
            if first_word not in _FALSE_AUTHOR_PREFIXES and not auth.lower().startswith(("http", "www")):
                records.append({"author": auth, "text": msg, "timestamp": ""})
                continue

        # Continuation multi-lignes d'un post court précédent OU message autonome
        if records and len(ln) < 60 and not re.search(r"\d{1,2}[/.]\d{1,2}[/.]\d{2,4}", ln):
            records[-1]["text"] = f"{records[-1]['text']} {ln}"
        elif len(ln) >= 6:
            records.append({"author": "", "text": ln, "timestamp": ""})

    return detected_format, records, timestamps_found


def analyze_social_thread_sync(
    raw_text: str,
    platform: str = "facebook",
    *,
    input_tz_offset: int = 3,
    save_investigation: bool = True,
    actor: str = "Analyste SDAT",
    role: str = "analyst",
) -> Dict[str, Any]:
    """
    Analyse un fil multi-formats (Facebook, TikTok, X, WhatsApp Android/iOS/+253, JSON) :
    - Auto-détection du format + rattachement des messages multi-lignes
    - Normalisation Unicode NFC / Bidi / Arabe + lexiques FR/EN/AR/SO/AM par frontières de mots
    - Détection copypasta / astroturfing en O(N) via SimHash 64-bits sur TOUS les messages avec distinction
      `multi_account_astroturfing` (`distinct_authors >= 2`) vs `self_spam_flood`
    - Chronobiologie calibrée sur `input_tz_offset` (défaut UTC+3 Djibouti).
    """
    text = normalize_multilingual_text(raw_text or "").strip()
    if len(text) < 20:
        raise ValueError("Collez un fil de commentaires ou de publications d'au moins 20 caractères.")

    detected_format, records, extracted_ts = _parse_thread_messages(text)
    full_blob = "\n".join(r["text"] for r in records) if records else text

    authors: Counter[str] = Counter()
    for r in records:
        if r["author"]:
            authors[r["author"]] += 1

    mentions = Counter(f"@{m.lower()}" for m in _AT_MENTION_RE.findall(full_blob))
    hashtags = Counter(f"#{h.lower()}" for h in _HASHTAG_RE.findall(full_blob))
    urls = sorted(set(_URL_RE.findall(full_blob)))[:25]
    phones = sorted(set(p.strip() for p in _PHONE_DJ_INTL_RE.findall(text)))[:20]
    emails = sorted(set(e.lower() for e in _EMAIL_RE.findall(full_blob)))[:15]
    iocs = [{"ioc_type": i["ioc_type"], "value_defanged": i["value_defanged"]} for i in extract_iocs_from_text(full_blob)[:20]]

    # Détection copypasta O(N) via SimHash 64-bits (4 bandes de 16 bits) + vérification Jaccard sur TOUS les messages
    indexed_msgs: List[Tuple[str, str, Set[str], int]] = []
    buckets: Dict[Tuple[int, int], List[int]] = defaultdict(list)

    for rec in records:
        msg = rec["text"]
        if len(msg) < 20:
            continue
        norm_msg = normalize_arabic_text(msg.lower())
        toks = set(re.findall(r"[\w\u0600-\u06FF\u1200-\u137F]{3,}", norm_msg))
        if len(toks) < 3:
            continue
        sh = _simhash64_tokens(toks)
        idx = len(indexed_msgs)
        indexed_msgs.append((msg, rec["author"] or f"anon#{idx}", toks, sh))
        for band in range(4):
            buckets[(band, (sh >> (band * 16)) & 0xFFFF)].append(idx)

    used: Set[int] = set()
    spam_clusters: List[Dict[str, Any]] = []
    for i, (msg_i, auth_i, toks_i, sh_i) in enumerate(indexed_msgs):
        if i in used:
            continue
        cands: Set[int] = set()
        for band in range(4):
            cands.update(buckets[(band, (sh_i >> (band * 16)) & 0xFFFF)])
        group_msgs = [msg_i]
        group_authors = {auth_i.lower()}
        for j in sorted(cands):
            if j <= i or j in used:
                continue
            msg_j, auth_j, toks_j, sh_j = indexed_msgs[j]
            if (sh_i ^ sh_j).bit_count() <= 10:
                inter = len(toks_i & toks_j)
                union = len(toks_i | toks_j)
                if union > 0 and (inter / float(union)) >= 0.70:
                    used.add(j)
                    group_msgs.append(msg_j)
                    group_authors.add(auth_j.lower())
        if len(group_msgs) >= 2:
            used.add(i)
            cluster_kind = "multi_account_astroturfing" if len(group_authors) >= 2 else "self_spam_flood"
            spam_clusters.append({
                "count": len(group_msgs),
                "distinct_authors": len(group_authors),
                "cluster_kind": cluster_kind,
                "sample_text": group_msgs[0][:220],
            })
    spam_clusters.sort(key=lambda c: (c["distinct_authors"], c["count"]), reverse=True)

    # Marqueurs d'influence / tonalité multilingues FR/EN/AR/SO/AM avec frontières de mots strictes
    norm_all = normalize_arabic_text(full_blob.lower())
    tone_hits: Dict[str, List[str]] = {}
    for cat, kws in _INFLUENCE_TONE_KEYWORDS.items():
        found = []
        for kw in kws:
            kw_n = normalize_arabic_text(kw.lower())
            if re.search(rf"(?<!\w){re.escape(kw_n)}(?!\w)", norm_all):
                found.append(kw)
        if found:
            tone_hits[cat] = found

    # Chronobiologie calibrée sur le fuseau local (défaut Djibouti EAT = +3)
    chrono = None
    ts_source: Any = extracted_ts if len(extracted_ts) >= 5 else text
    dts = parse_flexible_timestamps(ts_source, default_tz_offset=input_tz_offset)
    if len(dts) >= 5:
        try:
            chrono = analyze_chronobiology_sync(
                timestamps_a=ts_source,
                label_a=f"Fil {platform}",
                claimed_tz_offset=input_tz_offset,
                input_tz_offset=input_tz_offset,
            )
        except Exception:
            chrono = None

    multi_acc_clusters = [c for c in spam_clusters if c["cluster_kind"] == "multi_account_astroturfing"]
    self_spam_clusters = [c for c in spam_clusters if c["cluster_kind"] == "self_spam_flood"]
    risk = min(100, len(multi_acc_clusters) * 28 + len(self_spam_clusters) * 10 + len(tone_hits) * 15 + (15 if phones else 0))

    summary = (
        f"Analyse fil {platform} ({detected_format}, {len(records)} msg(s)) : {len(authors) + len(mentions)} compte(s), "
        f"{len(multi_acc_clusters)} cluster(s) astroturfing multi-comptes"
        f"{f' + {len(self_spam_clusters)} auto-spam' if self_spam_clusters else ''}, "
        f"{len(phones)} n° tél, {len(iocs)} IOC."
    )

    result: Dict[str, Any] = {
        "platform": platform,
        "detected_format": detected_format,
        "lines_count": len(records),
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
            target_handle=f"Fil {platform} ({len(records)} msgs)",
            target_kind="thread",
            risk_score=risk,
            summary=summary,
            data=result,
            actor=actor,
            role=role,
        )
        result["investigation"] = inv
    return result


# ---------------------------------------------------------------------------
# MOTEUR 5 : DÉTECTEUR INTERNE CIB / DISARM MULTI-SIGNAUX (COORNET / MANGO-TREE)
# ---------------------------------------------------------------------------

def _parse_utc_aware(raw_iso: Any) -> Optional[datetime]:
    if not raw_iso:
        return None
    try:
        dt = datetime.fromisoformat(str(raw_iso).strip().replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.astimezone(timezone.utc)
    except Exception:
        return None


def detect_internal_cib_campaigns_sync(hours: int = 72, window_minutes: int = 35) -> Dict[str, Any]:
    """
    Détecte les campagnes coordonnées / amplifications rapides (CIB — DISARM) sur la base locale OpenVeille :
    - Tri `ORDER BY published_at DESC LIMIT 2000` (les rafales les plus récentes d'abord !)
    - Normalisation stricte UTC aware (zéro crash sur timestamps mixtes)
    - Regroupement multi-vecteurs : `ai_cluster_id`, `canonical_url_hash` (co-partage exact d'URL),
      et empreinte sémantique partagée (`extract_semantic_tokens` sur `title` + `title_fr` + arabe normalisé)
    - Filtre anti-faux-positifs presse : déclasse en « Reprise médiatique synchrone » les dépêches portées
      uniquement par des médias fiables grade A/B (sans Telegram/OSINT terrain ni image recyclée)
    - Taxonomie DISARM exacte (`T0049`, `T0104`, `T0084`, `T0086`).
    """
    hrs = max(6, min(720, int(hours)))
    cutoff = (datetime.now(timezone.utc) - timedelta(hours=hrs)).isoformat()

    with get_db_connection() as conn:
        rows = conn.execute(
            """
            SELECT a.id, a.title, a.title_fr, a.summary, a.source_name, a.engine, a.url,
                   a.canonical_url_hash, a.published_at, a.ai_cluster_id, a.image_recycled_flag,
                   COALESCE(s.reliability_grade, '') AS reliability_grade,
                   COALESCE(s.source_type, '') AS source_type
            FROM articles a
            LEFT JOIN sources s ON s.id = a.source_id
            WHERE a.published_at >= ?
            ORDER BY a.published_at DESC
            LIMIT 2000
            """,
            (cutoff,),
        ).fetchall()

    groups: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
    for r in rows:
        d = dict(r)
        keys_for_row: List[str] = []
        if d.get("ai_cluster_id"):
            keys_for_row.append(f"cluster:{d['ai_cluster_id']}")
        elif d.get("canonical_url_hash"):
            keys_for_row.append(f"url:{d['canonical_url_hash']}")
        else:
            # Fusionner titre VO + titre FR normalisés arabe + tokens sémantiques partagés (avec sigles FAD/IGAD/UA)
            t_both = normalize_arabic_text(f"{d.get('title') or ''} {d.get('title_fr') or ''}")
            toks = extract_semantic_tokens(t_both)
            if len(toks) >= 3:
                # 5 tokens les plus longs/informatifs (conformément à la spécification)
                top_toks = sorted(toks, key=lambda w: (-len(w), w))[:5]
                keys_for_row.append("sig:" + "|".join(sorted(top_toks[:4])))

        for k in keys_for_row:
            groups[k].append(d)

    campaigns: List[Dict[str, Any]] = []
    press_syndications_filtered = 0

    for key, items in groups.items():
        parsed: List[Tuple[datetime, Dict[str, Any]]] = []
        for it in items:
            dt = _parse_utc_aware(it.get("published_at"))
            if dt is not None:
                parsed.append((dt, it))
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

        if len(best_burst) < 3:
            continue

        span_min = round((best_burst[-1][0] - best_burst[0][0]).total_seconds() / 60.0, 1)
        engines = {str(b[1].get("engine") or "").lower() for b in best_burst}
        has_tg = "telegram" in engines
        has_recycled = any(bool(b[1].get("image_recycled_flag")) for b in best_burst)
        has_cross_platform = len(engines) >= 2
        url_hashes = {b[1].get("canonical_url_hash") for b in best_burst if b[1].get("canonical_url_hash")}
        has_co_shared_url = len(url_hashes) == 1 and len(best_burst) >= 3

        # Détecter si toutes les sources sont uniquement des médias de presse grade A/B (syndication AFP/Reuters)
        grades = [str(b[1].get("reliability_grade") or "").upper() for b in best_burst]
        all_trusted_press = (
            all(g in ("A", "B") for g in grades)
            and not has_tg
            and not has_recycled
            and not has_co_shared_url
        )

        if all_trusted_press:
            press_syndications_filtered += 1
            # Ne pas lever une fausse alerte CIB T0049 à 90/100 sur une dépêche AFP reprise par 4 journaux A/B !
            continue

        coord_score = 40 + len(best_burst) * 10
        if span_min <= 15:
            coord_score += 15
        if has_tg:
            coord_score += 10
        if has_recycled:
            coord_score += 15
        if has_co_shared_url:
            coord_score += 10
        coord_score = min(100, coord_score)

        disarm_tags = ["T0049 — Flood Information Space (amplification coordonnée)"]
        if has_cross_platform or has_tg:
            disarm_tags.append("T0104 — Cross-Platform Posting / Relais Telegram rapide")
        if has_recycled:
            disarm_tags.append("T0084 — Reuse Existing Content (recyclage visuel hors contexte)")
        if has_co_shared_url:
            disarm_tags.append("T0049.003 — Co-partage simultané d'URL identique")

        p0 = best_burst[0][1]
        campaigns.append({
            "campaign_key": key,
            "campaign_kind": "cib_coordinated",
            "headline": p0.get("title_fr") or p0.get("title") or "",
            "patient_zero_source": p0["source_name"],
            "patient_zero_at": p0["published_at"],
            "patient_zero_article_id": int(p0["id"]),
            "distinct_sources_count": len(best_burst),
            "burst_span_minutes": span_min,
            "coordination_score": coord_score,
            "signals": {
                "telegram_relay": has_tg,
                "cross_platform": has_cross_platform,
                "recycled_media": has_recycled,
                "co_shared_url": has_co_shared_url,
            },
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
        "press_syndications_filtered": press_syndications_filtered,
        "campaigns": campaigns[:20],
        "analyzed_at": utc_now_iso(),
    }


def build_socmint_dorks(
    query: str,
    city: str = "Djibouti",
    date_from: str = "",
    date_to: str = "",
) -> Dict[str, Any]:
    """Génère des opérateurs SOCMINT de précision prêts à cliquer sur les grands réseaux sociaux."""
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
# PERSISTANCE, CHAÎNE PROBANTE SHA-256, RATTACHEMENT DOSSIER & RAPPORT A4
# ---------------------------------------------------------------------------

def list_socmint_investigations_sync(limit: int = 40) -> List[Dict[str, Any]]:
    lim = max(1, min(limit, 150))
    with get_db_connection() as conn:
        rows = conn.execute(
            """
            SELECT si.id, si.case_code, si.target_handle, si.target_kind, si.risk_score, si.risk_level,
                   si.summary, si.avatar_asset, si.case_id, cf.code_ref AS linked_case_code,
                   si.bundle_sha256, si.seal_id, si.captured_by, si.created_at
            FROM socmint_investigations si
            LEFT JOIN case_files cf ON cf.id = si.case_id
            ORDER BY si.created_at DESC, si.id DESC
            LIMIT ?
            """,
            (lim,),
        ).fetchall()
    return [dict(r) for r in rows]


def get_socmint_investigation_sync(inv_id: int) -> Optional[Dict[str, Any]]:
    with get_db_connection() as conn:
        row = conn.execute(
            """
            SELECT si.*, cf.code_ref AS linked_case_code
            FROM socmint_investigations si
            LEFT JOIN case_files cf ON cf.id = si.case_id
            WHERE si.id = ?
            """,
            (inv_id,),
        ).fetchone()
    if not row:
        return None
    d = dict(row)
    try:
        d["data"] = json.loads(d.get("data_json") or "{}")
    except Exception:
        d["data"] = {}
    d.pop("data_json", None)
    d.pop("bundle_path", None)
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
    if not target.is_relative_to(sdir) or not target.is_file():
        raise ValueError("Asset SOCMINT introuvable.")
    ext = target.suffix.lower()
    mime = "image/png" if ext == ".png" else ("image/webp" if ext == ".webp" else "image/jpeg")
    return target, mime


def get_socmint_bundle_bytes_sync(inv_id: int) -> Tuple[bytes, str, str]:
    """Retourne `(bundle_bytes, filename, expected_sha256)` du bundle JSON canonique sur disque."""
    with get_db_connection() as conn:
        row = conn.execute(
            "SELECT case_code, bundle_path, bundle_sha256 FROM socmint_investigations WHERE id = ?",
            (inv_id,),
        ).fetchone()
    if not row:
        raise ValueError("Enquête SOCMINT introuvable.")
    ev_root = _ensure_socmint_evidence_root()
    bpath = Path(row["bundle_path"] or "").resolve() if row["bundle_path"] else (ev_root / f"{row['case_code']}.bundle.json").resolve()
    if not bpath.is_relative_to(ev_root) or not bpath.is_file():
        raise ValueError("Bundle probatoire JSON introuvable sur le disque.")
    return bpath.read_bytes(), f"{row['case_code']}.bundle.json", str(row["bundle_sha256"] or "")


def verify_socmint_bundle_sync(inv_id: int) -> Dict[str, Any]:
    """Vérifie l'intégrité cryptographique SHA-256 du bundle JSON sur disque + chaîne d'audit SDAT."""
    with get_db_connection() as conn:
        row = conn.execute(
            "SELECT id, case_code, target_handle, target_kind, bundle_path, bundle_sha256, seal_id, created_at FROM socmint_investigations WHERE id = ?",
            (inv_id,),
        ).fetchone()
    if not row:
        raise ValueError("Enquête SOCMINT introuvable.")

    ev_root = _ensure_socmint_evidence_root()
    expected = str(row["bundle_sha256"] or "")
    now_iso = utc_now_iso()
    bpath = Path(row["bundle_path"] or "").resolve() if row["bundle_path"] else (ev_root / f"{row['case_code']}.bundle.json").resolve()
    audit_chain = verify_audit_chain_sync()

    if not expected or not bpath.is_relative_to(ev_root) or not bpath.is_file():
        return {
            "valid": False,
            "investigation_id": inv_id,
            "case_code": row["case_code"],
            "expected_sha256": expected,
            "actual_sha256": "",
            "file_exists": False,
            "file_size_bytes": 0,
            "seal_id": row["seal_id"],
            "audit_chain_valid": bool(audit_chain.get("valid", False)),
            "verified_at": now_iso,
            "reason": "Bundle JSON probatoire introuvable ou hors coffre EVIDENCE_DIR.",
        }

    raw = bpath.read_bytes()
    actual = hashlib.sha256(raw).hexdigest()
    ok = hmac.compare_digest(actual, expected)
    return {
        "valid": ok,
        "investigation_id": inv_id,
        "case_code": row["case_code"],
        "expected_sha256": expected,
        "actual_sha256": actual,
        "file_exists": True,
        "file_size_bytes": len(raw),
        "seal_id": row["seal_id"],
        "audit_chain_valid": bool(audit_chain.get("valid", False)),
        "verified_at": now_iso,
        "reason": "Intégrité SHA-256 du bundle SOCMINT confirmée — aucune altération détectée." if ok else "ALERTE : L'empreinte SHA-256 du bundle ne correspond plus au scellé enregistré !",
    }


def attach_socmint_to_case_sync(
    inv_id: int,
    case_id: int,
    note: str = "",
    actor: str = "Analyste SDAT",
    role: str = "analyst",
) -> Dict[str, Any]:
    """
    Rattache une enquête SOCMINT à un Dossier SDAT ET crée/associe un scellé `SDAT-EV-...` dans `evidence_seals`
    pointant sur le bundle JSON canonique immuable.
    """
    with get_db_connection() as conn:
        inv_row = conn.execute("SELECT * FROM socmint_investigations WHERE id = ?", (inv_id,)).fetchone()
        if not inv_row:
            raise ValueError(f"Enquête SOCMINT #{inv_id} introuvable.")
        c_row = conn.execute("SELECT id, code_ref FROM case_files WHERE id = ?", (case_id,)).fetchone()
        if not c_row:
            raise ValueError(f"Dossier #{case_id} introuvable.")

        seal_id = inv_row["seal_id"]
        bundle_path = str(inv_row["bundle_path"] or "")
        bundle_sha = str(inv_row["bundle_sha256"] or "")
        inv_data = json.loads(inv_row["data_json"] or "{}")
        media_sha = str(inv_data.get("sha256") or "")

        if not seal_id and bundle_path and Path(bundle_path).is_file():
            seal_code = f"SDAT-EV-SOC-{datetime.now(timezone.utc).strftime('%Y%m%d')}-{secrets.token_hex(3).upper()}"
            fsize = Path(bundle_path).stat().st_size
            meta_j = json.dumps({
                "source_module": "socmint_v93",
                "socmint_case_code": inv_row["case_code"],
                "target_kind": inv_row["target_kind"],
                "target_handle": inv_row["target_handle"],
                "risk_score": inv_row["risk_score"],
            }, ensure_ascii=False)
            cur_s = conn.execute(
                """
                INSERT INTO evidence_seals (
                    seal_code, article_id, case_id, title, source_name, source_url,
                    captured_by, bundle_path, bundle_sha256, media_sha256,
                    file_size_bytes, metadata_json, created_at
                )
                VALUES (?, NULL, ?, ?, ?, '', ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    seal_code,
                    case_id,
                    f"SOCMINT {inv_row['case_code']} — {inv_row['target_handle']}"[:200],
                    f"SOCMINT ({str(inv_row['target_kind']).upper()})",
                    actor[:80],
                    bundle_path,
                    bundle_sha,
                    media_sha,
                    fsize,
                    meta_j,
                    utc_now_iso(),
                ),
            )
            seal_id = int(cur_s.lastrowid)
        elif seal_id:
            conn.execute("UPDATE evidence_seals SET case_id = ? WHERE id = ?", (case_id, seal_id))

        conn.execute(
            "UPDATE socmint_investigations SET case_id = ?, seal_id = ? WHERE id = ?",
            (case_id, seal_id, inv_id),
        )
        conn.execute("UPDATE case_files SET updated_at = ? WHERE id = ?", (utc_now_iso(), case_id))
        conn.commit()

    body = [
        f"[SOCMINT / ANTI-AVATAR {inv_row['case_code']}] Cible : {inv_row['target_handle']} ({str(inv_row['target_kind']).upper()})",
        f"Score d'alerte : {inv_row['risk_score']}/100 ({inv_row['risk_level']}) | SHA-256 bundle : {bundle_sha[:24]}…",
        f"Synthèse : {inv_row['summary']}",
    ]
    if note.strip():
        body.append(f"Note analyste : {note.strip()[:500]}")
    add_case_note(case_id, "\n".join(body), author=actor)
    record_audit_event(actor, role, "socmint_attached_case", "socmint_investigation", inv_id, f"{inv_row['case_code']} -> {c_row['code_ref']}")
    return get_socmint_investigation_sync(inv_id)  # type: ignore[return-value]


def detach_socmint_from_case_sync(inv_id: int, actor: str = "Analyste SDAT", role: str = "analyst") -> Dict[str, Any]:
    with get_db_connection() as conn:
        row = conn.execute("SELECT case_code, case_id FROM socmint_investigations WHERE id = ?", (inv_id,)).fetchone()
        if not row:
            raise ValueError(f"Enquête SOCMINT #{inv_id} introuvable.")
        conn.execute("UPDATE socmint_investigations SET case_id = NULL WHERE id = ?", (inv_id,))
        conn.commit()
    record_audit_event(actor, role, "socmint_detached_case", "socmint_investigation", inv_id, row["case_code"])
    return get_socmint_investigation_sync(inv_id)  # type: ignore[return-value]


def delete_socmint_investigation_sync(inv_id: int, actor: str = "Analyste SDAT", role: str = "analyst") -> bool:
    with get_db_connection() as conn:
        row = conn.execute("SELECT case_code, bundle_path FROM socmint_investigations WHERE id = ?", (inv_id,)).fetchone()
        if not row:
            return False
        conn.execute("DELETE FROM socmint_investigations WHERE id = ?", (inv_id,))
        conn.commit()
    try:
        root = _ensure_socmint_root()
        sdir = (root / row["case_code"]).resolve()
        if sdir.is_relative_to(root) and sdir.is_dir():
            shutil.rmtree(sdir, ignore_errors=True)
    except OSError:
        pass
    try:
        ev_root = _ensure_socmint_evidence_root()
        if row["bundle_path"]:
            bp = Path(row["bundle_path"]).resolve()
            if bp.is_relative_to(ev_root) and bp.is_file():
                bp.unlink(missing_ok=True)
    except OSError:
        pass
    record_audit_event(actor, role, "socmint_deleted", "socmint_investigation", inv_id, row["case_code"])
    return True


def _inline_image_data_uri(inv_id: int, filename: str) -> str:
    try:
        fpath, mime = resolve_socmint_asset_sync(inv_id, filename)
        raw = fpath.read_bytes()
        if len(raw) <= 2 * 1024 * 1024:
            return f"data:{mime};base64,{base64.b64encode(raw).decode('ascii')}"
    except Exception:
        pass
    return ""


def render_socmint_report_html(inv_id: int) -> str:
    inv = get_socmint_investigation_sync(inv_id)
    if not inv:
        raise ValueError("Enquête SOCMINT introuvable.")
    e = html.escape
    verif = verify_socmint_bundle_sync(inv_id)
    sha256 = inv.get("bundle_sha256") or hashlib.sha256(
        json.dumps(inv.get("data") or {}, ensure_ascii=False, sort_keys=True).encode("utf-8")
    ).hexdigest()
    badge_col = "#991b1b" if inv["risk_score"] >= 55 else ("#92400e" if inv["risk_score"] >= 30 else "#065f46")
    d = inv.get("data") or {}
    kind = inv["target_kind"]

    details_rows = ""
    extra_visual_block = ""

    if kind == "username":
        telem = d.get("telemetry") or {}
        if telem:
            details_rows += (
                f"<tr><td>Télémétrie Scan</td><td>{telem.get('found', 0)} trouvé(s) / {telem.get('not_found', 0)} absent(s)</td>"
                f"<td>WAF {telem.get('waf_blocked', 0)} · 429 {telem.get('rate_limited', 0)} · Err {telem.get('network_errors', 0)}</td>"
                f"<td>{d.get('platforms_checked', 0)} requêtes via safe_fetch</td></tr>"
            )
        for h in (d.get("hits") or []):
            details_rows += (
                f"<tr><td>{e(str(h.get('platform')))}</td><td>{e(str(h.get('display_name') or ''))}</td>"
                f"<td>{e(str(h.get('bio') or '')[:180])}</td><td style='word-break:break-all;'>{e(str(h.get('url') or ''))}</td></tr>"
            )
    elif kind == "stylometry":
        for r in (d.get("rankings") or []):
            ci = f"IC95 [{r.get('ci_95_low')}–{r.get('ci_95_high')}%] · Impostors {r.get('impostor_win_rate_pct')}%"
            details_rows += (
                f"<tr><td><strong>{e(str(r.get('candidate_name')))}</strong></td><td><strong>{r.get('score_pct')}%</strong><br/><small>{e(ci)}</small></td>"
                f"<td>N-gram {r.get('char_ngram_pct')}% · Cosine Delta {r.get('burrows_delta_pct')}% · Struct {r.get('structure_pct')}%</td>"
                f"<td>{e(', '.join(r.get('shared_tics') or []))}</td></tr>"
            )
        for pair in (d.get("pairwise_matrix") or []):
            details_rows += (
                f"<tr><td>Matrice croisée</td><td>{e(str(pair.get('account_a')))} ↔ {e(str(pair.get('account_b')))}</td>"
                f"<td>{pair.get('score_pct')}%</td><td>Comparaison paire à paire</td></tr>"
            )
    elif kind == "avatar":
        details_rows += (
            f"<tr><td>SHA-256 binaire original</td><td colspan='3' style='font-family:monospace;word-break:break-all;'>{e(str(d.get('sha256') or ''))}</td></tr>"
        )
        c2 = d.get("c2pa") or {}
        df = d.get("dqt_fft") or {}
        gm = d.get("geometry") or {}
        details_rows += (
            f"<tr><td>YuNet &amp; FFT 2D / SRM</td><td>Visage détecté : {'Oui' if gm.get('face_detected') else 'Non'} (err FFHQ={gm.get('stylegan_eye_alignment_err')})</td>"
            f"<td>FFT HF {df.get('fft_hf_ratio')}% · Pic z={df.get('fft_periodic_peak_z')} · SRM σ={df.get('srm_noise_std')}</td>"
            f"<td>C2PA : {e(str(c2.get('c2pa_verdict') or 'none'))} · {e(str(df.get('platform_signature') or ''))}</td></tr>"
        )
        for s in (d.get("signals") or []):
            details_rows += f"<tr><td>Signal Avatar</td><td colspan='3'>{e(str(s))}</td></tr>"
        for m in (d.get("cluster_matches") or []):
            details_rows += f"<tr><td>Multi-comptes (pHash)</td><td>{e(str(m.get('ref_code')))} — {e(str(m.get('target')))}</td><td>Distance {m.get('distance')} bits</td><td>{e(str(m.get('match_kind')))}</td></tr>"

        av_uri = _inline_image_data_uri(inv_id, "avatar.jpg")
        gr_uri = _inline_image_data_uri(inv_id, "stylegan_grid.png")
        ns_uri = _inline_image_data_uri(inv_id, "noise_residual.png")
        imgs = []
        if av_uri:
            imgs.append(f"<figure style='margin:0;text-align:center;'><img src='{av_uri}' style='max-height:170px;border:1px solid #cbd5e1;border-radius:4px;'/><figcaption style='font-size:10px;color:#475569;'>Avatar original (sanitisé)</figcaption></figure>")
        if gr_uri:
            imgs.append(f"<figure style='margin:0;text-align:center;'><img src='{gr_uri}' style='max-height:170px;border:1px solid #cbd5e1;border-radius:4px;'/><figcaption style='font-size:10px;color:#475569;'>Grille Bellingcat + YuNet ONNX</figcaption></figure>")
        if ns_uri:
            imgs.append(f"<figure style='margin:0;text-align:center;'><img src='{ns_uri}' style='max-height:170px;border:1px solid #cbd5e1;border-radius:4px;'/><figcaption style='font-size:10px;color:#475569;'>Résidu bruit capteur SRM</figcaption></figure>")
        if imgs:
            extra_visual_block = f"<div style='display:flex;gap:12px;margin:12px 0;justify-content:center;flex-wrap:wrap;'>{''.join(imgs)}</div>"
    elif kind == "telegram":
        for f in (d.get("top_forwarded_sources") or []):
            details_rows += f"<tr><td>Transfert Telegram</td><td>{e(str(f.get('source')))}</td><td>{f.get('count')} fois</td><td>Canal relayé</td></tr>"
        for dom in (d.get("top_external_domains") or []):
            details_rows += f"<tr><td>Domaine externe</td><td>{e(str(dom.get('domain')))}</td><td>{dom.get('count')} fois</td><td>Lien extrait</td></tr>"
        for ph in (d.get("phones_found") or []):
            details_rows += f"<tr><td>Téléphone</td><td colspan='3'>{e(str(ph))}</td></tr>"
    elif kind == "social_url":
        details_rows += (
            f"<tr><td>Plateforme / Auteur</td><td>{e(str(d.get('platform')))} · {e(str(d.get('author') or d.get('handle') or ''))}</td>"
            f"<td>Date : {e(str(d.get('upload_date') or 'N/A'))}</td><td style='word-break:break-all;'>{e(str(d.get('url') or ''))}</td></tr>"
        )
        if d.get("description"):
            details_rows += f"<tr><td>Description</td><td colspan='3'>{e(str(d.get('description'))[:600])}</td></tr>"
        for ioc in (d.get("iocs") or []):
            details_rows += f"<tr><td>IOC ({e(str(ioc.get('ioc_type')))})</td><td colspan='3' style='font-family:monospace;'>{e(str(ioc.get('value_defanged')))}</td></tr>"
    elif kind == "thread":
        details_rows += (
            f"<tr><td>Fil analysé</td><td>{e(str(d.get('platform')))} ({e(str(d.get('detected_format') or 'text'))})</td>"
            f"<td>{d.get('lines_count', 0)} messages · {len(d.get('top_authors') or [])} auteurs</td>"
            f"<td>{len(d.get('copypaste_clusters') or [])} clusters · {len(d.get('phones') or [])} tél.</td></tr>"
        )
        for c in (d.get("copypaste_clusters") or []):
            details_rows += (
                f"<tr><td>Cluster ({e(str(c.get('cluster_kind') or 'copypaste'))})</td><td>{c.get('count')}x ({c.get('distinct_authors', '?')} auteurs)</td>"
                f"<td colspan='2'>{e(str(c.get('sample_text') or ''))}</td></tr>"
            )
        for auth in (d.get("top_authors") or [])[:15]:
            details_rows += f"<tr><td>Participant</td><td>{e(str(auth.get('name')))}</td><td>{auth.get('count')} msg(s)</td><td>Fil {e(str(d.get('platform')))}</td></tr>"
        for cat, kws in (d.get("influence_tone_hits") or {}).items():
            details_rows += f"<tr><td>Tonalité ({e(str(cat))})</td><td colspan='3'>{e(', '.join(kws))}</td></tr>"
    elif kind == "chronobiology":
        pa = d.get("profile_a") or {}
        details_rows += (
            f"<tr><td>Sommeil centré</td><td>{e(str(pa.get('sleep_window_eat') or ''))}</td>"
            f"<td>Fuseau probable : {e(str(pa.get('inferred_tz_label') or ''))} (conf. {e(str(pa.get('tz_confidence') or ''))})</td>"
            f"<td>Score Bot : {pa.get('bot_score')}/100 · CV diurne : {pa.get('diurnal_cv')}</td></tr>"
        )
        cb = d.get("comparison_b") or {}
        if cb:
            details_rows += (
                f"<tr><td>Corrélation Compte B</td><td>{e(str(cb.get('label_b')))} ({cb.get('rhythm_correlation_pct')}%)</td>"
                f"<td>{cb.get('rapid_relays_15min')} relais &lt;15min (p={cb.get('relay_p_value')}) · {cb.get('exact_collisions_5s')} collision(s)</td>"
                f"<td>{e(str(cb.get('verdict') or ''))}</td></tr>"
            )

    if not details_rows:
        details_rows = f"<tr><td colspan='4'>{e(str(inv['summary']))}</td></tr>"

    seal_status_html = (
        f"<span style='color:#4ade80;font-weight:700;'>INTÈGRE (vérifié sur disque · {verif['file_size_bytes']} octets)</span>"
        if verif["valid"]
        else f"<span style='color:#f87171;font-weight:700;'>NON VÉRIFIÉ ({e(str(verif['reason']))})</span>"
    )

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
  <div class="no-print" style="display:flex;justify-content:flex-end;gap:8px;margin-bottom:10px;">
    <a href="/api/socmint/{inv_id}/bundle.json" download style="background:#0369a1;color:#fff;text-decoration:none;padding:8px 12px;border-radius:6px;font-weight:600;font-size:12px;">Télécharger Bundle JSON Canonique</a>
    <button onclick="window.print()" style="background:#0f172a;color:#fff;border:none;padding:8px 14px;border-radius:6px;cursor:pointer;font-weight:600;font-size:12px;">Imprimer / Enregistrer en PDF</button>
  </div>
  <div class="hdr">
    <div style="font-size:11px;text-transform:uppercase;color:#475569;font-weight:700;">Police Nationale de Djibouti — SDAT · Centre SOCMINT &amp; Anti-Avatar V9.3</div>
    <h1 style="margin:4px 0 0;font-size:20px;">Rapport d'Attribution &amp; Renseignement Social ({e(kind.upper())})</h1>
    <div style="font-size:12px;color:#334155;">Référence : <strong>{e(inv['case_code'])}</strong> · Cible : <strong>{e(inv['target_handle'])}</strong> · {e(str(inv['created_at']))} par {e(str(inv['captured_by']))}</div>
  </div>
  <div class="banner">Score d'alerte : {inv['risk_score']}/100 ({e(inv['risk_level'].upper())}) — {e(inv['summary'])}</div>
  <div class="hash">
    Empreinte d'intégrité SHA-256 : {e(sha256)}<br/>
    Statut du scellé disque : {seal_status_html} · Chaîne audit SDAT : {'VALIDE' if verif.get('audit_chain_valid') else 'À VÉRIFIER'}
  </div>
  {extra_visual_block}
  <table>
    <thead><tr><th>Élément / Plateforme</th><th>Valeur / Identité</th><th>Indice / Métrique</th><th>Détail / Lien</th></tr></thead>
    <tbody>{details_rows}</tbody>
  </table>
</body></html>"""
