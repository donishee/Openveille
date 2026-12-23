"""
Moteur de Production de la Revue de Presse Officielle SDAT (OpenVeille V6).
Améliorations V6 :
- Rendu HTML A4 via de vrais templates Jinja2 (`autoescape=True`) -> 0 faille XSS, 0 `&bull;` échappé, CSS propre
- Bouton Word sur aperçu d'archive pointant correctement vers `/api/bulletin/archives/{id}/docx`
- Filtrage strict `is_bookmarked = 1` (les articles désétoilés quittent immédiatement la revue)
- Cotation OTAN STANAG 2022 unifiée (`A1..F6`)
- Vérificateur Qualité pré-export (`evaluate_bulletin_quality`)
- Comparateur d'éditions archivées (`compare_archived_bulletins`)
- Export Word `.docx` amélioré : ordre cohérent sommaire/corps, hauteur d'image bornée, liens propres
"""

import io
import json
import logging
import os
import re
import urllib.parse
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from docx import Document
from docx.enum.table import WD_TABLE_ALIGNMENT
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml import OxmlElement, parse_xml
from docx.oxml.ns import nsdecls, qn
from docx.shared import Inches, Pt, RGBColor
from jinja2 import Environment, FileSystemLoader, select_autoescape
from PIL import Image

from app.core.config import get_settings
from app.core.security import normalize_nato_score, sanitize_hex_color, sanitize_safe_href
from app.database import get_db_connection, utc_offset_iso
from app.services.clustering import extract_semantic_tokens

logger = logging.getLogger("openveille.bulletin")

TEMPLATES_DIR = Path(__file__).resolve().parent / "templates"
_jinja_env = Environment(
    loader=FileSystemLoader(str(TEMPLATES_DIR)),
    autoescape=select_autoescape(["html", "xml"]),
)

SDAT_RUBRIQUES: List[str] = [
    "I. SITUATION SÉCURITAIRE & OPÉRATIONS",
    "II. CORRIDOR MER ROUGE & SÉCURITÉ MARITIME",
    "III. DIPLOMATIE, IGAD & RELATIONS BILATÉRALES",
    "IV. ÉCONOMIE, PORTS & INFRASTRUCTURES STRATÉGIQUES",
    "V. VEILLE RÉGIONALE & SIGNAUX FAIBLES",
]

SDAT_RUBRIQUES_SHORT: Dict[str, str] = {
    SDAT_RUBRIQUES[0]: "I. Sécurité & Opérations",
    SDAT_RUBRIQUES[1]: "II. Mer Rouge & Corridor",
    SDAT_RUBRIQUES[2]: "III. Diplomatie & IGAD",
    SDAT_RUBRIQUES[3]: "IV. Économie & Ports",
    SDAT_RUBRIQUES[4]: "V. Veille & Signaux Faibles",
}

NATO_SOURCE_CODES = {
    "A": "A — Source complètement fiable",
    "B": "B — Source habituellement fiable",
    "C": "C — Source assez fiable",
    "D": "D — Source habituellement peu fiable",
    "E": "E — Source non fiable",
    "F": "F — Fiabilité non évaluable",
}

NATO_INFO_CODES = {
    "1": "1 — Information confirmée",
    "2": "2 — Information probablement vraie",
    "3": "3 — Information possiblement vraie",
    "4": "4 — Information douteuse",
    "5": "5 — Information improbable",
    "6": "6 — Véracité non évaluable",
}


def format_edition_label(edition: str) -> str:
    """Corrige les libellés d'édition SDAT (Revue de Mi-Journée 12h & Revue de la Soirée)."""
    key = (edition or "Mi-Journée").strip().lower()
    mapping = {
        "matin": "Édition Matinale",
        "matinée": "Édition Matinale",
        "matinale": "Édition Matinale",
        "midi": "Édition de Mi-Journée (12h)",
        "mi-journée": "Édition de Mi-Journée (12h)",
        "soir": "Édition de la Soirée",
        "soirée": "Édition de la Soirée",
        "flash": "Édition Spéciale Flash",
        "spéciale": "Édition Spéciale",
        "speciale": "Édition Spéciale",
        "hebdo": "Synthèse Hebdomadaire",
    }
    return mapping.get(key, f"Édition {edition.strip()}")


def auto_classify_rubrique(title: str, content: str = "", keyword_term: str = "") -> str:
    """Détermine automatiquement la rubrique SDAT la plus pertinente."""
    text = f"{title or ''} {keyword_term or ''} {(content or '')[:500]}".lower()
    if any(k in text for k in ("al-shabaab", "al-chabab", "attentat", "frappe", "attaque", "terroris", "armée", "militaire", "combats", "fano", "tplf", "ola", "embuscade", "raid", "missile", "drone", "aqpa")):
        return SDAT_RUBRIQUES[0]
    if any(k in text for k in ("bab-el-mandeb", "mer rouge", "red sea", "houthi", "ansar allah", "aspides", "golfe d'aden", "hodeïda", "hodeidah")):
        return SDAT_RUBRIQUES[1]
    if any(k in text for k in ("igad", "union africaine", "african union", "diplomat", "sommet", "ministre", "président", "accord", "ambassade", "onu", "aussom", "guelleh", "abiy", "afwerki")):
        return SDAT_RUBRIQUES[2]
    if any(k in text for k in ("port", "doraleh", "berbera", "assab", "damerjog", "dpfza", "sgtd", "économie", "fmi", "commerce", "rail", "corridor", "gerd", "énergie", "banque")):
        return SDAT_RUBRIQUES[3]
    return SDAT_RUBRIQUES[4]


def decode_nato_score(code: Optional[str]) -> Optional[Dict[str, str]]:
    clean = normalize_nato_score(code)
    if len(clean) != 2:
        return None
    return {
        "code": clean,
        "source_desc": NATO_SOURCE_CODES.get(clean[0], clean[0]),
        "info_desc": NATO_INFO_CODES.get(clean[1], clean[1]),
    }


def _format_published_display(iso_str: str) -> str:
    if not iso_str:
        return ""
    try:
        dt = datetime.fromisoformat(iso_str.replace("Z", "+00:00"))
        return dt.strftime("%d/%m/%Y à %H:%M UTC")
    except Exception:
        return iso_str[:16]


def _resolve_local_jpeg_abs_path(local_image_path: Optional[str]) -> Optional[str]:
    if not local_image_path:
        return None
    fname = os.path.basename(local_image_path)
    abs_path = os.path.join(get_settings().media_dir, fname)
    if os.path.isfile(abs_path) and os.path.getsize(abs_path) > 500:
        return abs_path
    return None


def get_starred_articles_for_bulletin(
    period_filter: str = "all",
    included_only: bool = False,
    validated_only: bool = False,
) -> List[Dict[str, Any]]:
    """
    Récupère les dépêches étoilées (`is_bookmarked = 1`) pour la Revue de Presse SDAT.
    Corrige définitivement le bug V5 des articles désétoilés restant coincés dans le bulletin,
    et utilise des bornes ISO-8601 UTC homogènes.
    """
    clauses = ["a.is_bookmarked = 1"]
    params: List[Any] = []

    pf = (period_filter or "all").lower()
    if pf == "12h":
        clauses.append("a.published_at >= ?")
        params.append(utc_offset_iso(hours=12))
    elif pf == "24h":
        clauses.append("a.published_at >= ?")
        params.append(utc_offset_iso(hours=24))
    elif pf == "48h":
        clauses.append("a.published_at >= ?")
        params.append(utc_offset_iso(hours=48))
    elif pf == "7d":
        clauses.append("a.published_at >= ?")
        params.append(utc_offset_iso(days=7))

    if included_only:
        clauses.append("COALESCE(a.bulletin_included, 1) = 1")
    if validated_only:
        clauses.append("a.workflow_status = 'validated'")

    where_sql = " AND ".join(clauses)

    with get_db_connection() as conn:
        rows = conn.execute(
            f"""
            SELECT a.id, a.title, a.title_fr, a.url, a.source_name, a.published_at,
                   a.summary, a.content_clean, a.content_fr, a.image_url, a.local_image_path,
                   a.is_sanctuarized, a.translation_status, a.keyword_term, a.engine,
                   a.sdat_rubrique, a.bulletin_order, a.analyst_note, a.reliability_score,
                   a.bulletin_title_override, a.bulletin_summary_override,
                   COALESCE(a.bulletin_included, 1) AS bulletin_included,
                   a.detected_entities_json, a.ai_cluster_id, a.ai_summary,
                   COALESCE(a.workflow_status, 'raw') AS workflow_status,
                   COALESCE(a.proposed_by, '') AS proposed_by,
                   COALESCE(a.validated_by, '') AS validated_by,
                   COALESCE(a.image_recycled_flag, 0) AS image_recycled_flag
            FROM articles a
            WHERE {where_sql}
            ORDER BY COALESCE(a.bulletin_order, 0) ASC, a.published_at DESC
            """,
            params,
        ).fetchall()

        art_ids = [r["id"] for r in rows]
        tags_by_art: Dict[int, List[Dict[str, Any]]] = {}
        if art_ids:
            ph = ",".join("?" for _ in art_ids)
            t_rows = conn.execute(
                f"""
                SELECT at.article_id, t.name, t.color
                FROM article_tags at
                JOIN tags t ON at.tag_id = t.id
                WHERE at.article_id IN ({ph})
                """,
                art_ids,
            ).fetchall()
            for tr in t_rows:
                tags_by_art.setdefault(tr["article_id"], []).append({"name": tr["name"], "color": tr["color"]})

    articles: List[Dict[str, Any]] = []
    for r in rows:
        art = dict(r)
        display_title = (art.get("bulletin_title_override") or art.get("title_fr") or art.get("title") or "").strip()
        raw_body = (
            art.get("bulletin_summary_override")
            or art.get("content_fr")
            or art.get("content_clean")
            or art.get("summary")
            or ""
        ).strip()

        rubrique = art.get("sdat_rubrique")
        if rubrique not in SDAT_RUBRIQUES:
            rubrique = auto_classify_rubrique(display_title, raw_body, art.get("keyword_term") or "")

        nato = normalize_nato_score(art.get("reliability_score"))
        tags = tags_by_art.get(art["id"], [])
        tag_names_lower = {t["name"].lower() for t in tags}
        has_local_jpeg = _resolve_local_jpeg_abs_path(art.get("local_image_path")) is not None

        art["display_title"] = display_title
        art["display_content"] = raw_body
        art["sdat_rubrique"] = rubrique
        art["sdat_rubrique_short"] = SDAT_RUBRIQUES_SHORT.get(rubrique, rubrique)
        art["reliability_score"] = nato
        art["tags"] = tags
        art["is_priority"] = bool(
            {"prioritaire", "sécurité & défense", "sécurité maritime"}.intersection(tag_names_lower)
        )
        art["has_fulltext"] = len((art.get("content_clean") or art.get("content_fr") or "").strip()) >= 280
        art["is_translated"] = art.get("translation_status") in ("completed", "french_native")
        art["was_translated"] = art.get("translation_status") == "completed"
        art["has_local_jpeg"] = has_local_jpeg
        art["image_recycled_flag"] = bool(art.get("image_recycled_flag"))
        art["published_display"] = _format_published_display(art.get("published_at") or "")
        art["safe_url"] = sanitize_safe_href(art.get("url"))
        art["source_domain"] = urllib.parse.urlparse(art["safe_url"]).netloc or art.get("source_name") or ""
        art["corroboration_sources"] = []
        art["duplicate_warning"] = False
        articles.append(art)

    # Détection de doublons / corroboration au sein de la sélection (tokens pré-calculés une seule fois)
    token_sets = [extract_semantic_tokens(a["display_title"]) for a in articles]
    for i, a1 in enumerate(articles):
        for j, a2 in enumerate(articles):
            if i == j:
                continue
            same_cluster = bool(a1.get("ai_cluster_id") and a1["ai_cluster_id"] == a2.get("ai_cluster_id"))
            overlap = len(token_sets[i].intersection(token_sets[j]))
            if same_cluster or overlap >= 3:
                a1["duplicate_warning"] = True
                src2 = a2.get("source_name") or ""
                if src2 and src2 != a1.get("source_name") and src2 not in a1["corroboration_sources"]:
                    a1["corroboration_sources"].append(src2)

    return articles


def _group_and_number_articles(articles_input: List[Dict[str, Any]], density_mode: str = "complet") -> Tuple[List[Dict[str, Any]], List[Tuple[str, List[Dict[str, Any]]]]]:
    """
    Regroupe les dépêches selon l'ordre officiel des 5 `SDAT_RUBRIQUES` et assigne un numéro
    séquentiel unique (`seq_num`) identique entre le Sommaire et le Corps (sans muter l'entrée).
    """
    max_paras = 2 if density_mode == "executif" else 6
    by_rubrique: Dict[str, List[Dict[str, Any]]] = {r: [] for r in SDAT_RUBRIQUES}

    for raw in articles_input:
        art = dict(raw)
        rub = art.get("sdat_rubrique")
        if rub not in by_rubrique:
            rub = auto_classify_rubrique(art.get("display_title") or art.get("title") or "")
            art["sdat_rubrique"] = rub
        art["sdat_rubrique_short"] = SDAT_RUBRIQUES_SHORT.get(rub, rub)

        body = (art.get("display_content") or art.get("content_fr") or art.get("content_clean") or art.get("summary") or "").strip()
        paras = [p.strip() for p in re.split(r"\n+", body) if p.strip()]
        art["body_paragraphs"] = paras[:max_paras]
        art["truncated_body"] = len(paras) > max_paras

        # Image HTML : priorité JPEG local validé, sinon image distante sûre
        if _resolve_local_jpeg_abs_path(art.get("local_image_path")):
            art["resolved_img_src"] = art["local_image_path"]
        else:
            cand = sanitize_safe_href(art.get("image_url"))
            art["resolved_img_src"] = cand if cand != "#" else ""

        art["safe_url"] = sanitize_safe_href(art.get("url"))
        art["source_domain"] = urllib.parse.urlparse(art["safe_url"]).netloc or art.get("source_name") or ""
        art["published_display"] = art.get("published_display") or _format_published_display(art.get("published_at") or "")
        art["reliability_score"] = normalize_nato_score(art.get("reliability_score"))
        by_rubrique[rub].append(art)

    ordered: List[Dict[str, Any]] = []
    grouped: List[Tuple[str, List[Dict[str, Any]]]] = []
    seq = 1
    for rub in SDAT_RUBRIQUES:
        items = by_rubrique[rub]
        if not items:
            continue
        for it in items:
            it["seq_num"] = seq
            seq += 1
            ordered.append(it)
        grouped.append((rub, items))

    return ordered, grouped


def evaluate_bulletin_quality(period_filter: str = "all", validated_only: bool = False) -> Dict[str, Any]:
    """
    Vérificateur Qualité pré-export (Quality Gate SDAT V6.1).
    Identifie avant clôture/archivage les anomalies corrigeables en 1 clic et le taux de validation Chef de Service.
    """
    articles = get_starred_articles_for_bulletin(
        period_filter=period_filter, included_only=True, validated_only=validated_only
    )
    total = len(articles)
    if total == 0:
        return {
            "total_included": 0,
            "validated_count": 0,
            "readiness_score": 0,
            "status": "empty",
            "checks": [
                {"code": "EMPTY_SELECTION", "severity": "error", "message": "Aucune dépêche incluse dans la revue de presse.", "article_ids": []}
            ],
            "rubriques_coverage": {r: 0 for r in SDAT_RUBRIQUES},
        }

    missing_fulltext = [a["id"] for a in articles if not a["has_fulltext"]]
    missing_translation = [a["id"] for a in articles if not a["is_translated"]]
    missing_jpeg = [a["id"] for a in articles if not a["has_local_jpeg"] and a.get("image_url")]
    missing_nato = [a["id"] for a in articles if not a["reliability_score"]]
    missing_note = [a["id"] for a in articles if not (a.get("analyst_note") or "").strip()]
    duplicates = [a["id"] for a in articles if a["duplicate_warning"]]
    recycled_images = [a["id"] for a in articles if bool(a.get("image_recycled_flag"))]
    unvalidated = [a["id"] for a in articles if a.get("workflow_status") != "validated"]
    validated_count = total - len(unvalidated)

    checks: List[Dict[str, Any]] = []
    penalty = 0

    if missing_translation:
        penalty += min(30, 10 * len(missing_translation))
        checks.append({
            "code": "MISSING_TRANSLATION",
            "severity": "error",
            "message": f"{len(missing_translation)} dépêche(s) non encore traduite(s) en français.",
            "article_ids": missing_translation,
        })
    if missing_fulltext:
        penalty += min(25, 6 * len(missing_fulltext))
        checks.append({
            "code": "MISSING_FULLTEXT",
            "severity": "warning",
            "message": f"{len(missing_fulltext)} dépêche(s) au texte tronqué (< 280 car.). Lancez 'Préparer tout'.",
            "article_ids": missing_fulltext,
        })
    if missing_jpeg:
        penalty += min(15, 4 * len(missing_jpeg))
        checks.append({
            "code": "MISSING_LOCAL_JPEG",
            "severity": "warning",
            "message": f"{len(missing_jpeg)} illustration(s) non sanctuarisée(s) localement pour l'export Word.",
            "article_ids": missing_jpeg,
        })
    if duplicates:
        penalty += min(15, 5 * len(duplicates))
        checks.append({
            "code": "POTENTIAL_DUPLICATES",
            "severity": "warning",
            "message": f"{len(duplicates)} dépêche(s) couvrent un même événement (vérifiez la redondance ou gardez comme corroboration).",
            "article_ids": duplicates,
        })
    if recycled_images:
        penalty += min(20, 8 * len(recycled_images))
        checks.append({
            "code": "RECYCLED_IMAGE",
            "severity": "warning",
            "message": f"{len(recycled_images)} dépêche(s) porte(nt) une image potentiellement recyclée (déjà parue >= 7 jours plus tôt — vérifiez avant diffusion).",
            "article_ids": recycled_images,
        })
    if missing_nato:
        penalty += min(15, 3 * len(missing_nato))
        checks.append({
            "code": "MISSING_NATO_RATING",
            "severity": "info",
            "message": f"{len(missing_nato)} dépêche(s) sans cotation OTAN (STANAG 2022).",
            "article_ids": missing_nato,
        })
    if missing_note:
        checks.append({
            "code": "MISSING_ANALYST_NOTE",
            "severity": "info",
            "message": f"{len(missing_note)} dépêche(s) sans note / analyse SDAT.",
            "article_ids": missing_note,
        })
    # Le contrôle de validation hiérarchique n'est pertinent qu'en mode multi-rôles (SDAT_CHIEF_PIN actif)
    chief_pin_active = bool((get_settings().sdat_chief_pin or "").strip())
    if chief_pin_active and unvalidated and not validated_only:
        checks.append({
            "code": "PENDING_CHIEF_VALIDATION",
            "severity": "info",
            "message": f"{validated_count}/{total} dépêche(s) validée(s) par le Chef de Service ({len(unvalidated)} en attente).",
            "article_ids": unvalidated,
        })

    score = max(0, 100 - penalty)
    status = "ready" if score >= 80 and not missing_translation else ("warning" if score >= 50 else "needs_work")
    coverage = Counter(a["sdat_rubrique"] for a in articles)

    return {
        "total_included": total,
        "validated_count": validated_count,
        "readiness_score": score,
        "status": status,
        "checks": checks,
        "rubriques_coverage": {r: coverage.get(r, 0) for r in SDAT_RUBRIQUES},
    }


def render_sdat_bulletin_html(
    edition: str = "Matinée",
    period_filter: str = "all",
    density_mode: str = "complet",
    chief_note: str = "",
    articles_override: Optional[List[Dict[str, Any]]] = None,
    ref_code_override: Optional[str] = None,
    edition_date_override: Optional[str] = None,
    archive_id: Optional[int] = None,
    validated_only: bool = False,
) -> str:
    """Rend l'aperçu A4 imprimable via le template Jinja2 autoescape `bulletin_a4.html`."""
    articles_raw = (
        articles_override
        if articles_override is not None
        else get_starred_articles_for_bulletin(period_filter=period_filter, included_only=True, validated_only=validated_only)
    )
    ordered, grouped = _group_and_number_articles(articles_raw, density_mode=density_mode)
    priority_alerts = [a for a in ordered if a.get("is_priority")]

    now_utc = datetime.now(timezone.utc)
    date_str = edition_date_override or now_utc.strftime("%d/%m/%Y")
    code_ref = ref_code_override or f"SDAT-{now_utc.strftime('%Y%m%d')}-{edition[:3].upper()}"

    if archive_id is not None:
        docx_download_url = f"/api/bulletin/archives/{int(archive_id)}/docx"
    else:
        qs_params = {"edition": edition, "density": density_mode, "period": period_filter}
        if validated_only:
            qs_params["validated_only"] = "true"
        qs = urllib.parse.urlencode(qs_params)
        docx_download_url = f"/api/bulletin/export/docx?{qs}"

    tpl = _jinja_env.get_template("bulletin_a4.html")
    return tpl.render(
        edition_label=format_edition_label(edition),
        date_str=date_str,
        code_ref=code_ref,
        total_articles=len(ordered),
        chief_note=(chief_note or "").strip(),
        priority_alerts=priority_alerts,
        ordered_articles=ordered,
        grouped_rubriques=grouped,
        density_mode=density_mode,
        docx_download_url=docx_download_url,
        is_archive=archive_id is not None,
        generated_at=now_utc.strftime("%d/%m/%Y %H:%M"),
    )


def render_archived_bulletin_html(edition_id: int) -> Optional[str]:
    """Rend l'aperçu A4 d'une édition archivée (retourne None si introuvable pour renvoyer HTTP 404)."""
    from app.database import get_archived_bulletin_by_id

    archive = get_archived_bulletin_by_id(edition_id)
    if not archive:
        return None
    try:
        snapshot = json.loads(archive.get("snapshot_json") or "[]")
    except Exception:
        snapshot = []

    return render_sdat_bulletin_html(
        edition=archive.get("edition") or "Matinée",
        period_filter=archive.get("period_filter") or "all",
        density_mode=archive.get("density_mode") or "complet",
        chief_note=archive.get("chief_note") or "",
        articles_override=snapshot,
        ref_code_override=archive.get("ref_code"),
        edition_date_override=archive.get("edition_date"),
        archive_id=edition_id,
    )


def _set_cell_bg(cell, hex_color: str) -> None:
    shading = parse_xml(f'<w:shd {nsdecls("w")} w:fill="{hex_color}"/>')
    cell._tc.get_or_add_tcPr().append(shading)


def _add_bounded_picture(doc: Document, image_path: str, max_width_in: float = 5.4, max_height_in: float = 4.0) -> None:
    """Insère une image Word en bornant à la fois la largeur ET la hauteur (anti-débordement portrait)."""
    try:
        with Image.open(image_path) as im:
            w, h = im.size
        if w <= 0 or h <= 0:
            return
        ratio = w / h
        target_w = max_width_in
        target_h = target_w / ratio
        if target_h > max_height_in:
            target_h = max_height_in
            target_w = target_h * ratio
        p = doc.add_paragraph()
        p.alignment = WD_ALIGN_PARAGRAPH.CENTER
        p.add_run().add_picture(image_path, width=Inches(target_w))
    except Exception as exc:
        logger.debug(f"Insertion image Word ignorée ({image_path}): {exc}")


def generate_sdat_bulletin_docx(
    edition: str = "Matinée",
    period_filter: str = "all",
    density_mode: str = "complet",
    chief_note: str = "",
    articles_override: Optional[List[Dict[str, Any]]] = None,
    ref_code_override: Optional[str] = None,
    edition_date_override: Optional[str] = None,
    validated_only: bool = False,
) -> bytes:
    """Génère le document Microsoft Word (.docx) institutionnel SDAT V6."""
    articles_raw = (
        articles_override
        if articles_override is not None
        else get_starred_articles_for_bulletin(period_filter=period_filter, included_only=True, validated_only=validated_only)
    )
    ordered, grouped = _group_and_number_articles(articles_raw, density_mode=density_mode)
    priority_alerts = [a for a in ordered if a.get("is_priority")]

    now_utc = datetime.now(timezone.utc)
    date_str = edition_date_override or now_utc.strftime("%d/%m/%Y")
    code_ref = ref_code_override or f"SDAT-{now_utc.strftime('%Y%m%d')}-{edition[:3].upper()}"

    doc = Document()
    for section in doc.sections:
        section.top_margin = Inches(0.7)
        section.bottom_margin = Inches(0.7)
        section.left_margin = Inches(0.75)
        section.right_margin = Inches(0.75)

    # Bandeau classification
    p_cls = doc.add_paragraph()
    p_cls.alignment = WD_ALIGN_PARAGRAPH.CENTER
    r_cls = p_cls.add_run("CONFIDENTIEL POLICE NATIONALE • DIFFUSION RESTREINTE SDAT • LOI SÛRETÉ NATIONALE")
    r_cls.bold = True
    r_cls.font.size = Pt(8.5)
    r_cls.font.color.rgb = RGBColor(0x99, 0x1B, 0x1B)

    # En-tête officiel
    p_hdr = doc.add_paragraph()
    p_hdr.alignment = WD_ALIGN_PARAGRAPH.CENTER
    r1 = p_hdr.add_run("RÉPUBLIQUE DE DJIBOUTI — POLICE NATIONALE\n")
    r1.bold = True
    r1.font.size = Pt(10)
    r2 = p_hdr.add_run("SOUS-DIRECTION ANTI-TERRORISTE (SDAT)\n")
    r2.bold = True
    r2.font.size = Pt(13)
    r2.font.color.rgb = RGBColor(0x0F, 0x17, 0x2A)
    r3 = p_hdr.add_run("Cellule de Veille Numérique & Stratégique")
    r3.font.size = Pt(9.5)
    r3.font.color.rgb = RGBColor(0x47, 0x55, 0x69)

    # Titre édition
    p_title = doc.add_paragraph()
    p_title.alignment = WD_ALIGN_PARAGRAPH.CENTER
    rt = p_title.add_run(f"REVUE DE PRESSE — {format_edition_label(edition).upper()}\n")
    rt.bold = True
    rt.font.size = Pt(14)
    rt.font.color.rgb = RGBColor(0x1E, 0x3A, 0x8A)
    rs = p_title.add_run(f"Édition du {date_str} • Réf : {code_ref} • {len(ordered)} dépêche(s) retenue(s)")
    rs.font.size = Pt(9.5)
    rs.font.color.rgb = RGBColor(0x33, 0x41, 0x55)

    # Note du Chef de Veille
    if chief_note and chief_note.strip():
        h_chief = doc.add_heading("NOTE D'ORIENTATION DU CHEF DE VEILLE", level=2)
        h_chief.runs[0].font.color.rgb = RGBColor(0x1D, 0x4E, 0xD8)
        for line in chief_note.strip().splitlines():
            if line.strip():
                p = doc.add_paragraph(line.strip())
                p.paragraph_format.space_after = Pt(4)

    # Alertes prioritaires
    if priority_alerts:
        h_al = doc.add_heading("ALERTES PRIORITAIRES & POINTS CHAUDS", level=2)
        h_al.runs[0].font.color.rgb = RGBColor(0xB9, 0x1C, 0x1C)
        for al in priority_alerts:
            p = doc.add_paragraph(style="List Bullet")
            r = p.add_run(al["display_title"])
            r.bold = True
            p.add_run(f" — {al['source_name']}" + (f" [{al['reliability_score']}]" if al.get("reliability_score") else ""))

    # Tableau récapitulatif (même ordre exact que le corps !)
    if ordered:
        doc.add_heading("TABLEAU RÉCAPITULATIF DES DÉPÊCHES", level=2)
        table = doc.add_table(rows=1, cols=5)
        table.alignment = WD_TABLE_ALIGNMENT.CENTER
        table.style = "Table Grid"
        headers = ["#", "Rubrique", "Titre de la Dépêche", "Source", "OTAN"]
        widths = [Inches(0.4), Inches(1.5), Inches(3.2), Inches(1.2), Inches(0.6)]
        for idx, h_text in enumerate(headers):
            cell = table.rows[0].cells[idx]
            cell.width = widths[idx]
            _set_cell_bg(cell, "1E293B")
            run = cell.paragraphs[0].add_run(h_text)
            run.bold = True
            run.font.size = Pt(8.5)
            run.font.color.rgb = RGBColor(0xFF, 0xFF, 0xFF)

        for art in ordered:
            row_cells = table.add_row().cells
            vals = [
                str(art["seq_num"]),
                art["sdat_rubrique_short"],
                art["display_title"],
                art["source_name"],
                art.get("reliability_score") or "—",
            ]
            for idx, val in enumerate(vals):
                row_cells[idx].width = widths[idx]
                run = row_cells[idx].paragraphs[0].add_run(val)
                run.font.size = Pt(8.5)

    # Sections détaillées par rubrique
    for rubrique, items in grouped:
        h_rub = doc.add_heading(f"{rubrique} ({len(items)})", level=2)
        h_rub.runs[0].font.color.rgb = RGBColor(0x0F, 0x17, 0x2A)
        for art in items:
            p_at = doc.add_paragraph()
            p_at.paragraph_format.space_before = Pt(8)
            p_at.paragraph_format.space_after = Pt(2)
            r_at = p_at.add_run(f"{art['seq_num']}. {art['display_title']}")
            r_at.bold = True
            r_at.font.size = Pt(11)

            meta_parts = [f"Source : {art['source_name']}", art["published_display"]]
            if art.get("reliability_score"):
                meta_parts.append(f"Cote OTAN : {art['reliability_score']}")
            if art.get("source_domain"):
                meta_parts.append(f"Réf : {art['source_domain']}")
            p_meta = doc.add_paragraph(" • ".join(p for p in meta_parts if p))
            p_meta.runs[0].font.size = Pt(8.5)
            p_meta.runs[0].font.color.rgb = RGBColor(0x47, 0x55, 0x69)

            if art.get("corroboration_sources"):
                p_cor = doc.add_paragraph(
                    f"Corroboration multi-sources : recoupé par {', '.join(art['corroboration_sources'])}."
                )
                p_cor.runs[0].italic = True
                p_cor.runs[0].font.size = Pt(9)
                p_cor.runs[0].font.color.rgb = RGBColor(0x16, 0x65, 0x34)

            abs_img = _resolve_local_jpeg_abs_path(art.get("local_image_path"))
            if abs_img:
                _add_bounded_picture(doc, abs_img, max_width_in=5.4, max_height_in=4.0)

            for para in art["body_paragraphs"]:
                p_b = doc.add_paragraph(para)
                p_b.alignment = WD_ALIGN_PARAGRAPH.JUSTIFY
                p_b.paragraph_format.space_after = Pt(4)
                p_b.runs[0].font.size = Pt(9.5)

            if art.get("truncated_body"):
                p_tr = doc.add_paragraph(f"[…] Synthèse condensée (mode {density_mode}).")
                p_tr.runs[0].italic = True
                p_tr.runs[0].font.size = Pt(8.5)

            if art.get("analyst_note"):
                p_note = doc.add_paragraph()
                r_nl = p_note.add_run("Commentaire Analyste SDAT : ")
                r_nl.bold = True
                r_nl.font.size = Pt(9)
                r_nl.font.color.rgb = RGBColor(0xB4, 0x53, 0x09)
                r_nt = p_note.add_run(art["analyst_note"])
                r_nt.font.size = Pt(9)

    p_foot = doc.add_paragraph(f"\nOpenVeille — Cellule de Veille SDAT • Généré le {now_utc.strftime('%d/%m/%Y %H:%M')} UTC")
    p_foot.alignment = WD_ALIGN_PARAGRAPH.RIGHT
    p_foot.runs[0].font.size = Pt(8)
    p_foot.runs[0].font.color.rgb = RGBColor(0x64, 0x74, 0x8B)

    buf = io.BytesIO()
    doc.save(buf)
    return buf.getvalue()


def generate_bulletin_messaging_summary(
    edition: str = "Matinée",
    period_filter: str = "all",
    chief_note: str = "",
) -> str:
    """Génère une synthèse prête à copier-coller pour WhatsApp / Telegram / Signal."""
    settings = get_settings()
    articles_raw = get_starred_articles_for_bulletin(period_filter=period_filter, included_only=True)
    ordered, grouped = _group_and_number_articles(articles_raw, density_mode="executif")
    now_str = datetime.now(timezone.utc).strftime("%d/%m/%Y")

    def _clean_md(txt: str) -> str:
        return re.sub(r"[*_`~]", "", txt or "").strip()

    lines = [
        f"🛡️ *REVUE DE PRESSE SDAT — {format_edition_label(edition).upper()}*",
        f"📅 {now_str} | {len(ordered)} dépêche(s) retenue(s)",
        "━━━━━━━━━━━━━━━━━━━━━━━━",
    ]
    if chief_note and chief_note.strip():
        lines.append(f"📌 *Orientation Chef de Veille :* {_clean_md(chief_note)}")
        lines.append("")

    alerts = [a for a in ordered if a.get("is_priority")]
    if alerts:
        lines.append("🚨 *ALERTES PRIORITAIRES*")
        for al in alerts[:6]:
            cote = f" [{al['reliability_score']}]" if al.get("reliability_score") else ""
            lines.append(f"• {_clean_md(al['display_title'])} ({_clean_md(al['source_name'])}){cote}")
        lines.append("")

    for rub, items in grouped:
        lines.append(f"*{SDAT_RUBRIQUES_SHORT.get(rub, rub)}*")
        for it in items:
            cote = f" [{it['reliability_score']}]" if it.get("reliability_score") else ""
            lines.append(f"{it['seq_num']}. {_clean_md(it['display_title'])} — {_clean_md(it['source_name'])}{cote}")
            if it.get("analyst_note"):
                lines.append(f"   ↳ {_clean_md(it['analyst_note'][:160])}")
        lines.append("")

    lines.append(f"🔗 Desk OpenVeille : {settings.app_base_url.rstrip('/')}")
    return "\n".join(lines)


def compare_archived_bulletins(left_id: int, right_id: int) -> Optional[Dict[str, Any]]:
    """
    Comparateur d'éditions archivées (V6) :
    Compare deux bulletins archivés (`left_id` = référence antérieure, `right_id` = édition comparée)
    et extrait les évolutions par rubrique, nouveaux faits, dossiers persistants et faits clôturés.
    """
    from app.database import get_archived_bulletin_by_id

    left = get_archived_bulletin_by_id(left_id)
    right = get_archived_bulletin_by_id(right_id)
    if not left or not right:
        return None

    try:
        left_arts = json.loads(left.get("snapshot_json") or "[]")
        right_arts = json.loads(right.get("snapshot_json") or "[]")
    except Exception:
        left_arts, right_arts = [], []

    left_rubs = Counter(a.get("sdat_rubrique") or SDAT_RUBRIQUES[4] for a in left_arts)
    right_rubs = Counter(a.get("sdat_rubrique") or SDAT_RUBRIQUES[4] for a in right_arts)

    rubrique_deltas = [
        {
            "rubrique": r,
            "short_label": SDAT_RUBRIQUES_SHORT.get(r, r),
            "left_count": left_rubs.get(r, 0),
            "right_count": right_rubs.get(r, 0),
            "delta": right_rubs.get(r, 0) - left_rubs.get(r, 0),
        }
        for r in SDAT_RUBRIQUES
    ]

    left_tokens = [(a, extract_semantic_tokens(a.get("display_title") or a.get("title") or "")) for a in left_arts]
    right_tokens = [(a, extract_semantic_tokens(a.get("display_title") or a.get("title") or "")) for a in right_arts]

    persistent = []
    new_items = []
    matched_left_ids = set()

    for r_art, r_tok in right_tokens:
        r_title = r_art.get("display_title") or r_art.get("title") or ""
        matched = None
        for l_art, l_tok in left_tokens:
            same_id = r_art.get("id") and r_art.get("id") == l_art.get("id")
            same_cluster = bool(r_art.get("ai_cluster_id") and r_art.get("ai_cluster_id") == l_art.get("ai_cluster_id"))
            overlap = len(r_tok.intersection(l_tok))
            if same_id or same_cluster or overlap >= 3:
                matched = l_art
                break
        if matched is not None:
            matched_left_ids.add(matched.get("id"))
            persistent.append({
                "title": r_title,
                "previous_title": matched.get("display_title") or matched.get("title") or "",
                "source_name": r_art.get("source_name") or "",
                "rubrique": SDAT_RUBRIQUES_SHORT.get(r_art.get("sdat_rubrique") or "", ""),
            })
        else:
            new_items.append({
                "title": r_title,
                "source_name": r_art.get("source_name") or "",
                "rubrique": SDAT_RUBRIQUES_SHORT.get(r_art.get("sdat_rubrique") or "", ""),
                "reliability_score": normalize_nato_score(r_art.get("reliability_score")),
            })

    dropped_items = [
        {
            "title": l_art.get("display_title") or l_art.get("title") or "",
            "source_name": l_art.get("source_name") or "",
            "rubrique": SDAT_RUBRIQUES_SHORT.get(l_art.get("sdat_rubrique") or "", ""),
        }
        for l_art, _ in left_tokens
        if l_art.get("id") not in matched_left_ids
    ]

    return {
        "left": {
            "id": left["id"],
            "ref_code": left["ref_code"],
            "edition": left["edition"],
            "edition_date": left["edition_date"],
            "articles_count": len(left_arts),
        },
        "right": {
            "id": right["id"],
            "ref_code": right["ref_code"],
            "edition": right["edition"],
            "edition_date": right["edition_date"],
            "articles_count": len(right_arts),
        },
        "rubrique_deltas": rubrique_deltas,
        "new_items": new_items,
        "persistent_items": persistent,
        "dropped_items": dropped_items,
    }


def render_single_article_fiche_html(article_id: int) -> Optional[str]:
    """Rend la Fiche d'Incident A4 via Jinja2 autoescape (retourne None si article introuvable -> HTTP 404)."""
    with get_db_connection() as conn:
        row = conn.execute(
            """
            SELECT id, title, title_fr, url, source_name, published_at, summary, content_clean, content_fr,
                   image_url, local_image_path, keyword_term, engine, sdat_rubrique, analyst_note,
                   reliability_score, detected_entities_json, bulletin_title_override,
                   bulletin_summary_override, ai_summary
            FROM articles
            WHERE id = ?
            """,
            (article_id,),
        ).fetchone()
        if not row:
            return None

        tag_rows = conn.execute(
            """
            SELECT t.name, t.color, at.matched_term
            FROM article_tags at
            JOIN tags t ON at.tag_id = t.id
            WHERE at.article_id = ?
            """,
            (article_id,),
        ).fetchall()

    art = dict(row)
    art["display_title"] = (art.get("bulletin_title_override") or art.get("title_fr") or art.get("title") or "").strip()
    body = (
        art.get("bulletin_summary_override")
        or art.get("content_fr")
        or art.get("content_clean")
        or art.get("summary")
        or ""
    ).strip()
    body_paragraphs = [p.strip() for p in re.split(r"\n+", body) if p.strip()][:12]
    art["safe_url"] = sanitize_safe_href(art.get("url"))
    art["published_display"] = _format_published_display(art.get("published_at") or "")

    tags = [
        {"name": tr["name"], "color": sanitize_hex_color(tr["color"], "#3b82f6"), "matched_term": tr["matched_term"]}
        for tr in tag_rows
    ]

    entities: List[Dict[str, str]] = []
    try:
        raw_ents = json.loads(art.get("detected_entities_json") or "[]")
        if isinstance(raw_ents, list):
            for e in raw_ents[:8]:
                if isinstance(e, dict) and e.get("name"):
                    entities.append({
                        "name": str(e["name"]),
                        "category": str(e.get("category") or "Entité"),
                        "color": sanitize_hex_color(e.get("color"), "#3b82f6"),
                    })
    except Exception:
        pass

    resolved_img = ""
    if _resolve_local_jpeg_abs_path(art.get("local_image_path")):
        resolved_img = art["local_image_path"]
    else:
        cand = sanitize_safe_href(art.get("image_url"))
        if cand != "#":
            resolved_img = cand

    tpl = _jinja_env.get_template("fiche_incident_a4.html")
    return tpl.render(
        article=art,
        nato_info=decode_nato_score(art.get("reliability_score")),
        tags=tags,
        entities=entities,
        resolved_img_src=resolved_img,
        body_paragraphs=body_paragraphs,
        generated_at=datetime.now(timezone.utc).strftime("%d/%m/%Y %H:%M"),
    )
