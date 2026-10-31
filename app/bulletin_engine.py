"""
Module de génération officiel de la « Revue de Presse SDAT » (Axe 7).
Prend en charge :
1. L'export au format Word (.docx) normé avec python-docx
2. L'aperçu et l'export PDF (via vue d'impression A4 haute fidélité Jinja2)
"""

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


def get_starred_articles_for_bulletin() -> List[Dict[str, Any]]:
    """Récupère tous les articles étoilés du jour, classés par rubrique et par bulletin_order."""
    with get_db_connection() as conn:
        rows = conn.execute("""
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
                COALESCE(a.engine, 'google') as engine
            FROM articles a
            LEFT JOIN sources s ON a.source_id = s.id
            WHERE a.is_bookmarked = 1
            ORDER BY a.bulletin_order ASC, a.published_at DESC
        """).fetchall()

        articles = []
        for r in rows:
            art = dict(r)
            art["sdat_rubrique"] = normalize_rubrique(art.get("sdat_rubrique"), art.get("keyword_term"))
            articles.append(art)
        return articles


def generate_sdat_bulletin_docx(edition: str = "Matinée", custom_date: Optional[str] = None) -> bytes:
    """
    Génère le document Word (.docx) officiel de la Revue de Presse SDAT.
    Intègre les en-têtes républicains, la mise en page normée,
    les photos sanctuarisées en JPEG pur (sans bug de WebP) et les textes traduits.
    """
    doc = docx.Document()

    # Définition des marges (2.0 cm)
    for section in doc.sections:
        section.top_margin = Inches(0.8)
        section.bottom_margin = Inches(0.8)
        section.left_margin = Inches(0.8)
        section.right_margin = Inches(0.8)

    date_str = custom_date or datetime.now(timezone.utc).strftime("%d/%m/%Y")

    # 1. En-tête réglementaire SDAT
    header_p = doc.add_paragraph()
    header_p.alignment = WD_ALIGN_PARAGRAPH.CENTER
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
    run_sdat.font.color.rgb = RGBColor(30, 58, 138)  # Bleu institutionnel

    run_cell = header_p.add_run("CELLULE DE VEILLE NUMÉRIQUE & STRATÉGIQUE\n")
    run_cell.font.name = "Arial"
    run_cell.font.size = Pt(9.5)
    run_cell.font.bold = True
    run_cell.font.color.rgb = RGBColor(100, 116, 139)

    # 2. Titre officiel du Bulletin
    title_p = doc.add_paragraph()
    title_p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    title_p.paragraph_format.space_before = Pt(12)
    title_p.paragraph_format.space_after = Pt(16)

    title_run = title_p.add_run(f"REVUE DE PRESSE DE LA {edition.upper()}\n")
    title_run.font.name = "Arial"
    title_run.font.size = Pt(15)
    title_run.font.bold = True
    title_run.font.color.rgb = RGBColor(15, 23, 42)

    date_run = title_p.add_run(f"Édition du {date_str}")
    date_run.font.name = "Arial"
    date_run.font.size = Pt(11)
    date_run.font.italic = True
    date_run.font.color.rgb = RGBColor(71, 85, 105)

    # Ligne de séparation
    sep_p = doc.add_paragraph()
    sep_p.paragraph_format.space_after = Pt(14)
    sep_run = sep_p.add_run("―" * 45)
    sep_run.font.color.rgb = RGBColor(203, 213, 225)
    sep_p.alignment = WD_ALIGN_PARAGRAPH.CENTER

    articles = get_starred_articles_for_bulletin()

    if not articles:
        empty_p = doc.add_paragraph("Aucune dépêche n'a été sélectionnée (⭐) pour cette édition.")
        empty_p.alignment = WD_ALIGN_PARAGRAPH.CENTER
        bio = io.BytesIO()
        doc.save(bio)
        return bio.getvalue()

    # Regroupement par rubriques
    rubriques_dict: Dict[str, List[Dict[str, Any]]] = {rub: [] for rub in SDAT_RUBRIQUES}
    entity_counts: Dict[str, int] = {}
    for art in articles:
        rub = art["sdat_rubrique"]
        if rub not in rubriques_dict:
            rubriques_dict[rub] = []
        rubriques_dict[rub].append(art)
        if art.get("detected_entities_json"):
            try:
                ents = json.loads(art["detected_entities_json"])
                for e in ents:
                    ename = e.get("name")
                    if ename:
                        entity_counts[ename] = entity_counts.get(ename, 0) + 1
            except Exception:
                pass

    # 2b. Encadré Synthèse Exécutive & Points Clés en tête du Bulletin Word (.docx)
    exec_p = doc.add_paragraph()
    exec_p.paragraph_format.space_before = Pt(4)
    exec_p.paragraph_format.space_after = Pt(6)
    exec_title_run = exec_p.add_run(f"SYNTHÈSE EXÉCUTIVE — {len(articles)} DÉPÊCHE(S) RETENUE(S)\n")
    exec_title_run.font.name = "Arial"
    exec_title_run.font.size = Pt(10.5)
    exec_title_run.font.bold = True
    exec_title_run.font.color.rgb = RGBColor(30, 58, 138)

    if entity_counts:
        top_ents = sorted(entity_counts.items(), key=lambda x: x[1], reverse=True)[:8]
        ent_str = ", ".join([f"{k} ({v})" for k, v in top_ents])
        ent_run = exec_p.add_run(f"Acteurs & Zones clés identifiés : {ent_str}\n")
        ent_run.font.name = "Arial"
        ent_run.font.size = Pt(9)
        ent_run.font.italic = True
        ent_run.font.color.rgb = RGBColor(71, 85, 105)

    for rub_idx, rub_n in enumerate(SDAT_RUBRIQUES, 1):
        r_arts = rubriques_dict.get(rub_n, [])
        if r_arts:
            lead_title = r_arts[0]["display_title"]
            if len(lead_title) > 95:
                lead_title = lead_title[:92] + "..."
            r_line = exec_p.add_run(f"• {rub_n} ({len(r_arts)}) : ")
            r_line.font.name = "Arial"
            r_line.font.size = Pt(9)
            r_line.font.bold = True
            r_line.font.color.rgb = RGBColor(15, 23, 42)
            r_lead = exec_p.add_run(f"{lead_title}\n")
            r_lead.font.name = "Arial"
            r_lead.font.size = Pt(9)
            r_lead.font.color.rgb = RGBColor(51, 65, 85)

    # 3. Parcours des rubriques
    for rub_index, rub_name in enumerate(SDAT_RUBRIQUES, 1):
        rub_articles = rubriques_dict.get(rub_name, [])
        if not rub_articles:
            continue

        # Bandeau de rubrique
        rub_p = doc.add_paragraph()
        rub_p.paragraph_format.space_before = Pt(18)
        rub_p.paragraph_format.space_after = Pt(10)
        rub_p.paragraph_format.keep_with_next = True

        rub_run = rub_p.add_run(f"{rub_index}. {rub_name}")
        rub_run.font.name = "Arial"
        rub_run.font.size = Pt(13)
        rub_run.font.bold = True
        rub_run.font.color.rgb = RGBColor(30, 58, 138)

        # Articles de la rubrique
        for art in rub_articles:
            # Titre de l'article (Français)
            art_title_p = doc.add_paragraph()
            art_title_p.paragraph_format.space_before = Pt(8)
            art_title_p.paragraph_format.space_after = Pt(3)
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
            meta_p.paragraph_format.space_after = Pt(6)
            meta_p.paragraph_format.keep_with_next = True

            st_label = SOURCE_TYPE_LABELS.get(art.get("source_type", ""), "Presse")
            pub_date = art.get("published_at", "")[:16].replace("T", " ")
            meta_text = f"Source : {art['source_name']} ({st_label})  |  Date : {pub_date}  |  Lien : {art['url']}"
            m_run = meta_p.add_run(meta_text)
            m_run.font.name = "Arial"
            m_run.font.size = Pt(8.5)
            m_run.font.italic = True
            m_run.font.color.rgb = RGBColor(100, 116, 139)

            # Image de Une (Sanctuarisée en JPEG)
            local_img = art.get("local_image_path")
            img_inserted = False
            if local_img:
                filename = os.path.basename(local_img)
                abs_path = os.path.join(MEDIA_DIR, filename)
                if os.path.exists(abs_path) and os.path.getsize(abs_path) > 500:
                    try:
                        doc.add_picture(abs_path, width=Inches(5.4))
                        last_p = doc.paragraphs[-1]
                        last_p.alignment = WD_ALIGN_PARAGRAPH.CENTER
                        last_p.paragraph_format.space_after = Pt(6)
                        img_inserted = True
                    except Exception as e:
                        logger.warning(f"Impossible d'insérer l'image {abs_path} dans le docx: {e}")

            # Corps d'article nettoyé et traduit
            body = (art.get("display_content") or "").strip()
            if body:
                # Éviter les pavés trop longs dans le docx : 4 premiers paragraphes significatifs
                paragraphs = [p.strip() for p in body.split("\n") if p.strip()]
                for p_text in paragraphs[:6]:
                    bp = doc.add_paragraph()
                    bp.paragraph_format.space_after = Pt(4)
                    bp.paragraph_format.line_spacing = 1.15
                    b_run = bp.add_run(p_text)
                    b_run.font.name = "Arial"
                    b_run.font.size = Pt(9.5)
                    b_run.font.color.rgb = RGBColor(51, 65, 85)

            # Note d'Analyste & Cotation de Fiabilité SDAT (si renseignée)
            analyst_note = (art.get("analyst_note") or "").strip()
            rel_score = (art.get("reliability_score") or "").strip()
            if analyst_note or rel_score:
                note_p = doc.add_paragraph()
                note_p.paragraph_format.space_before = Pt(4)
                note_p.paragraph_format.space_after = Pt(6)
                note_p.paragraph_format.left_indent = Inches(0.25)
                header_label = "💡 COMMENTAIRE D'ANALYSE SDAT"
                if rel_score:
                    header_label += f" [Cotation : {rel_score}]"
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

            # Séparateur subtil entre articles
            sep_sub = doc.add_paragraph()
            sep_sub.paragraph_format.space_after = Pt(8)
            s_run = sep_sub.add_run("· · ·")
            s_run.font.color.rgb = RGBColor(226, 232, 240)
            sep_sub.alignment = WD_ALIGN_PARAGRAPH.CENTER

    bio = io.BytesIO()
    doc.save(bio)
    return bio.getvalue()


def render_sdat_bulletin_html(edition: str = "Matinée", custom_date: Optional[str] = None) -> str:
    """
    Rend la page HTML de la Revue de Presse SDAT avec styles A4 d'impression
    prêts pour l'export PDF (via Ctrl+P / Impression du navigateur).
    """
    date_str = custom_date or datetime.now(timezone.utc).strftime("%d/%m/%Y")
    articles = get_starred_articles_for_bulletin()

    rubriques_dict: Dict[str, List[Dict[str, Any]]] = {rub: [] for rub in SDAT_RUBRIQUES}
    for art in articles:
        rub = art["sdat_rubrique"]
        if rub not in rubriques_dict:
            rubriques_dict[rub] = []
        rubriques_dict[rub].append(art)

    html = f"""<!DOCTYPE html>
<html lang="fr">
<head>
  <meta charset="UTF-8">
  <title>Revue de Presse SDAT — {edition} du {date_str}</title>
  <style>
    @page {{
      size: A4;
      margin: 18mm 15mm 18mm 15mm;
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
      padding: 40px;
      box-shadow: 0 4px 20px rgba(0, 0, 0, 0.08);
      border-radius: 8px;
    }}
    .bulletin-header {{
      text-align: center;
      border-bottom: 2px solid #0f172a;
      padding-bottom: 18px;
      margin-bottom: 24px;
    }}
    .official-republic {{
      font-size: 13px;
      font-weight: 800;
      letter-spacing: 0.12em;
      color: #0f172a;
      text-transform: uppercase;
      margin-bottom: 2px;
    }}
    .official-sdat {{
      font-size: 16px;
      font-weight: 900;
      color: #1e3a8a;
      letter-spacing: 0.08em;
      text-transform: uppercase;
      margin: 4px 0;
    }}
    .official-cell {{
      font-size: 11px;
      font-weight: 700;
      color: #64748b;
      letter-spacing: 0.1em;
      text-transform: uppercase;
    }}
    .bulletin-title-box {{
      text-align: center;
      margin: 20px 0 30px;
    }}
    .bulletin-main-title {{
      font-size: 22px;
      font-weight: 900;
      color: #0f172a;
      text-transform: uppercase;
      margin: 0 0 6px 0;
    }}
    .bulletin-sub-date {{
      font-size: 14px;
      font-weight: 600;
      color: #475569;
    }}
    .rubrique-banner {{
      background: #1e3a8a;
      color: #ffffff;
      font-size: 13px;
      font-weight: 800;
      text-transform: uppercase;
      letter-spacing: 0.06em;
      padding: 6px 14px;
      border-radius: 4px;
      margin: 28px 0 16px 0;
      page-break-after: avoid;
    }}
    .article-entry {{
      margin-bottom: 24px;
      padding-bottom: 18px;
      border-bottom: 1px dashed #cbd5e1;
      page-break-inside: avoid;
    }}
    .article-entry:last-child {{
      border-bottom: none;
    }}
    .article-title {{
      font-size: 16px;
      font-weight: 800;
      color: #0f172a;
      margin: 0 0 6px 0;
      line-height: 1.3;
    }}
    .article-meta {{
      font-size: 11px;
      color: #64748b;
      margin-bottom: 10px;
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
      font-size: 13px;
      color: #334155;
      line-height: 1.5;
    }}
    .article-body p {{
      margin: 6px 0;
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
      transition: all 0.15s ease;
    }}
    .btn-print {{
      background: #2563eb;
      color: #fff;
    }}
    .btn-print:hover {{ background: #1d4ed8; }}
    .btn-docx {{
      background: #059669;
      color: #fff;
    }}
    .btn-docx:hover {{ background: #047857; }}
    @media print {{
      body {{
        background: #fff;
        padding: 0;
      }}
      .bulletin-sheet {{
        box-shadow: none;
        padding: 0;
        max-width: 100%;
      }}
      .toolbar-actions {{
        display: none !important;
      }}
    }}
  </style>
</head>
<body>
  <div class="toolbar-actions">
    <button class="btn-action btn-print" onclick="window.print()">🖨️ Imprimer en PDF (A4)</button>
    <a class="btn-action btn-docx" href="/api/bulletin/export/docx?edition={edition}">📥 Télécharger Word (.docx)</a>
  </div>

  <div class="bulletin-sheet">
    <div class="bulletin-header">
      <div class="official-republic">République de Djibouti — Police Nationale</div>
      <div class="official-sdat">Sous-Direction Anti-Terroriste (SDAT)</div>
      <div class="official-cell">Cellule de Veille Numérique & Stratégique</div>
    </div>

    <div class="bulletin-title-box">
      <h1 class="bulletin-main-title">Revue de Presse de la {edition}</h1>
      <div class="bulletin-sub-date">Édition du {date_str} &bull; {len(articles)} dépêche(s) sélectionnée(s)</div>
    </div>
"""

    if articles:
        ent_counts_html: Dict[str, int] = {}
        for a in articles:
            if a.get("detected_entities_json"):
                try:
                    for e in json.loads(a["detected_entities_json"]):
                        en = e.get("name")
                        if en:
                            ent_counts_html[en] = ent_counts_html.get(en, 0) + 1
                except Exception:
                    pass
        top_ents_str = ""
        if ent_counts_html:
            top_list = sorted(ent_counts_html.items(), key=lambda x: x[1], reverse=True)[:8]
            badges = " ".join([f'<span style="display:inline-block;background:#e2e8f0;color:#0f172a;padding:2px 8px;border-radius:12px;font-size:11px;font-weight:700;margin:2px;">{k} ({v})</span>' for k, v in top_list])
            top_ents_str = f'<div style="margin-top:8px;font-size:12px;color:#475569;"><strong>Acteurs &amp; points focaux du jour :</strong> {badges}</div>'

        summary_rows = ""
        for r_name in SDAT_RUBRIQUES:
            r_list = rubriques_dict.get(r_name, [])
            if r_list:
                lead = r_list[0]["display_title"]
                summary_rows += f'<li style="margin:4px 0;font-size:12.5px;"><strong>{r_name} ({len(r_list)}) :</strong> {lead}</li>'

        html += f"""
    <div style="background:#f8fafc;border:1px solid #cbd5e1;border-left:4px solid #1e3a8a;border-radius:6px;padding:14px 18px;margin-bottom:24px;">
      <div style="font-size:13px;font-weight:800;color:#1e3a8a;text-transform:uppercase;letter-spacing:0.05em;margin-bottom:6px;">
        📋 Synthèse Exécutive &amp; Sommaire Opérationnel
      </div>
      <ul style="margin:6px 0;padding-left:18px;color:#1e293b;">
        {summary_rows}
      </ul>
      {top_ents_str}
    </div>
"""

    has_content = False
    for rub_index, rub_name in enumerate(SDAT_RUBRIQUES, 1):
        rub_articles = rubriques_dict.get(rub_name, [])
        if not rub_articles:
            continue
        has_content = True
        html += f"""
    <div class="rubrique-banner">{rub_index}. {rub_name}</div>
"""
        for art in rub_articles:
            st_label = SOURCE_TYPE_LABELS.get(art.get("source_type", ""), "Presse")
            pub_date = art.get("published_at", "")[:16].replace("T", " ")
            local_img = art.get("local_image_path")
            img_html = ""
            if local_img:
                img_html = f'<div class="article-image-wrap"><img src="{local_img}" alt="Illustration"></div>'
            elif art.get("image_url"):
                img_html = f'<div class="article-image-wrap"><img src="{art["image_url"]}" alt="Illustration"></div>'

            body_html = ""
            body = (art.get("display_content") or "").strip()
            if body:
                paragraphs = [p.strip() for p in body.split("\n") if p.strip()]
                body_html = "".join([f"<p>{p}</p>" for p in paragraphs[:6]])

            analyst_note = (art.get("analyst_note") or "").strip()
            rel_score = (art.get("reliability_score") or "").strip()
            note_html = ""
            if analyst_note or rel_score:
                score_badge = f'<span style="background:#1e3a8a;color:#fff;padding:1px 7px;border-radius:4px;font-size:10.5px;margin-left:6px;">Cotation : {rel_score}</span>' if rel_score else ""
                note_html = f"""
      <div style="margin-top:10px;background:#eff6ff;border-left:4px solid #1d4ed8;padding:10px 14px;border-radius:4px;font-size:12.5px;color:#1e293b;">
        <div style="font-weight:800;color:#1e3a8a;margin-bottom:3px;">💡 Commentaire d'Analyse SDAT {score_badge}</div>
        <div style="font-style:italic;">{analyst_note or "Cotation opérationnelle enregistrée."}</div>
      </div>"""

            html += f"""
    <article class="article-entry">
      <h2 class="article-title">{art['display_title']}</h2>
      <div class="article-meta">
        Source : <strong>{art['source_name']}</strong> ({st_label}) &bull; Date : {pub_date} &bull; <a href="{art['url']}" target="_blank" rel="noopener">Lien d'origine</a>
      </div>
      {img_html}
      <div class="article-body">
        {body_html}
      </div>{note_html}
    </article>
"""

    if not has_content:
        html += """
    <p style="text-align: center; color: #64748b; padding: 40px 0;">
      Aucune dépêche n'a été marquée comme retenue (⭐) pour cette édition.
    </p>
"""

    html += """
  </div>
</body>
</html>
"""
    return html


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
            c = tg.get("color") or "#3b82f6"
            txt = f"#{tg.get('name')}"
            if tg.get("matched_term"):
                txt += f" (⚡ {tg.get('matched_term')})"
            badges.append(f'<span style="background:{c};color:#fff;padding:2px 8px;border-radius:10px;font-size:11px;font-weight:700;margin-right:6px;">{txt}</span>')
        tags_html = " ".join(badges)

    # Badges entités
    ents_html = ""
    if entities:
        badges = []
        for e in entities[:6]:
            c = e.get("color") or "#475569"
            badges.append(f'<span style="background:#e2e8f0;color:#0f172a;border-left:3px solid {c};padding:2px 7px;border-radius:3px;font-size:11px;font-weight:600;margin-right:4px;">{e.get("name")}</span>')
        ents_html = " ".join(badges)

    # Image
    img_html = ""
    local_img = art.get("local_image_path")
    if local_img and os.path.exists(local_img):
        img_html = f'<div style="text-align:center;margin:14px 0;"><img src="{local_img}" style="max-height:220px;max-width:100%;border-radius:6px;border:1px solid #cbd5e1;" alt="Illustration"></div>'
    elif art.get("image_url"):
        img_html = f'<div style="text-align:center;margin:14px 0;"><img src="{art["image_url"]}" style="max-height:220px;max-width:100%;border-radius:6px;border:1px solid #cbd5e1;" alt="Illustration"></div>'

    # Paragraphes du corps
    body = (art.get("display_content") or "").strip()
    body_paragraphs = ""
    if body:
        paragraphs = [p.strip() for p in body.split("\n") if p.strip()]
        body_paragraphs = "".join([f'<p style="margin:8px 0;line-height:1.6;font-size:13.5px;text-align:justify;color:#1e293b;">{p}</p>' for p in paragraphs[:12]])
    else:
        body_paragraphs = '<p style="font-style:italic;color:#64748b;">Corps complet non disponible ou en attente d\'aspiration.</p>'

    analyst_note = (art.get("analyst_note") or "").strip()

    return f"""<!DOCTYPE html>
<html lang="fr">
<head>
  <meta charset="utf-8">
  <title>Fiche SDAT #{art['id']:06d} — {art['display_title'][:60]}</title>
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
      Théâtre : {rubrique}
    </div>
    <h1 style="font-size: 20px; font-weight: 900; line-height: 1.3; color: #0f172a; margin: 0 0 10px 0;">
      {art['display_title']}
    </h1>

    <div style="margin-bottom: 12px;">
      {tags_html}
    </div>

    <div class="grid-meta">
      <div class="meta-item"><strong>Source :</strong> {art['source_name']} ({st_label})</div>
      <div class="meta-item"><strong>Horodatage source :</strong> {pub_date}</div>
      <div class="meta-item"><strong>Moteur d'acquisition :</strong> {art.get('engine', 'google').upper()}</div>
      <div class="meta-item"><strong>Lien d'origine :</strong> <a href="{art['url']}" target="_blank" rel="noopener" style="color:#2563eb;text-decoration:none;">Accéder à la publication &rarr;</a></div>
      <div class="meta-item" style="grid-column: span 2;"><strong>Entités clés :</strong> {ents_html or "Non spécifiées"}</div>
    </div>

    <div class="nato-card">
      <div style="display:flex;justify-content:space-between;align-items:center;">
        <div>
          <span style="font-size:12px;font-weight:800;color:#1e3a8a;text-transform:uppercase;">
            Cotation Renseignement OTAN (Standard STANAG 2022) :
          </span>
          <span style="display:inline-block;background:#1e3a8a;color:#fff;font-weight:900;font-size:13px;padding:2px 8px;border-radius:4px;margin-left:6px;">
            {score or "NON COTÉ"}
          </span>
        </div>
      </div>
      <div style="font-size:11.5px;color:#334155;margin-top:4px;">
        {score_desc or "Aucune cotation d'indice n'a encore été attribuée à cette source."}
      </div>
    </div>

    <div class="analyst-box">
      <div style="font-size:12.5px;font-weight:900;color:#854d0e;text-transform:uppercase;letter-spacing:0.04em;margin-bottom:4px;">
        📝 Évaluation Analytique &amp; Synthèse de l'Officier de Veille
      </div>
      <div style="font-size:13.5px;color:#1c1917;line-height:1.5;">
        {analyst_note or "<em>Aucune observation particulière consignée par l'analyste.</em>"}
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
