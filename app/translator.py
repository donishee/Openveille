"""
Module de traduction multilingue déterministe en français à la volée (Axe 4).
Prend en charge l'arabe, le somali, l'amharique, le turc, l'anglais et l'espagnol avec résilience multi-niveaux :
1. API MyMemory Libre (Langpair ciblé avec détection de langue source ultra-rapide)
2. Google GTX via curl_cffi (Empreinte TLS Chrome 120, rapide et sans blocage)
3. deep-translator GoogleTranslator en secours
"""

import json
import logging
import re
import urllib.parse
from typing import Optional, Dict, Any, List

from app.database import get_db_connection

logger = logging.getLogger("openveille.translator")

# Détection de caractères non-latins (arabe, amharique, etc.)
NON_LATIN_PATTERN = re.compile(r"[\u0600-\u06FF\u0750-\u077F\u08A0-\u08FF\u1200-\u137F]")


def detect_source_language(text: str) -> str:
    """
    Détecte précisément la langue source d'une dépêche géopolitique
    (ar, so, am, ru, tr, ro, es, en, fr).
    """
    if not text or not text.strip():
        return "fr"
    t = text.strip()

    # 1. Caractères arabes (très fréquents sur Yémen / Moyen-Orient)
    if re.search(r"[\u0600-\u06FF\u0750-\u077F\u08A0-\u08FF]", t):
        return "ar"
    # 2. Caractères amhariques / éthiopiens (Ge'ez)
    if re.search(r"[\u1200-\u137F]", t):
        return "am"
    # 3. Caractères cyrilliques
    if re.search(r"[\u0400-\u04FF]", t):
        return "ru"

    words = set(re.findall(r"\b[a-zA-Z\u00C0-\u017F]{2,}\b", t.lower()))

    # 4. Somali (termes très caractéristiques)
    so_stop = {
        "iyo", "ee", "ka", "ku", "oo", "ah", "la", "waxaa", "ayaa", "madaxweyne",
        "dowladda", "gobolka", "dalka", "ciidanka", "socdaalkii", "xasan", "sheekh",
        "caddeeyey", "mowqifka", "dowladdiisa", "xiisadda"
    }
    if len(words.intersection(so_stop)) >= 2:
        return "so"

    # 5. Turc
    tr_stop = {
        "ve", "ile", "bir", "bu", "da", "de", "için", "olan", "olarak", "son",
        "saatte", "öldü", "yaralandı", "hükümeti", "ordusu", "bakanı", "maaşik"
    }
    if len(words.intersection(tr_stop)) >= 2:
        return "tr"

    # 6. Roumain
    ro_stop = {"și", "în", "de", "cu", "la", "din", "pe", "au", "fost", "morți", "răniți", "atac"}
    if len(words.intersection(ro_stop)) >= 2:
        return "ro"

    # 7. Espagnol
    es_stop = {"el", "la", "los", "las", "un", "una", "en", "de", "con", "por", "para", "rechazo", "sumó", "embajada"}
    if len(words.intersection(es_stop)) >= 2:
        return "es"

    # 8. Détection français natif
    fr_stop = {
        "le", "la", "les", "des", "un", "une", "du", "dans", "pour", "avec", "sur",
        "par", "est", "sont", "cette", "ces", "qui", "que", "nous", "vous", "ils",
        "elles", "au", "aux", "dépêche", "actualité", "guerre", "ministre", "président",
        "sécurité", "armée", "diplomatie"
    }
    fr_matches = len(words.intersection(fr_stop))
    en_stop = {"the", "and", "in", "of", "to", "with", "is", "for", "on", "at", "from", "by", "after", "say", "said"}
    if fr_matches >= 2 and not any(w in words for w in en_stop):
        return "fr"

    if fr_matches >= 3:
        return "fr"

    # 9. Dépêche internationale anglophone par défaut
    return "en"


def _translate_single_chunk(text: str) -> Optional[str]:
    """
    Traduit un morceau de texte (max ~450 caractères pour MyMemory, ou jusqu'à 3000 pour tiers de secours) en français.
    """
    if not text or not text.strip():
        return ""

    clean = text.strip()
    src_lang = detect_source_language(clean)
    if src_lang == "fr":
        return clean

    # 1. Tier 1 : API MyMemory avec paire linguistique explicite (haute fidélité, max 450 chars)
    if len(clean) <= 450:
        try:
            import requests
            encoded = urllib.parse.quote(clean)
            url = f"https://api.mymemory.translated.net/get?q={encoded}&langpair={src_lang}|fr"
            resp = requests.get(url, timeout=6, headers={"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)"})
            if resp.status_code == 200:
                data = resp.json()
                res = data.get("responseData", {}).get("translatedText", "").strip()
                invalid_markers = ["MYMEMORY WARNING", "PLEASE SELECT TWO", "QUERY LENGTH LIMIT", "INVALID TARGET", "IS AN INVALID"]
                if res and res != clean and not any(m in res for m in invalid_markers):
                    return res
        except Exception as e:
            logger.debug(f"Tier 1 (MyMemory {src_lang}->fr) indisponible : {e}")

    # 2. Tier 2 : Google Translate GTX via curl_cffi (impersonate chrome120)
    try:
        from curl_cffi import requests as cffi_requests
        encoded = urllib.parse.quote(clean[:3000])
        url = f"https://translate.googleapis.com/translate_a/single?client=gtx&sl={src_lang}&tl=fr&dt=t&q={encoded}"
        resp = cffi_requests.get(url, impersonate="chrome120", timeout=5)
        if resp.status_code == 200:
            try:
                data = resp.json()
                parts = [p[0] for p in data[0] if p and p[0]]
                res = "".join(parts).strip()
                if res and res != clean:
                    return res
            except Exception:
                pass
    except Exception as e:
        logger.debug(f"Tier 2 (GTX curl_cffi) indisponible : {e}")

    # 3. Tier 3 : deep-translator GoogleTranslator
    try:
        from deep_translator import GoogleTranslator
        res = GoogleTranslator(source=src_lang, target="fr").translate(clean[:3000])
        if res and res.strip() and res.strip() != clean:
            return res.strip()
    except Exception as e:
        logger.debug(f"Tier 3 (deep-translator) indisponible : {e}")

    return clean


def translate_text_to_french(text: Optional[str]) -> str:
    """
    Traduit un texte quelconque en français.
    Découpe intelligemment par paragraphes et phrases pour respecter les plafonds d'API (400 car. max).
    """
    if not text or not text.strip():
        return ""
    clean_text = text.strip()

    # Si le texte est déjà nativement en français, renvoyer immédiatement
    if detect_source_language(clean_text) == "fr":
        return clean_text

    # Si le texte est court (titre ou phrase courte), traduction directe
    if len(clean_text) <= 400:
        translated = _translate_single_chunk(clean_text)
        return translated if translated else clean_text

    # Découpage intelligent par lignes / paragraphes
    paragraphs = clean_text.split("\n")
    chunks = []
    current_chunk = ""

    for p in paragraphs:
        p_clean = p.strip()
        if not p_clean:
            if current_chunk:
                chunks.append(current_chunk)
                current_chunk = ""
            continue

        if len(p_clean) > 400:
            import re
            sentences = re.split(r'([.?!۔،]+)', p_clean)
            sub_chunk = ""
            for s in sentences:
                if len(sub_chunk) + len(s) < 380:
                    sub_chunk += s
                else:
                    if sub_chunk.strip():
                        chunks.append(sub_chunk.strip())
                    sub_chunk = s
            if sub_chunk.strip():
                chunks.append(sub_chunk.strip())
        elif len(current_chunk) + len(p_clean) + 1 < 380:
            current_chunk = (current_chunk + " " + p_clean) if current_chunk else p_clean
        else:
            if current_chunk:
                chunks.append(current_chunk)
            current_chunk = p_clean

    if current_chunk:
        chunks.append(current_chunk)

    translated_chunks = []
    for c in chunks:
        if c.strip():
            tr = _translate_single_chunk(c.strip())
            translated_chunks.append(tr if tr else c)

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

        # Déjà traduit et mis en cache
        if not force and row["title_fr"] and row["translation_status"] in ("completed", "french_native"):
            return {
                "id": article_id,
                "title_fr": row["title_fr"],
                "content_fr": row["content_fr"] or "",
                "status": row["translation_status"]
            }

    # Détection si la dépêche est nativement en français
    src_lang = detect_source_language(title_orig)
    if src_lang == "fr":
        with get_db_connection() as conn:
            conn.execute("""
                UPDATE articles
                SET title_fr = ?, content_fr = ?, translation_status = 'french_native'
                WHERE id = ?
            """, (title_orig, content_orig, article_id))
            conn.commit()
        return {
            "id": article_id,
            "title_fr": title_orig,
            "content_fr": content_orig,
            "status": "french_native"
        }

    # Traduction fidèle du titre
    title_fr = translate_text_to_french(title_orig)
    # Traduction fidèle du résumé / contenu
    content_fr = translate_text_to_french(content_orig)

    success = bool(title_fr and (title_fr != title_orig or not NON_LATIN_PATTERN.search(title_orig)))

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
            "status": "completed"
        }
    else:
        return {
            "id": article_id,
            "title_fr": title_orig,
            "content_fr": content_orig,
            "status": "failed"
        }


def auto_translate_pending_batch(limit: int = 25) -> int:
    """
    Traduit automatiquement un lot d'articles étrangers en attente de traduction.
    Appelé en tâche de fond pour garantir que le flux soit toujours pré-traduit en français.
    """
    with get_db_connection() as conn:
        rows = conn.execute("""
            SELECT id, title, published_at
            FROM articles
            WHERE (translation_status IS NULL OR translation_status IN ('none', 'pending', 'failed'))
              AND (title_fr IS NULL OR title_fr = '')
            ORDER BY published_at DESC
            LIMIT ?
        """, (limit,)).fetchall()

    if not rows:
        return 0

    count = 0
    for r in rows:
        try:
            art_id = r["id"]
            res = translate_article_to_french(art_id)
            if res.get("status") in ("completed", "french_native"):
                count += 1
        except Exception as e:
            logger.debug(f"Erreur auto-traduction article #{r['id']}: {e}")

    if count > 0:
        logger.info(f"Auto-traduction en arrière-plan : {count}/{len(rows)} article(s) traités avec succès.")
    return count
