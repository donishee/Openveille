"""
OpenVeille V9.3 — Forensique d'Attribution (Stylométrie Würzburg Cosine Delta & Chronobiologie 24h×7j).
100 % Local CPU (NumPy), 0 clé API, 0 GPU, multilingue Corne de l'Afrique (Français, Arabe, Somali, Amharique, Anglais).

1. Stylométrie Forensique Calibrée (Würzburg Cosine Delta + Impostors + N-grammes 2..5 log-TF) :
   - Baseline externe embarquée (`app/data/stylometry_baseline.json`) FR/AR/SO/EN : élimine l'effondrement
     mathématique de Burrows' Delta à N=2 (1 seul suspect comparé).
   - Normalisation Unicode NFC + suppression marques Bidi + normalisation arabe (alef/taa/yaa/tashkeel/tatweel)
     + prise en charge de l'apostrophe typographique `’` (FR `l’état`, SO `go’aan`) et segmentation unitaire des emojis.
   - N-grammes de caractères (2..5) pondérés en TF logarithmique `1 + log(tf)` (sans pollution `<URL>`).
   - Richesse lexicale invariante à la longueur (indice de Guiraud `V / sqrt(N)`), adaptation aux scripts
     monocaméraux (Arabe/Amharique) et renormalisation des poids sans double-comptage des emojis.
   - Intervalle de confiance Bootstrap 95 % + test Impostors contre profils neutres de référence.

2. Chronobiologie & Inférence du Vrai Fuseau Horaire (24h × 7j) :
   - Parseur temporel fiable : ISO avec millisecondes `.ffffffZ`/`±HH:MM`, FR `JJ/MM/AAAA`, WhatsApp 2 chiffres
     (`18/12/26, 14:22`), AM/PM, filtrage des dates historiques/futures citées dans le texte.
   - Centrage circulaire du plateau de sommeil minimal (évite le biais vers `00h UTC`) + carte complète 24 fuseaux
     + profil calibré Djibouti / EAT (UTC+3).
   - Score Bot statistique : CV calculé sur les écarts diurnes (`<= 4h`), détection de périodicité modulaire
     sur 60 minutes (pas seulement `:00/:15/:30/:45`) et absence de sommeil.
   - Appariement bijectif (1-à-1) des relais rapides en `O(Na + Nb)` par deux pointeurs + test de significativité
     Monte-Carlo avant d'émettre le verdict sockpuppet.
"""

from __future__ import annotations

import hashlib
import json
import math
import re
import unicodedata
from collections import Counter
from datetime import datetime, timedelta, timezone
from functools import lru_cache
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import numpy as np

from app.database import utc_now_iso

# Marques bidirectionnelles / BOM invisibles à purger avant analyse
_BIDI_RE = re.compile(r"[\u200e\u200f\u202a-\u202e\u2066-\u2069\ufeff]")
_AR_DIACRITICS_RE = re.compile(r"[\u064B-\u065F\u0670\u0640]")

# Segmentation unitaire des emojis : drapeaux régionaux (paires RI) OU emoji unitaire (avec sélecteur optionnel)
_EMOJI_RE = re.compile(
    r"(?:[\U0001F1E6-\U0001F1FF]{2}"
    r"|[\U0001F300-\U0001F64F\U0001F680-\U0001F6FF\U0001F700-\U0001F77F"
    r"\U0001F900-\U0001F9FF\U0001FA70-\U0001FAFF\u2600-\u27BF]\ufe0f?)",
    flags=re.UNICODE,
)
_WORD_RE = re.compile(r"[\w\u0600-\u06FF\u1200-\u137F'’]+", flags=re.UNICODE)
_SENT_SPLIT_RE = re.compile(r"[.!?؟።\n]+")

# Regex temporelles durcies : ISO avec millisecondes optionnelles avant Z / ±HH:MM
_TS_ISO_RE = re.compile(
    r"\b(20\d{2})[-/](\d{1,2})[-/](\d{1,2})[T\s](\d{1,2}):(\d{2})(?::(\d{2}))?(?:[.,]\d{1,6})?(?:(Z)|([+-]\d{2}:?\d{2}))?(?![0-9])"
)
# Formats FR / WhatsApp Android & iOS (année 4 ou 2 chiffres, AM/PM optionnel)
_TS_DMY_RE = re.compile(
    r"\b(\d{1,2})[/.](\d{1,2})[/.]((?:20)?\d{2})(?:[\s,àaT\-]+)(\d{1,2})[:hH](\d{2})(?::(\d{2}))?(?:\s*([AaPp][Mm]))?\b"
)

_TIMEZONE_REGIONS: Dict[int, str] = {
    -12: "UTC-12 (Pacifique Ouest)",
    -11: "UTC-11 (Samoa / Niue)",
    -10: "UTC-10 (Hawaï / Polynésie)",
    -9: "UTC-9 (Alaska)",
    -8: "UTC-8 (Côte Ouest USA / Canada)",
    -7: "UTC-7 (Rocheuses USA / Mexique)",
    -6: "UTC-6 (Centre Amérique du Nord)",
    -5: "UTC-5 (Côte Est USA / Canada / Colombie)",
    -4: "UTC-4 (Atlantique / Caraïbes / Venezuela)",
    -3: "UTC-3 (Brésil / Argentine)",
    -2: "UTC-2 (Atlantique Sud)",
    -1: "UTC-1 (Cap-Vert / Açores)",
    0: "UTC+0 (Royaume-Uni / Afrique de l'Ouest)",
    1: "UTC+1 (France / Europe Ouest / Maghreb)",
    2: "UTC+2 (Égypte / Soudan / Europe Est / Levant)",
    3: "UTC+3 (Djibouti / Corne de l'Afrique / Yémen / Arabie Saoudite / Moscou)",
    4: "UTC+4 (Émirats Arabes Unis / Oman)",
    5: "UTC+5 (Pakistan / Asie Centrale)",
    6: "UTC+6 (Bangladesh / Asie Centrale)",
    7: "UTC+7 (Asie du Sud-Est)",
    8: "UTC+8 (Chine / Singapour / Malaisie)",
    9: "UTC+9 (Japon / Corée)",
    10: "UTC+10 (Australie Est)",
    11: "UTC+11 (Nouvelle-Calédonie / Pacifique)",
    12: "UTC+12 (Nouvelle-Zélande / Fidji)",
    13: "UTC+13 (Tonga / Samoa)",
    14: "UTC+14 (Kiribati)",
}

_BASELINE_PATH = Path(__file__).resolve().parent.parent / "data" / "stylometry_baseline.json"


def normalize_arabic_text(text: str) -> str:
    """Normalise les variantes orthographiques arabes (أ/إ/آ->ا, ة->ه, ى->ي, retrait tashkeel/tatweel)."""
    if not text:
        return ""
    s = _AR_DIACRITICS_RE.sub("", text)
    s = s.replace("أ", "ا").replace("إ", "ا").replace("آ", "ا").replace("ٱ", "ا")
    s = s.replace("ة", "ه").replace("ى", "ي").replace("ؤ", "و").replace("ئ", "ي")
    return s


def normalize_multilingual_text(text: str) -> str:
    """Normalisation Unicode NFC + suppression des caractères de contrôle bidirectionnels invisibles."""
    if not text:
        return ""
    s = unicodedata.normalize("NFC", text)
    s = _BIDI_RE.sub("", s)
    return s


@lru_cache(maxsize=1)
def _load_stylometry_baseline() -> Dict[str, Dict[str, Tuple[float, float]]]:
    """Charge le dictionnaire statique des mots-outils de référence FR/AR/SO/EN."""
    out: Dict[str, Dict[str, Tuple[float, float]]] = {}
    try:
        raw = json.loads(_BASELINE_PATH.read_text(encoding="utf-8"))
        for lang, ldata in (raw.get("languages") or {}).items():
            fw = ldata.get("function_words") or {}
            out[lang] = {
                normalize_arabic_text(k.lower()): (float(v[0]), max(0.002, float(v[1])))
                for k, v in fw.items()
                if isinstance(v, list) and len(v) >= 2
            }
    except Exception:
        out = {}
    return out


def _detect_dominant_language(text: str, word_freq: Counter[str]) -> str:
    """Détecte la langue principale d'un corpus parmi fr / ar / so / en / am pour calibrer la baseline."""
    ar_chars = len(re.findall(r"[\u0600-\u06FF]", text))
    am_chars = len(re.findall(r"[\u1200-\u137F]", text))
    lat_chars = len(re.findall(r"[A-Za-zÀ-ÿ]", text))
    if ar_chars > max(lat_chars, am_chars) and ar_chars >= 10:
        return "ar"
    if am_chars > max(lat_chars, ar_chars) and am_chars >= 10:
        return "am"

    baseline = _load_stylometry_baseline()
    scores: Dict[str, int] = {}
    for lang in ("fr", "so", "en"):
        fw = baseline.get(lang) or {}
        scores[lang] = sum(word_freq.get(w, 0) for w in fw)
    best = max(scores.items(), key=lambda kv: kv[1])[0] if scores else "fr"
    return best if scores.get(best, 0) > 0 else "fr"


def _normalize_text_keep_style(text: str) -> str:
    """Nettoie les URLs et caractères Bidi sans détruire ponctuation, casse ni emojis."""
    cleaned = normalize_multilingual_text(text or "")
    cleaned = re.sub(r"https?://\S+", " ", cleaned)
    cleaned = re.sub(r"\r\n?", "\n", cleaned)
    return cleaned.strip()


def _extract_char_ngrams(text: str) -> Counter[str]:
    """Extrait les n-grammes de caractères 2..5 sur texte normalisé (sans balise `<URL>`)."""
    low = re.sub(r"\s+", " ", text.lower()).strip()
    low = normalize_arabic_text(low)
    counts: Counter[str] = Counter()
    if len(low) < 4:
        return counts
    sample = low[:60000]
    for n in (2, 3, 4, 5):
        for i in range(0, len(sample) - n + 1):
            counts[sample[i : i + n]] += 1
    return counts


def _extract_word_freq(text: str) -> Counter[str]:
    norm = normalize_arabic_text(text[:60000].lower())
    words = [w.strip("'’") for w in _WORD_RE.findall(norm)]
    return Counter(w for w in words if len(w) >= 2)


def _extract_style_profile(text: str) -> Dict[str, Any]:
    raw = _normalize_text_keep_style(text)
    n_chars = max(1, len(raw))
    words = [w.strip("'’") for w in _WORD_RE.findall(raw)]
    words = [w for w in words if w]
    n_words = max(1, len(words))
    sents = [s.strip() for s in _SENT_SPLIT_RE.split(raw) if len(s.strip()) >= 3]
    n_sents = max(1, len(sents))

    emojis = _EMOJI_RE.findall(raw)
    emoji_counts = Counter(emojis)
    upper_chars = sum(1 for c in raw if c.isupper())
    bicameral_chars = sum(1 for c in raw if c.isupper() or c.islower())
    alpha_chars = max(1, sum(1 for c in raw if c.isalpha()))
    is_monocameral = (bicameral_chars / float(alpha_chars)) < 0.25
    digits = sum(1 for c in raw if c.isdigit())

    ellipsis_rate = len(re.findall(r"\.{2,}|…", raw)) / float(n_sents)
    excl_rate = raw.count("!") / float(n_sents)
    multi_excl_rate = len(re.findall(r"!{2,}", raw)) / float(n_sents)
    quest_rate = (raw.count("?") + raw.count("؟")) / float(n_sents)
    punct_total = max(1, raw.count("!") + raw.count("?") + raw.count("؟") + raw.count(";") + raw.count(":"))
    space_before_punct = len(re.findall(r" [!?؟;:]", raw)) / float(punct_total)
    apos_total = raw.count("'") + raw.count("’")
    curly_apos_ratio = raw.count("’") / float(max(1, apos_total))
    avg_word_len = sum(len(w) for w in words) / float(n_words)
    avg_sent_words = n_words / float(n_sents)

    # Indice de Guiraud (V / sqrt(N)), invariant à la longueur contrairement au TTR brut
    unique_words = len({normalize_arabic_text(w.lower()) for w in words})
    guiraud_index = unique_words / math.sqrt(float(n_words))
    lexical_richness_norm = min(1.0, guiraud_index / 12.0)

    # Tics de ponctuation et de script identifiables humainement
    tics: List[str] = []
    if ellipsis_rate >= 0.25:
        tics.append("Usage fréquent des points de suspension (...)")
    if multi_excl_rate >= 0.15:
        tics.append("Points d'exclamation multiples (!!)")
    if space_before_punct >= 0.45 and (raw.count("!") + raw.count("?") + raw.count(":")) >= 2:
        tics.append("Espace typographique avant !/?/: (habitude clavier FR)")
    elif space_before_punct <= 0.1 and (raw.count("!") + raw.count("?") + raw.count(":")) >= 2:
        tics.append("Ponctuation collée sans espace avant !/?/:")
    if not is_monocameral and upper_chars / float(max(1, bicameral_chars)) >= 0.14:
        tics.append("Usage marqué des MAJUSCULES")
    if curly_apos_ratio >= 0.5 and raw.count("’") >= 2:
        tics.append("Apostrophe typographique mobile (’)")
    elif raw.count("'") >= 2:
        tics.append("Apostrophe droite clavier (')")
    if re.search(r"[\u0600-\u06FF]", raw) and re.search(r"[A-Za-z]", raw):
        tics.append("Code-switching Arabe / Latin")
    if re.search(r"[\u1200-\u137F]", raw):
        tics.append("Script Éthiopien / Amharique")

    vec = np.array(
        [
            min(12.0, avg_word_len) / 12.0,
            min(40.0, avg_sent_words) / 40.0,
            lexical_richness_norm,
            0.0 if is_monocameral else min(1.0, upper_chars / float(max(1, bicameral_chars)) * 3.0),
            min(1.0, digits / float(n_chars) * 15.0),
            min(1.0, ellipsis_rate),
            min(1.0, excl_rate / 2.0),
            min(1.0, multi_excl_rate * 2.0),
            min(1.0, quest_rate / 2.0),
            space_before_punct,
            curly_apos_ratio,
            min(1.0, len(emojis) / float(n_sents)),
        ],
        dtype=np.float32,
    )

    wf = _extract_word_freq(raw)
    lang = _detect_dominant_language(raw, wf)

    return {
        "raw": raw,
        "language": lang,
        "is_monocameral": is_monocameral,
        "char_count": len(raw),
        "word_count": len(words),
        "sentence_count": len(sents),
        "avg_word_len": round(avg_word_len, 2),
        "avg_sent_words": round(avg_sent_words, 1),
        "lexical_richness": round(lexical_richness_norm, 3),
        "guiraud_index": round(guiraud_index, 2),
        "top_emojis": [e for e, _c in emoji_counts.most_common(8)],
        "emoji_set": set(emoji_counts.keys()),
        "tics": tics,
        "vec": vec,
        "char_ngrams": _extract_char_ngrams(raw),
        "word_freq": wf,
    }


def _cosine_counter_logtf(c1: Counter[str], c2: Counter[str], idf: Optional[Dict[str, float]] = None) -> float:
    """Similarité cosinus TF-IDF avec pondération sublinéaire `1 + log(tf)`."""
    if not c1 or not c2:
        return 0.0
    common = set(c1.keys()) & set(c2.keys())
    if not common:
        return 0.0

    def _w(k: str, tf: int) -> float:
        ltf = 1.0 + math.log(float(tf))
        return ltf * (idf.get(k, 1.0) if idf else 1.0)

    dot = sum(_w(k, c1[k]) * _w(k, c2[k]) for k in common)
    n1 = math.sqrt(sum(_w(k, v) ** 2 for k, v in c1.items()))
    n2 = math.sqrt(sum(_w(k, v) ** 2 for k, v in c2.items()))
    if n1 <= 0.0 or n2 <= 0.0:
        return 0.0
    return max(0.0, min(1.0, float(dot / (n1 * n2))))


def _wurzburg_cosine_delta_similarity(
    wf1: Counter[str],
    wf2: Counter[str],
    vocab: List[str],
    ref_means: Dict[str, float],
    ref_stds: Dict[str, float],
) -> float:
    """
    Würzburg Cosine Delta (Evert et al., 2017) calibré sur la baseline externe FR/AR/SO/EN :
    - Calcule les vecteurs z-scores `(f_i - mu_ref) / sigma_ref` sur les mots-outils et vocabulaire actif
    - Normalise chaque vecteur z-score en norme L2 puis prend la similarité cosinus
    - Élimine totalement l'effondrement mathématique à N=2 (où |z1 - z2| = 2.0 identiquement).
    """
    if not vocab or not wf1 or not wf2:
        return 0.0
    t1 = float(max(1, sum(wf1.values())))
    t2 = float(max(1, sum(wf2.values())))

    z1 = np.empty(len(vocab), dtype=np.float64)
    z2 = np.empty(len(vocab), dtype=np.float64)
    for idx, w in enumerate(vocab):
        mu = ref_means.get(w, 0.002)
        sd = max(0.0015, ref_stds.get(w, 0.005))
        f1 = wf1.get(w, 0) / t1
        f2 = wf2.get(w, 0) / t2
        # Écrêter les z-scores extrêmes (z in [-4, 4]) pour limiter l'effet des textes courts
        z1[idx] = max(-4.0, min(4.0, (f1 - mu) / sd))
        z2[idx] = max(-4.0, min(4.0, (f2 - mu) / sd))

    n1 = float(np.linalg.norm(z1))
    n2 = float(np.linalg.norm(z2))
    if n1 < 1e-9 or n2 < 1e-9:
        return 0.0
    cos = float(np.dot(z1, z2) / (n1 * n2))
    # Mapper [-1..1] -> [0..1] avec étirement doux pour séparer les auteurs distincts
    return max(0.0, min(1.0, (cos + 1.0) * 0.5))


def _build_reference_stats(
    all_profiles: List[Dict[str, Any]],
) -> Tuple[List[str], Dict[str, float], Dict[str, float], str]:
    """
    Construit le vocabulaire et les paramètres `(mean, std)` ancrés sur la baseline externe FR/AR/SO/EN
    afin que Burrows/Würzburg Cosine Delta reste mathématiquement bien posé même à N=2.
    """
    baseline = _load_stylometry_baseline()
    lang_counts = Counter(p["language"] for p in all_profiles)
    dom_lang = lang_counts.most_common(1)[0][0] if lang_counts else "fr"
    ref_fw = dict(baseline.get(dom_lang) or baseline.get("fr") or {})

    # Si bilingue / code-switching, fusionner aussi les mots-outils des autres langues présentes
    for lang in set(p["language"] for p in all_profiles):
        if lang != dom_lang and lang in baseline:
            for w, ms in baseline[lang].items():
                if w not in ref_fw:
                    ref_fw[w] = ms

    # Vocabulaire = mots-outils de la baseline présents dans au moins un texte + top mots-outils de référence
    present_words: Counter[str] = Counter()
    for p in all_profiles:
        present_words.update(p["word_freq"])

    active_fw = [w for w in ref_fw if present_words.get(w, 0) > 0]
    top_ref_fw = [w for w in ref_fw if w not in active_fw][:30]
    # Compléter par les mots fréquents du corpus qui ne sont pas dans la baseline (avec std plancher réaliste)
    extra_corpus = [w for w, _c in present_words.most_common(50) if w not in ref_fw][:25]
    vocab = list(dict.fromkeys(active_fw + top_ref_fw + extra_corpus))[:90]

    means: Dict[str, float] = {}
    stds: Dict[str, float] = {}
    for w in vocab:
        if w in ref_fw:
            means[w], stds[w] = ref_fw[w]
        else:
            # Ancrage bayésien avec pseudo-population neutre (évite std=0 ou |z1-z2|=2.0 à N=2)
            freqs = [p["word_freq"].get(w, 0) / float(max(1, sum(p["word_freq"].values()))) for p in all_profiles]
            obs_mean = float(np.mean(freqs))
            obs_std = float(np.std(freqs))
            # Prior faible de fréquence dans la langue générale (0.002, std >= 0.006)
            means[w] = 0.35 * obs_mean + 0.65 * 0.002
            stds[w] = max(0.006, obs_std, obs_mean * 0.6)

    return vocab, means, stds, dom_lang


def _structural_similarity(p_a: Dict[str, Any], p_b: Dict[str, Any]) -> float:
    diff = np.abs(p_a["vec"] - p_b["vec"])
    if p_a.get("is_monocameral") or p_b.get("is_monocameral"):
        # Ignorer l'indice 3 (ratio MAJUSCULES) pour les textes arabes / amhariques
        mask = np.ones(len(diff), dtype=bool)
        mask[3] = False
        struct_dist = float(np.mean(diff[mask]))
    else:
        struct_dist = float(np.mean(diff))
    return max(0.0, min(1.0, 1.0 - struct_dist * 1.6))


def _bootstrap_ci_and_impostors(
    p_a: Dict[str, Any],
    p_b: Dict[str, Any],
    idf: Dict[str, float],
    vocab: List[str],
    means: Dict[str, float],
    stds: Dict[str, float],
    point_score_pct: int,
) -> Tuple[int, int, int]:
    """
    Calcule de façon déterministe :
    - Intervalle de confiance 95 % par bootstrap sur sous-ensembles de traits (30 tirages)
    - Taux de victoire Impostors (Koppel & Winter 2014) face à 10 profils synthétiques tirés de la baseline.
    """
    seed_bytes = hashlib.sha256(f"{p_a['char_count']}:{p_b['char_count']}:{point_score_pct}".encode("utf-8")).digest()
    rng = np.random.default_rng(int.from_bytes(seed_bytes[:8], "little"))

    # 1. Bootstrap sur les n-grammes de caractères + mots-outils (30 rééchantillonnages)
    all_ng = list(set(p_a["char_ngrams"].keys()) | set(p_b["char_ngrams"].keys()))
    boot_scores: List[float] = []
    if len(all_ng) >= 12 and len(vocab) >= 6:
        sample_ng_n = max(10, int(len(all_ng) * 0.65))
        sample_v_n = max(5, int(len(vocab) * 0.65))
        struct_sim = _structural_similarity(p_a, p_b)
        e_a, e_b = p_a["emoji_set"], p_b["emoji_set"]
        has_emoji = bool(e_a or e_b)
        emoji_sim = (len(e_a & e_b) / float(len(e_a | e_b))) if has_emoji else 0.0

        for _ in range(30):
            chosen_ng = set(rng.choice(all_ng, size=sample_ng_n, replace=True).tolist())
            c1_sub = Counter({k: p_a["char_ngrams"][k] for k in chosen_ng if k in p_a["char_ngrams"]})
            c2_sub = Counter({k: p_b["char_ngrams"][k] for k in chosen_ng if k in p_b["char_ngrams"]})
            ng_s = _cosine_counter_logtf(c1_sub, c2_sub, idf=idf)

            chosen_v = rng.choice(vocab, size=sample_v_n, replace=True).tolist()
            cd_s = _wurzburg_cosine_delta_similarity(p_a["word_freq"], p_b["word_freq"], chosen_v, means, stds)

            if has_emoji:
                comp = 0.44 * ng_s + 0.26 * cd_s + 0.20 * struct_sim + 0.10 * emoji_sim
            else:
                comp = 0.48 * ng_s + 0.28 * cd_s + 0.24 * struct_sim
            boot_scores.append(comp * 100.0)

    if boot_scores:
        ci_low = int(round(max(0.0, float(np.percentile(boot_scores, 2.5)))))
        ci_high = int(round(min(100.0, float(np.percentile(boot_scores, 97.5)))))
    else:
        ci_low = max(0, point_score_pct - 12)
        ci_high = min(100, point_score_pct + 12)

    # 2. Méthode Impostors : comparer Cosine Delta(A, B) vs Cosine Delta(A, 10 imposteurs neutres baseline)
    cd_ab = _wurzburg_cosine_delta_similarity(p_a["word_freq"], p_b["word_freq"], vocab, means, stds)
    wins = 0
    n_imp = 10
    if vocab:
        for _ in range(n_imp):
            imp_wf: Counter[str] = Counter()
            for w in vocab:
                mu = means.get(w, 0.002)
                sd = stds.get(w, 0.005)
                freq = max(0.0, float(rng.normal(mu, sd)))
                cnt = int(round(freq * 400.0))
                if cnt > 0:
                    imp_wf[w] = cnt
            if not imp_wf:
                imp_wf[vocab[0]] = 1
            cd_imp = _wurzburg_cosine_delta_similarity(p_a["word_freq"], imp_wf, vocab, means, stds)
            if cd_ab >= cd_imp:
                wins += 1
    impostor_win_pct = int(round((wins / float(n_imp)) * 100.0))
    return ci_low, ci_high, impostor_win_pct


def _compare_two_profiles(
    p_a: Dict[str, Any],
    p_b: Dict[str, Any],
    idf: Dict[str, float],
    vocab: List[str],
    means: Dict[str, float],
    stds: Dict[str, float],
    compute_stats: bool = True,
) -> Dict[str, Any]:
    ngram_sim = _cosine_counter_logtf(p_a["char_ngrams"], p_b["char_ngrams"], idf=idf)
    burrows_sim = _wurzburg_cosine_delta_similarity(p_a["word_freq"], p_b["word_freq"], vocab, means, stds)
    struct_sim = _structural_similarity(p_a, p_b)

    e_a, e_b = p_a["emoji_set"], p_b["emoji_set"]
    shared_emojis = sorted(e_a & e_b)
    has_emoji = bool(e_a or e_b)

    if has_emoji:
        emoji_sim = len(shared_emojis) / float(len(e_a | e_b))
        composite = 0.44 * ngram_sim + 0.26 * burrows_sim + 0.20 * struct_sim + 0.10 * emoji_sim
    else:
        # Renormalisation propre sans double-compter struct_sim
        emoji_sim = 0.0
        composite = 0.48 * ngram_sim + 0.28 * burrows_sim + 0.24 * struct_sim

    score_pct = int(round(max(0.0, min(100.0, composite * 100.0))))

    if compute_stats:
        ci_low, ci_high, impostor_win_pct = _bootstrap_ci_and_impostors(
            p_a, p_b, idf, vocab, means, stds, score_pct
        )
    else:
        ci_low, ci_high, impostor_win_pct = max(0, score_pct - 8), min(100, score_pct + 8), 50

    shared_tics = [t for t in p_a["tics"] if t in p_b["tics"]]
    common_words = sorted(
        (set(p_a["word_freq"].keys()) & set(p_b["word_freq"].keys())),
        key=lambda w: -(min(p_a["word_freq"][w], p_b["word_freq"][w]) * len(w)),
    )
    distinctive_shared = [w for w in common_words if len(w) >= 5][:10]

    if score_pct >= 72:
        verdict = "Forte correspondance stylométrique (probable même auteur ou même opérateur)"
    elif score_pct >= 52:
        verdict = "Similitude modérée (tics linguistiques communs à recouper avec d'autres indices)"
    else:
        verdict = "Styles distincts (faible indice d'auteur commun)"

    return {
        "score_pct": score_pct,
        "char_ngram_pct": int(round(ngram_sim * 100)),
        "burrows_delta_pct": int(round(burrows_sim * 100)),
        "structure_pct": int(round(struct_sim * 100)),
        "emoji_overlap_pct": int(round(emoji_sim * 100)) if has_emoji else None,
        "ci_95_low": ci_low,
        "ci_95_high": ci_high,
        "impostor_win_rate_pct": impostor_win_pct,
        "shared_emojis": shared_emojis[:8],
        "shared_tics": shared_tics,
        "shared_distinctive_words": distinctive_shared,
        "verdict": verdict,
    }


def analyze_stylometry_sync(
    *,
    unknown_label: str,
    unknown_text: str,
    candidates: List[Dict[str, str]],
) -> Dict[str, Any]:
    """
    Exécute une comparaison stylométrique complète entre un compte avatar anonyme (`unknown_text`)
    et 1..N profils suspects (`candidates = [{name, text}]`), plus matrice croisée entre tous les profils.
    """
    if len((unknown_text or "").strip()) < 30:
        raise ValueError("Le texte du compte avatar doit contenir au moins 30 caractères (idéalement 3 à 10 posts).")
    clean_cands = [
        {"name": (c.get("name") or f"Suspect #{i+1}").strip()[:80], "text": (c.get("text") or "").strip()}
        for i, c in enumerate(candidates)
        if len((c.get("text") or "").strip()) >= 30
    ]
    if not clean_cands:
        raise ValueError("Fournissez au moins un compte suspect/témoin contenant au moins 30 caractères.")

    p_unknown = _extract_style_profile(unknown_text)
    cand_profiles = [(c["name"], _extract_style_profile(c["text"])) for c in clean_cands]
    all_profiles = [p_unknown] + [p for _n, p in cand_profiles]
    n_docs = len(all_profiles)

    # IDF lissé sur n-grammes de caractères 2..5
    df_ng: Counter[str] = Counter()
    for p in all_profiles:
        for ng in p["char_ngrams"].keys():
            df_ng[ng] += 1
    idf = {ng: math.log((n_docs + 1.0) / (df + 0.5)) + 1.0 for ng, df in df_ng.items()}

    # Baseline externe FR/AR/SO/EN pour Würzburg Cosine Delta (robuste même à N=2)
    vocab, means, stds, dom_lang = _build_reference_stats(all_profiles)

    rankings: List[Dict[str, Any]] = []
    for name, p_cand in cand_profiles:
        cmp = _compare_two_profiles(p_unknown, p_cand, idf, vocab, means, stds, compute_stats=True)
        rankings.append({
            "candidate_name": name,
            "word_count": p_cand["word_count"],
            "avg_word_len": p_cand["avg_word_len"],
            "avg_sent_words": p_cand["avg_sent_words"],
            "guiraud_index": p_cand["guiraud_index"],
            "top_emojis": p_cand["top_emojis"],
            "tics": p_cand["tics"],
            **cmp,
        })
    rankings.sort(key=lambda r: r["score_pct"], reverse=True)

    # Matrice croisée complète (détecte aussi les paires de suspects identiques entre eux)
    named_all = [(unknown_label or "Compte Avatar", p_unknown)] + cand_profiles
    matrix: List[Dict[str, Any]] = []
    if len(named_all) >= 2:
        for i in range(len(named_all)):
            for j in range(i + 1, len(named_all)):
                na, pa = named_all[i]
                nb, pb = named_all[j]
                c_ij = _compare_two_profiles(pa, pb, idf, vocab, means, stds, compute_stats=False)
                matrix.append({"account_a": na, "account_b": nb, "score_pct": c_ij["score_pct"]})

    best = rankings[0]
    min_words = min(p["word_count"] for p in all_profiles)
    if min_words < 60:
        stat_rel = "low"
        confidence_note = (
            f"Échantillon très court (min {min_words} mots) : résultat strictement indicatif, "
            f"ajoutez davantage de posts (>= 250 mots par compte) pour une attribution solide."
        )
    elif min_words < 250:
        stat_rel = "medium"
        confidence_note = (
            f"Indice exploratoire (min {min_words} mots, Würzburg Cosine Delta calibré {dom_lang.upper()}) : "
            f"utile pour orienter l'enquête, idéal >= 250 mots par compte pour une valeur probante renforcée."
        )
    else:
        stat_rel = "high"
        confidence_note = (
            f"Volume textuel robuste (min {min_words} mots, Würzburg Cosine Delta + Impostors calibré {dom_lang.upper()})."
        )

    return {
        "unknown_label": (unknown_label or "Compte Avatar Anonyme").strip()[:80],
        "detected_language": dom_lang,
        "cosine_delta_method": "Würzburg Cosine Delta + Impostors (baseline FR/AR/SO/EN)",
        "statistical_reliability": stat_rel,
        "unknown_stats": {
            "word_count": p_unknown["word_count"],
            "sentence_count": p_unknown["sentence_count"],
            "avg_word_len": p_unknown["avg_word_len"],
            "avg_sent_words": p_unknown["avg_sent_words"],
            "lexical_richness": p_unknown["lexical_richness"],
            "guiraud_index": p_unknown["guiraud_index"],
            "top_emojis": p_unknown["top_emojis"],
            "tics": p_unknown["tics"],
        },
        "rankings": rankings,
        "top_match": best,
        "pairwise_matrix": matrix,
        "confidence_note": confidence_note,
        "analyzed_at": utc_now_iso(),
    }


# ---------------------------------------------------------------------------
# MOTEUR 5 : CHRONOBIOLOGIE & INFÉRENCE DU VRAI FUSEAU HORAIRE (24h × 7j)
# ---------------------------------------------------------------------------

def parse_flexible_timestamps(raw_input: Any, default_tz_offset: int = 3) -> List[datetime]:
    """
    Accepte soit une liste de chaînes ISO, soit un bloc de texte collé contenant des dates/heures
    (ISO avec ou sans millisecondes `.123Z`, FR `JJ/MM/AAAA`, WhatsApp `18/12/26, 14:22`, AM/PM)
    et retourne les datetimes normalisés en UTC en écartant les dates aberrantes.
    """
    text = "\n".join(str(x) for x in raw_input) if isinstance(raw_input, list) else str(raw_input or "")
    text = normalize_multilingual_text(text)
    out: List[datetime] = []
    default_tz = timezone(timedelta(hours=max(-12, min(14, int(default_tz_offset)))))
    max_plausible = datetime.now(timezone.utc) + timedelta(days=3)
    min_plausible = datetime(2005, 1, 1, tzinfo=timezone.utc)

    # Garder trace des positions déjà consommées par ISO pour ne pas les re-matcher en DMY
    iso_spans: List[Tuple[int, int]] = []

    for m in _TS_ISO_RE.finditer(text):
        try:
            yr, mo, dy, hr, mn = int(m.group(1)), int(m.group(2)), int(m.group(3)), int(m.group(4)), int(m.group(5))
            sc = int(m.group(6) or 0)
            z_flag = m.group(7)
            tz_s = m.group(8)
            if z_flag:
                tz = timezone.utc
            elif tz_s:
                tz_clean = tz_s.replace(":", "")
                sign = 1 if tz_clean[0] == "+" else -1
                tz = timezone(timedelta(hours=sign * int(tz_clean[1:3]), minutes=sign * int(tz_clean[3:5])))
            else:
                tz = default_tz
            dt_utc = datetime(yr, mo, dy, hr, mn, sc, tzinfo=tz).astimezone(timezone.utc)
            if min_plausible <= dt_utc <= max_plausible:
                out.append(dt_utc)
                iso_spans.append(m.span())
        except ValueError:
            continue

    def _overlaps_iso(start: int, end: int) -> bool:
        return any(not (end <= s or start >= e) for s, e in iso_spans)

    for m in _TS_DMY_RE.finditer(text):
        if _overlaps_iso(m.start(), m.end()):
            continue
        try:
            dy, mo = int(m.group(1)), int(m.group(2))
            yr_raw = int(m.group(3))
            yr = 2000 + yr_raw if yr_raw < 100 else yr_raw
            hr, mn = int(m.group(4)), int(m.group(5))
            sc = int(m.group(6) or 0)
            ampm = (m.group(7) or "").lower()
            if ampm == "pm" and 1 <= hr <= 11:
                hr += 12
            elif ampm == "am" and hr == 12:
                hr = 0
            # Si mo > 12 et dy <= 12 -> format US MM/DD/YYYY
            if mo > 12 and dy <= 12:
                dy, mo = mo, dy
            dt_utc = datetime(yr, mo, dy, hr, mn, sc, tzinfo=default_tz).astimezone(timezone.utc)
            if min_plausible <= dt_utc <= max_plausible:
                out.append(dt_utc)
        except ValueError:
            continue

    out.sort()
    return out


def _centered_sleep_window(hour_hist: List[int], window_hours: int = 7) -> Tuple[int, float, int, int]:
    """
    Trouve la fenêtre circulaire de `window_hours` heures à activité minimale.
    Si un plateau nocturne large partage le même minimum, calcule le CENTRE circulaire du plateau
    au lieu de choisir naïvement la première heure à partir de 00h UTC.
    Retourne `(best_start_hour, centered_mid_utc, min_sum, tied_windows_count)`.
    """
    window_sums = [sum(hour_hist[(h + k) % 24] for k in range(window_hours)) for h in range(24)]
    min_sum = min(window_sums)
    tied_starts = [h for h, s in enumerate(window_sums) if s == min_sum]

    if len(tied_starts) == 1:
        start_h = tied_starts[0]
        return start_h, (start_h + window_hours / 2.0) % 24.0, min_sum, 1

    # Moyenne circulaire des milieux des fenêtres ex-aequo
    mids = [((h + window_hours / 2.0) % 24.0) for h in tied_starts]
    angles = [m * (2.0 * math.pi / 24.0) for m in mids]
    sin_s = sum(math.sin(a) for a in angles)
    cos_s = sum(math.cos(a) for a in angles)
    if abs(sin_s) < 1e-9 and abs(cos_s) < 1e-9:
        start_h = tied_starts[0]
        return start_h, (start_h + window_hours / 2.0) % 24.0, min_sum, len(tied_starts)

    mean_ang = math.atan2(sin_s, cos_s)
    if mean_ang < 0:
        mean_ang += 2.0 * math.pi
    mid_utc = (mean_ang * 24.0 / (2.0 * math.pi)) % 24.0
    start_h = int(round(mid_utc - window_hours / 2.0)) % 24
    return start_h, mid_utc, min_sum, len(tied_starts)


def _compute_single_chrono(dts_utc: List[datetime], claimed_tz_offset: int) -> Dict[str, Any]:
    heatmap = [[0 for _ in range(24)] for _ in range(7)]  # [weekday 0=Lun..6=Dim][hour_utc]
    hour_hist = [0 for _ in range(24)]
    minute_hist: Counter[int] = Counter()

    for dt in dts_utc:
        heatmap[dt.weekday()][dt.hour] += 1
        hour_hist[dt.hour] += 1
        minute_hist[dt.minute] += 1

    best_sleep_start, sleep_mid_utc, best_sleep_sum, tied_cnt = _centered_sleep_window(hour_hist, window_hours=7)
    sleep_end = (best_sleep_start + 7) % 24

    # Milieu de sommeil moyen calibré à 04h00 locales (adapté au climat chaud / veillées Djibouti EAT)
    raw_offset = (4.0 - sleep_mid_utc) % 24.0
    if raw_offset > 12.0:
        raw_offset -= 24.0
    inferred_tz = int(round(raw_offset))
    if inferred_tz < -12:
        inferred_tz += 24
    if inferred_tz > 14:
        inferred_tz -= 24

    delta_tz = abs(inferred_tz - claimed_tz_offset)
    if delta_tz > 12:
        delta_tz = 24 - delta_tz

    n_ev = len(dts_utc)
    tz_confidence = "high" if n_ev >= 20 else ("medium" if n_ev >= 10 else "low")
    tz_mismatch = delta_tz >= 3 and n_ev >= 8

    # Score Bot / Automatisation (0..100)
    bot_flags: List[str] = []
    bot_score = 0
    sleep_share = best_sleep_sum / float(max(1, n_ev))
    if n_ev >= 16 and sleep_share >= 0.16:
        bot_score += 38
        bot_flags.append(
            f"Aucune vraie période de sommeil ({int(sleep_share * 100)}% d'activité même dans le creux de 7h) "
            f"→ possible compte opéré en équipe 24/7 ou bot."
        )

    # Alignement sur minutes rondes (:00/:15/:30/:45) OU périodicité modulaire sur 1-2 minutes fixes (ex :05, :12)
    round_mins = (minute_hist.get(0, 0) + minute_hist.get(30, 0) + minute_hist.get(15, 0) + minute_hist.get(45, 0)) / float(max(1, n_ev))
    top2_mins_share = sum(c for _m, c in minute_hist.most_common(2)) / float(max(1, n_ev))
    mod5_hist = Counter(m % 5 for m in minute_hist.elements())
    top_mod5_val, top_mod5_cnt = mod5_hist.most_common(1)[0] if mod5_hist else (0, 0)
    top_mod5_share = top_mod5_cnt / float(max(1, n_ev))

    if n_ev >= 10 and round_mins >= 0.55:
        bot_score += 32
        bot_flags.append(f"Alignement suspect sur minutes rondes (:00/:15/:30/:45 = {int(round_mins * 100)}%) → publication programmée / cron.")
    elif n_ev >= 10 and (top2_mins_share >= 0.55 or (top_mod5_share >= 0.72 and len(minute_hist) <= 8)):
        bot_score += 28
        bot_flags.append(
            f"Périodicité modulaire suspecte des minutes (top 2 minutes = {int(top2_mins_share * 100)}%, "
            f"reste mod 5 = :{top_mod5_val:02d} à {int(top_mod5_share * 100)}%) → tâche planifiée décalée."
        )

    # CV sur les intervalles DIURNES uniquement (5s < gap <= 4h) pour ne pas masquer un bot dormant la nuit
    diurnal_cv: Optional[float] = None
    if n_ev >= 6:
        gaps = [(dts_utc[i + 1] - dts_utc[i]).total_seconds() for i in range(n_ev - 1)]
        diurnal_gaps = [g for g in gaps if 5.0 < g <= 4.0 * 3600.0]
        if len(diurnal_gaps) >= 5:
            arr_g = np.asarray(diurnal_gaps, dtype=np.float64)
            cv = float(np.std(arr_g) / max(1.0, float(np.mean(arr_g))))
            diurnal_cv = round(cv, 3)
            if cv < 0.25:
                bot_score += 30
                bot_flags.append(
                    f"Intervalles diurnes trop réguliers (CV diurne = {cv:.2f} sur {len(diurnal_gaps)} écarts <= 4h) "
                    f"→ signature mécanique d'un bot."
                )

    bot_score = min(100, bot_score)

    peak_h_utc = int(np.argmax(hour_hist))
    peak_h_eat = (peak_h_utc + 3) % 24
    sleep_start_eat = (best_sleep_start + 3) % 24
    sleep_end_eat = (sleep_end + 3) % 24

    tz_label = _TIMEZONE_REGIONS.get(inferred_tz, f"UTC{'+' if inferred_tz >= 0 else ''}{inferred_tz}")
    conf_note = " (confiance limitée : < 20 événements)" if n_ev < 20 else ""

    if tz_mismatch:
        verdict = (
            f"INCOHÉRENCE FUSEAU HORAIRE ({delta_tz}h d'écart{conf_note}) : sommeil centré {sleep_start_eat:02d}h–{sleep_end_eat:02d}h EAT "
            f"({best_sleep_start:02d}h–{sleep_end:02d}h UTC) → opérateur probablement situé en {tz_label} et non UTC{'+' if claimed_tz_offset >= 0 else ''}{claimed_tz_offset}."
        )
    elif bot_score >= 55:
        verdict = f"ACTIVITÉ AUTOMATISÉE / ÉQUIPE 24/7 SUSPECTÉE (score bot {bot_score}/100) : rythme non compatible avec un individu unique."
    else:
        verdict = (
            f"Rythme cohérent avec {tz_label}{conf_note} : période de sommeil {best_sleep_start:02d}h–{sleep_end:02d}h UTC "
            f"({sleep_start_eat:02d}h–{sleep_end_eat:02d}h heure Djibouti), pic d'activité vers {peak_h_eat:02d}h EAT."
        )

    return {
        "total_events": n_ev,
        "date_range": [dts_utc[0].isoformat(), dts_utc[-1].isoformat()],
        "heatmap_7x24_utc": heatmap,
        "hour_histogram_utc": hour_hist,
        "sleep_window_utc": f"{best_sleep_start:02d}h00 – {sleep_end:02d}h00 UTC",
        "sleep_window_eat": f"{sleep_start_eat:02d}h00 – {sleep_end_eat:02d}h00 EAT",
        "sleep_plateau_windows": tied_cnt,
        "inferred_tz_offset": inferred_tz,
        "inferred_tz_label": tz_label,
        "tz_confidence": tz_confidence,
        "claimed_tz_offset": claimed_tz_offset,
        "tz_delta_hours": delta_tz,
        "tz_mismatch_alert": tz_mismatch,
        "peak_hour_utc": peak_h_utc,
        "peak_hour_eat": peak_h_eat,
        "diurnal_cv": diurnal_cv,
        "bot_score": bot_score,
        "bot_flags": bot_flags,
        "verdict": verdict,
    }


def _count_relays_two_pointer(ts_a: np.ndarray, ts_b: np.ndarray) -> Tuple[int, int]:
    """
    Appariement bijectif (1-à-1) en O(Na + Nb) par deux pointeurs sur tableaux de timestamps triés (secondes) :
    - `exact_collisions`: paires uniques à `<= 5s`
    - `rapid_relays`: paires uniques à `10s <= |tb - ta| <= 900s` (non déjà consommées).
    """
    na, nb = len(ts_a), len(ts_b)
    if na == 0 or nb == 0:
        return 0, 0

    used_a = np.zeros(na, dtype=bool)
    used_b = np.zeros(nb, dtype=bool)

    # Passe 1 : collisions exactes (<= 5s)
    exact = 0
    i = j = 0
    while i < na and j < nb:
        diff = float(ts_b[j] - ts_a[i])
        if abs(diff) <= 5.0:
            exact += 1
            used_a[i] = True
            used_b[j] = True
            i += 1
            j += 1
        elif diff < -5.0:
            j += 1
        else:
            i += 1

    # Passe 2 : relais rapides (10s .. 900s) sur événements restants
    relays = 0
    i = j = 0
    while i < na and j < nb:
        if used_a[i]:
            i += 1
            continue
        if used_b[j]:
            j += 1
            continue
        diff = float(ts_b[j] - ts_a[i])
        adiff = abs(diff)
        if 10.0 <= adiff <= 900.0:
            relays += 1
            used_a[i] = True
            used_b[j] = True
            i += 1
            j += 1
        elif adiff < 10.0:
            # Entre 5s et 10s : avancer le plus ancien
            if diff < 0:
                j += 1
            else:
                i += 1
        elif diff < -900.0:
            j += 1
        else:
            i += 1

    return exact, relays


def _monte_carlo_relay_significance(ts_a: np.ndarray, ts_b: np.ndarray, observed_relays: int) -> Tuple[float, float]:
    """
    Estime le nombre de relais rapides attendus par hasard (en décalant aléatoirement B sur une fenêtre
    circulaire couvrant la plage commune) sur 120 tirages déterministes (< 5 ms CPU).
    Retourne `(expected_random_relays, p_value)`.
    """
    if observed_relays <= 0 or len(ts_a) == 0 or len(ts_b) == 0:
        return 0.0, 1.0

    span = max(3600.0 * 12.0, float(max(ts_a[-1], ts_b[-1]) - min(ts_a[0], ts_b[0])))
    t_min = float(min(ts_a[0], ts_b[0]))
    seed_val = int((int(ts_a[0]) ^ int(ts_b[0]) ^ (len(ts_a) * 31) ^ (len(ts_b) * 17)) & 0xFFFFFFFF)
    rng = np.random.default_rng(seed_val)

    # Décalage circulaire aléatoire préservant la structure interne de B mais brisant la synchronisation A-B
    n_sim = 120
    sim_counts = np.empty(n_sim, dtype=np.int32)
    b_rel = ts_b - t_min
    a_rel = ts_a - t_min
    for k in range(n_sim):
        shift = float(rng.uniform(1800.0, max(3600.0, span - 1800.0)))
        b_shifted = np.sort((b_rel + shift) % span)
        _ex, rel = _count_relays_two_pointer(a_rel, b_shifted)
        sim_counts[k] = rel

    expected = round(float(np.mean(sim_counts)), 2)
    p_val = round(float((int(np.sum(sim_counts >= observed_relays)) + 1) / float(n_sim + 1)), 4)
    return expected, p_val


def analyze_chronobiology_sync(
    *,
    timestamps_a: Any,
    label_a: str = "Compte Avatar",
    claimed_tz_offset: int = 3,
    input_tz_offset: int = 3,
    timestamps_b: Any = None,
    label_b: str = "Compte Suspect B",
) -> Dict[str, Any]:
    """Analyse chronobiologique complète + corrélation O(Na+Nb) avec test Monte-Carlo de relais sockpuppet."""
    dts_a = parse_flexible_timestamps(timestamps_a, default_tz_offset=input_tz_offset)
    if len(dts_a) < 5:
        raise ValueError("Fournissez au moins 5 horodatages valides (ex: 2026-12-18 14:22 ou 18/12/2026 14:22).")

    res_a = _compute_single_chrono(dts_a, claimed_tz_offset)
    comparison: Optional[Dict[str, Any]] = None

    if timestamps_b:
        dts_b = parse_flexible_timestamps(timestamps_b, default_tz_offset=input_tz_offset)
        if len(dts_b) >= 5:
            res_b = _compute_single_chrono(dts_b, claimed_tz_offset)
            va = np.asarray(res_a["hour_histogram_utc"], dtype=np.float32)
            vb = np.asarray(res_b["hour_histogram_utc"], dtype=np.float32)
            denom = float(np.linalg.norm(va) * np.linalg.norm(vb)) + 1e-6
            rhythm_corr = int(round((float(np.dot(va, vb)) / denom) * 100.0))

            ts_a = np.asarray([d.timestamp() for d in dts_a], dtype=np.float64)
            ts_b = np.asarray([d.timestamp() for d in dts_b], dtype=np.float64)
            exact_collisions, rapid_relays = _count_relays_two_pointer(ts_a, ts_b)
            expected_rand, p_value = _monte_carlo_relay_significance(ts_a, ts_b, rapid_relays)

            delta_ab = abs(res_a["inferred_tz_offset"] - res_b["inferred_tz_offset"])
            if delta_ab > 12:
                delta_ab = 24 - delta_ab
            same_sleep = delta_ab <= 1

            sockpuppet_sig = (
                rhythm_corr >= 70
                and exact_collisions == 0
                and same_sleep
                and rapid_relays >= 3
                and p_value <= 0.05
            )

            if sockpuppet_sig:
                verdict_b = (
                    f"FORTE CORRÉLATION HORAIRE ({rhythm_corr}%) + {rapid_relays} relais rapide(s) significatif(s) "
                    f"en <15 min (attendu hasard : {expected_rand}, p={p_value:.3f}, 0 collision simultanée) — "
                    f"compatible avec un même opérateur basculant entre les 2 comptes."
                )
            elif rhythm_corr >= 70 and same_sleep and rapid_relays == 0:
                verdict_b = (
                    f"Même fuseau horaire ({res_b['inferred_tz_label']}, corrélation {rhythm_corr}%) "
                    f"mais 0 relais rapide détecté entre les deux comptes (indépendants sur les événements fournis)."
                )
            else:
                verdict_b = (
                    f"Corrélation horaire : {rhythm_corr}% · {rapid_relays} relais rapide(s) en <15 min "
                    f"(p={p_value:.3f}) · {exact_collisions} collision(s) <5s · Fuseau B : {res_b['inferred_tz_label']}."
                )

            comparison = {
                "label_b": label_b.strip()[:80],
                "events_b": len(dts_b),
                "inferred_tz_b": res_b["inferred_tz_label"],
                "sleep_window_b_eat": res_b["sleep_window_eat"],
                "rhythm_correlation_pct": rhythm_corr,
                "rapid_relays_15min": rapid_relays,
                "exact_collisions_5s": exact_collisions,
                "relay_expected_random": expected_rand,
                "relay_p_value": p_value,
                "same_sleep_cycle": same_sleep,
                "sockpuppet_significant": sockpuppet_sig,
                "verdict": verdict_b,
            }

    return {
        "label_a": (label_a or "Compte Avatar").strip()[:80],
        "profile_a": res_a,
        "comparison_b": comparison,
        "analyzed_at": utc_now_iso(),
    }
