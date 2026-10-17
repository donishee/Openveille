"""
Module de traduction multilingue déterministe en français à la volée (Axe 4).
Prend en charge l'arabe, le somali, l'amharique et l'anglais via deep-translator.
"""

import logging
from typing import Optional, Dict, Any
from deep_translator import GoogleTranslator

from app.database import get_db_connection

logger = logging.getLogger("openveille.translator")


def translate_text_to_french(text: Optional[str]) -> str:
    """
    Traduit un texte quelconque en français via GoogleTranslator sans clé API.
    Gère le découpage par paragraphes pour respecter le plafond de 4500 caractères.
    """
    if not text or not text.strip():
        return ""
    clean_text = text.strip()

    # Si le texte est court, traduction directe
    if len(clean_text) <= 4000:
        try:
            return GoogleTranslator(source="auto", target="fr").translate(clean_text) or clean_text
        except Exception as e:
            logger.warning(f"Erreur de traduction courte deep-translator: {e}")
            return clean_text

    # Découpage par blocs de paragraphes pour les articles longs
    paragraphs = clean_text.split("\n\n")
    translated_chunks = []
    current_chunk = ""

    translator = GoogleTranslator(source="auto", target="fr")

    for p in paragraphs:
        if len(current_chunk) + len(p) + 2 < 3800:
            current_chunk = (current_chunk + "\n\n" + p) if current_chunk else p
        else:
            if current_chunk:
                try:
                    res = translator.translate(current_chunk)
                    translated_chunks.append(res or current_chunk)
                except Exception as e:
                    logger.warning(f"Erreur chunk deep-translator: {e}")
                    translated_chunks.append(current_chunk)
            current_chunk = p

    if current_chunk:
        try:
            res = translator.translate(current_chunk)
            translated_chunks.append(res or current_chunk)
        except Exception as e:
            logger.warning(f"Erreur dernier chunk deep-translator: {e}")
            translated_chunks.append(current_chunk)

    return "\n\n".join(translated_chunks)


def translate_article_to_french(article_id: int) -> Dict[str, Any]:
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

        # Si déjà traduit avec succès, renvoyer immédiatement
        if row["title_fr"] and row["content_fr"] and row["translation_status"] == "completed":
            return {
                "id": article_id,
                "title_fr": row["title_fr"],
                "content_fr": row["content_fr"],
                "status": "already_translated"
            }

        title_orig = row["title"] or ""
        content_orig = row["content_clean"] or row["summary"] or ""

    # Traduction du titre
    title_fr = translate_text_to_french(title_orig)
    # Traduction du corps
    content_fr = translate_text_to_french(content_orig)

    with get_db_connection() as conn:
        conn.execute("""
            UPDATE articles
            SET title_fr = ?, content_fr = ?, translation_status = 'completed'
            WHERE id = ?
        """, (title_fr, content_fr, article_id))
        conn.commit()

    logger.info(f"Article #{article_id} traduit avec succès en français (Titre: {title_fr[:40]}...).")

    return {
        "id": article_id,
        "title_fr": title_fr,
        "content_fr": content_fr,
        "status": "translated"
    }
