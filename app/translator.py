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


# Mots-clés et marqueurs caractéristiques du français
FRENCH_ACCENTS = re.compile(r"[éèêëàâîïôùûçœæÉÈÊËÀÂÎÏÔÙÛÇ]")
FRENCH_ELISIONS = re.compile(r"\b[cjdlsmnqu]['’][a-zA-Z\u00C0-\u017F]")

FRENCH_STOP_WORDS = {
    "le", "la", "les", "un", "une", "des", "du", "de", "d", "en", "dans", "pour",
    "avec", "sur", "par", "est", "sont", "était", "étaient", "été", "sera", "seront",
    "cette", "ces", "ce", "cet", "qui", "que", "quoi", "dont", "où", "mais", "ou",
    "et", "donc", "or", "ni", "car", "au", "aux", "à", "sa", "son", "ses", "leur",
    "leurs", "notre", "nos", "votre", "vos", "lui", "elle", "elles", "ils", "nous",
    "vous", "ont", "fait", "faire", "après", "avant", "entre", "selon", "vers",
    "contre", "sans", "sous", "afin", "ainsi", "alors", "aussi", "autre", "autres",
    "comme", "depuis", "encore", "même", "moins", "plus", "plusieurs", "près", "puis",
    "quand", "quelque", "si", "toujours", "tous", "tout", "toute", "toutes", "très",
    "pays", "ministre", "président", "gouvernement", "armée", "sécurité", "décision",
    "dépêche", "accord", "enquête", "rapport", "africaine", "djiboutienne"
}

ENGLISH_STRONG_STOP = {
    "the", "and", "is", "are", "was", "were", "been", "has", "have", "had",
    "with", "from", "this", "that", "these", "those", "they", "their", "which",
    "about", "would", "could", "should", "said", "says", "statement", "forces", "military",
    "for", "in", "at", "on", "to", "of", "by", "after", "trade", "businesses", "security",
    "president", "minister", "ministers", "attack", "governance", "player", "report", "news"
}

SPANISH_EXCLUSIVE = {
    "el", "los", "las", "del", "por", "para", "con", "sobre", "este", "esta", "estos", "estas",
    "pero", "gobierno", "se", "su", "sus", "sumó", "rechazo", "embajada", "nuevo", "nueva",
    "acuerdo", "seguridad", "relaciones", "exteriores"
}

SOMALI_STOP = {
    "iyo", "ee", "ka", "ku", "oo", "ah", "waxaa", "ayaa", "madaxweyne",
    "dowladda", "gobolka", "dalka", "ciidanka", "socdaalkii", "xasan", "sheekh",
    "caddeeyey", "mowqifka", "dowladdiisa", "xiisadda", "soomaaliya", "dagaal"
}


def detect_source_language(text: str, source_name: str = "", source_url: str = "") -> str:
    """
    Détecte précisément la langue source d'une dépêche géopolitique par scoring déterministe.
    Sanctuarise le français natif tout en identifiant fidèlement l'anglais, l'espagnol, l'arabe et le somali.
    """
    if not text or not text.strip():
        return "fr"
    t = text.strip()

    # 1. Caractères arabes (incontestables)
    if re.search(r"[\u0600-\u06FF\u0750-\u077F\u08A0-\u08FF]", t):
        return "ar"

    # 2. Caractères amhariques / Ge'ez (incontestables)
    if re.search(r"[\u1200-\u137F]", t):
        return "am"

    # 3. Caractères cyrilliques (incontestables)
    if re.search(r"[\u0400-\u04FF]", t):
        return "ru"

    # 4. Caractères chinois (incontestables)
    if re.search(r"[\u4e00-\u9fff]", t):
        return "zh"

    # 5. Vérification du nom de source ou URL si fourni
    combined_meta = f"{source_name} {source_url}".lower()
    if any(m in combined_meta for m in ["lanation.dj", "adi.dj", "rfi.fr", "france24", "lemonde", "lefigaro", "jeuneafrique", "afrik.com", "gabonmediatime", "agence djiboutienne"]):
        return "fr"

    # 6. Turc (caractères spécifiques)
    if re.search(r"[ğışĞİŞ]", t):
        return "tr"

    words = set(re.findall(r"\b[a-zA-Z\u00C0-\u017F]{2,}\b", t.lower()))

    # 7. Somali (très distinctif, aucun accent latin)
    if len(words.intersection(SOMALI_STOP)) >= 2:
        return "so"

    # 8. Scoring pondéré haute précision
    fr_score = len(FRENCH_ACCENTS.findall(t)) * 3 + len(FRENCH_ELISIONS.findall(t)) * 3 + len(words.intersection(FRENCH_STOP_WORDS))
    en_score = len(words.intersection(ENGLISH_STRONG_STOP)) * 2
    es_score = len(words.intersection(SPANISH_EXCLUSIVE)) * 2 + (3 if re.search(r"[ñ¿¡]", t) else 0)

    scores = {"fr": fr_score, "en": en_score, "es": es_score}
    best = max(scores, key=scores.get)
    if scores[best] == 0:
        return "fr"
    return best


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
    Traduit le titre et le contenu d'un article étranger en français.
    Si l'article est déjà en français, sanctuarise le texte d'origine sans aucune modification.
    """
    with get_db_connection() as conn:
        row = conn.execute("""
            SELECT a.id, a.title, a.summary, a.content_clean, a.title_fr, a.content_fr, a.translation_status,
                   s.name as source_name, s.feed_url
            FROM articles a
            LEFT JOIN sources s ON a.source_id = s.id
            WHERE a.id = ?
        """, (article_id,)).fetchone()

        if not row:
            return {"error": "Article introuvable", "id": article_id}

        title_orig = row["title"] or ""
        content_orig = row["content_clean"] or row["summary"] or ""
        src_name = row["source_name"] or ""
        feed_url = row["feed_url"] or ""

        # Si l'article a déjà été identifié comme français natif, ne rien modifier
        if not force and row["translation_status"] == "french_native":
            return {
                "id": article_id,
                "title_fr": title_orig,
                "content_fr": content_orig,
                "status": "french_native"
            }

        # Détection haute précision de la langue source
        sample = f"{title_orig} {content_orig[:300]}"
        src_lang = detect_source_language(sample, src_name, feed_url)

        # SI DÉJÀ EN FRANÇAIS : SANCTUARISATION IMMÉDIATE (AUCUNE TRADUCTION !)
        if src_lang == "fr":
            with get_db_connection() as conn_w:
                conn_w.execute("""
                    UPDATE articles
                    SET title_fr = ?, content_fr = ?, translation_status = 'french_native'
                    WHERE id = ?
                """, (title_orig, content_orig, article_id))
                conn_w.commit()
            return {
                "id": article_id,
                "title_fr": title_orig,
                "content_fr": content_orig,
                "status": "french_native"
            }

        # Déjà traduit et mis en cache pour une langue étrangère
        if not force and row["title_fr"] and row["translation_status"] == "completed":
            return {
                "id": article_id,
                "title_fr": row["title_fr"],
                "content_fr": row["content_fr"] or "",
                "status": row["translation_status"]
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
    Sanctuarise immédiatement en français natif les articles déjà francophones sans appel réseau.
    """
    with get_db_connection() as conn:
        rows = conn.execute("""
            SELECT a.id, a.title, a.summary, a.content_clean, a.published_at, s.name as source_name, s.feed_url
            FROM articles a
            LEFT JOIN sources s ON a.source_id = s.id
            WHERE (a.translation_status IS NULL OR a.translation_status IN ('none', 'pending', 'failed'))
              AND (a.title_fr IS NULL OR a.title_fr = '')
            ORDER BY a.published_at DESC
            LIMIT ?
        """, (limit,)).fetchall()

    if not rows:
        return 0

    count = 0
    for r in rows:
        try:
            art_id = r["id"]
            sample = f"{r['title'] or ''} {(r['content_clean'] or r['summary'] or '')[:300]}"
            src_lang = detect_source_language(sample, r["source_name"] or "", r["feed_url"] or "")
            if src_lang == "fr":
                with get_db_connection() as conn_w:
                    conn_w.execute("""
                        UPDATE articles
                        SET title_fr = ?, content_fr = ?, translation_status = 'french_native'
                        WHERE id = ?
                    """, (r["title"], r["content_clean"] or r["summary"] or "", art_id))
                    conn_w.commit()
                continue

            res = translate_article_to_french(art_id)
            if res.get("status") in ("completed", "french_native"):
                count += 1
        except Exception as e:
            logger.debug(f"Erreur auto-traduction article #{r['id']}: {e}")

    if count > 0:
        logger.info(f"Auto-traduction en arrière-plan : {count} article(s) étranger(s) traduits avec succès.")
    return count
