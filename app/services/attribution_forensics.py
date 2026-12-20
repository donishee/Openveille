"""
OpenVeille V9.0 — Forensique d'Attribution (Stylométrie Multilingue & Chronobiologie 24h×7j).
100 % Local CPU (NumPy), 0 clé API, 0 GPU, multilingue (Français, Arabe, Anglais, Somali).

1. Stylométrie Forensique (inspirée de `faststylometry` / Burrows' Delta + N-grammes de caractères 2..5) :
   Compare l'empreinte digitale d'écriture d'un compte avatar anonyme contre 1..N comptes suspects
   (ou compare N comptes anonymes entre eux en matrice croisée) :
   - Similarité cosinus TF-IDF sur n-grammes de caractères (2..5) -> capture fautes, abréviations, espaces, arabe/latin
   - Distance lexicale Burrows' Delta sur mots fréquents
   - Vecteur structurel (longueur phrases/mots, ponctuation `...` / `!!` / `??`, majuscules, apostrophes)
   - Recoupement d'emojis favoris et tics d'écriture partagés.
2. Chronobiologie & Inférence du Vrai Fuseau Horaire (inspirée de Social Analyzer) :
   - Parse flexible d'horodatages (ISO, JJ/MM/AAAA HH:MM, exports Telegram/Facebook/X)
   - Matrice Heatmap 7 jours × 24 heures (UTC & EAT UTC+3)
   - Détection circulaire de la fenêtre de sommeil (7 h de silence minimal) -> déduction du fuseau horaire réel probable
   - Alerte d'incohérence géographique si l'opérateur prétend être dans un fuseau différent (>= 3 h d'écart)
   - Score d'automatisation / Bot (régularité des intervalles, absence de sommeil, alignement sur minutes rondes)
   - Corrélation d'activité entre 2 comptes (rythme horaire + rafales de relais en < 10 min).
"""

from __future__ import annotations

import math
import re
from collections import Counter
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional, Tuple

import numpy as np

from app.database import utc_now_iso

_EMOJI_RE = re.compile(
    "["
    "\U0001F300-\U0001F64F"
    "\U0001F680-\U0001F6FF"
    "\U0001F700-\U0001F77F"
    "\U0001F900-\U0001F9FF"
    "\U0001FA70-\U0001FAFF"
    "\U0001F1E0-\U0001F1FF"
    "\u2600-\u27BF"
    "]+",
    flags=re.UNICODE,
)
_WORD_RE = re.compile(r"[\w\u0600-\u06FF\u1200-\u137F']+", flags=re.UNICODE)
_SENT_SPLIT_RE = re.compile(r"[.!?؟።\n]+")

# Regex souples d'extraction d'horodatages dans du texte brut (exports Facebook/Telegram/X/CSV)
_TS_ISO_RE = re.compile(
    r"\b(20\d{2})[-/](\d{1,2})[-/](\d{1,2})[T\s](\d{1,2}):(\d{2})(?::(\d{2}))?(?:Z|([+-]\d{2}:?\d{2}))?\b"
)
_TS_FR_RE = re.compile(
    r"\b(\d{1,2})[/.](\d{1,2})[/.](20\d{2})(?:[\s,àaT]+)(\d{1,2})[:hH](\d{2})(?::(\d{2}))?\b"
)

_TIMEZONE_REGIONS: Dict[int, str] = {
    -8: "UTC-8 (Côte Ouest USA / Canada)",
    -7: "UTC-7 (Rocheuses USA / Mexique)",
    -6: "UTC-6 (Centre Amérique du Nord)",
    -5: "UTC-5 (Côte Est USA / Canada / Colombie)",
    -4: "UTC-4 (Atlantique / Caraïbes)",
    -3: "UTC-3 (Brésil / Argentine)",
    0: "UTC+0 (Royaume-Uni / Afrique de l'Ouest)",
    1: "UTC+1 (France / Europe Ouest / Maghreb)",
    2: "UTC+2 (Égypte / Soudan / Europe Est / Levant)",
    3: "UTC+3 (Djibouti / Corne de l'Afrique / Yémen / Arabie Saoudite / Moscou)",
    4: "UTC+4 (Émirats Arabes Unis / Oman)",
    5: "UTC+5 (Pakistan / Asie Centrale)",
    6: "UTC+6 (Bangladesh / Asie Centrale)",
    7: "UTC+7 (Asie du Sud-Est)",
    8: "UTC+8 (Chine / Singapour)",
    9: "UTC+9 (Japon / Corée)",
    10: "UTC+10 (Australie Est)",
}


def _normalize_text_keep_style(text: str) -> str:
    """Nettoie les URLs sans détruire la ponctuation, les espaces, la casse ni les emojis."""
    cleaned = re.sub(r"https?://\S+", " <URL> ", text or "")
    cleaned = re.sub(r"\r\n?", "\n", cleaned)
    return cleaned.strip()


def _extract_char_ngrams(text: str) -> Counter[str]:
    low = re.sub(r"\s+", " ", text.lower()).strip()
    counts: Counter[str] = Counter()
    if len(low) < 4:
        return counts
    # Borner pour rester < 20 ms sur CPU même avec 50 000 caractères
    sample = low[:24000]
    for n in (2, 3, 4):
        for i in range(0, len(sample) - n + 1):
            counts[sample[i : i + n]] += 1
    return counts


def _extract_word_freq(text: str) -> Counter[str]:
    words = [w.lower() for w in _WORD_RE.findall(text[:30000]) if len(w) >= 2]
    return Counter(words)


def _extract_style_profile(text: str) -> Dict[str, Any]:
    raw = _normalize_text_keep_style(text)
    n_chars = max(1, len(raw))
    words = [w for w in _WORD_RE.findall(raw) if w]
    n_words = max(1, len(words))
    sents = [s.strip() for s in _SENT_SPLIT_RE.split(raw) if len(s.strip()) >= 3]
    n_sents = max(1, len(sents))

    emojis = _EMOJI_RE.findall(raw)
    emoji_counts = Counter(emojis)
    upper_chars = sum(1 for c in raw if c.isupper())
    alpha_chars = max(1, sum(1 for c in raw if c.isalpha()))
    digits = sum(1 for c in raw if c.isdigit())

    ellipsis_rate = len(re.findall(r"\.{2,}|…", raw)) / float(n_sents)
    excl_rate = raw.count("!") / float(n_sents)
    multi_excl_rate = len(re.findall(r"!{2,}", raw)) / float(n_sents)
    quest_rate = (raw.count("?") + raw.count("؟")) / float(n_sents)
    space_before_punct = len(re.findall(r" [!?؟;:]", raw)) / float(max(1, raw.count("!") + raw.count("?") + raw.count(";") + raw.count(":")))
    curly_apos_ratio = raw.count("’") / float(max(1, raw.count("'") + raw.count("’")))
    avg_word_len = sum(len(w) for w in words) / float(n_words)
    avg_sent_words = n_words / float(n_sents)
    lexical_richness = len(set(w.lower() for w in words)) / float(n_words)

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
    if upper_chars / float(alpha_chars) >= 0.14:
        tics.append("Usage marqué des MAJUSCULES")
    if curly_apos_ratio >= 0.5 and raw.count("’") >= 2:
        tics.append("Apostrophe typographique mobile (’)")
    elif raw.count("'") >= 2:
        tics.append("Apostrophe droite clavier (')")
    if re.search(r"[\u0600-\u06FF]", raw) and re.search(r"[A-Za-z]", raw):
        tics.append("Code-switching Arabe / Latin")

    vec = np.array(
        [
            min(12.0, avg_word_len) / 12.0,
            min(40.0, avg_sent_words) / 40.0,
            lexical_richness,
            min(1.0, upper_chars / float(alpha_chars) * 3.0),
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

    return {
        "char_count": len(raw),
        "word_count": len(words),
        "sentence_count": len(sents),
        "avg_word_len": round(avg_word_len, 2),
        "avg_sent_words": round(avg_sent_words, 1),
        "lexical_richness": round(lexical_richness, 3),
        "top_emojis": [e for e, _c in emoji_counts.most_common(8)],
        "emoji_set": set(emoji_counts.keys()),
        "tics": tics,
        "vec": vec,
        "char_ngrams": _extract_char_ngrams(raw),
        "word_freq": _extract_word_freq(raw),
    }


def _cosine_counter(c1: Counter[str], c2: Counter[str], idf: Optional[Dict[str, float]] = None) -> float:
    if not c1 or not c2:
        return 0.0
    common = set(c1.keys()) & set(c2.keys())
    if not common:
        return 0.0
    if idf:
        dot = sum(c1[k] * c2[k] * (idf.get(k, 1.0) ** 2) for k in common)
        n1 = math.sqrt(sum((v * idf.get(k, 1.0)) ** 2 for k, v in c1.items()))
        n2 = math.sqrt(sum((v * idf.get(k, 1.0)) ** 2 for k, v in c2.items()))
    else:
        dot = sum(c1[k] * c2[k] for k in common)
        n1 = math.sqrt(sum(v * v for v in c1.values()))
        n2 = math.sqrt(sum(v * v for v in c2.values()))
    if n1 <= 0 or n2 <= 0:
        return 0.0
    return float(dot / (n1 * n2))


def _burrows_delta_similarity(wf1: Counter[str], wf2: Counter[str], vocab: List[str], corpus_means: Dict[str, float], corpus_stds: Dict[str, float]) -> float:
    """Calcule une similarité normalisée [0..1] dérivée du Burrows' Delta classique (Manhattan z-scores)."""
    if not vocab or not wf1 or not wf2:
        return 0.0
    t1 = max(1, sum(wf1.values()))
    t2 = max(1, sum(wf2.values()))
    diffs = []
    for w in vocab:
        f1 = wf1.get(w, 0) / float(t1)
        f2 = wf2.get(w, 0) / float(t2)
        sd = max(1e-4, corpus_stds.get(w, 0.01))
        z1 = (f1 - corpus_means.get(w, 0.0)) / sd
        z2 = (f2 - corpus_means.get(w, 0.0)) / sd
        diffs.append(abs(z1 - z2))
    delta = sum(diffs) / float(len(diffs))
    # Delta ~ 0.0 -> identique (1.0), Delta >= 2.2 -> auteurs distincts (~0.0)
    return max(0.0, min(1.0, math.exp(-0.55 * delta)))


def _compare_two_profiles(
    p_a: Dict[str, Any],
    p_b: Dict[str, Any],
    idf: Dict[str, float],
    vocab: List[str],
    means: Dict[str, float],
    stds: Dict[str, float],
) -> Dict[str, Any]:
    ngram_sim = _cosine_counter(p_a["char_ngrams"], p_b["char_ngrams"], idf=idf)
    burrows_sim = _burrows_delta_similarity(p_a["word_freq"], p_b["word_freq"], vocab, means, stds)

    # Similarité vecteur structurel (1 - distance L1 moyenne)
    struct_dist = float(np.mean(np.abs(p_a["vec"] - p_b["vec"])))
    struct_sim = max(0.0, min(1.0, 1.0 - struct_dist * 1.6))

    # Recoupement emojis
    e_a, e_b = p_a["emoji_set"], p_b["emoji_set"]
    shared_emojis = sorted(e_a & e_b)
    emoji_sim = (len(shared_emojis) / float(len(e_a | e_b))) if (e_a or e_b) else struct_sim

    # Combinaison pondérée forensique
    composite = 0.46 * ngram_sim + 0.24 * burrows_sim + 0.20 * struct_sim + 0.10 * emoji_sim
    score_pct = int(round(max(0.0, min(100.0, composite * 100.0))))

    shared_tics = [t for t in p_a["tics"] if t in p_b["tics"]]
    # Mots distinctifs longs (>= 5 lettres) partagés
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
        "emoji_overlap_pct": int(round(emoji_sim * 100)) if (e_a or e_b) else None,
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

    # IDF sur n-grammes de caractères
    df_ng: Counter[str] = Counter()
    for p in all_profiles:
        for ng in p["char_ngrams"].keys():
            df_ng[ng] += 1
    idf = {ng: math.log((n_docs + 1.0) / (df + 0.5)) + 1.0 for ng, df in df_ng.items()}

    # Vocabulaire fréquent pour Burrows' Delta (top 80 mots du corpus combiné)
    total_wf: Counter[str] = Counter()
    for p in all_profiles:
        total_wf.update(p["word_freq"])
    vocab = [w for w, _c in total_wf.most_common(80)]
    means: Dict[str, float] = {}
    stds: Dict[str, float] = {}
    for w in vocab:
        freqs = [p["word_freq"].get(w, 0) / float(max(1, sum(p["word_freq"].values()))) for p in all_profiles]
        arr = np.asarray(freqs, dtype=np.float32)
        means[w] = float(np.mean(arr))
        stds[w] = float(np.std(arr))

    rankings: List[Dict[str, Any]] = []
    for name, p_cand in cand_profiles:
        cmp = _compare_two_profiles(p_unknown, p_cand, idf, vocab, means, stds)
        rankings.append({
            "candidate_name": name,
            "word_count": p_cand["word_count"],
            "avg_word_len": p_cand["avg_word_len"],
            "avg_sent_words": p_cand["avg_sent_words"],
            "top_emojis": p_cand["top_emojis"],
            "tics": p_cand["tics"],
            **cmp,
        })
    rankings.sort(key=lambda r: r["score_pct"], reverse=True)

    # Matrice croisée (si >= 2 candidats : détecte aussi les paires de suspects identiques entre eux)
    named_all = [(unknown_label or "Compte Avatar", p_unknown)] + cand_profiles
    matrix: List[Dict[str, Any]] = []
    if len(named_all) >= 2:
        for i in range(len(named_all)):
            for j in range(i + 1, len(named_all)):
                na, pa = named_all[i]
                nb, pb = named_all[j]
                c_ij = _compare_two_profiles(pa, pb, idf, vocab, means, stds)
                matrix.append({"account_a": na, "account_b": nb, "score_pct": c_ij["score_pct"]})

    best = rankings[0]
    confidence_note = (
        "Échantillon court (< 60 mots) : ajoutez davantage de posts pour renforcer la fiabilité."
        if p_unknown["word_count"] < 60
        else "Volume textuel suffisant pour une empreinte stylométrique exploitable."
    )

    return {
        "unknown_label": (unknown_label or "Compte Avatar Anonyme").strip()[:80],
        "unknown_stats": {
            "word_count": p_unknown["word_count"],
            "sentence_count": p_unknown["sentence_count"],
            "avg_word_len": p_unknown["avg_word_len"],
            "avg_sent_words": p_unknown["avg_sent_words"],
            "lexical_richness": p_unknown["lexical_richness"],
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

def parse_flexible_timestamps(raw_input: Any, default_tz_offset: int = 0) -> List[datetime]:
    """
    Accepte soit une liste de chaînes ISO, soit un bloc de texte collé contenant des dates/heures
    (exports Telegram/Facebook/X/CSV) et retourne les datetimes normalisés en UTC.
    """
    text = "\n".join(str(x) for x in raw_input) if isinstance(raw_input, list) else str(raw_input or "")
    out: List[datetime] = []
    default_tz = timezone(timedelta(hours=max(-12, min(14, int(default_tz_offset)))))

    for m in _TS_ISO_RE.finditer(text):
        try:
            yr, mo, dy, hr, mn = int(m.group(1)), int(m.group(2)), int(m.group(3)), int(m.group(4)), int(m.group(5))
            sc = int(m.group(6) or 0)
            tz_s = m.group(7)
            if m.group(0).endswith("Z"):
                tz = timezone.utc
            elif tz_s:
                tz_clean = tz_s.replace(":", "")
                sign = 1 if tz_clean[0] == "+" else -1
                tz = timezone(timedelta(hours=sign * int(tz_clean[1:3]), minutes=sign * int(tz_clean[3:5])))
            else:
                tz = default_tz
            out.append(datetime(yr, mo, dy, hr, mn, sc, tzinfo=tz).astimezone(timezone.utc))
        except ValueError:
            continue

    for m in _TS_FR_RE.finditer(text):
        try:
            dy, mo, yr, hr, mn = int(m.group(1)), int(m.group(2)), int(m.group(3)), int(m.group(4)), int(m.group(5))
            sc = int(m.group(6) or 0)
            out.append(datetime(yr, mo, dy, hr, mn, sc, tzinfo=default_tz).astimezone(timezone.utc))
        except ValueError:
            continue

    out.sort()
    return out


def _compute_single_chrono(dts_utc: List[datetime], claimed_tz_offset: int) -> Dict[str, Any]:
    heatmap = [[0 for _ in range(24)] for _ in range(7)]  # [weekday 0=Lun..6=Dim][hour_utc]
    hour_hist = [0 for _ in range(24)]
    minute_hist = Counter()

    for dt in dts_utc:
        heatmap[dt.weekday()][dt.hour] += 1
        hour_hist[dt.hour] += 1
        minute_hist[dt.minute] += 1

    # Fenêtre circulaire de sommeil de 7 heures consécutives avec activité minimale
    best_sleep_start = 0
    best_sleep_sum = 10**9
    for start_h in range(24):
        s = sum(hour_hist[(start_h + k) % 24] for k in range(7))
        if s < best_sleep_sum:
            best_sleep_sum = s
            best_sleep_start = start_h

    sleep_end = (best_sleep_start + 7) % 24
    sleep_mid_utc = (best_sleep_start + 3.5) % 24.0
    # Un humain moyen a le milieu de son sommeil vers 03h30 locales -> offset ≈ 3.5 - sleep_mid_utc
    raw_offset = (3.5 - sleep_mid_utc) % 24.0
    if raw_offset > 12.0:
        raw_offset -= 24.0
    inferred_tz = int(round(raw_offset))
    if inferred_tz < -11:
        inferred_tz += 24
    if inferred_tz > 14:
        inferred_tz -= 24

    # Écart circulaire par rapport au fuseau revendiqué (ex: Djibouti UTC+3)
    delta_tz = abs(inferred_tz - claimed_tz_offset)
    if delta_tz > 12:
        delta_tz = 24 - delta_tz
    tz_mismatch = delta_tz >= 3 and len(dts_utc) >= 8

    # Score Bot / Automatisation (0..100)
    bot_flags: List[str] = []
    bot_score = 0
    sleep_share = best_sleep_sum / float(max(1, len(dts_utc)))
    if len(dts_utc) >= 16 and sleep_share >= 0.16:
        bot_score += 38
        bot_flags.append(f"Aucune vraie période de sommeil ({int(sleep_share*100)}% d'activité même dans le creux de 7h) -> possible compte opéré en équipe 24/7 ou bot.")

    round_mins = (minute_hist.get(0, 0) + minute_hist.get(30, 0) + minute_hist.get(15, 0) + minute_hist.get(45, 0)) / float(max(1, len(dts_utc)))
    if len(dts_utc) >= 10 and round_mins >= 0.55:
        bot_score += 32
        bot_flags.append(f"Alignement suspect sur minutes rondes (:00/:15/:30/:45 = {int(round_mins*100)}%) -> publication programmée / cron.")

    if len(dts_utc) >= 6:
        gaps = [(dts_utc[i + 1] - dts_utc[i]).total_seconds() for i in range(len(dts_utc) - 1)]
        pos_gaps = [g for g in gaps if g > 5]
        if len(pos_gaps) >= 5:
            arr_g = np.asarray(pos_gaps, dtype=np.float64)
            cv = float(np.std(arr_g) / max(1.0, float(np.mean(arr_g))))
            if cv < 0.25:
                bot_score += 30
                bot_flags.append(f"Intervalles trop réguliers (coefficient de variation {cv:.2f}) -> signature mécanique d'un bot.")

    bot_score = min(100, bot_score)

    # Heures de pic d'activité (en UTC et EAT +3)
    peak_h_utc = int(np.argmax(hour_hist))
    peak_h_eat = (peak_h_utc + 3) % 24
    sleep_start_eat = (best_sleep_start + 3) % 24
    sleep_end_eat = (sleep_end + 3) % 24

    tz_label = _TIMEZONE_REGIONS.get(inferred_tz, f"UTC{'+' if inferred_tz >= 0 else ''}{inferred_tz}")
    if tz_mismatch:
        verdict = (
            f"INCOHÉRENCE FUSEAU HORAIRE ({delta_tz}h d'écart) : sommeil détecté {sleep_start_eat:02d}h–{sleep_end_eat:02d}h EAT "
            f"({best_sleep_start:02d}h–{sleep_end:02d}h UTC) → opérateur probablement situé en {tz_label} et non UTC{'+' if claimed_tz_offset >= 0 else ''}{claimed_tz_offset}."
        )
    elif bot_score >= 55:
        verdict = f"ACTIVITÉ AUTOMATISÉE / ÉQUIPE 24/7 SUSPECTÉE (score bot {bot_score}/100) : rythme non compatible avec un individu unique."
    else:
        verdict = (
            f"Rythme cohérent avec {tz_label} : période de sommeil {best_sleep_start:02d}h–{sleep_end:02d}h UTC "
            f"({sleep_start_eat:02d}h–{sleep_end_eat:02d}h heure Djibouti), pic d'activité vers {peak_h_eat:02d}h EAT."
        )

    return {
        "total_events": len(dts_utc),
        "date_range": [dts_utc[0].isoformat(), dts_utc[-1].isoformat()],
        "heatmap_7x24_utc": heatmap,
        "hour_histogram_utc": hour_hist,
        "sleep_window_utc": f"{best_sleep_start:02d}h00 – {sleep_end:02d}h00 UTC",
        "sleep_window_eat": f"{sleep_start_eat:02d}h00 – {sleep_end_eat:02d}h00 EAT",
        "inferred_tz_offset": inferred_tz,
        "inferred_tz_label": tz_label,
        "claimed_tz_offset": claimed_tz_offset,
        "tz_delta_hours": delta_tz,
        "tz_mismatch_alert": tz_mismatch,
        "peak_hour_utc": peak_h_utc,
        "peak_hour_eat": peak_h_eat,
        "bot_score": bot_score,
        "bot_flags": bot_flags,
        "verdict": verdict,
    }


def analyze_chronobiology_sync(
    *,
    timestamps_a: Any,
    label_a: str = "Compte Avatar",
    claimed_tz_offset: int = 3,
    input_tz_offset: int = 0,
    timestamps_b: Any = None,
    label_b: str = "Compte Suspect B",
) -> Dict[str, Any]:
    """Analyse chronobiologique complète + corrélation optionnelle avec un 2e compte (détection de relais sockpuppet)."""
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

            # Compter les paires rapides (B poste 10s..15min après A ou vice-versa) et collisions exactes (<5s)
            rapid_relays = 0
            exact_collisions = 0
            for ta in dts_a:
                for tb in dts_b:
                    diff = abs((tb - ta).total_seconds())
                    if diff <= 5:
                        exact_collisions += 1
                    elif 10 <= diff <= 900:
                        rapid_relays += 1
                        break

            same_sleep = abs(res_a["inferred_tz_offset"] - res_b["inferred_tz_offset"]) <= 1
            comparison = {
                "label_b": label_b.strip()[:80],
                "events_b": len(dts_b),
                "inferred_tz_b": res_b["inferred_tz_label"],
                "sleep_window_b_eat": res_b["sleep_window_eat"],
                "rhythm_correlation_pct": rhythm_corr,
                "rapid_relays_15min": rapid_relays,
                "exact_collisions_5s": exact_collisions,
                "same_sleep_cycle": same_sleep,
                "verdict": (
                    f"FORTE CORRÉLATION HORAIRE ({rhythm_corr}%) + {rapid_relays} relais rapide(s) en <15 min (0 collision simultanée) — compatible avec un même opérateur basculant entre les 2 comptes."
                    if rhythm_corr >= 70 and exact_collisions == 0 and same_sleep
                    else f"Corrélation horaire : {rhythm_corr}% · {rapid_relays} relais rapide(s) en <15 min · Fuseau B : {res_b['inferred_tz_label']}."
                ),
            }

    return {
        "label_a": (label_a or "Compte Avatar").strip()[:80],
        "profile_a": res_a,
        "comparison_b": comparison,
        "analyzed_at": utc_now_iso(),
    }
