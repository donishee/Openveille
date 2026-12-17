"""
Moteur de détection d'images recyclées par empreinte perceptuelle dHash 64-bit (T4.1 — OpenVeille V6.4).

- 100 % CPU & déterministe (Pillow, ~2 ms/image, zéro modèle IA)
- Distance de Hamming native Python 3.12 (`(h1 ^ h2).bit_count()`)
- Rétention 180 jours dans `media_fingerprints` (indépendante de la purge 48 h des articles bruts)
- Filtre anti-faux-positifs logos/bannières :
  * marqué générique si >= 4 occurrences sur la MÊME source OU >= 8 occurrences multi-sources en < 48 h
  * ou marquage manuel 1-clic depuis le lecteur
- Alerte recyclage déclenchée uniquement si `distance <= 6` bits ET écart `published_at >= 7 jours`
  (distingue un vrai recyclage d'archive d'une reprise simultanée le même jour par plusieurs médias)
"""

from __future__ import annotations

import asyncio
import hashlib
import io
import json
import logging
import os
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional, Tuple

from PIL import Image

from app.core.config import get_settings
from app.core.security import safe_fetch
from app.database import get_db_connection, utc_now_iso, utc_offset_iso

logger = logging.getLogger("openveille.image_forensics")

HAMMING_MATCH_THRESHOLD = 6
MIN_RECYCLED_DAYS = 7


def compute_dhash_hex(img: Image.Image) -> str:
    """Calcule l'empreinte perceptuelle dHash 64-bit (9x8 niveaux de gris) -> hex 16 caractères."""
    gray = img.convert("L").resize((9, 8), Image.Resampling.LANCZOS)
    pixels = list(gray.getdata())
    bits = 0
    for row in range(8):
        offset = row * 9
        for col in range(8):
            bits = (bits << 1) | (1 if pixels[offset + col] > pixels[offset + col + 1] else 0)
    return f"{bits:016x}"


def compute_fingerprints_from_bytes(raw_bytes: bytes) -> Tuple[str, str]:
    """Retourne `(dhash_hex, sha256)` à partir d'octets d'image valides."""
    sha = hashlib.sha256(raw_bytes).hexdigest()
    with Image.open(io.BytesIO(raw_bytes)) as img:
        if getattr(img, "is_animated", False):
            img.seek(0)
        dhash = compute_dhash_hex(img)
    return dhash, sha


def hamming_distance_hex(h1: str, h2: str) -> int:
    try:
        return (int(h1, 16) ^ int(h2, 16)).bit_count()
    except ValueError:
        return 64


def _parse_iso_dt(raw: Optional[str]) -> Optional[datetime]:
    if not raw:
        return None
    try:
        dt = datetime.fromisoformat(raw.strip().replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt
    except Exception:
        return None


def register_and_check_image_reuse_sync(
    article_id: int,
    *,
    dhash_hex: str,
    sha256: str,
    image_url: str = "",
) -> Dict[str, Any]:
    """
    Enregistre l'empreinte d'image dans `media_fingerprints` (180 j) et vérifie s'il s'agit
    d'une photo recyclée (>= 7 jours d'écart sur `published_at`) ou d'un logo générique.
    """
    cutoff_180d = utc_offset_iso(days=180)
    now_iso = utc_now_iso()

    with get_db_connection() as conn:
        art = conn.execute(
            "SELECT id, title, source_name, url, published_at, image_url FROM articles WHERE id = ?",
            (article_id,),
        ).fetchone()
        if not art:
            return {"found": False, "error": "Article introuvable"}

        art_title = art["title"] or ""
        art_source = art["source_name"] or ""
        art_url = art["url"] or ""
        art_pub_str = art["published_at"] or now_iso
        art_pub_dt = _parse_iso_dt(art_pub_str) or datetime.now(timezone.utc)
        img_url = image_url or art["image_url"] or ""

        existing_rows = conn.execute(
            """
            SELECT id, article_id, article_title, source_name, article_url,
                   published_at, dhash_hex, is_generic_logo, created_at
            FROM media_fingerprints
            WHERE created_at >= ?
            ORDER BY published_at ASC, id ASC
            """,
            (cutoff_180d,),
        ).fetchall()

        close_matches: List[Tuple[int, Dict[str, Any]]] = []
        already_recorded = False
        for r in existing_rows:
            if r["article_id"] == article_id and r["dhash_hex"] == dhash_hex:
                already_recorded = True
                continue
            dist = hamming_distance_hex(dhash_hex, r["dhash_hex"])
            if dist <= HAMMING_MATCH_THRESHOLD:
                close_matches.append((dist, dict(r)))

        # 1. Filtrage anti-logos génériques (même source >= 4 fois OU multi-sources >= 8 fois en < 48 h)
        is_generic = any(bool(m["is_generic_logo"]) for _, m in close_matches)
        if not is_generic and close_matches:
            same_src_count = sum(
                1 for _, m in close_matches if (m["source_name"] or "").strip().casefold() == art_source.strip().casefold()
            ) + 1
            recent_48h_count = 1
            for _, m in close_matches:
                mdt = _parse_iso_dt(m["published_at"])
                if mdt and abs((art_pub_dt - mdt).total_seconds()) <= 48 * 3600:
                    recent_48h_count += 1
            if same_src_count >= 4 or recent_48h_count >= 8:
                is_generic = True
                match_ids = [int(m["id"]) for _, m in close_matches]
                ph = ",".join("?" for _ in match_ids)
                conn.execute(f"UPDATE media_fingerprints SET is_generic_logo = 1 WHERE id IN ({ph})", match_ids)
                # Effacer tout faux positif éventuel sur ces articles
                aff_art_ids = [int(m["article_id"]) for _, m in close_matches if m.get("article_id")]
                if aff_art_ids:
                    aph = ",".join("?" for _ in aff_art_ids)
                    conn.execute(
                        f"UPDATE articles SET image_recycled_flag = 0, image_recycled_match_json = NULL WHERE id IN ({aph})",
                        aff_art_ids,
                    )

        # 2. Enregistrer la nouvelle empreinte (si absente pour cet article)
        if not already_recorded:
            conn.execute(
                """
                INSERT INTO media_fingerprints (
                    article_id, article_title, source_name, article_url, published_at,
                    image_url, sha256, dhash_hex, is_generic_logo, created_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    article_id,
                    art_title,
                    art_source,
                    art_url,
                    art_pub_str,
                    img_url,
                    sha256,
                    dhash_hex,
                    1 if is_generic else 0,
                    now_iso,
                ),
            )

        # 3. Recherche d'une occurrence antérieure >= 7 jours (vrai recyclage photo)
        recycled_match: Optional[Dict[str, Any]] = None
        if not is_generic:
            for dist, m in close_matches:
                if m.get("is_generic_logo"):
                    continue
                mdt = _parse_iso_dt(m["published_at"])
                if not mdt:
                    continue
                days_apart = (art_pub_dt - mdt).total_seconds() / 86400.0
                if days_apart >= MIN_RECYCLED_DAYS:
                    recycled_match = {
                        "fingerprint_id": int(m["id"]),
                        "earliest_article_id": m.get("article_id"),
                        "earliest_title": m["article_title"],
                        "earliest_source": m["source_name"],
                        "earliest_url": m.get("article_url") or "",
                        "earliest_published_at": m["published_at"],
                        "distance": dist,
                        "days_apart": round(days_apart, 1),
                    }
                    break

        if recycled_match:
            conn.execute(
                """
                UPDATE articles
                SET image_recycled_flag = 1, image_recycled_match_json = ?
                WHERE id = ?
                """,
                (json.dumps(recycled_match, ensure_ascii=False), article_id),
            )
        else:
            conn.execute(
                "UPDATE articles SET image_recycled_flag = 0, image_recycled_match_json = NULL WHERE id = ?",
                (article_id,),
            )
        conn.commit()

    return {
        "article_id": article_id,
        "dhash_hex": dhash_hex,
        "sha256": sha256,
        "is_generic_logo": is_generic,
        "recycled": bool(recycled_match),
        "match": recycled_match,
    }


def mark_fingerprint_generic_sync(fingerprint_id: int) -> Dict[str, Any]:
    """Marque une empreinte et ses variantes proches (<= 6 bits) comme logo générique et nettoie les alertes."""
    with get_db_connection() as conn:
        row = conn.execute("SELECT id, dhash_hex FROM media_fingerprints WHERE id = ?", (fingerprint_id,)).fetchone()
        if not row:
            return {"found": False}
        target_hash = row["dhash_hex"]
        all_rows = conn.execute("SELECT id, article_id, dhash_hex FROM media_fingerprints").fetchall()
        fp_ids = []
        art_ids = []
        for r in all_rows:
            if hamming_distance_hex(target_hash, r["dhash_hex"]) <= HAMMING_MATCH_THRESHOLD:
                fp_ids.append(int(r["id"]))
                if r["article_id"]:
                    art_ids.append(int(r["article_id"]))

        if fp_ids:
            ph = ",".join("?" for _ in fp_ids)
            conn.execute(f"UPDATE media_fingerprints SET is_generic_logo = 1 WHERE id IN ({ph})", fp_ids)
        if art_ids:
            aph = ",".join("?" for _ in art_ids)
            conn.execute(
                f"UPDATE articles SET image_recycled_flag = 0, image_recycled_match_json = NULL WHERE id IN ({aph})",
                art_ids,
            )
        # Nettoyer également tout article dont image_recycled_match_json pointe vers ce fingerprint_id
        conn.execute(
            """
            UPDATE articles
            SET image_recycled_flag = 0, image_recycled_match_json = NULL
            WHERE image_recycled_flag = 1
              AND image_recycled_match_json LIKE ?
            """,
            (f'%"fingerprint_id": {fingerprint_id}%',),
        )
        conn.commit()

    return {"found": True, "marked_fingerprints": len(fp_ids), "cleared_articles": len(art_ids)}


async def check_article_image_reuse(article_id: int) -> Dict[str, Any]:
    """Vérifie à la demande si l'image d'un article (locale ou distante via safe_fetch <= 3 Mo) est recyclée."""
    settings = get_settings()
    with get_db_connection() as conn:
        art = conn.execute(
            "SELECT id, image_url, local_image_path FROM articles WHERE id = ?",
            (article_id,),
        ).fetchone()
    if not art:
        return {"ok": False, "error": "Article introuvable."}

    raw_bytes: Optional[bytes] = None
    local_rel = art["local_image_path"] or ""
    if local_rel:
        cand = os.path.join(settings.media_dir, os.path.basename(local_rel))
        if os.path.isfile(cand):
            raw_bytes = await asyncio.to_thread(lambda: open(cand, "rb").read())

    if raw_bytes is None:
        img_url = (art["image_url"] or "").strip()
        if not img_url.startswith(("http://", "https://")):
            return {"ok": False, "error": "Cet article ne possède aucune image analysable."}
        try:
            res = await safe_fetch(img_url, timeout=10.0, max_bytes=3 * 1024 * 1024, use_curl_fallback=True)
            if res.status_code != 200 or len(res.content) < 400:
                return {"ok": False, "error": f"Image distante inaccessible (HTTP {res.status_code})."}
            raw_bytes = res.content
        except Exception as exc:
            return {"ok": False, "error": f"Téléchargement image impossible : {exc}"}

    try:
        dhash, sha = await asyncio.to_thread(compute_fingerprints_from_bytes, raw_bytes)
        result = await asyncio.to_thread(
            register_and_check_image_reuse_sync,
            article_id,
            dhash_hex=dhash,
            sha256=sha,
            image_url=art["image_url"] or "",
        )
        return {"ok": True, **result}
    except Exception as exc:
        return {"ok": False, "error": f"Analyse dHash impossible : {exc}"}


async def fingerprint_recent_media_batch(limit: int = 15) -> int:
    """Job de fond léger (toutes les 30 min) : empreinte les images prioritaires (Telegram, Web Feed, étoilés)."""
    with get_db_connection() as conn:
        rows = conn.execute(
            """
            SELECT a.id FROM articles a
            WHERE (a.image_url IS NOT NULL AND trim(a.image_url) LIKE 'http%')
              AND NOT EXISTS (SELECT 1 FROM media_fingerprints mf WHERE mf.article_id = a.id)
            ORDER BY a.is_bookmarked DESC,
                     CASE WHEN a.engine IN ('telegram', 'web_feed') THEN 0 ELSE 1 END,
                     a.published_at DESC
            LIMIT ?
            """,
            (limit,),
        ).fetchall()

    processed = 0
    for r in rows:
        try:
            res = await check_article_image_reuse(int(r["id"]))
            if res.get("ok"):
                processed += 1
        except Exception as exc:
            logger.debug(f"Empreinte image fond ignorée #{r['id']}: {exc}")
    return processed
