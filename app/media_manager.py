"""
Module de gestion et de sanctuarisation locale des médias (Axe 6 & Correction 1).
Télécharge les images distantes des articles mis en favoris ⭐,
les convertit systématiquement en véritable binaire JPEG 100% compatible Word via Pillow
et les stocke dans /root/veille/data/media/{article_id}.jpg.
"""

import io
import os
import logging
from datetime import datetime, timezone
from typing import Optional

import httpx
from PIL import Image

from app.database import get_db_connection

logger = logging.getLogger("openveille.media")

MEDIA_DIR = os.environ.get("MEDIA_DIR", "/root/veille/data/media")


def ensure_media_dir():
    """Garantit l'existence du dossier de stockage des médias."""
    os.makedirs(MEDIA_DIR, exist_ok=True)


async def sanctuarize_article_media(article_id: int, image_url: Optional[str] = None) -> Optional[str]:
    """
    Télécharge l'image distante d'une dépêche, la convertit en JPEG pur (RVB)
    via Pillow pour garantir la compatibilité absolue avec python-docx (WebP -> JPEG),
    sauvegarde le fichier dans /root/veille/data/media/{article_id}.jpg
    et met à jour la base de données.
    """
    ensure_media_dir()
    target_filename = f"{article_id}.jpg"
    target_filepath = os.path.join(MEDIA_DIR, target_filename)

    # Si l'image existe déjà localement et est non vide, on renvoie directement son chemin relatif
    if os.path.exists(target_filepath) and os.path.getsize(target_filepath) > 500:
        local_url = f"/media/{target_filename}"
        with get_db_connection() as conn:
            conn.execute("""
                UPDATE articles
                SET local_image_path = ?, is_sanctuarized = 1, sanctuarized_at = COALESCE(sanctuarized_at, datetime('now'))
                WHERE id = ?
            """, (local_url, article_id))
            conn.commit()
        return local_url

    # Si aucune URL n'est fournie, on va la chercher en base
    if not image_url:
        with get_db_connection() as conn:
            row = conn.execute("SELECT image_url FROM articles WHERE id = ?", (article_id,)).fetchone()
            if row and row["image_url"]:
                image_url = row["image_url"]

    if not image_url or not image_url.startswith("http"):
        # Marquer quand même sanctuarisé au niveau texte
        with get_db_connection() as conn:
            conn.execute("""
                UPDATE articles
                SET is_sanctuarized = 1, sanctuarized_at = COALESCE(sanctuarized_at, datetime('now'))
                WHERE id = ?
            """, (article_id,))
            conn.commit()
        return None

    raw_bytes = None
    headers = {
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/130.0.0.0 Safari/537.36",
        "Accept": "image/avif,image/webp,image/apng,image/svg+xml,image/*,*/*;q=0.8"
    }

    # 1. Tentative avec HTTPX
    try:
        async with httpx.AsyncClient(timeout=15.0, follow_redirects=True) as client:
            resp = await client.get(image_url, headers=headers)
            if resp.status_code == 200 and len(resp.content) > 500:
                raw_bytes = resp.content
    except Exception as e:
        logger.debug(f"HTTPX échoué sur téléchargement image {image_url}: {e}")

    # 2. Secours avec curl_cffi si échec anti-hotlink ou WAF
    if not raw_bytes:
        try:
            from curl_cffi.requests import AsyncSession
            async with AsyncSession(impersonate="chrome131") as s:
                resp = await s.get(image_url, headers=headers, timeout=15)
                if resp.status_code == 200 and len(resp.content) > 500:
                    raw_bytes = resp.content
        except Exception as e:
            logger.debug(f"curl_cffi échoué sur image {image_url}: {e}")

    if not raw_bytes:
        logger.warning(f"Impossible de télécharger l'image distante pour l'article #{article_id} : {image_url}")
        return None

    # 3. Conversion Pillow stricte en véritable JPEG RVB (Correction 1)
    try:
        with Image.open(io.BytesIO(raw_bytes)) as img:
            rgb_img = img.convert("RGB")
            # Redimensionner si gigantesque (max 1920x1080 pour économiser l'espace disque)
            if rgb_img.width > 1920 or rgb_img.height > 1080:
                rgb_img.thumbnail((1920, 1080), Image.Resampling.LANCZOS)
            rgb_img.save(target_filepath, "JPEG", quality=85, optimize=True)

        local_url = f"/media/{target_filename}"
        with get_db_connection() as conn:
            conn.execute("""
                UPDATE articles
                SET local_image_path = ?, is_sanctuarized = 1, sanctuarized_at = datetime('now')
                WHERE id = ?
            """, (local_url, article_id))
            conn.commit()

        logger.info(f"Article #{article_id} sanctuarisé avec succès : image JPEG enregistrée ({target_filepath}).")
        return local_url

    except Exception as e:
        logger.error(f"Erreur Pillow lors de la conversion JPEG de l'article #{article_id}: {e}")
        return None
