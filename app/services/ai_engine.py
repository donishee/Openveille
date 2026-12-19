"""
Moteur IA Hybride Souverain d'OpenVeille V6 (Phase 2).
Supporte 4 modes commutables à chaud depuis l'interface ou `.env` :
- `ollama`        : LLM 100 % local souverain sur le serveur (aucune donnée ne quitte le réseau)
- `gemini`        : API Google Gemini via SDK officiel `google-genai` (Interactions API, `store=False`)
- `openai_compat` : API compatible OpenAI (vLLM, LM Studio, Mistral API, etc.)
- `disabled`      : Désactivé avec dégradation gracieuse totale

Fournit 3 tâches analytiques structurées SDAT :
1. Analyse complète d'une dépêche (résumé 3 points, enjeux Djibouti/Corne, rubrique SDAT, cote OTAN, entités émergentes)
2. Pré-rédaction de la Note du Chef de Veille (Revue de Presse SDAT)
3. Synthèse exécutive SITREP (24h/48h)
"""

import asyncio
import json
import logging
from typing import Any, Dict, List, Literal, Optional

import httpx
from pydantic import BaseModel, Field

from app.core.config import get_settings
from app.core.security import normalize_nato_score
from app.database import get_app_setting, get_db_connection, set_app_setting, utc_now_iso

logger = logging.getLogger("openveille.ai")

AI_SETTINGS_DB_KEY = "ai_config"

SDAT_RUBRIQUES_LIST = [
    "I. SITUATION SÉCURITAIRE & OPÉRATIONS",
    "II. CORRIDOR MER ROUGE & SÉCURITÉ MARITIME",
    "III. DIPLOMATIE, IGAD & RELATIONS BILATÉRALES",
    "IV. ÉCONOMIE, PORTS & INFRASTRUCTURES STRATÉGIQUES",
    "V. VEILLE RÉGIONALE & SIGNAUX FAIBLES",
]


class ArticleAnalysisSchema(BaseModel):
    summary_bullets: List[str] = Field(
        description="3 points clés factuels et concis en français (style note de renseignement)."
    )
    strategic_stakes: str = Field(
        description="Enjeux et implications potentielles pour Djibouti, la Corne de l'Afrique ou la Mer Rouge (2-3 phrases)."
    )
    suggested_rubrique: str = Field(
        description="Rubrique SDAT la plus pertinente parmi les 5 rubriques officielles."
    )
    suggested_nato_score: str = Field(
        description="Cotation OTAN STANAG 2022 suggérée uniquement sur 2 caractères (ex: B2, C3, D4)."
    )
    sentiment_score: float = Field(
        default=0.0,
        ge=-1.0,
        le=1.0,
        description="Indice de criticité/tension géopolitique de -1.0 (critique/hostile) à +1.0 (positif/coopération).",
    )
    emergent_entities: List[str] = Field(
        default_factory=list,
        description="Jusqu'à 6 entités clés (personnalités, groupes armés, localités, navires, institutions) citées.",
    )


class ChiefNoteDraftSchema(BaseModel):
    chief_note: str = Field(
        description="Note d'orientation du Chef de Veille (4 à 6 lignes, ton institutionnel sobre SDAT, sans jargon marketing)."
    )
    key_watchpoints: List[str] = Field(
        default_factory=list,
        description="3 points de vigilance prioritaires pour les prochaines 24 heures.",
    )


class SitrepBriefSchema(BaseModel):
    executive_summary: str = Field(
        description="Synthèse exécutive de la situation régionale en français (5 à 8 lignes structurées)."
    )
    theater_highlights: List[str] = Field(
        default_factory=list,
        description="Faits saillants par théâtre d'opérations (Djibouti, Éthiopie, Somalie/Somaliland, Érythrée, Yémen/Mer Rouge)."
    )
    weak_signals_assessment: str = Field(
        description="Évaluation des signaux faibles et risques d'escalade à court terme."
    )


def get_effective_ai_config(mask_secrets: bool = False) -> Dict[str, Any]:
    """Fusionne les valeurs `.env` avec les surcharges persistées dans `app_settings`."""
    settings = get_settings()
    persisted = get_app_setting(AI_SETTINGS_DB_KEY, {}) or {}

    cfg = {
        "provider": persisted.get("provider") or settings.ai_provider or "disabled",
        "ollama_base_url": persisted.get("ollama_base_url") or settings.ollama_base_url,
        "ollama_model": persisted.get("ollama_model") or settings.ollama_model,
        "gemini_api_key": persisted.get("gemini_api_key") if "gemini_api_key" in persisted else settings.gemini_api_key,
        "gemini_model": persisted.get("gemini_model") or settings.gemini_model or "gemini-4-hydrogen",
        "openai_compat_base_url": persisted.get("openai_compat_base_url") or settings.openai_compat_base_url,
        "openai_compat_api_key": persisted.get("openai_compat_api_key") if "openai_compat_api_key" in persisted else settings.openai_compat_api_key,
        "openai_compat_model": persisted.get("openai_compat_model") or settings.openai_compat_model,
        "blocked_by_sovereign_mode": False,
    }

    from app.services.opsec import is_sovereign_strict_mode
    if is_sovereign_strict_mode() and cfg["provider"] in ("gemini", "openai_compat"):
        cfg["provider"] = "disabled"
        cfg["blocked_by_sovereign_mode"] = True

    if mask_secrets:
        out = dict(cfg)
        out["has_gemini_key"] = bool(cfg["gemini_api_key"])
        out["has_openai_key"] = bool(cfg["openai_compat_api_key"])
        out["gemini_api_key"] = "••••" + cfg["gemini_api_key"][-4:] if len(cfg["gemini_api_key"]) > 6 else ("••••" if cfg["gemini_api_key"] else "")
        out["openai_compat_api_key"] = "••••" + cfg["openai_compat_api_key"][-4:] if len(cfg["openai_compat_api_key"]) > 6 else ("••••" if cfg["openai_compat_api_key"] else "")
        return out

    return cfg


def update_ai_config(patch: Dict[str, Any]) -> Dict[str, Any]:
    """Met à jour les réglages IA persistés en base (ignore les secrets masqués '••••')."""
    current = get_app_setting(AI_SETTINGS_DB_KEY, {}) or {}
    allowed_keys = {
        "provider",
        "ollama_base_url",
        "ollama_model",
        "gemini_api_key",
        "gemini_model",
        "openai_compat_base_url",
        "openai_compat_api_key",
        "openai_compat_model",
    }
    for k, v in patch.items():
        if k not in allowed_keys or v is None:
            continue
        # Ne pas écraser une clé secrète existante si le client renvoie la version masquée
        if k in ("gemini_api_key", "openai_compat_api_key") and isinstance(v, str) and v.startswith("••••"):
            continue
        current[k] = v.strip() if isinstance(v, str) else v

    set_app_setting(AI_SETTINGS_DB_KEY, current)
    return get_effective_ai_config(mask_secrets=True)


async def _call_ollama_json(
    cfg: Dict[str, Any],
    system_prompt: str,
    user_prompt: str,
    schema_cls: type[BaseModel],
) -> BaseModel:
    base_url = (cfg["ollama_base_url"] or "http://127.0.0.1:11434").rstrip("/")
    model = cfg["ollama_model"] or "mistral:7b-instruct"
    payload = {
        "model": model,
        "stream": False,
        "format": schema_cls.model_json_schema(),
        "messages": [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_prompt},
        ],
        "options": {"temperature": 0.2},
    }
    async with httpx.AsyncClient(timeout=90.0) as client:
        resp = await client.post(f"{base_url}/api/chat", json=payload)
        resp.raise_for_status()
        data = resp.json()
        raw_text = data.get("message", {}).get("content", "").strip()
        return schema_cls.model_validate_json(raw_text)


def _call_gemini_json_sync(
    cfg: Dict[str, Any],
    system_prompt: str,
    user_prompt: str,
    schema_cls: type[BaseModel],
) -> BaseModel:
    from google import genai

    api_key = cfg.get("gemini_api_key")
    if not api_key:
        raise ValueError("Clé GEMINI_API_KEY manquante pour le fournisseur Gemini.")
    model = cfg.get("gemini_model") or "gemini-4-hydrogen"

    client = genai.Client(api_key=api_key)
    interaction = client.interactions.create(
        model=model,
        input=user_prompt,
        system_instruction=system_prompt,
        store=False,  # Zéro rétention serveur côté Google (souveraineté SDAT)
        response_format={
            "type": "text",
            "mime_type": "application/json",
            "schema": schema_cls.model_json_schema(),
        },
    )
    if not interaction.output_text:
        raise ValueError("Réponse vide renvoyée par Gemini API.")
    return schema_cls.model_validate_json(interaction.output_text)


async def _call_openai_compat_json(
    cfg: Dict[str, Any],
    system_prompt: str,
    user_prompt: str,
    schema_cls: type[BaseModel],
) -> BaseModel:
    base_url = (cfg.get("openai_compat_base_url") or "").rstrip("/")
    model = cfg.get("openai_compat_model") or ""
    api_key = cfg.get("openai_compat_api_key") or ""
    if not base_url or not model:
        raise ValueError("Configuration OpenAI-compatible incomplète (URL ou modèle manquant).")

    headers = {"Content-Type": "application/json"}
    if api_key:
        headers["Authorization"] = f"Bearer {api_key}"

    schema_hint = json.dumps(schema_cls.model_json_schema(), ensure_ascii=False)
    payload = {
        "model": model,
        "temperature": 0.2,
        "response_format": {"type": "json_object"},
        "messages": [
            {"role": "system", "content": f"{system_prompt}\nRéponds STRICTEMENT en JSON conforme à ce schéma : {schema_hint}"},
            {"role": "user", "content": user_prompt},
        ],
    }
    async with httpx.AsyncClient(timeout=60.0) as client:
        resp = await client.post(f"{base_url}/chat/completions", headers=headers, json=payload)
        resp.raise_for_status()
        raw_text = resp.json()["choices"][0]["message"]["content"].strip()
        return schema_cls.model_validate_json(raw_text)


async def run_structured_ai(
    system_prompt: str,
    user_prompt: str,
    schema_cls: type[BaseModel],
) -> BaseModel:
    """Point d'entrée unique vers le fournisseur IA hybride actif."""
    cfg = get_effective_ai_config(mask_secrets=False)
    provider = cfg["provider"]

    if provider == "disabled":
        raise RuntimeError("Le moteur IA est actuellement désactivé. Activez Ollama (local) ou une API dans les Paramètres IA.")
    if provider == "ollama":
        return await _call_ollama_json(cfg, system_prompt, user_prompt, schema_cls)
    if provider == "gemini":
        return await asyncio.to_thread(_call_gemini_json_sync, cfg, system_prompt, user_prompt, schema_cls)
    if provider == "openai_compat":
        return await _call_openai_compat_json(cfg, system_prompt, user_prompt, schema_cls)

    raise ValueError(f"Fournisseur IA inconnu : {provider}")


async def get_ai_status() -> Dict[str, Any]:
    """Vérifie l'état du fournisseur IA configuré (et liste les modèles Ollama locaux si joignable)."""
    cfg_masked = get_effective_ai_config(mask_secrets=True)
    cfg = get_effective_ai_config(mask_secrets=False)
    provider = cfg["provider"]

    status: Dict[str, Any] = {
        "provider": provider,
        "available": False,
        "sovereign_local": provider == "ollama",
        "detail": "",
        "ollama_models": [],
        "config": cfg_masked,
    }

    if provider == "disabled":
        status["detail"] = "Mode hors IA (100 % déterministe). Prêt à activer Ollama local ou API externe."
        return status

    if provider == "ollama":
        base_url = (cfg["ollama_base_url"] or "http://127.0.0.1:11434").rstrip("/")
        try:
            async with httpx.AsyncClient(timeout=4.0) as client:
                r = await client.get(f"{base_url}/api/tags")
                if r.status_code == 200:
                    models = [m.get("name") for m in r.json().get("models", []) if m.get("name")]
                    status["ollama_models"] = models
                    status["available"] = True
                    status["detail"] = f"Ollama local opérationnel ({len(models)} modèle(s) détecté(s))."
                else:
                    status["detail"] = f"Ollama a répondu HTTP {r.status_code}."
        except Exception as exc:
            status["detail"] = f"Ollama injoignable sur {base_url} ({exc})."
        return status

    if provider == "gemini":
        if cfg.get("gemini_api_key"):
            status["available"] = True
            status["detail"] = f"Gemini configuré (modèle {cfg['gemini_model']}, store=False)."
        else:
            status["detail"] = "Clé API Gemini non renseignée."
        return status

    if provider == "openai_compat":
        if cfg.get("openai_compat_base_url") and cfg.get("openai_compat_model"):
            status["available"] = True
            status["detail"] = f"API compatible OpenAI configurée ({cfg['openai_compat_model']})."
        else:
            status["detail"] = "URL ou modèle OpenAI-compatible manquant."
        return status

    return status


async def analyze_article_with_ai(article_id: int) -> Dict[str, Any]:
    """Produit une analyse SDAT structurée d'une dépêche et la persiste en base."""
    with get_db_connection() as conn:
        row = conn.execute(
            """
            SELECT id, title, title_fr, summary, content_clean, content_fr, source_name, published_at, keyword_term
            FROM articles WHERE id = ?
            """,
            (article_id,),
        ).fetchone()
    if not row:
        raise LookupError(f"Article #{article_id} introuvable.")

    title = row["title_fr"] or row["title"] or ""
    body = row["content_fr"] or row["content_clean"] or row["summary"] or ""
    source = row["source_name"] or "Presse"
    theater = row["keyword_term"] or "Corne de l'Afrique"

    system_prompt = (
        "Tu es un analyste senior de la Sous-Direction Anti-Terroriste (SDAT) de la Police Nationale de Djibouti. "
        "Analyse la dépêche OSINT de façon factuelle, neutre, rigoureuse et concise en français. "
        f"Choisis la rubrique exactement parmi : {', '.join(SDAT_RUBRIQUES_LIST)}."
    )
    user_prompt = (
        f"Théâtre : {theater}\nSource : {source}\nDate : {row['published_at']}\n"
        f"Titre : {title}\n\nTexte :\n{body[:5500]}"
    )

    result: ArticleAnalysisSchema = await run_structured_ai(system_prompt, user_prompt, ArticleAnalysisSchema)  # type: ignore

    rubrique = result.suggested_rubrique if result.suggested_rubrique in SDAT_RUBRIQUES_LIST else SDAT_RUBRIQUES_LIST[4]
    nato_code = normalize_nato_score(result.suggested_nato_score) or "C3"
    summary_text = "\n".join(f"• {b.strip()}" for b in result.summary_bullets[:4] if b.strip())
    if result.strategic_stakes:
        summary_text = f"{summary_text}\n\nEnjeux : {result.strategic_stakes.strip()}"

    now_iso = utc_now_iso()
    with get_db_connection() as conn:
        conn.execute(
            """
            UPDATE articles
            SET ai_summary = ?, ai_category = ?, ai_sentiment = ?,
                ai_rubrique_suggested = ?, ai_nato_suggested = ?, ai_analyzed_at = ?
            WHERE id = ?
            """,
            (summary_text, rubrique, float(result.sentiment_score), rubrique, nato_code, now_iso, article_id),
        )
        conn.commit()

    return {
        "article_id": article_id,
        "summary_bullets": result.summary_bullets,
        "strategic_stakes": result.strategic_stakes,
        "ai_summary": summary_text,
        "suggested_rubrique": rubrique,
        "suggested_nato_score": nato_code,
        "sentiment_score": result.sentiment_score,
        "emergent_entities": result.emergent_entities,
        "analyzed_at": now_iso,
    }


async def draft_chief_note_with_ai(articles: List[Dict[str, Any]], edition: str = "Matinée") -> Dict[str, Any]:
    """Pré-rédige la Note d'orientation du Chef de Veille à partir des dépêches retenues."""
    if not articles:
        raise ValueError("Aucune dépêche retenue dans le bulletin pour générer une note.")

    lines = []
    for idx, a in enumerate(articles[:20], 1):
        title = a.get("display_title") or a.get("title_fr") or a.get("title") or ""
        src = a.get("source_name") or "Presse"
        rub = a.get("sdat_rubrique") or ""
        note = a.get("analyst_note") or ""
        lines.append(f"{idx}. [{rub}] {title} ({src})" + (f" — Note: {note[:150]}" if note else ""))

    system_prompt = (
        "Tu es le Chef de Quart de la Cellule de Veille Stratégique SDAT (Police Nationale de Djibouti). "
        "Rédige une note d'orientation institutionnelle sobre, claire et immédiatement exploitable par la hiérarchie."
    )
    user_prompt = (
        f"Édition : {edition}\nNombre de dépêches retenues : {len(articles)}\n\n"
        f"Dépêches sélectionnées :\n" + "\n".join(lines)
    )
    result: ChiefNoteDraftSchema = await run_structured_ai(system_prompt, user_prompt, ChiefNoteDraftSchema)  # type: ignore
    return {
        "chief_note": result.chief_note.strip(),
        "key_watchpoints": result.key_watchpoints,
    }


async def generate_sitrep_brief_with_ai(sitrep_data: Dict[str, Any]) -> Dict[str, Any]:
    """Génère une synthèse exécutive SITREP structurée à partir des indicateurs et clusters actifs."""
    theaters_str = ", ".join(
        f"{t['name']}: {t.get('count_24h', 0)} dépêches" for t in sitrep_data.get("theaters_pressure", [])[:8]
    )
    clusters_lines = [
        f"- ({c.get('sources_count', 1)} sources) {c.get('title', '')}"
        for c in sitrep_data.get("clusters", [])[:8]
    ]
    alerts_lines = [
        f"- [{a.get('tag_name', 'Alerte')}] {a.get('title', '')} ({a.get('source_name', '')})"
        for a in sitrep_data.get("priority_alerts", [])[:10]
    ]
    system_prompt = (
        "Tu es officier analyste de synthèse à la SDAT (Djibouti). Rédige un SITREP clair, "
        "structuré et orienté aide à la décision sur la Corne de l'Afrique et la Mer Rouge."
    )
    user_prompt = (
        f"Fenêtre : {sitrep_data.get('period_hours', 24)}h\n"
        f"Pression théâtres : {theaters_str}\n\n"
        f"Événements multi-sources :\n" + ("\n".join(clusters_lines) or "Aucun cluster majeur") + "\n\n"
        f"Alertes prioritaires :\n" + ("\n".join(alerts_lines) or "Aucune alerte critique")
    )
    result: SitrepBriefSchema = await run_structured_ai(system_prompt, user_prompt, SitrepBriefSchema)  # type: ignore
    return result.model_dump()
