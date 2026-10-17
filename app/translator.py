"""
Module de traduction multilingue déterministe en français à la volée (Axe 4).
Prend en charge l'arabe, le somali, l'amharique et l'anglais avec résilience multi-niveaux :
1. Google GTX via curl_cffi (Empreinte TLS Chrome 120, rapide et sans blocage)
2. API MyMemory Libre (Langpair autodetect -> fr)
3. deep-translator GoogleTranslator en secours
"""

import json
import logging
import re
import urllib.parse
from typing import Optional, Dict, Any

from app.database import get_db_connection

logger = logging.getLogger("openveille.translator")

# Détection de caractères non-latins (arabe, amharique, etc.)
NON_LATIN_PATTERN = re.compile(r"[\u0600-\u06FF\u0750-\u077F\u08A0-\u08FF\u1200-\u137F]")


def _translate_single_chunk(text: str) -> Optional[str]:
    """
    Traduit un morceau de texte (max ~3500 caractères) en français avec bascule multi-moteurs.
    """
    if not text or not text.strip():
        return ""

    clean = text.strip()

    # 1. Tier 1 : Google Translate GTX via curl_cffi (impersonate chrome120)
    try:
        from curl_cffi import requests as cffi_requests
        encoded = urllib.parse.quote(clean)
        url = f"https://translate.googleapis.com/translate_a/single?client=gtx&sl=auto&tl=fr&dt=t&q={encoded}"
        resp = cffi_requests.get(url, impersonate="chrome120", timeout=8)
        if resp.status_code == 200:
            data = resp.json()
            parts = [p[0] for p in data[0] if p and p[0]]
            res = "".join(parts).strip()
            if res and res != clean:
                return res
            elif res and not NON_LATIN_PATTERN.search(clean):
                # Texte potentiellement déjà en français
                return res
    except Exception as e:
        logger.debug(f"Tier 1 (GTX curl_cffi) indisponible : {e}")

    # 2. Tier 2 : API MyMemory Translated (autodetect -> fr)
    try:
        import requests
        encoded = urllib.parse.quote(clean[:1500])  # MyMemory gère jusqu'à 1500 caractères par requête
        url = f"https://api.mymemory.translated.net/get?q={encoded}&langpair=autodetect|fr"
        resp = requests.get(url, timeout=7, headers={"User-Agent": "Mozilla/5.0 (X11; Linux x86_64)"})
        if resp.status_code == 200:
            data = resp.json()
            res = data.get("responseData", {}).get("translatedText", "").strip()
            if res and res != clean and "MYMEMORY WARNING" not in res:
                return res
    except Exception as e:
        logger.debug(f"Tier 2 (MyMemory) indisponible : {e}")

    # 3. Tier 3 : deep-translator GoogleTranslator
    try:
        from deep_translator import GoogleTranslator
        res = GoogleTranslator(source="auto", target="fr").translate(clean[:3500])
        if res and res.strip() and res.strip() != clean:
            return res.strip()
    except Exception as e:
        logger.debug(f"Tier 3 (deep-translator) indisponible : {e}")

    return None


def translate_text_to_french(text: Optional[str]) -> str:
    """
    Traduit un texte quelconque en français.
    Gère le découpage par paragraphes pour respecter les plafonds de requêtes.
    """
    if not text or not text.strip():
        return ""
    clean_text = text.strip()

    # Si le texte est court (titre ou résumé court), traduction directe
    if len(clean_text) <= 1500:
        translated = _translate_single_chunk(clean_text)
        return translated if translated else clean_text

    # Découpage par blocs de paragraphes pour les articles longs
    paragraphs = clean_text.split("\n\n")
    translated_chunks = []
    current_chunk = ""

    for p in paragraphs:
        if len(current_chunk) + len(p) + 2 < 1400:
            current_chunk = (current_chunk + "\n\n" + p) if current_chunk else p
        else:
            if current_chunk:
                tr = _translate_single_chunk(current_chunk)
                translated_chunks.append(tr if tr else current_chunk)
            current_chunk = p

    if current_chunk:
        tr = _translate_single_chunk(current_chunk)
        translated_chunks.append(tr if tr else current_chunk)

    return "\n\n".join(translated_chunks)


def translate_article_to_french(article_id: int, force: bool = False) -> Dict[str, Any]:
    """
    Traduit le titre et le contenu d'un article en français,
    met à jour SQLite (ce qui déclenche automatiquement la mise à jour FTS5)
    et renvoie le dictionnaire avec title_fr et content_fr.
    """
    with get_db_connection() as conn:
        row = conn.execute("""
            SELECT id, title, summary, content_clean, title_fr, content_fr, translation_status
            FROM articles
            WHERE id = ?
        """, (article_id,)).fetchone()

        if not row:
            return {"error": "Article introuvable", "id": article_id}

        title_orig = row["title"] or ""
        content_orig = row["content_clean"] or row["summary"] or ""

        # Vérifier si déjà traduit correctement (titre_fr différent du titre si étranger)
        if not force and row["title_fr"] and row["translation_status"] == "completed":
            is_poisoned = False
            # Si le titre d'origine contient de l'arabe ou caractères non-latins et que title_fr est identique
            if NON_LATIN_PATTERN.search(title_orig) and row["title_fr"] == title_orig:
                is_poisoned = True
            
            if not is_poisoned:
                return {
                    "id": article_id,
                    "title_fr": row["title_fr"],
                    "content_fr": row["content_fr"] or "",
                    "status": "already_translated"
                }

    # Traduction du titre
    title_fr = translate_text_to_french(title_orig)
    # Traduction du corps
    content_fr = translate_text_to_french(content_orig)

    # Validation : Si la traduction a échoué et retourné l'original alors que c'est une langue non-latine
    success = True
    if NON_LATIN_PATTERN.search(title_orig) and title_fr == title_orig:
        success = False
        logger.warning(f"Échec de traduction pour l'article #{article_id} (titre resté identique en caractères non-latins).")

    with get_db_connection() as conn:
        if success:
            conn.execute("""
                UPDATE articles
                SET title_fr = ?, content_fr = ?, translation_status = 'completed'
                WHERE id = ?
            """, (title_fr, content_fr, article_id))
        else:
            conn.execute("""
                UPDATE articles
                SET translation_status = 'failed'
                WHERE id = ?
            """, (article_id,))
        conn.commit()

    if success:
        logger.info(f"Article #{article_id} traduit avec succès en français (Titre: {title_fr[:40]}...).")
        return {
            "id": article_id,
            "title_fr": title_fr,
            "content_fr": content_fr,
            "status": "translated"
        }
    else:
        return {
            "id": article_id,
            "title_fr": title_orig,
            "content_fr": content_orig,
            "status": "failed"
        }
