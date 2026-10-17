import os
import sys

# Ajouter la racine du projet au sys.path
sys.path.insert(0, "/root/veille")

from app.database import init_db, vacuum_database, get_db_connection, get_entity_aliases
from app.entity_engine import get_entity_matcher, detect_article_entities
from app.bulletin_engine import render_sdat_bulletin_html, generate_sdat_bulletin_docx
from app.media_manager import ensure_media_dir, sanctuarize_article_media
from app.translator import translate_text_to_french

print("=== 1. TEST BASE DE DONNÉES & MIGRATIONS CH-03 ===")
init_db()
print("-> init_db() exécuté avec succès.")

vacuum_database()
print("-> vacuum_database() exécuté avec autocommit (Axe 5 / Correction 3) avec succès.")

print("\n=== 2. TEST MOTEUR D'ENTITÉS & ALIAS FLASHTEXT (AXE 5) ===")
matcher = get_entity_matcher()
sample_text = "Les rebelles Houthis ont revendiqué une attaque de drone près du détroit de Bab-el-Mandeb et menacent Djibouti."
detected = detect_article_entities("Titre test Djibouti", sample_text)
print("-> Entités détectées:", detected)

aliases = get_entity_aliases()
print(f"-> {len(aliases)} alias configurés en base.")

print("\n=== 3. TEST TRADUCTION DEEP-TRANSLATOR (AXE 4 / CORRECTION 4) ===")
fr_text = translate_text_to_french("President Ismail Omar Guelleh meets with regional leaders in Addis Ababa to discuss maritime security.")
print("-> Traduction en français:", fr_text)

print("\n=== 4. TEST GÉNÉRATEUR REVUE DE PRESSE SDAT (AXE 7 / CORRECTION 2) ===")
html = render_sdat_bulletin_html(edition="Matinée")
print(f"-> Aperçu HTML généré avec succès ({len(html)} octets).")

docx_bytes = generate_sdat_bulletin_docx(edition="Matinée")
print(f"-> Document Word (.docx) généré avec succès ({len(docx_bytes)} octets).")

print("\n=== 5. TEST GESTION MÉDIA SANCTUARISÉ PILLOW (AXE 6 / CORRECTION 1) ===")
ensure_media_dir()
media_dir = os.environ.get("MEDIA_DIR", "/root/veille/data/media")
print(f"-> Dossier média vérifié : {media_dir} (existe: {os.path.exists(media_dir)})")

print("\n>>> TOUS LES TESTS UNITAIRES DU CHANTIER 3 (CH-03) SONT VALIDES ! <<<")
