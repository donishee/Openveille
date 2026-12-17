"""
Service unifié de déduplication canonique (OpenVeille V6).
Partagé par l'ensemble des moteurs : Google News, Bing, Yahoo, GDELT, Flux régionaux,
RSS directs, Telegram OSINT et Web Feeds (sites sans RSS).
"""

import hashlib
import re
import unicodedata
from typing import Optional

from app.core.security import normalize_http_url

# Garde lettres Unicode (Latin, Arabe, Amharique/Ge'ez, Cyrillique) et chiffres
_TITLE_CLEAN_RE = re.compile(
    r"[^\w\s\u00C0-\u024F\u0600-\u06FF\u1200-\u137F\u0400-\u04FF]",
    re.UNICODE,
)


def compute_url_hash(url: Optional[str]) -> str:
    """Calcule un hash SHA-256 déterministe sur l'URL canonique nettoyée (sans utm_*, fbclid, fragments)."""
    norm = normalize_http_url(url) or (url or "").strip()
    return hashlib.sha256(norm.encode("utf-8")).hexdigest()


def normalize_title_for_dedup(title: str) -> str:
    """Normalise un titre indépendamment du nom d'éditeur (supprime suffixes '- RFI', '| BBC', ponctuation)."""
    if not title:
        return ""
    # Supprimer le suffixe éditeur classique de Google/Bing News ("Titre - Le Monde", "Titre | Reuters")
    base = re.split(r"\s+[-–—|]\s+(?=[^-–—|]{2,45}$)", title.strip())[0]
    base = unicodedata.normalize("NFKC", base).casefold()
    base = _TITLE_CLEAN_RE.sub(" ", base)
    base = re.sub(r"\s+", " ", base).strip()
    return base


def compute_title_fingerprint(title: str, source_name: str = "") -> str:
    """
    Empreinte sémantique normalisée du titre (indépendante des variantes de libellé source
    comme 'RFI' vs 'RFI.fr' vs 'Presse').
    """
    norm_title = normalize_title_for_dedup(title)
    if not norm_title:
        norm_title = (title or "").strip().casefold()
    # Utiliser jusqu'à 90 caractères normalisés pour éviter les collisions sur préfixes courts
    return hashlib.sha256(norm_title[:90].encode("utf-8")).hexdigest()
