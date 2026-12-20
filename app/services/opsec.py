"""
OPSEC, Mode Souverain Strict & Proxy Média durci anti-fuite IP (OpenVeille V7 — Lot 1).
- Empêche les navigateurs analystes de contacter directement des serveurs d'images distants
  (protection contre les pixels traceurs, fuite d'IP publique SDAT et payloads SVG/EXIF malveillants).
- Re-encode toute image distante en JPEG propre via Pillow (suppression totale EXIF/XMP/IPTC).
- Gère le commutateur « Mode Souverain Strict » (bloque IA cloud, traduction cloud non officielle,
  tuiles cartographiques externes).
"""

import hashlib
import io
import logging
import os
import time
import urllib.parse
from pathlib import Path
from typing import Any, Dict, Tuple

from PIL import Image, ImageOps

from app.core.config import get_settings
from app.core.security import PayloadTooLargeError, SSRFError, safe_fetch
from app.database import (
    get_app_setting,
    record_audit_event,
    set_app_setting,
    verify_audit_chain_sync,
)

logger = logging.getLogger("openveille.opsec")

OPSEC_SETTINGS_DB_KEY = "opsec_config"
PROXY_CACHE_TTL_SEC = 48 * 3600
PROXY_CACHE_MAX_FILES = 600
PROXY_MAX_IMAGE_BYTES = 4 * 1024 * 1024
PROXY_MAX_WIDTH = 1280

# Anti-bombe de décompression Pillow
Image.MAX_IMAGE_PIXELS = 25_000_000


def _mask_proxy_url(raw: str) -> str:
    clean = (raw or "").strip()
    if not clean:
        return ""
    try:
        parsed = urllib.parse.urlparse(clean)
        host = parsed.hostname or ""
        port = f":{parsed.port}" if parsed.port else ""
        scheme = parsed.scheme or "http"
        if parsed.username or parsed.password:
            return f"{scheme}://••••@{host}{port}"
        return f"{scheme}://{host}{port}"
    except Exception:
        return "configured"


def get_opsec_settings_sync() -> Dict[str, Any]:
    """Fusionne les paramètres OPSEC `.env` avec les surcharges persistées en base."""
    settings = get_settings()
    persisted = get_app_setting(OPSEC_SETTINGS_DB_KEY, {}) or {}
    if not isinstance(persisted, dict):
        persisted = {}

    strict = (
        bool(persisted["sovereign_strict_mode"])
        if "sovereign_strict_mode" in persisted
        else bool(settings.sovereign_strict_mode)
    )
    media_proxy = (
        bool(persisted["media_proxy_enabled"])
        if "media_proxy_enabled" in persisted
        else bool(settings.media_proxy_enabled)
    )
    # En mode souverain strict, le proxy média reste forcé actif pour éliminer les fuites IP navigateur
    if strict:
        media_proxy = True

    return {
        "sovereign_strict_mode": strict,
        "media_proxy_enabled": media_proxy,
        "outbound_proxy_configured": bool((settings.outbound_http_proxy or "").strip()),
        "outbound_proxy_masked": _mask_proxy_url(settings.outbound_http_proxy),
        "allow_insecure_tls": bool(settings.allow_insecure_tls),
    }


def is_sovereign_strict_mode() -> bool:
    """Retourne True si le Mode Souverain Strict est actif."""
    try:
        return bool(get_opsec_settings_sync().get("sovereign_strict_mode", False))
    except Exception:
        return bool(get_settings().sovereign_strict_mode)


def update_opsec_settings_sync(
    patch: Dict[str, Any],
    actor: str = "Chef de Service",
    role: str = "chief",
) -> Dict[str, Any]:
    """Met à jour les paramètres OPSEC persistés et trace la modification dans le journal chaîné."""
    current = get_app_setting(OPSEC_SETTINGS_DB_KEY, {}) or {}
    if not isinstance(current, dict):
        current = {}

    changed: list[str] = []
    if "sovereign_strict_mode" in patch and patch["sovereign_strict_mode"] is not None:
        val = bool(patch["sovereign_strict_mode"])
        current["sovereign_strict_mode"] = val
        changed.append(f"sovereign_strict_mode={val}")
    if "media_proxy_enabled" in patch and patch["media_proxy_enabled"] is not None:
        val = bool(patch["media_proxy_enabled"])
        current["media_proxy_enabled"] = val
        changed.append(f"media_proxy_enabled={val}")

    set_app_setting(OPSEC_SETTINGS_DB_KEY, current)
    if changed:
        record_audit_event(
            actor=actor,
            role=role,
            action="opsec_settings_updated",
            target_type="system",
            target_id="opsec",
            detail=", ".join(changed),
        )
    return get_opsec_status_sync()


def _proxy_cache_dir() -> Path:
    settings = get_settings()
    d = Path(settings.media_dir) / "proxy_cache"
    d.mkdir(parents=True, exist_ok=True)
    return d


def _prune_proxy_cache_if_needed(cache_dir: Path) -> None:
    try:
        files = [p for p in cache_dir.iterdir() if p.is_file() and p.suffix == ".jpg"]
        if len(files) <= PROXY_CACHE_MAX_FILES:
            return
        files.sort(key=lambda p: p.stat().st_mtime)
        for old in files[: max(50, len(files) - PROXY_CACHE_MAX_FILES + 50)]:
            try:
                old.unlink()
            except OSError:
                pass
    except Exception:
        pass


def sanitize_image_bytes_to_jpeg(raw_bytes: bytes) -> bytes:
    """
    Décode une image raster via Pillow, applique l'orientation EXIF, redimensionne si trop large,
    convertit en RGB et ré-encode en JPEG propre **sans aucune métadonnée EXIF/XMP/IPTC**.
    Rejette tout contenu non-image (SVG, HTML, PDF, scripts).
    """
    if not raw_bytes:
        raise ValueError("Image distante vide.")
    try:
        with Image.open(io.BytesIO(raw_bytes)) as img:
            img.load()
            img = ImageOps.exif_transpose(img)
            if img.mode in ("RGBA", "LA", "P"):
                bg = Image.new("RGB", img.size, (15, 23, 42))
                alpha_img = img.convert("RGBA")
                bg.paste(alpha_img, mask=alpha_img.split()[-1])
                img = bg
            elif img.mode != "RGB":
                img = img.convert("RGB")

            if img.width > PROXY_MAX_WIDTH:
                ratio = PROXY_MAX_WIDTH / float(img.width)
                new_h = max(1, int(img.height * ratio))
                img = img.resize((PROXY_MAX_WIDTH, new_h), Image.Resampling.LANCZOS)

            # Créer une image neuve copiée pixel-à-pixel garantit zéro segment EXIF/ICC/commentaire
            clean = Image.new("RGB", img.size)
            clean.paste(img)
            out = io.BytesIO()
            clean.save(out, format="JPEG", quality=84, optimize=True)
            return out.getvalue()
    except Exception as exc:
        raise ValueError(f"Format d'image invalide ou non supporté : {exc}") from exc


async def fetch_and_sanitize_proxied_image(url: str) -> Tuple[bytes, str]:
    """
    Télécharge une image distante via `safe_fetch` (Anti-SSRF + proxy sortant optionnel),
    supprime ses métadonnées EXIF, la met en cache disque 48h et renvoie `(jpeg_bytes, 'image/jpeg')`.
    """
    clean_url = (url or "").strip()
    if not clean_url.lower().startswith(("http://", "https://")):
        raise SSRFError("URL d'image invalide (http/https requis).")

    cache_dir = _proxy_cache_dir()
    key = hashlib.sha256(clean_url.encode("utf-8")).hexdigest()[:32]
    cache_file = cache_dir / f"{key}.jpg"

    if cache_file.exists():
        try:
            age = time.time() - cache_file.stat().st_mtime
            if age < PROXY_CACHE_TTL_SEC:
                data = cache_file.read_bytes()
                if len(data) > 100:
                    return data, "image/jpeg"
        except OSError:
            pass

    if is_sovereign_strict_mode():
        raise ValueError("Proxy média externe bloqué : Mode Souverain Strict actif (seul le cache local est servi).")

    settings = get_settings()
    max_bytes = min(PROXY_MAX_IMAGE_BYTES, settings.max_media_bytes)
    res = await safe_fetch(
        clean_url,
        timeout=10.0,
        max_bytes=max_bytes,
        headers={"Accept": "image/avif,image/webp,image/apng,image/jpeg,image/png,*/*;q=0.8"},
        use_curl_fallback=True,
    )
    if res.status_code >= 400:
        raise ValueError(f"Serveur distant a répondu HTTP {res.status_code}")

    ctype = (res.content_type or "").lower()
    if "svg" in ctype or "html" in ctype or "javascript" in ctype:
        raise ValueError(f"Type MIME bloqué par le proxy média OPSEC : {ctype}")

    jpeg_bytes = sanitize_image_bytes_to_jpeg(res.content)

    tmp_file = cache_dir / f"{key}.tmp"
    try:
        tmp_file.write_bytes(jpeg_bytes)
        os.replace(tmp_file, cache_file)
        _prune_proxy_cache_if_needed(cache_dir)
    except OSError as exc:
        logger.debug(f"Échec mise en cache proxy média : {exc}")
        try:
            if tmp_file.exists():
                tmp_file.unlink()
        except OSError:
            pass

    return jpeg_bytes, "image/jpeg"


def get_opsec_status_sync() -> Dict[str, Any]:
    """Synthèse complète de la posture OPSEC & intégrité pour l'onglet Cyber V7."""
    settings = get_settings()
    opsec = get_opsec_settings_sync()
    audit_chain = verify_audit_chain_sync()

    # Imports locaux pour éviter tout cycle au démarrage
    from app.services.ai_engine import get_effective_ai_config
    from app.translator import get_effective_translation_config

    ai_cfg = get_effective_ai_config(mask_secrets=True)
    tr_cfg = get_effective_translation_config()

    certs_dir = Path("certs")
    tls_present = (certs_dir / "server.crt").exists() and (certs_dir / "server.key").exists()

    cache_count = 0
    try:
        cdir = Path(settings.media_dir) / "proxy_cache"
        if cdir.exists():
            cache_count = sum(1 for p in cdir.iterdir() if p.is_file() and p.suffix == ".jpg")
    except OSError:
        pass

    return {
        **opsec,
        "chief_pin_enabled": bool((settings.sdat_chief_pin or "").strip()),
        "effective_ai_provider": ai_cfg.get("provider", "disabled"),
        "ai_blocked_by_sovereign": bool(ai_cfg.get("blocked_by_sovereign_mode", False)),
        "effective_translation_provider": tr_cfg.get("provider", "disabled"),
        "translation_blocked_by_sovereign": bool(tr_cfg.get("blocked_by_sovereign_mode", False)),
        "tls_certs_present": tls_present,
        "proxy_cache_files": cache_count,
        "audit_chain": audit_chain,
    }
