"""
Routeur Revue de Presse Officielle SDAT V6 :
- Sélection étoilée, Quality Gate pré-export, Aperçu HTML Jinja2 A4, Export Word .docx
- Préparation 1-clic corrigée (met à jour l'image en mémoire + retraduit après fulltext)
- Archivage figé (unstar_after scoped + réinitialise sdat_rubrique)
- Comparateur d'éditions archivées (V6)
"""

import asyncio
import json
import os
import sqlite3
import unicodedata
from datetime import datetime, timezone
from typing import Any, Dict, List

from fastapi import APIRouter, HTTPException, Query, Request
from fastapi.responses import HTMLResponse, Response

from app.bulletin_engine import (
    SDAT_RUBRIQUES,
    compare_archived_bulletins,
    evaluate_bulletin_quality,
    generate_bulletin_messaging_summary,
    generate_sdat_bulletin_docx,
    get_starred_articles_for_bulletin,
    render_archived_bulletin_html,
    render_sdat_bulletin_html,
)
from app.collector import enrich_article
from app.core.config import get_settings
from app.core.security import require_chief_role
from app.database import (
    archive_bulletin_edition,
    delete_archived_bulletin,
    get_archived_bulletin_by_id,
    get_archived_bulletins,
    get_bulletin_draft,
    get_db_connection,
    save_bulletin_draft,
    utc_now_iso,
)
from app.media_manager import sanctuarize_article_media
from app.models.schemas import (
    BulletinArchivePayload,
    BulletinDraftMetaPayload,
    BulletinReorderPayload,
)
from app.translator import translate_article_to_french

router = APIRouter(prefix="/api/bulletin", tags=["Revue de Presse SDAT"])


@router.get("/starred")
async def list_bulletin_starred(
    period: str = Query(default="all"),
    included_only: bool = Query(default=False),
    validated_only: bool = Query(default=False),
) -> Dict[str, Any]:
    articles = await asyncio.to_thread(get_starred_articles_for_bulletin, period, included_only, validated_only)
    draft = await asyncio.to_thread(get_bulletin_draft)
    quality = await asyncio.to_thread(evaluate_bulletin_quality, period, validated_only)
    return {
        "count": len(articles),
        "rubriques": SDAT_RUBRIQUES,
        "draft": draft,
        "quality": quality,
        "items": articles,
    }


@router.get("/quality-check")
async def bulletin_quality_check(
    period: str = Query(default="all"),
    validated_only: bool = Query(default=False),
) -> Dict[str, Any]:
    return await asyncio.to_thread(evaluate_bulletin_quality, period, validated_only)


@router.get("/preview", response_class=HTMLResponse)
async def preview_bulletin_html(
    edition: str = Query(default="Matinée"),
    period: str = Query(default="all"),
    density: str = Query(default="complet"),
    validated_only: bool = Query(default=False),
) -> HTMLResponse:
    draft = await asyncio.to_thread(get_bulletin_draft)
    html_doc = await asyncio.to_thread(
        render_sdat_bulletin_html,
        edition=edition,
        period_filter=period,
        density_mode=density,
        chief_note=draft.get("chief_note", ""),
        validated_only=validated_only,
    )
    return HTMLResponse(content=html_doc)


@router.get("/export/docx")
async def export_bulletin_docx(
    edition: str = Query(default="Matinée"),
    period: str = Query(default="all"),
    density: str = Query(default="complet"),
    validated_only: bool = Query(default=False),
) -> Response:
    draft = await asyncio.to_thread(get_bulletin_draft)
    docx_bytes = await asyncio.to_thread(
        generate_sdat_bulletin_docx,
        edition=edition,
        period_filter=period,
        density_mode=density,
        chief_note=draft.get("chief_note", ""),
        validated_only=validated_only,
    )
    date_tag = datetime.now(timezone.utc).strftime("%Y%m%d")
    ascii_ed = unicodedata.normalize("NFKD", edition).encode("ascii", "ignore").decode("ascii")
    safe_ed = "".join(c for c in ascii_ed if c.isalnum() or c in ("-", "_")) or "Edition"
    filename = f"Revue_Presse_SDAT_{date_tag}_{safe_ed}.docx"
    return Response(
        content=docx_bytes,
        media_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@router.post("/reorder")
async def reorder_bulletin_articles(payload: BulletinReorderPayload) -> Dict[str, Any]:
    def _reorder() -> None:
        with get_db_connection() as conn:
            for idx, art_id in enumerate(payload.ordered_ids, start=1):
                conn.execute("UPDATE articles SET bulletin_order = ? WHERE id = ?", (idx, art_id))
            conn.commit()

    await asyncio.to_thread(_reorder)
    return {"reordered": len(payload.ordered_ids)}


@router.post("/prepare-all")
async def prepare_all_bulletin_articles(period: str = Query(default="all")) -> Dict[str, Any]:
    """
    Prépare toutes les dépêches incluses (fulltext + retraduction si enrichi + sanctuarisation JPEG).
    CORRECTION V6 : met à jour l'URL d'image fraîchement découverte et retraduit le texte enrichi.
    """
    articles = await asyncio.to_thread(get_starred_articles_for_bulletin, period, True)
    sem = asyncio.Semaphore(3)

    async def _prep(art: Dict[str, Any]) -> Dict[str, int]:
        stats = {"fulltext": 0, "translated": 0, "media": 0}
        async with sem:
            art_id = art["id"]
            img_url = art.get("image_url") or ""
            fulltext_updated = False

            if not art.get("has_fulltext") and art.get("url"):
                try:
                    content_clean, new_img, final_url, read_min = await enrich_article(
                        art["url"], art.get("summary") or "", img_url
                    )
                    if len(content_clean or "") > len(art.get("content_clean") or "") + 40:
                        with get_db_connection() as conn:
                            conn.execute(
                                """
                                UPDATE articles
                                SET content_clean = ?, image_url = COALESCE(NULLIF(?, ''), image_url),
                                    original_resolved_url = COALESCE(NULLIF(?, ''), original_resolved_url),
                                    reading_time_min = ?, fulltext_resolved_at = ?
                                WHERE id = ?
                                """,
                                (content_clean, new_img or "", final_url or "", read_min, utc_now_iso(), art_id),
                            )
                            conn.commit()
                        if new_img:
                            img_url = new_img
                        fulltext_updated = True
                        stats["fulltext"] = 1
                except Exception:
                    pass

            if not art.get("is_translated") or fulltext_updated:
                res = await asyncio.to_thread(translate_article_to_french, art_id, fulltext_updated)
                if res.get("status") in ("completed", "french_native"):
                    stats["translated"] = 1

            if not art.get("has_local_jpeg") and img_url:
                local_path = await sanctuarize_article_media(art_id, img_url)
                if local_path:
                    stats["media"] = 1

        return stats

    results = await asyncio.gather(*(_prep(a) for a in articles), return_exceptions=True)
    ft = sum(r["fulltext"] for r in results if isinstance(r, dict))
    tr = sum(r["translated"] for r in results if isinstance(r, dict))
    md = sum(r["media"] for r in results if isinstance(r, dict))
    return {
        "total_checked": len(articles),
        "fulltext_enriched": ft,
        "translated": tr,
        "media_sanctuarized": md,
        "message": f"Préparation terminée : {ft} texte(s), {tr} traduction(s), {md} image(s) JPEG.",
    }


@router.get("/draft-meta")
async def get_draft_meta_route() -> Dict[str, Any]:
    return await asyncio.to_thread(get_bulletin_draft)


@router.post("/draft-meta")
async def save_draft_meta_route(payload: BulletinDraftMetaPayload) -> Dict[str, Any]:
    return await asyncio.to_thread(
        save_bulletin_draft,
        payload.edition,
        payload.period_filter,
        payload.density_mode,
        payload.chief_note,
    )


@router.get("/messaging-summary")
async def get_messaging_summary_route(
    edition: str = Query(default="Matinée"),
    period: str = Query(default="all"),
) -> Dict[str, str]:
    draft = await asyncio.to_thread(get_bulletin_draft)
    text = await asyncio.to_thread(
        generate_bulletin_messaging_summary,
        edition=edition,
        period_filter=period,
        chief_note=draft.get("chief_note", ""),
    )
    return {"summary": text}


@router.post("/archive", status_code=201)
async def archive_bulletin_route(payload: BulletinArchivePayload) -> Dict[str, Any]:
    """
    Archive de façon immuable la Revue de Presse courante (snapshot JSON + fichier .docx).
    CORRECTION V6 : `unstar_after` ne désétoile QUE les dépêches incluses dans cette archive
    et remet proprement `sdat_rubrique = NULL`.
    """
    settings = get_settings()
    os.makedirs(settings.bulletins_dir, exist_ok=True)

    articles = await asyncio.to_thread(get_starred_articles_for_bulletin, payload.period_filter, True)
    if not articles:
        raise HTTPException(status_code=400, detail="Aucune dépêche incluse à archiver.")

    now_utc = datetime.now(timezone.utc)
    edition_date = now_utc.strftime("%d/%m/%Y")
    ascii_ed = unicodedata.normalize("NFKD", payload.edition).encode("ascii", "ignore").decode("ascii")
    ed_tag = "".join(c for c in ascii_ed if c.isalnum()).upper()[:4] or "EDIT"
    ref_code = f"SDAT-{now_utc.strftime('%Y%m%d-%H%M%S')}-{ed_tag}"

    docx_bytes = await asyncio.to_thread(
        generate_sdat_bulletin_docx,
        edition=payload.edition,
        period_filter=payload.period_filter,
        density_mode=payload.density_mode,
        chief_note=payload.chief_note,
        articles_override=articles,
        ref_code_override=ref_code,
        edition_date_override=edition_date,
    )
    docx_path = os.path.join(settings.bulletins_dir, f"{ref_code}.docx")
    await asyncio.to_thread(lambda: open(docx_path, "wb").write(docx_bytes))

    snapshot_json = json.dumps(articles, ensure_ascii=False)
    try:
        archived = await asyncio.to_thread(
            archive_bulletin_edition,
            ref_code,
            payload.edition,
            edition_date,
            payload.period_filter,
            payload.density_mode,
            payload.chief_note,
            len(articles),
            snapshot_json,
            docx_path,
        )
    except sqlite3.IntegrityError:
        raise HTTPException(status_code=409, detail="Une archive portant cette référence existe déjà (réessayez).")

    if payload.unstar_after:
        archived_ids = [a["id"] for a in articles]
        def _unstar() -> None:
            with get_db_connection() as conn:
                ph = ",".join("?" for _ in archived_ids)
                conn.execute(
                    f"""
                    UPDATE articles
                    SET is_bookmarked = 0, sdat_rubrique = NULL,
                        workflow_status = 'raw', proposed_by = '', validated_by = '', validated_at = NULL
                    WHERE id IN ({ph})
                    """,
                    archived_ids,
                )
                conn.commit()
        await asyncio.to_thread(_unstar)

    return archived


@router.get("/archives")
async def list_archives_route(limit: int = Query(default=50, ge=1, le=200)) -> List[Dict[str, Any]]:
    return await asyncio.to_thread(get_archived_bulletins, limit)


@router.get("/archives/compare")
async def compare_archives_route(
    left_id: int = Query(..., ge=1),
    right_id: int = Query(..., ge=1),
) -> Dict[str, Any]:
    diff = await asyncio.to_thread(compare_archived_bulletins, left_id, right_id)
    if not diff:
        raise HTTPException(status_code=404, detail="Une des deux éditions archivées est introuvable.")
    return diff


@router.get("/archives/{edition_id}/preview", response_class=HTMLResponse)
async def preview_archive_route(edition_id: int) -> HTMLResponse:
    html_doc = await asyncio.to_thread(render_archived_bulletin_html, edition_id)
    if html_doc is None:
        raise HTTPException(status_code=404, detail="Édition archivée introuvable.")
    return HTMLResponse(content=html_doc)


@router.get("/archives/{edition_id}/docx")
async def download_archive_docx_route(edition_id: int) -> Response:
    archive = await asyncio.to_thread(get_archived_bulletin_by_id, edition_id)
    if not archive:
        raise HTTPException(status_code=404, detail="Édition archivée introuvable.")

    docx_path = archive.get("docx_path")
    if docx_path and os.path.isfile(docx_path):
        docx_bytes = await asyncio.to_thread(lambda: open(docx_path, "rb").read())
    else:
        try:
            snapshot = json.loads(archive.get("snapshot_json") or "[]")
        except json.JSONDecodeError:
            snapshot = []
        docx_bytes = await asyncio.to_thread(
            generate_sdat_bulletin_docx,
            edition=archive.get("edition") or "Matinée",
            period_filter=archive.get("period_filter") or "all",
            density_mode=archive.get("density_mode") or "complet",
            chief_note=archive.get("chief_note") or "",
            articles_override=snapshot,
            ref_code_override=archive.get("ref_code"),
            edition_date_override=archive.get("edition_date"),
        )

    safe_ref = "".join(
        c
        for c in unicodedata.normalize("NFKD", archive["ref_code"]).encode("ascii", "ignore").decode("ascii")
        if c.isalnum() or c in ("-", "_")
    ) or "archive"
    filename = f"{safe_ref}.docx"
    return Response(
        content=docx_bytes,
        media_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@router.delete("/archives/{edition_id}")
async def delete_archive_route(edition_id: int, request: Request) -> Dict[str, str]:
    require_chief_role(request, f"Suppression archive Revue SDAT #{edition_id}")
    ok = await asyncio.to_thread(delete_archived_bulletin, edition_id)
    if not ok:
        raise HTTPException(status_code=404, detail="Édition archivée introuvable.")
    return {"message": "Archive supprimée."}
