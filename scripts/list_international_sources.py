import os
import sqlite3
from pathlib import Path

DB_PATH = os.environ.get("DATABASE_PATH") or str(Path(__file__).resolve().parent.parent / "data" / "veille.db")
conn = sqlite3.connect(f"file:{DB_PATH}?mode=ro", uri=True)
cursor = conn.cursor()

cursor.execute('''
    SELECT s.id, s.name, s.feed_url, s.category, f.name 
    FROM sources s
    LEFT JOIN source_folders sf ON s.id = sf.source_id
    LEFT JOIN folders f ON sf.folder_id = f.id
    ORDER BY f.position, s.name
''')
rows = cursor.fetchall()

by_cat = {}
for r in rows:
    folder = r[4] or 'Sans dossier'
    by_cat.setdefault(folder, []).append((r[0], r[1], r[2], r[3]))

for f_name, src_list in by_cat.items():
    print(f"\n📂 {f_name} ({len(src_list)} sources) :")
    for s_id, s_name, s_url, s_cat in src_list:
        print(f"   - #{s_id} {s_name} ({s_url})")

conn.close()
