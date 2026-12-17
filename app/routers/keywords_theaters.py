"""Routeur Mots-Clés, Théâtres Géopolitiques (Dossiers) et Vues Sauvegardées."""

import asyncio
import sqlite3
from typing import Any, Dict, List

from fastapi import APIRouter, BackgroundTasks, HTTPException, Query

from app.collector import poll_direct_source, preview_keyword_stream, sync_keyword
from app.database import (
    create_saved_view,
    delete_saved_view,
    get_db_connection,
    get_saved_views,
    update_saved_view,
    utc_offset_iso,
)
from app.feed_engine import discover_feeds
from app.models.schemas import (
    AddFolderKeywordPayload,
    FolderCreate,
    FolderSourceAssign,
    FolderUpdate,
    KeywordCreate,
    SavedViewCreate,
    SavedViewUpdate,
    SourceFolderAssign,
)

router = APIRouter(prefix="/api", tags=["Théâtres, Mots-clés & Vues"])


# -------------------------------------------------------------
# MOTS-CLÉS & ÉDITEURS
# -------------------------------------------------------------

@router.get("/keywords")
async def list_keywords() -> List[Dict[str, Any]]:
    def _query() -> List[Dict[str, Any]]:
        c24 = utc_offset_iso(hours=24)
        c48 = utc_offset_iso(hours=48)
        c7d = utc_offset_iso(days=7)
        c30d = utc_offset_iso(days=30)
        with get_db_connection() as conn:
            rows = conn.execute(
                """
                SELECT k.id, k.term, k.category, k.color, k.language, k.is_active,
                       k.created_at, k.last_synced_at, k.folder_id,
                       COUNT(a.id) AS articles_count,
                       SUM(CASE WHEN a.published_at >= ? THEN 1 ELSE 0 END) AS articles_24h,
                       SUM(CASE WHEN a.published_at >= ? THEN 1 ELSE 0 END) AS articles_48h,
                       SUM(CASE WHEN a.published_at >= ? THEN 1 ELSE 0 END) AS articles_7d,
                       SUM(CASE WHEN a.published_at >= ? THEN 1 ELSE 0 END) AS articles_30d,
                       MAX(a.published_at) AS last_article_at
                FROM keywords k
                LEFT JOIN articles a ON a.keyword_id = k.id
                GROUP BY k.id
                ORDER BY k.id ASC
                """,
                (c24, c48, c7d, c30d),
            ).fetchall()
            out = []
            for r in rows:
                d = dict(r)
                for k in ("articles_count", "articles_24h", "articles_48h", "articles_7d", "articles_30d"):
                    d[k] = d[k] or 0
                d["is_active"] = bool(d["is_active"])
                out.append(d)
            return out

    return await asyncio.to_thread(_query)


@router.get("/keywords/preview")
async def preview_keyword(
    term: str = Query(..., min_length=2),
    language: str = Query(default="all"),
    limit: int = Query(default=25, ge=1, le=50),
) -> Dict[str, Any]:
    return await preview_keyword_stream(term, language=language, limit=limit)


@router.get("/publishers")
async def list_publishers(limit: int = Query(default=60, ge=1, le=200)) -> List[Dict[str, Any]]:
    def _q() -> List[Dict[str, Any]]:
        with get_db_connection() as conn:
            rows = conn.execute(
                """
                SELECT source_name, COUNT(*) AS count, MAX(published_at) AS last_at
                FROM articles
                WHERE source_name IS NOT NULL AND trim(source_name) != ''
                GROUP BY source_name
                ORDER BY count DESC
                LIMIT ?
                """,
                (limit,),
            ).fetchall()
            return [dict(r) for r in rows]

    return await asyncio.to_thread(_q)


@router.post("/keywords", status_code=201)
async def create_keyword(payload: KeywordCreate, background_tasks: BackgroundTasks) -> Dict[str, Any]:
    with get_db_connection() as conn:
        try:
            cur = conn.cursor()
            cur.execute(
                """
                INSERT INTO keywords (term, category, color, language, is_active, folder_id)
                VALUES (?, ?, ?, ?, 1, ?)
                """,
                (payload.term, payload.category, payload.color, payload.language, payload.folder_id),
            )
            kw_id = cur.lastrowid
            conn.commit()
        except sqlite3.IntegrityError:
            raise HTTPException(status_code=409, detail=f"Le mot-clé '{payload.term}' existe déjà.")

    background_tasks.add_task(sync_keyword, kw_id, payload.term, payload.category, payload.language)
    return {
        "id": kw_id,
        "term": payload.term,
        "category": payload.category,
        "color": payload.color,
        "language": payload.language,
        "folder_id": payload.folder_id,
        "is_active": True,
        "message": f"Mot-clé '{payload.term}' ajouté. Collecte lancée en arrière-plan.",
    }


@router.patch("/keywords/{keyword_id}/toggle")
async def toggle_keyword(keyword_id: int) -> Dict[str, Any]:
    with get_db_connection() as conn:
        row = conn.execute("SELECT id, is_active FROM keywords WHERE id = ?", (keyword_id,)).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Mot-clé introuvable.")
        new_state = 0 if row["is_active"] else 1
        conn.execute("UPDATE keywords SET is_active = ? WHERE id = ?", (new_state, keyword_id))
        conn.commit()
    return {"id": keyword_id, "is_active": bool(new_state)}


@router.delete("/keywords/{keyword_id}")
async def delete_keyword(keyword_id: int) -> Dict[str, str]:
    with get_db_connection() as conn:
        row = conn.execute("SELECT term FROM keywords WHERE id = ?", (keyword_id,)).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Mot-clé introuvable.")
        conn.execute("DELETE FROM keywords WHERE id = ?", (keyword_id,))
        conn.commit()
    return {"message": f"Mot-clé '{row['term']}' supprimé."}


@router.post("/keywords/{keyword_id}/sync")
async def sync_single_keyword(keyword_id: int, background_tasks: BackgroundTasks) -> Dict[str, str]:
    with get_db_connection() as conn:
        row = conn.execute("SELECT id, term, category, language FROM keywords WHERE id = ?", (keyword_id,)).fetchone()
    if not row:
        raise HTTPException(status_code=404, detail="Mot-clé introuvable.")
    background_tasks.add_task(sync_keyword, row["id"], row["term"], row["category"], row["language"] or "all")
    return {"message": f"Collecte multi-sources lancée pour '{row['term']}'.", "status": "processing"}


# -------------------------------------------------------------
# THÉÂTRES GÉOPOLITIQUES (DOSSIERS)
# -------------------------------------------------------------

def _list_folders_sync() -> List[Dict[str, Any]]:
    c24 = utc_offset_iso(hours=24)
    c48 = utc_offset_iso(hours=48)
    with get_db_connection() as conn:
        folders = [
            dict(r)
            for r in conn.execute("SELECT id, name, icon, position, created_at FROM folders ORDER BY position ASC, id ASC").fetchall()
        ]
        all_sources = conn.execute(
            """
            SELECT sf.folder_id, s.id, s.name, s.feed_url, s.site_url, s.favicon_url,
                   s.color, s.is_active, s.source_type, s.consecutive_errors,
                   (SELECT COUNT(*) FROM articles a WHERE a.source_id = s.id AND a.is_read = 0) AS unread_count,
                   (SELECT COUNT(*) FROM articles a WHERE a.source_id = s.id AND a.published_at >= ?) AS count_24h
            FROM source_folders sf
            JOIN sources s ON s.id = sf.source_id
            ORDER BY s.name ASC
            """,
            (c24,),
        ).fetchall()

        all_kws = conn.execute(
            "SELECT id, term, color, language, is_active, folder_id FROM keywords WHERE folder_id IS NOT NULL ORDER BY id ASC"
        ).fetchall()

        sources_by_folder: Dict[int, List[Dict[str, Any]]] = {}
        for sr in all_sources:
            d = dict(sr)
            fid = d.pop("folder_id")
            d["is_active"] = bool(d["is_active"])
            sources_by_folder.setdefault(fid, []).append(d)

        kws_by_folder: Dict[int, List[Dict[str, Any]]] = {}
        for kr in all_kws:
            d = dict(kr)
            fid = d.pop("folder_id")
            d["is_active"] = bool(d["is_active"])
            kws_by_folder.setdefault(fid, []).append(d)

        for f in folders:
            fid = f["id"]
            f_sources = sources_by_folder.get(fid, [])
            f_kws = kws_by_folder.get(fid, [])
            src_ids = [s["id"] for s in f_sources]
            kw_ids = [k["id"] for k in f_kws]

            conds = []
            params: List[Any] = []
            if src_ids:
                conds.append(f"source_id IN ({','.join('?' for _ in src_ids)})")
                params.extend(src_ids)
            if kw_ids:
                conds.append(f"keyword_id IN ({','.join('?' for _ in kw_ids)})")
                params.extend(kw_ids)

            if conds:
                where_match = "(" + " OR ".join(conds) + ")"
                cnt = conn.execute(
                    f"""
                    SELECT
                        COUNT(*) AS total,
                        SUM(CASE WHEN is_read = 0 THEN 1 ELSE 0 END) AS unread,
                        SUM(CASE WHEN published_at >= ? THEN 1 ELSE 0 END) AS c24,
                        SUM(CASE WHEN published_at >= ? THEN 1 ELSE 0 END) AS c48
                    FROM articles
                    WHERE {where_match}
                    """,
                    [c24, c48, *params],
                ).fetchone()
                f["articles_count"] = cnt["total"] or 0
                f["unread_count"] = cnt["unread"] or 0
                f["count_24h"] = cnt["c24"] or 0
                f["count_48h"] = cnt["c48"] or 0
            else:
                f["articles_count"] = 0
                f["unread_count"] = 0
                f["count_24h"] = 0
                f["count_48h"] = 0

            f["sources"] = f_sources
            f["keywords"] = f_kws
    return folders


@router.get("/folders")
async def list_folders() -> List[Dict[str, Any]]:
    return await asyncio.to_thread(_list_folders_sync)


@router.post("/folders", status_code=201)
async def create_folder(payload: FolderCreate, background_tasks: BackgroundTasks) -> Dict[str, Any]:
    """
    Crée un Théâtre unifié (dossier + mots-clés + sources).
    Corrige les 3 bugs V5 :
    1. Exécute `discover_feeds()` AVANT d'ouvrir la transaction SQLite (zéro lock réseau)
    2. Lit `disc.get('discovered_feeds')` (et non 'feeds')
    3. Planifie `poll_direct_source(src_id)` (et non la route FastAPI `sync_single_source`)
    """
    clean_name = payload.name.strip()

    # Auto-découverte réseau effectuée AVANT toute écriture SQLite
    discovered_feed_obj = None
    discovered_site_url = None
    discovered_favicon = None
    if payload.source_url and payload.source_url.strip():
        disc = await discover_feeds(payload.source_url.strip())
        if disc and disc.get("discovered_feeds"):
            discovered_feed_obj = disc["discovered_feeds"][0]
            discovered_site_url = disc.get("site_url") or payload.source_url.strip()
            discovered_favicon = disc.get("favicon_url")

    created_keywords: List[Dict[str, Any]] = []
    source_to_poll: int | None = None

    with get_db_connection() as conn:
        try:
            cur = conn.cursor()
            cur.execute(
                "INSERT INTO folders (name, icon, position) VALUES (?, ?, ?)",
                (clean_name, payload.icon, payload.position),
            )
            folder_id = cur.lastrowid
        except sqlite3.IntegrityError:
            raise HTTPException(status_code=409, detail=f"Le théâtre '{clean_name}' existe déjà.")

        # Rattachement ou création des mots-clés
        for raw_kw in payload.keywords:
            kw_term = raw_kw.strip()
            if len(kw_term) < 2:
                continue
            existing = conn.execute("SELECT id, term, category, language FROM keywords WHERE lower(term) = lower(?)", (kw_term,)).fetchone()
            if existing:
                conn.execute("UPDATE keywords SET folder_id = ? WHERE id = ?", (folder_id, existing["id"]))
                created_keywords.append(dict(existing))
            else:
                cur.execute(
                    "INSERT INTO keywords (term, category, color, language, is_active, folder_id) VALUES (?, ?, '#3b82f6', 'all', 1, ?)",
                    (kw_term, clean_name, folder_id),
                )
                created_keywords.append({"id": cur.lastrowid, "term": kw_term, "category": clean_name, "language": "all"})

        for sid in payload.sources:
            try:
                cur.execute("INSERT OR IGNORE INTO source_folders (source_id, folder_id) VALUES (?, ?)", (sid, folder_id))
            except sqlite3.IntegrityError:
                continue

        if discovered_feed_obj and discovered_feed_obj.get("feed_url"):
            feed_url = discovered_feed_obj["feed_url"]
            feed_name = discovered_feed_obj.get("name") or clean_name
            ex_src = conn.execute("SELECT id FROM sources WHERE feed_url = ?", (feed_url,)).fetchone()
            if ex_src:
                src_id = ex_src["id"]
            else:
                cur.execute(
                    """
                    INSERT INTO sources (name, feed_url, site_url, favicon_url, category, color, is_active)
                    VALUES (?, ?, ?, ?, ?, '#10b981', 1)
                    """,
                    (feed_name, feed_url, discovered_site_url, discovered_favicon, clean_name),
                )
                src_id = cur.lastrowid
                source_to_poll = src_id
            cur.execute("INSERT OR IGNORE INTO source_folders (source_id, folder_id) VALUES (?, ?)", (src_id, folder_id))

        conn.commit()

    # Tâches de fond lancées APRÈS commit SQLite
    for kw in created_keywords:
        background_tasks.add_task(sync_keyword, kw["id"], kw["term"], kw["category"], kw.get("language") or "all")
    if source_to_poll is not None:
        background_tasks.add_task(poll_direct_source, source_to_poll)

    return {
        "id": folder_id,
        "name": clean_name,
        "icon": payload.icon,
        "position": payload.position,
        "keywords": created_keywords,
        "source_discovered": bool(discovered_feed_obj),
    }


@router.patch("/folders/{folder_id}")
async def update_folder(folder_id: int, payload: FolderUpdate) -> Dict[str, Any]:
    updates = []
    params: List[Any] = []
    if payload.name is not None:
        updates.append("name = ?")
        params.append(payload.name.strip())
    if payload.icon is not None:
        updates.append("icon = ?")
        params.append(payload.icon)
    if payload.position is not None:
        updates.append("position = ?")
        params.append(payload.position)
    if not updates:
        raise HTTPException(status_code=400, detail="Aucun champ à mettre à jour.")

    params.append(folder_id)
    with get_db_connection() as conn:
        try:
            cur = conn.cursor()
            cur.execute(f"UPDATE folders SET {', '.join(updates)} WHERE id = ?", params)
            if cur.rowcount == 0:
                raise HTTPException(status_code=404, detail="Théâtre introuvable.")
            conn.commit()
        except sqlite3.IntegrityError:
            raise HTTPException(status_code=409, detail="Un théâtre portant ce nom existe déjà.")
    return {"id": folder_id, "updated": True}


@router.delete("/folders/{folder_id}")
async def delete_folder(folder_id: int) -> Dict[str, str]:
    with get_db_connection() as conn:
        cur = conn.cursor()
        cur.execute("DELETE FROM folders WHERE id = ?", (folder_id,))
        if cur.rowcount == 0:
            raise HTTPException(status_code=404, detail="Théâtre introuvable.")
        conn.commit()
    return {"message": "Théâtre supprimé."}


@router.post("/folders/{folder_id}/sources")
async def assign_source_to_folder(folder_id: int, payload: FolderSourceAssign) -> Dict[str, Any]:
    with get_db_connection() as conn:
        try:
            conn.execute(
                "INSERT OR IGNORE INTO source_folders (source_id, folder_id) VALUES (?, ?)",
                (payload.source_id, folder_id),
            )
            conn.commit()
        except sqlite3.IntegrityError:
            raise HTTPException(status_code=404, detail="Source ou théâtre introuvable.")
    return {"folder_id": folder_id, "source_id": payload.source_id}


@router.delete("/folders/{folder_id}/sources/{source_id}")
async def remove_source_from_folder(folder_id: int, source_id: int) -> Dict[str, str]:
    with get_db_connection() as conn:
        cur = conn.cursor()
        cur.execute("DELETE FROM source_folders WHERE folder_id = ? AND source_id = ?", (folder_id, source_id))
        if cur.rowcount == 0:
            raise HTTPException(status_code=404, detail="Association introuvable.")
        conn.commit()
    return {"message": "Source détachée du théâtre."}


@router.patch("/sources/{source_id}/folder")
async def move_source_folder(source_id: int, payload: SourceFolderAssign) -> Dict[str, Any]:
    with get_db_connection() as conn:
        if not conn.execute("SELECT 1 FROM sources WHERE id = ?", (source_id,)).fetchone():
            raise HTTPException(status_code=404, detail="Source introuvable.")
        conn.execute("DELETE FROM source_folders WHERE source_id = ?", (source_id,))
        if payload.folder_id is not None:
            try:
                conn.execute(
                    "INSERT INTO source_folders (source_id, folder_id) VALUES (?, ?)",
                    (source_id, payload.folder_id),
                )
            except sqlite3.IntegrityError:
                raise HTTPException(status_code=404, detail="Théâtre cible introuvable.")
        conn.commit()
    return {"source_id": source_id, "folder_id": payload.folder_id}


@router.post("/folders/{folder_id}/keywords", status_code=201)
async def add_keyword_to_folder(
    folder_id: int,
    payload: AddFolderKeywordPayload,
    background_tasks: BackgroundTasks,
) -> Dict[str, Any]:
    with get_db_connection() as conn:
        fld = conn.execute("SELECT id, name FROM folders WHERE id = ?", (folder_id,)).fetchone()
        if not fld:
            raise HTTPException(status_code=404, detail="Théâtre introuvable.")
        existing = conn.execute("SELECT id, term FROM keywords WHERE lower(term) = lower(?)", (payload.term,)).fetchone()
        if existing:
            conn.execute("UPDATE keywords SET folder_id = ?, is_active = 1 WHERE id = ?", (folder_id, existing["id"]))
            kw_id = existing["id"]
        else:
            cur = conn.cursor()
            cur.execute(
                "INSERT INTO keywords (term, category, color, language, is_active, folder_id) VALUES (?, ?, ?, ?, 1, ?)",
                (payload.term, fld["name"], payload.color, payload.language, folder_id),
            )
            kw_id = cur.lastrowid
        conn.commit()

    background_tasks.add_task(sync_keyword, kw_id, payload.term, fld["name"], payload.language)
    return {"id": kw_id, "term": payload.term, "folder_id": folder_id}


@router.delete("/folders/{folder_id}/keywords/{keyword_id}")
async def remove_keyword_from_folder(folder_id: int, keyword_id: int) -> Dict[str, str]:
    with get_db_connection() as conn:
        cur = conn.cursor()
        cur.execute("DELETE FROM keywords WHERE id = ? AND folder_id = ?", (keyword_id, folder_id))
        if cur.rowcount == 0:
            raise HTTPException(status_code=404, detail="Mot-clé introuvable dans ce théâtre.")
        conn.commit()
    return {"message": "Mot-clé retiré du théâtre."}


# -------------------------------------------------------------
# VUES SAUVEGARDÉES
# -------------------------------------------------------------

@router.get("/saved-views")
async def list_saved_views_route() -> List[Dict[str, Any]]:
    return await asyncio.to_thread(get_saved_views)


@router.post("/saved-views", status_code=201)
async def create_saved_view_route(payload: SavedViewCreate) -> Dict[str, Any]:
    return await asyncio.to_thread(
        create_saved_view, payload.name, payload.icon, payload.filters_json, payload.position
    )


@router.patch("/saved-views/{view_id}")
async def update_saved_view_route(view_id: int, payload: SavedViewUpdate) -> Dict[str, Any]:
    ok = await asyncio.to_thread(
        update_saved_view, view_id, payload.name, payload.icon, payload.filters_json, payload.position
    )
    if not ok:
        raise HTTPException(status_code=404, detail="Vue sauvegardée introuvable.")
    return {"id": view_id, "updated": True}


@router.delete("/saved-views/{view_id}")
async def delete_saved_view_route(view_id: int) -> Dict[str, str]:
    ok = await asyncio.to_thread(delete_saved_view, view_id)
    if not ok:
        raise HTTPException(status_code=404, detail="Vue sauvegardée introuvable.")
    return {"message": "Vue sauvegardée supprimée."}
