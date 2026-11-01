"""
Module de génération officiel de la « Revue de Presse SDAT » (Axe 7).
Prend en charge :
1. L'export au format Word (.docx) normé avec python-docx
2. L'aperçu et l'export PDF (via vue d'impression A4 haute fidélité Jinja2)
"""

import html as html_lib
import io
import os
import json
import logging
from datetime import datetime, timezone
from typing import List, Dict, Any, Optional

import docx
from docx.shared import Inches, Pt, RGBColor
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.enum.table import WD_TABLE_ALIGNMENT
from docx.oxml import OxmlElement, parse_xml
from docx.oxml.ns import nsdecls, qn

from app.database import get_db_connection

logger = logging.getLogger("openveille.bulletin")

MEDIA_DIR = os.environ.get("MEDIA_DIR", "/root/veille/data/media")

# Les 5 Théâtres / Rubriques officielles de la SDAT (Correction 2)
SDAT_RUBRIQUES = [
    "DJIBOUTI & SÛRETÉ NATIONALE",
    "SOMALIE & CORNE DE L'AFRIQUE",
    "ÉTHIOPIE & DIPLOMATIE RÉGIONALE",
    "YÉMEN & MER ROUGE / BAB-EL-MANDEB",
    "ACTUALITÉ INTERNATIONALE & TERRORISME"
]

SOURCE_TYPE_LABELS = {
    "officiel": "🏛️ Source Officielle / Étatique",
    "agence": "📡 Agence de Presse",
    "presse_indep": "📰 Presse Indépendante",
    "partisan_propagande": "⚠️ Source Partisane / Propagande",
    "osint_terrain": "🕵️ Renseignement / OSINT Terrain"
}


def is_valid_http_image_url(url: Optional[str]) -> bool:
    """Vérifie si une URL distante est saine, bien formée et exempte de scripts ou retours chariot."""
    if not url or not isinstance(url, str):
        return False
    u = url.strip()
    return (
        u.startswith(("http://", "https://"))
        and "\n" not in u
        and "\r" not in u
        and "<" not in u
        and ">" not in u
        and '"' not in u
        and len(u) < 1500
    )


def get_article_local_image_url(local_img: Optional[str]) -> Optional[str]:
    """Résout le chemin d'image locale vers l'URL web /media/... si le binaire existe et est valide."""
    if not local_img or not isinstance(local_img, str):
        return None
    filename = os.path.basename(local_img.strip())
    abs_path = os.path.join(MEDIA_DIR, filename)
    if os.path.exists(abs_path) and os.path.getsize(abs_path) > 500:
        return f"/media/{filename}"
    return None


def safe_html_url(url: Optional[str]) -> str:
    """Garantit qu'une URL est saine contre les injections javascript: et caractères spéciaux."""
    if not url or not isinstance(url, str):
        return "#"
    clean = url.strip()
    if clean.startswith(("http://", "https://", "/media/")):
        return html_lib.escape(clean, quote=True)
    return "#"


def normalize_rubrique(name: Optional[str], keyword_term: Optional[str] = None) -> str:
    """Normalise la rubrique d'un article vers l'un des 5 théâtres officiels."""
    if name:
        clean = name.strip().upper()
        for rub in SDAT_RUBRIQUES:
            if rub.upper() in clean or clean in rub.upper():
                return rub
        if "DJIBOUTI" in clean:
            return "DJIBOUTI & SÛRETÉ NATIONALE"
        if "SOMAL" in clean:
            return "SOMALIE & CORNE DE L'AFRIQUE"
        if "ÉTHIOP" in clean or "ETHIOP" in clean or "TIGR" in clean:
            return "ÉTHIOPIE & DIPLOMATIE RÉGIONALE"
        if "YÉMEN" in clean or "YEMEN" in clean or "MER ROUGE" in clean or "HOUTHI" in clean:
            return "YÉMEN & MER ROUGE / BAB-EL-MANDEB"
        if "INTERNATION" in clean or "TERRORISME" in clean or "SÉCURITÉ" in clean:
            return "ACTUALITÉ INTERNATIONALE & TERRORISME"

    if keyword_term:
        kw = keyword_term.strip().lower()
        if "djibouti" in kw:
            return "DJIBOUTI & SÛRETÉ NATIONALE"
        if "somali" in kw:
            return "SOMALIE & CORNE DE L'AFRIQUE"
        if "éthiopie" in kw or "ethiopie" in kw:
            return "ÉTHIOPIE & DIPLOMATIE RÉGIONALE"
        if "yémen" in kw or "yemen" in kw or "mer rouge" in kw or "houthi" in kw:
            return "YÉMEN & MER ROUGE / BAB-EL-MANDEB"

    return "ACTUALITÉ INTERNATIONALE & TERRORISME"


def set_cell_background(cell, hex_color: str):
    """Applique une couleur d'arrière-plan à une cellule de tableau Word."""
    clean_hex = hex_color.replace("#", "").upper()
    shading = parse_xml(f'<w:shd {nsdecls("w")} w:fill="{clean_hex}"/>')
    cell._tc.get_or_add_tcPr().append(shading)


def set_cell_margins(cell, top=100, bottom=100, left=140, right=140):
    """Définit les marges internes (padding) d'une cellule Word en dxa."""
    tcPr = cell._tc.get_or_add_tcPr()
    tcMar = OxmlElement('w:tcMar')
    for m, val in (('top', top), ('bottom', bottom), ('left', left), ('right', right)):
        node = OxmlElement(f'w:{m}')
        node.set(qn('w:w'), str(val))
        node.set(qn('w:type'), 'dxa')
        tcMar.append(node)
    tcPr.append(tcMar)


def get_starred_articles_for_bulletin(period_filter: str = "all", include_excluded: bool = False) -> List[Dict[str, Any]]:
    """
    Récupère les articles pour le bulletin SDAT selon le filtre temporel.
    Gère les surcharges (titre, résumé, inclusion), la détection de doublons/recoupements,
    les cotations OTAN, tags et indicateurs de préparation.
    """
    period_clauses = {
        "12h": "AND (a.published_at >= datetime('now', '-12 hours') OR a.created_at >= datetime('now', '-12 hours'))",
        "24h": "AND (a.published_at >= datetime('now', '-24 hours') OR a.created_at >= datetime('now', '-24 hours'))",
        "7d": "AND (a.published_at >= datetime('now', '-7 days') OR a.created_at >= datetime('now', '-7 days'))",
        "all": ""
    }
    period_sql = period_clauses.get(period_filter, "")

    included_sql = ""
    if not include_excluded:
        included_sql = "AND (a.bulletin_included = 1 OR a.bulletin_included IS NULL)"

    query = f"""
        SELECT 
            a.id, a.title, a.title_fr,
            a.url, a.source_name, COALESCE(s.source_type, 'presse_indep') as source_type,
            a.published_at, a.summary, a.content_clean, a.content_fr,
            a.translation_status,
            a.image_url, a.local_image_path, a.is_sanctuarized,
            a.keyword_term, a.sdat_rubrique, a.bulletin_order,
            COALESCE(a.bulletin_included, 1) as bulletin_included,
            a.bulletin_title_override, a.bulletin_summary_override,
            a.detected_entities_json,
            COALESCE(a.analyst_note, '') as analyst_note,
            COALESCE(a.reliability_score, '') as reliability_score,
            COALESCE(a.engine, 'google') as engine,
            a.canonical_hash, a.created_at
        FROM articles a
        LEFT JOIN sources s ON a.source_id = s.id
        WHERE (a.is_bookmarked = 1 OR (a.sdat_rubrique IS NOT NULL AND a.sdat_rubrique != ''))
        {included_sql}
        {period_sql}
        ORDER BY a.bulletin_order ASC, a.published_at DESC
    """
    with get_db_connection() as conn:
        rows = conn.execute(query).fetchall()
        if not rows:
            return []

        article_ids = [r["id"] for r in rows]
        placeholders = ",".join("?" * len(article_ids))
        tags_rows = conn.execute(f"""
            SELECT at.article_id, t.name, t.color
            FROM article_tags at
            JOIN tags t ON at.tag_id = t.id
            WHERE at.article_id IN ({placeholders})
        """, article_ids).fetchall()

        tags_by_art: Dict[int, List[Dict[str, str]]] = {}
        for tr in tags_rows:
            aid = tr["article_id"]
            if aid not in tags_by_art:
                tags_by_art[aid] = []
            tags_by_art[aid].append({"name": tr["name"], "color": tr["color"]})

        articles = []
        for r in rows:
            art = dict(r)
            # Priorisation des surcharges éditoriales
            t_override = (art.get("bulletin_title_override") or "").strip()
            if t_override:
                art["display_title"] = t_override
            elif art.get("title_fr"):
                art["display_title"] = art["title_fr"].strip()
            else:
                art["display_title"] = (art.get("title") or "").strip()

            s_override = (art.get("bulletin_summary_override") or "").strip()
            if s_override:
                art["display_content"] = s_override
            elif art.get("content_fr"):
                art["display_content"] = art["content_fr"].strip()
            elif art.get("content_clean"):
                art["display_content"] = art["content_clean"].strip()
            else:
                art["display_content"] = (art.get("summary") or "").strip()

            art["sdat_rubrique"] = normalize_rubrique(art.get("sdat_rubrique"), art.get("keyword_term"))

            # Tags et drapeaux de priorité
            art_tags = tags_by_art.get(art["id"], [])
            art["tags"] = art_tags
            rel_score = (art.get("reliability_score") or "").upper().strip()
            art["is_priority"] = (
                any(t["name"] == "Prioritaire" for t in art_tags)
                or rel_score in ("A1", "A2", "B1", "B2")
            )
            art["is_maritime"] = any(t["name"] == "Sécurité Maritime" for t in art_tags)

            # Indicateurs de préparation qualité (1-clic)
            clean_len = len((art.get("content_clean") or "").strip())
            art["has_fulltext"] = clean_len >= 200
            art["is_translated"] = (
                art.get("translation_status") in ("translated", "already_fr")
                or bool((art.get("title_fr") or "").strip() or (art.get("content_fr") or "").strip())
            )
            local_img = art.get("local_image_path")
            if local_img:
                abs_img = os.path.join(MEDIA_DIR, os.path.basename(local_img))
                art["has_local_jpeg"] = os.path.exists(abs_img) and os.path.getsize(abs_img) > 500
            else:
                art["has_local_jpeg"] = False

            art["duplicate_warning_with"] = None
            art["corroborated_sources"] = []
            articles.append(art)

        # Détection de doublons et recoupements multi-sources
        import re
        def get_words(text):
            return set(re.findall(r'\b[a-zA-ZÀ-ÿ0-9]{4,}\b', text.lower()))

        for i, a1 in enumerate(articles):
            words1 = get_words(a1["display_title"])
            for j, a2 in enumerate(articles):
                if i == j:
                    continue
                c1 = (a1.get("canonical_hash") or "").strip()
                c2 = (a2.get("canonical_hash") or "").strip()
                is_dup = False
                if c1 and c2 and c1 == c2:
                    is_dup = True
                else:
                    words2 = get_words(a2["display_title"])
                    if words1 and words2:
                        inter = len(words1 & words2)
                        union = len(words1 | words2)
                        if union > 0 and (inter / union) >= 0.5:
                            is_dup = True

                if is_dup:
                    if not a1["duplicate_warning_with"]:
                        a1["duplicate_warning_with"] = f"#{a2['id']} — {a2['display_title'][:55]}"
                    if a2["source_name"] not in a1["corroborated_sources"] and a2["source_name"] != a1["source_name"]:
                        a1["corroborated_sources"].append(a2["source_name"])

        return articles


def generate_sdat_bulletin_docx(
    edition: str = "Matinée",
    custom_date: Optional[str] = None,
    period_filter: str = "all",
    density_mode: str = "complet",
    chief_note: str = "",
    articles_list: Optional[List[Dict[str, Any]]] = None,
    ref_code: Optional[str] = None
) -> bytes:
    """
    Génère le document Word (.docx) officiel de la Revue de Presse SDAT.
    Intègre les en-têtes républicains, la mise en page normée,
    les photos sanctuarisées en JPEG pur (taille stricte 5.4 pouces, sans QR Code),
    le tableau sommaire exécutif, le chapeau du chef de quart et les alertes.
    """
    doc = docx.Document()

    # Définition des marges (2.0 cm)
    for section in doc.sections:
        section.top_margin = Inches(0.8)
        section.bottom_margin = Inches(0.8)
        section.left_margin = Inches(0.8)
        section.right_margin = Inches(0.8)

    date_str = custom_date or datetime.now(timezone.utc).strftime("%d/%m/%Y")
    date_slug = datetime.now(timezone.utc).strftime("%Y%m%d")
    code_ref = ref_code or f"SDAT-RP-{date_slug}-{edition.upper().replace(' ', '')}"

    # 0. Bandeau de classification confidentielle
    class_p = doc.add_paragraph()
    class_p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    class_p.paragraph_format.space_before = Pt(0)
    class_p.paragraph_format.space_after = Pt(8)
    class_run = class_p.add_run("CONFIDENTIEL POLICE NATIONALE — DIFFUSION RESTREINTE SDAT")
    class_run.font.name = "Arial"
    class_run.font.size = Pt(9)
    class_run.font.bold = True
    class_run.font.color.rgb = RGBColor(185, 28, 28)

    # 1. En-tête réglementaire SDAT
    header_p = doc.add_paragraph()
    header_p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    header_p.paragraph_format.space_after = Pt(2)

    run_rep = header_p.add_run("RÉPUBLIQUE DE DJIBOUTI\n")
    run_rep.font.name = "Arial"
    run_rep.font.size = Pt(11)
    run_rep.font.bold = True
    run_rep.font.color.rgb = RGBColor(15, 23, 42)

    run_pol = header_p.add_run("DIRECTION GÉNÉRALE DE LA POLICE NATIONALE\n")
    run_pol.font.name = "Arial"
    run_pol.font.size = Pt(10)
    run_pol.font.bold = True
    run_pol.font.color.rgb = RGBColor(30, 41, 59)

    run_sdat = header_p.add_run("SOUS-DIRECTION ANTI-TERRORISTE (SDAT)\n")
    run_sdat.font.name = "Arial"
    run_sdat.font.size = Pt(12)
    run_sdat.font.bold = True
    run_sdat.font.color.rgb = RGBColor(30, 58, 138)

    run_cell = header_p.add_run("CELLULE DE VEILLE NUMÉRIQUE & STRATÉGIQUE")
    run_cell.font.name = "Arial"
    run_cell.font.size = Pt(9.5)
    run_cell.font.bold = True
    run_cell.font.color.rgb = RGBColor(100, 116, 139)

    # 2. Titre officiel du Bulletin
    title_p = doc.add_paragraph()
    title_p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    title_p.paragraph_format.space_before = Pt(10)
    title_p.paragraph_format.space_after = Pt(12)

    title_run = title_p.add_run(f"REVUE DE PRESSE DE LA {edition.upper()}\n")
    title_run.font.name = "Arial"
    title_run.font.size = Pt(15)
    title_run.font.bold = True
    title_run.font.color.rgb = RGBColor(15, 23, 42)

    date_run = title_p.add_run(f"Édition du {date_str}  |  Réf : {code_ref}")
    date_run.font.name = "Arial"
    date_run.font.size = Pt(10)
    date_run.font.italic = True
    date_run.font.color.rgb = RGBColor(71, 85, 105)

    # Récupération des articles
    if articles_list is None:
        articles = get_starred_articles_for_bulletin(period_filter=period_filter, include_excluded=False)
    else:
        articles = articles_list

    if not articles:
        empty_p = doc.add_paragraph("Aucune dépêche n'a été sélectionnée pour cette édition.")
        empty_p.alignment = WD_ALIGN_PARAGRAPH.CENTER
        bio = io.BytesIO()
        doc.save(bio)
        return bio.getvalue()

    # 2b. Encadré Point de situation du Chef de Quart (si renseigné)
    if chief_note and chief_note.strip():
        cn_table = doc.add_table(rows=1, cols=1)
        cn_table.alignment = WD_TABLE_ALIGNMENT.CENTER
        cn_cell = cn_table.rows[0].cells[0]
        cn_cell.width = Inches(6.8)
        set_cell_background(cn_cell, "F1F5F9")
        set_cell_margins(cn_cell, top=140, bottom=140, left=180, right=180)

        cp = cn_cell.paragraphs[0]
        cp.paragraph_format.space_after = Pt(4)
        c_head = cp.add_run("🎙️ POINT DE SITUATION DU CHEF DE QUART\n")
        c_head.font.name = "Arial"
        c_head.font.size = Pt(10)
        c_head.font.bold = True
        c_head.font.color.rgb = RGBColor(30, 58, 138)

        c_body = cp.add_run(chief_note.strip())
        c_body.font.name = "Arial"
        c_body.font.size = Pt(9.5)
        c_body.font.italic = True
        c_body.font.color.rgb = RGBColor(15, 23, 42)

        doc.add_paragraph().paragraph_format.space_before = Pt(4)

    # 2c. Encadré Alertes & Signaux Prioritaires
    alerts = [a for a in articles if a.get("is_priority") or a.get("is_maritime")]
    if alerts:
        al_table = doc.add_table(rows=1, cols=1)
        al_table.alignment = WD_TABLE_ALIGNMENT.CENTER
        al_cell = al_table.rows[0].cells[0]
        al_cell.width = Inches(6.8)
        set_cell_background(al_cell, "FEF2F2")
        set_cell_margins(al_cell, top=120, bottom=120, left=180, right=180)

        ap = al_cell.paragraphs[0]
        ap.paragraph_format.space_after = Pt(3)
        a_head = ap.add_run(f"🚨 ALERTES & SIGNAUX PRIORITAIRES ({len(alerts)})\n")
        a_head.font.name = "Arial"
        a_head.font.size = Pt(10)
        a_head.font.bold = True
        a_head.font.color.rgb = RGBColor(185, 28, 28)

        for al in alerts:
            al_rub = al.get("sdat_rubrique", "SDAT")
            score_txt = f" [Cote {al['reliability_score']}]" if al.get("reliability_score") else ""
            arun = ap.add_run(f"• [{al_rub}] {al['display_title']} ({al['source_name']}{score_txt})\n")
            arun.font.name = "Arial"
            arun.font.size = Pt(9)
            arun.font.color.rgb = RGBColor(30, 41, 59)

        doc.add_paragraph().paragraph_format.space_before = Pt(4)

    # 2d. Tableau Sommaire Exécutif
    somm_p = doc.add_paragraph()
    somm_p.paragraph_format.space_before = Pt(6)
    somm_p.paragraph_format.space_after = Pt(4)
    somm_run = somm_p.add_run(f"TABLEAU SOMMAIRE EXÉCUTIF — {len(articles)} DÉPÊCHE(S) RETENUE(S)")
    somm_run.font.name = "Arial"
    somm_run.font.size = Pt(10.5)
    somm_run.font.bold = True
    somm_run.font.color.rgb = RGBColor(30, 58, 138)

    table = doc.add_table(rows=1, cols=5)
    table.alignment = WD_TABLE_ALIGNMENT.CENTER
    table.autofit = False

    headers = [("N°", Inches(0.4)), ("Théâtre", Inches(1.3)), ("Titre de la dépêche", Inches(2.7)), ("Source & Date", Inches(1.6)), ("Cote", Inches(0.7))]
    hdr_cells = table.rows[0].cells
    for idx, (title, width) in enumerate(headers):
        hdr_cells[idx].width = width
        set_cell_background(hdr_cells[idx], "1E3A8A")
        set_cell_margins(hdr_cells[idx], top=80, bottom=80, left=80, right=80)
        hp = hdr_cells[idx].paragraphs[0]
        hp.alignment = WD_ALIGN_PARAGRAPH.CENTER if idx in (0, 4) else WD_ALIGN_PARAGRAPH.LEFT
        hrun = hp.add_run(title)
        hrun.font.name = "Arial"
        hrun.font.size = Pt(8.5)
        hrun.font.bold = True
        hrun.font.color.rgb = RGBColor(255, 255, 255)

    for i, a in enumerate(articles, 1):
        row_cells = table.add_row().cells
        bg_col = "F8FAFC" if i % 2 == 0 else "FFFFFF"
        for idx, (title, width) in enumerate(headers):
            row_cells[idx].width = width
            set_cell_background(row_cells[idx], bg_col)
            set_cell_margins(row_cells[idx], top=70, bottom=70, left=80, right=80)

        # Col 0: N°
        p0 = row_cells[0].paragraphs[0]
        p0.alignment = WD_ALIGN_PARAGRAPH.CENTER
        r0 = p0.add_run(str(i))
        r0.font.name = "Arial"
        r0.font.size = Pt(8)

        # Col 1: Rubrique courte
        p1 = row_cells[1].paragraphs[0]
        rub_short = a.get("sdat_rubrique", "").split("&")[0].strip()
        r1 = p1.add_run(rub_short[:22])
        r1.font.name = "Arial"
        r1.font.size = Pt(8)
        r1.font.bold = True

        # Col 2: Titre
        p2 = row_cells[2].paragraphs[0]
        t_trunc = a["display_title"][:75] + ("..." if len(a["display_title"]) > 75 else "")
        r2 = p2.add_run(t_trunc)
        r2.font.name = "Arial"
        r2.font.size = Pt(8)

        # Col 3: Source & Date
        p3 = row_cells[3].paragraphs[0]
        p_date = (a.get("published_at") or "")[:10]
        r3 = p3.add_run(f"{a['source_name'][:18]}\n{p_date}")
        r3.font.name = "Arial"
        r3.font.size = Pt(7.5)
        r3.font.color.rgb = RGBColor(100, 116, 139)

        # Col 4: Cote
        p4 = row_cells[4].paragraphs[0]
        p4.alignment = WD_ALIGN_PARAGRAPH.CENTER
        r4 = p4.add_run(a.get("reliability_score") or "—")
        r4.font.name = "Arial"
        r4.font.size = Pt(8)
        r4.font.bold = True

    doc.add_paragraph().paragraph_format.space_before = Pt(8)

    # Regroupement par rubriques
    rubriques_dict: Dict[str, List[Dict[str, Any]]] = {rub: [] for rub in SDAT_RUBRIQUES}
    for art in articles:
        if "sdat_rubrique" not in art or not art["sdat_rubrique"] or art["sdat_rubrique"] not in SDAT_RUBRIQUES:
            art["sdat_rubrique"] = normalize_rubrique(art.get("sdat_rubrique"), art.get("keyword_term"))
        if "display_title" not in art:
            art["display_title"] = art.get("bulletin_title_override") or art.get("title_fr") or art.get("title", "")
        if "source_name" not in art:
            art["source_name"] = "Presse"
        if "url" not in art:
            art["url"] = "#"
        rub = art["sdat_rubrique"]
        if rub not in rubriques_dict:
            rubriques_dict[rub] = []
        rubriques_dict[rub].append(art)

    # 3. Parcours des rubriques et dépêches détaillées
    for rub_index, rub_name in enumerate(SDAT_RUBRIQUES, 1):
        rub_articles = rubriques_dict.get(rub_name, [])
        if not rub_articles:
            continue

        # Bandeau de rubrique
        rub_p = doc.add_paragraph()
        rub_p.paragraph_format.space_before = Pt(16)
        rub_p.paragraph_format.space_after = Pt(8)
        rub_p.paragraph_format.keep_with_next = True

        rub_run = rub_p.add_run(f"{rub_index}. {rub_name}")
        rub_run.font.name = "Arial"
        rub_run.font.size = Pt(13)
        rub_run.font.bold = True
        rub_run.font.color.rgb = RGBColor(30, 58, 138)

        for art in rub_articles:
            # Titre de la dépêche
            art_title_p = doc.add_paragraph()
            art_title_p.paragraph_format.space_before = Pt(8)
            art_title_p.paragraph_format.space_after = Pt(2)
            art_title_p.paragraph_format.keep_with_next = True

            bullet_run = art_title_p.add_run("▪ ")
            bullet_run.font.bold = True
            bullet_run.font.color.rgb = RGBColor(37, 99, 235)

            t_run = art_title_p.add_run(art["display_title"])
            t_run.font.name = "Arial"
            t_run.font.size = Pt(11)
            t_run.font.bold = True
            t_run.font.color.rgb = RGBColor(15, 23, 42)

            # Métadonnées
            meta_p = doc.add_paragraph()
            meta_p.paragraph_format.space_after = Pt(4)
            meta_p.paragraph_format.keep_with_next = True

            st_label = SOURCE_TYPE_LABELS.get(art.get("source_type", ""), "Presse")
            pub_date = art.get("published_at", "")[:16].replace("T", " ")
            meta_text = f"Source : {art['source_name']} ({st_label})  |  Date : {pub_date}  |  Lien : {art['url']}"
            m_run = meta_p.add_run(meta_text)
            m_run.font.name = "Arial"
            m_run.font.size = Pt(8.5)
            m_run.font.italic = True
            m_run.font.color.rgb = RGBColor(100, 116, 139)

            # Recoupement multi-sources
            if art.get("corroborated_sources"):
                c_p = doc.add_paragraph()
                c_p.paragraph_format.space_after = Pt(4)
                c_run = c_p.add_run(f"🔗 Recoupement multi-sources : couvert également par {', '.join(art['corroborated_sources'])}")
                c_run.font.name = "Arial"
                c_run.font.size = Pt(8.5)
                c_run.font.bold = True
                c_run.font.color.rgb = RGBColor(21, 128, 61)

            # Insertion de l'image (Strictement taille Inches(5.4), AUCUN QR Code)
            if density_mode != "executif":
                local_img = art.get("local_image_path")
                if local_img:
                    filename = os.path.basename(local_img)
                    abs_path = os.path.join(MEDIA_DIR, filename)
                    if os.path.exists(abs_path) and os.path.getsize(abs_path) > 500:
                        try:
                            doc.add_picture(abs_path, width=Inches(5.4))
                            last_p = doc.paragraphs[-1]
                            last_p.alignment = WD_ALIGN_PARAGRAPH.CENTER
                            last_p.paragraph_format.space_after = Pt(6)
                        except Exception as e:
                            logger.warning(f"Impossible d'insérer l'image {abs_path} dans le docx: {e}")

            # Corps d'article
            body = (art.get("display_content") or "").strip()
            if body:
                paragraphs = [p.strip() for p in body.split("\n") if p.strip()]
                limit_p = 2 if density_mode == "executif" else 6
                for p_text in paragraphs[:limit_p]:
                    bp = doc.add_paragraph()
                    bp.paragraph_format.space_after = Pt(4)
                    bp.paragraph_format.line_spacing = 1.15
                    b_run = bp.add_run(p_text)
                    b_run.font.name = "Arial"
                    b_run.font.size = Pt(9.5)
                    b_run.font.color.rgb = RGBColor(51, 65, 85)

            # Note d'Analyste & Cotation de Fiabilité SDAT
            analyst_note = (art.get("analyst_note") or "").strip()
            rel_score = (art.get("reliability_score") or "").strip()
            if analyst_note or rel_score:
                note_p = doc.add_paragraph()
                note_p.paragraph_format.space_before = Pt(4)
                note_p.paragraph_format.space_after = Pt(6)
                note_p.paragraph_format.left_indent = Inches(0.25)
                header_label = "💡 COMMENTAIRE D'ANALYSE SDAT"
                if rel_score:
                    header_label += f" [Cotation OTAN : {rel_score}]"
                lbl_run = note_p.add_run(f"{header_label} : ")
                lbl_run.font.name = "Arial"
                lbl_run.font.size = Pt(9.5)
                lbl_run.font.bold = True
                lbl_run.font.color.rgb = RGBColor(30, 58, 138)
                if analyst_note:
                    txt_run = note_p.add_run(analyst_note)
                    txt_run.font.name = "Arial"
                    txt_run.font.size = Pt(9.5)
                    txt_run.font.italic = True
                    txt_run.font.color.rgb = RGBColor(15, 23, 42)

            # Séparateur entre articles
            sep_sub = doc.add_paragraph()
            sep_sub.paragraph_format.space_after = Pt(6)
            s_run = sep_sub.add_run("· · ·")
            s_run.font.color.rgb = RGBColor(203, 213, 225)
            sep_sub.alignment = WD_ALIGN_PARAGRAPH.CENTER

    # 4. Bloc final de clôture et signature
    doc.add_paragraph().paragraph_format.space_before = Pt(14)
    sign_table = doc.add_table(rows=1, cols=2)
    sign_table.alignment = WD_TABLE_ALIGNMENT.CENTER
    sign_table.autofit = False
    c1 = sign_table.rows[0].cells[0]
    c2 = sign_table.rows[0].cells[1]
    c1.width = Inches(3.4)
    c2.width = Inches(3.4)
    set_cell_background(c1, "F8FAFC")
    set_cell_background(c2, "F8FAFC")
    set_cell_margins(c1, top=100, bottom=100, left=120, right=120)
    set_cell_margins(c2, top=100, bottom=100, left=120, right=120)

    p1 = c1.paragraphs[0]
    r_c1 = p1.add_run("Document souverain émis par OpenVeille Desk\nCellule de Veille Stratégique — DGPN / SDAT\nSecret professionnel — Loi Sûreté Nationale")
    r_c1.font.name = "Arial"
    r_c1.font.size = Pt(8)
    r_c1.font.color.rgb = RGBColor(100, 116, 139)

    p2 = c2.paragraphs[0]
    p2.alignment = WD_ALIGN_PARAGRAPH.RIGHT
    r_c2 = p2.add_run("Visa du Chef de la Cellule de Veille SDAT :\n\n_________________________________")
    r_c2.font.name = "Arial"
    r_c2.font.size = Pt(8)
    r_c2.font.bold = True
    r_c2.font.color.rgb = RGBColor(30, 41, 59)

    bio = io.BytesIO()
    doc.save(bio)
    return bio.getvalue()


def render_sdat_bulletin_html(
    edition: str = "Matinée",
    custom_date: Optional[str] = None,
    period_filter: str = "all",
    density_mode: str = "complet",
    chief_note: str = "",
    articles_list: Optional[List[Dict[str, Any]]] = None,
    ref_code: Optional[str] = None
) -> str:
    """
    Rend la page HTML de la Revue de Presse SDAT avec styles A4 d'impression
    prêts pour l'export PDF (via Ctrl+P / Impression du navigateur).
    Photos en taille actuelle max-height: 280px (sans QR Code).
    """
    date_str = custom_date or datetime.now(timezone.utc).strftime("%d/%m/%Y")
    date_slug = datetime.now(timezone.utc).strftime("%Y%m%d")
    code_ref = ref_code or f"SDAT-RP-{date_slug}-{edition.upper().replace(' ', '')}"

    if articles_list is None:
        articles = get_starred_articles_for_bulletin(period_filter=period_filter, include_excluded=False)
    else:
        articles = articles_list

    rubriques_dict: Dict[str, List[Dict[str, Any]]] = {rub: [] for rub in SDAT_RUBRIQUES}
    for art in articles:
        if "sdat_rubrique" not in art or not art["sdat_rubrique"] or art["sdat_rubrique"] not in SDAT_RUBRIQUES:
            art["sdat_rubrique"] = normalize_rubrique(art.get("sdat_rubrique"), art.get("keyword_term"))
        if "display_title" not in art:
            art["display_title"] = art.get("bulletin_title_override") or art.get("title_fr") or art.get("title", "")
        if "source_name" not in art:
            art["source_name"] = "Presse"
        if "url" not in art:
            art["url"] = "#"
        rub = art["sdat_rubrique"]
        if rub not in rubriques_dict:
            rubriques_dict[rub] = []
        rubriques_dict[rub].append(art)

    # Alertes prioritaires
    alerts = [a for a in articles if a.get("is_priority") or a.get("is_maritime")]
    alerts_html = ""
    if alerts:
        al_items = "".join([
            f'<li style="margin:3px 0;"><strong>[{html_lib.escape(a.get("sdat_rubrique", "SDAT"))}]</strong> {html_lib.escape(a.get("display_title") or "")} <span style="color:#64748b;">({html_lib.escape(a.get("source_name") or "")}{" &bull; Cote " + html_lib.escape(a["reliability_score"]) if a.get("reliability_score") else ""})</span></li>'
            for a in alerts
        ])
        alerts_html = f"""
    <div style="background:#fef2f2;border:1px solid #fecaca;border-left:5px solid #dc2626;border-radius:6px;padding:12px 16px;margin-bottom:20px;">
      <div style="font-size:12.5px;font-weight:800;color:#991b1b;text-transform:uppercase;letter-spacing:0.04em;margin-bottom:4px;">
        🚨 Alertes &amp; Signaux Prioritaires ({len(alerts)})
      </div>
      <ul style="margin:4px 0 0 16px;padding:0;font-size:12px;color:#1e293b;">
        {al_items}
      </ul>
    </div>"""

    # Point de situation du Chef de Quart
    chief_html = ""
    if chief_note and chief_note.strip():
        chief_html = f"""
    <div style="background:#f1f5f9;border:1px solid #cbd5e1;border-left:5px solid #1e3a8a;border-radius:6px;padding:12px 16px;margin-bottom:20px;">
      <div style="font-size:12px;font-weight:800;color:#1e3a8a;text-transform:uppercase;letter-spacing:0.05em;margin-bottom:4px;">
        🎙️ Point de Situation du Chef de Quart
      </div>
      <div style="font-size:13px;font-style:italic;color:#0f172a;line-height:1.5;">
        "{html_lib.escape(chief_note.strip())}"
      </div>
    </div>"""

    # Lignes du tableau sommaire exécutif
    summary_table_rows = ""
    for idx, a in enumerate(articles, 1):
        rub_short = a.get("sdat_rubrique", "").split("&")[0].strip()
        bg_tr = "#f8fafc" if idx % 2 == 0 else "#ffffff"
        score_badge = f'<span style="background:#1e3a8a;color:#fff;font-weight:800;padding:1px 6px;border-radius:3px;font-size:10.5px;">{html_lib.escape(a["reliability_score"])}</span>' if a.get("reliability_score") else "—"
        p_date = (a.get("published_at") or "")[:10]
        summary_table_rows += f"""
        <tr style="background:{bg_tr};">
          <td style="padding:6px 8px;text-align:center;font-weight:700;border:1px solid #e2e8f0;font-size:11px;">{idx}</td>
          <td style="padding:6px 8px;font-weight:700;color:#1e3a8a;border:1px solid #e2e8f0;font-size:11px;">{html_lib.escape(rub_short)}</td>
          <td style="padding:6px 8px;color:#0f172a;border:1px solid #e2e8f0;font-size:11.5px;font-weight:600;">{html_lib.escape(a.get('display_title') or '')}</td>
          <td style="padding:6px 8px;color:#475569;border:1px solid #e2e8f0;font-size:10.5px;">{html_lib.escape(a.get('source_name') or '')}<br><span style="color:#94a3b8;">{html_lib.escape(p_date)}</span></td>
          <td style="padding:6px 8px;text-align:center;border:1px solid #e2e8f0;">{score_badge}</td>
        </tr>"""

    out_html = f"""<!DOCTYPE html>
<html lang="fr">
<head>
  <meta charset="UTF-8">
  <title>Revue de Presse SDAT — {edition} du {date_str}</title>
  <style>
    @page {{
      size: A4;
      margin: 16mm 14mm 16mm 14mm;
    }}
    * {{
      box-sizing: border-box;
      -webkit-print-color-adjust: exact !important;
      print-color-adjust: exact !important;
    }}
    body {{
      font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, Helvetica, Arial, sans-serif;
      color: #1e293b;
      line-height: 1.45;
      background: #f8fafc;
      margin: 0;
      padding: 24px;
    }}
    .bulletin-sheet {{
      max-width: 820px;
      margin: 0 auto;
      background: #ffffff;
      padding: 36px 40px;
      box-shadow: 0 4px 20px rgba(0, 0, 0, 0.08);
      border-radius: 8px;
    }}
    .classified-banner {{
      background: #fee2e2;
      border: 1px solid #f87171;
      color: #991b1b;
      font-size: 11px;
      font-weight: 800;
      text-align: center;
      padding: 4px 0;
      border-radius: 4px;
      text-transform: uppercase;
      letter-spacing: 0.08em;
      margin-bottom: 16px;
    }}
    .bulletin-header {{
      text-align: center;
      border-bottom: 2px solid #0f172a;
      padding-bottom: 14px;
      margin-bottom: 20px;
    }}
    .official-republic {{
      font-size: 12px;
      font-weight: 800;
      letter-spacing: 0.1em;
      color: #0f172a;
      text-transform: uppercase;
      margin-bottom: 2px;
    }}
    .official-sdat {{
      font-size: 15px;
      font-weight: 900;
      color: #1e3a8a;
      letter-spacing: 0.08em;
      text-transform: uppercase;
      margin: 3px 0;
    }}
    .official-cell {{
      font-size: 10.5px;
      font-weight: 700;
      color: #64748b;
      letter-spacing: 0.08em;
      text-transform: uppercase;
    }}
    .bulletin-title-box {{
      text-align: center;
      margin: 16px 0 24px;
    }}
    .bulletin-main-title {{
      font-size: 20px;
      font-weight: 900;
      color: #0f172a;
      text-transform: uppercase;
      margin: 0 0 4px 0;
    }}
    .bulletin-sub-date {{
      font-size: 13px;
      font-weight: 600;
      color: #475569;
    }}
    .rubrique-banner {{
      background: #1e3a8a;
      color: #ffffff;
      font-size: 12.5px;
      font-weight: 800;
      text-transform: uppercase;
      letter-spacing: 0.06em;
      padding: 6px 14px;
      border-radius: 4px;
      margin: 24px 0 14px 0;
      page-break-after: avoid;
    }}
    .article-entry {{
      margin-bottom: 22px;
      padding-bottom: 16px;
      border-bottom: 1px dashed #cbd5e1;
      page-break-inside: avoid;
    }}
    .article-entry:last-child {{
      border-bottom: none;
    }}
    .article-title {{
      font-size: 15px;
      font-weight: 800;
      color: #0f172a;
      margin: 0 0 4px 0;
      line-height: 1.3;
    }}
    .article-meta {{
      font-size: 11px;
      color: #64748b;
      margin-bottom: 8px;
      font-style: italic;
    }}
    .article-meta a {{
      color: #2563eb;
      text-decoration: none;
    }}
    .article-image-wrap {{
      margin: 10px 0;
      text-align: center;
    }}
    .article-image-wrap img {{
      max-width: 100%;
      max-height: 280px;
      border-radius: 6px;
      object-fit: cover;
      box-shadow: 0 2px 8px rgba(0,0,0,0.12);
    }}
    .article-body {{
      font-size: 12.5px;
      color: #334155;
      line-height: 1.5;
    }}
    .article-body p {{
      margin: 5px 0;
    }}
    .toolbar-actions {{
      position: sticky;
      top: 15px;
      max-width: 820px;
      margin: 0 auto 16px auto;
      display: flex;
      justify-content: flex-end;
      gap: 10px;
      z-index: 100;
    }}
    .btn-action {{
      padding: 8px 16px;
      font-size: 13px;
      font-weight: 700;
      border-radius: 6px;
      cursor: pointer;
      border: none;
      display: inline-flex;
      align-items: center;
      gap: 6px;
      box-shadow: 0 2px 6px rgba(0,0,0,0.15);
      text-decoration: none;
    }}
    .btn-print {{ background: #2563eb; color: #fff; }}
    .btn-print:hover {{ background: #1d4ed8; }}
    .btn-docx {{ background: #059669; color: #fff; }}
    .btn-docx:hover {{ background: #047857; }}
    @media print {{
      body {{ background: #fff; padding: 0; }}
      .bulletin-sheet {{ box-shadow: none; padding: 0; max-width: 100%; }}
      .toolbar-actions {{ display: none !important; }}
    }}
  </style>
</head>
<body>
  <div class="toolbar-actions">
    <button class="btn-action btn-print" onclick="window.print()">🖨️ Imprimer en PDF (A4)</button>
    <a class="btn-action btn-docx" href="/api/bulletin/export/docx?edition={edition}&density={density_mode}&period={period_filter}">📥 Télécharger Word (.docx)</a>
  </div>

  <div class="bulletin-sheet">
    <div class="classified-banner">
      CONFIDENTIEL POLICE NATIONALE &bull; DIFFUSION RESTREINTE SDAT &bull; LOI SÛRETÉ NATIONALE
    </div>

    <div class="bulletin-header">
      <div class="official-republic">République de Djibouti — Police Nationale</div>
      <div class="official-sdat">Sous-Direction Anti-Terroriste (SDAT)</div>
      <div class="official-cell">Cellule de Veille Numérique &amp; Stratégique</div>
    </div>

    <div class="bulletin-title-box">
      <h1 class="bulletin-main-title">Revue de Presse de la {edition}</h1>
      <div class="bulletin-sub-date">Édition du {date_str} &bull; Réf : <strong>{code_ref}</strong> &bull; {len(articles)} dépêche(s) retenue(s)</div>
    </div>

    {chief_html}
    {alerts_html}

    <div style="margin-bottom:24px;">
      <div style="font-size:12.5px;font-weight:800;color:#1e3a8a;text-transform:uppercase;letter-spacing:0.04em;margin-bottom:8px;">
        📋 Tableau Sommaire Exécutif
      </div>
      <table style="width:100%;border-collapse:collapse;border:1px solid #cbd5e1;font-size:12px;">
        <thead>
          <tr style="background:#1e3a8a;color:#ffffff;text-align:left;">
            <th style="padding:6px 8px;width:30px;text-align:center;">N°</th>
            <th style="padding:6px 8px;width:120px;">Théâtre</th>
            <th style="padding:6px 8px;">Titre de la dépêche</th>
            <th style="padding:6px 8px;width:140px;">Source &amp; Date</th>
            <th style="padding:6px 8px;width:60px;text-align:center;">Cote</th>
          </tr>
        </thead>
        <tbody>
          {summary_table_rows}
        </tbody>
      </table>
    </div>
"""

    has_content = False
    for rub_index, rub_name in enumerate(SDAT_RUBRIQUES, 1):
        rub_articles = rubriques_dict.get(rub_name, [])
        if not rub_articles:
            continue
        has_content = True
        out_html += f"""
    <div class="rubrique-banner">{rub_index}. {html_lib.escape(rub_name)}</div>
"""
        for art in rub_articles:
            st_label = SOURCE_TYPE_LABELS.get(art.get("source_type", ""), "Presse")
            pub_date = art.get("published_at", "")[:16].replace("T", " ")
            local_url = get_article_local_image_url(art.get("local_image_path"))
            img_html = ""
            if density_mode != "executif":
                if local_url:
                    img_html = f'<div class="article-image-wrap"><img src="{safe_html_url(local_url)}" alt="Illustration"></div>'
                elif is_valid_http_image_url(art.get("image_url")):
                    clean_url = art["image_url"].strip()
                    img_html = f'<div class="article-image-wrap"><img src="{safe_html_url(clean_url)}" alt="Illustration"></div>'

            # Recoupement multi-sources
            corrob_html = ""
            if art.get("corroborated_sources"):
                sources_str = ", ".join(art["corroborated_sources"])
                corrob_html = f'<div style="font-size:11px;font-weight:700;color:#166534;background:#f0fdf4;border-left:3px solid:#22c55e;padding:3px 8px;border-radius:3px;margin:4px 0 8px 0;">🔗 Recoupement multi-sources : couvert également par {html_lib.escape(sources_str)}</div>'

            body_html = ""
            body = (art.get("display_content") or "").strip()
            if body:
                paragraphs = [p.strip() for p in body.split("\n") if p.strip()]
                limit_p = 2 if density_mode == "executif" else 6
                body_html = "".join([f"<p>{html_lib.escape(p)}</p>" for p in paragraphs[:limit_p]])

            analyst_note = (art.get("analyst_note") or "").strip()
            rel_score = (art.get("reliability_score") or "").strip()
            note_html = ""
            if analyst_note or rel_score:
                score_badge = f'<span style="background:#1e3a8a;color:#fff;padding:1px 7px;border-radius:4px;font-size:10.5px;margin-left:6px;">Cotation OTAN : {html_lib.escape(rel_score)}</span>' if rel_score else ""
                note_html = f"""
      <div style="margin-top:10px;background:#eff6ff;border-left:4px solid #1d4ed8;padding:8px 12px;border-radius:4px;font-size:12px;color:#1e293b;">
        <div style="font-weight:800;color:#1e3a8a;margin-bottom:2px;">💡 Commentaire d'Analyse SDAT {score_badge}</div>
        <div style="font-style:italic;">{html_lib.escape(analyst_note) if analyst_note else "Cotation opérationnelle enregistrée."}</div>
      </div>"""

            safe_url = safe_html_url(art.get("url"))
            out_html += f"""
    <article class="article-entry">
      <h2 class="article-title">{html_lib.escape(art.get('display_title') or '')}</h2>
      <div class="article-meta">
        Source : <strong>{html_lib.escape(art.get('source_name') or '')}</strong> ({html_lib.escape(st_label)}) &bull; Date : {html_lib.escape(pub_date)} &bull; <a href="{safe_url}" target="_blank" rel="noopener noreferrer">Lien d'origine</a>
      </div>
      {corrob_html}
      {img_html}
      <div class="article-body">
        {body_html}
      </div>{note_html}
    </article>
"""

    if not has_content:
        out_html += """
    <p style="text-align: center; color: #64748b; padding: 40px 0;">
      Aucune dépêche n'a été marquée comme retenue pour cette édition.
    </p>
"""

    out_html += f"""
    <div style="margin-top:32px;border-top:1px dashed #94a3b8;padding-top:14px;display:flex;justify-content:space-between;font-size:11px;color:#64748b;">
      <div>
        Édition souveraine OpenVeille Desk &bull; Cellule SDAT<br>
        Document confidentiel soumis au secret professionnel — Loi Sûreté Nationale
      </div>
      <div style="text-align:right;">
        Visa du Chef de la Cellule de Veille :<br>
        <span style="display:inline-block;width:140px;border-bottom:1px solid #475569;margin-top:16px;"></span>
      </div>
    </div>
  </div>
</body>
</html>
"""
    return out_html


def generate_bulletin_messaging_summary(
    edition: str = "Matinée",
    custom_date: Optional[str] = None,
    period_filter: str = "all",
    chief_note: str = "",
    articles_list: Optional[List[Dict[str, Any]]] = None
) -> str:
    """Génère un sommaire exécutif structuré au format texte/émojis optimisé pour WhatsApp & Telegram."""
    date_str = custom_date or datetime.now(timezone.utc).strftime("%d/%m/%Y")
    date_slug = datetime.now(timezone.utc).strftime("%Y%m%d")
    ref_code = f"SDAT-RP-{date_slug}-{edition.upper().replace(' ', '')}"
    
    if articles_list is None:
        articles = get_starred_articles_for_bulletin(period_filter=period_filter, include_excluded=False)
    else:
        articles = articles_list

    lines = []
    lines.append(f"🚨 *REVUE DE PRESSE SDAT — ÉDITION {edition.upper()}*")
    lines.append(f"📅 *{date_str}* | Réf : `{ref_code}`")
    lines.append("🔒 _CONFIDENTIEL POLICE NATIONALE — DIFFUSION RESTREINTE SDAT_")
    lines.append("")

    if chief_note and chief_note.strip():
        lines.append("🎙️ *POINT DE SITUATION DU CHEF DE QUART :*")
        lines.append(f"_{chief_note.strip()}_")
        lines.append("")

    # Alertes prioritaires
    alerts = [a for a in articles if a.get("is_priority") or a.get("is_maritime")]
    if alerts:
        lines.append(f"⚠️ *SIGNAUX PRIORITAIRES ({len(alerts)}) :*")
        for al in alerts:
            score = f" [{al['reliability_score']}]" if al.get("reliability_score") else ""
            lines.append(f"• *{al['display_title']}* — {al['source_name']}{score}")
        lines.append("")

    # Regroupement par rubriques
    rubriques_dict: Dict[str, List[Dict[str, Any]]] = {rub: [] for rub in SDAT_RUBRIQUES}
    for art in articles:
        if "sdat_rubrique" not in art or not art["sdat_rubrique"] or art["sdat_rubrique"] not in SDAT_RUBRIQUES:
            art["sdat_rubrique"] = normalize_rubrique(art.get("sdat_rubrique"), art.get("keyword_term"))
        if "display_title" not in art:
            art["display_title"] = art.get("bulletin_title_override") or art.get("title_fr") or art.get("title", "")
        if "source_name" not in art:
            art["source_name"] = "Presse"
        if "url" not in art:
            art["url"] = "#"
        rub = art["sdat_rubrique"]
        if rub not in rubriques_dict:
            rubriques_dict[rub] = []
        rubriques_dict[rub].append(art)

    rub_icons = {
        "DJIBOUTI & SÛRETÉ NATIONALE": "🇩🇯",
        "SOMALIE & CORNE DE L'AFRIQUE": "🧭",
        "ÉTHIOPIE & DIPLOMATIE RÉGIONALE": "🏛️",
        "YÉMEN & MER ROUGE / BAB-EL-MANDEB": "⚓",
        "ACTUALITÉ INTERNATIONALE & TERRORISME": "🌐"
    }

    lines.append(f"📋 *SOMMAIRE OPÉRATIONNEL ({len(articles)} dépêches retenues) :*")
    for rub_name in SDAT_RUBRIQUES:
        r_arts = rubriques_dict.get(rub_name, [])
        if not r_arts:
            continue
        icon = rub_icons.get(rub_name, "📁")
        lines.append(f"\n{icon} *{rub_name}* ({len(r_arts)})")
        for a in r_arts:
            score_txt = f" [{a['reliability_score']}]" if a.get("reliability_score") else ""
            pub_time = (a.get("published_at") or "")[11:16]
            time_txt = f" ({pub_time})" if pub_time else ""
            lines.append(f"  ▪ *{a['display_title']}*{score_txt}")
            lines.append(f"    _Source : {a['source_name']}{time_txt}_")
            if a.get("analyst_note"):
                lines.append(f"    💡 _{a['analyst_note'].strip()}_")

    lines.append("")
    lines.append("🔗 _Accès au Desk SDAT : http://127.0.0.1:8080_")
    return "\n".join(lines)


def render_archived_bulletin_html(archive_id: int) -> str:
    """Rend la page HTML complète d'une édition de revue de presse archivée à partir de son snapshot_json."""
    from app.database import get_archived_bulletin_by_id
    archive = get_archived_bulletin_by_id(archive_id)
    if not archive:
        return "<html><body><h1>Archive de revue de presse introuvable.</h1></body></html>"

    try:
        articles = json.loads(archive.get("snapshot_json") or "[]")
    except Exception:
        articles = []

    return render_sdat_bulletin_html(
        edition=archive.get("edition", "Matinée"),
        custom_date=archive.get("edition_date"),
        period_filter=archive.get("period_filter", "all"),
        density_mode=archive.get("density_mode", "complet"),
        chief_note=archive.get("chief_note", ""),
        articles_list=articles,
        ref_code=archive.get("ref_code")
    )



def render_single_article_fiche_html(article_id: int) -> str:
    """
    Génère une Fiche d'Incident / Renseignement unitaire A4 haute fidélité
    normée pour la Direction Générale de la Police Nationale (DGPN/SDAT).
    Prête pour impression immédiate ou archivage PDF (window.print).
    """
    with get_db_connection() as conn:
        row = conn.execute("""
            SELECT 
                a.id, a.title, COALESCE(a.title_fr, a.title) as display_title,
                a.url, a.source_name, COALESCE(s.source_type, 'presse_indep') as source_type,
                a.published_at, a.summary, a.content_clean,
                COALESCE(a.content_fr, a.content_clean, a.summary) as display_content,
                a.image_url, a.local_image_path, a.is_sanctuarized,
                a.keyword_term, a.sdat_rubrique, a.bulletin_order,
                a.detected_entities_json,
                COALESCE(a.analyst_note, '') as analyst_note,
                COALESCE(a.reliability_score, '') as reliability_score,
                COALESCE(a.engine, 'google') as engine,
                a.created_at
            FROM articles a
            LEFT JOIN sources s ON a.source_id = s.id
            WHERE a.id = ?
        """, (article_id,)).fetchone()

        if not row:
            return "<html><body><h1>Fiche d'incident introuvable.</h1></body></html>"

        tags_rows = conn.execute("""
            SELECT t.name, t.color, at.matched_term, r.name as rule_name
            FROM tags t
            JOIN article_tags at ON at.tag_id = t.id
            LEFT JOIN rules r ON r.id = at.rule_id
            WHERE at.article_id = ?
            ORDER BY t.name ASC
        """, (article_id,)).fetchall()
        tags = [dict(t) for t in tags_rows]

    art = dict(row)
    rubrique = normalize_rubrique(art.get("sdat_rubrique"), art.get("keyword_term"))
    pub_date = (art.get("published_at") or "")[:16].replace("T", " à ")
    gen_date = datetime.now().strftime("%d/%m/%Y à %H:%M")
    st_label = SOURCE_TYPE_LABELS.get(art.get("source_type", ""), "Presse")

    # Décodage des entités
    entities = []
    if art.get("detected_entities_json"):
        try:
            entities = json.loads(art["detected_entities_json"])
        except Exception:
            pass

    # Décodage cotation OTAN
    score = (art.get("reliability_score") or "").upper().strip()
    score_desc = ""
    nato_source_map = {
        "A": "Complètement fiable (aucun doute)",
        "B": "Généralement fiable (antécédents vérifiés)",
        "C": "Assez fiable (parfois biaisé)",
        "D": "Rarement fiable (source douteuse)",
        "E": "Non fiable (désinformation probable)",
        "F": "Fiabilité non évaluable"
    }
    nato_info_map = {
        "1": "Recoupée et confirmée par d'autres sources",
        "2": "Probablement vraie (concordance d'indices)",
        "3": "Possiblement vraie (non contredite)",
        "4": "Douteuse (peu plausible)",
        "5": "Improbable (semble erronée)",
        "6": "Vérité non évaluable"
    }
    if len(score) >= 2:
        s_part = nato_source_map.get(score[0], "Source qualifiée")
        i_part = nato_info_map.get(score[1], "Information qualifiée")
        score_desc = f"{s_part} &bull; {i_part}"
    elif score:
        score_desc = "Cotation opérationnelle enregistrée"

    # Badges tags
    tags_html = ""
    if tags:
        badges = []
        for tg in tags:
            c = html_lib.escape(tg.get("color") or "#3b82f6", quote=True)
            t_name = html_lib.escape(tg.get("name") or "")
            txt = f"#{t_name}"
            if tg.get("matched_term"):
                txt += f" (⚡ {html_lib.escape(tg.get('matched_term'))})"
            badges.append(f'<span style="background:{c};color:#fff;padding:2px 8px;border-radius:10px;font-size:11px;font-weight:700;margin-right:6px;">{txt}</span>')
        tags_html = " ".join(badges)

    # Badges entités
    ents_html = ""
    if entities:
        badges = []
        for e in entities[:6]:
            c = html_lib.escape(e.get("color") or "#475569", quote=True)
            e_name = html_lib.escape(e.get("name") or "")
            badges.append(f'<span style="background:#e2e8f0;color:#0f172a;border-left:3px solid {c};padding:2px 7px;border-radius:3px;font-size:11px;font-weight:600;margin-right:4px;">{e_name}</span>')
        ents_html = " ".join(badges)

    # Image
    img_html = ""
    local_url = get_article_local_image_url(art.get("local_image_path"))
    if local_url:
        img_html = f'<div style="text-align:center;margin:14px 0;"><img src="{safe_html_url(local_url)}" style="max-height:220px;max-width:100%;border-radius:6px;border:1px solid #cbd5e1;" alt="Illustration"></div>'
    elif is_valid_http_image_url(art.get("image_url")):
        clean_url = art["image_url"].strip()
        img_html = f'<div style="text-align:center;margin:14px 0;"><img src="{safe_html_url(clean_url)}" style="max-height:220px;max-width:100%;border-radius:6px;border:1px solid #cbd5e1;" alt="Illustration"></div>'

    # Paragraphes du corps
    body = (art.get("display_content") or "").strip()
    body_paragraphs = ""
    if body:
        paragraphs = [p.strip() for p in body.split("\n") if p.strip()]
        body_paragraphs = "".join([f'<p style="margin:8px 0;line-height:1.6;font-size:13.5px;text-align:justify;color:#1e293b;">{html_lib.escape(p)}</p>' for p in paragraphs[:12]])
    else:
        body_paragraphs = '<p style="font-style:italic;color:#64748b;">Corps complet non disponible ou en attente d\'aspiration.</p>'

    analyst_note = (art.get("analyst_note") or "").strip()
    safe_url = safe_html_url(art.get("url"))
    title_escaped = html_lib.escape(art.get("display_title") or "")
    source_escaped = html_lib.escape(art.get("source_name") or "")
    rubrique_escaped = html_lib.escape(rubrique)
    engine_escaped = html_lib.escape(art.get('engine', 'google').upper())
    pub_date_escaped = html_lib.escape(pub_date)
    st_label_escaped = html_lib.escape(st_label)

    return f"""<!DOCTYPE html>
<html lang="fr">
<head>
  <meta charset="utf-8">
  <title>Fiche SDAT #{art['id']:06d} — {title_escaped[:60]}</title>
  <style>
    @page {{
      size: A4;
      margin: 14mm 15mm 15mm 15mm;
    }}
    * {{
      box-sizing: border-box;
      -webkit-print-color-adjust: exact !important;
      print-color-adjust: exact !important;
    }}
    body {{
      font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, Helvetica, Arial, sans-serif;
      color: #0f172a;
      background: #f1f5f9;
      margin: 0;
      padding: 20px;
    }}
    .fiche-container {{
      max-width: 820px;
      margin: 0 auto;
      background: #fff;
      padding: 32px 36px;
      box-shadow: 0 4px 16px rgba(0,0,0,0.1);
      border-radius: 8px;
    }}
    .toolbar {{
      max-width: 820px;
      margin: 0 auto 16px auto;
      display: flex;
      justify-content: space-between;
      align-items: center;
    }}
    .btn {{
      padding: 9px 18px;
      border-radius: 6px;
      font-weight: 700;
      font-size: 13px;
      cursor: pointer;
      border: none;
      text-decoration: none;
      display: inline-flex;
      align-items: center;
      gap: 6px;
    }}
    .btn-print {{ background: #1e3a8a; color: #fff; }}
    .btn-print:hover {{ background: #1d4ed8; }}
    .btn-back {{ background: #e2e8f0; color: #334155; }}
    .btn-back:hover {{ background: #cbd5e1; }}
    .header-table {{
      width: 100%;
      border-bottom: 2px solid #0f172a;
      padding-bottom: 12px;
      margin-bottom: 16px;
    }}
    .republic {{
      font-size: 13px;
      font-weight: 800;
      text-transform: uppercase;
      letter-spacing: 0.04em;
      color: #0f172a;
    }}
    .sdat-title {{
      font-size: 15px;
      font-weight: 900;
      color: #1e3a8a;
      text-transform: uppercase;
      letter-spacing: 0.05em;
      margin-top: 2px;
    }}
    .cell-title {{
      font-size: 12px;
      font-weight: 700;
      color: #475569;
    }}
    .fiche-badge {{
      display: inline-block;
      background: #dc2626;
      color: #fff;
      font-weight: 900;
      font-size: 12px;
      padding: 4px 12px;
      border-radius: 4px;
      text-transform: uppercase;
      letter-spacing: 0.08em;
    }}
    .ref-box {{
      text-align: right;
      font-size: 11.5px;
      color: #475569;
    }}
    .classified-banner {{
      background: #fee2e2;
      border: 1px solid #f87171;
      color: #991b1b;
      font-size: 11px;
      font-weight: 800;
      text-align: center;
      padding: 4px 0;
      border-radius: 4px;
      text-transform: uppercase;
      letter-spacing: 0.06em;
      margin-bottom: 16px;
    }}
    .grid-meta {{
      display: grid;
      grid-template-columns: 1fr 1fr;
      gap: 10px;
      background: #f8fafc;
      border: 1px solid #e2e8f0;
      border-radius: 6px;
      padding: 12px 14px;
      font-size: 12px;
      margin-bottom: 16px;
    }}
    .meta-item strong {{ color: #1e293b; }}
    .nato-card {{
      background: #eff6ff;
      border: 1px solid #93c5fd;
      border-left: 5px solid #2563eb;
      border-radius: 6px;
      padding: 10px 14px;
      margin-bottom: 16px;
    }}
    .analyst-box {{
      background: #fefce8;
      border: 1px solid #fef08a;
      border-left: 5px solid #eab308;
      border-radius: 6px;
      padding: 12px 16px;
      margin-bottom: 18px;
    }}
    .footer-sign {{
      margin-top: 28px;
      border-top: 1px dashed #94a3b8;
      padding-top: 12px;
      display: flex;
      justify-content: space-between;
      font-size: 11px;
      color: #64748b;
    }}
    @media print {{
      body {{ background: #fff; padding: 0; }}
      .fiche-container {{ box-shadow: none; padding: 0; max-width: 100%; }}
      .toolbar {{ display: none !important; }}
    }}
  </style>
</head>
<body>
  <div class="toolbar">
    <button class="btn btn-back" onclick="window.history.back()">← Retour au Desk</button>
    <button class="btn btn-print" onclick="window.print()">🖨️ Imprimer la Fiche A4 (PDF)</button>
  </div>

  <div class="fiche-container">
    <div class="classified-banner">
      CONFIDENTIEL POLICE NATIONALE &bull; USAGE INTERNE EXCLUSIF &bull; LOI SÛRETÉ NATIONALE
    </div>

    <table class="header-table">
      <tr>
        <td style="vertical-align: top;">
          <div class="republic">République de Djibouti — Ministère de l'Intérieur</div>
          <div class="sdat-title">Direction Générale de la Police Nationale &bull; Sous-Direction Anti-Terroriste (SDAT)</div>
          <div class="cell-title">Cellule de Veille Stratégique &amp; Renseignement Cyber</div>
        </td>
        <td style="vertical-align: top; text-align: right;">
          <span class="fiche-badge">FICHE DE RENSEIGNEMENT</span>
          <div class="ref-box" style="margin-top: 6px;">
            Réf : <strong>SDAT-FICHE-{art['id']:06d}</strong><br>
            Émise le : {gen_date}
          </div>
        </td>
      </tr>
    </table>

    <div style="font-size: 11.5px; font-weight: 800; color: #1e3a8a; text-transform: uppercase; letter-spacing: 0.05em; margin-bottom: 4px;">
      Théâtre : {rubrique_escaped}
    </div>
    <h1 style="font-size: 20px; font-weight: 900; line-height: 1.3; color: #0f172a; margin: 0 0 10px 0;">
      {title_escaped}
    </h1>

    <div style="margin-bottom: 12px;">
      {tags_html}
    </div>

    <div class="grid-meta">
      <div class="meta-item"><strong>Source :</strong> {source_escaped} ({st_label_escaped})</div>
      <div class="meta-item"><strong>Horodatage source :</strong> {pub_date_escaped}</div>
      <div class="meta-item"><strong>Moteur d'acquisition :</strong> {engine_escaped}</div>
      <div class="meta-item"><strong>Lien d'origine :</strong> <a href="{safe_url}" target="_blank" rel="noopener noreferrer" style="color:#2563eb;text-decoration:none;">Accéder à la publication &rarr;</a></div>
      <div class="meta-item" style="grid-column: span 2;"><strong>Entités clés :</strong> {ents_html or "Non spécifiées"}</div>
    </div>

    <div class="nato-card">
      <div style="display:flex;justify-content:space-between;align-items:center;">
        <div>
          <span style="font-size:12px;font-weight:800;color:#1e3a8a;text-transform:uppercase;">
            Cotation Renseignement OTAN (Standard STANAG 2022) :
          </span>
          <span style="display:inline-block;background:#1e3a8a;color:#fff;font-weight:900;font-size:13px;padding:2px 8px;border-radius:4px;margin-left:6px;">
            {html_lib.escape(score) if score else "NON COTÉ"}
          </span>
        </div>
      </div>
      <div style="font-size:11.5px;color:#334155;margin-top:4px;">
        {html_lib.escape(score_desc) if score_desc else "Aucune cotation d'indice n'a encore été attribuée à cette source."}
      </div>
    </div>

    <div class="analyst-box">
      <div style="font-size:12.5px;font-weight:900;color:#854d0e;text-transform:uppercase;letter-spacing:0.04em;margin-bottom:4px;">
        📝 Évaluation Analytique &amp; Synthèse de l'Officier de Veille
      </div>
      <div style="font-size:13.5px;color:#1c1917;line-height:1.5;">
        {html_lib.escape(analyst_note) if analyst_note else "<em>Aucune observation particulière consignée par l'analyste.</em>"}
      </div>
    </div>

    {img_html}

    <div style="margin-top:14px;">
      <div style="font-size:12.5px;font-weight:900;color:#1e3a8a;text-transform:uppercase;letter-spacing:0.04em;border-bottom:1px solid #cbd5e1;padding-bottom:4px;margin-bottom:8px;">
        📄 Compte-Rendu Intégral des Faits
      </div>
      {body_paragraphs}
    </div>

    <div class="footer-sign">
      <div>
        Édité souverainement par OpenVeille Desk &bull; Cellule SDAT<br>
        Document confidentiel soumis au secret professionnel
      </div>
      <div style="text-align:right;">
        Visa de l'Officier de Veille :<br>
        <span style="display:inline-block;width:120px;border-bottom:1px solid #475569;margin-top:14px;"></span>
      </div>
    </div>
  </div>
</body>
</html>"""
