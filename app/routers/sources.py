"""Routeur Sources RSS/Atom, Web Feeds (sites sans RSS), Telegram OSINT, Catalogue & OPML 2.0."""

import asyncio
import sqlite3
import urllib.parse
from typing import Any, Dict, List

from fastapi import APIRouter, BackgroundTasks, File, HTTPException, Query, UploadFile
from fastapi.responses import Response

from app.collector import poll_all_active_sources, poll_direct_source
from app.core.config import get_settings
from app.core.security import SSRFError, sanitize_telegram_handle, validate_external_url
from app.database import get_db_connection, utc_offset_iso
from app.feed_engine import (
    CURATED_SOURCES_CATALOG,
    discover_feeds,
    generate_opml_content,
    parse_opml_content,
)
from app.models.schemas import (
    CreateSourcePayload,
    DiscoverFeedPayload,
    InstallCatalogPayload,
    TelegramChannelPayload,
    UpdateSourcePayload,
    WebFeedPreviewPayload,
)
from app.services.web_feed_scraper import scrape_web_feed

router = APIRouter(prefix="/api/sources", tags=["Sources, Web Feeds & OPML"])


def _list_sources_sync() -> List[Dict[str, Any]]:
    """Corrige le double-comptage V5 lorsqu'une source appartient à plusieurs dossiers."""
    c24 = utc_offset_iso(hours=24)
    with get_db_connection() as conn:
        rows = conn.execute(
            """
            SELECT s.id, s.name, s.feed_url, s.site_url, s.favicon_url, s.category, s.color,
                   s.is_active, s.last_polled_at, s.last_error, s.consecutive_errors,
                   s.source_type, s.css_selector, s.poll_interval_min, COALESCE(s.reliability_grade, '') AS reliability_grade, s.created_at,
                   (SELECT COUNT(*) FROM articles a WHERE a.source_id = s.id) AS articles_count,
                   (SELECT COUNT(*) FROM articles a WHERE a.source_id = s.id AND a.published_at >= ?) AS articles_24h,
                   (SELECT sf.folder_id FROM source_folders sf WHERE sf.source_id = s.id LIMIT 1) AS folder_id
            FROM sources s
            ORDER BY s.name ASC
            """,
            (c24,),
        ).fetchall()
        out = []
        for r in rows:
            d = dict(r)
            d["is_active"] = bool(d["is_active"])
            d["articles_count"] = d["articles_count"] or 0
            d["articles_24h"] = d["articles_24h"] or 0
            out.append(d)
        return out


@router.get("")
async def list_sources() -> List[Dict[str, Any]]:
    return await asyncio.to_thread(_list_sources_sync)


@router.post("/discover")
async def discover_feed_endpoint(payload: DiscoverFeedPayload) -> Dict[str, Any]:
    return await discover_feeds(payload.url)


@router.post("/web-feed/preview")
async def preview_web_feed_endpoint(payload: WebFeedPreviewPayload) -> Dict[str, Any]:
    """Teste en direct le scraper Web Feed sur un site officiel/institutionnel sans RSS."""
    return await scrape_web_feed(payload.url, css_selector=payload.css_selector, limit=15)


@router.post("", status_code=201)
async def create_source(payload: CreateSourcePayload, background_tasks: BackgroundTasks) -> Dict[str, Any]:
    try:
        await validate_external_url(payload.feed_url)
    except SSRFError as exc:
        raise HTTPException(status_code=400, detail=f"URL source refusée (sécurité SSRF) : {exc}")

    domain = urllib.parse.urlparse(payload.site_url or payload.feed_url).netloc
    favicon = payload.favicon_url or f"https://www.google.com/s2/favicons?domain={domain}&sz=64"

    with get_db_connection() as conn:
        try:
            cur = conn.cursor()
            cur.execute(
                """
                INSERT INTO sources (
                    name, feed_url, site_url, favicon_url, category, color,
                    source_type, css_selector, poll_interval_min, is_active
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 1)
                """,
                (
                    payload.name.strip(),
                    payload.feed_url,
                    payload.site_url or payload.feed_url,
                    favicon,
                    payload.category.strip(),
                    payload.color,
                    payload.source_type,
                    (payload.css_selector or "").strip() or None,
                    payload.poll_interval_min,
                ),
            )
            source_id = cur.lastrowid
            if payload.folder_id is not None:
                cur.execute(
                    "INSERT OR IGNORE INTO source_folders (source_id, folder_id) VALUES (?, ?)",
                    (source_id, payload.folder_id),
                )
            conn.commit()
        except sqlite3.IntegrityError:
            raise HTTPException(status_code=409, detail="Une source avec cette URL existe déjà.")

    background_tasks.add_task(poll_direct_source, source_id)
    return {
        "id": source_id,
        "name": payload.name.strip(),
        "feed_url": payload.feed_url,
        "source_type": payload.source_type,
        "message": "Source ajoutée et première collecte lancée.",
    }


@router.put("/{source_id}")
async def update_source(source_id: int, payload: UpdateSourcePayload) -> Dict[str, Any]:
    if payload.feed_url:
        try:
            await validate_external_url(payload.feed_url)
        except SSRFError as exc:
            raise HTTPException(status_code=400, detail=f"URL source refusée (sécurité SSRF) : {exc}")

    updates = []
    params: List[Any] = []
    for field_name in ("name", "feed_url", "site_url", "category", "color", "source_type", "css_selector", "poll_interval_min"):
        val = getattr(payload, field_name)
        if val is not None:
            updates.append(f"{field_name} = ?")
            params.append(val.strip() if isinstance(val, str) else val)

    with get_db_connection() as conn:
        if not conn.execute("SELECT 1 FROM sources WHERE id = ?", (source_id,)).fetchone():
            raise HTTPException(status_code=404, detail="Source introuvable.")
        try:
            if updates:
                conn.execute(f"UPDATE sources SET {', '.join(updates)} WHERE id = ?", [*params, source_id])
            if "folder_id" in payload.model_fields_set:
                conn.execute("DELETE FROM source_folders WHERE source_id = ?", (source_id,))
                if payload.folder_id is not None:
                    conn.execute(
                        "INSERT INTO source_folders (source_id, folder_id) VALUES (?, ?)",
                        (source_id, payload.folder_id),
                    )
            conn.commit()
        except sqlite3.IntegrityError as exc:
            raise HTTPException(status_code=409, detail=f"Conflit de données lors de la mise à jour : {exc}")
    return {"id": source_id, "updated": True}


@router.patch("/{source_id}/toggle")
async def toggle_source(source_id: int) -> Dict[str, Any]:
    with get_db_connection() as conn:
        row = conn.execute("SELECT is_active FROM sources WHERE id = ?", (source_id,)).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Source introuvable.")
        new_state = 0 if row["is_active"] else 1
        conn.execute("UPDATE sources SET is_active = ?, consecutive_errors = 0 WHERE id = ?", (new_state, source_id))
        conn.commit()
    return {"id": source_id, "is_active": bool(new_state)}


@router.delete("/{source_id}")
async def delete_source(
    source_id: int,
    delete_articles: bool = Query(default=False),
    keep_starred: bool = Query(default=True),
) -> Dict[str, Any]:
    with get_db_connection() as conn:
        row = conn.execute("SELECT name FROM sources WHERE id = ?", (source_id,)).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Source introuvable.")
        deleted_arts = 0
        if delete_articles:
            cur = conn.cursor()
            if keep_starred:
                cur.execute("DELETE FROM articles WHERE source_id = ? AND is_bookmarked = 0", (source_id,))
            else:
                cur.execute("DELETE FROM articles WHERE source_id = ?", (source_id,))
            deleted_arts = cur.rowcount
        conn.execute("DELETE FROM sources WHERE id = ?", (source_id,))
        conn.commit()
    return {"message": f"Source '{row['name']}' supprimée.", "deleted_articles": deleted_arts}


@router.delete("/{source_id}/articles")
async def purge_source_articles(
    source_id: int,
    keep_starred: bool = Query(default=True),
) -> Dict[str, Any]:
    with get_db_connection() as conn:
        if not conn.execute("SELECT 1 FROM sources WHERE id = ?", (source_id,)).fetchone():
            raise HTTPException(status_code=404, detail="Source introuvable.")
        cur = conn.cursor()
        if keep_starred:
            cur.execute("DELETE FROM articles WHERE source_id = ? AND is_bookmarked = 0", (source_id,))
        else:
            cur.execute("DELETE FROM articles WHERE source_id = ?", (source_id,))
        cnt = cur.rowcount
        conn.commit()
    return {"deleted_articles": cnt, "message": f"{cnt} article(s) purgé(s) pour cette source."}


@router.post("/{source_id}/sync")
async def sync_single_source(source_id: int, background_tasks: BackgroundTasks) -> Dict[str, str]:
    with get_db_connection() as conn:
        row = conn.execute("SELECT name FROM sources WHERE id = ?", (source_id,)).fetchone()
    if not row:
        raise HTTPException(status_code=404, detail="Source introuvable.")
    background_tasks.add_task(poll_direct_source, source_id)
    return {"message": f"Synchronisation lancée pour '{row['name']}'.", "status": "processing"}


@router.get("/catalog")
async def get_sources_catalog() -> List[Dict[str, Any]]:
    with get_db_connection() as conn:
        installed = {r[0] for r in conn.execute("SELECT feed_url FROM sources").fetchall()}
    return [{**item, "is_installed": item["feed_url"] in installed} for item in CURATED_SOURCES_CATALOG]


@router.post("/catalog/install")
async def install_from_catalog(
    payload: InstallCatalogPayload,
    background_tasks: BackgroundTasks,
) -> Dict[str, Any]:
    by_url = {item["feed_url"]: item for item in CURATED_SOURCES_CATALOG}
    added_ids: List[int] = []
    with get_db_connection() as conn:
        folder_map = {r["name"]: r["id"] for r in conn.execute("SELECT id, name FROM folders").fetchall()}
        cur = conn.cursor()
        for url in payload.feed_urls:
            spec = by_url.get(url)
            if not spec:
                continue
            domain = urllib.parse.urlparse(spec["site_url"]).netloc
            favicon = f"https://www.google.com/s2/favicons?domain={domain}&sz=64"
            cur.execute(
                """
                INSERT OR IGNORE INTO sources (name, feed_url, site_url, favicon_url, category, color, source_type, is_active)
                VALUES (?, ?, ?, ?, ?, ?, ?, 1)
                """,
                (
                    spec["name"],
                    spec["feed_url"],
                    spec["site_url"],
                    favicon,
                    spec["category"],
                    spec["color"],
                    spec.get("source_type", "presse_indep"),
                ),
            )
            if cur.rowcount > 0:
                sid = cur.lastrowid
                added_ids.append(sid)
                region = spec.get("region", "")
                target_folder = next((fid for fname, fid in folder_map.items() if region.lower() in fname.lower()), None)
                if target_folder:
                    cur.execute("INSERT OR IGNORE INTO source_folders (source_id, folder_id) VALUES (?, ?)", (sid, target_folder))
        conn.commit()

    for sid in added_ids:
        background_tasks.add_task(poll_direct_source, sid)
    return {"installed_count": len(added_ids), "source_ids": added_ids}


@router.post("/opml-import")
async def import_opml(
    background_tasks: BackgroundTasks,
    file: UploadFile = File(...),
) -> Dict[str, Any]:
    """Import OPML 2.0 sécurisé (plafond taille 5 Mo, defusedxml, BackgroundTasks injecté correctement)."""
    max_bytes = get_settings().max_opml_bytes
    content = await file.read(max_bytes + 1)
    if len(content) > max_bytes:
        raise HTTPException(status_code=413, detail=f"Fichier OPML trop volumineux (max {max_bytes // (1024*1024)} Mo).")

    try:
        feeds = parse_opml_content(content.decode("utf-8", errors="replace"))
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))

    if not feeds:
        raise HTTPException(status_code=400, detail="Aucun flux valide trouvé dans ce fichier OPML.")

    imported = 0
    with get_db_connection() as conn:
        cur = conn.cursor()
        for f in feeds:
            cur.execute(
                """
                INSERT OR IGNORE INTO sources (name, feed_url, site_url, category, is_active)
                VALUES (?, ?, ?, ?, 1)
                """,
                (f["name"], f["feed_url"], f.get("site_url"), f.get("category", "Général")),
            )
            if cur.rowcount > 0:
                imported += 1
        conn.commit()

    if imported > 0:
        background_tasks.add_task(poll_all_active_sources)

    return {
        "total_found": len(feeds),
        "imported_count": imported,
        "message": f"{imported} nouveau(x) flux importé(s) avec succès.",
    }


@router.get("/opml-export")
async def export_opml() -> Response:
    with get_db_connection() as conn:
        rows = [dict(r) for r in conn.execute("SELECT name, feed_url, site_url, category FROM sources ORDER BY category, name").fetchall()]
    xml_out = generate_opml_content(rows)
    return Response(
        content=xml_out.encode("utf-8"),
        media_type="application/xml; charset=utf-8",
        headers={"Content-Disposition": 'attachment; filename="openveille_sources.opml"'},
    )


@router.post("/telegram/add", status_code=201)
async def add_telegram_channel(
    payload: TelegramChannelPayload,
    background_tasks: BackgroundTasks,
) -> Dict[str, Any]:
    try:
        handle = sanitize_telegram_handle(payload.handle)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))

    feed_url = f"https://t.me/s/{handle}"
    display_name = (payload.name or f"Telegram OSINT — @{handle}").strip()

    with get_db_connection() as conn:
        try:
            cur = conn.cursor()
            cur.execute(
                """
                INSERT INTO sources (name, feed_url, site_url, favicon_url, category, color, source_type, is_active)
                VALUES (?, ?, ?, 'https://telegram.org/favicon.ico', 'OSINT Terrain', ?, 'osint_terrain', 1)
                """,
                (display_name, feed_url, feed_url, payload.color),
            )
            sid = cur.lastrowid
            if payload.folder_id is not None:
                cur.execute("INSERT OR IGNORE INTO source_folders (source_id, folder_id) VALUES (?, ?)", (sid, payload.folder_id))
            conn.commit()
        except sqlite3.IntegrityError:
            raise HTTPException(status_code=409, detail=f"Le canal Telegram @{handle} est déjà abonné.")

    background_tasks.add_task(poll_direct_source, sid)
    return {"id": sid, "handle": handle, "name": display_name, "feed_url": feed_url}
