"""
OpenVeille V8.2 — Labo Média OSINT Pro (100 % CPU, 0 Clé API, Prêt Docker Windows).

Regroupe les moteurs avancés du poste autonome « Vérif Image / Vidéo » :
1. Empreintes perceptuelles multi-invariantes (dHash + miroir + pHash DCT 64-bit + crop central)
   et mémoire interne anti-recyclage SDAT (`verify_fingerprints`).
2. Auto-Crop anti-bandeaux (TikTok/Facebook/WhatsApp) & Crop ROI interactif par zone normalisée.
3. Score de netteté / entropie visuelle pour sélectionner les meilleurs plans clés vidéo.
4. Suite Forensique Visuelle Pro (style Forensically / InVID) :
   - ELA réglable + score quantitatif d'anomalie localisée
   - Carte de Bruit capteur (Noise / Median Residual)
   - Détecteur de Clones Copy-Move (block-matching shift-vector clustering)
   - Analyse des Tables de Quantisation JPEG (DQT) + spectre haute fréquence FFT 2D
5. Audit Vidéo profond (`ffprobe` JSON + fallback `ffmpeg -i`) + Spectrogramme Audio anti-montage.
6. OCR Multilingue local CPU (`tesseract fra+eng+ara` + `RapidOCR ONNX`) + auto-traduction FR + IOC/dates.
7. Météo Historique officielle heure par heure (Open-Meteo Archive, 0 clé API) + Ombres Solaires NOAA.
"""

from __future__ import annotations

import asyncio
import io
import json
import logging
import math
import re
import shutil
import subprocess
import threading
import urllib.parse
from collections import Counter
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import httpx
from PIL import Image, ImageChops, ImageDraw, ImageFilter, ImageOps

from app.core.config import get_settings
from app.database import get_db_connection, utc_now_iso
from app.services.cti_engine import extract_iocs_from_text
from app.services.forensics_meta import compute_solar_chronolocation
from app.services.image_forensics import compute_dhash_hex, compute_fingerprints_from_bytes, hamming_distance_hex
from app.services.opsec import is_sovereign_strict_mode
from app.services.video_archiver import _detect_ffmpeg

try:
    import numpy as np
except ImportError:  # pragma: no cover
    np = None  # type: ignore[assignment]

logger = logging.getLogger("openveille.media_lab_pro")

# Table standard JPEG Annex-K (qualité 50) pour estimer la qualité d'origine et identifier la plateforme
_STD_JPEG_LUMA_50 = [
    16, 11, 10, 16, 24, 40, 51, 61,
    12, 12, 14, 19, 26, 58, 60, 55,
    14, 13, 16, 24, 40, 57, 69, 56,
    14, 17, 22, 29, 51, 87, 80, 62,
    18, 22, 37, 56, 68, 109, 103, 77,
    24, 35, 55, 64, 81, 104, 113, 92,
    49, 64, 78, 87, 103, 121, 120, 101,
    72, 92, 95, 98, 112, 100, 103, 99,
]

# Gazetteer hors-ligne prioritaire (Corne de l'Afrique, Mer Rouge, Moyen-Orient & grandes capitales)
OFFLINE_WEATHER_CITIES: Dict[str, Tuple[str, float, float, int]] = {
    "djibouti": ("Djibouti-Ville (Djibouti)", 11.5886, 43.1451, 3),
    "djibouti-ville": ("Djibouti-Ville (Djibouti)", 11.5886, 43.1451, 3),
    "balbala": ("Balbala, Djibouti", 11.5597, 43.1114, 3),
    "tadjourah": ("Tadjourah (Djibouti)", 11.7853, 42.8844, 3),
    "obock": ("Obock (Djibouti)", 11.9669, 43.2884, 3),
    "ali sabieh": ("Ali Sabieh (Djibouti)", 11.1558, 42.7125, 3),
    "dikhil": ("Dikhil (Djibouti)", 11.1086, 42.3739, 3),
    "arta": ("Arta (Djibouti)", 11.5222, 42.8419, 3),
    "doraleh": ("Port de Doraleh (Djibouti)", 11.6010, 43.0810, 3),
    "addis-abeba": ("Addis-Abeba (Éthiopie)", 9.0054, 38.7636, 3),
    "addis ababa": ("Addis-Abeba (Éthiopie)", 9.0054, 38.7636, 3),
    "dire dawa": ("Dire Dawa (Éthiopie)", 9.6009, 41.8501, 3),
    "mekele": ("Mekele (Éthiopie)", 13.4967, 39.4753, 3),
    "mogadiscio": ("Mogadiscio (Somalie)", 2.0469, 45.3182, 3),
    "mogadishu": ("Mogadiscio (Somalie)", 2.0469, 45.3182, 3),
    "hargeisa": ("Hargeisa (Somaliland)", 9.5600, 44.0650, 3),
    "berbera": ("Berbera (Somaliland)", 10.4396, 45.0143, 3),
    "bosaso": ("Bosaso (Somalie)", 11.2842, 49.1816, 3),
    "kismayo": ("Kismayo (Somalie)", -0.3582, 42.5454, 3),
    "sanaa": ("Sanaa (Yémen)", 15.3694, 44.1910, 3),
    "aden": ("Aden (Yémen)", 12.7855, 45.0187, 3),
    "hodeida": ("Hodeida (Yémen)", 14.7978, 42.9545, 3),
    "taiz": ("Taïz (Yémen)", 13.5795, 44.0209, 3),
    "mokha": ("Mokha (Yémen)", 13.3167, 43.2500, 3),
    "asmara": ("Asmara (Érythrée)", 15.3229, 38.9251, 3),
    "assab": ("Assab (Érythrée)", 13.0092, 42.7394, 3),
    "massawa": ("Massawa (Érythrée)", 15.6081, 39.4746, 3),
    "khartoum": ("Khartoum (Soudan)", 15.5007, 32.5599, 2),
    "port sudan": ("Port-Soudan (Soudan)", 19.6158, 37.2164, 2),
    "nairobi": ("Nairobi (Kenya)", -1.2921, 36.8219, 3),
    "riyad": ("Riyad (Arabie Saoudite)", 24.7136, 46.6753, 3),
    "djeddah": ("Djeddah (Arabie Saoudite)", 21.4858, 39.1925, 3),
    "dubai": ("Dubaï (EAU)", 25.2048, 55.2708, 4),
    "le caire": ("Le Caire (Égypte)", 30.0444, 31.2357, 2),
    "paris": ("Paris (France)", 48.8566, 2.3522, 1),
}

_WMO_LABELS_FR: Dict[int, str] = {
    0: "Ciel parfaitement dégagé",
    1: "Principalement dégagé",
    2: "Partiellement nuageux",
    3: "Ciel couvert / très nuageux",
    45: "Brouillard",
    48: "Brouillard givrant",
    51: "Bruine légère",
    53: "Bruine modérée",
    55: "Bruine dense",
    61: "Pluie faible",
    63: "Pluie modérée",
    65: "Pluie forte",
    71: "Neige faible",
    73: "Neige modérée",
    75: "Neige forte",
    80: "Averses faibles",
    81: "Averses modérées",
    82: "Averses violentes",
    95: "Orage",
    96: "Orage avec grêle légère",
    99: "Orage violent avec grêle",
}

_RAPIDOCR_LOCK = threading.Lock()
_RAPIDOCR_INSTANCE: Any = None
_RAPIDOCR_FAILED = False

_DCT32_MATRIX: Any = None


def _get_dct32_matrix() -> Any:
    global _DCT32_MATRIX
    if _DCT32_MATRIX is None and np is not None:
        n = 32
        k = np.arange(n, dtype=np.float32)[:, None]
        i = np.arange(n, dtype=np.float32)[None, :]
        mat = np.cos(math.pi * (2.0 * i + 1.0) * k / (2.0 * n))
        mat[0, :] *= math.sqrt(1.0 / n)
        mat[1:, :] *= math.sqrt(2.0 / n)
        _DCT32_MATRIX = mat
    return _DCT32_MATRIX


def compute_phash64_from_pil(img: Image.Image) -> str:
    """
    Calcule un pHash 64-bit strictement AC par DCT 2D (32x32 -> 64 coefficients basses fréquences hors DC).
    Résistant aux filtres, recompressions WhatsApp et variations de luminosité.
    """
    gray = img.convert("L").resize((32, 32), Image.Resampling.LANCZOS)
    if np is None:
        return compute_dhash_hex(gray)

    arr = np.asarray(gray, dtype=np.float32)
    c = _get_dct32_matrix()
    dct = c @ arr @ c.T
    # Exclure la composante DC [0,0] et compléter avec le 64e coefficient AC [0,8] -> 64 bits effectifs équilibrés
    low_ac = np.concatenate([dct[:8, :8].flatten()[1:], np.array([dct[0, 8]], dtype=np.float32)])
    med = float(np.median(low_ac))
    bits = 0
    for val in low_ac:
        bits = (bits << 1) | (1 if float(val) > med else 0)
    return f"{bits:016x}"


def compute_multi_hashes_sync(raw_bytes: bytes) -> Dict[str, str]:
    """
    Calcule 5 empreintes perceptuelles multi-invariantes directement depuis l'image transposée EXIF
    (sans recompression JPEG intermédiaire) :
    - dhash_hex (normal)
    - dhash_mirror_hex (miroir horizontal)
    - phash_hex (DCT 2D 64 bits AC — tolérant recompression/filtres)
    - phash_mirror_hex (DCT 2D miroir)
    - center_dhash_hex (crop central 65 % — attrape recadrages, masques circulaires & bandeaux sociaux)
    """
    with Image.open(io.BytesIO(raw_bytes)) as im:
        if getattr(im, "is_animated", False):
            im.seek(0)
        rgb = ImageOps.exif_transpose(im).convert("RGB")
        mirrored = ImageOps.mirror(rgb)

        dhash_norm = compute_dhash_hex(rgb)
        dhash_mir = compute_dhash_hex(mirrored)
        phash_norm = compute_phash64_from_pil(rgb)
        phash_mir = compute_phash64_from_pil(mirrored)

        w, h = rgb.size
        mx = int(w * 0.175)
        my = int(h * 0.175)
        center = rgb.crop((mx, my, max(mx + 16, w - mx), max(my + 16, h - my)))
        center_dhash = compute_dhash_hex(center)

    return {
        "dhash_hex": dhash_norm,
        "dhash_mirror_hex": dhash_mir,
        "phash_hex": phash_norm,
        "phash_mirror_hex": phash_mir,
        "center_dhash_hex": center_dhash,
    }


def compute_visual_sharpness_score(raw_bytes: bytes) -> float:
    """
    Calcule un score de richesse visuelle & netteté (0..100) combinant entropie de Shannon
    et énergie des contours Laplaciens. Permet de sélectionner automatiquement les meilleurs plans vidéo.
    """
    with Image.open(io.BytesIO(raw_bytes)) as im:
        gray = ImageOps.exif_transpose(im).convert("L")
        gray.thumbnail((320, 320), Image.Resampling.BILINEAR)
        hist = gray.histogram()
        total = max(1, sum(hist))
        entropy = 0.0
        for cnt in hist:
            if cnt > 0:
                p = cnt / total
                entropy -= p * math.log2(p)
        # Entropy max = 8.0 bits
        ent_score = min(1.0, entropy / 7.5) * 55.0

        if np is not None:
            arr = np.asarray(gray, dtype=np.float32)
            if arr.shape[0] > 4 and arr.shape[1] > 4:
                lap = (
                    -4.0 * arr[1:-1, 1:-1]
                    + arr[:-2, 1:-1]
                    + arr[2:, 1:-1]
                    + arr[1:-1, :-2]
                    + arr[1:-1, 2:]
                )
                edge_std = float(np.std(lap))
                sharp_score = min(1.0, edge_std / 35.0) * 45.0
            else:
                sharp_score = 0.0
        else:
            edges = gray.filter(ImageFilter.FIND_EDGES)
            mean_e = sum(i * c for i, c in enumerate(edges.histogram())) / total
            sharp_score = min(1.0, mean_e / 30.0) * 45.0

    return round(min(100.0, ent_score + sharp_score), 1)


def check_verify_memory_sync(
    hashes: Dict[str, str],
    exclude_verify_id: Optional[int] = None,
) -> Optional[Dict[str, Any]]:
    """
    Compare les 5 empreintes multi-invariantes contre toutes les vérifications SDAT précédentes
    (`verify_fingerprints` : images ET tous les plans clés vidéo déjà analysés).
    """
    with get_db_connection() as conn:
        if exclude_verify_id is not None:
            rows = conn.execute(
                """
                SELECT verify_id, verify_code, frame_index, title, platform, verdict_level,
                       earliest_date_found, dhash_hex, dhash_mirror_hex, phash_hex,
                       phash_mirror_hex, center_dhash_hex, created_at
                FROM verify_fingerprints
                WHERE verify_id != ?
                ORDER BY created_at ASC
                LIMIT 5000
                """,
                (exclude_verify_id,),
            ).fetchall()
        else:
            rows = conn.execute(
                """
                SELECT verify_id, verify_code, frame_index, title, platform, verdict_level,
                       earliest_date_found, dhash_hex, dhash_mirror_hex, phash_hex,
                       phash_mirror_hex, center_dhash_hex, created_at
                FROM verify_fingerprints
                ORDER BY created_at ASC
                LIMIT 5000
                """
            ).fetchall()

    dh = hashes.get("dhash_hex", "")
    dhm = hashes.get("dhash_mirror_hex", "")
    ph = hashes.get("phash_hex", "")
    phm = hashes.get("phash_mirror_hex", "")
    cdh = hashes.get("center_dhash_hex", "")

    best: Optional[Dict[str, Any]] = None
    best_score = 999

    for r in rows:
        checks = []
        if len(dh) == 16 and len(r["dhash_hex"] or "") == 16:
            d0 = hamming_distance_hex(dh, r["dhash_hex"])
            if d0 <= 6:
                checks.append((d0, "Exact (dHash)", False))
            dm = hamming_distance_hex(dhm, r["dhash_hex"])
            if dm <= 6:
                checks.append((dm, "Retourné en miroir (dHash)", True))
        if len(ph) == 16 and len(r["phash_hex"] or "") == 16:
            p0 = hamming_distance_hex(ph, r["phash_hex"])
            if p0 <= 8:
                checks.append((p0, "Recompressé / Filtré (pHash DCT)", False))
            pm = hamming_distance_hex(phm, r["phash_hex"])
            if pm <= 8:
                checks.append((pm, "Retourné en miroir (pHash DCT)", True))
        if len(cdh) == 16:
            if len(r["dhash_hex"] or "") == 16:
                dc1 = hamming_distance_hex(cdh, r["dhash_hex"])
                if dc1 <= 6:
                    checks.append((dc1 + 1, "Recadré / Zoomé (Crop central)", False))
            if len(r["center_dhash_hex"] or "") == 16:
                dc2 = hamming_distance_hex(cdh, r["center_dhash_hex"])
                if dc2 <= 5:
                    checks.append((dc2 + 1, "Recadré / Bandeaux ajoutés (Crop central)", False))

        if checks:
            checks.sort(key=lambda x: x[0])
            dist, kind, is_mir = checks[0]
            if dist < best_score:
                best_score = dist
                best = {
                    "verify_id": int(r["verify_id"]),
                    "verify_code": r["verify_code"],
                    "frame_index": int(r["frame_index"]),
                    "title": r["title"] or "",
                    "platform": r["platform"] or "",
                    "verdict_level": r["verdict_level"] or "",
                    "earliest_date_found": r["earliest_date_found"] or "",
                    "created_at": r["created_at"] or "",
                    "distance": dist,
                    "match_kind": kind,
                    "mirrored": is_mir,
                }

    return best


def index_verify_fingerprints_sync(
    *,
    verify_id: int,
    verify_code: str,
    title: str,
    platform: str,
    verdict_level: str,
    earliest_date_found: str,
    sha256: str,
    frames_hashes: List[Tuple[int, Dict[str, str]]],
) -> int:
    """Enregistre toutes les empreintes multi-invariantes (image ou plans clés vidéo) en mémoire SDAT."""
    if not frames_hashes:
        return 0
    now = utc_now_iso()
    with get_db_connection() as conn:
        for f_idx, hmap in frames_hashes:
            conn.execute(
                """
                INSERT INTO verify_fingerprints (
                    verify_id, verify_code, frame_index, title, platform, verdict_level,
                    earliest_date_found, sha256, dhash_hex, dhash_mirror_hex,
                    phash_hex, phash_mirror_hex, center_dhash_hex, created_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    verify_id,
                    verify_code,
                    int(f_idx),
                    title[:200],
                    platform[:60],
                    verdict_level[:32],
                    earliest_date_found[:20],
                    sha256[:80],
                    hmap["dhash_hex"],
                    hmap["dhash_mirror_hex"],
                    hmap["phash_hex"],
                    hmap["phash_mirror_hex"],
                    hmap["center_dhash_hex"],
                    now,
                ),
            )
        conn.commit()
    return len(frames_hashes)


# ---------------------------------------------------------------------------
# MODULE 1 : AUTO-CROP ANTI-BANDEAUX & CROP ROI INTERACTIF
# ---------------------------------------------------------------------------

def auto_crop_letterbox_bytes(raw_bytes: bytes) -> Tuple[bytes, Dict[str, Any], bool]:
    """
    Détecte et rogne automatiquement les bandes noires ou blanches (letterbox / pillarbox
    TikTok, Facebook, captures WhatsApp) tout en garantissant de conserver >= 45 % de la surface.
    """
    with Image.open(io.BytesIO(raw_bytes)) as im:
        rgb = ImageOps.exif_transpose(im).convert("RGB")
        w, h = rgb.size
        if w < 100 or h < 100 or np is None:
            return raw_bytes, {"trimmed": False, "orig_size": [w, h]}, False

        arr = np.asarray(rgb, dtype=np.float32)
        gray = arr.mean(axis=2)

        def _is_bar(line_vals: Any) -> bool:
            std = float(np.std(line_vals))
            mean = float(np.mean(line_vals))
            return std < 11.0 and (mean < 24.0 or mean > 236.0)

        top = 0
        while top < int(h * 0.32) and _is_bar(gray[top, :]):
            top += 1
        bottom = h - 1
        while bottom > int(h * 0.68) and _is_bar(gray[bottom, :]):
            bottom -= 1
        left = 0
        while left < int(w * 0.32) and _is_bar(gray[:, left]):
            left += 1
        right = w - 1
        while right > int(w * 0.68) and _is_bar(gray[:, right]):
            right -= 1

        nw = right - left + 1
        nh = bottom - top + 1
        trimmed_w_pct = 1.0 - (nw / float(w))
        trimmed_h_pct = 1.0 - (nh / float(h))
        area_kept = (nw * nh) / float(w * h)

        if (trimmed_w_pct >= 0.04 or trimmed_h_pct >= 0.04) and area_kept >= 0.45 and nw >= 64 and nh >= 64:
            cropped = rgb.crop((left, top, right + 1, bottom + 1))
            buf = io.BytesIO()
            cropped.save(buf, format="JPEG", quality=90, optimize=True)
            return (
                buf.getvalue(),
                {
                    "trimmed": True,
                    "orig_size": [w, h],
                    "cropped_size": [nw, nh],
                    "box_px": [left, top, right + 1, bottom + 1],
                },
                True,
            )

    return raw_bytes, {"trimmed": False, "orig_size": [w, h]}, False


def crop_normalized_roi_bytes(
    image_path: Path,
    x: float,
    y: float,
    w: float,
    h: float,
) -> Tuple[bytes, Dict[str, Any]]:
    """Découpe une zone d'intérêt (ROI) définie en coordonnées normalisées [0..1]."""
    x0 = max(0.0, min(0.95, float(x)))
    y0 = max(0.0, min(0.95, float(y)))
    rw = max(0.03, min(1.0 - x0, float(w)))
    rh = max(0.03, min(1.0 - y0, float(h)))

    with Image.open(image_path) as im:
        rgb = ImageOps.exif_transpose(im).convert("RGB")
        iw, ih = rgb.size
        px0 = int(round(x0 * iw))
        py0 = int(round(y0 * ih))
        px1 = max(px0 + 24, min(iw, int(round((x0 + rw) * iw))))
        py1 = max(py0 + 24, min(ih, int(round((y0 + rh) * ih))))
        cropped = rgb.crop((px0, py0, px1, py1))
        buf = io.BytesIO()
        cropped.save(buf, format="JPEG", quality=92, optimize=True)
        return buf.getvalue(), {
            "norm": {"x": round(x0, 4), "y": round(y0, 4), "w": round(rw, 4), "h": round(rh, 4)},
            "px": [px0, py0, px1, py1],
            "width": px1 - px0,
            "height": py1 - py0,
        }


# ---------------------------------------------------------------------------
# MODULE 2 : LABO FORENSIQUE VISUEL PRO (ELA SCORE, NOISE, CLONES, DQT, FFT)
# ---------------------------------------------------------------------------

def generate_ela_with_score_sync(
    raw_bytes: bytes,
    quality: int = 90,
    scale: int = 18,
) -> Tuple[bytes, Dict[str, Any]]:
    """
    Génère une carte ELA réglable ET calcule un score quantitatif d'anomalie ELA (0..100)
    basé sur le contraste entre les blocs 16x16 les plus lumineux et la médiane globale.
    """
    q = max(55, min(98, int(quality)))
    sc = max(4, min(45, int(scale)))
    with Image.open(io.BytesIO(raw_bytes)) as img:
        rgb = ImageOps.exif_transpose(img).convert("RGB")
        if rgb.width > 1200:
            ratio = 1200.0 / float(rgb.width)
            rgb = rgb.resize((1200, max(1, int(rgb.height * ratio))), Image.Resampling.LANCZOS)

        resaved_buf = io.BytesIO()
        rgb.save(resaved_buf, format="JPEG", quality=q)
        resaved_buf.seek(0)
        with Image.open(resaved_buf) as resaved:
            diff = ImageChops.difference(rgb, resaved.convert("RGB"))
            ela = diff.point(lambda v: min(255, int(v * sc)))
            out = io.BytesIO()
            ela.save(out, format="PNG", optimize=True)
            ela_png = out.getvalue()

            score = 0
            ratio_max_med = 1.0
            verdict = "Homogène (aucune rupture ELA majeure)"
            if np is not None:
                d_arr = np.asarray(diff, dtype=np.float32).mean(axis=2)
                bh, bw = d_arr.shape[0] // 16, d_arr.shape[1] // 16
                if bh >= 4 and bw >= 4:
                    blocks = d_arr[: bh * 16, : bw * 16].reshape(bh, 16, bw, 16).mean(axis=(1, 3))
                    med = float(np.median(blocks))
                    p98 = float(np.percentile(blocks, 98))
                    ratio_max_med = round(p98 / max(0.35, med), 2)
                    # Un ratio > 3.2 sur une photo compressée révèle souvent une incrustation locale
                    if p98 > 4.0 and ratio_max_med > 2.2:
                        score = int(min(100, max(0, (ratio_max_med - 1.8) * 26.0)))
                    if score >= 65:
                        verdict = f"Anomalie ELA élevée ({score}/100, ratio p98/médiane = {ratio_max_med}×) : zone probable ajoutée ou modifiée."
                    elif score >= 35:
                        verdict = f"Contraste ELA modéré ({score}/100, ratio {ratio_max_med}×) : vérifier les zones brillantes."

    return ela_png, {
        "quality": q,
        "scale": sc,
        "anomaly_score": score,
        "p98_median_ratio": ratio_max_med,
        "verdict": verdict,
    }


def generate_noise_residual_png_sync(raw_bytes: bytes, gain: int = 14) -> bytes:
    """
    Génère une carte de bruit capteur (Noise Residual = |Image - Filtre Médian 3x3| × gain).
    Révèle les incrustations issues d'un autre appareil photo et les zones trop lisses générées par IA.
    """
    with Image.open(io.BytesIO(raw_bytes)) as img:
        rgb = ImageOps.exif_transpose(img).convert("RGB")
        if rgb.width > 1100:
            ratio = 1100.0 / float(rgb.width)
            rgb = rgb.resize((1100, max(1, int(rgb.height * ratio))), Image.Resampling.LANCZOS)
        med = rgb.filter(ImageFilter.MedianFilter(size=3))
        diff = ImageChops.difference(rgb, med)
        boosted = diff.point(lambda v: min(255, int(v * gain)))
        out = io.BytesIO()
        boosted.save(out, format="PNG", optimize=True)
        return out.getvalue()


def detect_copy_move_clones_sync(raw_bytes: bytes) -> Tuple[Optional[bytes], Dict[str, Any]]:
    """
    Détecteur rapide CPU de clonage interne (Copy-Move Forgery Detection) :
    compare les blocs texturés 16x16 par vecteurs de caractéristiques triés lexicographiquement
    et regroupe les déplacements cohérents (dx, dy) pour repérer le tampon de duplication.
    """
    if np is None:
        return None, {"checked": False, "suspicious": False, "clusters_count": 0, "matched_pairs": 0, "summary": "NumPy requis."}

    with Image.open(io.BytesIO(raw_bytes)) as img:
        rgb_orig = ImageOps.exif_transpose(img).convert("RGB")
        orig_w, orig_h = rgb_orig.size
        work = rgb_orig.copy()
        work.thumbnail((240, 240), Image.Resampling.BILINEAR)
        ww, wh = work.size
        if ww < 64 or wh < 64:
            return None, {"checked": True, "suspicious": False, "clusters_count": 0, "matched_pairs": 0, "summary": "Image trop petite pour analyse de clones."}

        # Léger lissage anti-bruit de phase sous-pixel (standard Copy-Move forensique)
        gray = np.asarray(work.convert("L").filter(ImageFilter.GaussianBlur(radius=0.8)), dtype=np.float32)
        bsize = 16
        stride = 3
        feats: List[List[float]] = []
        coords: List[Tuple[int, int]] = []

        for y in range(0, wh - bsize + 1, stride):
            for x in range(0, ww - bsize + 1, stride):
                blk = gray[y : y + bsize, x : x + bsize]
                std = float(np.std(blk))
                # Ignorer les zones plates ou purement 1D (évite les faux positifs ciel/murs/rayures)
                if std < 18.0:
                    continue
                gx = float(np.mean(np.abs(np.diff(blk, axis=1))))
                gy = float(np.mean(np.abs(np.diff(blk, axis=0))))
                if gx < 4.0 or gy < 4.0:
                    continue
                q1 = blk[:8, :8]
                q2 = blk[:8, 8:]
                q3 = blk[8:, :8]
                q4 = blk[8:, 8:]
                feats.append([
                    float(np.mean(q1)),
                    float(np.mean(q2)),
                    float(np.mean(q3)),
                    float(np.mean(q4)),
                    float(np.std(q1)),
                    float(np.std(q2)),
                    gx * 2.0,
                    gy * 2.0,
                ])
                coords.append((x, y))

        n_blocks = len(feats)
        if n_blocks < 10:
            return None, {"checked": True, "suspicious": False, "clusters_count": 0, "matched_pairs": 0, "summary": "Peu de textures distinctes détectées."}

        f_arr = np.asarray(feats, dtype=np.float32)
        c_arr = np.asarray(coords, dtype=np.int32)
        # Limiter à 1 100 blocs les plus riches si image très grande pour rester < 100 ms sur CPU
        if n_blocks > 1100:
            richness = f_arr[:, 4] + f_arr[:, 5] + f_arr[:, 6] + f_arr[:, 7]
            top_idx = np.argsort(richness)[-1100:]
            f_arr = f_arr[top_idx]
            c_arr = c_arr[top_idx]
            n_blocks = len(f_arr)

        # Matrice exacte des distances euclidiennes sur vecteurs de caractéristiques (BLAS ~2 ms, zéro effet de bord lexsort)
        sq = np.sum(f_arr * f_arr, axis=1, keepdims=True)
        dist2 = np.maximum(0.0, sq + sq.T - 2.0 * (f_arr @ f_arr.T))
        dx_m = c_arr[:, 0:1] - c_arr[:, 0:1].T
        dy_m = c_arr[:, 1:2] - c_arr[:, 1:2].T
        spat2 = dx_m * dx_m + dy_m * dy_m

        tri_mask = np.triu(np.ones((n_blocks, n_blocks), dtype=bool), k=1)
        cand_mask = tri_mask & (dist2 <= 14.0 * 14.0) & (spat2 >= 22 * 22)
        cand_i, cand_j = np.nonzero(cand_mask)

        shift_buckets: Dict[Tuple[int, int], List[Tuple[Tuple[int, int], Tuple[int, int]]]] = {}
        for idx_p in range(min(len(cand_i), 12000)):
            i = int(cand_i[idx_p])
            j = int(cand_j[idx_p])
            xi, yi = int(c_arr[i, 0]), int(c_arr[i, 1])
            xj, yj = int(c_arr[j, 0]), int(c_arr[j, 1])
            b1 = gray[yi : yi + bsize, xi : xi + bsize]
            b2 = gray[yj : yj + bsize, xj : xj + bsize]
            b1c = b1 - float(np.mean(b1))
            b2c = b2 - float(np.mean(b2))
            denom = float(np.linalg.norm(b1c) * np.linalg.norm(b2c)) + 1e-6
            corr = float(np.sum(b1c * b2c)) / denom
            mad = float(np.mean(np.abs(b1 - b2)))
            if corr >= 0.88 and mad <= 16.0:
                dx = xj - xi
                dy = yj - yi
                cdx, cdy = (dx, dy) if (dx > 0 or (dx == 0 and dy >= 0)) else (-dx, -dy)
                key = (int(round(cdx / 4.0)), int(round(cdy / 4.0)))
                shift_buckets.setdefault(key, []).append(((xi, yi), (xj, yj)))

        strong_clusters = [pairs for pairs in shift_buckets.values() if len(pairs) >= 4]
        strong_clusters.sort(key=len, reverse=True)
        total_pairs = sum(len(cl) for cl in strong_clusters[:4])
        suspicious = len(strong_clusters) > 0

        # Dessiner la carte visuelle des clones si détectés
        clones_png: Optional[bytes] = None
        if suspicious:
            vis = rgb_orig.copy()
            if vis.width > 960:
                r = 960.0 / float(vis.width)
                vis = vis.resize((960, max(1, int(vis.height * r))), Image.Resampling.LANCZOS)
            sx = vis.width / float(ww)
            sy = vis.height / float(wh)
            draw = ImageDraw.Draw(vis)
            palette = [("#ef4444", "#38bdf8"), ("#f59e0b", "#a855f7"), ("#ec4899", "#22c55e")]
            for c_idx, pairs in enumerate(strong_clusters[:3]):
                col_a, col_b = palette[c_idx % len(palette)]
                for (x1, y1), (x2, y2) in pairs[:25]:
                    r1 = [int(x1 * sx), int(y1 * sy), int((x1 + bsize) * sx), int((y1 + bsize) * sy)]
                    r2 = [int(x2 * sx), int(y2 * sy), int((x2 + bsize) * sx), int((y2 + bsize) * sy)]
                    draw.rectangle(r1, outline=col_a, width=2)
                    draw.rectangle(r2, outline=col_b, width=2)
                    draw.line([(r1[0] + 6, r1[1] + 6), (r2[0] + 6, r2[1] + 6)], fill="#facc15", width=1)
            out = io.BytesIO()
            vis.save(out, format="PNG", optimize=True)
            clones_png = out.getvalue()

        summary = (
            f"ALERTE CLONAGE : {len(strong_clusters)} groupe(s) de zones dupliquées ({total_pairs} paires cohérentes) — possible retouche par tampon (Copy-Move)."
            if suspicious
            else "Aucun clonage cohérent (Copy-Move) détecté."
        )
        return clones_png, {
            "checked": True,
            "suspicious": suspicious,
            "clusters_count": len(strong_clusters),
            "matched_pairs": total_pairs,
            "summary": summary,
        }


def analyze_jpeg_dqt_and_fft_sync(raw_bytes: bytes) -> Dict[str, Any]:
    """
    Inspecte les tables de quantisation JPEG (DQT luminance + chrominance) pour identifier
    la signature de compression + analyse spectrale FFT 2D à résolution native (fenêtre de Hann 2D,
    sans sous-échantillonnage bilinéaire destructeur) + pics périodiques GAN/VAE + pente radiale.
    """
    result: Dict[str, Any] = {
        "is_jpeg": False,
        "estimated_quality": None,
        "platform_signature": "Non applicable (format non-JPEG)",
        "luma_table_head": [],
        "chroma_table_head": [],
        "fft_hf_ratio": None,
        "fft_radial_slope": None,
        "fft_periodic_peak_z": None,
        "fft_anisotropy": None,
        "srm_noise_std": None,
        "srm_rgb_corr": None,
        "fft_note": "",
    }
    with Image.open(io.BytesIO(raw_bytes)) as img:
        fmt = (img.format or "").upper()
        if fmt == "JPEG":
            result["is_jpeg"] = True
            q_tables = getattr(img, "quantization", None) or {}
            t0 = list(q_tables.get(0) or [])
            t1 = list(q_tables.get(1) or [])
            if len(t1) == 64:
                result["chroma_table_head"] = t1[:16]
            if len(t0) == 64:
                result["luma_table_head"] = t0[:16]
                ratios = [t0[i] / float(_STD_JPEG_LUMA_50[i]) for i in range(64) if _STD_JPEG_LUMA_50[i] > 0]
                mean_ratio = sum(ratios) / max(1, len(ratios))
                # Formule inverse IJG LibJPEG
                if mean_ratio <= 1.0:
                    est_q = int(round(100.0 - mean_ratio * 50.0))
                else:
                    est_q = int(round(50.0 / max(0.01, mean_ratio)))
                est_q = max(1, min(100, est_q))
                result["estimated_quality"] = est_q

                # Signatures empiriques connues
                if t0[:4] == [6, 4, 4, 6] or est_q in (79, 80, 81):
                    sig = "Compression standard réseau social / WhatsApp (~Q80)"
                elif est_q in (70, 71, 72, 73, 74, 75, 76):
                    sig = "Recompression Web / Facebook / Telegram (~Q75)"
                elif est_q in (84, 85, 86):
                    sig = "Compression Twitter-X / Instagram / LibJPEG standard (~Q85)"
                elif est_q >= 94:
                    sig = "Très haute qualité (appareil photo natif, Photoshop ou export IA brut)"
                elif est_q <= 62:
                    sig = "Forte recompression (multiples transferts WhatsApp/messagerie)"
                else:
                    sig = f"Compression JPEG standard (qualité estimée ~{est_q}%)"
                result["platform_signature"] = sig

        if np is not None:
            rgb = ImageOps.exif_transpose(img).convert("RGB")
            w, h = rgb.size
            # Crop central natif <= 512x512 SANS redimensionnement bilinéaire (préserve les hautes fréquences GAN/Diffusion)
            crop_w, crop_h = min(w, 512), min(h, 512)
            x0, y0 = (w - crop_w) // 2, (h - crop_h) // 2
            native_rgb = rgb.crop((x0, y0, x0 + crop_w, y0 + crop_h))
            gray_arr = np.asarray(native_rgb.convert("L"), dtype=np.float32)

            if gray_arr.shape[0] >= 32 and gray_arr.shape[1] >= 32:
                hh, ww = gray_arr.shape
                # Fenêtre de Hann 2D (apodisation supprimant les fuites spectrales en croix sur les bords)
                win = np.outer(np.hanning(hh).astype(np.float32), np.hanning(ww).astype(np.float32))
                centered = (gray_arr - float(np.mean(gray_arr))) * win
                mag = np.fft.fftshift(np.abs(np.fft.fft2(centered)))
                log_mag = np.log1p(mag)

                cy, cx = hh // 2, ww // 2
                yy, xx = np.ogrid[:hh, :ww]
                dy, dx = yy - cy, xx - cx
                rr = np.sqrt(dy * dy + dx * dx)
                max_r = max(8, min(cy, cx))

                total_e = float(np.sum(mag)) + 1e-6
                hf_e = float(np.sum(mag[rr >= max_r * 0.55]))
                hf_ratio = round((hf_e / total_e) * 100.0, 2)
                result["fft_hf_ratio"] = hf_ratio

                # Profil radial 1D + détection de pics discrets périodiques (artefacts damier GAN / VAE)
                r_int = rr.astype(np.int32)
                n_bins = max_r
                radial_means = np.zeros(n_bins, dtype=np.float64)
                for b in range(2, n_bins):
                    mask_b = r_int == b
                    if np.any(mask_b):
                        radial_means[b] = float(np.mean(log_mag[mask_b]))

                valid_r = np.arange(max(3, int(n_bins * 0.12)), int(n_bins * 0.92))
                if len(valid_r) >= 8:
                    vals = radial_means[valid_r]
                    # Pente log-log (spectre naturel ~ 1/f^alpha)
                    lx = np.log(valid_r.astype(np.float64))
                    slope = float(np.polyfit(lx, vals, 1)[0])
                    result["fft_radial_slope"] = round(slope, 3)

                    # Pics périodiques dans la bande haute (r >= 0.35 * max_r)
                    hi_start = max(2, int(len(vals) * 0.35))
                    hi_vals = vals[hi_start:]
                    if len(hi_vals) >= 6:
                        # Résidu par rapport à une tendance quadratique lisse
                        xi = np.arange(len(hi_vals), dtype=np.float64)
                        trend = np.polyval(np.polyfit(xi, hi_vals, 2), xi)
                        resid = hi_vals - trend
                        mad = float(np.median(np.abs(resid - np.median(resid)))) * 1.4826 + 1e-5
                        peak_z = float(np.max(resid) / mad)
                        result["fft_periodic_peak_z"] = round(peak_z, 2)

                # Anisotropie azimutale (axe 0/90° vs diagonales 45/135° en bande médiane-haute)
                ang = np.abs(np.arctan2(dy, dx))
                band = (rr >= max_r * 0.30) & (rr <= max_r * 0.85)
                axial = band & ((ang < 0.22) | (np.abs(ang - math.pi / 2.0) < 0.22) | (ang > math.pi - 0.22))
                diag = band & ((np.abs(ang - math.pi / 4.0) < 0.22) | (np.abs(ang - 3.0 * math.pi / 4.0) < 0.22))
                if np.any(axial) and np.any(diag):
                    e_ax = float(np.mean(log_mag[axial]))
                    e_dg = float(np.mean(log_mag[diag])) + 1e-6
                    result["fft_anisotropy"] = round(e_ax / e_dg, 3)

                # Résidu de bruit haute fréquence SRM 3x3 (filtre passe-haut laplacien sur R/G/B)
                rgb_arr = np.asarray(native_rgb, dtype=np.float32)
                if rgb_arr.shape[0] >= 16 and rgb_arr.shape[1] >= 16:
                    # Noyau SRM simplifié [-1, 2, -1; 2, -4, 2; -1, 2, -1] / 4
                    res_ch = []
                    for ch in range(3):
                        c = rgb_arr[:, :, ch]
                        hp = (
                            -c[:-2, :-2] + 2.0 * c[:-2, 1:-1] - c[:-2, 2:]
                            + 2.0 * c[1:-1, :-2] - 4.0 * c[1:-1, 1:-1] + 2.0 * c[1:-1, 2:]
                            - c[2:, :-2] + 2.0 * c[2:, 1:-1] - c[2:, 2:]
                        ) * 0.25
                        res_ch.append(hp)
                    srm_std = float(np.mean([np.std(ch) for ch in res_ch]))
                    result["srm_noise_std"] = round(srm_std, 3)
                    # Corrélation inter-canaux R-G sur le bruit résiduel (capteur Bayer réel ≠ diffusion synthétique uniforme)
                    r_f = res_ch[0].ravel()
                    g_f = res_ch[1].ravel()
                    denom_rg = float(np.linalg.norm(r_f) * np.linalg.norm(g_f)) + 1e-6
                    result["srm_rgb_corr"] = round(float(np.dot(r_f, g_f) / denom_rg), 3)

                peak_z_val = result["fft_periodic_peak_z"] or 0.0
                if peak_z_val >= 4.2:
                    result["fft_note"] = (
                        f"Pics spectraux périodiques détectés (z={peak_z_val}, HF={hf_ratio}%) : "
                        f"signature compatible avec un upsampler GAN/VAE ou rééchantillonnage synthétique."
                    )
                elif hf_ratio < 9.5:
                    result["fft_note"] = f"Spectre très lissé ({hf_ratio}% hautes fréquences) : possible image IA, upscaling ou fort filtre lissant."
                elif hf_ratio > 32.0:
                    result["fft_note"] = f"Grain / bruit haute fréquence élevé ({hf_ratio}%) : capteur brut ou forte accentuation."
                else:
                    result["fft_note"] = f"Distribution spectrale naturelle ({hf_ratio}% hautes fréquences, pente {result['fft_radial_slope']})."

    return result


# ---------------------------------------------------------------------------
# MODULE 2B : AUDIT VIDÉO PROFOND (ffprobe JSON) & SPECTROGRAMME AUDIO
# ---------------------------------------------------------------------------

def extract_deep_video_probe_sync(video_path: Path) -> Dict[str, Any]:
    """
    Exécute `ffprobe -print_format json -show_format -show_streams` si présent (Linux Docker),
    avec repli riche sur `ffmpeg -hide_banner -i` (macOS imageio-ffmpeg).
    """
    info: Dict[str, Any] = {
        "probe_tool": "none",
        "format_name": "",
        "bit_rate_kbps": None,
        "video_codec": "",
        "video_profile": "",
        "pix_fmt": "",
        "fps": "",
        "has_audio": False,
        "audio_codec": "",
        "audio_sample_rate": None,
        "audio_channels": None,
        "tags": {},
        "editing_flags": [],
    }
    if not video_path.is_file():
        return info

    ffprobe_exe = shutil.which("ffprobe")
    if ffprobe_exe:
        try:
            proc = subprocess.run(
                [ffprobe_exe, "-v", "quiet", "-print_format", "json", "-show_format", "-show_streams", str(video_path)],
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                timeout=15,
            )
            if proc.returncode == 0 and proc.stdout.strip():
                data = json.loads(proc.stdout)
                info["probe_tool"] = "ffprobe"
                fmt = data.get("format") or {}
                info["format_name"] = str(fmt.get("format_name") or "")
                if fmt.get("bit_rate"):
                    try:
                        info["bit_rate_kbps"] = round(int(fmt["bit_rate"]) / 1000.0, 1)
                    except ValueError:
                        pass
                tags = fmt.get("tags") or {}
                info["tags"] = {str(k): str(v)[:180] for k, v in list(tags.items())[:20]}
                for st in data.get("streams") or []:
                    stype = st.get("codec_type")
                    if stype == "video" and not info["video_codec"]:
                        info["video_codec"] = str(st.get("codec_name") or "")
                        info["video_profile"] = str(st.get("profile") or "")
                        info["pix_fmt"] = str(st.get("pix_fmt") or "")
                        r_fps = str(st.get("avg_frame_rate") or st.get("r_frame_rate") or "")
                        if "/" in r_fps:
                            num, den = r_fps.split("/", 1)
                            try:
                                if float(den) > 0:
                                    info["fps"] = f"{float(num)/float(den):.2f} fps"
                            except ValueError:
                                pass
                    elif stype == "audio" and not info["has_audio"]:
                        info["has_audio"] = True
                        info["audio_codec"] = str(st.get("codec_name") or "")
                        if st.get("sample_rate"):
                            try:
                                info["audio_sample_rate"] = int(st["sample_rate"])
                            except ValueError:
                                pass
                        if st.get("channels"):
                            info["audio_channels"] = int(st["channels"])
        except Exception as exc:
            logger.debug(f"ffprobe JSON échoué : {exc}")

    if info["probe_tool"] == "none":
        ff_exe, _ = _detect_ffmpeg()
        if ff_exe:
            try:
                proc = subprocess.run(
                    [ff_exe, "-hide_banner", "-i", str(video_path)],
                    stdout=subprocess.PIPE,
                    stderr=subprocess.PIPE,
                    text=True,
                    timeout=15,
                )
                stderr = proc.stderr or ""
                info["probe_tool"] = "ffmpeg"
                m_br = re.search(r"bitrate:\s*(\d+)\s*kb/s", stderr)
                if m_br:
                    info["bit_rate_kbps"] = float(m_br.group(1))
                m_v = re.search(r"Stream #[^\n]*Video:\s*([a-zA-Z0-9_]+)(?:\s*\(([^)]+)\))?,\s*([a-zA-Z0-9_()]+)", stderr)
                if m_v:
                    info["video_codec"] = m_v.group(1)
                    info["video_profile"] = m_v.group(2) or ""
                    info["pix_fmt"] = m_v.group(3)
                m_fps = re.search(r"(\d+(?:\.\d+)?)\s*fps", stderr)
                if m_fps:
                    info["fps"] = f"{m_fps.group(1)} fps"
                m_a = re.search(r"Stream #[^\n]*Audio:\s*([a-zA-Z0-9_]+)[^,\n]*,\s*(\d+)\s*Hz,\s*([^,\n]+)", stderr)
                if m_a:
                    info["has_audio"] = True
                    info["audio_codec"] = m_a.group(1)
                    info["audio_sample_rate"] = int(m_a.group(2))
                    info["audio_channels"] = 2 if "stereo" in m_a.group(3).lower() else 1
                for tag_m in re.finditer(r"^\s{4,}([\w.\-]+)\s*:\s*([^\r\n]+)$", stderr, flags=re.MULTILINE):
                    k, v = tag_m.group(1).strip(), tag_m.group(2).strip()
                    if k.lower() not in ("duration", "stream") and len(info["tags"]) < 18:
                        info["tags"][k] = v[:180]
            except Exception as exc:
                logger.debug(f"ffmpeg deep probe échoué : {exc}")

    # Détecter les signatures de montage dans les tags
    joined_tags = " ".join(f"{k}:{v}" for k, v in info["tags"].items()).lower()
    for needle, label in (
        ("capcut", "Montage détecté : CapCut"),
        ("inshot", "Montage détecté : InShot"),
        ("kinemaster", "Montage détecté : KineMaster"),
        ("premiere", "Montage détecté : Adobe Premiere"),
        ("davinci", "Montage détecté : DaVinci Resolve"),
        ("handbrake", "Ré-encodage : HandBrake"),
        ("lavf", "Ré-encodage FFmpeg / Libavformat (Lavf)"),
        ("tiktok", "Origine/Export : TikTok"),
    ):
        if needle in joined_tags and label not in info["editing_flags"]:
            info["editing_flags"].append(label)

    return info


def generate_audio_spectrogram_png_sync(video_path: Path, out_png_path: Path) -> bool:
    """
    Génère un spectrogramme audio haute lisibilité (PNG) via FFmpeg `showspectrumpic`.
    Permet de repérer visuellement les coupures/collages audio (splicing) ou voix de synthèse IA.
    """
    ff_exe, _ = _detect_ffmpeg()
    if not ff_exe or not video_path.is_file():
        return False
    try:
        proc = subprocess.run(
            [
                ff_exe,
                "-hide_banner",
                "-loglevel",
                "error",
                "-y",
                "-i",
                str(video_path),
                "-t",
                "120",
                "-lavfi",
                "showspectrumpic=s=960x300:legend=1:scale=log:color=intensity",
                str(out_png_path),
            ],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            timeout=30,
        )
        return proc.returncode == 0 and out_png_path.is_file() and out_png_path.stat().st_size > 2000
    except Exception as exc:
        logger.debug(f"Génération spectrogramme audio ignorée : {exc}")
        return False


# ---------------------------------------------------------------------------
# MODULE 4 : OCR MULTILINGUE CPU (TESSERACT AR/FR/EN + RAPIDOCR ONNX)
# ---------------------------------------------------------------------------

def _get_rapidocr() -> Any:
    global _RAPIDOCR_INSTANCE, _RAPIDOCR_FAILED
    if _RAPIDOCR_FAILED:
        return None
    with _RAPIDOCR_LOCK:
        if _RAPIDOCR_INSTANCE is None:
            try:
                from rapidocr_onnxruntime import RapidOCR

                _RAPIDOCR_INSTANCE = RapidOCR()
            except Exception as exc:
                logger.info(f"RapidOCR indisponible dans cet environnement : {exc}")
                _RAPIDOCR_FAILED = True
                return None
        return _RAPIDOCR_INSTANCE


def run_multilingual_ocr_sync(image_path: Path) -> Dict[str, Any]:
    """
    Extrait le texte visible dans une image ou un plan clé vidéo (panneaux, bandeaux TV, plaques, filigranes) :
    - Tesseract (`fra+eng+ara`) si installé (Docker Windows/Linux)
    - RapidOCR ONNX CPU (pip wheel universel, zéro binaire externe)
    Extrait automatiquement les dates, années, comptes `@`, liens, et IOC cyber présents à l'écran.
    """
    if not image_path.is_file():
        return {"engine": "none", "raw_text": "", "lines": [], "translated_fr": "", "dates_found": [], "handles_found": [], "iocs": []}

    lines: List[str] = []
    engines_used: List[str] = []

    # 1. Tesseract (supporte Arabe + Français + Anglais nativement dans notre image Docker)
    tess_exe = shutil.which("tesseract")
    if tess_exe:
        try:
            proc = subprocess.run(
                [tess_exe, str(image_path), "stdout", "-l", "fra+eng+ara", "--psm", "6"],
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                timeout=20,
            )
            if proc.returncode != 0:
                proc = subprocess.run(
                    [tess_exe, str(image_path), "stdout", "--psm", "6"],
                    stdout=subprocess.PIPE,
                    stderr=subprocess.PIPE,
                    text=True,
                    timeout=20,
                )
            if proc.returncode == 0 and proc.stdout.strip():
                engines_used.append("Tesseract (FR/EN/AR)")
                for ln in proc.stdout.splitlines():
                    clean = " ".join(ln.split()).strip()
                    if len(clean) >= 2 and clean not in lines:
                        lines.append(clean)
        except Exception as exc:
            logger.debug(f"Tesseract OCR erreur : {exc}")

    # 2. RapidOCR ONNX (ultra-fiable sur textes incrustés TikTok, panneaux, sous-titres, logos)
    ocr = _get_rapidocr()
    if ocr is not None:
        try:
            res, _el = ocr(str(image_path))
            if res:
                engines_used.append("RapidOCR CPU")
                for item in res:
                    if isinstance(item, (list, tuple)) and len(item) >= 2:
                        txt = " ".join(str(item[1]).split()).strip()
                        conf = float(item[2]) if len(item) >= 3 else 0.9
                        if len(txt) >= 2 and conf >= 0.45 and txt not in lines:
                            lines.append(txt)
        except Exception as exc:
            logger.debug(f"RapidOCR erreur : {exc}")

    raw_text = "\n".join(lines)[:4000]
    translated_fr = ""

    # Traduction auto FR sans clé API (respecte Mode Souverain Strict)
    if raw_text.strip() and not is_sovereign_strict_mode():
        try:
            from app.translator import _clients5_translate_many

            non_ascii_ar = bool(re.search(r"[\u0600-\u06FF]", raw_text))
            src_lang = "ar" if non_ascii_ar else "auto"
            tr_list = _clients5_translate_many([raw_text[:1100]], src_lang)
            if tr_list and tr_list[0] and tr_list[0].strip().lower() != raw_text[:1100].strip().lower():
                translated_fr = tr_list[0].strip()
        except Exception:
            pass

    # Extraire indices OSINT directement du texte lu à l'écran
    dates_found = sorted(
        set(
            re.findall(
                r"(?<!\d)(?:20(?:0\d|1\d|2[0-6])(?:[-/.]\d{1,2}(?:[-/.]\d{1,2})?)?|\d{1,2}[/-]\d{1,2}[/-]20\d{2})(?!\d)",
                raw_text,
            )
        )
    )[:12]
    handles_found = sorted(set(re.findall(r"@[A-Za-z0-9_.-]{3,35}", raw_text)))[:12]
    iocs_raw = extract_iocs_from_text(raw_text)
    iocs = [
        {"ioc_type": i["ioc_type"], "value_defanged": i["value_defanged"]}
        for i in iocs_raw[:12]
    ]

    return {
        "engine": " + ".join(engines_used) if engines_used else "Aucun moteur OCR détecté",
        "raw_text": raw_text,
        "lines": lines[:40],
        "translated_fr": translated_fr,
        "dates_found": dates_found,
        "handles_found": handles_found,
        "iocs": iocs,
        "ocr_at": utc_now_iso(),
    }


# ---------------------------------------------------------------------------
# MODULE 3 : MÉTÉO HISTORIQUE OFFICIELLE (OPEN-METEO ARCHIVE, 0 CLÉ API) + SOLEIL
# ---------------------------------------------------------------------------

async def verify_historical_weather_and_sun(
    *,
    city_query: str = "",
    lat: Optional[float] = None,
    lon: Optional[float] = None,
    date_str: str = "",
    hour_local: int = 12,
    tz_offset_hours: int = 3,
) -> Dict[str, Any]:
    """
    Croise la météo historique réelle (Open-Meteo Archive 1940–présent, 100 % gratuit, 0 clé API)
    avec le calcul astronomique des ombres solaires NOAA pour vérifier la date/heure d'un média.
    """
    # 1. Validation date
    try:
        target_date = datetime.strptime((date_str or "").strip()[:10], "%Y-%m-%d").date()
    except ValueError:
        raise ValueError("Date invalide — format attendu YYYY-MM-DD (ex: 2024-04-15).")
    if target_date.year < 1940 or target_date > (datetime.now(timezone.utc).date() + timedelta(days=1)):
        raise ValueError("La date doit être comprise entre 1940 et aujourd'hui.")

    hr = max(0, min(23, int(hour_local)))
    tz_off = max(-12, min(14, int(tz_offset_hours)))
    resolved_name = city_query.strip()

    # 2. Résolution ville -> (lat, lon) via gazetteer offline puis Open-Meteo Geocoding
    if lat is None or lon is None:
        key = resolved_name.lower().strip()
        if key in OFFLINE_WEATHER_CITIES:
            resolved_name, lat, lon, tz_off = OFFLINE_WEATHER_CITIES[key]
        else:
            # Recherche partielle offline
            matched = next((v for k, v in OFFLINE_WEATHER_CITIES.items() if key and (key in k or k in key)), None)
            if matched:
                resolved_name, lat, lon, tz_off = matched
            elif not is_sovereign_strict_mode() and resolved_name:
                proxy = (get_settings().outbound_http_proxy or "").strip() or None
                async with httpx.AsyncClient(timeout=10.0, proxy=proxy) as client:
                    g_resp = await client.get(
                        "https://geocoding-api.open-meteo.com/v1/search",
                        params={"name": resolved_name, "count": 1, "language": "fr", "format": "json"},
                    )
                    g_data = g_resp.json() if g_resp.status_code == 200 else {}
                    res_list = g_data.get("results") or []
                    if res_list:
                        r0 = res_list[0]
                        lat = float(r0["latitude"])
                        lon = float(r0["longitude"])
                        country = r0.get("country") or ""
                        resolved_name = f"{r0.get('name', resolved_name)} ({country})" if country else str(r0.get("name", resolved_name))
            if lat is None or lon is None:
                raise ValueError(f"Lieu '{city_query}' non résolu. Essayez une grande ville (Djibouti, Addis-Abeba, Sanaa...) ou saisissez lat/lon.")

    # 3. Calcul astronomique solaire (100 % offline, fonctionne même en Mode Souverain Strict)
    sign = "+" if tz_off >= 0 else "-"
    dt_iso_local = f"{target_date.isoformat()}T{hr:02d}:00:00{sign}{abs(tz_off):02d}:00"
    solar = compute_solar_chronolocation(float(lat), float(lon), dt_iso_local)

    # 4. Météo historique Open-Meteo Archive (ou Forecast past_days si < 5 jours)
    weather_block: Dict[str, Any] = {
        "available": False,
        "blocked_by_sovereign_mode": is_sovereign_strict_mode(),
        "source": "Open-Meteo Historical Archive (0 clé API)",
    }

    if not is_sovereign_strict_mode():
        today = datetime.now(timezone.utc).date()
        age_days = (today - target_date).days
        proxy = (get_settings().outbound_http_proxy or "").strip() or None
        try:
            async with httpx.AsyncClient(timeout=12.0, proxy=proxy) as client:
                if age_days <= 4:
                    endpoint = "https://api.open-meteo.com/v1/forecast"
                    params = {
                        "latitude": round(float(lat), 4),
                        "longitude": round(float(lon), 4),
                        "hourly": "temperature_2m,precipitation,cloud_cover,wind_speed_10m,weather_code",
                        "daily": "sunrise,sunset,precipitation_sum,temperature_2m_max,temperature_2m_min",
                        "timezone": "UTC",
                        "past_days": 5,
                        "forecast_days": 2,
                    }
                else:
                    endpoint = "https://archive-api.open-meteo.com/v1/archive"
                    params = {
                        "latitude": round(float(lat), 4),
                        "longitude": round(float(lon), 4),
                        "start_date": target_date.isoformat(),
                        "end_date": target_date.isoformat(),
                        "hourly": "temperature_2m,precipitation,cloud_cover,wind_speed_10m,weather_code",
                        "daily": "sunrise,sunset,precipitation_sum,temperature_2m_max,temperature_2m_min",
                        "timezone": "UTC",
                    }
                resp = await client.get(endpoint, params=params)
                if resp.status_code == 200:
                    payload = resp.json()
                    hourly = payload.get("hourly") or {}
                    times = hourly.get("time") or []
                    # Convertir l'heure locale en heure UTC cible
                    dt_utc = datetime.fromisoformat(dt_iso_local).astimezone(timezone.utc)
                    target_key = dt_utc.strftime("%Y-%m-%dT%H:00")
                    idx = times.index(target_key) if target_key in times else (min(hr, len(times) - 1) if times else -1)

                    if idx >= 0:
                        wcode = int((hourly.get("weather_code") or [0])[idx] or 0)
                        temp_c = (hourly.get("temperature_2m") or [None])[idx]
                        rain_mm = (hourly.get("precipitation") or [0.0])[idx]
                        clouds_pct = (hourly.get("cloud_cover") or [None])[idx]
                        wind_kmh = (hourly.get("wind_speed_10m") or [None])[idx]

                        daily = payload.get("daily") or {}
                        d_times = daily.get("time") or []
                        d_idx = d_times.index(target_date.isoformat()) if target_date.isoformat() in d_times else 0

                        weather_block = {
                            "available": True,
                            "blocked_by_sovereign_mode": False,
                            "source": "Open-Meteo Archive" if age_days > 4 else "Open-Meteo Recent",
                            "weather_code": wcode,
                            "condition_fr": _WMO_LABELS_FR.get(wcode, f"Code météo WMO {wcode}"),
                            "temperature_c": temp_c,
                            "precipitation_mm": rain_mm,
                            "cloud_cover_pct": clouds_pct,
                            "wind_kmh": wind_kmh,
                            "daily_rain_sum_mm": (daily.get("precipitation_sum") or [None])[d_idx] if d_times else None,
                            "daily_temp_max_c": (daily.get("temperature_2m_max") or [None])[d_idx] if d_times else None,
                            "daily_temp_min_c": (daily.get("temperature_2m_min") or [None])[d_idx] if d_times else None,
                            "sunrise_utc": (daily.get("sunrise") or [""])[d_idx] if d_times else "",
                            "sunset_utc": (daily.get("sunset") or [""])[d_idx] if d_times else "",
                        }
        except Exception as exc:
            weather_block["error"] = f"Open-Meteo temporairement indisponible : {type(exc).__name__}"

    # 5. Synthèse de vérification terrain pour l'enquêteur
    checks: List[str] = [solar["verdict"]]
    if weather_block.get("available"):
        c_fr = weather_block["condition_fr"]
        cl = weather_block.get("cloud_cover_pct")
        rm = weather_block.get("precipitation_mm") or 0
        dr = weather_block.get("daily_rain_sum_mm") or 0
        checks.append(
            f"Météo réelle à {hr:02d}h00 locales : {c_fr} ({weather_block.get('temperature_c')}°C, "
            f"nuages {cl}%, pluie horaire {rm} mm, cumul jour {dr} mm, vent {weather_block.get('wind_kmh')} km/h)."
        )
        if dr and float(dr) >= 3.0:
            checks.append("Indice pluie fort : des sols totalement secs ou un ciel bleu sans nuages contrediraient cette date.")
        elif cl is not None and float(cl) <= 15 and float(dr or 0) == 0.0:
            checks.append("Ciel sec et dégagé confirmé : des images de pluie/orage ou ciel très chargé contrediraient cette date.")

    return {
        "location_name": resolved_name or f"{lat:.4f}, {lon:.4f}",
        "lat": round(float(lat), 5),
        "lon": round(float(lon), 5),
        "date": target_date.isoformat(),
        "hour_local": hr,
        "tz_offset_hours": tz_off,
        "weather": weather_block,
        "solar": solar,
        "checklist": checks,
        "checked_at": utc_now_iso(),
    }


def build_wayback_links(url: str) -> Dict[str, str]:
    clean = (url or "").strip()
    if not clean.startswith(("http://", "https://")):
        return {}
    q = urllib.parse.quote(clean, safe="")
    return {
        "wayback_save": f"https://web.archive.org/save/{clean}",
        "wayback_history": f"https://web.archive.org/web/*/{clean}",
        "archive_today": f"https://archive.today/?run=1&url={q}",
    }
