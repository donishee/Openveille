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
import math
import re
from typing import Any, Dict, List, Literal, Optional, Tuple

import httpx
from pydantic import BaseModel, Field, ValidationError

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


def _estimate_tokens(chars: int) -> int:
    if chars <= 0:
        return 0
    return int(math.ceil(chars / 3.8))


async def _call_ollama_json_with_usage(
    cfg: Dict[str, Any],
    system_prompt: str,
    user_prompt: str,
    schema_cls: type[BaseModel],
    timeout_seconds: Optional[float] = None,
) -> Tuple[BaseModel, Dict[str, Any]]:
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
    timeout = float(timeout_seconds) if timeout_seconds is not None else 90.0
    async with httpx.AsyncClient(timeout=timeout) as client:
        resp = await client.post(f"{base_url}/api/chat", json=payload)
        resp.raise_for_status()
        data = resp.json()
        raw_text = data.get("message", {}).get("content", "").strip()
        parsed = _validate_structured_json(raw_text, schema_cls)

        in_tok = data.get("prompt_eval_count")
        out_tok = data.get("eval_count")
        input_tokens = int(in_tok) if isinstance(in_tok, (int, float)) and in_tok > 0 else _estimate_tokens(len(system_prompt) + len(user_prompt))
        output_tokens = int(out_tok) if isinstance(out_tok, (int, float)) and out_tok > 0 else _estimate_tokens(len(raw_text))
        usage_meta = {
            "provider": "ollama",
            "model": model,
            "input_tokens": input_tokens,
            "output_tokens": output_tokens,
            "repair_attempts": 0,
        }
        return parsed, usage_meta


async def _call_ollama_json(
    cfg: Dict[str, Any],
    system_prompt: str,
    user_prompt: str,
    schema_cls: type[BaseModel],
    timeout_seconds: Optional[float] = None,
) -> BaseModel:
    parsed, _ = await _call_ollama_json_with_usage(cfg, system_prompt, user_prompt, schema_cls, timeout_seconds=timeout_seconds)
    return parsed


def _call_gemini_json_sync_with_usage(
    cfg: Dict[str, Any],
    system_prompt: str,
    user_prompt: str,
    schema_cls: type[BaseModel],
) -> Tuple[BaseModel, Dict[str, Any]]:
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
    parsed = schema_cls.model_validate_json(interaction.output_text)

    usage_obj = getattr(interaction, "usage", None) or getattr(interaction, "usage_metadata", None)
    in_tok = None
    out_tok = None
    if isinstance(usage_obj, dict):
        in_tok = usage_obj.get("total_input_tokens") or usage_obj.get("input_tokens") or usage_obj.get("prompt_token_count")
        out_tok = usage_obj.get("total_output_tokens") or usage_obj.get("output_tokens") or usage_obj.get("candidates_token_count")
    elif usage_obj is not None:
        in_tok = getattr(usage_obj, "total_input_tokens", None) or getattr(usage_obj, "input_tokens", None) or getattr(usage_obj, "prompt_token_count", None)
        out_tok = getattr(usage_obj, "total_output_tokens", None) or getattr(usage_obj, "output_tokens", None) or getattr(usage_obj, "candidates_token_count", None)

    input_tokens = int(in_tok) if isinstance(in_tok, (int, float)) and in_tok > 0 else _estimate_tokens(len(system_prompt) + len(user_prompt))
    output_tokens = int(out_tok) if isinstance(out_tok, (int, float)) and out_tok > 0 else _estimate_tokens(len(interaction.output_text))
    usage_meta = {
        "provider": "gemini",
        "model": model,
        "input_tokens": input_tokens,
        "output_tokens": output_tokens,
        "repair_attempts": 0,
    }
    return parsed, usage_meta


def _call_gemini_json_sync(
    cfg: Dict[str, Any],
    system_prompt: str,
    user_prompt: str,
    schema_cls: type[BaseModel],
) -> BaseModel:
    parsed, _ = _call_gemini_json_sync_with_usage(cfg, system_prompt, user_prompt, schema_cls)
    return parsed


def _normalize_openai_base_url(raw_url: str) -> str:
    """Normalise une Base URL OpenAI-compatible (ex: Mammouth.ai, vLLM, Mistral)."""
    url = (raw_url or "").strip().rstrip("/")
    if not url:
        return ""
    for suffix in ("/chat/completions", "/completions", "/models"):
        if url.lower().endswith(suffix):
            url = url[: -len(suffix)].rstrip("/")
    if url.lower() == "https://api.mammouth.ai":
        url = "https://api.mammouth.ai/v1"
    return url


_THINK_BLOCK_RE = re.compile(r"<think>.*?</think>", re.IGNORECASE | re.DOTALL)


def _extract_json_payload(raw_text: str) -> str:
    """Extrait proprement un objet JSON même précédé d'un bloc <think>...</think> ou entouré de ```json ... ```."""
    txt = _THINK_BLOCK_RE.sub("", (raw_text or "")).strip()
    if not txt:
        return txt
    if txt.startswith("```"):
        lines = txt.splitlines()
        if lines and lines[0].lstrip().startswith("```"):
            lines = lines[1:]
        if lines and lines[-1].strip().startswith("```"):
            lines = lines[:-1]
        txt = "\n".join(lines).strip()
    if txt.startswith("{") and txt.endswith("}"):
        return txt
    start = txt.find("{")
    end = txt.rfind("}")
    if start != -1 and end > start:
        return txt[start : end + 1].strip()
    return txt


def _build_flat_json_template(schema_cls: type[BaseModel]) -> str:
    """
    Génère un gabarit JSON plat concret (sans métadonnées JSON Schema 'properties'/'type'/'required')
    en résolvant récursivement $defs, $ref, items, anyOf/oneOf/Optional[...] et Literal/enum,
    afin d'éviter que les modèles DeepSeek/Mistral/Claude ne recopient la structure du schéma.
    """
    schema = schema_cls.model_json_schema()
    defs = schema.get("$defs") or schema.get("definitions") or {}

    def _resolve_ref(ref: str) -> Dict[str, Any]:
        if isinstance(ref, str) and ref.startswith("#/"):
            node: Any = schema
            for part in ref[2:].split("/"):
                if isinstance(node, dict) and part in node:
                    node = node[part]
                else:
                    return {}
            return node if isinstance(node, dict) else {}
        return defs.get(ref, {}) if isinstance(ref, str) else {}

    def _build_node(
        node: Dict[str, Any],
        fallback_name: str = "valeur",
        visited: Optional[set[str]] = None,
    ) -> Any:
        if visited is None:
            visited = set()
        if not isinstance(node, dict):
            return f"<{fallback_name}>"

        if "$ref" in node:
            ref = str(node["$ref"])
            if ref in visited:
                return {}
            target = _resolve_ref(ref)
            merged = {k: v for k, v in node.items() if k != "$ref"}
            return _build_node({**target, **merged}, fallback_name=fallback_name, visited=visited | {ref})

        for union_key in ("anyOf", "oneOf"):
            branches = node.get(union_key)
            if isinstance(branches, list) and branches:
                non_null = [b for b in branches if isinstance(b, dict) and b.get("type") != "null"]
                chosen = non_null[0] if non_null else branches[0]
                merged = {k: v for k, v in node.items() if k != union_key}
                return _build_node({**chosen, **merged}, fallback_name=fallback_name, visited=visited)

        if "const" in node:
            return node["const"]

        if "enum" in node and isinstance(node["enum"], list) and node["enum"]:
            return node["enum"][0]

        ftype = node.get("type")
        desc = str(node.get("description") or node.get("title") or fallback_name)

        if ftype == "object" or "properties" in node:
            props = node.get("properties") or {}
            return {
                k: _build_node(v, fallback_name=k, visited=visited)
                for k, v in props.items()
            }

        if ftype == "array":
            items = node.get("items")
            if isinstance(items, dict):
                return [_build_node(items, fallback_name=desc, visited=visited)]
            return [f"<{desc}>"]

        if ftype == "integer":
            return 0
        if ftype == "number":
            return 0.0
        if ftype == "boolean":
            return False

        return f"<{desc}>"

    root_template = _build_node(schema, fallback_name="root", visited=set())
    if not isinstance(root_template, dict):
        root_template = {}
    return json.dumps(root_template, ensure_ascii=False, indent=2)


def _validate_structured_json(raw_text: str, schema_cls: type[BaseModel]) -> BaseModel:
    """Parse et valide un JSON LLM en déballant proprement d'éventuels conteneurs parasites."""
    cleaned = _extract_json_payload(raw_text)
    parsed = json.loads(cleaned)
    expected_keys = set(schema_cls.model_fields.keys())

    if isinstance(parsed, dict) and not (expected_keys & set(parsed.keys())):
        # Si le modèle a enveloppé la réponse dans {"data": {...}}, {"result": {...}} ou {"properties": {...}}
        for wrapper_key in ("data", "result", "output", "response", "properties"):
            inner = parsed.get(wrapper_key)
            if isinstance(inner, dict) and (expected_keys & set(inner.keys())):
                # Vérifier que ce n'est pas juste une recopie du schéma ({"type": "string", "description": ...})
                if not all(isinstance(v, dict) and "type" in v for v in inner.values()):
                    parsed = inner
                    break

    return schema_cls.model_validate(parsed)


async def _call_openai_compat_json_with_usage(
    cfg: Dict[str, Any],
    system_prompt: str,
    user_prompt: str,
    schema_cls: type[BaseModel],
    timeout_seconds: Optional[float] = None,
) -> Tuple[BaseModel, Dict[str, Any]]:
    base_url = _normalize_openai_base_url(cfg.get("openai_compat_base_url") or "")
    model = (cfg.get("openai_compat_model") or "").strip()
    api_key = (cfg.get("openai_compat_api_key") or "").strip()
    if not base_url or not model:
        raise ValueError("Configuration OpenAI-compatible incomplète (URL ou modèle manquant).")

    headers = {"Content-Type": "application/json"}
    if api_key:
        headers["Authorization"] = f"Bearer {api_key}"

    flat_template = _build_flat_json_template(schema_cls)
    required_keys_str = ", ".join(schema_cls.model_fields.keys())
    messages = [
        {
            "role": "system",
            "content": (
                f"{system_prompt}\n\n"
                f"FORMAT DE SORTIE OBLIGATOIRE : réponds UNIQUEMENT par un objet JSON valide contenant exactement "
                f"les clés suivantes remplies avec ton analyse en français ({required_keys_str}). "
                f"Ne renvoie JAMAIS de schéma JSON (interdiction absolue des clés 'properties', 'required', 'title', 'type'), "
                f"ni de balises Markdown :\n{flat_template}"
            ),
        },
        {"role": "user", "content": user_prompt},
    ]

    settings = get_settings()
    timeout = float(timeout_seconds) if timeout_seconds is not None else 60.0
    client_kwargs: Dict[str, Any] = {"timeout": timeout}
    if (settings.outbound_http_proxy or "").strip():
        client_kwargs["proxy"] = settings.outbound_http_proxy.strip()

    async def _post_chat(client: httpx.AsyncClient, msgs: List[Dict[str, str]]) -> Tuple[str, int, int]:
        payload: Dict[str, Any] = {
            "model": model,
            "temperature": 0.2,
            "response_format": {"type": "json_object"},
            "messages": msgs,
        }
        resp = await client.post(f"{base_url}/chat/completions", headers=headers, json=payload)

        # Repli automatique si le modèle refuse `response_format` ou `temperature` en HTTP 400/422
        if resp.status_code in (400, 422):
            err_body = (resp.text or "").lower()
            fallback_payload: Dict[str, Any] = {"model": model, "messages": msgs}
            if "temperature" not in err_body:
                fallback_payload["temperature"] = 0.2
            if "response_format" in err_body or "json_object" in err_body or "temperature" in err_body:
                resp = await client.post(f"{base_url}/chat/completions", headers=headers, json=fallback_payload)

        if resp.status_code in (401, 403):
            raise RuntimeError(f"Clé API refusée par le fournisseur ({resp.status_code}). Vérifiez votre clé dans Moteur IA.")
        if resp.status_code == 402:
            raise RuntimeError("Crédits API insuffisants sur votre compte fournisseur (HTTP 402).")
        if resp.status_code == 404:
            raise RuntimeError(f"Endpoint ou modèle '{model}' introuvable sur {base_url} (HTTP 404).")
        if resp.status_code == 429:
            raise RuntimeError("Quota / limite de requêtes atteinte chez le fournisseur IA (HTTP 429).")
        resp.raise_for_status()

        data = resp.json()
        choices = data.get("choices") or []
        if not choices:
            raise ValueError("Réponse vide renvoyée par l'API OpenAI-compatible.")
        content = choices[0].get("message", {}).get("content", "")
        if isinstance(content, list):
            content = "".join(
                part.get("text", "") if isinstance(part, dict) else str(part) for part in content
            )
        content_str = str(content)

        usage = data.get("usage") if isinstance(data, dict) else None
        prompt_chars = sum(len(str(m.get("content", ""))) for m in msgs)
        raw_pt = usage.get("prompt_tokens") if isinstance(usage, dict) else None
        raw_ct = usage.get("completion_tokens") if isinstance(usage, dict) else None
        if raw_pt is None and isinstance(usage, dict):
            raw_pt = usage.get("input_tokens")
        if raw_ct is None and isinstance(usage, dict):
            raw_ct = usage.get("output_tokens")

        pt = int(raw_pt) if isinstance(raw_pt, (int, float)) and raw_pt > 0 else _estimate_tokens(prompt_chars)
        ct = int(raw_ct) if isinstance(raw_ct, (int, float)) and raw_ct > 0 else _estimate_tokens(len(content_str))
        return content_str, pt, ct

    async with httpx.AsyncClient(**client_kwargs) as client:
        raw_content, pt1, ct1 = await _post_chat(client, messages)
        try:
            parsed = _validate_structured_json(raw_content, schema_cls)
            return parsed, {
                "provider": "openai_compat",
                "model": model,
                "input_tokens": pt1,
                "output_tokens": ct1,
                "repair_attempts": 0,
            }
        except (ValidationError, json.JSONDecodeError, ValueError) as first_err:
            # 1 tentative d'auto-réparation ciblée si le modèle a renvoyé un schéma ou un JSON mal formé
            logger.warning(f"Auto-réparation JSON OpenAI-compat ({model}) après 1re tentative invalide: {first_err}")
            repair_messages = messages + [
                {"role": "assistant", "content": raw_content[:2000]},
                {
                    "role": "user",
                    "content": (
                        f"Erreur de format : tu dois renvoyer un objet JSON plat contenant directement "
                        f"les valeurs réelles pour les clés : {required_keys_str} "
                        f"(sans 'properties' ni schéma JSON). Réponds uniquement avec le JSON corrigé."
                    ),
                },
            ]
            repaired_content, pt2, ct2 = await _post_chat(client, repair_messages)
            parsed = _validate_structured_json(repaired_content, schema_cls)
            return parsed, {
                "provider": "openai_compat",
                "model": model,
                "input_tokens": pt1 + pt2,
                "output_tokens": ct1 + ct2,
                "repair_attempts": 1,
            }


async def _call_openai_compat_json(
    cfg: Dict[str, Any],
    system_prompt: str,
    user_prompt: str,
    schema_cls: type[BaseModel],
    timeout_seconds: Optional[float] = None,
) -> BaseModel:
    parsed, _ = await _call_openai_compat_json_with_usage(
        cfg, system_prompt, user_prompt, schema_cls, timeout_seconds=timeout_seconds
    )
    return parsed


async def run_structured_ai_with_usage(
    system_prompt: str,
    user_prompt: str,
    schema_cls: type[BaseModel],
    timeout_seconds: Optional[float] = None,
) -> Tuple[BaseModel, Dict[str, Any]]:
    """Point d'entrée structuré retournant (modèle_validé, usage_meta) pour comptabilité tokens."""
    cfg = get_effective_ai_config(mask_secrets=False)
    provider = cfg["provider"]

    if provider == "disabled":
        if cfg.get("blocked_by_sovereign_mode"):
            raise RuntimeError(
                "API IA externe bloquée par le Mode Souverain Strict (Cyber → OPSEC). Utilisez Ollama local ou désactivez ce verrou."
            )
        raise RuntimeError("Le moteur IA est actuellement désactivé. Activez Ollama (local) ou une API dans Moteur IA.")
    if provider == "ollama":
        return await _call_ollama_json_with_usage(cfg, system_prompt, user_prompt, schema_cls, timeout_seconds=timeout_seconds)
    if provider == "gemini":
        return await asyncio.to_thread(_call_gemini_json_sync_with_usage, cfg, system_prompt, user_prompt, schema_cls)
    if provider == "openai_compat":
        return await _call_openai_compat_json_with_usage(cfg, system_prompt, user_prompt, schema_cls, timeout_seconds=timeout_seconds)

    raise ValueError(f"Fournisseur IA inconnu : {provider}")


async def run_structured_ai(
    system_prompt: str,
    user_prompt: str,
    schema_cls: type[BaseModel],
    timeout_seconds: Optional[float] = None,
) -> BaseModel:
    """Point d'entrée unique vers le fournisseur IA hybride actif."""
    cfg = get_effective_ai_config(mask_secrets=False)
    provider = cfg["provider"]

    if provider == "disabled":
        if cfg.get("blocked_by_sovereign_mode"):
            raise RuntimeError(
                "API IA externe bloquée par le Mode Souverain Strict (Cyber → OPSEC). Utilisez Ollama local ou désactivez ce verrou."
            )
        raise RuntimeError("Le moteur IA est actuellement désactivé. Activez Ollama (local) ou une API dans Moteur IA.")
    if provider == "ollama":
        return await _call_ollama_json(cfg, system_prompt, user_prompt, schema_cls, timeout_seconds=timeout_seconds)
    if provider == "gemini":
        return await asyncio.to_thread(_call_gemini_json_sync, cfg, system_prompt, user_prompt, schema_cls)
    if provider == "openai_compat":
        return await _call_openai_compat_json(cfg, system_prompt, user_prompt, schema_cls, timeout_seconds=timeout_seconds)

    raise ValueError(f"Fournisseur IA inconnu : {provider}")


async def get_ai_status() -> Dict[str, Any]:
    """Vérifie l'état du fournisseur IA configuré (et liste les modèles Ollama / OpenAI-compatibles)."""
    cfg_masked = get_effective_ai_config(mask_secrets=True)
    cfg = get_effective_ai_config(mask_secrets=False)
    provider = cfg["provider"]

    status: Dict[str, Any] = {
        "provider": provider,
        "available": False,
        "sovereign_local": provider == "ollama",
        "detail": "",
        "ollama_models": [],
        "openai_models": [],
        "config": cfg_masked,
    }

    if provider == "disabled":
        if cfg.get("blocked_by_sovereign_mode"):
            status["detail"] = "API IA externe bloquée par le Mode Souverain Strict (Cyber → OPSEC)."
        else:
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
        base_url = _normalize_openai_base_url(cfg.get("openai_compat_base_url") or "")
        model = (cfg.get("openai_compat_model") or "").strip()
        api_key = (cfg.get("openai_compat_api_key") or "").strip()
        if not base_url or not model:
            status["detail"] = "URL de base (/v1) ou nom du modèle manquant."
            return status

        headers = {"Accept": "application/json"}
        if api_key:
            headers["Authorization"] = f"Bearer {api_key}"

        settings = get_settings()
        client_kwargs: Dict[str, Any] = {"timeout": 6.0}
        if (settings.outbound_http_proxy or "").strip():
            client_kwargs["proxy"] = settings.outbound_http_proxy.strip()

        try:
            async with httpx.AsyncClient(**client_kwargs) as client:
                r = await client.get(f"{base_url}/models", headers=headers)
            if r.status_code == 200:
                payload = r.json()
                raw_models = payload.get("data", []) if isinstance(payload, dict) else []
                models = sorted(
                    {
                        str(m.get("id")).strip()
                        for m in raw_models
                        if isinstance(m, dict) and m.get("id")
                    }
                )
                status["openai_models"] = models
                status["available"] = True
                if models and model not in models and model not in ("mammouth-recommended", "mammouth", "claude"):
                    status["detail"] = (
                        f"Connexion réussie ({len(models)} modèle(s) détecté(s)), "
                        f"mais vérifiez l'identifiant « {model} » dans la liste."
                    )
                else:
                    status["detail"] = f"Connexion vérifiée — modèle actif : {model} ({len(models)} modèle(s) disponibles)."
            elif r.status_code in (401, 403):
                status["available"] = False
                status["detail"] = f"Clé API refusée (HTTP {r.status_code}) — vérifiez votre clé sur {base_url}."
            elif r.status_code in (404, 405):
                status["available"] = True
                status["detail"] = f"API compatible OpenAI configurée ({model}) — endpoint /models non exposé."
            else:
                status["available"] = False
                status["detail"] = f"L'API a répondu HTTP {r.status_code} sur {base_url}/models."
        except Exception as exc:
            status["available"] = False
            status["detail"] = f"Serveur API injoignable sur {base_url} ({exc})."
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
