"""
Moteur d'Interrogation en Langage Naturel des Archives (RAG Souverain — V6.1).
- Recherche hybride sur l'ensemble des archives SQLite :
  1. Expansion lexicale & entités + FTS5 BM25 (FR / EN / AR / AM / SO).
  2. Ré-ordonnancement sémantique optionnel par cosinus d'embeddings locaux (Ollama `/api/embeddings`)
     lorsqu'un moteur d'embeddings local est disponible (stocké dans `article_embeddings`).
- Synthèse strictement sourcée avec citations cliquables `[#ID]` :
  - Si l'IA Hybride (Ollama / Gemini `store=False` / OpenAI-compat) est active : synthèse analytique SDAT.
  - Si l'IA est désactivée ou indisponible : synthèse extractive déterministe instantanée (zéro échec).
"""

from __future__ import annotations

import json
import logging
import math
import re
import time
from typing import Any, Dict, List, Optional, Tuple

import httpx
from pydantic import BaseModel, Field

from app.database import get_db_connection, sanitize_fts_query, utc_now_iso, utc_offset_iso
from app.services.ai_engine import get_effective_ai_config, run_structured_ai


class ArchiveRagOutput(BaseModel):
    answer: str = Field(..., description="Synthèse analytique en français sourcée avec références [#ID]")
    key_points: List[str] = Field(default_factory=list, description="3 à 5 points clés sourcés [#ID]")

logger = logging.getLogger("openveille.rag")

STOPWORDS = {
    "les", "des", "une", "dans", "pour", "avec", "sur", "par", "est", "sont", "que", "qui",
    "quoi", "quel", "quels", "quelle", "quelles", "comment", "pourquoi", "quand", "depuis",
    "entre", "vers", "chez", "sous", "sans", "plus", "tout", "tous", "toute", "toutes",
    "dernier", "derniers", "derniere", "dernieres", "jours", "semaine", "mois", "ont", "ete",
    "fait", "etre", "avoir", "cette", "ces", "cet", "aux", "du", "de", "la", "le", "un", "et",
    "the", "and", "for", "with", "what", "which", "who", "how", "when", "where", "from", "have",
    "has", "had", "about", "last", "days", "recent", "were", "was", "are", "incidents", "articles",
}


def _extract_query_terms(question: str) -> List[str]:
    tokens = re.findall(r"[\w\u00C0-\u024F\u0600-\u06FF\u1200-\u137F]{3,}", question or "", re.UNICODE)
    terms: List[str] = []
    seen = set()
    for t in tokens:
        low = t.lower()
        if low in STOPWORDS or low in seen:
            continue
        seen.add(low)
        terms.append(t)
    return terms[:10]


def _cosine_similarity(a: List[float], b: List[float]) -> float:
    if not a or not b or len(a) != len(b):
        return 0.0
    dot = sum(x * y for x, y in zip(a, b))
    na = math.sqrt(sum(x * x for x in a))
    nb = math.sqrt(sum(y * y for y in b))
    if na == 0.0 or nb == 0.0:
        return 0.0
    return dot / (na * nb)


_EMBEDDING_FAIL_UNTIL: float = 0.0


async def _try_ollama_embedding(text: str, base_url: str) -> Optional[List[float]]:
    """Tente un embedding souverain local via Ollama avec cache d'échec 5 min (zéro latence si absent)."""
    global _EMBEDDING_FAIL_UNTIL
    if time.monotonic() < _EMBEDDING_FAIL_UNTIL:
        return None
    try:
        async with httpx.AsyncClient(timeout=httpx.Timeout(2.5)) as client:
            resp = await client.post(
                f"{base_url.rstrip('/')}/api/embeddings",
                json={"model": "nomic-embed-text", "prompt": text[:1500]},
            )
            if resp.status_code == 200:
                vec = resp.json().get("embedding")
                if isinstance(vec, list) and len(vec) >= 16:
                    return [float(x) for x in vec]
    except Exception:
        pass
    _EMBEDDING_FAIL_UNTIL = time.monotonic() + 300.0
    return None


def _retrieve_candidates(question: str, days: int = 30, limit: int = 18) -> List[Dict[str, Any]]:
    terms = _extract_query_terms(question)
    cutoff = utc_offset_iso(days=days) if days > 0 else "1970-01-01T00:00:00+00:00"

    candidates: Dict[int, Dict[str, Any]] = {}

    with get_db_connection() as conn:
        # 1. Recherche FTS5 BM25 (OR entre les termes significatifs pour un fort rappel)
        if terms:
            fts_raw = " OR ".join(terms)
            fts_q = sanitize_fts_query(fts_raw)
            if fts_q:
                try:
                    rows = conn.execute(
                        """
                        SELECT a.id, a.title, a.title_fr, a.summary, a.content_clean, a.content_fr,
                               a.source_name, a.published_at, a.engine, a.reliability_score,
                               a.analyst_note, a.detected_entities_json, a.geo_mentions_json,
                               bm25(articles_fts) AS rank_score
                        FROM articles a
                        JOIN articles_fts ON articles_fts.rowid = a.id
                        WHERE articles_fts MATCH ?
                          AND a.published_at >= ?
                        ORDER BY rank_score ASC, a.published_at DESC
                        LIMIT ?
                        """,
                        (fts_q, cutoff, limit),
                    ).fetchall()
                    for idx, r in enumerate(rows):
                        d = dict(r)
                        d["_score"] = max(1.0, 20.0 - idx)
                        candidates[d["id"]] = d
                except Exception as exc:
                    logger.debug(f"FTS5 RAG fallback LIKE ({exc})")

        # 2. Complément par correspondance directe sur entités/lieux/titre si peu de résultats FTS5
        if len(candidates) < 6:
            rows = conn.execute(
                """
                SELECT a.id, a.title, a.title_fr, a.summary, a.content_clean, a.content_fr,
                       a.source_name, a.published_at, a.engine, a.reliability_score,
                       a.analyst_note, a.detected_entities_json, a.geo_mentions_json
                FROM articles a
                WHERE a.published_at >= ?
                ORDER BY a.published_at DESC
                LIMIT 120
                """,
                (cutoff,),
            ).fetchall()
            low_terms = [t.lower() for t in terms]
            for r in rows:
                if r["id"] in candidates:
                    continue
                hay = f"{r['title'] or ''} {r['title_fr'] or ''} {r['summary'] or ''} {r['analyst_note'] or ''} {r['detected_entities_json'] or ''} {r['geo_mentions_json'] or ''}".lower()
                hits = sum(1 for t in low_terms if t in hay)
                if hits > 0 or not low_terms:
                    d = dict(r)
                    note_boost = 1.5 if (r["analyst_note"] and any(t in r["analyst_note"].lower() for t in low_terms)) else 0.0
                    d["_score"] = float(hits * 3 + 0.5 + note_boost)
                    candidates[d["id"]] = d

    ranked = sorted(candidates.values(), key=lambda x: (-x["_score"], x.get("published_at") or ""), reverse=False)
    ranked.sort(key=lambda x: -x["_score"])
    return ranked[:limit]


def _retrieve_related_case_notes(question: str, limit: int = 4) -> List[Dict[str, Any]]:
    """Retrouve les notes internes de Dossiers d'Enquête SDAT pertinentes pour la question."""
    terms = [t.lower() for t in _extract_query_terms(question)]
    if not terms:
        return []
    with get_db_connection() as conn:
        rows = conn.execute(
            """
            SELECT cn.id, cn.author, cn.content, cn.created_at, cf.code_ref, cf.title AS case_title
            FROM case_notes cn
            JOIN case_files cf ON cf.id = cn.case_id
            ORDER BY cn.created_at DESC
            LIMIT 120
            """
        ).fetchall()
    scored = []
    for r in rows:
        hay = f"{r['case_title']} {r['content']}".lower()
        hits = sum(1 for t in terms if t in hay)
        if hits > 0:
            scored.append((hits, dict(r)))
    scored.sort(key=lambda x: -x[0])
    return [item for _, item in scored[:limit]]


async def query_archives_rag(question: str, days: int = 30, max_sources: int = 8) -> Dict[str, Any]:
    """Répond à une question analytique en français sur la base d'archives internes avec citations [#ID]."""
    clean_q = (question or "").strip()
    if len(clean_q) < 3:
        raise ValueError("Question trop courte (3 caractères minimum).")

    candidates = _retrieve_candidates(clean_q, days=days, limit=18)
    if not candidates:
        return {
            "question": clean_q,
            "days": days,
            "mode": "extractive",
            "provider": "none",
            "answer": "Aucune dépêche correspondante n'a été trouvée dans vos archives sur cette période. Essayez d'élargir la fenêtre temporelle (ex. 90 jours) ou de préciser un lieu/acteur.",
            "key_points": [],
            "citations": [],
        }

    cfg = get_effective_ai_config()
    used_embeddings = False

    # Ré-ordonnancement sémantique optionnel si Ollama local est actif avec nomic-embed-text
    if cfg.get("provider") == "ollama" and cfg.get("ollama_base_url"):
        q_vec = await _try_ollama_embedding(clean_q, cfg["ollama_base_url"])
        if q_vec:
            used_embeddings = True
            with get_db_connection() as conn:
                emb_rows = {
                    r["article_id"]: json.loads(r["vector_json"])
                    for r in conn.execute(
                        f"SELECT article_id, vector_json FROM article_embeddings WHERE article_id IN ({','.join('?' for _ in candidates)})",
                        [c["id"] for c in candidates],
                    ).fetchall()
                }
            for c in candidates:
                vec = emb_rows.get(c["id"])
                if vec is None:
                    doc_txt = f"{c.get('title_fr') or c['title']} {(c.get('content_fr') or c.get('summary') or '')[:600]}"
                    vec = await _try_ollama_embedding(doc_txt, cfg["ollama_base_url"])
                    if vec:
                        with get_db_connection() as conn:
                            conn.execute(
                                "INSERT OR REPLACE INTO article_embeddings (article_id, model, vector_json, updated_at) VALUES (?, 'nomic-embed-text', ?, ?)",
                                (c["id"], json.dumps(vec), utc_now_iso()),
                            )
                            conn.commit()
                if vec:
                    sim = _cosine_similarity(q_vec, vec)
                    c["_score"] = c["_score"] + sim * 25.0
            candidates.sort(key=lambda x: -x["_score"])

    selected = candidates[:max_sources]
    related_case_notes = _retrieve_related_case_notes(clean_q, limit=4)
    citations = []
    for c in selected:
        title = c.get("title_fr") or c["title"]
        note_prefix = f"[Note SDAT : {c['analyst_note']}] " if (c.get("analyst_note") or "").strip() else ""
        snippet = (note_prefix + (c.get("content_fr") or c.get("content_clean") or c.get("summary") or ""))[:380].strip()
        citations.append({
            "id": c["id"],
            "title": title,
            "source_name": c["source_name"],
            "published_at": c["published_at"],
            "engine": c["engine"],
            "reliability_score": c.get("reliability_score") or "",
            "snippet": snippet,
        })

    # Tentative de synthèse par le moteur IA hybride si activé (Ollama / Gemini store=False / OpenAI-compat)
    if cfg.get("provider") != "disabled":
        context_blocks = []
        for cit in citations:
            nato = f" [OTAN {cit['reliability_score']}]" if cit["reliability_score"] else ""
            context_blocks.append(
                f"[#{cit['id']}] ({cit['published_at'][:10]} • {cit['source_name']}{nato}) {cit['title']}\n{cit['snippet']}"
            )
        if related_case_notes:
            for cn in related_case_notes:
                context_blocks.append(
                    f"[DOSSIER {cn['code_ref']} — {cn['case_title']} • {cn['author']}] {cn['content'][:300]}"
                )
        sys_prompt = (
            "Tu es un analyste senior de la SDAT (Police Nationale de Djibouti). "
            "Réponds UNIQUEMENT à partir des dépêches d'archives internes fournies. "
            "Cite systématiquement les références exactes sous la forme [#ID] pour chaque fait avancé. "
            "Ne fabrique jamais d'information absente des sources."
        )
        user_prompt = (
            f"QUESTION ANALYSTE : {clean_q}\n\n"
            "ARCHIVES INTERNES DISPONIBLES :\n" + "\n\n".join(context_blocks)
        )
        try:
            ai_res = await run_structured_ai(sys_prompt, user_prompt, ArchiveRagOutput)
            if ai_res and ai_res.answer:
                return {
                    "question": clean_q,
                    "days": days,
                    "mode": "hybrid_ai_embeddings" if used_embeddings else "hybrid_ai_bm25",
                    "provider": cfg.get("provider"),
                    "answer": ai_res.answer,
                    "key_points": ai_res.key_points or [],
                    "citations": citations,
                }
        except Exception as exc:
            logger.warning(f"Synthèse IA RAG indisponible ({exc}), repli sur synthèse extractive sourcée.")

    # Repli souverain 100 % déterministe (fonctionne même sans IA)
    key_points = []
    for cit in citations[:5]:
        date_short = (cit["published_at"] or "")[:10]
        nato = f" (OTAN {cit['reliability_score']})" if cit["reliability_score"] else ""
        key_points.append(f"[{date_short}] {cit['source_name']}{nato} : {cit['title']} [#{cit['id']}]")

    answer = (
        f"Synthèse extractive souveraine basée sur {len(citations)} dépêche(s) pertinente(s) retrouvée(s) "
        f"dans vos archives sur les {days} derniers jours pour « {clean_q} ».\n"
        f"Source la plus récente : {citations[0]['source_name']} ({citations[0]['published_at'][:10]}) — « {citations[0]['title']} » [#{citations[0]['id']}].\n"
        "Activez Ollama local ou Gemini (store=False) dans l'onglet IA pour obtenir une rédaction analytique complète à partir de ces mêmes sources."
    )

    return {
        "question": clean_q,
        "days": days,
        "mode": "extractive",
        "provider": "disabled",
        "answer": answer,
        "key_points": key_points,
        "citations": citations,
    }
