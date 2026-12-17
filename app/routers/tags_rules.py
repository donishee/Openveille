"""Routeur Tags de qualification et Règles d'automatisation SDAT."""

import sqlite3
from typing import Any, Dict, List

from fastapi import APIRouter, HTTPException

from app.database import get_db_connection
from app.models.schemas import ArticleTagAssign, RuleCreate, RuleUpdate, TagCreate

router = APIRouter(prefix="/api", tags=["Tags & Règles SDAT"])


@router.get("/tags")
async def list_tags() -> List[Dict[str, Any]]:
    with get_db_connection() as conn:
        rows = conn.execute("""
            SELECT t.id, t.name, t.color, t.created_at, COUNT(at.article_id) AS articles_count
            FROM tags t
            LEFT JOIN article_tags at ON at.tag_id = t.id
            GROUP BY t.id
            ORDER BY t.id ASC
        """).fetchall()
        return [dict(r) for r in rows]


@router.post("/tags", status_code=201)
async def create_tag(payload: TagCreate) -> Dict[str, Any]:
    with get_db_connection() as conn:
        try:
            cur = conn.cursor()
            cur.execute("INSERT INTO tags (name, color) VALUES (?, ?)", (payload.name.strip(), payload.color))
            tid = cur.lastrowid
            conn.commit()
        except sqlite3.IntegrityError:
            raise HTTPException(status_code=409, detail=f"Le tag '{payload.name}' existe déjà.")
    return {"id": tid, "name": payload.name.strip(), "color": payload.color, "articles_count": 0}


@router.delete("/tags/{tag_id}")
async def delete_tag(tag_id: int) -> Dict[str, str]:
    with get_db_connection() as conn:
        cur = conn.cursor()
        cur.execute("DELETE FROM tags WHERE id = ?", (tag_id,))
        if cur.rowcount == 0:
            raise HTTPException(status_code=404, detail="Tag introuvable.")
        conn.commit()
    return {"message": "Tag supprimé."}


@router.post("/articles/{article_id}/tags")
async def add_tag_to_article(article_id: int, payload: ArticleTagAssign) -> Dict[str, Any]:
    with get_db_connection() as conn:
        try:
            conn.execute(
                "INSERT OR IGNORE INTO article_tags (article_id, tag_id) VALUES (?, ?)",
                (article_id, payload.tag_id),
            )
            conn.commit()
        except sqlite3.IntegrityError:
            raise HTTPException(status_code=404, detail="Article ou tag introuvable.")
    return {"article_id": article_id, "tag_id": payload.tag_id}


@router.delete("/articles/{article_id}/tags/{tag_id}")
async def remove_tag_from_article(article_id: int, tag_id: int) -> Dict[str, str]:
    with get_db_connection() as conn:
        cur = conn.cursor()
        cur.execute("DELETE FROM article_tags WHERE article_id = ? AND tag_id = ?", (article_id, tag_id))
        if cur.rowcount == 0:
            raise HTTPException(status_code=404, detail="Association tag/article introuvable.")
        conn.commit()
    return {"message": "Tag retiré de la dépêche."}


@router.get("/rules")
async def list_rules() -> List[Dict[str, Any]]:
    with get_db_connection() as conn:
        rows = conn.execute(
            "SELECT id, name, is_active, conditions_json, actions_json, hit_count, created_at FROM rules ORDER BY id ASC"
        ).fetchall()
        out = []
        for r in rows:
            d = dict(r)
            d["is_active"] = bool(d["is_active"])
            out.append(d)
        return out


@router.post("/rules", status_code=201)
async def create_rule(payload: RuleCreate) -> Dict[str, Any]:
    with get_db_connection() as conn:
        cur = conn.cursor()
        cur.execute(
            "INSERT INTO rules (name, is_active, conditions_json, actions_json) VALUES (?, 1, ?, ?)",
            (payload.name.strip(), payload.conditions_json, payload.actions_json),
        )
        rid = cur.lastrowid
        conn.commit()
    return {
        "id": rid,
        "name": payload.name.strip(),
        "is_active": True,
        "conditions_json": payload.conditions_json,
        "actions_json": payload.actions_json,
        "hit_count": 0,
    }


@router.put("/rules/{rule_id}")
async def update_rule(rule_id: int, payload: RuleUpdate) -> Dict[str, Any]:
    updates = []
    params: List[Any] = []
    if payload.name is not None:
        updates.append("name = ?")
        params.append(payload.name.strip())
    if payload.is_active is not None:
        updates.append("is_active = ?")
        params.append(1 if payload.is_active else 0)
    if payload.conditions_json is not None:
        updates.append("conditions_json = ?")
        params.append(payload.conditions_json)
    if payload.actions_json is not None:
        updates.append("actions_json = ?")
        params.append(payload.actions_json)
    if not updates:
        raise HTTPException(status_code=400, detail="Aucun champ à mettre à jour.")

    with get_db_connection() as conn:
        cur = conn.cursor()
        cur.execute(f"UPDATE rules SET {', '.join(updates)} WHERE id = ?", [*params, rule_id])
        if cur.rowcount == 0:
            raise HTTPException(status_code=404, detail="Règle introuvable.")
        conn.commit()
    return {"id": rule_id, "updated": True}


@router.patch("/rules/{rule_id}/toggle")
async def toggle_rule(rule_id: int) -> Dict[str, Any]:
    with get_db_connection() as conn:
        row = conn.execute("SELECT is_active FROM rules WHERE id = ?", (rule_id,)).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Règle introuvable.")
        new_val = 0 if row["is_active"] else 1
        conn.execute("UPDATE rules SET is_active = ? WHERE id = ?", (new_val, rule_id))
        conn.commit()
    return {"id": rule_id, "is_active": bool(new_val)}


@router.delete("/rules/{rule_id}")
async def delete_rule(rule_id: int) -> Dict[str, str]:
    with get_db_connection() as conn:
        cur = conn.cursor()
        cur.execute("DELETE FROM rules WHERE id = ?", (rule_id,))
        if cur.rowcount == 0:
            raise HTTPException(status_code=404, detail="Règle introuvable.")
        conn.commit()
    return {"message": "Règle supprimée."}
