"""
Forensique Métadonnées EXIF/PDF & Scellement Probatoire SHA-256 (OpenVeille V7 — Lot 3).
1. Inspection EXIF d'images (appareil, logiciel de retouche/IA, date de prise de vue vs date de publication,
   coordonnées GPS DMS -> décimal, empreinte SHA-256).
2. Inspection de documents PDF (auteur, créateur, producteur, dates, nombre de pages, extraction IOC).
3. Scellement probatoire d'une dépêche en un clic :
   - Figement JSON canonique sur disque (`EVIDENCE_DIR/SEAL-YYYYMMDD-XXXXXX.json`)
   - Empreinte SHA-256 du bundle + du média + inscription dans le journal d'audit chaîné
   - Vérification cryptographique à la demande & Certificat A4 imprimable (HTML échappé).
"""

import hashlib
import hmac
import html
import io
import json
import logging
import math
import os
import re
import secrets
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

from PIL import ExifTags, Image
from pypdf import PdfReader

from app.core.config import get_settings
from app.core.security import safe_fetch
from app.database import get_db_connection, record_audit_event, utc_now_iso
from app.services.cti_engine import extract_iocs_from_text, get_article_iocs_sync

logger = logging.getLogger("openveille.forensics")

_EDITING_SOFTWARE_RE = re.compile(
    r"(photoshop|gimp|lightroom|canva|midjourney|stable\s*diffusion|dall[- ]?e|"
    r"affinity|snapseed|capcut|illustrator|premiere|after\s*effects|topaz|remini|faceapp)",
    re.IGNORECASE,
)

# Codes IFD Pillow standard
_EXIF_IFD_TAG = 0x8769
_GPS_IFD_TAG = 0x8825


def _rational_to_float(val: Any) -> Optional[float]:
    try:
        if hasattr(val, "numerator") and hasattr(val, "denominator"):
            return float(val.numerator) / float(val.denominator) if val.denominator else None
        if isinstance(val, tuple) and len(val) == 2 and val[1]:
            return float(val[0]) / float(val[1])
        return float(val)
    except Exception:
        return None


def _dms_to_decimal(dms: Any, ref: Any) -> Optional[float]:
    try:
        if not isinstance(dms, (tuple, list)) or len(dms) != 3:
            return None
        d = _rational_to_float(dms[0])
        m = _rational_to_float(dms[1])
        s = _rational_to_float(dms[2])
        if d is None or m is None or s is None:
            return None
        dec = d + (m / 60.0) + (s / 3600.0)
        ref_str = str(ref or "").strip().upper()
        if ref_str in ("S", "W"):
            dec = -dec
        if -180.0 <= dec <= 180.0:
            return round(dec, 6)
    except Exception:
        pass
    return None


def _parse_exif_dt(raw: str) -> Optional[datetime]:
    s = (raw or "").strip()
    for fmt in ("%Y:%m:%d %H:%M:%S", "%Y-%m-%d %H:%M:%S", "%Y:%m:%d"):
        try:
            return datetime.strptime(s[:19], fmt).replace(tzinfo=timezone.utc)
        except ValueError:
            continue
    return None


def _parse_iso_dt(raw: Optional[str]) -> Optional[datetime]:
    if not raw:
        return None
    try:
        dt = datetime.fromisoformat(str(raw).replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.astimezone(timezone.utc)
    except Exception:
        return None


def inspect_image_exif_bytes(
    raw_bytes: bytes,
    article_published_at: Optional[str] = None,
) -> Dict[str, Any]:
    """Analyse complète EXIF / GPS / logiciel / incohérence temporelle d'une image brute."""
    sha256 = hashlib.sha256(raw_bytes).hexdigest()
    size_bytes = len(raw_bytes)
    with Image.open(io.BytesIO(raw_bytes)) as img:
        img_format = str(img.format or "UNKNOWN")
        width, height = img.size
        exif = img.getexif()

        tag_map: Dict[str, str] = {}
        user_comment = ""
        for k, v in exif.items():
            name = ExifTags.TAGS.get(k, str(k))
            if isinstance(v, bytes):
                if name == "UserComment":
                    try:
                        decoded = v[8:].decode("utf-8", errors="ignore") if v.startswith((b"ASCII\x00\x00\x00", b"UNICODE\x00")) else v.decode("utf-8", errors="ignore")
                        user_comment = decoded.replace("\x00", "").strip()[:300]
                        if user_comment:
                            tag_map["UserComment"] = user_comment[:200]
                    except Exception:
                        pass
                continue
            tag_map[name] = str(v).strip()[:200]

        # Sub-IFD ExifOffset (DateTimeOriginal, DateTimeDigitized, LensModel, UserComment...)
        try:
            exif_ifd = exif.get_ifd(_EXIF_IFD_TAG)
            if isinstance(exif_ifd, dict):
                for k, v in exif_ifd.items():
                    name = ExifTags.TAGS.get(k, str(k))
                    if isinstance(v, bytes):
                        if name == "UserComment":
                            try:
                                decoded = v[8:].decode("utf-8", errors="ignore") if v.startswith((b"ASCII\x00\x00\x00", b"UNICODE\x00")) else v.decode("utf-8", errors="ignore")
                                user_comment = decoded.replace("\x00", "").strip()[:300]
                                if user_comment:
                                    tag_map["UserComment"] = user_comment[:200]
                            except Exception:
                                pass
                        continue
                    tag_map[name] = str(v).strip()[:200]
        except Exception:
            pass

        # Extraction XMP & IPTC (APP1 XMP + APP13 Photoshop/IPTC + PNG text info)
        iptc_xmp: Dict[str, str] = {}
        try:
            xmp_bytes = img.info.get("XML:com.adobe.xmp") or img.info.get("xmp")
            if not xmp_bytes:
                m_xmp = re.search(rb"<x:xmpmeta\b.*?</x:xmpmeta>", raw_bytes[:512 * 1024], flags=re.DOTALL | re.IGNORECASE)
                if m_xmp:
                    xmp_bytes = m_xmp.group(0)
            if xmp_bytes:
                xmp_txt = xmp_bytes.decode("utf-8", errors="ignore") if isinstance(xmp_bytes, (bytes, bytearray)) else str(xmp_bytes)
                for field_name, pat in (
                    ("CreatorTool", r"xmp:CreatorTool\s*=\s*\"([^\"]+)\"|<xmp:CreatorTool>([^<]+)</xmp:CreatorTool>"),
                    ("DigitalSourceType", r"DigitalSourceType\s*=\s*\"([^\"]+)\"|<[^>]*DigitalSourceType[^>]*>([^<]+)<"),
                    ("Credit", r"photoshop:Credit\s*=\s*\"([^\"]+)\"|<photoshop:Credit>([^<]+)</photoshop:Credit>"),
                    ("SoftwareAgent", r"stEvt:softwareAgent\s*=\s*\"([^\"]+)\""),
                ):
                    mx = re.search(pat, xmp_txt, flags=re.IGNORECASE)
                    if mx:
                        val = (mx.group(1) or (mx.group(2) if mx.lastindex and mx.lastindex >= 2 else "") or "").strip()
                        if val:
                            iptc_xmp[field_name] = val[:200]
            # Chunks texte PNG déjà décodés par Pillow (tEXt / iTXt / zTXt)
            for pk in ("parameters", "prompt", "workflow", "Software", "Comment", "Description"):
                pv = img.info.get(pk)
                if isinstance(pv, str) and pv.strip():
                    iptc_xmp[f"PNG:{pk}"] = pv.strip()[:240]
        except Exception:
            pass

        # Sub-IFD GPSInfo
        gps_lat: Optional[float] = None
        gps_lon: Optional[float] = None
        try:
            gps_ifd = exif.get_ifd(_GPS_IFD_TAG)
            if isinstance(gps_ifd, dict) and gps_ifd:
                gps_named = {ExifTags.GPSTAGS.get(k, str(k)): v for k, v in gps_ifd.items()}
                gps_lat = _dms_to_decimal(gps_named.get("GPSLatitude"), gps_named.get("GPSLatitudeRef"))
                gps_lon = _dms_to_decimal(gps_named.get("GPSLongitude"), gps_named.get("GPSLongitudeRef"))
        except Exception:
            pass

    camera_make = tag_map.get("Make", "")
    camera_model = tag_map.get("Model", "")
    software = tag_map.get("Software") or iptc_xmp.get("CreatorTool") or iptc_xmp.get("SoftwareAgent") or ""
    artist = tag_map.get("Artist") or iptc_xmp.get("Credit") or ""
    dt_orig = tag_map.get("DateTimeOriginal") or tag_map.get("DateTimeDigitized") or tag_map.get("DateTime", "")

    anomalies: List[str] = []
    date_mismatch_alert = False
    software_edited_alert = False

    if software and _EDITING_SOFTWARE_RE.search(software):
        software_edited_alert = True
        anomalies.append(f"Logiciel de retouche / génération détecté : {software}")
    dst_val = iptc_xmp.get("DigitalSourceType", "")
    if dst_val and "trainedalgorithmicmedia" in dst_val.lower():
        software_edited_alert = True
        anomalies.append(f"IPTC DigitalSourceType IA : {dst_val}")

    if dt_orig and article_published_at:
        exif_dt = _parse_exif_dt(dt_orig)
        pub_dt = _parse_iso_dt(article_published_at)
        if exif_dt and pub_dt:
            delta_days = (pub_dt - exif_dt).days
            if delta_days > 7:
                date_mismatch_alert = True
                anomalies.append(
                    f"Décalage chronologique suspect : prise de vue EXIF le {exif_dt.strftime('%Y-%m-%d')} "
                    f"({delta_days} jours avant publication)."
                )
            elif delta_days < -2:
                date_mismatch_alert = True
                anomalies.append(
                    f"Horodatage EXIF postérieur à la publication ({exif_dt.strftime('%Y-%m-%d')})."
                )

    if gps_lat is not None and gps_lon is not None:
        anomalies.append(f"Coordonnées GPS EXIF présentes : {gps_lat}, {gps_lon}")

    # Limiter raw_tags à 30 entrées propres
    raw_tags_clean = {k: v for k, v in list(tag_map.items())[:30]}

    return {
        "kind": "image",
        "sha256": sha256,
        "size_bytes": size_bytes,
        "format": img_format,
        "width": width,
        "height": height,
        "has_exif": len(tag_map) > 0 or (gps_lat is not None and gps_lon is not None),
        "exif_tag_count": len(tag_map),
        "camera_make": camera_make,
        "camera_model": camera_model,
        "software": software,
        "artist": artist,
        "datetime_original": dt_orig,
        "gps_lat": gps_lat,
        "gps_lon": gps_lon,
        "date_mismatch_alert": date_mismatch_alert,
        "software_edited_alert": software_edited_alert,
        "user_comment": user_comment,
        "iptc_xmp": iptc_xmp,
        "anomalies": anomalies,
        "raw_tags": raw_tags_clean,
        "inspected_at": utc_now_iso(),
    }


def inspect_pdf_bytes(raw_bytes: bytes, filename: str = "document.pdf") -> Dict[str, Any]:
    """Extrait les métadonnées forensiques d'un PDF (Auteur, Créateur, Dates) + IOC embarqués."""
    sha256 = hashlib.sha256(raw_bytes).hexdigest()
    size_bytes = len(raw_bytes)
    reader = PdfReader(io.BytesIO(raw_bytes))
    is_encrypted = bool(reader.is_encrypted)
    page_count = len(reader.pages) if not is_encrypted else 0
    meta_raw = reader.metadata or {}

    def _m(key: str) -> str:
        val = meta_raw.get(key)
        return str(val).strip()[:240] if val is not None else ""

    metadata = {
        "title": _m("/Title"),
        "author": _m("/Author"),
        "subject": _m("/Subject"),
        "creator": _m("/Creator"),
        "producer": _m("/Producer"),
        "creation_date": _m("/CreationDate"),
        "mod_date": _m("/ModDate"),
    }

    extracted_chunks: List[str] = []
    if not is_encrypted:
        for page in reader.pages[:15]:
            try:
                txt = page.extract_text() or ""
                if txt:
                    extracted_chunks.append(txt[:8000])
            except Exception:
                continue

    full_text = "\n".join(extracted_chunks)
    iocs = extract_iocs_from_text(full_text)
    anomalies: List[str] = []
    if metadata["author"]:
        anomalies.append(f"Auteur embarqué dans les métadonnées PDF : {metadata['author']}")
    if metadata["creator"] and metadata["producer"] and metadata["creator"].lower() != metadata["producer"].lower():
        anomalies.append(f"Créateur ({metadata['creator']}) différent du producteur ({metadata['producer']}).")
    if iocs:
        anomalies.append(f"{len(iocs)} indicateur(s) IOC détecté(s) dans le texte du PDF.")

    return {
        "kind": "pdf",
        "filename": filename[:140],
        "sha256": sha256,
        "size_bytes": size_bytes,
        "page_count": page_count,
        "is_encrypted": is_encrypted,
        "metadata": metadata,
        "iocs": iocs,
        "anomalies": anomalies,
        "inspected_at": utc_now_iso(),
    }


def inspect_office_bytes(raw_bytes: bytes, filename: str = "document.docx") -> Dict[str, Any]:
    """Extrait les métadonnées forensiques d'un fichier Word (.docx) ou Excel (.xlsx) + IOC embarqués."""
    sha256 = hashlib.sha256(raw_bytes).hexdigest()
    size_bytes = len(raw_bytes)
    low = (filename or "").lower()
    is_xlsx = low.endswith(".xlsx")
    extracted_chunks: List[str] = []
    anomalies: List[str] = []
    metadata: Dict[str, str] = {}
    summary_count = 0

    if is_xlsx:
        import openpyxl

        wb = openpyxl.load_workbook(io.BytesIO(raw_bytes), read_only=True, data_only=True)
        props = wb.properties
        metadata = {
            "title": str(getattr(props, "title", "") or "")[:200],
            "author": str(getattr(props, "creator", "") or "")[:200],
            "last_modified_by": str(getattr(props, "lastModifiedBy", "") or "")[:200],
            "subject": str(getattr(props, "subject", "") or "")[:200],
            "creator": "Microsoft Excel / OpenXML",
            "producer": ", ".join(wb.sheetnames[:10]),
            "creation_date": str(getattr(props, "created", "") or ""),
            "mod_date": str(getattr(props, "modified", "") or ""),
        }
        summary_count = len(wb.sheetnames)
        cells_scanned = 0
        for ws in wb.worksheets[:8]:
            for row in ws.iter_rows(values_only=True):
                for val in row:
                    if val is not None:
                        extracted_chunks.append(str(val)[:500])
                        cells_scanned += 1
                        if cells_scanned >= 2000:
                            break
                if cells_scanned >= 2000:
                    break
        wb.close()
    else:
        import docx

        doc = docx.Document(io.BytesIO(raw_bytes))
        cp = doc.core_properties
        metadata = {
            "title": str(cp.title or "")[:200],
            "author": str(cp.author or "")[:200],
            "last_modified_by": str(cp.last_modified_by or "")[:200],
            "subject": str(cp.subject or "")[:200],
            "creator": str(cp.category or "Microsoft Word / OpenXML")[:200],
            "producer": f"Révision {cp.revision or 1}",
            "creation_date": str(cp.created or ""),
            "mod_date": str(cp.modified or ""),
        }
        summary_count = len(doc.paragraphs)
        for p in doc.paragraphs[:600]:
            if p.text:
                extracted_chunks.append(p.text[:2000])
        for tbl in doc.tables[:20]:
            for r in tbl.rows[:100]:
                for c in r.cells:
                    if c.text:
                        extracted_chunks.append(c.text[:500])

    full_text = "\n".join(extracted_chunks)
    iocs = extract_iocs_from_text(full_text)
    if metadata.get("author"):
        anomalies.append(f"Auteur embarqué dans le fichier Office : {metadata['author']}")
    if metadata.get("last_modified_by") and metadata["last_modified_by"] != metadata.get("author"):
        anomalies.append(f"Dernier modificateur différent de l'auteur : {metadata['last_modified_by']}")
    if iocs:
        anomalies.append(f"{len(iocs)} indicateur(s) IOC détecté(s) dans le document Office.")

    return {
        "kind": "xlsx" if is_xlsx else "docx",
        "filename": filename[:140],
        "sha256": sha256,
        "size_bytes": size_bytes,
        "page_count": summary_count,
        "is_encrypted": False,
        "metadata": metadata,
        "iocs": iocs,
        "anomalies": anomalies,
        "inspected_at": utc_now_iso(),
    }


def compute_solar_chronolocation(lat: float, lon: float, dt_iso: str) -> Dict[str, Any]:
    """
    Calculateur astronomique solaire 100 % offline (algorithme NOAA simplifié) pour la chronolocalisation
    OSINT : calcule la position du soleil et la direction/longueur exacte des ombres à une date et un lieu donnés.
    """
    if not (-90.0 <= lat <= 90.0 and -180.0 <= lon <= 180.0):
        raise ValueError("Coordonnées GPS hors bornes (lat -90..90, lon -180..180).")
    dt = _parse_iso_dt(dt_iso)
    if not dt:
        raise ValueError("Horodatage ISO invalide (ex: 2026-12-20T09:30:00+03:00).")

    dt_utc = dt.astimezone(timezone.utc)
    day_of_year = dt_utc.timetuple().tm_yday
    utc_hour = dt_utc.hour + dt_utc.minute / 60.0 + dt_utc.second / 3600.0

    # Angle fractionnaire de l'année (radians)
    gamma = 2.0 * math.pi / 365.0 * (day_of_year - 1 + (utc_hour - 12.0) / 24.0)
    eq_time = 229.18 * (
        0.000075
        + 0.001868 * math.cos(gamma)
        - 0.032077 * math.sin(gamma)
        - 0.014615 * math.cos(2 * gamma)
        - 0.040849 * math.sin(2 * gamma)
    )
    decl = (
        0.006918
        - 0.399912 * math.cos(gamma)
        + 0.070257 * math.sin(gamma)
        - 0.006758 * math.cos(2 * gamma)
        + 0.000907 * math.sin(2 * gamma)
        - 0.002697 * math.cos(3 * gamma)
        + 0.00148 * math.sin(3 * gamma)
    )

    time_offset = eq_time + 4.0 * lon
    tst = (utc_hour * 60.0 + time_offset) % 1440.0
    ha_deg = tst / 4.0 - 180.0
    ha_rad = math.radians(ha_deg)
    lat_rad = math.radians(lat)

    sin_elev = math.sin(lat_rad) * math.sin(decl) + math.cos(lat_rad) * math.cos(decl) * math.cos(ha_rad)
    sin_elev = max(-1.0, min(1.0, sin_elev))
    elev_rad = math.asin(sin_elev)
    elev_deg = math.degrees(elev_rad)

    cos_az = (math.sin(decl) - math.sin(lat_rad) * sin_elev) / max(1e-9, math.cos(lat_rad) * math.cos(elev_rad))
    cos_az = max(-1.0, min(1.0, cos_az))
    az_deg = math.degrees(math.acos(cos_az))
    if ha_deg > 0:
        az_deg = (360.0 - az_deg) % 360.0

    shadow_az = (az_deg + 180.0) % 360.0
    dirs = ["Nord", "Nord-Est", "Est", "Sud-Est", "Sud", "Sud-Ouest", "Ouest", "Nord-Ouest"]
    sun_compass = dirs[int(((az_deg + 22.5) % 360) // 45)]
    shadow_compass = dirs[int(((shadow_az + 22.5) % 360) // 45)]

    is_daylight = elev_deg > 0.5
    shadow_ratio = round(1.0 / math.tan(elev_rad), 2) if is_daylight else None

    if is_daylight:
        verdict = (
            f"Jour confirmé : soleil au {sun_compass} ({az_deg:.1f}°), élévation {elev_deg:.1f}°. "
            f"L'ombre d'un objet de 1 m mesure ~{shadow_ratio} m et pointe vers le {shadow_compass} ({shadow_az:.1f}°)."
        )
    else:
        verdict = f"Nuit / crépuscule à cet horaire (élévation solaire {elev_deg:.1f}°) : une photo en plein soleil serait incohérente."

    return {
        "lat": round(lat, 6),
        "lon": round(lon, 6),
        "datetime_utc": dt_utc.isoformat(timespec="seconds"),
        "solar_elevation_deg": round(elev_deg, 2),
        "solar_azimuth_deg": round(az_deg, 2),
        "sun_compass": sun_compass,
        "shadow_azimuth_deg": round(shadow_az, 2),
        "shadow_compass": shadow_compass,
        "shadow_length_ratio": shadow_ratio,
        "is_daylight": is_daylight,
        "verdict": verdict,
    }


async def inspect_article_image_exif(article_id: int) -> Dict[str, Any]:
    """Récupère l'image d'un article (locale ou distante brute via safe_fetch) et persiste son rapport EXIF."""
    settings = get_settings()
    with get_db_connection() as conn:
        row = conn.execute(
            "SELECT id, title, image_url, local_image_path, published_at FROM articles WHERE id = ?",
            (article_id,),
        ).fetchone()
    if not row:
        raise ValueError(f"Article #{article_id} introuvable.")

    raw_bytes: Optional[bytes] = None
    source_used = ""

    local_rel = (row["local_image_path"] or "").strip()
    if local_rel:
        base_dir = Path(settings.media_dir).resolve()
        candidate = (base_dir / Path(local_rel).name).resolve()
        if str(candidate).startswith(str(base_dir)) and candidate.is_file():
            raw_bytes = candidate.read_bytes()
            source_used = "local_media"

    if raw_bytes is None:
        img_url = (row["image_url"] or "").strip()
        if not img_url or not img_url.lower().startswith(("http://", "https://")):
            raise ValueError("Cet article ne dispose d'aucune image analysable.")
        res = await safe_fetch(
            img_url,
            timeout=12.0,
            max_bytes=min(10 * 1024 * 1024, settings.max_media_bytes),
            use_curl_fallback=True,
        )
        if res.status_code >= 400 or not res.content:
            raise ValueError(f"Impossible de récupérer l'image distante (HTTP {res.status_code}).")
        raw_bytes = res.content
        source_used = "remote_raw"

    report = inspect_image_exif_bytes(raw_bytes, article_published_at=row["published_at"])
    report["article_id"] = article_id
    report["source_used"] = source_used

    with get_db_connection() as conn:
        conn.execute(
            "UPDATE articles SET exif_metadata_json = ? WHERE id = ?",
            (json.dumps(report, ensure_ascii=False), article_id),
        )
        conn.commit()

    return report


# -------------------------------------------------------------
# SCELLEMENT PROBATOIRE SHA-256 (EVIDENCE SEALS)
# -------------------------------------------------------------

def _ensure_evidence_dir() -> Path:
    d = Path(get_settings().evidence_dir).resolve()
    d.mkdir(parents=True, exist_ok=True)
    return d


async def seal_article_evidence(
    article_id: int,
    actor: str = "Analyste SDAT",
    role: str = "analyst",
    case_id: Optional[int] = None,
    note: str = "",
) -> Dict[str, Any]:
    """
    Scelle cryptographiquement une dépêche OSINT :
    - Fige l'état exact (titre, contenu brut/FR, URL, source, entités, IOCs, EXIF, empreinte média)
      dans un fichier JSON canonique dans `EVIDENCE_DIR`.
    - Calcule le SHA-256 exact du bundle figé.
    - Sanctuarise automatiquement l'article et inscrit le scellement dans le journal d'audit chaîné.
    """
    settings = get_settings()
    with get_db_connection() as conn:
        art = conn.execute(
            """
            SELECT id, guid_hash, canonical_hash, title, title_fr, url, original_resolved_url,
                   source_name, published_at, created_at, summary, content_clean, content_fr,
                   image_url, local_image_path, engine, reliability_score, analyst_note,
                   sdat_rubrique, detected_entities_json, geo_mentions_json, exif_metadata_json
            FROM articles WHERE id = ?
            """,
            (article_id,),
        ).fetchone()
        if not art:
            raise ValueError(f"Article #{article_id} introuvable.")

        if case_id is not None:
            c_exists = conn.execute("SELECT id FROM case_files WHERE id = ?", (case_id,)).fetchone()
            if not c_exists:
                raise ValueError(f"Dossier #{case_id} introuvable.")

        tags = [
            dict(r)
            for r in conn.execute(
                """
                SELECT t.name, t.color
                FROM article_tags at JOIN tags t ON t.id = at.tag_id
                WHERE at.article_id = ?
                """,
                (article_id,),
            ).fetchall()
        ]

    iocs = get_article_iocs_sync(article_id)

    # Empreinte SHA-256 du média associé (local prioritaire, sinon téléchargement best-effort)
    media_sha256 = ""
    media_size = 0
    local_rel = (art["local_image_path"] or "").strip()
    if local_rel:
        base_media = Path(settings.media_dir).resolve()
        cand = (base_media / Path(local_rel).name).resolve()
        if str(cand).startswith(str(base_media)) and cand.is_file():
            raw_m = cand.read_bytes()
            media_sha256 = hashlib.sha256(raw_m).hexdigest()
            media_size = len(raw_m)
    elif (art["image_url"] or "").startswith(("http://", "https://")):
        try:
            res = await safe_fetch(art["image_url"], timeout=8.0, max_bytes=4 * 1024 * 1024, use_curl_fallback=False)
            if res.status_code == 200 and res.content:
                media_sha256 = hashlib.sha256(res.content).hexdigest()
                media_size = len(res.content)
        except Exception:
            pass

    sealed_at = utc_now_iso()
    seal_code = f"SEAL-{datetime.now(timezone.utc).strftime('%Y%m%d')}-{secrets.token_hex(3).upper()}"
    ev_dir = _ensure_evidence_dir()

    # Capture best-effort du HTML brut de la page d'origine (preuve avant modification/suppression)
    raw_html_sha256 = ""
    raw_html_bytes = 0
    raw_html_filename = ""
    src_url = (art["original_resolved_url"] or art["url"] or "").strip()
    if src_url.startswith(("http://", "https://")):
        try:
            hres = await safe_fetch(src_url, timeout=8.0, max_bytes=1500 * 1024, use_curl_fallback=False)
            if hres.status_code == 200 and hres.content and b"<" in hres.content[:400]:
                raw_html_sha256 = hashlib.sha256(hres.content).hexdigest()
                raw_html_bytes = len(hres.content)
                raw_html_filename = f"{seal_code}.html"
                (ev_dir / raw_html_filename).write_bytes(hres.content)
        except Exception:
            pass

    exif_parsed: Any = None
    if art["exif_metadata_json"]:
        try:
            exif_parsed = json.loads(art["exif_metadata_json"])
        except Exception:
            exif_parsed = None

    bundle = {
        "schema": "openveille-evidence-bundle/v2",
        "seal_code": seal_code,
        "sealed_at_utc": sealed_at,
        "sealed_by": actor,
        "sealed_role": role,
        "case_id": case_id,
        "seal_note": (note or "").strip()[:500],
        "article": {
            "id": int(art["id"]),
            "guid_hash": art["guid_hash"],
            "title": art["title"],
            "title_fr": art["title_fr"],
            "url": art["url"],
            "original_resolved_url": art["original_resolved_url"],
            "source_name": art["source_name"],
            "engine": art["engine"],
            "published_at": art["published_at"],
            "created_at": art["created_at"],
            "summary": art["summary"],
            "content_clean": art["content_clean"],
            "content_fr": art["content_fr"],
            "reliability_score": art["reliability_score"],
            "sdat_rubrique": art["sdat_rubrique"],
            "analyst_note": art["analyst_note"],
        },
        "media": {
            "image_url": art["image_url"] or "",
            "local_image_path": art["local_image_path"] or "",
            "media_sha256": media_sha256,
            "media_size_bytes": media_size,
        },
        "raw_html_snapshot": {
            "filename": raw_html_filename,
            "sha256": raw_html_sha256,
            "size_bytes": raw_html_bytes,
        },
        "tags": tags,
        "iocs": iocs,
        "exif_report": exif_parsed,
    }

    bundle_bytes = json.dumps(bundle, ensure_ascii=False, sort_keys=True, indent=2).encode("utf-8")
    bundle_sha256 = hashlib.sha256(bundle_bytes).hexdigest()

    bundle_file = ev_dir / f"{seal_code}.json"
    bundle_file.write_bytes(bundle_bytes)

    meta_summary = {
        "seal_note": (note or "").strip()[:300],
        "ioc_count": len(iocs),
        "has_exif": bool(exif_parsed and exif_parsed.get("has_exif")),
        "has_raw_html": bool(raw_html_sha256),
        "raw_html_sha256": raw_html_sha256,
        "reliability_score": art["reliability_score"] or "",
    }

    with get_db_connection() as conn:
        cur = conn.execute(
            """
            INSERT INTO evidence_seals (
                seal_code, article_id, case_id, title, source_name, source_url,
                captured_by, bundle_path, bundle_sha256, media_sha256,
                file_size_bytes, metadata_json, created_at
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                seal_code,
                article_id,
                case_id,
                (art["title_fr"] or art["title"] or "")[:280],
                (art["source_name"] or "")[:120],
                (art["url"] or "")[:500],
                actor[:80],
                str(bundle_file),
                bundle_sha256,
                media_sha256,
                len(bundle_bytes),
                json.dumps(meta_summary, ensure_ascii=False),
                sealed_at,
            ),
        )
        seal_id = int(cur.lastrowid)
        # Sanctuariser l'article et le rattacher au dossier si spécifié
        conn.execute(
            "UPDATE articles SET is_sanctuarized = 1, sanctuarized_at = COALESCE(sanctuarized_at, ?) WHERE id = ?",
            (sealed_at, article_id),
        )
        if case_id is not None:
            conn.execute(
                "INSERT OR IGNORE INTO case_articles (case_id, article_id, added_by, analyst_comment, added_at) VALUES (?, ?, ?, ?, ?)",
                (case_id, article_id, actor, f"Scellé probatoire {seal_code}", sealed_at),
            )
        conn.commit()

    record_audit_event(
        actor=actor,
        role=role,
        action="evidence_sealed",
        target_type="evidence_seal",
        target_id=seal_id,
        detail=f"{seal_code} | art#{article_id} | sha256={bundle_sha256[:16]}",
    )

    return {
        "id": seal_id,
        "seal_code": seal_code,
        "article_id": article_id,
        "case_id": case_id,
        "title": (art["title_fr"] or art["title"] or "")[:280],
        "source_name": art["source_name"] or "",
        "source_url": art["url"] or "",
        "captured_by": actor,
        "bundle_sha256": bundle_sha256,
        "media_sha256": media_sha256,
        "file_size_bytes": len(bundle_bytes),
        "metadata": meta_summary,
        "created_at": sealed_at,
    }


def list_evidence_seals_sync(case_id: Optional[int] = None, limit: int = 100) -> List[Dict[str, Any]]:
    lim = max(1, min(limit, 300))
    with get_db_connection() as conn:
        if case_id is not None:
            rows = conn.execute(
                """
                SELECT id, seal_code, article_id, case_id, title, source_name, source_url,
                       captured_by, bundle_path, bundle_sha256, media_sha256,
                       file_size_bytes, metadata_json, created_at
                FROM evidence_seals
                WHERE case_id = ?
                ORDER BY created_at DESC, id DESC
                LIMIT ?
                """,
                (case_id, lim),
            ).fetchall()
        else:
            rows = conn.execute(
                """
                SELECT id, seal_code, article_id, case_id, title, source_name, source_url,
                       captured_by, bundle_path, bundle_sha256, media_sha256,
                       file_size_bytes, metadata_json, created_at
                FROM evidence_seals
                ORDER BY created_at DESC, id DESC
                LIMIT ?
                """,
                (lim,),
            ).fetchall()

    out: List[Dict[str, Any]] = []
    for r in rows:
        it = dict(r)
        try:
            it["metadata"] = json.loads(it.get("metadata_json") or "{}")
        except Exception:
            it["metadata"] = {}
        # Ne pas exposer le chemin système complet inutilement ; fournir seulement le nom du fichier
        it["bundle_filename"] = os.path.basename(it.get("bundle_path") or "")
        it.pop("bundle_path", None)
        out.append(it)
    return out


def verify_evidence_seal_sync(seal_id: int) -> Dict[str, Any]:
    """Vérifie l'intégrité cryptographique SHA-256 d'un scellé probatoire sur disque."""
    with get_db_connection() as conn:
        row = conn.execute(
            """
            SELECT id, seal_code, article_id, case_id, title, source_name, source_url,
                   captured_by, bundle_path, bundle_sha256, media_sha256,
                   file_size_bytes, metadata_json, created_at
            FROM evidence_seals WHERE id = ?
            """,
            (seal_id,),
        ).fetchone()
    if not row:
        raise ValueError(f"Scellé #{seal_id} introuvable.")

    ev_root = _ensure_evidence_dir()
    bundle_path = Path(row["bundle_path"]).resolve()
    expected = str(row["bundle_sha256"] or "")
    now_iso = utc_now_iso()

    if not str(bundle_path).startswith(str(ev_root)):
        return {
            "valid": False,
            "seal_id": seal_id,
            "seal_code": row["seal_code"],
            "expected_sha256": expected,
            "actual_sha256": "",
            "file_exists": False,
            "file_size_bytes": 0,
            "verified_at": now_iso,
            "reason": "Chemin de scellé hors du coffre EVIDENCE_DIR.",
        }

    if not bundle_path.is_file():
        return {
            "valid": False,
            "seal_id": seal_id,
            "seal_code": row["seal_code"],
            "expected_sha256": expected,
            "actual_sha256": "",
            "file_exists": False,
            "file_size_bytes": 0,
            "verified_at": now_iso,
            "reason": "Fichier scellé introuvable sur le disque.",
        }

    raw = bundle_path.read_bytes()
    actual = hashlib.sha256(raw).hexdigest()
    ok = hmac.compare_digest(actual, expected)
    return {
        "valid": ok,
        "seal_id": seal_id,
        "seal_code": row["seal_code"],
        "expected_sha256": expected,
        "actual_sha256": actual,
        "file_exists": True,
        "file_size_bytes": len(raw),
        "verified_at": now_iso,
        "reason": "Intégrité SHA-256 confirmée — aucune altération détectée." if ok else "ALERTE : L'empreinte SHA-256 du fichier ne correspond plus au scellé enregistré !",
    }


def render_evidence_certificate_html(seal_id: int) -> str:
    """Génère un certificat probatoire A4 imprimable (HTML strictement échappé)."""
    verif = verify_evidence_seal_sync(seal_id)
    with get_db_connection() as conn:
        row = conn.execute(
            """
            SELECT id, seal_code, article_id, case_id, title, source_name, source_url,
                   captured_by, bundle_path, bundle_sha256, media_sha256,
                   file_size_bytes, metadata_json, created_at
            FROM evidence_seals WHERE id = ?
            """,
            (seal_id,),
        ).fetchone()
    if not row:
        raise ValueError(f"Scellé #{seal_id} introuvable.")

    bundle_data: Dict[str, Any] = {}
    try:
        p = Path(row["bundle_path"]).resolve()
        if p.is_file():
            bundle_data = json.loads(p.read_text(encoding="utf-8"))
    except Exception:
        bundle_data = {}

    e = html.escape
    status_badge = (
        '<span style="background:#065f46;color:#ecfdf5;padding:4px 10px;border-radius:4px;font-weight:700;">INTÈGRE (SHA-256 VALIDE)</span>'
        if verif["valid"]
        else '<span style="background:#991b1b;color:#fef2f2;padding:4px 10px;border-radius:4px;font-weight:700;">ALTÉRATION DÉTECTÉE</span>'
    )

    dt_utc = _parse_iso_dt(row["created_at"])
    dt_eat = (dt_utc + timedelta(hours=3)).strftime("%d/%m/%Y à %H:%M:%S EAT (UTC+3)") if dt_utc else row["created_at"]

    iocs = bundle_data.get("iocs") or []
    ioc_rows = "".join(
        f"<tr><td><code>{e(str(i.get('ioc_type', '')))}</code></td>"
        f"<td><code>{e(str(i.get('value_defanged', '')))}</code></td>"
        f"<td>{e(str(i.get('confidence', '')))}</td></tr>"
        for i in iocs[:30]
    ) or "<tr><td colspan='3' style='color:#64748b;'>Aucun IOC extrait dans cette pièce.</td></tr>"

    art = bundle_data.get("article") or {}
    excerpt = (art.get("content_fr") or art.get("content_clean") or art.get("summary") or "")[:1800]
    note = bundle_data.get("seal_note") or ""

    return f"""<!DOCTYPE html>
<html lang="fr">
<head>
<meta charset="utf-8" />
<title>Certificat de Scellement Probatoire — {e(row['seal_code'])}</title>
<style>
  @page {{ size: A4; margin: 16mm; }}
  body {{ font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif; color: #0f172a; line-height: 1.45; margin: 0; padding: 24px; background: #fff; }}
  .header {{ border-bottom: 3px solid #0f172a; padding-bottom: 12px; margin-bottom: 18px; display: flex; justify-content: space-between; align-items: flex-start; }}
  .org {{ font-size: 11px; text-transform: uppercase; letter-spacing: 0.08em; color: #475569; font-weight: 700; }}
  h1 {{ margin: 4px 0 0; font-size: 20px; }}
  .box {{ border: 1px solid #cbd5e1; border-radius: 6px; padding: 12px 14px; margin-bottom: 14px; background: #f8fafc; }}
  .label {{ font-size: 10px; text-transform: uppercase; color: #64748b; font-weight: 700; letter-spacing: 0.06em; }}
  .hash {{ font-family: ui-monospace, SFMono-Regular, Menlo, monospace; font-size: 11.5px; word-break: break-all; background: #0f172a; color: #38bdf8; padding: 8px 10px; border-radius: 4px; margin-top: 4px; }}
  table {{ width: 100%; border-collapse: collapse; font-size: 12px; margin-top: 6px; }}
  th, td {{ border: 1px solid #cbd5e1; padding: 6px 8px; text-align: left; vertical-align: top; }}
  th {{ background: #e2e8f0; font-size: 11px; text-transform: uppercase; }}
  .excerpt {{ white-space: pre-wrap; font-size: 12px; border: 1px solid #e2e8f0; padding: 10px; border-radius: 4px; background: #fff; max-height: 360px; overflow: hidden; }}
  .footer {{ margin-top: 22px; padding-top: 10px; border-top: 1px solid #cbd5e1; font-size: 10px; color: #64748b; display: flex; justify-content: space-between; }}
  @media print {{ .no-print {{ display: none; }} body {{ padding: 0; }} }}
</style>
</head>
<body>
  <div class="no-print" style="margin-bottom:14px;text-align:right;">
    <button onclick="window.print()" style="background:#0f172a;color:#fff;border:none;padding:8px 14px;border-radius:6px;cursor:pointer;font-weight:600;">Imprimer / Enregistrer en PDF</button>
  </div>
  <div class="header">
    <div>
      <div class="org">Police Nationale de Djibouti — SDAT · Cellule Cyber &amp; Veille Numérique</div>
      <h1>Certificat de Scellement Probatoire OSINT</h1>
      <div style="font-size:12px;color:#334155;margin-top:4px;">Référence : <strong>{e(row['seal_code'])}</strong> · Scellé le {e(dt_eat)}</div>
    </div>
    <div style="text-align:right;">{status_badge}</div>
  </div>

  <div class="box">
    <div class="label">Empreinte cryptographique SHA-256 du dossier scellé ({int(row['file_size_bytes'])} octets)</div>
    <div class="hash">{e(row['bundle_sha256'])}</div>
    {f'<div class="label" style="margin-top:10px;">Empreinte SHA-256 du média associé</div><div class="hash">{e(row["media_sha256"])}</div>' if row['media_sha256'] else ''}
  </div>

  <table>
    <tr><th style="width:26%;">Intitulé de la pièce</th><td><strong>{e(row['title'])}</strong></td></tr>
    <tr><th>Source / Média</th><td>{e(row['source_name'])}</td></tr>
    <tr><th>URL d'origine</th><td style="word-break:break-all;">{e(row['source_url'])}</td></tr>
    <tr><th>Opérateur SDAT</th><td>{e(row['captured_by'])}</td></tr>
    <tr><th>Horodatage UTC</th><td>{e(row['created_at'])} (vérifié le {e(verif['verified_at'])})</td></tr>
    {f'<tr><th>Note de scellement</th><td>{e(note)}</td></tr>' if note else ''}
  </table>

  <h3 style="margin:16px 0 6px;font-size:14px;">Indicateurs techniques (IOC défangés)</h3>
  <table>
    <thead><tr><th>Type</th><th>Valeur défangée</th><th>Confiance</th></tr></thead>
    <tbody>{ioc_rows}</tbody>
  </table>

  <h3 style="margin:16px 0 6px;font-size:14px;">Contenu figé (extrait)</h3>
  <div class="excerpt">{e(excerpt)}</div>

  <div class="footer">
    <span>OpenVeille V7 — Pack Cyber SDAT (Hors-ligne &amp; Souverain)</span>
    <span>Vérification : {e(verif['reason'])}</span>
  </div>
</body>
</html>"""
