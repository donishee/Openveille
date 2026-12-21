"""
OpenVeille V9.5 — Moniteur Passif de Pages Publiques Facebook (SOCMINT Continu + Coffre Médias + Identity Drift).
100 % passif, 100 % légal, 0 login, 0 cookie, 0 clé API obligatoire, 100 % CPU Docker Windows.

Fonctionnement :
1. Lecture publique anonyme (SSR HTML `facebook.com/<page>` via `safe_fetch(..., prefer_curl=True)`) :
   extrait fiche officielle (nom, abonnés, bio propre, avatar HD) + publications publiques exposées en SSR
   (`CometFeedUnit` / `Story` : texte intégral, horodatage UTC exact, URL permanente `pfbid`,
   réactions/commentaires/partages, images HD `scontent`, hashtags, mentions, `+253`, IOCs).
2. Sanctuarisation locale anti-expiration (`oe=`) :
   télécharge et déduplique par SHA-256 chaque avatar de page et chaque photo de publication dans
   `{MEDIA_DIR}/fb_vault/<sha256>.jpg`, calcule les empreintes perceptuelles (`dHash`, `pHash`, `center_dHash`),
   et garantit la pérennité des preuves même après expiration des liens signés Meta ou suppression du post.
3. Détection d'« Identity Drift » & Suppressions/Éditions de publications :
   - Historise les mutations de profil (changement de nom, changement visuel d'avatar par SHA-256 + Hamming dHash > 4,
     modification de la bio propre sans faux positifs liés au compteur d'abonnés, pic/chute d'abonnés,
     page devenue inaccessible ou restaurée) avec instantanés périodiques (`facebook_page_snapshots`).
   - Détecte les publications modifiées a posteriori (sauvegarde immuable du texte original + diff avant/après)
     et les publications supprimées (disparition dans la fenêtre temporelle + vérification passive du permalien
     ou contrôle à la demande par l'analyste), tout en conservant la preuve locale intacte.
4. Passerelle RSS optionnelle (`rss_url` facultatif par page) & Synchronisation Desk (`articles`, `engine='facebook'`).
"""

from __future__ import annotations

import asyncio
import hashlib
import html as html_mod
import io
import json
import logging
import os
import re
import urllib.parse
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Set, Tuple

import feedparser
from bs4 import BeautifulSoup
from PIL import Image

from app.core.config import get_settings
from app.core.security import (
    DEFAULT_USER_AGENT,
    PayloadTooLargeError,
    SSRFError,
    normalize_http_url,
    safe_fetch,
    validate_external_url,
)
from app.database import get_db_connection, record_audit_event, utc_now_iso
from app.services.attribution_forensics import analyze_chronobiology_sync, normalize_multilingual_text
from app.services.cti_engine import extract_iocs_from_text
from app.services.image_forensics import hamming_distance_hex
from app.services.media_lab_pro import compute_multi_hashes_sync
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
_FOLLOWERS_NUM_RE = re.compile(
    r"(\d[\d\s\u202f\u00a0.,]*)\s*([kKmMbB])?",
    flags=re.IGNORECASE,
)
_OG_STATS_HEADER_RE = re.compile(
    r"^.*?\d[\d\s\u202f\u00a0.,]*[kKmM]?\s*"
    r"(?:followers|abonnés|abonnes|J['’]aime|likes|personnes aiment)"
    r"(?:\s*[·•\-]\s*[\d\s\u202f\u00a0.,kKmM]+\s*(?:en parlent|talking about this|were here|étaient ici|personnes suivent|following|suivent))*"
    r"\s*(?:\.|·|—|-|\|)\s*",
    flags=re.IGNORECASE,
)
_FB_RESERVED_PATHS = {
    "login", "reg", "recover", "watch", "marketplace", "gaming", "events",
    "bookmarks", "notifications", "messages", "friends", "settings", "help",
    "policies", "privacy", "share", "sharer", "sharer.php", "plugins", "reel", "photo",
}
_VAULT_ALLOWED_FORMATS = {"JPEG", "PNG", "WEBP", "GIF", "MPO", "AVIF"}
_VAULT_MAX_IMAGE_PIXELS = 25_000_000
_SHA256_HEX_RE = re.compile(r"^[0-9a-f]{64}$")

_POST_DELETED_MARKERS = (
    "this content isn't available",
    "this content isn’t available",
    "ce contenu n'est pas disponible",
    "ce contenu n’est pas disponible",
    "this page isn't available",
    "this page isn’t available",
    "cette page n'est pas disponible",
    "cette page n’est pas disponible",
    "content isn't available right now",
    "content isn’t available right now",
    "n'est pas disponible pour le moment",
    "n’est pas disponible pour le moment",
    "the link you followed may be broken",
    "le lien que vous avez suivi est peut-être rompu",
    "attachment unavailable",
    "pièce jointe non disponible",
)
_POST_LOGIN_WALL_MARKERS = (
    "log into facebook",
    "log in to facebook",
    "se connecter à facebook",
    "connectez-vous à facebook",
    "you must log in to continue",
    "vous devez vous connecter pour continuer",
)


# ---------------------------------------------------------------------------
# NORMALISATION, BIO PROPRE & COMPTEUR D'ABONNÉS (ZÉRO FAUX POSITIF DRIFT)
# ---------------------------------------------------------------------------


def parse_followers_count(followers_label: str) -> Optional[int]:
    """
    Convertit une chaîne d'abonnés Facebook (`'25 170 followers'`, `'12,4 K abonnés'`, `'1.5M likes'`)
    en entier exact pour la détection d'anomalies et l'historique longitudinal.
    """
    raw = (followers_label or "").strip()
    if not raw:
        return None
    m = _FOLLOWERS_NUM_RE.search(raw)
    if not m:
        return None
    num_str = re.sub(r"[\s\u202f\u00a0]", "", m.group(1)).strip(".,")
    suffix = (m.group(2) or "").lower()
    if not num_str:
        return None

    try:
        if suffix in ("k", "m", "b"):
            # Avec suffixe K/M/B, ',' ou '.' représente un séparateur décimal (`12,4 K` -> 12400)
            val = float(num_str.replace(",", "."))
            mult = {"k": 1_000, "m": 1_000_000, "b": 1_000_000_000}[suffix]
            return max(0, int(round(val * mult)))
        # Sans suffixe, ',' ou '.' suivi de 3 chiffres est un séparateur de milliers (`25,170` ou `25.170`)
        digits_only = re.sub(r"[.,]", "", num_str)
        if not digits_only.isdigit():
            return None
        return int(digits_only)
    except Exception:
        return None


def extract_clean_facebook_bio(raw_og_desc: str, display_name: str = "") -> str:
    """
    Extrait la bio rédactionnelle propre d'une page Facebook en supprimant l'en-tête dynamique
    `<Nom>. <N> followers · <M> en parlent.` injecté par Meta dans `og:description`.
    Empêche les variations quotidiennes d'abonnés de déclencher de fausses alertes `bio_changed`.
    """
    raw = normalize_multilingual_text(raw_og_desc or "").strip()
    if not raw:
        return ""
    stripped = _OG_STATS_HEADER_RE.sub("", raw, count=1).strip()
    if stripped == raw:
        # Cas où la description ne contient QUE le nom + compteurs sans point final ni texte de bio
        if _FOLLOWERS_RE.search(raw) and re.search(
            r"(?:followers|abonnés|abonnes|likes|J['’]aime|en parlent|talking about this|were here|étaient ici)\s*\.?$",
            raw,
            flags=re.IGNORECASE,
        ):
            return ""
        # Retirer un éventuel préfixe identique au nom d'affichage
        dn = (display_name or "").strip()
        if dn and stripped.casefold().startswith(dn.casefold()):
            rem = stripped[len(dn):].lstrip(" .·|-:,")
            if rem:
                stripped = rem
    return re.sub(r"\s+", " ", stripped).strip()[:500]


def _normalize_text_for_diff(text: str) -> str:
    return re.sub(r"\s+", " ", normalize_multilingual_text(text or "")).strip()


def _url_base_path(url: str) -> str:
    """Retourne l'URL sans les paramètres de signature temporaire (`?oe=...&oh=...`)."""
    raw = (url or "").strip()
    if not raw:
        return ""
    return raw.split("?", 1)[0]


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
        if host not in (
            "facebook.com", "www.facebook.com", "m.facebook.com",
            "web.facebook.com", "mbasic.facebook.com", "fb.com", "www.fb.com",
        ):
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


# ---------------------------------------------------------------------------
# COFFRE LOCAL DES MÉDIAS FACEBOOK (ANTI-EXPIRATION `oe=` + SHA-256 + pHash)
# ---------------------------------------------------------------------------


def ensure_fb_vault_dir() -> Path:
    """Garantit l'existence du sous-répertoire dédié `{MEDIA_DIR}/fb_vault` (protégé contre purge orpheline)."""
    vault_dir = Path(get_settings().media_dir) / "fb_vault"
    vault_dir.mkdir(parents=True, exist_ok=True)
    return vault_dir


def resolve_fb_vault_file(sha256_hex: str) -> Path:
    """Résout de manière sécurisée (anti path-traversal) un fichier sanctuarisé du coffre Facebook."""
    clean = (sha256_hex or "").strip().lower()
    if not _SHA256_HEX_RE.fullmatch(clean):
        raise ValueError("Empreinte SHA-256 invalide.")
    vault_dir = ensure_fb_vault_dir().resolve()
    target = (vault_dir / f"{clean}.jpg").resolve()
    if not target.is_relative_to(vault_dir) or not target.is_file():
        raise ValueError("Média Facebook introuvable dans le coffre local.")
    return target


def vault_facebook_image_bytes_sync(raw_bytes: bytes, original_url: str = "") -> Dict[str, Any]:
    """
    Valide, déduplique par SHA-256, calcule les empreintes perceptuelles (`dHash`, `pHash`, `center_dHash`),
    convertit proprement en JPEG assaini (anti-polyglotte, supporte AVIF/WebP/PNG/JPEG/GIF) et sauvegarde
    dans `{MEDIA_DIR}/fb_vault/<sha256>.jpg` + enregistre la fiche dans `facebook_media_vault`.
    """
    if not raw_bytes or len(raw_bytes) < 200:
        raise ValueError("Flux image vide ou trop court.")

    Image.MAX_IMAGE_PIXELS = _VAULT_MAX_IMAGE_PIXELS
    sha256_hex = hashlib.sha256(raw_bytes).hexdigest()
    vault_dir = ensure_fb_vault_dir()
    target_path = vault_dir / f"{sha256_hex}.jpg"
    local_web_path = f"/media/fb_vault/{sha256_hex}.jpg"

    with Image.open(io.BytesIO(raw_bytes)) as img:
        fmt = (img.format or "").upper()
        if fmt not in _VAULT_ALLOWED_FORMATS:
            raise ValueError(f"Format image non autorisé : {fmt}")
        if getattr(img, "is_animated", False):
            img.seek(0)
        if img.mode in ("RGBA", "LA") or (img.mode == "P" and "transparency" in img.info):
            rgba = img.convert("RGBA")
            bg = Image.new("RGB", rgba.size, (255, 255, 255))
            bg.paste(rgba, mask=rgba.split()[3])
            rgb = bg
        else:
            rgb = img.convert("RGB")

        width, height = rgb.size
        if not target_path.is_file() or target_path.stat().st_size < 200:
            save_img = rgb.copy()
            if save_img.width > 1920 or save_img.height > 1920:
                save_img.thumbnail((1920, 1920), Image.Resampling.LANCZOS)
            tmp_path = vault_dir / f"{sha256_hex}.jpg.tmp.{os.getpid()}"
            try:
                save_img.save(str(tmp_path), "JPEG", quality=88, optimize=True)
                os.replace(str(tmp_path), str(target_path))
            except Exception:
                if tmp_path.exists():
                    tmp_path.unlink(missing_ok=True)
                raise

    hashes = compute_multi_hashes_sync(raw_bytes)
    dhash_hex = hashes["dhash_hex"]
    phash_hex = hashes["phash_hex"]
    center_dhash_hex = hashes["center_dhash_hex"]
    now = utc_now_iso()

    with get_db_connection() as conn:
        conn.execute(
            """
            INSERT OR IGNORE INTO facebook_media_vault (
                sha256, local_path, dhash_hex, phash_hex, center_dhash_hex,
                width, height, byte_size, mime_type, original_url, first_seen_at
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'image/jpeg', ?, ?)
            """,
            (
                sha256_hex,
                local_web_path,
                dhash_hex,
                phash_hex,
                center_dhash_hex,
                int(width),
                int(height),
                int(len(raw_bytes)),
                (original_url or "")[:1000],
                now,
            ),
        )
        conn.commit()

    return {
        "url": original_url,
        "local_path": local_web_path,
        "sha256": sha256_hex,
        "dhash": dhash_hex,
        "phash": phash_hex,
        "center_dhash": center_dhash_hex,
        "width": int(width),
        "height": int(height),
        "byte_size": int(len(raw_bytes)),
        "vaulted_at": now,
    }


async def _vault_facebook_media_url(url: str) -> Optional[Dict[str, Any]]:
    """Télécharge passivement une image Facebook (`scontent`) via `safe_fetch` et la sanctuarise en local."""
    clean_u = (url or "").strip()
    if not clean_u.startswith(("http://", "https://")) or is_sovereign_strict_mode():
        return None
    settings = get_settings()
    try:
        res = await safe_fetch(
            clean_u,
            headers={
                "User-Agent": DEFAULT_USER_AGENT,
                "Accept": "image/jpeg,image/png,image/webp,image/avif;q=0.9,*/*;q=0.5",
            },
            timeout=15.0,
            max_bytes=settings.max_media_bytes,
            use_curl_fallback=True,
        )
        if res.status_code != 200 or not res.content or len(res.content) < 200:
            return None
        return await asyncio.to_thread(vault_facebook_image_bytes_sync, res.content, clean_u)
    except (SSRFError, PayloadTooLargeError) as exc:
        logger.warning(f"[FB-VAULT] Média refusé par politique sécurité ({clean_u[:80]}): {exc}")
        return None
    except Exception as exc:
        logger.debug(f"[FB-VAULT] Échec sanctuarisation média ({clean_u[:80]}): {exc}")
        return None


async def _vault_media_list(urls: List[str], *, max_items: int = 6) -> List[Dict[str, Any]]:
    """Sanctuarise en parallèle borné (max 3 simultanés) une liste d'images de publication."""
    clean_urls = [u for u in (urls or []) if isinstance(u, str) and u.startswith(("http://", "https://"))][:max_items]
    if not clean_urls or is_sovereign_strict_mode():
        return []
    sem = asyncio.Semaphore(3)

    async def _one(u: str) -> Optional[Dict[str, Any]]:
        async with sem:
            return await _vault_facebook_media_url(u)

    results = await asyncio.gather(*(_one(u) for u in clean_urls), return_exceptions=True)
    vaulted: List[Dict[str, Any]] = []
    seen_sha: Set[str] = set()
    for r in results:
        if isinstance(r, dict) and r.get("sha256") and r["sha256"] not in seen_sha:
            seen_sha.add(r["sha256"])
            vaulted.append(r)
    return vaulted


async def analyze_vaulted_facebook_media(
    sha256_hex: str,
    *,
    label: str = "Avatar Facebook sanctuarisé",
    actor: str = "Analyste SDAT",
    role: str = "analyst",
) -> Dict[str, Any]:
    """Lance une Autopsie Avatar complète (YuNet/FFT/C2PA/MIH) directement sur un média local du coffre FB (100 % offline)."""
    from app.services.socmint_engine import analyze_avatar_forensics

    fpath = await asyncio.to_thread(resolve_fb_vault_file, sha256_hex)
    raw_bytes = await asyncio.to_thread(fpath.read_bytes)
    return await analyze_avatar_forensics(
        raw_bytes=raw_bytes,
        target_handle=(label or f"fb_vault:{sha256_hex[:12]}")[:120],
        actor=actor,
        role=role,
    )


# ---------------------------------------------------------------------------
# EXTRACTION ENTITÉS, SSR HTML & PASSERELLE RSS
# ---------------------------------------------------------------------------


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
            ct = obj.get("creation_time")
            if isinstance(ct, int) and 1_400_000_000 < ct < 2_200_000_000:
                if creation_ts is None or ct > creation_ts:
                    creation_ts = ct

            actors = obj.get("actors")
            if isinstance(actors, list) and actors and isinstance(actors[0], dict):
                nm = actors[0].get("name")
                if isinstance(nm, str) and nm.strip() and not author_name:
                    author_name = nm.strip()[:140]

            for uk in ("wwwURL", "permalink_url", "url"):
                uv = obj.get(uk)
                if isinstance(uv, str) and uv.startswith("http") and any(
                    tok in uv for tok in ("/posts/", "/videos/", "/reel/", "/photo", "pfbid", "story_fbid", "permalink")
                ):
                    if not post_url or "pfbid" in uv:
                        post_url = uv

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

            rc = obj.get("reaction_count")
            if isinstance(rc, dict) and isinstance(rc.get("count"), int):
                reactions_count = max(reactions_count, rc["count"])
            cc = obj.get("total_comment_count")
            if isinstance(cc, int):
                comments_count = max(comments_count, cc)
            sc_obj = obj.get("share_count")
            if isinstance(sc_obj, dict) and isinstance(sc_obj.get("count"), int):
                shares_count = max(shares_count, sc_obj["count"])

            uri = obj.get("uri")
            if isinstance(uri, str) and "scontent" in uri and uri.startswith("http"):
                w = obj.get("width")
                h = obj.get("height")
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
    - Métadonnées OpenGraph (titre officiel, abonnés, bio propre, avatar, URL canonique)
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
    display_name = re.sub(r"\s*[|·\-]\s*Facebook\s*$", "", display_name, flags=re.IGNORECASE).strip()

    followers_label = ""
    if og_desc:
        m_fol = _FOLLOWERS_RE.search(og_desc)
        if m_fol:
            followers_label = re.sub(r"\s+", " ", m_fol.group(1)).strip()
    followers_count = parse_followers_count(followers_label)
    bio_clean = extract_clean_facebook_bio(og_desc, display_name=display_name)

    raw_stories: List[Dict[str, Any]] = []

    def _find_stories(obj: Any, depth: int = 0) -> None:
        if depth > 22:
            return
        if isinstance(obj, dict):
            if obj.get("__typename") == "Story" and isinstance(obj.get("comet_sections"), dict):
                raw_stories.append(obj)
                return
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
        "followers_count": followers_count,
        "bio": og_desc[:500],
        "bio_clean": bio_clean[:500],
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


# ---------------------------------------------------------------------------
# CLASSIFICATION PASSIVE DE DISPONIBILITÉ D'UN PERMALIEN POST (ZÉRO FAUX POSITIF)
# ---------------------------------------------------------------------------


def classify_facebook_post_permalink_html(
    status_code: int,
    html_text: str,
    expected_text: str = "",
) -> Tuple[str, str]:
    """
    Classifie le résultat d'un contrôle passif de permalien Facebook :
    - `('deleted', reason)` uniquement si HTTP 404/410 ou marqueur explicite d'indisponibilité Meta.
    - `('online', reason)` si la publication publique est confirmée présente.
    - `('inconclusive', reason)` si mur de connexion ou erreur réseau/WAF (jamais de faux positif).
    """
    if status_code in (404, 410):
        return "deleted", f"permalink_http_{status_code}"
    if status_code >= 500 or status_code in (403, 429) or status_code == 0:
        return "inconclusive", f"http_{status_code}"

    low = (html_text or "")[:60_000].lower()
    if any(mk in low for mk in _POST_DELETED_MARKERS):
        return "deleted", "permalink_unavailable"

    soup = BeautifulSoup(html_text or "", "lxml")
    og_title_el = soup.find("meta", property="og:title")
    og_desc_el = soup.find("meta", property="og:description")
    og_title = str(og_title_el.get("content") or "").strip() if og_title_el else ""
    og_desc = str(og_desc_el.get("content") or "").strip() if og_desc_el else ""

    if og_title.lower() in _POST_LOGIN_WALL_MARKERS or (not og_desc and any(w in low[:8000] for w in _POST_LOGIN_WALL_MARKERS)):
        return "inconclusive", "login_wall_or_rate_limit"

    if '"creation_time"' in (html_text or "") or '"comet_sections"' in (html_text or "") or len(og_desc) >= 25:
        return "online", "permalink_active"

    if expected_text:
        tokens = [w for w in re.findall(r"[A-Za-zÀ-ÿ0-9]{5,}", expected_text.lower())][:6]
        if tokens and sum(1 for tok in tokens if tok in low) >= max(1, min(2, len(tokens))):
            return "online", "text_match_active"

    return "inconclusive", "indeterminate_response"


# ---------------------------------------------------------------------------
# PERSISTANCE, SYNCHRO DESK, IDENTITY DRIFT & SUPPRESSIONS
# ---------------------------------------------------------------------------


def _record_fb_event(
    conn: Any,
    *,
    page_id: int,
    event_type: str,
    severity: str,
    title: str,
    old_value: str = "",
    new_value: str = "",
    post_id: Optional[int] = None,
    meta: Optional[Dict[str, Any]] = None,
    detected_at: Optional[str] = None,
) -> int:
    cur = conn.execute(
        """
        INSERT INTO facebook_page_events (
            page_id, event_type, severity, title, old_value, new_value,
            post_id, meta_json, acknowledged, detected_at
        )
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, 0, ?)
        """,
        (
            page_id,
            event_type,
            severity,
            title[:240],
            (old_value or "")[:1000],
            (new_value or "")[:1000],
            post_id,
            json.dumps(meta or {}, ensure_ascii=False),
            detected_at or utc_now_iso(),
        ),
    )
    return int(cur.lastrowid)


def _refresh_page_counters(conn: Any, page_id: int) -> None:
    posts_cnt = conn.execute(
        "SELECT COUNT(*) FROM facebook_page_posts WHERE page_id = ?",
        (page_id,),
    ).fetchone()[0]
    del_cnt = conn.execute(
        "SELECT COUNT(*) FROM facebook_page_posts WHERE page_id = ? AND is_deleted = 1",
        (page_id,),
    ).fetchone()[0]
    drift_cnt = conn.execute(
        "SELECT COUNT(*) FROM facebook_page_events WHERE page_id = ? AND acknowledged = 0",
        (page_id,),
    ).fetchone()[0]
    conn.execute(
        """
        UPDATE facebook_watched_pages
        SET posts_count = ?, deleted_posts_count = ?, drift_events_count = ?
        WHERE id = ?
        """,
        (int(posts_cnt), int(del_cnt), int(drift_cnt), page_id),
    )


def _sync_fb_post_to_desk_articles(conn: Any, page_row: Dict[str, Any], post: Dict[str, Any]) -> None:
    """Insère ou met à jour (média local sanctuarisé) une publication Facebook dans `articles` (Desk)."""
    guid_hash = hashlib.sha256(f"fb_post:{post['post_uid']}".encode("utf-8")).hexdigest()
    local_imgs = post.get("local_images") or []
    local_img_path = (
        local_imgs[0]["local_path"]
        if local_imgs and isinstance(local_imgs[0], dict) and local_imgs[0].get("local_path")
        else (page_row.get("avatar_local_path") or None)
    )
    now = utc_now_iso()

    existing = conn.execute(
        "SELECT id, local_image_path FROM articles WHERE guid_hash = ?",
        (guid_hash,),
    ).fetchone()
    if existing:
        if local_img_path and not existing["local_image_path"]:
            conn.execute(
                """
                UPDATE articles
                SET local_image_path = ?, is_sanctuarized = 1,
                    sanctuarized_at = COALESCE(sanctuarized_at, ?)
                WHERE id = ?
                """,
                (local_img_path, now, existing["id"]),
            )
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
            published_at, summary, content_clean, image_url,
            local_image_path, is_sanctuarized, sanctuarized_at,
            engine, created_at
        )
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'facebook', ?)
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
            local_img_path,
            1 if local_img_path else 0,
            now if local_img_path else None,
            now,
        ),
    )


def _persist_poll_results_sync(
    page_id: int,
    *,
    meta: Dict[str, Any],
    posts: List[Dict[str, Any]],
    avatar_vault: Optional[Dict[str, Any]] = None,
    status: str,
    error_msg: str = "",
) -> Dict[str, Any]:
    now = utc_now_iso()
    new_posts = 0
    updated_posts = 0
    drift_events_created: List[Dict[str, Any]] = []
    vanished_probe_ids: List[int] = []

    with get_db_connection() as conn:
        row = conn.execute("SELECT * FROM facebook_watched_pages WHERE id = ?", (page_id,)).fetchone()
        if not row:
            raise ValueError(f"Page Facebook #{page_id} introuvable.")
        page_dict = dict(row)

        had_ok_baseline = bool(page_dict.get("last_polled_at")) and page_dict.get("last_status") == "ok"
        had_v95_bio_baseline = bool(page_dict.get("bio_clean")) or (page_dict.get("followers_count") is not None)
        old_consec_fail = int(page_dict.get("consecutive_failures") or 0)

        old_display_name = (page_dict.get("display_name") or "").strip()
        old_bio_clean = (page_dict.get("bio_clean") or "").strip()
        old_followers_count = page_dict.get("followers_count")
        old_avatar_sha = (page_dict.get("avatar_sha256") or "").strip()
        old_avatar_dhash = (page_dict.get("avatar_dhash") or "").strip()
        old_avatar_local = (page_dict.get("avatar_local_path") or "").strip()

        display_name = (meta.get("display_name") or old_display_name or page_dict["page_handle"]).strip()
        followers_label = (meta.get("followers_label") or page_dict.get("followers_label") or "").strip()
        followers_count = meta.get("followers_count")
        if followers_count is None:
            followers_count = parse_followers_count(followers_label) if followers_label else old_followers_count
        bio_raw = (meta.get("bio") or page_dict.get("bio") or "").strip()
        if "bio_clean" in meta:
            bio_clean = (meta.get("bio_clean") or "").strip()
        else:
            bio_clean = old_bio_clean or extract_clean_facebook_bio(bio_raw, display_name=display_name)
        avatar_url = (meta.get("avatar_url") or page_dict.get("avatar_url") or "").strip()

        new_avatar_local = avatar_vault["local_path"] if avatar_vault else old_avatar_local
        new_avatar_sha = avatar_vault["sha256"] if avatar_vault else old_avatar_sha
        new_avatar_dhash = avatar_vault["dhash"] if avatar_vault else old_avatar_dhash

        page_dict["display_name"] = display_name
        page_dict["avatar_url"] = avatar_url
        page_dict["avatar_local_path"] = new_avatar_local

        # --- 1. DÉTECTION IDENTITY DRIFT SUR LE PROFIL ---
        if status == "ok":
            new_consec_fail = 0
            if old_consec_fail >= 2:
                ev_id = _record_fb_event(
                    conn,
                    page_id=page_id,
                    event_type="page_restored",
                    severity="low",
                    title=f"Page redevenue accessible : {display_name}",
                    old_value="unavailable",
                    new_value="ok",
                    detected_at=now,
                )
                drift_events_created.append({"id": ev_id, "event_type": "page_restored"})

            if had_ok_baseline:
                # 1a. Changement de nom d'affichage (Page laundering / rebranding)
                if (
                    meta.get("display_name")
                    and old_display_name
                    and old_display_name.casefold() != page_dict["page_handle"].casefold()
                    and old_display_name.casefold() != display_name.casefold()
                ):
                    ev_id = _record_fb_event(
                        conn,
                        page_id=page_id,
                        event_type="name_changed",
                        severity="high",
                        title=f"Changement de nom de page : « {old_display_name} » → « {display_name} »",
                        old_value=old_display_name,
                        new_value=display_name,
                        detected_at=now,
                    )
                    drift_events_created.append({"id": ev_id, "event_type": "name_changed"})

                # 1b. Changement réel de photo de profil (SHA-256 différent ET Hamming dHash > 4)
                if (
                    avatar_vault
                    and old_avatar_sha
                    and new_avatar_sha
                    and old_avatar_sha != new_avatar_sha
                ):
                    dist = hamming_distance_hex(old_avatar_dhash, new_avatar_dhash) if (old_avatar_dhash and new_avatar_dhash) else 64
                    if dist > 4:
                        ev_id = _record_fb_event(
                            conn,
                            page_id=page_id,
                            event_type="avatar_changed",
                            severity="medium",
                            title=f"Nouvelle photo de profil détectée (distance perceptuelle {dist}/64)",
                            old_value=old_avatar_local,
                            new_value=new_avatar_local,
                            meta={
                                "old_sha256": old_avatar_sha,
                                "new_sha256": new_avatar_sha,
                                "hamming_distance": dist,
                            },
                            detected_at=now,
                        )
                        drift_events_created.append({"id": ev_id, "event_type": "avatar_changed"})

                # 1c. Changement de bio propre (hors compteurs dynamiques d'abonnés)
                if (
                    had_v95_bio_baseline
                    and "bio_clean" in meta
                    and old_bio_clean.casefold() != bio_clean.casefold()
                    and (abs(len(bio_clean) - len(old_bio_clean)) >= 4 or (old_bio_clean and bio_clean))
                ):
                    ev_id = _record_fb_event(
                        conn,
                        page_id=page_id,
                        event_type="bio_changed",
                        severity="medium",
                        title="Bio / description publique modifiée",
                        old_value=old_bio_clean or "(vide)",
                        new_value=bio_clean or "(supprimée)",
                        detected_at=now,
                    )
                    drift_events_created.append({"id": ev_id, "event_type": "bio_changed"})

                # 1d. Pic ou chute anormale d'abonnés (>= +15% & >= 500, ou chute >= 10% & >= 200)
                if (
                    old_followers_count is not None
                    and followers_count is not None
                    and int(old_followers_count) >= 50
                ):
                    old_fc = int(old_followers_count)
                    new_fc = int(followers_count)
                    delta = new_fc - old_fc
                    pct = round((delta / old_fc) * 100.0, 1)
                    is_surge = delta >= max(500, int(0.15 * old_fc))
                    is_drop = delta <= -max(200, int(0.10 * old_fc))
                    if is_surge or is_drop:
                        direction = "Pic anormal d'abonnés" if delta > 0 else "Chute brutale d'abonnés"
                        ev_id = _record_fb_event(
                            conn,
                            page_id=page_id,
                            event_type="followers_spike",
                            severity="medium",
                            title=f"{direction} : {old_fc:,} → {new_fc:,} ({'+' if delta > 0 else ''}{pct}%)".replace(",", " "),
                            old_value=str(old_fc),
                            new_value=str(new_fc),
                            meta={"delta": delta, "pct": pct},
                            detected_at=now,
                        )
                        drift_events_created.append({"id": ev_id, "event_type": "followers_spike"})
        else:
            new_consec_fail = old_consec_fail + 1
            if had_ok_baseline and new_consec_fail == 2:
                ev_id = _record_fb_event(
                    conn,
                    page_id=page_id,
                    event_type="page_unavailable",
                    severity="high",
                    title=f"Page devenue inaccessible ou restreinte ({error_msg[:100] or status})",
                    old_value="ok",
                    new_value=status,
                    meta={"error": error_msg[:200]},
                    detected_at=now,
                )
                drift_events_created.append({"id": ev_id, "event_type": "page_unavailable"})

        # --- 2. PERSISTANCE DES POSTS + DÉTECTION D'ÉDITION & RESTAURATION ---
        seen_uids_by_method: Dict[str, Set[str]] = {}
        min_pub_by_method: Dict[str, str] = {}

        for post in posts:
            method = post.get("source_method") or "public_ssr"
            seen_uids_by_method.setdefault(method, set()).add(post["post_uid"])
            pub = post.get("published_at") or ""
            if pub and (method not in min_pub_by_method or pub < min_pub_by_method[method]):
                min_pub_by_method[method] = pub

            existing = conn.execute(
                """
                SELECT id, text_content, original_text_content, local_images_json,
                       reactions_count, comments_count, shares_count,
                       is_deleted, is_edited, edit_count
                FROM facebook_page_posts
                WHERE post_uid = ?
                """,
                (post["post_uid"],),
            ).fetchone()

            local_imgs = post.get("local_images") or []
            if existing:
                ex_id = int(existing["id"])
                old_text = existing["text_content"] or ""
                new_text = post.get("text_content") or ""
                norm_old = _normalize_text_for_diff(old_text)
                norm_new = _normalize_text_for_diff(new_text)

                # Fusionner local_images (ne jamais écraser une archive locale existante par vide)
                try:
                    existing_local_imgs = json.loads(existing["local_images_json"] or "[]")
                except Exception:
                    existing_local_imgs = []
                merged_local_imgs = existing_local_imgs if existing_local_imgs else local_imgs
                post["local_images"] = merged_local_imgs

                # Détection d'édition post-publication
                text_changed = (
                    len(norm_new) >= 12
                    and len(norm_old) >= 12
                    and norm_new != norm_old
                    and (abs(len(norm_new) - len(norm_old)) >= 6 or (norm_new not in norm_old and norm_old not in norm_new))
                )
                orig_text = existing["original_text_content"] or ""
                is_edited = int(existing["is_edited"] or 0)
                edit_count = int(existing["edit_count"] or 0)
                edited_at = None
                final_text = old_text

                if text_changed:
                    if not orig_text:
                        orig_text = old_text
                    final_text = new_text
                    is_edited = 1
                    edit_count += 1
                    edited_at = now
                    ev_id = _record_fb_event(
                        conn,
                        page_id=page_id,
                        event_type="post_edited",
                        severity="medium",
                        title=f"Publication modifiée a posteriori (édition #{edit_count})",
                        old_value=old_text[:800],
                        new_value=new_text[:800],
                        post_id=ex_id,
                        meta={"post_url": post["post_url"], "edit_count": edit_count},
                        detected_at=now,
                    )
                    drift_events_created.append({"id": ev_id, "event_type": "post_edited"})

                # Restauration si le post avait été marqué supprimé puis réapparaît
                if int(existing["is_deleted"] or 0) == 1:
                    ev_id = _record_fb_event(
                        conn,
                        page_id=page_id,
                        event_type="post_restored",
                        severity="low",
                        title="Publication réapparue dans le fil public",
                        old_value="deleted",
                        new_value=post["post_url"],
                        post_id=ex_id,
                        detected_at=now,
                    )
                    drift_events_created.append({"id": ev_id, "event_type": "post_restored"})

                conn.execute(
                    """
                    UPDATE facebook_page_posts
                    SET reactions_count = MAX(reactions_count, ?),
                        comments_count = MAX(comments_count, ?),
                        shares_count = MAX(shares_count, ?),
                        text_content = ?,
                        original_text_content = ?,
                        local_images_json = ?,
                        is_deleted = 0,
                        deleted_detected_at = NULL,
                        deletion_reason = '',
                        missing_polls = 0,
                        last_seen_at = ?,
                        is_edited = ?,
                        edit_count = ?,
                        edited_detected_at = COALESCE(?, edited_detected_at)
                    WHERE id = ?
                    """,
                    (
                        int(post.get("reactions_count") or 0),
                        int(post.get("comments_count") or 0),
                        int(post.get("shares_count") or 0),
                        final_text,
                        orig_text,
                        json.dumps(merged_local_imgs, ensure_ascii=False),
                        now,
                        is_edited,
                        edit_count,
                        edited_at,
                        ex_id,
                    ),
                )
                updated_posts += 1
            else:
                conn.execute(
                    """
                    INSERT INTO facebook_page_posts (
                        page_id, post_uid, post_url, author_name, text_content, original_text_content,
                        published_at, reactions_count, comments_count, shares_count,
                        images_json, local_images_json, hashtags_json, mentions_json,
                        phones_json, iocs_json, source_method,
                        is_deleted, missing_polls, last_seen_at, captured_at
                    )
                    VALUES (?, ?, ?, ?, ?, '', ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 0, 0, ?, ?)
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
                        json.dumps(local_imgs, ensure_ascii=False),
                        json.dumps(post.get("hashtags") or [], ensure_ascii=False),
                        json.dumps(post.get("mentions") or [], ensure_ascii=False),
                        json.dumps(post.get("phones") or [], ensure_ascii=False),
                        json.dumps(post.get("iocs") or [], ensure_ascii=False),
                        method,
                        now,
                        now,
                    ),
                )
                new_posts += 1

            if page_dict.get("sync_to_desk"):
                try:
                    _sync_fb_post_to_desk_articles(conn, page_dict, post)
                except Exception as exc:
                    logger.debug(f"Sync Desk FB post ignoré : {exc}")

        # --- 3. DÉTECTION AUTOMATIQUE DE POSTS DISPARUS DANS LA FENÊTRE DU FIL ---
        # Règle anti-faux-positifs : un post n'est considéré "disparu du fil" que si le poll actuel
        # a retourné au moins une publication PLUS ANCIENNE (`published_at > min_seen_pub`) pour la même méthode,
        # prouvant qu'il n'a pas simplement glissé hors de la limite anonyme Meta.
        if status == "ok":
            for method, seen_uids in seen_uids_by_method.items():
                min_pub = min_pub_by_method.get(method)
                if not min_pub or not seen_uids:
                    continue
                placeholders = ",".join("?" for _ in seen_uids)
                candidates = conn.execute(
                    f"""
                    SELECT id, post_url, text_content, missing_polls
                    FROM facebook_page_posts
                    WHERE page_id = ?
                      AND source_method = ?
                      AND is_deleted = 0
                      AND published_at > ?
                      AND post_uid NOT IN ({placeholders})
                    ORDER BY published_at DESC
                    LIMIT 10
                    """,
                    [page_id, method, min_pub, *seen_uids],
                ).fetchall()
                for cand in candidates:
                    cid = int(cand["id"])
                    new_miss = int(cand["missing_polls"] or 0) + 1
                    if new_miss >= 2:
                        conn.execute(
                            """
                            UPDATE facebook_page_posts
                            SET missing_polls = ?, is_deleted = 1,
                                deleted_detected_at = ?, deletion_reason = 'vanished_from_feed_window'
                            WHERE id = ?
                            """,
                            (new_miss, now, cid),
                        )
                        preview = (cand["text_content"] or "")[:140]
                        ev_id = _record_fb_event(
                            conn,
                            page_id=page_id,
                            event_type="post_deleted",
                            severity="high",
                            title=f"Publication supprimée/retirée du fil public ({preview[:70]}…)" if len(preview) > 70 else f"Publication supprimée/retirée du fil public",
                            old_value=preview or cand["post_url"],
                            new_value="Supprimé sur Facebook (preuve conservée localement)",
                            post_id=cid,
                            meta={"post_url": cand["post_url"], "reason": "vanished_from_feed_window", "missing_polls": new_miss},
                            detected_at=now,
                        )
                        drift_events_created.append({"id": ev_id, "event_type": "post_deleted"})
                    else:
                        conn.execute(
                            "UPDATE facebook_page_posts SET missing_polls = ? WHERE id = ?",
                            (new_miss, cid),
                        )
                        if len(vanished_probe_ids) < 2:
                            vanished_probe_ids.append(cid)

        # --- 4. MISE À JOUR FICHE PAGE + INSTANTANÉ LONGITUDINAL ---
        conn.execute(
            """
            UPDATE facebook_watched_pages
            SET display_name = ?, followers_label = ?, followers_count = ?,
                bio = ?, bio_clean = ?, avatar_url = ?,
                avatar_local_path = ?, avatar_sha256 = ?, avatar_dhash = ?,
                last_polled_at = ?, last_status = ?, last_error = ?,
                consecutive_failures = ?
            WHERE id = ?
            """,
            (
                display_name[:160],
                followers_label[:80],
                followers_count,
                bio_raw[:500],
                bio_clean[:500],
                avatar_url[:600],
                new_avatar_local[:300],
                new_avatar_sha[:64],
                new_avatar_dhash[:32],
                now,
                status,
                error_msg[:300],
                new_consec_fail,
                page_id,
            ),
        )
        _refresh_page_counters(conn, page_id)

        # Enregistrer un snapshot périodique (1er poll, drift détecté, ou >= 6h depuis le dernier)
        last_snap = conn.execute(
            "SELECT captured_at FROM facebook_page_snapshots WHERE page_id = ? ORDER BY id DESC LIMIT 1",
            (page_id,),
        ).fetchone()
        need_snap = (last_snap is None) or bool(drift_events_created)
        if not need_snap and last_snap and last_snap["captured_at"]:
            try:
                prev_dt = datetime.fromisoformat(last_snap["captured_at"].replace("Z", "+00:00"))
                cur_dt = datetime.fromisoformat(now.replace("Z", "+00:00"))
                need_snap = (cur_dt - prev_dt).total_seconds() >= 6 * 3600
            except Exception:
                need_snap = True

        updated_page = dict(conn.execute("SELECT * FROM facebook_watched_pages WHERE id = ?", (page_id,)).fetchone())
        if need_snap:
            conn.execute(
                """
                INSERT INTO facebook_page_snapshots (
                    page_id, display_name, followers_label, followers_count, bio_clean,
                    avatar_sha256, avatar_local_path, posts_count, status, captured_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    page_id,
                    updated_page["display_name"],
                    updated_page["followers_label"],
                    updated_page["followers_count"],
                    updated_page["bio_clean"],
                    updated_page["avatar_sha256"],
                    updated_page["avatar_local_path"],
                    int(updated_page["posts_count"] or 0),
                    status,
                    now,
                ),
            )
        conn.commit()

    return {
        "page": updated_page,
        "new_posts": new_posts,
        "updated_posts": updated_posts,
        "total_posts": int(updated_page["posts_count"]),
        "drift_events_created": len(drift_events_created),
        "vanished_probe_ids": vanished_probe_ids,
        "status": status,
        "error": error_msg,
    }


async def verify_facebook_post_status(post_id: int) -> Dict[str, Any]:
    """
    Contrôle passif à la demande (ou automatique sur post disparu du fil) de la disponibilité
    en ligne d'une publication Facebook archivée via son permalien.
    """
    if is_sovereign_strict_mode():
        raise ValueError("Vérification en ligne bloquée : Mode Souverain Strict actif.")

    with get_db_connection() as conn:
        row = conn.execute(
            """
            SELECT p.*, wp.page_handle, wp.display_name AS page_display_name
            FROM facebook_page_posts p
            JOIN facebook_watched_pages wp ON wp.id = p.page_id
            WHERE p.id = ?
            """,
            (post_id,),
        ).fetchone()
    if not row:
        raise ValueError(f"Publication Facebook #{post_id} introuvable.")
    post = dict(row)
    post_url = (post.get("post_url") or "").strip()
    if not post_url or not any(tok in post_url for tok in ("pfbid", "/posts/", "/videos/", "/reel/", "/photo", "story_fbid", "permalink")):
        return {
            "post_id": post_id,
            "verdict": "inconclusive",
            "reason": "no_direct_permalink",
            "is_deleted": bool(post.get("is_deleted")),
        }

    try:
        res = await safe_fetch(
            post_url,
            headers={
                "User-Agent": DEFAULT_USER_AGENT,
                "Accept-Language": "fr-FR,fr;q=0.9,en;q=0.8",
                "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
            },
            timeout=14.0,
            max_bytes=3 * 1024 * 1024,
            prefer_curl=True,
            use_curl_fallback=True,
        )
        html_body = res.content.decode("utf-8", errors="replace") if res.content else ""
        verdict, reason = await asyncio.to_thread(
            classify_facebook_post_permalink_html,
            res.status_code,
            html_body,
            post.get("text_content") or "",
        )
    except SSRFError:
        raise
    except Exception as exc:
        return {
            "post_id": post_id,
            "verdict": "inconclusive",
            "reason": f"network_error:{str(exc)[:80]}",
            "is_deleted": bool(post.get("is_deleted")),
        }

    def _apply() -> Dict[str, Any]:
        now = utc_now_iso()
        event_created = False
        with get_db_connection() as conn:
            cur_row = conn.execute(
                "SELECT id, page_id, post_url, text_content, is_deleted FROM facebook_page_posts WHERE id = ?",
                (post_id,),
            ).fetchone()
            if not cur_row:
                return {"post_id": post_id, "verdict": verdict, "reason": reason, "is_deleted": False, "event_created": False}
            pid = int(cur_row["page_id"])
            was_deleted = int(cur_row["is_deleted"] or 0) == 1

            if verdict == "deleted" and not was_deleted:
                conn.execute(
                    """
                    UPDATE facebook_page_posts
                    SET is_deleted = 1, deleted_detected_at = ?, deletion_reason = ?
                    WHERE id = ?
                    """,
                    (now, reason, post_id),
                )
                preview = (cur_row["text_content"] or "")[:140]
                _record_fb_event(
                    conn,
                    page_id=pid,
                    event_type="post_deleted",
                    severity="high",
                    title=f"Suppression confirmée sur Facebook ({preview[:65]}…)" if len(preview) > 65 else "Suppression confirmée sur Facebook",
                    old_value=preview or cur_row["post_url"],
                    new_value="Contenu indisponible sur Facebook (preuve locale intacte)",
                    post_id=post_id,
                    meta={"post_url": cur_row["post_url"], "reason": reason},
                    detected_at=now,
                )
                _refresh_page_counters(conn, pid)
                event_created = True
                is_del_now = True
            elif verdict == "online":
                conn.execute(
                    """
                    UPDATE facebook_page_posts
                    SET is_deleted = 0, deleted_detected_at = NULL, deletion_reason = '',
                        missing_polls = 0, last_seen_at = ?
                    WHERE id = ?
                    """,
                    (now, post_id),
                )
                if was_deleted:
                    _record_fb_event(
                        conn,
                        page_id=pid,
                        event_type="post_restored",
                        severity="low",
                        title="Publication vérifiée de nouveau en ligne",
                        old_value="deleted",
                        new_value=cur_row["post_url"],
                        post_id=post_id,
                        detected_at=now,
                    )
                    event_created = True
                _refresh_page_counters(conn, pid)
                is_del_now = False
            else:
                is_del_now = was_deleted
            conn.commit()
        return {
            "post_id": post_id,
            "verdict": verdict,
            "reason": reason,
            "is_deleted": is_del_now,
            "event_created": event_created,
        }

    return await asyncio.to_thread(_apply)


async def verify_facebook_page_deletions(page_id: int, *, limit: int = 5) -> Dict[str, Any]:
    """Vérifie passivement si les `limit` publications archivées récentes d'une page sont toujours en ligne."""
    if is_sovereign_strict_mode():
        raise ValueError("Vérification en ligne bloquée : Mode Souverain Strict actif.")
    lim = max(1, min(10, int(limit)))
    with get_db_connection() as conn:
        page = conn.execute("SELECT id, display_name FROM facebook_watched_pages WHERE id = ?", (page_id,)).fetchone()
        if not page:
            raise ValueError(f"Page Facebook #{page_id} introuvable.")
        post_ids = [
            int(r["id"])
            for r in conn.execute(
                """
                SELECT id FROM facebook_page_posts
                WHERE page_id = ?
                ORDER BY is_deleted ASC, published_at DESC
                LIMIT ?
                """,
                (page_id, lim),
            ).fetchall()
        ]
    results: List[Dict[str, Any]] = []
    deleted_found = 0
    for idx, pid in enumerate(post_ids):
        r = await verify_facebook_post_status(pid)
        results.append(r)
        if r.get("verdict") == "deleted":
            deleted_found += 1
        if idx + 1 < len(post_ids):
            await asyncio.sleep(0.8)
    return {
        "page_id": page_id,
        "checked": len(results),
        "deleted_found": deleted_found,
        "results": results,
    }


async def poll_facebook_page(page_id: int) -> Dict[str, Any]:
    """
    Interroge passivement une page publique Facebook suivie (+ RSS optionnel),
    sanctuarise localement l'avatar et les photos des posts dans `fb_vault/`,
    détecte l'Identity Drift / éditions / suppressions et archive le tout dans SQLite.
    """
    with get_db_connection() as conn:
        row = conn.execute("SELECT * FROM facebook_watched_pages WHERE id = ?", (page_id,)).fetchone()
        existing_posts_map = {
            r["post_uid"]: (r["local_images_json"] or "[]")
            for r in conn.execute(
                "SELECT post_uid, local_images_json FROM facebook_page_posts WHERE page_id = ?",
                (page_id,),
            ).fetchall()
        }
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

    # 3. Sanctuarisation locale de l'avatar de page (téléchargé seulement si absent localement ou nouvelle image Meta)
    avatar_vault: Optional[Dict[str, Any]] = None
    new_avatar_url = (meta.get("avatar_url") or "").strip()
    if status == "ok" and new_avatar_url:
        old_local = (page.get("avatar_local_path") or "").strip()
        old_sha = (page.get("avatar_sha256") or "").strip()
        local_exists = bool(old_sha) and (ensure_fb_vault_dir() / f"{old_sha}.jpg").is_file()
        url_path_changed = _url_base_path(new_avatar_url) != _url_base_path(page.get("avatar_url") or "")
        if not local_exists or not old_local or url_path_changed:
            avatar_vault = await _vault_facebook_media_url(new_avatar_url)

    # 4. Sanctuarisation locale des photos de posts (nouveaux posts + rattrapage des posts sans média local)
    if status == "ok" and all_posts:
        for post in all_posts:
            imgs = post.get("images") or []
            if not imgs:
                post["local_images"] = []
                continue
            existing_loc = existing_posts_map.get(post["post_uid"], "[]")
            need_vault = (post["post_uid"] not in existing_posts_map) or (existing_loc in ("", "[]"))
            if need_vault:
                post["local_images"] = await _vault_media_list(imgs, max_items=6)

    # 5. Persistance transactionnelle + Identity Drift + fenêtres disparues
    result = await asyncio.to_thread(
        _persist_poll_results_sync,
        page_id,
        meta=meta,
        posts=all_posts,
        avatar_vault=avatar_vault,
        status=status,
        error_msg=err_str,
    )

    # 5b. Rattrapage coffre local pour d'anciens posts archivés (hors fenêtre SSR courante) sans copie locale
    if status == "ok" and not is_sovereign_strict_mode():
        with get_db_connection() as conn:
            pending_backfill = [
                (int(r["id"]), str(r["post_uid"]), json.loads(r["images_json"] or "[]"))
                for r in conn.execute(
                    """
                    SELECT id, post_uid, images_json FROM facebook_page_posts
                    WHERE page_id = ?
                      AND images_json != '[]'
                      AND (local_images_json IS NULL OR local_images_json IN ('', '[]'))
                    ORDER BY published_at DESC
                    LIMIT 4
                    """,
                    (page_id,),
                ).fetchall()
            ]
        for bf_id, bf_uid, bf_imgs in pending_backfill:
            if not bf_imgs:
                continue
            vaulted_bf = await _vault_media_list(bf_imgs, max_items=6)
            if vaulted_bf:
                guid_hash = hashlib.sha256(f"fb_post:{bf_uid}".encode("utf-8")).hexdigest()
                first_local = vaulted_bf[0]["local_path"]
                with get_db_connection() as conn:
                    conn.execute(
                        "UPDATE facebook_page_posts SET local_images_json = ? WHERE id = ?",
                        (json.dumps(vaulted_bf, ensure_ascii=False), bf_id),
                    )
                    conn.execute(
                        """
                        UPDATE articles
                        SET local_image_path = ?, is_sanctuarized = 1,
                            sanctuarized_at = COALESCE(sanctuarized_at, ?)
                        WHERE guid_hash = ? AND (local_image_path IS NULL OR local_image_path = '')
                        """,
                        (first_local, utc_now_iso(), guid_hash),
                    )
                    conn.commit()

    # 6. Vérification passive immédiate sur max 2 posts disparus de la fenêtre temporelle
    probe_ids = result.pop("vanished_probe_ids", []) or []
    if probe_ids and not is_sovereign_strict_mode():
        for pid in probe_ids[:2]:
            try:
                v = await verify_facebook_post_status(pid)
                if v.get("event_created"):
                    result["drift_events_created"] = int(result.get("drift_events_created") or 0) + 1
            except Exception as exc:
                logger.debug(f"Probe disparition post FB #{pid} ignoré : {exc}")
        with get_db_connection() as conn:
            refreshed = conn.execute("SELECT * FROM facebook_watched_pages WHERE id = ?", (page_id,)).fetchone()
            if refreshed:
                result["page"] = dict(refreshed)

    return result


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
        return {
            "page": p,
            "new_posts": 0,
            "updated_posts": 0,
            "total_posts": int(p["posts_count"]),
            "drift_events_created": 0,
            "status": "sovereign_paused",
            "error": "",
        }

    return await poll_facebook_page(page_id)


async def poll_all_facebook_pages() -> Dict[str, Any]:
    """Tâche planifiée APScheduler & action manuelle : actualise toutes les pages Facebook publiques actives."""
    if is_sovereign_strict_mode():
        return {"polled": 0, "new_posts": 0, "drift_events": 0, "skipped_sovereign": True}

    with get_db_connection() as conn:
        ids = [
            int(r["id"])
            for r in conn.execute("SELECT id FROM facebook_watched_pages WHERE is_active = 1 ORDER BY id ASC").fetchall()
        ]
    polled = 0
    total_new = 0
    total_drift = 0
    for idx, pid in enumerate(ids):
        try:
            res = await poll_facebook_page(pid)
            polled += 1
            total_new += int(res.get("new_posts") or 0)
            total_drift += int(res.get("drift_events_created") or 0)
        except Exception as exc:
            logger.debug(f"Poll page FB #{pid} échoué : {exc}")
        if idx + 1 < len(ids):
            await asyncio.sleep(1.2)
    return {"polled": polled, "new_posts": total_new, "drift_events": total_drift, "skipped_sovereign": False}


# ---------------------------------------------------------------------------
# LECTURE, ÉVÉNEMENTS IDENTITY DRIFT, SNAPSHOTS & CRUD
# ---------------------------------------------------------------------------


def list_facebook_pages_sync() -> List[Dict[str, Any]]:
    with get_db_connection() as conn:
        rows = conn.execute(
            """
            SELECT * FROM facebook_watched_pages
            ORDER BY is_active DESC, drift_events_count DESC, posts_count DESC, created_at DESC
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


def list_facebook_events_sync(
    *,
    page_id: Optional[int] = None,
    event_type: Optional[str] = None,
    unacknowledged_only: bool = False,
    limit: int = 60,
) -> Dict[str, Any]:
    lim = max(1, min(200, int(limit)))
    clauses: List[str] = []
    params: List[Any] = []
    if page_id is not None:
        clauses.append("e.page_id = ?")
        params.append(int(page_id))
    if event_type and event_type.strip():
        clauses.append("e.event_type = ?")
        params.append(event_type.strip())
    if unacknowledged_only:
        clauses.append("e.acknowledged = 0")
    where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""

    with get_db_connection() as conn:
        rows = conn.execute(
            f"""
            SELECT e.*, wp.page_handle, wp.display_name AS page_display_name,
                   wp.avatar_local_path AS page_avatar_local_path, wp.avatar_url AS page_avatar_url
            FROM facebook_page_events e
            JOIN facebook_watched_pages wp ON wp.id = e.page_id
            {where_sql}
            ORDER BY e.detected_at DESC, e.id DESC
            LIMIT ?
            """,
            [*params, lim],
        ).fetchall()
        unack_sql = "SELECT COUNT(*) FROM facebook_page_events WHERE acknowledged = 0" + (
            " AND page_id = ?" if page_id is not None else ""
        )
        unack_count = conn.execute(unack_sql, ([int(page_id)] if page_id is not None else [])).fetchone()[0]

    events: List[Dict[str, Any]] = []
    for r in rows:
        d = dict(r)
        try:
            d["meta"] = json.loads(d.pop("meta_json") or "{}")
        except Exception:
            d["meta"] = {}
        events.append(d)

    return {
        "events_count": len(events),
        "unacknowledged_count": int(unack_count),
        "events": events,
    }


def acknowledge_facebook_event_sync(event_id: int) -> Optional[Dict[str, Any]]:
    with get_db_connection() as conn:
        row = conn.execute("SELECT id, page_id FROM facebook_page_events WHERE id = ?", (event_id,)).fetchone()
        if not row:
            return None
        conn.execute("UPDATE facebook_page_events SET acknowledged = 1 WHERE id = ?", (event_id,))
        _refresh_page_counters(conn, int(row["page_id"]))
        conn.commit()
        updated = conn.execute("SELECT * FROM facebook_page_events WHERE id = ?", (event_id,)).fetchone()
        return dict(updated) if updated else None


def acknowledge_all_facebook_events_sync(page_id: Optional[int] = None) -> int:
    with get_db_connection() as conn:
        if page_id is not None:
            cur = conn.execute(
                "UPDATE facebook_page_events SET acknowledged = 1 WHERE page_id = ? AND acknowledged = 0",
                (int(page_id),),
            )
            _refresh_page_counters(conn, int(page_id))
            affected = cur.rowcount
        else:
            page_ids = [
                int(r["page_id"])
                for r in conn.execute("SELECT DISTINCT page_id FROM facebook_page_events WHERE acknowledged = 0").fetchall()
            ]
            cur = conn.execute("UPDATE facebook_page_events SET acknowledged = 1 WHERE acknowledged = 0")
            affected = cur.rowcount
            for pid in page_ids:
                _refresh_page_counters(conn, pid)
        conn.commit()
    return int(affected)


def list_facebook_snapshots_sync(page_id: int, *, limit: int = 40) -> List[Dict[str, Any]]:
    lim = max(1, min(200, int(limit)))
    with get_db_connection() as conn:
        rows = conn.execute(
            """
            SELECT * FROM facebook_page_snapshots
            WHERE page_id = ?
            ORDER BY captured_at DESC, id DESC
            LIMIT ?
            """,
            (int(page_id), lim),
        ).fetchall()
    return [dict(r) for r in rows]


def list_facebook_posts_sync(
    *,
    page_id: Optional[int] = None,
    q: Optional[str] = None,
    deleted_only: bool = False,
    edited_only: bool = False,
    limit: int = 80,
) -> Dict[str, Any]:
    """
    Retourne les publications archivées des pages Facebook suivies (avec médias locaux sanctuarisés,
    drapeaux suppression/édition, statistiques coffre + drift, corpus stylométrique & chronobiologie auto).
    """
    lim = max(1, min(200, int(limit)))
    clauses: List[str] = []
    params: List[Any] = []
    if page_id is not None:
        clauses.append("p.page_id = ?")
        params.append(int(page_id))
    if deleted_only:
        clauses.append("p.is_deleted = 1")
    if edited_only:
        clauses.append("p.is_edited = 1")
    if q and q.strip():
        like = f"%{q.strip()}%"
        clauses.append("(p.text_content LIKE ? OR p.original_text_content LIKE ? OR p.author_name LIKE ? OR wp.display_name LIKE ?)")
        params.extend([like, like, like, like])
    where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""

    with get_db_connection() as conn:
        rows = conn.execute(
            f"""
            SELECT p.*, wp.page_handle, wp.display_name AS page_display_name,
                   wp.avatar_url AS page_avatar_url, wp.avatar_local_path AS page_avatar_local_path,
                   wp.avatar_sha256 AS page_avatar_sha256, wp.page_url AS page_home_url
            FROM facebook_page_posts p
            JOIN facebook_watched_pages wp ON wp.id = p.page_id
            {where_sql}
            ORDER BY p.published_at DESC, p.id DESC
            LIMIT ?
            """,
            [*params, lim],
        ).fetchall()

        scope_where = "WHERE page_id = ?" if page_id is not None else ""
        scope_params = [int(page_id)] if page_id is not None else []
        del_total = conn.execute(f"SELECT COUNT(*) FROM facebook_page_posts {scope_where}{' AND ' if scope_where else 'WHERE '}is_deleted = 1", scope_params).fetchone()[0]
        ed_total = conn.execute(f"SELECT COUNT(*) FROM facebook_page_posts {scope_where}{' AND ' if scope_where else 'WHERE '}is_edited = 1", scope_params).fetchone()[0]
        unack_ev = conn.execute(f"SELECT COUNT(*) FROM facebook_page_events {scope_where}{' AND ' if scope_where else 'WHERE '}acknowledged = 0", scope_params).fetchone()[0]
        vault_total = conn.execute("SELECT COUNT(*) FROM facebook_media_vault").fetchone()[0]

    posts: List[Dict[str, Any]] = []
    timestamps: List[str] = []
    texts: List[str] = []
    for r in rows:
        d = dict(r)
        for jf, key in (
            ("images_json", "images"),
            ("local_images_json", "local_images"),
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
        "stats": {
            "vaulted_media_count": int(vault_total),
            "deleted_posts_count": int(del_total),
            "edited_posts_count": int(ed_total),
            "unacknowledged_events_count": int(unack_ev),
        },
        "stylometry_corpus_sample": "\n\n".join(texts[:30])[:6000],
        "chronobiology": chrono,
    }
