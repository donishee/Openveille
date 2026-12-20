"""
Service de gestion des Dossiers d'Enquête Persistants (« Affaires / Classeurs SDAT » — V6.1).
Les dépêches rattachées à un dossier sont protégées de manière permanente contre la purge cyclique.
Inclut l'export institutionnel A4 (Jinja2 autoescape=True) et Word (.docx).
"""

from __future__ import annotations

import io
import json
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

from docx import Document
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.shared import Inches, Pt, RGBColor
from jinja2 import Environment, FileSystemLoader, select_autoescape

from app.core.security import normalize_nato_score, sanitize_safe_href
from app.database import get_db_connection, utc_now_iso

TEMPLATES_DIR = Path(__file__).resolve().parent.parent / "templates"
_jinja_env = Environment(
    loader=FileSystemLoader(str(TEMPLATES_DIR)),
    autoescape=select_autoescape(["html", "xml"]),
)

STATUS_LABELS = {"open": "Actif / En cours", "monitoring": "Sous surveillance", "closed": "Clôturé / Archivé"}
PRIORITY_LABELS = {"low": "Faible", "normal": "Normale", "high": "Élevée", "critical": "Critique"}


def _format_dt(iso_str: Optional[str]) -> str:
    if not iso_str:
        return ""
    try:
        dt = datetime.fromisoformat(iso_str.replace("Z", "+00:00"))
        return dt.strftime("%d/%m/%Y %H:%M UTC")
    except Exception:
        return (iso_str or "")[:16]


def _generate_case_code() -> str:
    year = datetime.now(timezone.utc).year
    with get_db_connection() as conn:
        cnt = conn.execute("SELECT COUNT(*) FROM case_files").fetchone()[0]
        seq = cnt + 1
        while True:
            code = f"SDAT-DOSS-{year}-{seq:03d}"
            exists = conn.execute("SELECT 1 FROM case_files WHERE code_ref = ?", (code,)).fetchone()
            if not exists:
                return code
            seq += 1


def list_cases(status: Optional[str] = None) -> List[Dict[str, Any]]:
    with get_db_connection() as conn:
        params: List[Any] = []
        where = ""
        if status and status in STATUS_LABELS:
            where = "WHERE c.status = ?"
            params.append(status)
        rows = conn.execute(
            f"""
            SELECT c.*,
                   (SELECT COUNT(*) FROM case_articles ca WHERE ca.case_id = c.id) AS articles_count,
                   (SELECT COUNT(*) FROM case_notes cn WHERE cn.case_id = c.id) AS notes_count,
                   (SELECT COUNT(*) FROM socmint_investigations si WHERE si.case_id = c.id) AS socmint_count
            FROM case_files c
            {where}
            ORDER BY
              CASE c.status WHEN 'open' THEN 1 WHEN 'monitoring' THEN 2 ELSE 3 END,
              CASE c.priority WHEN 'critical' THEN 1 WHEN 'high' THEN 2 WHEN 'normal' THEN 3 ELSE 4 END,
              c.updated_at DESC
            """,
            params,
        ).fetchall()
    return [dict(r) for r in rows]


def create_case(
    title: str,
    theater: str = "Djibouti",
    priority: str = "normal",
    summary: str = "",
    lead_analyst: str = "",
) -> Dict[str, Any]:
    code = _generate_case_code()
    now = utc_now_iso()
    clean_prio = priority if priority in PRIORITY_LABELS else "normal"
    with get_db_connection() as conn:
        cur = conn.execute(
            """
            INSERT INTO case_files (code_ref, title, status, priority, theater, summary, lead_analyst, created_at, updated_at)
            VALUES (?, ?, 'open', ?, ?, ?, ?, ?, ?)
            """,
            (code, title.strip()[:180], clean_prio, theater.strip()[:80] or "Djibouti", summary.strip(), lead_analyst.strip()[:80], now, now),
        )
        cid = cur.lastrowid
        conn.commit()
    return get_case_detail(cid) or {"id": cid, "code_ref": code, "title": title}


def update_case(case_id: int, fields: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    allowed = {"title", "status", "priority", "theater", "summary", "lead_analyst"}
    updates = []
    params: List[Any] = []
    for k, v in fields.items():
        if k not in allowed or v is None:
            continue
        if k == "status" and v not in STATUS_LABELS:
            continue
        if k == "priority" and v not in PRIORITY_LABELS:
            continue
        updates.append(f"{k} = ?")
        params.append(str(v).strip())
    if not updates:
        return get_case_detail(case_id)
    updates.append("updated_at = ?")
    params.append(utc_now_iso())
    params.append(case_id)
    with get_db_connection() as conn:
        cur = conn.execute(f"UPDATE case_files SET {', '.join(updates)} WHERE id = ?", params)
        conn.commit()
        if cur.rowcount == 0:
            return None
    return get_case_detail(case_id)


def delete_case(case_id: int) -> bool:
    with get_db_connection() as conn:
        cur = conn.execute("DELETE FROM case_files WHERE id = ?", (case_id,))
        conn.commit()
        return cur.rowcount > 0


def attach_article_to_case(case_id: int, article_id: int, added_by: str = "", comment: str = "") -> bool:
    now = utc_now_iso()
    with get_db_connection() as conn:
        c_ok = conn.execute("SELECT 1 FROM case_files WHERE id = ?", (case_id,)).fetchone()
        a_ok = conn.execute("SELECT 1 FROM articles WHERE id = ?", (article_id,)).fetchone()
        if not c_ok or not a_ok:
            return False
        conn.execute(
            """
            INSERT INTO case_articles (case_id, article_id, added_by, analyst_comment, added_at)
            VALUES (?, ?, ?, ?, ?)
            ON CONFLICT(case_id, article_id) DO UPDATE SET
                analyst_comment = CASE WHEN excluded.analyst_comment != '' THEN excluded.analyst_comment ELSE case_articles.analyst_comment END
            """,
            (case_id, article_id, added_by[:80], comment.strip()[:1000], now),
        )
        conn.execute("UPDATE case_files SET updated_at = ? WHERE id = ?", (now, case_id))
        conn.commit()
    return True


def detach_article_from_case(case_id: int, article_id: int) -> bool:
    with get_db_connection() as conn:
        cur = conn.execute("DELETE FROM case_articles WHERE case_id = ? AND article_id = ?", (case_id, article_id))
        conn.execute("UPDATE case_files SET updated_at = ? WHERE id = ?", (utc_now_iso(), case_id))
        conn.commit()
        return cur.rowcount > 0


def add_case_note(case_id: int, content: str, author: str = "Analyste SDAT") -> Optional[Dict[str, Any]]:
    now = utc_now_iso()
    with get_db_connection() as conn:
        c_ok = conn.execute("SELECT 1 FROM case_files WHERE id = ?", (case_id,)).fetchone()
        if not c_ok:
            return None
        cur = conn.execute(
            "INSERT INTO case_notes (case_id, author, content, created_at) VALUES (?, ?, ?, ?)",
            (case_id, author[:80], content.strip()[:4000], now),
        )
        nid = cur.lastrowid
        conn.execute("UPDATE case_files SET updated_at = ? WHERE id = ?", (now, case_id))
        conn.commit()
    return {"id": nid, "case_id": case_id, "author": author[:80], "content": content.strip(), "created_at": now}


def delete_case_note(case_id: int, note_id: int) -> bool:
    with get_db_connection() as conn:
        cur = conn.execute("DELETE FROM case_notes WHERE id = ? AND case_id = ?", (note_id, case_id))
        conn.commit()
        return cur.rowcount > 0


def get_case_detail(case_id: int) -> Optional[Dict[str, Any]]:
    with get_db_connection() as conn:
        row = conn.execute("SELECT * FROM case_files WHERE id = ?", (case_id,)).fetchone()
        if not row:
            return None
        case_data = dict(row)

        art_rows = conn.execute(
            """
            SELECT a.id, a.title, a.title_fr, a.summary, a.content_clean, a.content_fr,
                   a.url, a.source_name, a.published_at, a.engine, a.reliability_score,
                   a.analyst_note, a.detected_entities_json, a.geo_mentions_json,
                   a.workflow_status, ca.added_by, ca.analyst_comment, ca.added_at
            FROM case_articles ca
            JOIN articles a ON a.id = ca.article_id
            WHERE ca.case_id = ?
            ORDER BY a.published_at DESC
            """,
            (case_id,),
        ).fetchall()

        note_rows = conn.execute(
            "SELECT id, case_id, author, content, created_at FROM case_notes WHERE case_id = ? ORDER BY created_at DESC",
            (case_id,),
        ).fetchall()

        socmint_rows = conn.execute(
            """
            SELECT id, case_code, target_handle, target_kind, risk_score, risk_level,
                   summary, avatar_asset, bundle_sha256, seal_id, captured_by, created_at
            FROM socmint_investigations
            WHERE case_id = ?
            ORDER BY created_at DESC, id DESC
            """,
            (case_id,),
        ).fetchall()

        art_ids = [int(r["id"]) for r in art_rows]
        if art_ids:
            ph = ",".join("?" for _ in art_ids)
            seal_rows = conn.execute(
                f"""
                SELECT id, seal_code, article_id, case_id, title, source_name, captured_by,
                       bundle_sha256, media_sha256, file_size_bytes, created_at
                FROM evidence_seals
                WHERE case_id = ? OR article_id IN ({ph})
                ORDER BY created_at DESC
                """,
                [case_id, *art_ids],
            ).fetchall()
            ioc_rows = conn.execute(
                f"""
                SELECT id, article_id, ioc_type, value_raw, value_defanged, confidence, source_name, first_seen_at
                FROM cyber_iocs
                WHERE article_id IN ({ph})
                ORDER BY first_seen_at DESC
                LIMIT 100
                """,
                art_ids,
            ).fetchall()
        else:
            seal_rows = conn.execute(
                """
                SELECT id, seal_code, article_id, case_id, title, source_name, captured_by,
                       bundle_sha256, media_sha256, file_size_bytes, created_at
                FROM evidence_seals
                WHERE case_id = ?
                ORDER BY created_at DESC
                """,
                (case_id,),
            ).fetchall()
            ioc_rows = []

    articles: List[Dict[str, Any]] = []
    entity_counter: Counter[str] = Counter()
    geo_counter: Counter[str] = Counter()

    for r in art_rows:
        d = dict(r)
        display_title = d["title_fr"] or d["title"]
        body = d["content_fr"] or d["content_clean"] or d["summary"] or ""
        d["display_title"] = display_title
        d["excerpt"] = body[:750] + ("…" if len(body) > 750 else "")
        d["safe_url"] = sanitize_safe_href(d.get("url"))
        d["reliability_score"] = normalize_nato_score(d.get("reliability_score"))
        d["published_display"] = _format_dt(d.get("published_at"))
        try:
            ents = json.loads(d.get("detected_entities_json") or "[]")
            for e in ents:
                if e.get("name"):
                    entity_counter[e["name"]] += 1
        except Exception:
            ents = []
        try:
            geos = json.loads(d.get("geo_mentions_json") or "[]")
            for g in geos:
                if g.get("name"):
                    geo_counter[g["name"]] += 1
        except Exception:
            geos = []
        d["entities"] = ents
        d["geo_mentions"] = geos
        articles.append(d)

    notes = []
    for n in note_rows:
        nd = dict(n)
        nd["created_display"] = _format_dt(nd.get("created_at"))
        notes.append(nd)

    seals = []
    for s in seal_rows:
        sd = dict(s)
        sd["created_display"] = _format_dt(sd.get("created_at"))
        seals.append(sd)

    socmint_invs = []
    for sr in socmint_rows:
        sid = dict(sr)
        sid["created_display"] = _format_dt(sid.get("created_at"))
        socmint_invs.append(sid)

    seen_iocs = set()
    case_iocs = []
    for ir in ioc_rows:
        key = (ir["ioc_type"], ir["value_raw"])
        if key not in seen_iocs:
            seen_iocs.add(key)
            case_iocs.append(dict(ir))

    # Chronologie unifiée (Timeline d'enquête V7 : dépêches + notes + scellés SHA-256)
    timeline: List[Dict[str, Any]] = []
    for a in articles:
        timeline.append({
            "kind": "article",
            "timestamp": a.get("published_at") or a.get("added_at") or "",
            "display_time": a.get("published_display") or "",
            "title": a.get("display_title") or a.get("title") or "",
            "subtitle": f"{a.get('source_name') or 'Source'}" + (f" · OTAN {a['reliability_score']}" if a.get("reliability_score") else ""),
            "ref_id": a["id"],
        })
    for n in notes:
        timeline.append({
            "kind": "note",
            "timestamp": n.get("created_at") or "",
            "display_time": n.get("created_display") or "",
            "title": (n.get("content") or "")[:160],
            "subtitle": f"Note analyste · {n.get('author') or 'Analyste SDAT'}",
            "ref_id": n["id"],
        })
    for s in seals:
        timeline.append({
            "kind": "seal",
            "timestamp": s.get("created_at") or "",
            "display_time": s.get("created_display") or "",
            "title": f"Scellé probatoire {s['seal_code']} — {s.get('title') or ''}"[:160],
            "subtitle": f"SHA-256 {str(s.get('bundle_sha256') or '')[:16]}… · {s.get('captured_by') or 'SDAT'}",
            "ref_id": s["id"],
        })
    for si in socmint_invs:
        timeline.append({
            "kind": "socmint",
            "timestamp": si.get("created_at") or "",
            "display_time": si.get("created_display") or "",
            "title": f"SOCMINT {si['case_code']} ({str(si.get('target_kind') or '').upper()}) — {si.get('target_handle') or ''}"[:160],
            "subtitle": f"Risque {si.get('risk_score', 0)}/100 · SHA-256 {str(si.get('bundle_sha256') or '')[:14]}… · {si.get('captured_by') or 'SDAT'}",
            "ref_id": si["id"],
        })
    timeline.sort(key=lambda e: e.get("timestamp") or "", reverse=True)

    case_data["articles_count"] = len(articles)
    case_data["notes_count"] = len(notes)
    case_data["socmint_count"] = len(socmint_invs)
    case_data["articles"] = articles
    case_data["notes"] = notes
    case_data["evidence_seals"] = seals
    case_data["socmint_investigations"] = socmint_invs
    case_data["iocs"] = case_iocs
    case_data["timeline"] = timeline
    case_data["top_entities"] = [{"name": k, "count": v} for k, v in entity_counter.most_common(12)]
    case_data["top_locations"] = [{"name": k, "count": v} for k, v in geo_counter.most_common(10)]
    return case_data


def render_case_dossier_html(case_id: int) -> Optional[str]:
    detail = get_case_detail(case_id)
    if not detail:
        return None
    tpl = _jinja_env.get_template("case_dossier_a4.html")
    return tpl.render(
        case=detail,
        status_label=STATUS_LABELS.get(detail["status"], detail["status"]),
        priority_label=PRIORITY_LABELS.get(detail["priority"], detail["priority"]),
        notes=detail["notes"],
        articles=detail["articles"],
        socmint_investigations=detail.get("socmint_investigations") or [],
        evidence_seals=detail.get("evidence_seals") or [],
        generated_at=datetime.now(timezone.utc).strftime("%d/%m/%Y %H:%M UTC"),
    )


def generate_case_dossier_docx(case_id: int) -> Optional[bytes]:
    detail = get_case_detail(case_id)
    if not detail:
        return None

    doc = Document()
    for sec in doc.sections:
        sec.top_margin = Inches(0.75)
        sec.bottom_margin = Inches(0.75)
        sec.left_margin = Inches(0.8)
        sec.right_margin = Inches(0.8)

    p_org = doc.add_paragraph()
    p_org.alignment = WD_ALIGN_PARAGRAPH.CENTER
    r_org = p_org.add_run("POLICE NATIONALE DE DJIBOUTI • SDAT\nNOTE DE SYNTHÈSE — DOSSIER D'ENQUÊTE STRATÉGIQUE")
    r_org.bold = True
    r_org.font.size = Pt(11)
    r_org.font.color.rgb = RGBColor(15, 41, 74)

    h = doc.add_heading(f"{detail['code_ref']} — {detail['title']}", level=1)
    h.alignment = WD_ALIGN_PARAGRAPH.CENTER

    meta = doc.add_paragraph()
    meta.add_run(
        f"Théâtre : {detail['theater']}  |  "
        f"Statut : {STATUS_LABELS.get(detail['status'], detail['status'])}  |  "
        f"Priorité : {PRIORITY_LABELS.get(detail['priority'], detail['priority'])}  |  "
        f"Référent : {detail.get('lead_analyst') or 'Cellule SDAT'}"
    ).font.size = Pt(9.5)

    if detail.get("summary"):
        doc.add_heading("I. Synthèse du Dossier", level=2)
        doc.add_paragraph(detail["summary"])

    if detail["notes"]:
        doc.add_heading(f"II. Chronologie & Notes d'Enquête ({len(detail['notes'])})", level=2)
        for n in detail["notes"]:
            p = doc.add_paragraph()
            r1 = p.add_run(f"[{n['created_display']} — {n['author']}] ")
            r1.bold = True
            r1.font.size = Pt(9.5)
            r2 = p.add_run(n["content"])
            r2.font.size = Pt(10)

    doc.add_heading(f"III. Pièces & Dépêches Rattachées ({len(detail['articles'])})", level=2)
    for idx, a in enumerate(detail["articles"], start=1):
        p_t = doc.add_paragraph()
        rt = p_t.add_run(f"{idx}. {a['display_title']}")
        rt.bold = True
        rt.font.size = Pt(11)
        rt.font.color.rgb = RGBColor(15, 41, 74)

        nato = f" • OTAN {a['reliability_score']}" if a.get("reliability_score") else ""
        pm = doc.add_paragraph()
        rm = pm.add_run(f"Source : {a['source_name']} • {a['published_display']}{nato}")
        rm.italic = True
        rm.font.size = Pt(9)

        pb = doc.add_paragraph(a["excerpt"])
        pb.paragraph_format.space_after = Pt(4)

        comment = a.get("analyst_comment") or a.get("analyst_note")
        if comment:
            pc = doc.add_paragraph()
            rc = pc.add_run(f"Note analyste SDAT : {comment}")
            rc.bold = True
            rc.font.size = Pt(9.5)

        if a.get("safe_url") and a["safe_url"] != "#":
            pu = doc.add_paragraph()
            ru = pu.add_run(f"Lien : {a['safe_url']}")
            ru.font.size = Pt(8.5)
            ru.font.color.rgb = RGBColor(3, 105, 161)

    soc_invs = detail.get("socmint_investigations") or []
    if soc_invs:
        doc.add_heading(f"IV. Enquêtes SOCMINT & Anti-Avatar Rattachées ({len(soc_invs)})", level=2)
        for idx, si in enumerate(soc_invs, start=1):
            ps = doc.add_paragraph()
            rs = ps.add_run(
                f"{idx}. [{si['case_code']}] {si['target_handle']} ({str(si.get('target_kind') or '').upper()}) — "
                f"Alerte {si.get('risk_score', 0)}/100"
            )
            rs.bold = True
            rs.font.size = Pt(10.5)
            rs.font.color.rgb = RGBColor(15, 41, 74)

            pmeta = doc.add_paragraph()
            rm = pmeta.add_run(
                f"Capturé le {si.get('created_display') or ''} par {si.get('captured_by') or 'SDAT'}"
                + (f" • Bundle SHA-256 : {si['bundle_sha256']}" if si.get("bundle_sha256") else "")
            )
            rm.italic = True
            rm.font.size = Pt(8.5)

            if si.get("summary"):
                doc.add_paragraph(si["summary"]).paragraph_format.space_after = Pt(4)

    buf = io.BytesIO()
    doc.save(buf)
    return buf.getvalue()


async def generate_case_executive_summary(case_id: int) -> Optional[Dict[str, Any]]:
    """
    Génère une synthèse exécutive structurée du Dossier d'Enquête à partir de toutes ses pièces
    épinglées et notes datées (via IA hybride si activée, ou synthèse extractive souveraine sinon).
    """
    from pydantic import BaseModel, Field
    from app.services.ai_engine import get_effective_ai_config, run_structured_ai

    detail = get_case_detail(case_id)
    if not detail:
        return None

    class CaseSynthesisOut(BaseModel):
        summary: str = Field(..., description="Synthèse stratégique structurée en français (3 à 6 phrases)")
        key_watchpoints: List[str] = Field(default_factory=list, description="3 à 5 points de vigilance SDAT")

    cfg = get_effective_ai_config()
    arts = detail.get("articles") or []
    notes = detail.get("notes") or []

    if cfg.get("provider") != "disabled" and (arts or notes):
        ctx_lines = [f"DOSSIER {detail['code_ref']} — {detail['title']} (Théâtre : {detail['theater']}, Priorité : {detail['priority']})"]
        for n in notes[:10]:
            ctx_lines.append(f"[Note {n['created_display']} — {n['author']}] {n['content'][:350]}")
        for a in arts[:12]:
            nato = f" [OTAN {a['reliability_score']}]" if a.get("reliability_score") else ""
            ctx_lines.append(f"[#{a['id']}] {a['source_name']}{nato} ({a['published_display']}) : {a['display_title']}\n{a['excerpt'][:350]}")
        try:
            ai_res = await run_structured_ai(
                "Tu es un analyste senior de la SDAT (Police Nationale de Djibouti). Rédige une note de synthèse concise, factuelle et opérationnelle pour le dossier d'enquête en citant les pièces [#ID].",
                "\n\n".join(ctx_lines),
                CaseSynthesisOut,
            )
            full_summary = ai_res.summary.strip()
            if ai_res.key_watchpoints:
                full_summary += "\n\nPoints de vigilance SDAT :\n" + "\n".join(f"• {wp}" for wp in ai_res.key_watchpoints)
            update_case(case_id, {"summary": full_summary})
            return {"case_id": case_id, "mode": cfg["provider"], "summary": full_summary, "watchpoints": ai_res.key_watchpoints}
        except Exception:
            pass

    # Repli extractif souverain 100 % déterministe
    top_ents = ", ".join(e["name"] for e in (detail.get("top_entities") or [])[:6]) or "non spécifiées"
    top_locs = ", ".join(g["name"] for g in (detail.get("top_locations") or [])[:5]) or detail["theater"]
    bullets = [f"• [{a['published_display'][:10]}] {a['source_name']} : {a['display_title']} [#{a['id']}]" for a in arts[:5]]
    extractive = (
        f"Dossier {detail['code_ref']} ({detail['theater']}) — {len(arts)} pièce(s) sanctuarisée(s), {len(notes)} note(s) analyste.\n"
        f"Cibles principales : {top_ents}. Zones clés : {top_locs}."
    )
    if bullets:
        extractive += "\n\nPièces majeures :\n" + "\n".join(bullets)
    update_case(case_id, {"summary": extractive})
    return {"case_id": case_id, "mode": "extractive", "summary": extractive, "watchpoints": []}
