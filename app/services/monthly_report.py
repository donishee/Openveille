"""
Générateur de Rapport Mensuel d'Activité Officiel SDAT (T3.2 — OpenVeille V6.3) :
- Export Word officiel `.docx` (`python-docx` + graphiques PNG Pillow avec polices TrueType FR)
- Export Excel multi-onglets `.xlsx` (`openpyxl`, 6 onglets formatés + filtres auto + graphiques natifs Excel)
- Basé sur `get_monthly_activity_summary()` (`daily_activity_metrics` purgés + `articles` vivants : exactitude garantie)
"""

from __future__ import annotations

import io
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, Optional

from docx import Document
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.shared import Inches, Pt, RGBColor
from openpyxl import Workbook
from openpyxl.chart import BarChart, LineChart, Reference
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

from app.services.activity_rollup import get_monthly_activity_summary
from app.services.geo_map_render import render_bar_chart_png


def _add_styled_table(doc: Document, headers: list[str], rows: list[list[Any]]) -> None:
    table = doc.add_table(rows=1, cols=len(headers))
    table.style = "Light Grid Accent 1"
    hdr_cells = table.rows[0].cells
    for idx, text in enumerate(headers):
        hdr_cells[idx].text = str(text)
        for p in hdr_cells[idx].paragraphs:
            for r in p.runs:
                r.bold = True
                r.font.size = Pt(9.5)
    for row_vals in rows:
        cells = table.add_row().cells
        for idx, val in enumerate(row_vals):
            cells[idx].text = str(val)
            for p in cells[idx].paragraphs:
                for r in p.runs:
                    r.font.size = Pt(9)


def generate_monthly_report_docx(month: Optional[str] = None, data: Optional[Dict[str, Any]] = None) -> bytes:
    """Produit le Rapport Mensuel d'Activité officiel SDAT au format Word (.docx)."""
    summary = data if data is not None else get_monthly_activity_summary(month)
    m_str = summary["month"]
    kpis = summary["kpis"]
    now_eat = datetime.now(timezone.utc) + timedelta(hours=3)

    doc = Document()
    style = doc.styles["Normal"]
    style.font.name = "Calibri"
    style.font.size = Pt(10.5)

    # En-tête officiel SDAT
    p_rep = doc.add_paragraph()
    p_rep.alignment = WD_ALIGN_PARAGRAPH.CENTER
    r_rep = p_rep.add_run("RÉPUBLIQUE DE DJIBOUTI — POLICE NATIONALE\nCELLULE DE VEILLE NUMÉRIQUE & STRATÉGIQUE (SDAT)")
    r_rep.bold = True
    r_rep.font.size = Pt(11)
    r_rep.font.color.rgb = RGBColor(30, 58, 138)

    p_title = doc.add_paragraph()
    p_title.alignment = WD_ALIGN_PARAGRAPH.CENTER
    r_title = p_title.add_run(f"RAPPORT MENSUEL D'ACTIVITÉ — {m_str}")
    r_title.bold = True
    r_title.font.size = Pt(18)
    r_title.font.color.rgb = RGBColor(15, 23, 42)

    p_meta = doc.add_paragraph()
    p_meta.alignment = WD_ALIGN_PARAGRAPH.CENTER
    r_meta = p_meta.add_run(
        f"Réf. SDAT-BMA-{m_str.replace('-', '')} • Édité le {now_eat.strftime('%d/%m/%Y à %H:%M EAT')} • Compteurs exacts anti-purge"
    )
    r_meta.italic = True
    r_meta.font.size = Pt(9.5)
    r_meta.font.color.rgb = RGBColor(100, 116, 139)

    # Section 1 : Synthèse chiffrée
    doc.add_heading("1. Synthèse chiffrée & Indicateurs clés (KPIs)", level=1)
    delta_label = f"{kpis['delta_pct']:+.1f} %" if kpis.get("delta_pct") is not None else "N/A (premier mois)"
    _add_styled_table(
        doc,
        ["Indicateur", "Valeur mois courant", "Observation"],
        [
            ["Dépêches collectées (exactes)", kpis["total"], f"Mois précédent ({summary['prev_month']}) : {kpis['prev_month_total']} ({delta_label})"],
            ["Alertes / Dépêches prioritaires", kpis["priority"], "Règles SDAT & thématiques sensibles"],
            ["Dépêches traduites vers le français", kpis["translated"], "EN / AR / AM / SO → FR"],
            ["Dépêches cotées OTAN (A1..F6)", kpis["nato_graded"], "Qualification analytique"],
            ["Circuit validation Chef de Service", f"{kpis['validated']} validée(s) / {kpis['rejected']} écartée(s)", "Revue de Presse SDAT"],
            ["Production éditoriale", f"{kpis['bulletins_count']} Revue(s) • {kpis['sitreps_count']} SITREP(s)", "Éditions archivées"],
            ["Dossiers d'enquête suivis", kpis["cases_active_count"], "Affaires actives ou clôturées sur le mois"],
            ["Notifications diffusées & Audit", f"{kpis['notifications_sent']} alerte(s) • {kpis['audit_events_count']} action(s)", "Telegram / Email / Webhook + Journal d'Audit"],
        ],
    )

    # Section 2 : Théâtres & Top 15 Cibles
    doc.add_heading("2. Volumes par théâtre & Top 15 cibles suivies", level=1)
    if summary["theaters"]:
        chart_th = render_bar_chart_png(
            [(t["name"], int(t["total"])) for t in summary["theaters"][:10]],
            title=f"Volumes par théâtre / thème — {m_str}",
            bar_color=(30, 64, 175),
        )
        doc.add_picture(io.BytesIO(chart_th), width=Inches(6.2))

    if summary["entities"]:
        doc.add_paragraph("Principales cibles canoniques détectées sur la période :")
        _add_styled_table(
            doc,
            ["#", "Cible canonique", "Mentions exactes"],
            [[idx, e["name"], e["total"]] for idx, e in enumerate(summary["entities"][:15], start=1)],
        )

    # Section 3 : Performance & Santé des sources
    doc.add_heading("3. Performance & Santé des sources OSINT", level=1)
    doc.add_paragraph(
        f"Événements de santé enregistrés sur le mois : {kpis['source_auto_healed_events']} réparation(s) Auto-Heal, "
        f"{kpis['source_error_events']} incident(s) d'accès / panne détecté(s)."
    )
    if summary["sources"]:
        _add_styled_table(
            doc,
            ["Source", "Fiabilité OTAN", "Volumes exacts", "Prioritaires"],
            [[s["name"], s["reliability_grade"], s["total"], s["priority"]] for s in summary["sources"][:15]],
        )

    # Section 4 : Production éditoriale & Dossiers d'enquête
    doc.add_heading("4. Revues de Presse, SITREP & Dossiers d'Enquête", level=1)
    if summary["bulletins"]:
        doc.add_paragraph(f"Revues de Presse SDAT archivées ({len(summary['bulletins'])}) :")
        _add_styled_table(
            doc,
            ["Référence", "Édition", "Date", "Dépêches"],
            [[b["ref_code"], b["edition"], b["edition_date"], b["articles_count"]] for b in summary["bulletins"][:20]],
        )
    else:
        doc.add_paragraph("Aucune Revue de Presse archivée sur ce mois.")

    if summary["cases"]:
        doc.add_paragraph(f"Dossiers d'Enquête suivis ({len(summary['cases'])}) :")
        _add_styled_table(
            doc,
            ["Référence", "Intitulé", "Théâtre", "Statut", "Pièces / Notes"],
            [
                [c["code_ref"], c["title"], c["theater"], c["status"], f"{c['articles_count']} / {c['notes_count']}"]
                for c in summary["cases"][:20]
            ],
        )

    buf = io.BytesIO()
    doc.save(buf)
    return buf.getvalue()


def _style_sheet_header(ws, headers: list[str]) -> None:
    navy_fill = PatternFill(start_color="1E3A8A", end_color="1E3A8A", fill_type="solid")
    hdr_font = Font(bold=True, color="FFFFFF", size=10.5)
    ws.append(headers)
    for col_idx in range(1, len(headers) + 1):
        cell = ws.cell(row=1, column=col_idx)
        cell.fill = navy_fill
        cell.font = hdr_font
        cell.alignment = Alignment(horizontal="left", vertical="center")
    ws.freeze_panes = "A2"
    ws.auto_filter.ref = f"A1:{get_column_letter(len(headers))}1"


def _autofit_columns(ws) -> None:
    for col in ws.columns:
        max_len = 0
        col_letter = get_column_letter(col[0].column)
        for cell in col:
            val = "" if cell.value is None else str(cell.value)
            max_len = max(max_len, len(val))
        ws.column_dimensions[col_letter].width = min(max(max_len + 4, 12), 48)


def generate_monthly_report_xlsx(month: Optional[str] = None, data: Optional[Dict[str, Any]] = None) -> bytes:
    """Produit le classeur Excel officiel SDAT (.xlsx) à 6 onglets avec graphiques natifs."""
    summary = data if data is not None else get_monthly_activity_summary(month)
    m_str = summary["month"]
    kpis = summary["kpis"]

    wb = Workbook()

    # Onglet 1 : Synthese_KPI
    ws1 = wb.active
    ws1.title = "Synthese_KPI"
    _style_sheet_header(ws1, ["Indicateur", "Mois courant", "Mois précédent", "Évolution / Note"])
    delta_str = f"{kpis['delta_pct']:+.1f}%" if kpis.get("delta_pct") is not None else "N/A"
    ws1.append(["Mois analysé", m_str, summary["prev_month"], "Compteurs exacts anti-purge"])
    ws1.append(["Dépêches collectées", kpis["total"], kpis["prev_month_total"], delta_str])
    ws1.append(["Dépêches prioritaires", kpis["priority"], "", "Tags prioritaires / règles SDAT"])
    ws1.append(["Dépêches traduites FR", kpis["translated"], "", "EN / AR / AM / SO -> FR"])
    ws1.append(["Dépêches cotées OTAN", kpis["nato_graded"], "", "STANAG 2022 (A1..F6)"])
    ws1.append(["Validées Chef de Service", kpis["validated"], "", f"{kpis['rejected']} écartée(s)"])
    ws1.append(["Revues SDAT archivées", kpis["bulletins_count"], "", f"{kpis['sitreps_count']} SITREP(s) matinaux"])
    ws1.append(["Dossiers d'enquête suivis", kpis["cases_active_count"], "", "Affaires actives / clôturées"])
    ws1.append(["Notifications diffusées", kpis["notifications_sent"], "", f"{kpis['audit_events_count']} événements d'audit"])
    ws1.append(["Incidents / Auto-Heal sources", kpis["source_error_events"], "", f"{kpis['source_auto_healed_events']} réparations Auto-Heal"])
    _autofit_columns(ws1)

    # Onglet 2 : Evolution_Journaliere
    ws2 = wb.create_sheet("Evolution_Journaliere")
    _style_sheet_header(ws2, ["Date", "Total dépêches", "Prioritaires", "Traduites FR"])
    for d in summary["daily_series"]:
        ws2.append([d["date"], d["total"], d["priority"], d["translated"]])
    if len(summary["daily_series"]) >= 2:
        chart = LineChart()
        chart.title = f"Évolution journalière — {m_str}"
        chart.y_axis.title = "Dépêches"
        data_ref = Reference(ws2, min_col=2, max_col=3, min_row=1, max_row=len(summary["daily_series"]) + 1)
        cats_ref = Reference(ws2, min_col=1, min_row=2, max_row=len(summary["daily_series"]) + 1)
        chart.add_data(data_ref, titles_from_data=True)
        chart.set_categories(cats_ref)
        chart.width = 18
        chart.height = 9
        ws2.add_chart(chart, "F2")
    _autofit_columns(ws2)

    # Onglet 3 : Theatres_Themes
    ws3 = wb.create_sheet("Theatres_Themes")
    _style_sheet_header(ws3, ["Théâtre / Thème", "Total dépêches", "Prioritaires"])
    for th in summary["theaters"]:
        ws3.append([th["name"], th["total"], th["priority"]])
    if summary["theaters"]:
        bchart = BarChart()
        bchart.title = f"Volumes par théâtre — {m_str}"
        data_ref = Reference(ws3, min_col=2, max_col=2, min_row=1, max_row=len(summary["theaters"]) + 1)
        cats_ref = Reference(ws3, min_col=1, min_row=2, max_row=len(summary["theaters"]) + 1)
        bchart.add_data(data_ref, titles_from_data=True)
        bchart.set_categories(cats_ref)
        bchart.width = 18
        bchart.height = 10
        ws3.add_chart(bchart, "E2")
    _autofit_columns(ws3)

    # Onglet 4 : Sources_Fiabilite
    ws4 = wb.create_sheet("Sources_Fiabilite")
    _style_sheet_header(ws4, ["Source", "Grade OTAN", "Total dépêches", "Prioritaires"])
    for src in summary["sources"]:
        ws4.append([src["name"], src["reliability_grade"], src["total"], src["priority"]])
    _autofit_columns(ws4)

    # Onglet 5 : Top_Cibles
    ws5 = wb.create_sheet("Top_Cibles")
    _style_sheet_header(ws5, ["Rang", "Cible canonique", "Mentions exactes"])
    for idx, ent in enumerate(summary["entities"], start=1):
        ws5.append([idx, ent["name"], ent["total"]])
    _autofit_columns(ws5)

    # Onglet 6 : Revues_et_Dossiers
    ws6 = wb.create_sheet("Revues_et_Dossiers")
    _style_sheet_header(ws6, ["Type", "Référence", "Titre / Édition", "Date / Statut", "Détails"])
    for b in summary["bulletins"]:
        ws6.append(["Revue SDAT", b["ref_code"], b["edition"], b["edition_date"], f"{b['articles_count']} dépêches"])
    for s in summary["sitreps"]:
        ws6.append(["SITREP Matinal", s["ref_code"], f"Fenêtre {s['period_hours']}h", s["sitrep_date_eat"], f"{s['sent_channels_count']} canal/canaux"])
    for c in summary["cases"]:
        ws6.append(["Dossier d'Enquête", c["code_ref"], c["title"], c["status"], f"{c['articles_count']} pièces • {c['notes_count']} notes"])
    _autofit_columns(ws6)

    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()
