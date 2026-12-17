import os
import sqlite3
import json
from pathlib import Path

def reorganize():
    db_path = os.environ.get("DATABASE_PATH") or str(Path(__file__).resolve().parent.parent / "data" / "veille.db")
    conn = sqlite3.connect(db_path, timeout=30.0)
    conn.row_factory = sqlite3.Row
    cursor = conn.cursor()

    print("=== ÉTAPE 1 : FUSION ET DÉDOUBLONNAGE DES MOTS-CLÉS ===")
    # Vérifier si 'ethiopia' (#44) existe
    cursor.execute("SELECT id FROM keywords WHERE term = 'ethiopia'")
    eth_kw = cursor.fetchone()
    cursor.execute("SELECT id FROM keywords WHERE term = 'Éthiopie'")
    eth_fr_kw = cursor.fetchone()

    if eth_kw and eth_fr_kw:
        old_id = eth_kw["id"]
        target_id = eth_fr_kw["id"]
        # Réassigner tous les articles de 'ethiopia' vers 'Éthiopie'
        cursor.execute("UPDATE articles SET keyword_id = ?, keyword_term = 'Éthiopie' WHERE keyword_id = ?", (target_id, old_id))
        print(f"-> {cursor.rowcount} articles transférés de 'ethiopia' (ID {old_id}) vers 'Éthiopie' (ID {target_id})")
        cursor.execute("DELETE FROM keywords WHERE id = ?", (old_id,))
        print(f"-> Mot-clé 'ethiopia' (ID {old_id}) supprimé avec succès.")

    # S'assurer que le Sujet 'Terrorisme & Sécurité' existe pour la veille multi-moteurs
    cursor.execute("SELECT id FROM keywords WHERE term LIKE '%Terrorisme%' OR term LIKE '%Al-Shabaab%'")
    terro_kw = cursor.fetchone()
    if not terro_kw:
        cursor.execute("""
            INSERT INTO keywords (term, category, color, language, is_active)
            VALUES ('Al-Shabaab / Terrorisme', 'Sécurité & Menaces', '#b91c1c', 'fr', 1)
        """)
        print(f"-> Nouveau Sujet Suivi créé : 'Al-Shabaab / Terrorisme' (ID: {cursor.lastrowid})")

    # Harmoniser les couleurs des sujets suivis
    kw_colors = {
        "Djibouti": "#2563eb",
        "Éthiopie": "#f59e0b",
        "Somalie": "#10b981",
        "Somaliland": "#ec4899",
        "Yémen": "#ef4444",
        "Houthis / Mer Rouge": "#dc2626",
        "Corne de l'Afrique": "#8b5cf6"
    }
    for kw_term, color in kw_colors.items():
        cursor.execute("UPDATE keywords SET color = ? WHERE term = ?", (color, kw_term))

    print("\n=== ÉTAPE 2 : RESTRUCTURATION DES 5 DOSSIERS STRATÉGIQUES ===")
    # 5 Pôles cibles
    target_folders = [
        {"name": "Éthiopie & Tigré", "icon": "flag", "pos": 1},
        {"name": "Somalie & Corne", "icon": "compass", "pos": 2},
        {"name": "Yémen & Mer Rouge", "icon": "shield", "pos": 3},
        {"name": "Terrorisme & Sécurité", "icon": "alert-triangle", "pos": 4},
        {"name": "International & Diplomatie", "icon": "globe", "pos": 5},
    ]

    # Créer ou récupérer les 5 dossiers
    folder_map = {}
    for tf in target_folders:
        cursor.execute("SELECT id FROM folders WHERE name = ?", (tf["name"],))
        row = cursor.fetchone()
        if row:
            f_id = row["id"]
            cursor.execute("UPDATE folders SET icon = ?, position = ? WHERE id = ?", (tf["icon"], tf["pos"], f_id))
        else:
            # Vérifier si un ancien dossier porte un nom proche
            if "Éthiopie" in tf["name"]:
                cursor.execute("SELECT id FROM folders WHERE name = 'Éthiopie'")
            elif "Yémen" in tf["name"]:
                cursor.execute("SELECT id FROM folders WHERE name = 'Yémen & Mer Rouge'")
            elif "Somalie" in tf["name"]:
                cursor.execute("SELECT id FROM folders WHERE name IN ('Somalie & Corne', 'Corne de l''Afrique')")
            elif "Terrorisme" in tf["name"]:
                cursor.execute("SELECT id FROM folders WHERE name = 'Terrorisme & Sécurité'")
            elif "International" in tf["name"]:
                cursor.execute("SELECT id FROM folders WHERE name = 'International & Diplomatie'")
            else:
                row_old = None

            row_old = cursor.fetchone()
            if row_old:
                f_id = row_old["id"]
                cursor.execute("UPDATE folders SET name = ?, icon = ?, position = ? WHERE id = ?", (tf["name"], tf["icon"], tf["pos"], f_id))
            else:
                cursor.execute("INSERT INTO folders (name, icon, position) VALUES (?, ?, ?)", (tf["name"], tf["icon"], tf["pos"]))
                f_id = cursor.lastrowid

        folder_map[tf["name"]] = f_id
        print(f"-> Dossier #{f_id} : '{tf['name']}' (pos {tf['pos']}, icon {tf['icon']})")

    # Récupérer tous les IDs des 5 dossiers cibles
    valid_folder_ids = set(folder_map.values())

    # Supprimer les anciens dossiers vides ou redondants non inclus
    cursor.execute("SELECT id, name FROM folders")
    all_f = cursor.fetchall()
    for f in all_f:
        if f["id"] not in valid_folder_ids:
            cursor.execute("DELETE FROM source_folders WHERE folder_id = ?", (f["id"],))
            cursor.execute("DELETE FROM folders WHERE id = ?", (f["id"],))
            print(f"-> Ancien dossier obsolète #{f['id']} '{f['name']}' supprimé.")

    print("\n=== ÉTAPE 3 : CLASSEMENT RIGOUREUX DES 37 SOURCES DANS LES 5 DOSSIERS ===")
    # Réinitialiser source_folders pour un mapping 100% propre
    cursor.execute("DELETE FROM source_folders")

    cursor.execute("SELECT id, name, feed_url, category FROM sources")
    sources = cursor.fetchall()

    for s in sources:
        s_id = s["id"]
        s_name = s["name"]
        cat = s["category"] or ""

        # Règle d'affectation au dossier
        if any(w in s_name for w in ["Reporter", "Addis", "Capital Ethiopia", "Fortune", "Borkena", "Ethiopia Insight"]) or cat == "Éthiopie":
            target_f = folder_map["Éthiopie & Tigré"]
        elif any(w in s_name for w in ["Saba", "South24", "Sana'a", "Masirah", "Mashhad", "Mareb", "gCaptain"]) or cat == "Yémen" or "Mer Rouge" in s_name:
            target_f = folder_map["Yémen & Mer Rouge"]
        elif any(w in s_name for w in ["Long War", "Soufan", "Militant", "CTC", "CAT", "Terrorisme", "Extremism", "ICCT", "Radicalization"]) or cat == "Terrorisme":
            target_f = folder_map["Terrorisme & Sécurité"]
        elif any(w in s_name for w in ["BBC", "RFI", "France 24", "EastAfrican", "Jazeera", "Arab News"]) or cat == "International":
            target_f = folder_map["International & Diplomatie"]
        else:
            # Tout le pôle Somalie / Somaliland / Djibouti
            target_f = folder_map["Somalie & Corne"]

        cursor.execute("INSERT OR REPLACE INTO source_folders (source_id, folder_id) VALUES (?, ?)", (s_id, target_f))

    print(f"-> 37 sources réassignées avec succès aux 5 dossiers thématiques.")

    print("\n=== ÉTAPE 4 : AUTOMATISATION DES TAGS DE QUALIFICATION (#Prioritaire, #Vérifié, #À analyser) ===")
    cursor.execute("SELECT id, name FROM tags")
    tags = {r["name"]: r["id"] for r in cursor.fetchall()}

    # Créer les tags s'ils manquent
    tag_defs = [
        {"name": "Prioritaire", "color": "#ef4444"},
        {"name": "Vérifié", "color": "#10b981"},
        {"name": "À analyser", "color": "#f59e0b"},
        {"name": "Archive", "color": "#6b7280"},
    ]
    for td in tag_defs:
        if td["name"] not in tags:
            cursor.execute("INSERT INTO tags (name, color) VALUES (?, ?)", (td["name"], td["color"]))
            tags[td["name"]] = cursor.lastrowid

    # Application des règles sur la base existante
    # 1. Prioritaire : frappes, attaques, attentats, missiles, al-shabaab, houthis
    prio_id = tags["Prioritaire"]
    cursor.execute("""
        INSERT OR IGNORE INTO article_tags (article_id, tag_id)
        SELECT id, ? FROM articles
        WHERE title LIKE '%attaque%' OR title LIKE '%missile%' OR title LIKE '%frappe%'
           OR title LIKE '%explosion%' OR title LIKE '%al-shabaab%' OR title LIKE '%houthis%'
           OR title LIKE '%drone%' OR title LIKE '%combats%' OR title LIKE '%ambush%'
           OR title LIKE '%clash%' OR title LIKE '%killed%'
    """, (prio_id,))
    print(f"-> Tag #Prioritaire appliqué sur {cursor.rowcount} dépêches d'alerte.")

    # 2. Vérifié : Think tanks, agences officielles, recherche de pointe
    verif_id = tags["Vérifié"]
    cursor.execute("""
        INSERT OR IGNORE INTO article_tags (article_id, tag_id)
        SELECT a.id, ? FROM articles a
        JOIN sources s ON a.source_id = s.id
        WHERE s.name LIKE '%CTC Sentinel%' OR s.name LIKE '%Soufan%' 
           OR s.name LIKE '%CAT%' OR s.name LIKE '%ICCT%'
           OR s.name LIKE '%SONNA%' OR s.name LIKE '%Saba Net%'
           OR s.name LIKE '%Sana''a Center%'
    """, (verif_id,))
    print(f"-> Tag #Vérifié appliqué sur {cursor.rowcount} dépêches d'autorités.")

    # 3. À analyser : Économie, ports, diplomatie, géopolitique
    anal_id = tags["À analyser"]
    cursor.execute("""
        INSERT OR IGNORE INTO article_tags (article_id, tag_id)
        SELECT id, ? FROM articles
        WHERE title LIKE '%port%' OR title LIKE '%berbera%' OR title LIKE '%accord%'
           OR title LIKE '%diplomatie%' OR title LIKE '%fmi%' OR title LIKE '%trade%'
           OR title LIKE '%sommet%' OR title LIKE '%détroit%' OR title LIKE '%bab-el-mandeb%'
    """, (anal_id,))
    print(f"-> Tag #À analyser appliqué sur {cursor.rowcount} dépêches stratégiques.")

    conn.commit()
    conn.close()
    print("\n✅ Réorganisation et uniformisation terminée avec succès !")

if __name__ == "__main__":
    reorganize()
