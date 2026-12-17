import os
import sqlite3
import json
from pathlib import Path

def deploy():
    db_path = os.environ.get("DATABASE_PATH") or str(Path(__file__).resolve().parent.parent / "data" / "veille.db")
    conn = sqlite3.connect(db_path, timeout=30.0)
    conn.row_factory = sqlite3.Row
    cursor = conn.cursor()

    print("=== 1. CRÉATION DES 6 CATÉGORIES GÉOPOLITIQUES SOUVERAINES ===")
    target_categories = [
        {"name": "Djibouti", "icon": "flag", "pos": 1},
        {"name": "Éthiopie", "icon": "layers", "pos": 2},
        {"name": "Somalie", "icon": "compass", "pos": 3},
        {"name": "Yémen", "icon": "shield", "pos": 4},
        {"name": "Terrorisme", "icon": "alert-triangle", "pos": 5},
        {"name": "Corne de l'Afrique", "icon": "globe", "pos": 6},
    ]

    category_map = {}
    for cat in target_categories:
        # Chercher par nom exact ou ancien nom
        cursor.execute("SELECT id FROM folders WHERE name = ?", (cat["name"],))
        row = cursor.fetchone()
        if not row:
            # Chercher par ancien nom approchant
            if cat["name"] == "Éthiopie":
                cursor.execute("SELECT id FROM folders WHERE name LIKE 'Éthiopie%'")
            elif cat["name"] == "Somalie":
                cursor.execute("SELECT id FROM folders WHERE name LIKE 'Somalie%'")
            elif cat["name"] == "Yémen":
                cursor.execute("SELECT id FROM folders WHERE name LIKE 'Yémen%'")
            elif cat["name"] == "Terrorisme":
                cursor.execute("SELECT id FROM folders WHERE name LIKE 'Terrorisme%'")
            elif cat["name"] == "Corne de l'Afrique":
                cursor.execute("SELECT id FROM folders WHERE name LIKE '%Corne%'")
            else:
                row = None
            if not row:
                row = cursor.fetchone()

        if row:
            f_id = row["id"]
            cursor.execute("UPDATE folders SET name = ?, icon = ?, position = ? WHERE id = ?", (cat["name"], cat["icon"], cat["pos"], f_id))
        else:
            cursor.execute("INSERT INTO folders (name, icon, position) VALUES (?, ?, ?)", (cat["name"], cat["icon"], cat["pos"]))
            f_id = cursor.lastrowid

        category_map[cat["name"]] = f_id
        print(f" -> Catégorie #{f_id} : '{cat['name']}' (pos {cat['pos']}, icon {cat['icon']})")

    # Supprimer les anciens dossiers non listés
    valid_ids = list(category_map.values())
    cursor.execute("DELETE FROM folders WHERE id NOT IN ({})".format(','.join('?' * len(valid_ids))), valid_ids)
    cursor.execute("DELETE FROM source_folders WHERE folder_id NOT IN ({})".format(','.join('?' * len(valid_ids))), valid_ids)

    print("\n=== 2. INTÉGRATION DU TRIPTYQUE NATIONAL DJIBOUTIEN ===")
    djibouti_sources = [
        {
            "name": "La Nation Djibouti",
            "feed_url": "https://www.lanation.dj/feed/",
            "site_url": "https://www.lanation.dj",
            "category": "Djibouti",
            "color": "#2563eb"
        },
        {
            "name": "Agence Djiboutienne d'Information (ADI)",
            "feed_url": "https://www.adi.dj/rss",
            "site_url": "https://www.adi.dj",
            "category": "Djibouti",
            "color": "#1d4ed8"
        },
        {
            "name": "Radio Télévision de Djibouti (RTD)",
            "feed_url": "https://www.rtd.dj/feed/",
            "site_url": "https://www.rtd.dj",
            "category": "Djibouti",
            "color": "#3b82f6"
        }
    ]

    for d_src in djibouti_sources:
        cursor.execute("SELECT id FROM sources WHERE feed_url = ? OR name = ?", (d_src["feed_url"], d_src["name"]))
        existing = cursor.fetchone()
        if existing:
            cursor.execute("""
                UPDATE sources 
                SET name = ?, feed_url = ?, site_url = ?, category = ?, is_active = 1
                WHERE id = ?
            """, (d_src["name"], d_src["feed_url"], d_src["site_url"], d_src["category"], existing["id"]))
            s_id = existing["id"]
            print(f" -> Source #{s_id} '{d_src['name']}' mise à jour (Catégorie: Djibouti).")
        else:
            cursor.execute("""
                INSERT INTO sources (name, feed_url, site_url, category, is_active, consecutive_errors, articles_count)
                VALUES (?, ?, ?, ?, 1, 0, 0)
            """, (d_src["name"], d_src["feed_url"], d_src["site_url"], d_src["category"]))
            s_id = cursor.lastrowid
            print(f" -> Nouvelle source #{s_id} '{d_src['name']}' insérée avec succès !")

    print("\n=== 3. AFFECTATION RIGOUREUSE DES SOURCES DANS LES CATÉGORIES ===")
    cursor.execute("DELETE FROM source_folders")
    cursor.execute("SELECT id, name, feed_url, category FROM sources")
    sources = cursor.fetchall()

    for s in sources:
        s_id = s["id"]
        s_name = s["name"]
        cat = s["category"] or ""
        
        target_f = None
        # Règle d'affectation
        if any(w in s_name for w in ["La Nation", "ADI", "RTD", "Djibouti"]) or cat == "Djibouti" or cat == "Presse Nationale":
            target_f = category_map["Djibouti"]
            cursor.execute("UPDATE sources SET category = 'Djibouti' WHERE id = ?", (s_id,))
            # Rattacher aussi à la Corne de l'Afrique
            cursor.execute("INSERT OR IGNORE INTO source_folders (source_id, folder_id) VALUES (?, ?)", (s_id, category_map["Corne de l'Afrique"]))
        elif any(w in s_name for w in ["Reporter", "Addis", "Capital Ethiopia", "Fortune", "Borkena", "Ethiopia Insight"]) or cat == "Éthiopie":
            target_f = category_map["Éthiopie"]
            cursor.execute("UPDATE sources SET category = 'Éthiopie' WHERE id = ?", (s_id,))
            cursor.execute("INSERT OR IGNORE INTO source_folders (source_id, folder_id) VALUES (?, ?)", (s_id, category_map["Corne de l'Afrique"]))
        elif any(w in s_name for w in ["Saba", "South24", "Sana'a", "Masirah", "Mashhad", "Mareb"]) or cat == "Yémen":
            target_f = category_map["Yémen"]
            cursor.execute("UPDATE sources SET category = 'Yémen' WHERE id = ?", (s_id,))
        elif any(w in s_name for w in ["Long War", "Soufan", "Militant", "CTC", "CAT", "Terrorisme", "Extremism", "ICCT", "Radicalization"]) or cat == "Terrorisme":
            target_f = category_map["Terrorisme"]
            cursor.execute("UPDATE sources SET category = 'Terrorisme' WHERE id = ?", (s_id,))
        else:
            # Somalie / Somaliland
            target_f = category_map["Somalie"]
            cursor.execute("UPDATE sources SET category = 'Somalie' WHERE id = ?", (s_id,))
            cursor.execute("INSERT OR IGNORE INTO source_folders (source_id, folder_id) VALUES (?, ?)", (s_id, category_map["Corne de l'Afrique"]))

        if target_f:
            cursor.execute("INSERT OR REPLACE INTO source_folders (source_id, folder_id) VALUES (?, ?)", (s_id, target_f))

    print(f" -> {len(sources)} sources réparties dans les catégories souveraines.")

    print("\n=== 4. HARMONISATION DES MOTS-CLÉS DE VEILLE ===")
    # Mots-clés officiels
    kw_specs = [
        {"term": "Djibouti", "color": "#1d4ed8", "cat": "Corne de l'Afrique"},
        {"term": "Éthiopie", "color": "#d97706", "cat": "Corne de l'Afrique"},
        {"term": "Somalie", "color": "#059669", "cat": "Corne de l'Afrique"},
        {"term": "Somaliland", "color": "#ec4899", "cat": "Corne de l'Afrique"},
        {"term": "Yémen", "color": "#ef4444", "cat": "Moyen-Orient & Mer Rouge"},
        {"term": "Houthis / Mer Rouge", "color": "#dc2626", "cat": "Moyen-Orient & Mer Rouge"},
        {"term": "Al-Shabaab / Terrorisme", "color": "#991b1b", "cat": "Sécurité & Menaces"},
        {"term": "Corne de l'Afrique", "color": "#8b5cf6", "cat": "Régional"},
    ]
    for kw in kw_specs:
        cursor.execute("SELECT id FROM keywords WHERE term = ?", (kw["term"],))
        row = cursor.fetchone()
        if row:
            cursor.execute("UPDATE keywords SET color = ?, category = ?, is_active = 1 WHERE id = ?", (kw["color"], kw["cat"], row["id"]))
        else:
            cursor.execute("INSERT INTO keywords (term, color, category, language, is_active) VALUES (?, ?, ?, 'fr', 1)", (kw["term"], kw["color"], kw["cat"]))

    print("\n=== 5. RETAGAGE DES ARTICLES DIRECTS (ZÉRO ARTICLE SANS PÔLE) ===")
    cursor.execute("""
        UPDATE articles 
        SET keyword_term = (SELECT category FROM sources WHERE sources.id = articles.source_id)
        WHERE (keyword_term IS NULL OR keyword_term = '') AND source_id IS NOT NULL
    """)
    print(f" -> {cursor.rowcount} articles directs rattachés immédiatement à leur pôle national.")

    conn.commit()
    conn.close()
    print("\n✅ Déploiement des Théâtres Géopolitiques achevé avec succès !")

if __name__ == '__main__':
    deploy()
