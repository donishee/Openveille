import json
import sqlite3
import urllib.parse

SOURCES_DATA = [
  {
    "name": "The Reporter Ethiopia (English)",
    "category": "Éthiopie",
    "site_url": "https://www.thereporterethiopia.com/",
    "rss_url": "https://www.thereporterethiopia.com/feed/",
    "language": "en",
    "active": True
  },
  {
    "name": "The Reporter Ethiopia (Amharic)",
    "category": "Éthiopie",
    "site_url": "https://ethiopianreporter.com/",
    "rss_url": "https://ethiopianreporter.com/feed/",
    "language": "am",
    "active": True
  },
  {
    "name": "Addis Standard",
    "category": "Éthiopie",
    "site_url": "https://addisstandard.com/",
    "rss_url": "https://addisstandard.com/feed/",
    "language": "en",
    "active": True
  },
  {
    "name": "Capital Ethiopia",
    "category": "Éthiopie",
    "site_url": "https://www.capitalethiopia.com/",
    "rss_url": "https://www.capitalethiopia.com/feed/",
    "language": "en",
    "active": True
  },
  {
    "name": "Addis Fortune",
    "category": "Éthiopie",
    "site_url": "https://addisfortune.news/",
    "rss_url": "https://addisfortune.news/feed/",
    "language": "en",
    "active": True
  },
  {
    "name": "Borkena",
    "category": "Éthiopie",
    "site_url": "https://borkena.com/",
    "rss_url": "https://borkena.com/feed/",
    "language": "en",
    "active": True
  },
  {
    "name": "Ethiopia Insight",
    "category": "Éthiopie",
    "site_url": "https://www.ethiopia-insight.com/",
    "rss_url": "https://www.ethiopia-insight.com/feed/",
    "language": "en",
    "active": True
  },
  {
    "name": "Saba Net Sanaa (FR)",
    "category": "Yémen",
    "site_url": "https://www.saba.ye/fr/",
    "rss_url": "https://www.saba.ye/fr/rss.xml",
    "language": "fr",
    "active": True
  },
  {
    "name": "Saba Net Sanaa (EN)",
    "category": "Yémen",
    "site_url": "https://www.saba.ye/en/",
    "rss_url": "https://www.saba.ye/en/rss.xml",
    "language": "en",
    "active": True
  },
  {
    "name": "South24 Center for News and Studies",
    "category": "Yémen",
    "site_url": "https://south24.net/",
    "rss_url": "https://south24.net/news/rss.php",
    "language": "en",
    "active": True
  },
  {
    "name": "Sana'a Center for Strategic Studies",
    "category": "Yémen",
    "site_url": "https://sanaacenter.org/",
    "rss_url": "https://sanaacenter.org/feed",
    "language": "en",
    "active": True
  },
  {
    "name": "Al-Masirah News",
    "category": "Yémen",
    "site_url": "https://www.almasirah.net/",
    "rss_url": "https://www.almasirah.net/rss/",
    "language": "ar",
    "active": True
  },
  {
    "name": "Al-Mashhad Al-Yemeni",
    "category": "Yémen",
    "site_url": "https://almashhad-alyemeni.com/",
    "rss_url": "https://almashhad-alyemeni.com/feed",
    "language": "ar",
    "active": True
  },
  {
    "name": "Mareb Press",
    "category": "Yémen",
    "site_url": "https://marebpress.net/",
    "rss_url": "https://marebpress.net/rss.php",
    "language": "ar",
    "active": True
  },
  {
    "name": "SONNA (English)",
    "category": "Somalie",
    "site_url": "https://sonna.so/en/",
    "rss_url": "https://sonna.so/en/feed/",
    "language": "en",
    "active": True
  },
  {
    "name": "SONNA (Somali)",
    "category": "Somalie",
    "site_url": "https://sonna.so/so/",
    "rss_url": "https://sonna.so/so/feed/",
    "language": "so",
    "active": True
  },
  {
    "name": "Garowe Online (English)",
    "category": "Somalie",
    "site_url": "https://garoweonline.com/en/",
    "rss_url": "https://garoweonline.com/en/rss/feeds",
    "language": "en",
    "active": True
  },
  {
    "name": "Garowe Online (Somali)",
    "category": "Somalie",
    "site_url": "https://garoweonline.com/so/",
    "rss_url": "https://garoweonline.com/so/rss/feeds",
    "language": "so",
    "active": True
  },
  {
    "name": "Horseed Media",
    "category": "Somalie",
    "site_url": "https://horseedmedia.net/",
    "rss_url": "https://horseedmedia.net/feed/",
    "language": "so",
    "active": True
  },
  {
    "name": "Dawan Africa",
    "category": "Somalie",
    "site_url": "https://dawan.africa/",
    "rss_url": "https://dawan.africa/feed/",
    "language": "fr",
    "active": True
  },
  {
    "name": "The Eastleigh Voice",
    "category": "Somalie",
    "site_url": "https://eastleighvoice.ke/",
    "rss_url": "https://eastleighvoice.ke/feed/",
    "language": "en",
    "active": True
  },
  {
    "name": "Radio Dalsan",
    "category": "Somalie",
    "site_url": "https://www.radiodalsan.com/",
    "rss_url": "https://www.radiodalsan.com/feed/",
    "language": "so",
    "active": True
  },
  {
    "name": "The Somali Digest",
    "category": "Somalie",
    "site_url": "https://thesomalidigest.com/",
    "rss_url": "https://thesomalidigest.com/feed/",
    "language": "en",
    "active": True
  },
  {
    "name": "Somaliland Chronicle",
    "category": "Somalie",
    "site_url": "https://somalilandchronicle.com/",
    "rss_url": "https://somalilandchronicle.com/feed/",
    "language": "en",
    "active": True
  },
  {
    "name": "FDD's Long War Journal",
    "category": "Terrorisme",
    "site_url": "https://www.longwarjournal.org/",
    "rss_url": "https://www.longwarjournal.org/feed",
    "language": "en",
    "active": True
  },
  {
    "name": "The Soufan Center (IntelBrief)",
    "category": "Terrorisme",
    "site_url": "https://thesoufancenter.org/",
    "rss_url": "https://thesoufancenter.org/feed/",
    "language": "en",
    "active": True
  },
  {
    "name": "Militant Wire",
    "category": "Terrorisme",
    "site_url": "https://www.militantwire.com/",
    "rss_url": "https://www.militantwire.com/feed",
    "language": "en",
    "active": True
  },
  {
    "name": "CTC Sentinel (West Point)",
    "category": "Terrorisme",
    "site_url": "https://ctc.westpoint.edu/",
    "rss_url": "https://ctc.westpoint.edu/feed/",
    "language": "en",
    "active": True
  },
  {
    "name": "Centre d'Analyse du Terrorisme (CAT)",
    "category": "Terrorisme",
    "site_url": "https://cat-int.org/",
    "rss_url": "https://cat-int.org/feed/",
    "language": "fr",
    "active": True
  },
  {
    "name": "Counter Extremism Project (CEP)",
    "category": "Terrorisme",
    "site_url": "https://www.counterextremism.com/",
    "rss_url": "https://www.counterextremism.com/rss.xml",
    "language": "en",
    "active": True
  },
  {
    "name": "International Centre for Counter-Terrorism (ICCT)",
    "category": "Terrorisme",
    "site_url": "https://icct.nl/",
    "rss_url": "https://icct.nl/feed/",
    "language": "en",
    "active": True
  },
  {
    "name": "European Eye on Radicalization",
    "category": "Terrorisme",
    "site_url": "https://eeradicalization.com/",
    "rss_url": "https://eeradicalization.com/feed/",
    "language": "en",
    "active": True
  }
]

CATEGORY_COLORS = {
    "Éthiopie": "#f59e0b",
    "Yémen": "#ef4444",
    "Somalie": "#10b981",
    "Terrorisme": "#dc2626"
}

CATEGORY_FOLDERS = {
    "Éthiopie": ("Éthiopie", "flag", 5),
    "Yémen": ("Yémen & Mer Rouge", "shield", 6),
    "Somalie": ("Somalie & Corne", "compass", 7),
    "Terrorisme": ("Terrorisme & Sécurité", "alert-triangle", 8)
}

def main():
    import os
    from pathlib import Path
    db_path = os.environ.get("DATABASE_PATH") or str(Path(__file__).resolve().parent.parent / "data" / "veille.db")
    conn = sqlite3.connect(db_path, timeout=30.0)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA busy_timeout = 30000;")
    cursor = conn.cursor()

    # 1. Assurer l'existence des dossiers de classement
    folder_ids = {}
    for cat, (f_name, icon, pos) in CATEGORY_FOLDERS.items():
        cursor.execute("SELECT id FROM folders WHERE name = ?", (f_name,))
        row = cursor.fetchone()
        if row:
            folder_ids[cat] = row["id"]
        else:
            cursor.execute("INSERT INTO folders (name, icon, position) VALUES (?, ?, ?)", (f_name, icon, pos))
            folder_ids[cat] = cursor.lastrowid
            print(f"[DOSSIER CRÉÉ] {f_name} (ID: {folder_ids[cat]})")

    # 2. Insérer ou mettre à jour les sources
    added_count = 0
    updated_count = 0

    for item in SOURCES_DATA:
        name = item["name"].strip()
        feed_url = item["rss_url"].strip()
        site_url = item["site_url"].strip()
        cat = item["category"].strip()
        color = CATEGORY_COLORS.get(cat, "#3b82f6")
        
        # Favicon automatique haute fidélité
        domain = urllib.parse.urlparse(site_url).netloc
        favicon_url = f"https://www.google.com/s2/favicons?domain={domain}&sz=32"

        cursor.execute("SELECT id, name FROM sources WHERE feed_url = ?", (feed_url,))
        existing = cursor.fetchone()

        if existing:
            source_id = existing["id"]
            cursor.execute("""
                UPDATE sources 
                SET name = ?, site_url = ?, favicon_url = ?, category = ?, color = ?, is_active = 1
                WHERE id = ?
            """, (name, site_url, favicon_url, cat, color, source_id))
            updated_count += 1
            print(f"[SOURCE EXISTANTE MISE À JOUR] #{source_id} {name}")
        else:
            cursor.execute("""
                INSERT INTO sources (name, feed_url, site_url, favicon_url, category, color, is_active)
                VALUES (?, ?, ?, ?, ?, ?, 1)
            """, (name, feed_url, site_url, favicon_url, cat, color))
            source_id = cursor.lastrowid
            added_count += 1
            print(f"[NOUVELLE SOURCE AJOUTÉE] #{source_id} {name}")

        # Associer au dossier correspondant
        if cat in folder_ids:
            cursor.execute("INSERT OR IGNORE INTO source_folders (source_id, folder_id) VALUES (?, ?)", (source_id, folder_ids[cat]))

    conn.commit()
    conn.close()
    print(f"\nTerminé ! {added_count} nouvelles sources insérées, {updated_count} sources existantes mises à jour.")

if __name__ == "__main__":
    main()
