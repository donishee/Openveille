import os
import sqlite3
from pathlib import Path

DB_PATH = os.environ.get("DATABASE_PATH") or str(Path(__file__).resolve().parent.parent / "data" / "veille.db")
conn = sqlite3.connect(f"file:{DB_PATH}?mode=ro", uri=True, timeout=10.0)
cursor = conn.cursor()

print("=== DOSSIERS (FOLDERS) ===")
cursor.execute("SELECT id, name, icon, position FROM folders ORDER BY position, id")
for f in cursor.fetchall():
    cursor.execute("SELECT COUNT(*) FROM source_folders WHERE folder_id = ?", (f[0],))
    src_cnt = cursor.fetchone()[0]
    cursor.execute("""
        SELECT COUNT(DISTINCT a.id) FROM articles a 
        JOIN source_folders sf ON a.source_id = sf.source_id 
        WHERE sf.folder_id = ?
    """, (f[0],))
    art_cnt = cursor.fetchone()[0]
    print(f"Folder #{f[0]}: {f[1]} (icon: {f[2]}, pos: {f[3]}) -> {src_cnt} sources, {art_cnt} articles")

print("\n=== SOURCES SANS DOSSIER ===")
cursor.execute("""
    SELECT s.id, s.name, s.category FROM sources s
    LEFT JOIN source_folders sf ON s.id = sf.source_id
    WHERE sf.folder_id IS NULL
""")
for s in cursor.fetchall():
    print(f"Orphan source #{s[0]}: {s[1]} (cat: {s[2]})")

print("\n=== MOTS-CLÉS (KEYWORDS) ===")
cursor.execute("SELECT id, term, category, color, is_active FROM keywords ORDER BY id")
for kw in cursor.fetchall():
    cursor.execute("SELECT COUNT(*) FROM articles WHERE keyword_id = ?", (kw[0],))
    art_cnt = cursor.fetchone()[0]
    print(f"Keyword #{kw[0]}: \"{kw[1]}\" (cat: {kw[2]}, color: {kw[3]}, active: {kw[4]}) -> {art_cnt} articles")

print("\n=== RÈGLES AUTOMATIQUES (RULES) ===")
cursor.execute("SELECT id, name, is_active, conditions_json, actions_json, hit_count FROM rules")
for r in cursor.fetchall():
    print(f"Rule #{r[0]}: {r[1]} (active: {r[2]}, hits: {r[5]})")

conn.close()
