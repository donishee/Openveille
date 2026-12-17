import os
import sqlite3
from pathlib import Path

def purge_sources():
    db_path = os.environ.get("DATABASE_PATH") or str(Path(__file__).resolve().parent.parent / "data" / "veille.db")
    conn = sqlite3.connect(db_path, timeout=30.0)
    cursor = conn.cursor()

    # Identifiants ou motifs des sources internationales / maritimes généralistes à supprimer
    patterns = ['%BBC News Africa%', '%The EastAfrican%', '%Arab News%', '%gCaptain%', '%Maritime Executive%', '%Africanews%', '%RFI Afrique%', '%France 24%']
    
    deleted_sources = []
    total_articles_deleted = 0

    for pat in patterns:
        cursor.execute("SELECT id, name FROM sources WHERE name LIKE ?", (pat,))
        rows = cursor.fetchall()
        for s_id, s_name in rows:
            cursor.execute("DELETE FROM articles WHERE source_id = ?", (s_id,))
            articles_count = cursor.rowcount
            cursor.execute("DELETE FROM source_folders WHERE source_id = ?", (s_id,))
            cursor.execute("DELETE FROM sources WHERE id = ?", (s_id,))
            deleted_sources.append(f"#{s_id} {s_name} ({articles_count} articles supprimés)")
            total_articles_deleted += articles_count

    conn.commit()
    conn.close()

    print(f"Purge terminée : {len(deleted_sources)} source(s) supprimée(s), {total_articles_deleted} article(s) retiré(s).")
    for s in deleted_sources:
        print(f" - {s}")

if __name__ == '__main__':
    purge_sources()
