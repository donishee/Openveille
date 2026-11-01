"""
Module de gestion et de sanctuarisation locale des médias (Axe 6 & Correction 1).
Télécharge les images distantes des articles mis en favoris ⭐,
les convertit systématiquement en véritable binaire JPEG 100% compatible Word via Pillow
et les stocke dans /root/veille/data/media/{article_id}.jpg.
"""

import io
import os
import socket
import logging
import ipaddress
import urllib.parse
from datetime import datetime, timezone
from typing import Optional

import httpx
from PIL import Image

from app.database import get_db_connection

logger = logging.getLogger("openveille.media")

MEDIA_DIR = os.environ.get("MEDIA_DIR", "/root/veille/data/media")
MAX_MEDIA_BYTES = 15 * 1024 * 1024  # 15 Mo max par fichier pour éviter l'épuisement mémoire/disque


def is_safe_external_url(url: str) -> bool:
    """
    Protection Anti-SSRF :
    Vérifie que l'URL cible utilise http/https et ne pointe pas vers
    une adresse IP locale, de loopback, de réseau privé (RFC 1918)
    ou de métadonnées de cloud provider (169.254.169.254).
    """
    try:
        parsed = urllib.parse.urlparse(url)
        if parsed.scheme not in ("http", "https"):
            return False
        host = parsed.hostname
        if not host:
            return False
        # Interdire explicitement localhost et alias évidents
        if host.lower() in ("localhost", "127.0.0.1", "::1", "0.0.0.0"):
            return False
        # Résoudre les adresses IP via DNS
        addr_infos = socket.getaddrinfo(host, None)
        for addr in addr_infos:
            ip_str = addr[4][0]
            ip = ipaddress.ip_address(ip_str)
            if ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_reserved or ip.is_multicast:
                return False
        return True
    except Exception as e:
        logger.debug(f"Validation d'URL rejetée pour {url}: {e}")
        return False


def ensure_media_dir():
    """Garantit l'existence du dossier de stockage des médias."""
    os.makedirs(MEDIA_DIR, exist_ok=True)


async def sanctuarize_article_media(article_id: int, image_url: Optional[str] = None) -> Optional[str]:
    """
    Télécharge l'image distante d'une dépêche avec garde-fous SSRF et DoS,
    la convertit en JPEG pur (RVB) via Pillow pour garantir la compatibilité absolue
    avec python-docx (WebP -> JPEG), sauvegarde le fichier dans
    /root/veille/data/media/{article_id}.jpg et met à jour la base de données.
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

    # Validation stricte Anti-SSRF
    if not is_safe_external_url(image_url):
        logger.warning(f"[SEC-SSRF] Téléchargement refusé pour l'URL suspecte/interne : {image_url}")
        return None

    raw_bytes = None
    headers = {
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/130.0.0.0 Safari/537.36",
        "Accept": "image/avif,image/webp,image/apng,image/svg+xml,image/*,*/*;q=0.8"
    }

    def ssrf_redirect_hook(request):
        """Intercepte les redirections éventuelles vers des hôtes internes."""
        if not is_safe_external_url(str(request.url)):
            raise ValueError(f"Redirection vers adresse interne/non sécurisée bloquée : {request.url}")

    # 1. Tentative avec HTTPX et limitation de taille de flux (Anti-DoS)
    try:
        async with httpx.AsyncClient(timeout=15.0, follow_redirects=True, event_hooks={"request": [ssrf_redirect_hook]}) as client:
            async with client.stream("GET", image_url, headers=headers) as resp:
                if resp.status_code == 200:
                    cl = resp.headers.get("content-length")
                    if cl and int(cl) > MAX_MEDIA_BYTES:
                        logger.warning(f"[SEC-DoS] Taille d'image excessive ({cl} octets) refusée pour {image_url}")
                    else:
                        chunks = []
                        total = 0
                        async for chunk in resp.aiter_bytes():
                            total += len(chunk)
                            if total > MAX_MEDIA_BYTES:
                                logger.warning(f"[SEC-DoS] Flux d'image dépassant {MAX_MEDIA_BYTES} octets interrompu pour {image_url}")
                                chunks = []
                                break
                            chunks.append(chunk)
                        if total > 500 and chunks:
                            raw_bytes = b"".join(chunks)
    except Exception as e:
        logger.debug(f"HTTPX échoué sur téléchargement image {image_url}: {e}")

    # 2. Secours avec curl_cffi si échec anti-hotlink ou WAF
    if not raw_bytes:
        try:
            from curl_cffi.requests import AsyncSession
            async with AsyncSession(impersonate="chrome131") as s:
                resp = await s.get(image_url, headers=headers, timeout=15)
                final_url = getattr(resp, "url", image_url)
                if not is_safe_external_url(str(final_url)):
                    logger.warning(f"[SEC-SSRF] curl_cffi redirection non autorisée vers {final_url}")
                elif resp.status_code == 200 and 500 < len(resp.content) <= MAX_MEDIA_BYTES:
                    raw_bytes = resp.content
        except Exception as e:
            logger.debug(f"curl_cffi échoué sur image {image_url}: {e}")

    if not raw_bytes:
        logger.warning(f"Impossible de télécharger l'image distante pour l'article #{article_id} : {image_url}")
        return None

    # 3. Conversion Pillow stricte en véritable JPEG RVB (Correction 1)
    try:
        # Protection contre les bombes de décompression d'images
        Image.MAX_IMAGE_PIXELS = 50_000_000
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
