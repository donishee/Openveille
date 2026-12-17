"""
Module de traduction multilingue fiable vers le français (OpenVeille V6).
Correctifs V6 majeurs :
- Détection de langue par ratio de script (> 15 % non-latin : évite qu'un seul mot arabe ou 'Erdoğan' détourne un article FR)
- Vérification de segment d'URL (/fr/ vs /en/ vs /ar/) : ne force plus France 24 EN/AR ou RFI EN en français natif
- Google GTX en POST form-encoded (élimine les erreurs HTTP 414 sur l'arabe et l'amharique)
- Séparateurs de phrase amharique (።) et arabe (؟) pris en charge
- Contrat explicite `(texte_traduit, ok: bool)` : ne marque JAMAIS `completed` si la traduction a échoué !
- Compteur `translation_attempts` (max 3 essais) pour éviter la famine de la file
- Réévaluation automatique des entités NER et règles SDAT après traduction d'un article étranger
"""

import logging
import re
import threading
import time
import urllib.parse
from typing import Any, Dict, List, Optional, Tuple

import httpx

from app.core.config import get_settings
from app.database import get_db_connection

logger = logging.getLogger("openveille.translator")

_TRANSLATION_SEMAPHORE = threading.BoundedSemaphore(3)
MAX_TRANSLATION_ATTEMPTS = 3

# Circuit-breaker fournisseur legacy (pause temporaire en cas d'échecs répétés / HTTP 429-403)
_CB_LOCK = threading.Lock()
_LEGACY_CONSECUTIVE_FAILURES = 0
_LEGACY_COOLDOWN_UNTIL = 0.0
_LEGACY_CB_THRESHOLD = 5
_LEGACY_CB_COOLDOWN_SEC = 180.0

_NLLB_LANG_MAP = {
    "ar": "arb_Arab",
    "am": "amh_Ethi",
    "so": "som_Latn",
    "en": "eng_Latn",
    "es": "spa_Latn",
    "tr": "tur_Latn",
    "ru": "rus_Cyrl",
    "zh": "zho_Hans",
    "fr": "fra_Latn",
}


def reset_translation_circuit_breaker() -> None:
    """Réinitialise le circuit-breaker des fournisseurs de traduction (utile en tests ou après reprise)."""
    global _LEGACY_CONSECUTIVE_FAILURES, _LEGACY_COOLDOWN_UNTIL
    with _CB_LOCK:
        _LEGACY_CONSECUTIVE_FAILURES = 0
        _LEGACY_COOLDOWN_UNTIL = 0.0

# Scripts non-latins
_ARABIC_RE = re.compile(r"[\u0600-\u06FF\u0750-\u077F\u08A0-\u08FF]")
_AMHARIC_RE = re.compile(r"[\u1200-\u137F]")
_CYRILLIC_RE = re.compile(r"[\u0400-\u04FF]")
_CJK_RE = re.compile(r"[\u4E00-\u9FFF]")
_TURKISH_CHARS_RE = re.compile(r"[ğışĞİŞ]")

# Marqueurs français corrigés (inclut ÂÎÏÔÙÛŒÆ et elisions insensibles à la casse avec qu')
FRENCH_ACCENTS = re.compile(r"[éèêëàâîïôùûçœæÉÈÊËÀÂÎÏÔÙÛÇŒÆ]")
FRENCH_ELISIONS = re.compile(r"\b(?:[cjdlsmn]|qu)['’][a-zA-Z\u00C0-\u017F]", re.IGNORECASE)

FRENCH_STOP_WORDS = {
    "le", "la", "les", "un", "une", "des", "du", "de", "en", "dans", "pour",
    "avec", "sur", "par", "est", "sont", "était", "étaient", "été", "sera", "seront",
    "cette", "ces", "ce", "cet", "qui", "que", "quoi", "dont", "où", "mais", "ou",
    "et", "donc", "or", "ni", "car", "au", "aux", "à", "sa", "son", "ses", "leur",
    "leurs", "notre", "nos", "votre", "vos", "lui", "elle", "elles", "ils", "nous",
    "vous", "ont", "fait", "faire", "après", "avant", "entre", "selon", "vers",
    "contre", "sans", "sous", "afin", "ainsi", "alors", "aussi", "autre", "autres",
    "comme", "depuis", "encore", "même", "moins", "plus", "plusieurs", "près", "puis",
    "quand", "quelque", "si", "toujours", "tous", "tout", "toute", "toutes", "très",
    "pays", "ministre", "président", "gouvernement", "armée", "sécurité", "décision",
    "dépêche", "accord", "enquête", "rapport", "africaine", "djiboutienne",
}

ENGLISH_STRONG_STOP = {
    "the", "and", "is", "are", "was", "were", "been", "has", "have", "had",
    "with", "from", "this", "that", "these", "those", "they", "their", "which",
    "about", "would", "could", "should", "said", "says", "statement", "forces", "military",
    "for", "in", "at", "on", "to", "of", "by", "after", "trade", "businesses", "security",
    "president", "minister", "ministers", "attack", "governance", "report", "news",
    "new", "over", "into", "amid", "against", "between", "under", "talks", "kills", "killed",
}

SPANISH_EXCLUSIVE = {
    "el", "los", "las", "del", "por", "para", "con", "sobre", "este", "esta", "estos", "estas",
    "pero", "gobierno", "se", "su", "sus", "sumó", "rechazo", "embajada", "nuevo", "nueva",
    "acuerdo", "seguridad", "relaciones", "exteriores",
}

SOMALI_STOP = {
    "iyo", "ee", "ka", "ku", "oo", "ah", "waxaa", "ayaa", "madaxweyne", "madaxweynaha",
    "dowladda", "gobolka", "dalka", "ciidanka", "ciidamada", "socdaalkii", "xasan", "sheekh",
    "caddeeyey", "mowqifka", "dowladdiisa", "xiisadda", "soomaaliya", "dagaal", "kuwaas",
}

_FRENCH_ONLY_DOMAINS = (
    "lanation.dj",
    "lemonde.fr",
    "lefigaro.fr",
    "jeuneafrique.com",
    "afrik.com",
    "gabonmediatime",
    "saba.ye/fr",
)


def detect_source_language(text: str, source_name: str = "", source_url: str = "") -> str:
    """
    Détecte la langue source d'un article géopolitique avec garde-fous :
    - Ratio de script non-latin >= 15 % (évite qu'une citation arabe isole un article français)
    - Vérification fine des segments d'URL (/fr/ vs /en/ vs /ar/) pour médias multilingues (RFI, France 24, ADI)
    - Scoring pondéré FR / EN / ES / SO / TR
    """
    if not text or not text.strip():
        return "fr"

    t = text.strip()
    # Retirer un éventuel suffixe éditeur agrégateur (`Titre - NomSource`) qui peut être dans un autre script (ex: arabe sur titre FR)
    if " - " in t:
        head, tail = t.rsplit(" - ", 1)
        if len(head) >= 24 and len(tail) <= 45:
            t = head.strip()

    letters_only = [c for c in t if c.isalpha()]
    total_alpha = max(len(letters_only), 1)

    # 1. Scripts non-latins par proportion (>= 22 % des lettres, ou >= 14 lettres représentant >= 15 %)
    ar_cnt = len(_ARABIC_RE.findall(t))
    if (ar_cnt / total_alpha) >= 0.22 or (ar_cnt >= 14 and (ar_cnt / total_alpha) >= 0.15):
        return "ar"

    am_cnt = len(_AMHARIC_RE.findall(t))
    if (am_cnt / total_alpha) >= 0.22 or (am_cnt >= 10 and (am_cnt / total_alpha) >= 0.15):
        return "am"

    ru_cnt = len(_CYRILLIC_RE.findall(t))
    if (ru_cnt / total_alpha) >= 0.22 or (ru_cnt >= 14 and (ru_cnt / total_alpha) >= 0.15):
        return "ru"

    zh_cnt = len(_CJK_RE.findall(t))
    if (zh_cnt / total_alpha) >= 0.22 or (zh_cnt >= 8 and (zh_cnt / total_alpha) >= 0.15):
        return "zh"

    # 2. Indices d'URL explicites pour médias multilingues
    url_l = (source_url or "").lower()
    src_l = (source_name or "").lower()
    if any(seg in url_l for seg in ("/en/", "/en-", "hl=en", ".en.")):
        # Ne pas forcer FR même si source = rfi.fr ou france24.com !
        pass
    elif any(seg in url_l for seg in ("/fr/", "/fr-", "hl=fr")) and any(m in url_l for m in ("rfi.fr", "france24", "adi.dj", "africanews")):
        return "fr"
    elif any(dom in url_l for dom in _FRENCH_ONLY_DOMAINS) or "nation djibouti" in src_l:
        return "fr"

    # 3. Turc par densité (>= 2 caractères spécifiques turcs, évite un seul 'Erdoğan')
    tr_cnt = len(_TURKISH_CHARS_RE.findall(t))
    if tr_cnt >= 3 or (tr_cnt >= 2 and total_alpha < 80):
        return "tr"

    words = set(re.findall(r"\b[a-zA-Z\u00C0-\u017F]{2,}\b", t.lower()))

    # 4. Somali (très distinctif ; exclut 'somalia' anglais)
    if len(words.intersection(SOMALI_STOP)) >= 2:
        return "so"

    # 5. Scoring pondéré FR / EN / ES
    fr_score = (
        len(FRENCH_ACCENTS.findall(t)) * 3
        + len(FRENCH_ELISIONS.findall(t)) * 3
        + len(words.intersection(FRENCH_STOP_WORDS)) * 2
    )
    en_score = len(words.intersection(ENGLISH_STRONG_STOP)) * 2
    es_score = len(words.intersection(SPANISH_EXCLUSIVE)) * 2 + (4 if re.search(r"[ñ¿¡]", t) else 0)

    scores = {"fr": fr_score, "en": en_score, "es": es_score}
    best = max(scores, key=scores.get)
    if scores[best] == 0:
        return "en" if any(seg in url_l for seg in ("/en/", "hl=en")) else "fr"
    return best


def _translate_chunk_local_nllb(clean: str, src_lang: str, base_url: str) -> Tuple[str, bool]:
    """Appelle un micro-service souverain local NLLB-200 CTranslate2 (Phase 2 T2.1)."""
    if not base_url:
        return clean, False
    src_flores = _NLLB_LANG_MAP.get(src_lang, "eng_Latn")
    try:
        endpoint = f"{base_url.rstrip('/')}/translate"
        with httpx.Client(timeout=25.0) as client:
            resp = client.post(
                endpoint,
                json={"texts": [clean], "src_lang": src_flores, "tgt_lang": "fra_Latn"},
            )
        if resp.status_code == 200:
            data = resp.json()
            translations = data.get("translations") or []
            if translations and isinstance(translations[0], str):
                res = translations[0].strip()
                if res and res.casefold() != clean.casefold():
                    return res, True
    except Exception as exc:
        logger.debug(f"Fournisseur local_nllb indisponible ({src_lang}->fr): {exc}")
    return clean, False


def _translate_chunk_ollama(clean: str, src_lang: str, base_url: str, model: str) -> Tuple[str, bool]:
    """Traduit localement via Ollama CPU lorsque TRANSLATION_PROVIDER=ollama."""
    if not base_url or not model:
        return clean, False
    try:
        endpoint = f"{base_url.rstrip('/')}/api/chat"
        prompt = (
            f"Traduis fidèlement ce texte journalistique de la langue '{src_lang}' vers le français. "
            "Retourne uniquement la traduction française sans commentaire ni préambule.\n\n"
            f"{clean[:2200]}"
        )
        with httpx.Client(timeout=45.0) as client:
            resp = client.post(
                endpoint,
                json={
                    "model": model,
                    "stream": False,
                    "messages": [{"role": "user", "content": prompt}],
                },
            )
        if resp.status_code == 200:
            res = (resp.json().get("message", {}).get("content") or "").strip()
            if res and res.casefold() != clean.casefold():
                return res, True
    except Exception as exc:
        logger.debug(f"Fournisseur ollama traduction échoué ({src_lang}->fr): {exc}")
    return clean, False


def _translate_single_chunk(text: str, src_lang: str) -> Tuple[str, bool]:
    """
    Traduit un bloc de texte vers le français selon la politique souveraine configurée :
    - `local_nllb` : micro-service CPU souverain local (Phase 2 T2.1)
    - `ollama` : LLM local souverain
    - `disabled` : aucun appel réseau sortant
    - `unofficial_legacy` (ou repli si `ALLOW_UNOFFICIAL_TRANSLATE_FALLBACK=true`) :
      Google GTX POST + deep-translator (MyMemory coupé par défaut via `DISABLE_MYMEMORY=true`).
    Retourne `(texte_traduit, succes_bool)` afin de ne jamais cacher un échec comme réussi.
    """
    global _LEGACY_CONSECUTIVE_FAILURES, _LEGACY_COOLDOWN_UNTIL

    clean = (text or "").strip()
    if not clean:
        return "", True
    if src_lang == "fr":
        return clean, True

    settings = get_settings()
    provider = settings.translation_provider

    if provider == "disabled":
        return clean, False

    if provider == "local_nllb":
        tr, ok = _translate_chunk_local_nllb(clean, src_lang, settings.nllb_base_url)
        if ok:
            return tr, True
        if not settings.allow_unofficial_translate_fallback:
            return clean, False

    if provider == "ollama":
        tr, ok = _translate_chunk_ollama(clean, src_lang, settings.ollama_base_url, settings.ollama_model)
        if ok:
            return tr, True
        if not settings.allow_unofficial_translate_fallback:
            return clean, False

    if provider != "unofficial_legacy" and not settings.allow_unofficial_translate_fallback:
        return clean, False

    # Circuit-breaker legacy : évite le martelage en cas de 429/403 prolongé
    now_mono = time.monotonic()
    with _CB_LOCK:
        if now_mono < _LEGACY_COOLDOWN_UNTIL:
            return clean, False

    rate_limited = False

    # Tier 1 : Google Translate GTX en POST (évite HTTP 414 sur arabe/amharique UTF-8)
    try:
        from curl_cffi import requests as cffi_requests

        url = f"https://translate.googleapis.com/translate_a/single?client=gtx&sl={src_lang}&tl=fr&dt=t"
        resp = cffi_requests.post(
            url,
            data={"q": clean[:2500]},
            impersonate="chrome131",
            timeout=8,
        )
        if resp.status_code == 200:
            data = resp.json()
            parts = [p[0] for p in data[0] if p and p[0]]
            res = "".join(parts).strip()
            if res and res.casefold() != clean.casefold():
                with _CB_LOCK:
                    _LEGACY_CONSECUTIVE_FAILURES = 0
                return res, True
        elif resp.status_code in (403, 429):
            rate_limited = True
    except Exception as exc:
        logger.debug(f"Tier 1 GTX POST échoué ({src_lang}->fr): {exc}")

    # Tier 2 : deep-translator GoogleTranslator
    try:
        from deep_translator import GoogleTranslator

        res = GoogleTranslator(source=src_lang, target="fr").translate(clean[:2500])
        if res and res.strip() and res.strip().casefold() != clean.casefold():
            with _CB_LOCK:
                _LEGACY_CONSECUTIVE_FAILURES = 0
            return res.strip(), True
    except Exception as exc:
        logger.debug(f"Tier 2 deep-translator échoué ({src_lang}->fr): {exc}")

    # Tier 3 : MyMemory DÉSACTIVÉ PAR DÉFAUT (DISABLE_MYMEMORY=true) pour éviter toute fuite publique
    if not settings.disable_mymemory and len(clean) <= 450:
        try:
            encoded = urllib.parse.quote(clean)
            url = f"https://api.mymemory.translated.net/get?q={encoded}&langpair={src_lang}|fr"
            with httpx.Client(timeout=6.0, verify=True) as client:
                resp = client.get(url, headers={"User-Agent": "OpenVeille/6.0"})
            if resp.status_code == 200:
                res = resp.json().get("responseData", {}).get("translatedText", "").strip()
                res_upper = res.upper()
                invalid_markers = (
                    "MYMEMORY WARNING",
                    "PLEASE SELECT TWO",
                    "QUERY LENGTH LIMIT",
                    "INVALID TARGET",
                    "IS AN INVALID",
                )
                if res and res.casefold() != clean.casefold() and not any(m in res_upper for m in invalid_markers):
                    with _CB_LOCK:
                        _LEGACY_CONSECUTIVE_FAILURES = 0
                    return res, True
        except Exception as exc:
            logger.debug(f"Tier 3 MyMemory échoué ({src_lang}->fr): {exc}")

    with _CB_LOCK:
        _LEGACY_CONSECUTIVE_FAILURES += 2 if rate_limited else 1
        if _LEGACY_CONSECUTIVE_FAILURES >= _LEGACY_CB_THRESHOLD:
            _LEGACY_COOLDOWN_UNTIL = time.monotonic() + _LEGACY_CB_COOLDOWN_SEC
            logger.warning(
                f"Circuit-breaker traduction legacy ouvert pour {int(_LEGACY_CB_COOLDOWN_SEC)}s "
                f"après {_LEGACY_CONSECUTIVE_FAILURES} échecs consécutifs."
            )

    return clean, False


def translate_text_with_status(text: Optional[str], src_lang: Optional[str] = None) -> Tuple[str, bool]:
    """Traduit un texte complet en français par blocs de <= 1800 caractères et renvoie `(texte, ok)`."""
    if not text or not text.strip():
        return "", True
    clean_text = text.strip()
    detected = src_lang or detect_source_language(clean_text)
    if detected == "fr":
        return clean_text, True

    # Limite plus courte pour arabe/amharique afin de rester fluide
    max_chunk = 1400 if detected in ("ar", "am", "zh", "ru") else 2000

    if len(clean_text) <= max_chunk:
        return _translate_single_chunk(clean_text, detected)

    paragraphs = [p.strip() for p in clean_text.split("\n") if p.strip()]
    chunks: List[str] = []
    current = ""

    for p in paragraphs:
        if len(p) > max_chunk:
            # Inclut ponctuation latine + arabe (۔ ، ؟) + amharique (።)
            sentences = re.split(r"([.?!۔،؟።]+)", p)
            sub = ""
            for s in sentences:
                if len(sub) + len(s) < max_chunk:
                    sub += s
                else:
                    if sub.strip():
                        chunks.append(sub.strip())
                    sub = s
            if sub.strip():
                chunks.append(sub.strip())
        elif len(current) + len(p) + 2 < max_chunk:
            current = f"{current}\n\n{p}" if current else p
        else:
            if current:
                chunks.append(current)
            current = p
    if current:
        chunks.append(current)

    translated_parts: List[str] = []
    ok_count = 0
    for c in chunks:
        tr, ok = _translate_single_chunk(c, detected)
        translated_parts.append(tr)
        if ok:
            ok_count += 1

    # Succès si au moins la moitié des blocs ont été traduits
    overall_ok = ok_count > 0 and ok_count >= (len(chunks) / 2)
    return "\n\n".join(translated_parts), overall_ok


def translate_text_to_french(text: Optional[str], src_lang: Optional[str] = None) -> str:
    """Wrapper rétrocompatible renvoyant uniquement la chaîne traduite."""
    translated, _ = translate_text_with_status(text, src_lang=src_lang)
    return translated


def _post_translation_enrich(article_id: int, title_orig: str, title_fr: str, content_orig: str, content_fr: str, source_name: str) -> None:
    """
    Réévalue les entités NER et les règles SDAT sur la version française traduite
    afin que les dépêches étrangères (EN/AR/SO/AM) déclenchent bien les alertes prioritaires !
    """
    try:
        from app.entity_engine import detect_article_entities
        from app.services.geo_engine import detect_article_geolocations

        entities_json = detect_article_entities(title_orig, content_orig, title_fr=title_fr, content_fr=content_fr)
        geo_json = detect_article_geolocations(title_orig, content_orig, title_fr=title_fr, content_fr=content_fr)
        with get_db_connection() as conn:
            conn.execute(
                "UPDATE articles SET detected_entities_json = ?, geo_mentions_json = ? WHERE id = ?",
                (entities_json, geo_json, article_id),
            )
            # Réévaluation des règles SDAT sur le texte français
            try:
                from app.collector import apply_rules_to_article

                apply_rules_to_article(
                    conn,
                    article_id=article_id,
                    title=title_fr or title_orig,
                    summary=(content_fr or "")[:400],
                    content_clean=content_fr or content_orig,
                    source_name=source_name,
                )
            except Exception as exc_rule:
                logger.debug(f"Réévaluation règles post-traduction ignorée #{article_id}: {exc_rule}")
            conn.commit()
    except Exception as exc:
        logger.debug(f"Enrichissement post-traduction ignoré #{article_id}: {exc}")


def translate_article_to_french(article_id: int, force: bool = False) -> Dict[str, Any]:
    """
    Traduit le titre et le contenu d'un article étranger en français avec sémaphore anti-429.
    Ne met en cache `completed` que si la traduction a réellement réussi.
    """
    with get_db_connection() as conn:
        row = conn.execute(
            """
            SELECT a.id, a.title, a.url, a.summary, a.content_clean, a.title_fr, a.content_fr,
                   a.translation_status, COALESCE(a.translation_attempts, 0) AS translation_attempts,
                   COALESCE(s.name, a.source_name) AS source_name, COALESCE(s.feed_url, a.url) AS source_url
            FROM articles a
            LEFT JOIN sources s ON a.source_id = s.id
            WHERE a.id = ?
            """,
            (article_id,),
        ).fetchone()

    if not row:
        return {"error": "Article introuvable", "id": article_id}

    title_orig = row["title"] or ""
    content_orig = row["content_clean"] or row["summary"] or ""
    src_name = row["source_name"] or ""
    source_url = row["url"] or row["source_url"] or ""

    if not force and row["translation_status"] == "french_native":
        return {"id": article_id, "title_fr": title_orig, "content_fr": content_orig, "status": "french_native"}

    sample = f"{title_orig} {content_orig[:350]}"
    src_lang = detect_source_language(sample, src_name, source_url)

    if src_lang == "fr":
        with get_db_connection() as conn:
            conn.execute(
                """
                UPDATE articles
                SET title_fr = ?, content_fr = ?, translation_status = 'french_native'
                WHERE id = ?
                """,
                (title_orig, content_orig, article_id),
            )
            conn.commit()
        return {"id": article_id, "title_fr": title_orig, "content_fr": content_orig, "status": "french_native"}

    if not force and row["title_fr"] and row["translation_status"] == "completed":
        return {
            "id": article_id,
            "title_fr": row["title_fr"],
            "content_fr": row["content_fr"] or "",
            "status": "completed",
        }

    attempts = int(row["translation_attempts"] or 0) + 1
    with _TRANSLATION_SEMAPHORE:
        title_fr, title_ok = translate_text_with_status(title_orig, src_lang=src_lang)
        content_fr, content_ok = (
            translate_text_with_status(content_orig, src_lang=src_lang) if content_orig.strip() else ("", True)
        )

    success = bool(title_ok and (content_ok or not content_orig.strip()))

    with get_db_connection() as conn:
        if success:
            conn.execute(
                """
                UPDATE articles
                SET title_fr = ?, content_fr = ?, translation_status = 'completed', translation_attempts = ?
                WHERE id = ?
                """,
                (title_fr, content_fr, attempts, article_id),
            )
        else:
            conn.execute(
                """
                UPDATE articles
                SET translation_status = 'failed', translation_attempts = ?
                WHERE id = ?
                """,
                (attempts, article_id),
            )
        conn.commit()

    if success:
        _post_translation_enrich(article_id, title_orig, title_fr, content_orig, content_fr, src_name)
        logger.info(f"Article #{article_id} traduit ({src_lang}->fr) : {title_fr[:45]}...")
        return {"id": article_id, "title_fr": title_fr, "content_fr": content_fr, "status": "completed"}

    return {"id": article_id, "title_fr": title_orig, "content_fr": content_orig, "status": "failed"}


def auto_translate_pending_batch(limit: int = 20) -> int:
    """
    Traduit un lot d'articles étrangers en attente en respectant MAX_TRANSLATION_ATTEMPTS
    (empêche la famine de file sur des articles en échec répété).
    """
    with get_db_connection() as conn:
        rows = conn.execute(
            """
            SELECT a.id, a.title, a.url, a.summary, a.content_clean, a.published_at,
                   COALESCE(s.name, a.source_name) AS source_name
            FROM articles a
            LEFT JOIN sources s ON a.source_id = s.id
            WHERE (a.translation_status IS NULL OR a.translation_status IN ('none', 'pending', 'failed'))
              AND COALESCE(a.translation_attempts, 0) < ?
              AND (a.title_fr IS NULL OR a.title_fr = '')
            ORDER BY a.is_bookmarked DESC, a.published_at DESC
            LIMIT ?
            """,
            (MAX_TRANSLATION_ATTEMPTS, limit),
        ).fetchall()

    if not rows:
        return 0

    count = 0
    for r in rows:
        try:
            art_id = r["id"]
            sample = f"{r['title'] or ''} {(r['content_clean'] or r['summary'] or '')[:350]}"
            src_lang = detect_source_language(sample, r["source_name"] or "", r["url"] or "")
            if src_lang == "fr":
                with get_db_connection() as conn_w:
                    conn_w.execute(
                        """
                        UPDATE articles
                        SET title_fr = ?, content_fr = ?, translation_status = 'french_native'
                        WHERE id = ?
                        """,
                        (r["title"], r["content_clean"] or r["summary"] or "", art_id),
                    )
                    conn_w.commit()
                continue

            res = translate_article_to_french(art_id)
            if res.get("status") in ("completed", "french_native"):
                count += 1
            time.sleep(0.35)  # Courtoisie anti-429
        except Exception as exc:
            logger.debug(f"Erreur auto-traduction article #{r['id']}: {exc}")

    if count > 0:
        logger.info(f"Auto-traduction en arrière-plan : {count} article(s) étranger(s) traduit(s).")
    return count


def get_translation_stats_sync() -> Dict[str, Any]:
    """Retourne les métriques de traduction et l'état du fournisseur actif pour `/api/stats`."""
    settings = get_settings()
    with get_db_connection() as conn:
        rows = conn.execute(
            """
            SELECT COALESCE(translation_status, 'none') AS st, COUNT(*) AS cnt
            FROM articles
            GROUP BY st
            """
        ).fetchall()
    counts = {r["st"]: int(r["cnt"]) for r in rows}
    completed = counts.get("completed", 0)
    failed = counts.get("failed", 0)
    french_native = counts.get("french_native", 0)
    pending = counts.get("none", 0) + counts.get("pending", 0)
    attempted = completed + failed
    success_rate = round((completed / attempted) * 100.0, 1) if attempted > 0 else 100.0
    with _CB_LOCK:
        cb_open = time.monotonic() < _LEGACY_COOLDOWN_UNTIL
    return {
        "provider": settings.translation_provider,
        "disable_mymemory": settings.disable_mymemory,
        "allow_unofficial_fallback": settings.allow_unofficial_translate_fallback,
        "circuit_breaker_open": cb_open,
        "completed": completed,
        "failed": failed,
        "french_native": french_native,
        "pending": pending,
        "success_rate_pct": success_rate,
    }


def reset_failed_translations_sync() -> int:
    """Remet en file d'attente tous les articles dont la traduction a échoué (reprise après changement moteur)."""
    reset_translation_circuit_breaker()
    with get_db_connection() as conn:
        cur = conn.execute(
            """
            UPDATE articles
            SET translation_status = 'none', translation_attempts = 0
            WHERE translation_status = 'failed'
            """
        )
        conn.commit()
        return cur.rowcount
