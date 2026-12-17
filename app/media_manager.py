"""
Module de gestion et de sanctuarisation locale des médias (OpenVeille V6).
- Utilise le client asynchrone unifié `safe_fetch()` (Anti-SSRF incluant Tailscale 100.64.0.0/10,
  validation par saut de redirection, streaming plafonné anti-DoS, vérification TLS active).
- Convertit les images dans un thread dédié (`asyncio.to_thread`) via Pillow en JPEG RVB
  (fond blanc pour PNG/WebP transparents, validation du format, écriture atomique).
- Nettoie les fichiers orphelins qui ne correspondent plus à aucun article en base.
"""

import asyncio
import hashlib
import io
import logging
import os
from typing import Optional, Tuple

from PIL import Image

from app.core.config import get_settings
from app.core.security import (
    PayloadTooLargeError,
    SSRFError,
    is_safe_external_url_sync,
    safe_fetch,
)
from app.database import get_db_connection, utc_now_iso

logger = logging.getLogger("openveille.media")

ALLOWED_IMAGE_FORMATS = {"JPEG", "PNG", "WEBP", "GIF", "MPO"}
MAX_IMAGE_PIXELS = 25_000_000  # ~100 Mo RGBA max en mémoire


def is_safe_external_url(url: str) -> bool:
    """Wrapper rétrocompatible utilisant le validateur Anti-SSRF V6 (incluant Tailscale CGNAT)."""
    return is_safe_external_url_sync(url)


def ensure_media_dir() -> str:
    """Garantit l'existence du dossier local de stockage des médias."""
    media_dir = get_settings().media_dir
    os.makedirs(media_dir, exist_ok=True)
    return media_dir


def _convert_and_save_jpeg_atomic(raw_bytes: bytes, target_filepath: str) -> Tuple[str, str]:
    """
    Décode, vérifie, aplatit la transparence sur fond blanc, calcule l'empreinte dHash 64-bit + SHA-256,
    et écrit en JPEG de manière atomique (fonction pure fichier/Pillow sans accès DB).
    """
    from app.services.image_forensics import compute_dhash_hex

    Image.MAX_IMAGE_PIXELS = MAX_IMAGE_PIXELS
    sha256_hex = hashlib.sha256(raw_bytes).hexdigest()
    with Image.open(io.BytesIO(raw_bytes)) as img:
        if (img.format or "").upper() not in ALLOWED_IMAGE_FORMATS:
            raise ValueError(f"Format d'image non autorisé : {img.format}")

        # Pour GIF/WebP animés, ne prendre que la première frame
        if getattr(img, "is_animated", False):
            img.seek(0)

        # Gérer proprement la transparence (RGBA/LA/P) sur fond blanc au lieu de fond noir
        if img.mode in ("RGBA", "LA") or (img.mode == "P" and "transparency" in img.info):
            rgba = img.convert("RGBA")
            background = Image.new("RGB", rgba.size, (255, 255, 255))
            background.paste(rgba, mask=rgba.split()[3])
            rgb_img = background
        else:
            rgb_img = img.convert("RGB")

        dhash_hex = compute_dhash_hex(rgb_img)

        if rgb_img.width > 1920 or rgb_img.height > 1080:
            rgb_img.thumbnail((1920, 1080), Image.Resampling.LANCZOS)

        tmp_path = f"{target_filepath}.tmp.{os.getpid()}"
        try:
            rgb_img.save(tmp_path, "JPEG", quality=85, optimize=True)
            os.replace(tmp_path, target_filepath)
        except Exception:
            if os.path.exists(tmp_path):
                os.remove(tmp_path)
            raise
    return dhash_hex, sha256_hex


async def sanctuarize_article_media(article_id: int, image_url: Optional[str] = None) -> Optional[str]:
    """
    Télécharge l'image distante d'une dépêche via `safe_fetch`, la convertit en JPEG pur
    et la stocke dans `{MEDIA_DIR}/{article_id}.jpg`.
    """
    settings = get_settings()
    media_dir = ensure_media_dir()
    target_filename = f"{article_id}.jpg"
    target_filepath = os.path.join(media_dir, target_filename)

    # Si l'image est déjà présente et valide sur disque
    if os.path.isfile(target_filepath) and os.path.getsize(target_filepath) > 500:
        local_url = f"/media/{target_filename}"
        with get_db_connection() as conn:
            conn.execute(
                """
                UPDATE articles
                SET local_image_path = ?, is_sanctuarized = 1,
                    sanctuarized_at = COALESCE(sanctuarized_at, ?)
                WHERE id = ?
                """,
                (local_url, utc_now_iso(), article_id),
            )
            conn.commit()
        return local_url

    if not image_url:
        with get_db_connection() as conn:
            row = conn.execute("SELECT image_url FROM articles WHERE id = ?", (article_id,)).fetchone()
            if row and row["image_url"]:
                image_url = row["image_url"]

    if not image_url or not image_url.startswith(("http://", "https://")):
        with get_db_connection() as conn:
            conn.execute(
                """
                UPDATE articles
                SET is_sanctuarized = 1, sanctuarized_at = COALESCE(sanctuarized_at, ?)
                WHERE id = ?
                """,
                (utc_now_iso(), article_id),
            )
            conn.commit()
        return None

    headers = {
        "Accept": "image/jpeg,image/png,image/webp,image/gif;q=0.9,*/*;q=0.5",
    }

    try:
        res = await safe_fetch(
            image_url,
            headers=headers,
            timeout=15.0,
            max_bytes=settings.max_media_bytes,
            use_curl_fallback=True,
        )
    except SSRFError as exc:
        logger.warning(f"[SEC-SSRF] Téléchargement média refusé (article #{article_id}): {exc}")
        return None
    except PayloadTooLargeError as exc:
        logger.warning(f"[SEC-DoS] Image trop volumineuse refusée (article #{article_id}): {exc}")
        return None
    except Exception as exc:
        logger.debug(f"Échec téléchargement média article #{article_id} ({image_url}): {exc}")
        return None

    if res.status_code != 200 or len(res.content) <= 500:
        logger.warning(f"Image distante invalide (HTTP {res.status_code}, {len(res.content)} octets) pour #{article_id}")
        return None

    try:
        dhash_hex, sha256_hex = await asyncio.to_thread(_convert_and_save_jpeg_atomic, res.content, target_filepath)
        local_url = f"/media/{target_filename}"
        with get_db_connection() as conn:
            conn.execute(
                """
                UPDATE articles
                SET local_image_path = ?, is_sanctuarized = 1, sanctuarized_at = ?
                WHERE id = ?
                """,
                (local_url, utc_now_iso(), article_id),
            )
            conn.commit()
        # Indexation empreinte perceptuelle & détection image recyclée (T4.1)
        try:
            from app.services.image_forensics import register_and_check_image_reuse_sync

            await asyncio.to_thread(
                register_and_check_image_reuse_sync,
                article_id,
                dhash_hex=dhash_hex,
                sha256=sha256_hex,
                image_url=image_url,
            )
        except Exception as exc_fp:
            logger.debug(f"Indexation dHash ignorée article #{article_id}: {exc_fp}")
        logger.info(f"Article #{article_id} sanctuarisé : {target_filepath}")
        return local_url
    except Exception as exc:
        logger.error(f"Erreur conversion Pillow JPEG pour article #{article_id}: {exc}")
        return None


def cleanup_orphan_media() -> int:
    """Supprime les fichiers `{id}.jpg` sur disque dont l'article n'existe plus en base."""
    media_dir = ensure_media_dir()
    with get_db_connection() as conn:
        valid_ids = {str(r["id"]) for r in conn.execute("SELECT id FROM articles").fetchall()}

    removed = 0
    for fname in os.listdir(media_dir):
        if not fname.endswith(".jpg"):
            continue
        stem = fname[:-4]
        if stem.isdigit() and stem not in valid_ids:
            try:
                os.remove(os.path.join(media_dir, fname))
                removed += 1
            except OSError:
                pass
    if removed:
        logger.info(f"Nettoyage médias orphelins : {removed} fichier(s) supprimé(s).")
    return removed
