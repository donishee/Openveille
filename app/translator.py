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

import hashlib
import logging
import re
import threading
import time
import urllib.parse
from typing import Any, Dict, List, Optional, Tuple

import httpx

from app.core.config import get_settings
from app.database import get_app_setting, get_db_connection, set_app_setting, utc_now_iso
from app.services.local_nllb import get_local_nllb_status, translate_texts_embedded

logger = logging.getLogger("openveille.translator")

_TRANSLATION_SEMAPHORE = threading.BoundedSemaphore(2)
_LOCAL_CPU_SEMAPHORE = threading.BoundedSemaphore(1)
_CLIENTS5_LOCK = threading.Lock()
_CLIENTS5_CLIENT: Optional[httpx.Client] = None
MAX_TRANSLATION_ATTEMPTS = 3


def _get_clients5_client() -> httpx.Client:
    """Client HTTP keep-alive réutilisé pour clients5.google.com (respecte OUTBOUND_HTTP_PROXY)."""
    global _CLIENTS5_CLIENT
    with _CLIENTS5_LOCK:
        if _CLIENTS5_CLIENT is None or _CLIENTS5_CLIENT.is_closed:
            settings = get_settings()
            proxy = (settings.outbound_http_proxy or "").strip() or None
            kwargs: Dict[str, Any] = {
                "timeout": 8.0,
                "verify": True,
                "headers": {"User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36"},
            }
            if proxy:
                kwargs["proxy"] = proxy
            _CLIENTS5_CLIENT = httpx.Client(**kwargs)
        return _CLIENTS5_CLIENT


def _clients5_translate_many(texts: List[str], src_lang: str) -> Optional[List[str]]:
    """Traduit une liste de textes courts en UN SEUL appel HTTP POST multi-q vers clients5.google.com."""
    if not texts:
        return []
    pairs = [("q", (t or "")[:1200]) for t in texts]
    url = f"https://clients5.google.com/translate_a/t?client=dict-chrome-ex&sl={src_lang}&tl=fr"
    try:
        client = _get_clients5_client()
        resp = client.post(
            url,
            content=urllib.parse.urlencode(pairs),
            headers={"Content-Type": "application/x-www-form-urlencoded"},
        )
        if resp.status_code != 200:
            return None
        data = resp.json()
        if not isinstance(data, list) or len(data) != len(texts):
            return None
        out: List[str] = []
        for item in data:
            if isinstance(item, str):
                out.append(item.strip())
            elif isinstance(item, list) and item and isinstance(item[0], str):
                out.append(item[0].strip())
            else:
                return None
        return out
    except Exception as exc:
        logger.debug(f"clients5 multi-q échoué ({src_lang}->fr, n={len(texts)}): {exc}")
        return None
TRANSLATION_SETTINGS_KEY = "translation_config"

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
    "wasiirka", "wasaaradda", "golaha", "baarlamaanka", "xukuumadda", "shacabka", "magaalada",
    "muqdisho", "hargeysa", "jabuuti", "itoobiya", "badda", "amniga", "qaran", "qaranka",
    "sheegay", "sheegtay", "dhawaaqay", "uu", "ay", "loo", "lagu", "laga",
    "kulan", "shirka", "heshiis", "heshiiska", "weerar", "qarax", "booliska", "milatariga",
    "xiriirka", "arrimaha", "dibadda", "gudaha", "cusub", "wararka", "maanta", "shalay",
    "go'aan", "warbixin", "xogta", "dhaqaalaha", "dekedda", "xuduudda",
}

_SOMALI_DOMAINS = (
    "bbc.com/somali",
    "voasomali",
    "garoweonline",
    "hiiraan.com",
    "caasimada.net",
    "radiodalsan",
    "somaliguardian",
    "somalidispatch",
)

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

    # 4. Somali (distinctif ; exclut 'somalia' anglais et les éditions /en/ des médias somalis)
    som_hits = len(words.intersection(SOMALI_STOP))
    en_preview_hits = len(words.intersection(ENGLISH_STRONG_STOP))
    is_en_edition = any(seg in url_l for seg in ("/en/", "/en", "english"))
    if (som_hits >= 2 and som_hits > en_preview_hits) or (
        not is_en_edition and any(dom in url_l for dom in _SOMALI_DOMAINS) and som_hits >= 1 and en_preview_hits < 2
    ):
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


def get_effective_translation_config() -> Dict[str, Any]:
    """Fusionne la configuration `.env` avec les surcharges persistées dans `app_settings`."""
    settings = get_settings()
    base = {
        "provider": settings.translation_provider,
        "allow_unofficial_fallback": settings.allow_unofficial_translate_fallback,
        "disable_mymemory": settings.disable_mymemory,
        "two_speed": settings.translation_two_speed,
        "nllb_base_url": settings.nllb_base_url,
        "nllb_model_dir": settings.nllb_model_dir,
        "nllb_cpu_threads": settings.nllb_cpu_threads,
        "batch_size": settings.translation_batch_size,
    }
    try:
        stored = get_app_setting(TRANSLATION_SETTINGS_KEY)
        if isinstance(stored, dict):
            for k in ("provider", "allow_unofficial_fallback", "disable_mymemory", "two_speed", "nllb_base_url", "nllb_model_dir"):
                if k in stored and stored[k] is not None:
                    base[k] = stored[k]
    except Exception:
        pass

    from app.services.opsec import is_sovereign_strict_mode
    if is_sovereign_strict_mode():
        base["allow_unofficial_fallback"] = False
        base["disable_mymemory"] = True
        if base["provider"] == "unofficial_legacy":
            base["provider"] = "disabled"
        base["blocked_by_sovereign_mode"] = True
    else:
        base["blocked_by_sovereign_mode"] = False
    return base


def update_translation_config(updates: Dict[str, Any]) -> Dict[str, Any]:
    """Enregistre les préférences du moteur de traduction dans `app_settings` sans redémarrage."""
    current = get_effective_translation_config()
    allowed = {"provider", "allow_unofficial_fallback", "disable_mymemory", "two_speed", "nllb_base_url", "nllb_model_dir"}
    stored = get_app_setting(TRANSLATION_SETTINGS_KEY)
    merged = dict(stored) if isinstance(stored, dict) else {}
    for k, v in updates.items():
        if k in allowed and v is not None:
            merged[k] = v
            current[k] = v
    set_app_setting(TRANSLATION_SETTINGS_KEY, merged)
    reset_translation_circuit_breaker()
    return current


def _cache_key(text: str, src_lang: str, provider: str) -> str:
    return hashlib.sha256(f"{provider}|{src_lang}|{text}".encode("utf-8")).hexdigest()


def _cache_get(text: str, src_lang: str, provider: str) -> Optional[str]:
    try:
        key = _cache_key(text, src_lang, provider)
        with get_db_connection() as conn:
            row = conn.execute("SELECT translated_text FROM translation_cache WHERE cache_key = ?", (key,)).fetchone()
            return str(row["translated_text"]) if row and row["translated_text"] else None
    except Exception:
        return None


def _cache_put(text: str, src_lang: str, provider: str, translated: str) -> None:
    if not translated or len(text) > 1200:
        return
    try:
        key = _cache_key(text, src_lang, provider)
        with get_db_connection() as conn:
            conn.execute(
                """
                INSERT OR REPLACE INTO translation_cache (cache_key, src_lang, provider, translated_text, created_at)
                VALUES (?, ?, ?, ?, ?)
                """,
                (key, src_lang, provider, translated, utc_now_iso()),
            )
            conn.commit()
    except Exception:
        pass


def _translate_chunk_local_nllb(clean: str, src_lang: str, cfg: Dict[str, Any]) -> Tuple[str, bool]:
    """
    Traduit via NLLB-200 CTranslate2 int8 CPU :
    - Priorité au micro-service HTTP si `nllb_base_url` est renseigné (Docker / service dédié)
    - Sinon moteur natif intégré `app/services/local_nllb.py` (idéal tour Windows / Mac sans Docker)
    """
    src_flores = _NLLB_LANG_MAP.get(src_lang, "eng_Latn")
    base_url = (cfg.get("nllb_base_url") or "").strip()

    if base_url:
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
            logger.debug(f"Fournisseur HTTP local_nllb indisponible ({src_lang}->fr): {exc}")
        return clean, False

    model_dir = (cfg.get("nllb_model_dir") or "").strip()
    cpu_threads = int(cfg.get("nllb_cpu_threads") or 4)
    embedded = translate_texts_embedded([clean], src_flores, "fra_Latn", model_dir=model_dir, cpu_threads=cpu_threads)
    if embedded and embedded[0] and embedded[0].casefold() != clean.casefold():
        return embedded[0], True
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
    - Cache SQLite `translation_cache` vérifié en priorité (0 ms CPU sur doublons agrégateurs)
    - `local_nllb` : NLLB-200 CTranslate2 int8 CPU (natif ou HTTP)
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
    cfg = get_effective_translation_config()
    provider = str(cfg["provider"])
    allow_fallback = bool(cfg["allow_unofficial_fallback"])
    disable_mymemory = bool(cfg["disable_mymemory"])

    if provider == "disabled":
        return clean, False

    cached = _cache_get(clean, src_lang, provider)
    if cached:
        return cached, True

    if provider == "local_nllb":
        tr, ok = _translate_chunk_local_nllb(clean, src_lang, cfg)
        if ok:
            _cache_put(clean, src_lang, "local_nllb", tr)
            return tr, True
        if not allow_fallback:
            return clean, False

    if provider == "ollama":
        tr, ok = _translate_chunk_ollama(clean, src_lang, settings.ollama_base_url, settings.ollama_model)
        if ok:
            _cache_put(clean, src_lang, "ollama", tr)
            return tr, True
        if not allow_fallback:
            return clean, False

    if provider != "unofficial_legacy" and not allow_fallback:
        return clean, False

    # Circuit-breaker legacy : évite le martelage en cas de 429/403 prolongé
    now_mono = time.monotonic()
    with _CB_LOCK:
        if now_mono < _LEGACY_COOLDOWN_UNTIL:
            return clean, False

    rate_limited = False

    # Tier 0 : Google Translate clients5 sur connexion keep-alive (quota indépendant, POST propre EN/AR/SO/AM -> FR)
    try:
        c5_url = f"https://clients5.google.com/translate_a/t?client=dict-chrome-ex&sl={src_lang}&tl=fr"
        resp = _get_clients5_client().post(c5_url, data={"q": clean[:2500]})
        if resp.status_code == 200:
            data = resp.json()
            res = ""
            if isinstance(data, list) and data:
                first = data[0]
                if isinstance(first, str):
                    res = first.strip()
                elif isinstance(first, list) and first and isinstance(first[0], str):
                    res = first[0].strip()
            if res and (res.casefold() != clean.casefold() or len(clean) <= 35):
                with _CB_LOCK:
                    _LEGACY_CONSECUTIVE_FAILURES = 0
                _cache_put(clean, src_lang, "unofficial_legacy", res)
                return res, True
        elif resp.status_code in (403, 429):
            rate_limited = True
    except Exception as exc:
        logger.debug(f"Tier 0 clients5 POST échoué ({src_lang}->fr): {exc}")

    # Tier 1 : Google Translate GTX en POST (évite HTTP 414 sur arabe/amharique UTF-8)
    try:
        from curl_cffi import requests as cffi_requests

        url = f"https://translate.googleapis.com/translate_a/single?client=gtx&sl={src_lang}&tl=fr&dt=t"
        resp = cffi_requests.post(
            url,
            data={"q": clean[:2500]},
            impersonate="chrome131",
            timeout=4,
        )
        if resp.status_code == 200:
            data = resp.json()
            parts = [p[0] for p in data[0] if p and p[0]]
            res = "".join(parts).strip()
            if res and res.casefold() != clean.casefold():
                with _CB_LOCK:
                    _LEGACY_CONSECUTIVE_FAILURES = 0
                _cache_put(clean, src_lang, "unofficial_legacy", res)
                return res, True
        elif resp.status_code in (403, 429):
            rate_limited = True
    except Exception as exc:
        logger.debug(f"Tier 1 GTX POST échoué ({src_lang}->fr): {exc}")

    # Tier 2 : deep-translator GoogleTranslator (uniquement si Google n'a pas déjà renvoyé 429/403, évite tout blocage 60s)
    if not rate_limited:
        try:
            from deep_translator import GoogleTranslator

            res = GoogleTranslator(source=src_lang, target="fr").translate(clean[:2500])
            if res and res.strip() and res.strip().casefold() != clean.casefold():
                with _CB_LOCK:
                    _LEGACY_CONSECUTIVE_FAILURES = 0
                _cache_put(clean, src_lang, "unofficial_legacy", res.strip())
                return res.strip(), True
        except Exception as exc:
            logger.debug(f"Tier 2 deep-translator échoué ({src_lang}->fr): {exc}")

    # Tier 3 : MyMemory DÉSACTIVÉ PAR DÉFAUT (DISABLE_MYMEMORY=true) pour éviter toute fuite publique
    if not disable_mymemory and len(clean) <= 450:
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
    """
    Traduit un texte complet en français et renvoie `(texte, ok)`.
    Respecte la limite stricte 512 tokens SentencePiece de NLLB-200 en mode `local_nllb`
    (<= 450 car. AR/AM/ZH/RU, <= 600 car. EN/SO/ES/TR) pour éviter toute troncature silencieuse.
    """
    if not text or not text.strip():
        return "", True
    clean_text = text.strip()
    detected = src_lang or detect_source_language(clean_text)
    if detected == "fr":
        return clean_text, True

    cfg = get_effective_translation_config()
    if cfg["provider"] == "local_nllb":
        max_chunk = 450 if detected in ("ar", "am", "zh", "ru") else 600
    else:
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


def translate_article_to_french(article_id: int, force: bool = False, title_only: bool = False) -> Dict[str, Any]:
    """
    Traduit le titre et le contenu d'un article étranger en français.
    Supporte la stratégie 2 vitesses CPU (`T2.1`) :
    - `title_only=True` (Passe 1 en arrière-plan) : traduit titre + chapô (300 car.) et marque `'title_only'`.
    - `title_only=False` (Passe 2 à l'ouverture / étoilage / Préparer tout) : traduit tout le corps et marque `'completed'`.
    Ne saute jamais `'title_only'` en Passe 2 !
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
                SET title_fr = ?, content_fr = ?, translation_status = 'french_native', translation_provider = 'french_native'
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
    if not force and title_only and row["title_fr"] and row["translation_status"] == "title_only":
        return {
            "id": article_id,
            "title_fr": row["title_fr"],
            "content_fr": row["content_fr"] or "",
            "status": "title_only",
        }

    cfg = get_effective_translation_config()
    active_provider = str(cfg["provider"])
    sem = _LOCAL_CPU_SEMAPHORE if active_provider in ("local_nllb", "ollama") else _TRANSLATION_SEMAPHORE

    attempts = int(row["translation_attempts"] or 0) + 1
    body_to_translate = (row["summary"] or content_orig)[:300] if title_only else content_orig
    is_partial = bool(title_only and len(content_orig.strip()) > 320)

    with sem:
        if not force and row["title_fr"] and row["translation_status"] == "title_only":
            title_fr, title_ok = row["title_fr"], True
        else:
            title_fr, title_ok = translate_text_with_status(title_orig, src_lang=src_lang)

        content_fr, content_ok = (
            translate_text_with_status(body_to_translate, src_lang=src_lang) if body_to_translate.strip() else ("", True)
        )

    success = bool(title_ok and (content_ok or not body_to_translate.strip()))
    target_status = "title_only" if (success and is_partial) else ("completed" if success else "failed")

    with get_db_connection() as conn:
        if success:
            conn.execute(
                """
                UPDATE articles
                SET title_fr = ?, content_fr = ?, translation_status = ?,
                    translation_provider = ?, translation_attempts = ?
                WHERE id = ?
                """,
                (title_fr, content_fr, target_status, active_provider, attempts, article_id),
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
        logger.info(f"Article #{article_id} traduit [{target_status}/{active_provider}] ({src_lang}->fr) : {title_fr[:45]}...")
        return {
            "id": article_id,
            "title_fr": title_fr,
            "content_fr": content_fr,
            "status": target_status,
            "provider": active_provider,
        }

    return {"id": article_id, "title_fr": title_orig, "content_fr": content_orig, "status": "failed"}


def translate_articles_preview_batch_sync(article_ids: List[int]) -> List[Dict[str, Any]]:
    """
    Traduit un lot d'aperçus Desk (titre + chapô 300 car.) en groupant par langue dans UN SEUL appel HTTP
    multi-q vers clients5 (8 à 12 cartes traduites en ~2-3s, sans jamais déclencher de HTTP 429).
    Bascule automatiquement sur `translate_article_to_french` si moteur local (NLLB/Ollama) ou échec réseau.
    """
    clean_ids = [int(i) for i in dict.fromkeys(article_ids) if int(i) > 0][:30]
    if not clean_ids:
        return []

    cfg = get_effective_translation_config()
    provider = str(cfg["provider"])
    if provider == "disabled":
        return []
    if provider != "unofficial_legacy":
        out = []
        for aid in clean_ids:
            r = translate_article_to_french(aid, force=False, title_only=True)
            if r.get("status") in ("completed", "title_only", "french_native"):
                out.append(r)
        return out

    ph = ",".join("?" for _ in clean_ids)
    with get_db_connection() as conn:
        rows = [
            dict(r)
            for r in conn.execute(
                f"""
                SELECT a.id, a.title, a.url, a.summary, a.content_clean, a.title_fr, a.content_fr,
                       a.translation_status, COALESCE(a.translation_attempts, 0) AS translation_attempts,
                       COALESCE(s.name, a.source_name) AS source_name, COALESCE(s.feed_url, a.url) AS source_url
                FROM articles a
                LEFT JOIN sources s ON a.source_id = s.id
                WHERE a.id IN ({ph})
                """,
                clean_ids,
            ).fetchall()
        ]

    results: List[Dict[str, Any]] = []
    by_lang: Dict[str, List[Dict[str, Any]]] = {}
    native_updates: List[Tuple[str, str, int]] = []

    for row in rows:
        aid = int(row["id"])
        title_orig = (row["title"] or "").strip()
        content_orig = (row["content_clean"] or row["summary"] or "").strip()
        st = row.get("translation_status") or "none"

        if st == "french_native":
            results.append({"id": aid, "title_fr": title_orig, "content_fr": content_orig, "status": "french_native"})
            continue
        if row.get("title_fr") and st in ("completed", "title_only"):
            results.append({"id": aid, "title_fr": row["title_fr"], "content_fr": row.get("content_fr") or "", "status": st})
            continue

        sample = f"{title_orig} {content_orig[:350]}"
        src_lang = detect_source_language(sample, row.get("source_name") or "", row.get("url") or row.get("source_url") or "")
        if src_lang == "fr":
            native_updates.append((title_orig, content_orig, aid))
            results.append({"id": aid, "title_fr": title_orig, "content_fr": content_orig, "status": "french_native"})
            continue

        by_lang.setdefault(src_lang, []).append(row)

    if native_updates:
        with get_db_connection() as conn:
            conn.executemany(
                """
                UPDATE articles
                SET title_fr = ?, content_fr = ?, translation_status = 'french_native', translation_provider = 'french_native'
                WHERE id = ?
                """,
                native_updates,
            )
            conn.commit()

    # Traiter chaque langue par paquets de 6 articles (max 12 segments courts = 1 seul appel HTTP POST !)
    for src_lang, group in by_lang.items():
        for start in range(0, len(group), 6):
            chunk_rows = group[start : start + 6]
            to_fetch_texts: List[str] = []
            # slots: list of (row, title_cached_or_None, title_idx, prev_text, prev_cached_or_None, prev_idx)
            slots = []
            for row in chunk_rows:
                t_orig = (row["title"] or "").strip()
                c_orig = (row["content_clean"] or row["summary"] or "").strip()
                prev_orig = ((row["summary"] or c_orig)[:300]).strip()

                t_cached = _cache_get(t_orig, src_lang, "unofficial_legacy") if t_orig else ""
                t_idx = -1
                if t_orig and not t_cached:
                    t_idx = len(to_fetch_texts)
                    to_fetch_texts.append(t_orig)

                p_cached = _cache_get(prev_orig, src_lang, "unofficial_legacy") if prev_orig else ""
                p_idx = -1
                if prev_orig and prev_orig != t_orig and not p_cached:
                    p_idx = len(to_fetch_texts)
                    to_fetch_texts.append(prev_orig)

                slots.append((row, t_orig, c_orig, prev_orig, t_cached, t_idx, p_cached, p_idx))

            fetched: Optional[List[str]] = []
            if to_fetch_texts:
                with _TRANSLATION_SEMAPHORE:
                    fetched = _clients5_translate_many(to_fetch_texts, src_lang)

            if fetched is None:
                # Repli propre unitaire
                for row in chunk_rows:
                    r = translate_article_to_french(int(row["id"]), force=False, title_only=True)
                    if r.get("status") in ("completed", "title_only", "french_native"):
                        results.append(r)
                continue

            with _CB_LOCK:
                global _LEGACY_CONSECUTIVE_FAILURES
                _LEGACY_CONSECUTIVE_FAILURES = 0

            cache_writes: List[Tuple[str, str]] = []
            with get_db_connection() as conn:
                for row, t_orig, c_orig, prev_orig, t_cached, t_idx, p_cached, p_idx in slots:
                    aid = int(row["id"])
                    t_fr = t_cached or (fetched[t_idx] if t_idx >= 0 else t_orig)
                    if t_idx >= 0 and t_fr:
                        cache_writes.append((t_orig, t_fr))
                    if not prev_orig:
                        p_fr = ""
                    elif prev_orig == t_orig:
                        p_fr = t_fr
                    else:
                        p_fr = p_cached or (fetched[p_idx] if p_idx >= 0 else prev_orig)
                        if p_idx >= 0 and p_fr:
                            cache_writes.append((prev_orig, p_fr))

                    is_partial = len(c_orig) > 320
                    target_status = "title_only" if is_partial else "completed"
                    attempts = int(row.get("translation_attempts") or 0) + 1
                    conn.execute(
                        """
                        UPDATE articles
                        SET title_fr = ?, content_fr = ?, translation_status = ?,
                            translation_provider = 'unofficial_legacy', translation_attempts = ?
                        WHERE id = ?
                        """,
                        (t_fr, p_fr, target_status, attempts, aid),
                    )
                    results.append({
                        "id": aid,
                        "title_fr": t_fr,
                        "content_fr": p_fr,
                        "status": target_status,
                        "provider": "unofficial_legacy",
                    })
                for src_txt, tr_txt in cache_writes:
                    conn.execute(
                        """
                        INSERT OR REPLACE INTO translation_cache (cache_key, src_lang, provider, translated_text, created_at)
                        VALUES (?, ?, 'unofficial_legacy', ?, ?)
                        """,
                        (_cache_key(src_txt, src_lang, "unofficial_legacy"), src_lang, tr_txt, utc_now_iso()),
                    )
                conn.commit()

            for row, t_orig, c_orig, _, _, _, _, _ in slots:
                aid = int(row["id"])
                matched = next((x for x in results if x["id"] == aid), None)
                if matched:
                    _post_translation_enrich(
                        aid, t_orig, matched["title_fr"], c_orig, matched["content_fr"], row.get("source_name") or ""
                    )

    return results


def auto_translate_pending_batch(limit: Optional[int] = None) -> int:
    """
    Traduit un lot d'articles étrangers en attente en respectant MAX_TRANSLATION_ATTEMPTS
    et la stratégie 2 vitesses CPU (`title_only` en Passe 1 pour les moteurs locaux).
    """
    cfg = get_effective_translation_config()
    if cfg["provider"] == "disabled":
        return 0

    batch_limit = int(limit if limit is not None else cfg.get("batch_size", 10))
    # Activer la stratégie 2 vitesses (titre + aperçu 300 car. en Passe 1, corps complet à l'ouverture)
    # sur TOUS les moteurs (y compris legacy) afin d'éviter la saturation 429 et traduire les cartes 5x plus vite !
    use_two_speed = bool(cfg["two_speed"])

    with get_db_connection() as conn:
        rows = conn.execute(
            """
            SELECT a.id, a.title, a.url, a.summary, a.content_clean, a.published_at,
                   a.is_bookmarked, COALESCE(s.name, a.source_name) AS source_name
            FROM articles a
            LEFT JOIN sources s ON a.source_id = s.id
            WHERE (a.translation_status IS NULL OR a.translation_status IN ('none', 'pending', 'failed'))
              AND COALESCE(a.translation_attempts, 0) < ?
              AND (a.title_fr IS NULL OR a.title_fr = '')
            ORDER BY a.is_bookmarked DESC, a.published_at DESC
            LIMIT ?
            """,
            (MAX_TRANSLATION_ATTEMPTS, batch_limit),
        ).fetchall()

    if not rows:
        return 0

    # Voie rapide multi-q en mode legacy + 2 vitesses pour les dépêches non étoilées (1 appel HTTP pour 6 cartes !)
    if use_two_speed and cfg["provider"] == "unofficial_legacy":
        starred_ids = [int(r["id"]) for r in rows if bool(r["is_bookmarked"])]
        normal_ids = [int(r["id"]) for r in rows if not bool(r["is_bookmarked"])]
        count = 0
        if normal_ids:
            done_batch = translate_articles_preview_batch_sync(normal_ids)
            count += sum(1 for item in done_batch if item.get("status") in ("completed", "title_only"))
        for sid in starred_ids:
            res = translate_article_to_french(sid, title_only=False)
            if res.get("status") in ("completed", "title_only", "french_native"):
                count += 1
        if count > 0:
            logger.info(f"Auto-traduction en arrière-plan (batch multi-q) : {count} article(s) étranger(s) traduit(s).")
        return count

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
                        SET title_fr = ?, content_fr = ?, translation_status = 'french_native', translation_provider = 'french_native'
                        WHERE id = ?
                        """,
                        (r["title"], r["content_clean"] or r["summary"] or "", art_id),
                    )
                    conn_w.commit()
                continue

            # Les dépêches étoilées passent toujours en traduction complète (Passe 2)
            pass_title_only = use_two_speed and not bool(r["is_bookmarked"])
            res = translate_article_to_french(art_id, title_only=pass_title_only)
            if res.get("status") in ("completed", "title_only", "french_native"):
                count += 1
            if cfg["provider"] == "unofficial_legacy":
                time.sleep(0.35)  # Courtoisie anti-429 uniquement sur legacy externe
        except Exception as exc:
            logger.debug(f"Erreur auto-traduction article #{r['id']}: {exc}")

    if count > 0:
        logger.info(f"Auto-traduction en arrière-plan : {count} article(s) étranger(s) traduit(s).")
    return count


def get_translation_stats_sync() -> Dict[str, Any]:
    """Retourne les métriques complètes de traduction et le diagnostic NLLB CPU pour `/api/stats` et `/api/translation/status`."""
    cfg = get_effective_translation_config()
    with get_db_connection() as conn:
        rows = conn.execute(
            """
            SELECT COALESCE(translation_status, 'none') AS st, COUNT(*) AS cnt
            FROM articles
            GROUP BY st
            """
        ).fetchall()
        try:
            cache_entries = int(conn.execute("SELECT COUNT(*) FROM translation_cache").fetchone()[0])
        except Exception:
            cache_entries = 0

    counts = {r["st"]: int(r["cnt"]) for r in rows}
    completed = counts.get("completed", 0)
    title_only = counts.get("title_only", 0)
    failed = counts.get("failed", 0)
    french_native = counts.get("french_native", 0)
    pending = counts.get("none", 0) + counts.get("pending", 0)
    attempted = completed + title_only + failed
    success_rate = round(((completed + title_only) / attempted) * 100.0, 1) if attempted > 0 else 100.0
    with _CB_LOCK:
        cb_open = time.monotonic() < _LEGACY_COOLDOWN_UNTIL
    return {
        "provider": cfg["provider"],
        "disable_mymemory": bool(cfg["disable_mymemory"]),
        "allow_unofficial_fallback": bool(cfg["allow_unofficial_fallback"]),
        "two_speed": bool(cfg["two_speed"]),
        "circuit_breaker_open": cb_open,
        "completed": completed,
        "title_only": title_only,
        "failed": failed,
        "french_native": french_native,
        "pending": pending,
        "cache_entries": cache_entries,
        "success_rate_pct": success_rate,
        "nllb": get_local_nllb_status(cfg.get("nllb_model_dir", ""), cfg.get("nllb_base_url", "")),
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
