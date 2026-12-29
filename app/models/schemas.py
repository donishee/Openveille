"""
Schémas Pydantic V2 stricts pour OpenVeille V6.
Corrige :
- Préservation des apostrophes françaises dans les mots-clés ('Corne de l'Afrique')
- Validation hexadécimale stricte des couleurs (#RRGGBB)
- Normalisation STANAG 2022 des cotations OTAN ('A1'..'F6')
- Mises à jour partielles sans écrasement (`Optional[...] = None`)
- Validation JSON stricte sur les règles et vues sauvegardées
"""

import json
import re
from typing import Any, Dict, List, Literal, Optional

from pydantic import BaseModel, Field, field_validator

from app.core.security import normalize_nato_score, sanitize_hex_color, sanitize_safe_href


class KeywordCreate(BaseModel):
    term: str = Field(..., min_length=2, max_length=100)
    category: str = Field(default="Géopolitique", max_length=60)
    color: str = Field(default="#3b82f6")
    language: str = Field(default="all", max_length=10)
    folder_id: Optional[int] = None

    @field_validator("term")
    @classmethod
    def clean_term(cls, v: str) -> str:
        # Préserve les apostrophes et tirets (ex: "Corne de l'Afrique", "Al-Shabaab / Terrorisme")
        cleaned = re.sub(r'[<>"\\;]', "", v).strip()
        if len(cleaned) < 2:
            raise ValueError("Le mot-clé doit contenir au moins 2 caractères valides.")
        return cleaned

    @field_validator("color")
    @classmethod
    def clean_color(cls, v: str) -> str:
        return sanitize_hex_color(v, "#3b82f6")


class DiscoverFeedPayload(BaseModel):
    url: str = Field(..., min_length=4, max_length=2048)


class WebFeedPreviewPayload(BaseModel):
    url: str = Field(..., min_length=4, max_length=2048)
    css_selector: Optional[str] = Field(default=None, max_length=300)


class CreateSourcePayload(BaseModel):
    name: str = Field(..., min_length=1, max_length=160)
    feed_url: str = Field(..., min_length=4, max_length=2048)
    site_url: Optional[str] = Field(default=None, max_length=2048)
    favicon_url: Optional[str] = Field(default=None, max_length=2048)
    category: str = Field(default="Général", max_length=80)
    color: str = Field(default="#3b82f6")
    folder_id: Optional[int] = None
    source_type: Literal["presse_indep", "officiel", "osint_terrain", "web_feed"] = "presse_indep"
    css_selector: Optional[str] = Field(default=None, max_length=300)
    poll_interval_min: int = Field(default=30, ge=5, le=1440)

    @field_validator("feed_url")
    @classmethod
    def check_feed_url(cls, v: str) -> str:
        safe = sanitize_safe_href(v)
        if safe == "#":
            raise ValueError("L'URL du flux doit commencer par http:// ou https://")
        return safe

    @field_validator("color")
    @classmethod
    def clean_color(cls, v: str) -> str:
        return sanitize_hex_color(v, "#3b82f6")


class UpdateSourcePayload(BaseModel):
    name: Optional[str] = Field(default=None, min_length=1, max_length=160)
    feed_url: Optional[str] = Field(default=None, min_length=4, max_length=2048)
    site_url: Optional[str] = Field(default=None, max_length=2048)
    category: Optional[str] = Field(default=None, max_length=80)
    color: Optional[str] = None
    folder_id: Optional[int] = None
    source_type: Optional[Literal["presse_indep", "officiel", "osint_terrain", "web_feed"]] = None
    css_selector: Optional[str] = Field(default=None, max_length=300)
    poll_interval_min: Optional[int] = Field(default=None, ge=5, le=1440)

    @field_validator("feed_url")
    @classmethod
    def check_feed_url(cls, v: Optional[str]) -> Optional[str]:
        if v is None:
            return None
        safe = sanitize_safe_href(v)
        if safe == "#":
            raise ValueError("URL invalide (http:// ou https:// requis).")
        return safe

    @field_validator("color")
    @classmethod
    def clean_color(cls, v: Optional[str]) -> Optional[str]:
        return sanitize_hex_color(v, "#3b82f6") if v is not None else None


class InstallCatalogPayload(BaseModel):
    feed_urls: List[str] = Field(default_factory=list)


class TelegramChannelPayload(BaseModel):
    handle: str = Field(..., min_length=3, max_length=120)
    name: Optional[str] = Field(default=None, max_length=160)
    folder_id: Optional[int] = None
    color: str = Field(default="#0ea5e9")

    @field_validator("color")
    @classmethod
    def clean_color(cls, v: str) -> str:
        return sanitize_hex_color(v, "#0ea5e9")


class FolderCreate(BaseModel):
    name: str = Field(..., min_length=1, max_length=80)
    icon: str = Field(default="folder", max_length=40)
    position: int = Field(default=0, ge=0, le=999)
    keywords: List[str] = Field(default_factory=list)
    sources: List[int] = Field(default_factory=list)
    source_url: Optional[str] = Field(default=None, max_length=2048)


class FolderUpdate(BaseModel):
    name: Optional[str] = Field(default=None, min_length=1, max_length=80)
    icon: Optional[str] = Field(default=None, max_length=40)
    position: Optional[int] = Field(default=None, ge=0, le=999)


class FolderSourceAssign(BaseModel):
    source_id: int


class SourceFolderAssign(BaseModel):
    folder_id: Optional[int] = None


class AddFolderKeywordPayload(BaseModel):
    term: str = Field(..., min_length=2, max_length=100)
    color: str = Field(default="#3b82f6")
    language: str = Field(default="all", max_length=10)

    @field_validator("term")
    @classmethod
    def clean_term(cls, v: str) -> str:
        cleaned = re.sub(r'[<>"\\;]', "", v).strip()
        if len(cleaned) < 2:
            raise ValueError("Le mot-clé doit contenir au moins 2 caractères valides.")
        return cleaned

    @field_validator("color")
    @classmethod
    def clean_color(cls, v: str) -> str:
        return sanitize_hex_color(v, "#3b82f6")


class SavedViewCreate(BaseModel):
    name: str = Field(..., min_length=1, max_length=80)
    icon: str = Field(default="🔖", max_length=16)
    filters_json: str = Field(default="{}")
    position: int = Field(default=0, ge=0, le=999)

    @field_validator("filters_json")
    @classmethod
    def check_json(cls, v: str) -> str:
        try:
            parsed = json.loads(v)
            if not isinstance(parsed, dict):
                raise ValueError("filters_json doit être un objet JSON.")
        except json.JSONDecodeError as exc:
            raise ValueError(f"JSON invalide : {exc}") from exc
        return v


class SavedViewUpdate(BaseModel):
    name: Optional[str] = Field(default=None, min_length=1, max_length=80)
    icon: Optional[str] = Field(default=None, max_length=16)
    filters_json: Optional[str] = None
    position: Optional[int] = Field(default=None, ge=0, le=999)


class TagCreate(BaseModel):
    name: str = Field(..., min_length=1, max_length=50)
    color: str = Field(default="#3b82f6")

    @field_validator("color")
    @classmethod
    def clean_color(cls, v: str) -> str:
        return sanitize_hex_color(v, "#3b82f6")


class ArticleTagAssign(BaseModel):
    tag_id: int


class RuleCreate(BaseModel):
    name: str = Field(..., min_length=1, max_length=120)
    conditions_json: str
    actions_json: str

    @field_validator("conditions_json")
    @classmethod
    def check_cond_json(cls, v: str) -> str:
        parsed = json.loads(v)
        if not isinstance(parsed, dict):
            raise ValueError("conditions_json doit être un objet JSON.")
        return v

    @field_validator("actions_json")
    @classmethod
    def check_act_json(cls, v: str) -> str:
        parsed = json.loads(v)
        if not isinstance(parsed, list):
            raise ValueError("actions_json doit être une liste JSON.")
        return v


class RuleUpdate(BaseModel):
    name: Optional[str] = Field(default=None, min_length=1, max_length=120)
    is_active: Optional[bool] = None
    conditions_json: Optional[str] = None
    actions_json: Optional[str] = None


class ReadStatePayload(BaseModel):
    is_read: bool


class TranslateBatchPayload(BaseModel):
    article_ids: List[int] = Field(..., max_length=50)


class BulletinMetaPayload(BaseModel):
    """Mise à jour partielle sûre : seuls les champs explicitement fournis sont modifiés."""
    sdat_rubrique: Optional[str] = Field(default=None, max_length=120)
    bulletin_order: Optional[int] = Field(default=None, ge=0, le=9999)
    bulletin_title_override: Optional[str] = Field(default=None, max_length=400)
    bulletin_summary_override: Optional[str] = Field(default=None, max_length=8000)
    bulletin_included: Optional[int] = Field(default=None, ge=0, le=1)
    analyst_note: Optional[str] = Field(default=None, max_length=4000)
    reliability_score: Optional[str] = Field(default=None, max_length=40)

    @field_validator("reliability_score")
    @classmethod
    def check_nato(cls, v: Optional[str]) -> Optional[str]:
        if v is None:
            return None
        if not v.strip():
            return ""
        norm = normalize_nato_score(v)
        if not norm:
            raise ValueError("Cotation OTAN invalide (attendu A1..F6, ex: A1, B2, C3).")
        return norm


class AnalystNotePayload(BaseModel):
    """Mise à jour partielle sûre : n'écrase jamais la note si seule la cotation est envoyée."""
    analyst_note: Optional[str] = Field(default=None, max_length=4000)
    reliability_score: Optional[str] = Field(default=None, max_length=40)

    @field_validator("reliability_score")
    @classmethod
    def check_nato(cls, v: Optional[str]) -> Optional[str]:
        if v is None:
            return None
        if not v.strip():
            return ""
        norm = normalize_nato_score(v)
        if not norm:
            raise ValueError("Cotation OTAN invalide (attendu A1..F6).")
        return norm


class BulletinReorderPayload(BaseModel):
    ordered_ids: List[int] = Field(..., max_length=200)


class BulletinDraftMetaPayload(BaseModel):
    edition: str = Field(default="Matinée", max_length=40)
    period_filter: Literal["12h", "24h", "48h", "7d", "all"] = "all"
    density_mode: Literal["executif", "complet"] = "complet"
    chief_note: str = Field(default="", max_length=6000)


class BulletinArchivePayload(BaseModel):
    edition: str = Field(default="Matinée", max_length=40)
    period_filter: Literal["12h", "24h", "48h", "7d", "all"] = "all"
    density_mode: Literal["executif", "complet"] = "complet"
    chief_note: str = Field(default="", max_length=6000)
    unstar_after: bool = False


class CreateEntityAliasPayload(BaseModel):
    canonical_name: str = Field(..., min_length=1, max_length=100)
    alias: str = Field(..., min_length=2, max_length=100)
    category: str = Field(default="Faction", max_length=50)
    color: str = Field(default="#ef4444")
    entity_role: str = Field(default="", max_length=200)
    description: str = Field(default="", max_length=1000)

    @field_validator("color")
    @classmethod
    def clean_color(cls, v: str) -> str:
        return sanitize_hex_color(v, "#ef4444")


class AiSettingsUpdatePayload(BaseModel):
    provider: Optional[Literal["disabled", "ollama", "gemini", "openai_compat"]] = None
    ollama_base_url: Optional[str] = Field(default=None, max_length=500)
    ollama_model: Optional[str] = Field(default=None, max_length=120)
    gemini_api_key: Optional[str] = Field(default=None, max_length=256)
    gemini_model: Optional[str] = Field(default=None, max_length=120)
    openai_compat_base_url: Optional[str] = Field(default=None, max_length=500)
    openai_compat_api_key: Optional[str] = Field(default=None, max_length=256)
    openai_compat_model: Optional[str] = Field(default=None, max_length=120)


class AiDraftChiefNotePayload(BaseModel):
    edition: str = Field(default="Matinée", max_length=40)
    period_filter: Literal["12h", "24h", "48h", "7d", "all"] = "all"


class NotificationChannelCreate(BaseModel):
    name: str = Field(..., min_length=1, max_length=100)
    channel_type: Literal["telegram", "email", "webhook"]
    config: Dict[str, Any] = Field(default_factory=dict)
    is_active: bool = True
    trigger_priority: bool = True
    trigger_digest: bool = False
    trigger_sitrep: bool = False


class NotificationChannelUpdate(BaseModel):
    name: Optional[str] = Field(default=None, min_length=1, max_length=100)
    config: Optional[Dict[str, Any]] = None
    is_active: Optional[bool] = None
    trigger_priority: Optional[bool] = None
    trigger_digest: Optional[bool] = None
    trigger_sitrep: Optional[bool] = None


class MorningSitrepSettingsPayload(BaseModel):
    enabled: bool = False
    hour_eat: int = Field(default=7, ge=0, le=23)
    period_hours: int = Field(default=24, ge=6, le=72)


class DigestSettingsPayload(BaseModel):
    enabled: bool = False
    hour_eat: int = Field(default=7, ge=0, le=23)
    edition: str = Field(default="Matinée", max_length=40)
    period_filter: Literal["12h", "24h", "48h", "7d", "all"] = "24h"
    include_docx: bool = True


# -------------------------------------------------------------
# SCHÉMAS V6.1 — CARTE, DOSSIERS, YOUTUBE, DIFF PDF, RAG, WORKFLOW
# -------------------------------------------------------------

class CaseCreatePayload(BaseModel):
    title: str = Field(..., min_length=2, max_length=180)
    theater: str = Field(default="Djibouti", max_length=80)
    priority: Literal["low", "normal", "high", "critical"] = "normal"
    summary: str = Field(default="", max_length=4000)
    lead_analyst: str = Field(default="", max_length=80)


class CaseUpdatePayload(BaseModel):
    title: Optional[str] = Field(default=None, min_length=2, max_length=180)
    status: Optional[Literal["open", "monitoring", "closed"]] = None
    priority: Optional[Literal["low", "normal", "high", "critical"]] = None
    theater: Optional[str] = Field(default=None, max_length=80)
    summary: Optional[str] = Field(default=None, max_length=4000)
    lead_analyst: Optional[str] = Field(default=None, max_length=80)


class CaseAttachArticlePayload(BaseModel):
    article_id: int = Field(..., ge=1)
    analyst_comment: str = Field(default="", max_length=1000)


class CaseNotePayload(BaseModel):
    content: str = Field(..., min_length=2, max_length=4000)


class YouTubePreviewPayload(BaseModel):
    channel: str = Field(..., min_length=2, max_length=300)


class YouTubeAddPayload(BaseModel):
    channel: str = Field(..., min_length=2, max_length=300)
    name: Optional[str] = Field(default=None, max_length=120)
    category: str = Field(default="Djibouti", max_length=60)
    folder_id: Optional[int] = None


class PageMonitorCreatePayload(BaseModel):
    name: str = Field(..., min_length=2, max_length=140)
    url: str = Field(..., min_length=8, max_length=800)
    css_selector: Optional[str] = Field(default=None, max_length=250)
    category: str = Field(default="Djibouti", max_length=60)
    monitor_type: Literal["page_diff", "pdf_watch"] = "page_diff"

    @field_validator("url")
    @classmethod
    def check_url(cls, v: str) -> str:
        return normalize_http_url(v)


class ArchiveRagQueryPayload(BaseModel):
    question: str = Field(..., min_length=3, max_length=500)
    days: int = Field(default=30, ge=1, le=365)
    max_sources: int = Field(default=8, ge=2, le=15)


class ArticleWorkflowPayload(BaseModel):
    workflow_status: Literal["raw", "proposed", "validated", "rejected"]
    also_bookmark: bool = True
    comment: str = Field(default="", max_length=400)


class ChiefPinUnlockPayload(BaseModel):
    pin: str = Field(..., min_length=1, max_length=64)
    actor_name: Optional[str] = Field(default=None, max_length=60)


class EntityWatchRuleUpsertPayload(BaseModel):
    canonical_name: str = Field(..., min_length=1, max_length=120)
    is_active: bool = True
    min_mentions_24h: int = Field(default=4, ge=1, le=200)
    min_velocity_ratio: float = Field(default=2.0, ge=1.0, le=50.0)
    min_distinct_sources: int = Field(default=2, ge=1, le=50)
    cooldown_hours: int = Field(default=6, ge=1, le=168)
    channel_ids: List[int] = Field(default_factory=list, max_length=20)


class TranslationSettingsUpdatePayload(BaseModel):
    provider: Optional[Literal["unofficial_legacy", "local_nllb", "ollama", "disabled"]] = None
    allow_unofficial_fallback: Optional[bool] = None
    disable_mymemory: Optional[bool] = None
    two_speed: Optional[bool] = None
    nllb_base_url: Optional[str] = Field(default=None, max_length=300)
    nllb_model_dir: Optional[str] = Field(default=None, max_length=400)


class AudioStreamCreatePayload(BaseModel):
    name: str = Field(..., min_length=2, max_length=120)
    stream_url: str = Field(..., min_length=8, max_length=800)
    language: str = Field(default="fr", min_length=2, max_length=10)
    category: str = Field(default="Djibouti", max_length=60)
    duration_sec: int = Field(default=180, ge=15, le=900)


class SourceReliabilityPayload(BaseModel):
    reliability_grade: str = Field(default="", max_length=4)

    @field_validator("reliability_grade")
    @classmethod
    def clean_grade(cls, v: str) -> str:
        from app.core.security import normalize_source_grade
        return normalize_source_grade(v)


# -------------------------------------------------------------
# SCHÉMAS V9.5 — 5 MODULES D'ANALYSE IA À LA DEMANDE (R1–R5)
# -------------------------------------------------------------

class AiSitrepNarrativesPayload(BaseModel):
    hours: Literal[6, 12, 24] = 24
    force_refresh: bool = False


class AiArticleContextPayload(BaseModel):
    force_refresh: bool = False


class AiClusterComparePayload(BaseModel):
    cluster_key: Optional[str] = Field(default=None, max_length=160)
    article_id: Optional[int] = Field(default=None, ge=1)
    force_refresh: bool = False


class AiTop10SuggestPayload(BaseModel):
    hours: Literal[6, 12, 24] = 12
    edition: str = Field(default="Mi-Journée", max_length=40)
    force_refresh: bool = False


class AiTop10DecidePayload(BaseModel):
    decision: Literal["accept", "reject"]
    rubrique: Optional[str] = Field(default=None, max_length=120)
    cache_key: Optional[str] = Field(default=None, max_length=160)


class AiSemanticGraphPayload(BaseModel):
    hours: Literal[6, 12, 24] = 24
    force_refresh: bool = False


# --- Modèles de sortie structurée LLM (R1–R5) ---

class NarrativeStepItem(BaseModel):
    horodatage: str = Field(description="Horodatage ISO ou lisible de l'étape")
    source: str = Field(description="Nom du média, canal Telegram ou page Facebook")
    canal_type: Literal["officiel", "presse", "militant_osint"] = Field(
        description="Type de canal : officiel, presse ou militant_osint"
    )
    etape: Literal["source_initiale", "relais", "derive_angle"] = Field(
        description="Rôle chronologique : source_initiale, relais ou derive_angle"
    )
    angle_observe: str = Field(description="Angle éditorial ou cadrage observé à cette étape")
    article_id: Optional[int] = Field(default=None, description="ID numérique [#ID] si dépêche Desk, sinon null")


class NarrativeContradictionItem(BaseModel):
    sujet: str = Field(description="Point factuel ou événement contesté")
    version_medias_officiels: str = Field(description="Version portée par les médias/sources officielles")
    version_canaux_militants: str = Field(description="Version portée par les canaux militants/OSINT")
    article_ids: List[int] = Field(default_factory=list, description="Liste des IDs [#ID] associés")


class NarrativeItem(BaseModel):
    narrative_title: str = Field(description="Titre synthétique du narratif dominant")
    these_poussee: str = Field(description="Thèse centrale poussée sur la fenêtre")
    elements_de_langage: List[str] = Field(
        default_factory=list,
        description="Expressions, slogans ou éléments de langage répétés",
    )
    acteurs_amplificateurs: List[str] = Field(
        default_factory=list,
        description="Canaux Telegram, pages Facebook, médias ou acteurs amplifiant ce narratif",
    )
    chronologie_reprise: List[NarrativeStepItem] = Field(
        default_factory=list,
        description="Chronologie ordonnée : source_initiale -> relais -> derive_angle",
    )
    contradictions_factuelles: List[NarrativeContradictionItem] = Field(
        default_factory=list,
        description="Contradictions factuelles entre médias officiels et canaux militants",
    )
    article_ids: List[int] = Field(default_factory=list, description="IDs [#ID] des dépêches liées")


class NarrativesAnalysisSchema(BaseModel):
    window_summary: str = Field(
        description="Résumé transversal en français du paysage informationnel sur la fenêtre"
    )
    narratives: List[NarrativeItem] = Field(
        default_factory=list,
        description="1 à 6 narratifs dominants regroupés sur la fenêtre",
    )


class ContextLinkItem(BaseModel):
    titre: str = Field(description="Titre court de la filiation, contradiction ou évolution")
    detail: str = Field(description="Explication factuelle en français sourcée avec [#ID]")
    article_ids: List[int] = Field(default_factory=list, description="IDs [#ID] cités")


class SuggestedCaseSchema(BaseModel):
    case_id: Optional[int] = Field(default=None, description="ID numérique du Dossier d'enquête ouvert pertinent, sinon null")
    code_ref: str = Field(default="", description="Code référence du dossier (ex: DOS-2026-001)")
    title: str = Field(default="", description="Intitulé du Dossier d'enquête")
    raison: str = Field(default="", description="Justification du rattachement proposé")


class ArticleContextLinksSchema(BaseModel):
    synthese_filiation: str = Field(
        description="Synthèse de filiation et contexte en français citant impérativement les sources [#ID]"
    )
    liens_causaux: List[ContextLinkItem] = Field(
        default_factory=list,
        description="Liens causaux identifiés avec [#ID]",
    )
    contradictions_sources: List[ContextLinkItem] = Field(
        default_factory=list,
        description="Contradictions factuelles entre sources avec [#ID]",
    )
    evolution_precedents_jours: List[ContextLinkItem] = Field(
        default_factory=list,
        description="Évolution par rapport aux jours précédents avec [#ID]",
    )
    dossier_suggere: Optional[SuggestedCaseSchema] = Field(
        default=None,
        description="Dossier d'enquête ouvert suggéré si pertinent, sinon null",
    )


class ConfirmedFactSchema(BaseModel):
    fait: str = Field(description="Fait confirmé de façon concordante par les sources")
    sources: List[str] = Field(default_factory=list, description="Noms des sources confirmant ce fait")
    article_ids: List[int] = Field(default_factory=list, description="IDs [#ID] associés")


class DivergentPointSchema(BaseModel):
    point: str = Field(description="Point factuel divergent ou non confirmé")
    versions_en_presence: str = Field(description="Résumé des versions ou affirmations divergentes")
    statut: Literal["divergent", "non_confirme"] = Field(
        description="Statut : divergent ou non_confirme"
    )
    article_ids: List[int] = Field(default_factory=list, description="IDs [#ID] associés")


class SourceAngleSchema(BaseModel):
    source_name: str = Field(description="Nom exact de la source comparée")
    article_id: Optional[int] = Field(default=None, description="ID [#ID] de la dépêche de cette source")
    angle_editorial: str = Field(description="Angle éditorial privilégié par cette source")
    biais_detecte: str = Field(description="Biais, prisme ou emphase détectée (ou 'Neutre / factuel')")
    tons_ou_cadre: str = Field(description="Ton ou cadrage dominant (ex: alarmiste, institutionnel, militant)")


class ClusterComparisonSchema(BaseModel):
    evenement_resume: str = Field(description="Synthèse neutre de l'événement couvert par ces sources")
    faits_confirmes_par_tous: List[ConfirmedFactSchema] = Field(
        default_factory=list,
        description="Faits confirmés de manière concordante par les sources",
    )
    points_divergents_ou_non_confirmes: List[DivergentPointSchema] = Field(
        default_factory=list,
        description="Points divergents ou non recoupés entre sources",
    )
    angles_biais_par_source: List[SourceAngleSchema] = Field(
        default_factory=list,
        description="Comparatif d'angle éditorial et de biais par source",
    )


class Top10SuggestionItem(BaseModel):
    article_id: int = Field(description="ID numérique exact de la dépêche sélectionnée")
    rubrique: str = Field(description="L'une des 5 rubriques SDAT officielles exactes")
    justification: str = Field(description="Justification en 1 ligne concise en français")
    priorite_rang: int = Field(default=1, description="Rang de priorité de 1 à 10")


class Top10BulletinSchema(BaseModel):
    edition_resume: str = Field(description="Résumé court de l'équilibre éditorial du Top 10 proposé")
    suggestions: List[Top10SuggestionItem] = Field(
        default_factory=list,
        description="Jusqu'à 10 dépêches incontournables réparties dans les 5 rubriques SDAT",
    )


class SemanticRelationItem(BaseModel):
    source_actor: str = Field(description="Acteur, infrastructure, organisation ou lieu émetteur de l'action")
    relation_label: str = Field(description="Verbe ou type de relation court qualifié (ex: accuse, accord, revendique frappe)")
    relation_category: Literal["hostile", "cooperation", "diplomatie", "economie", "operation", "autre"] = Field(
        description="Catégorie de relation"
    )
    target_actor: str = Field(description="Acteur, infrastructure, navire ou État cible de l'action")
    evidence: str = Field(description="Courte justification factuelle citant [#ID]")
    article_ids: List[int] = Field(default_factory=list, description="IDs [#ID] sourcés")


class SemanticGraphSchema(BaseModel):
    summary: str = Field(description="Synthèse courte des dynamiques relationnelles extraites")
    relations: List[SemanticRelationItem] = Field(
        default_factory=list,
        description="Jusqu'à 30 relations sémantiques orientées extraites",
    )


# --- Modèles de réponse API R1–R5 ---

class AiModuleCacheLookupResponse(BaseModel):
    cached: bool
    cache_key: str
    cached_at: Optional[str] = None
    data: Optional[Dict[str, Any]] = None


class AiSitrepNarrativesResponse(NarrativesAnalysisSchema):
    cache_key: str
    hours: Literal[6, 12, 24]
    sources_breakdown: Dict[str, int]
    facebook_post_ids: List[int] = Field(default_factory=list)
    cached: bool
    cached_at: str


class AiArticleContextResponse(ArticleContextLinksSchema):
    article_id: int
    cache_key: str
    candidates_articles: List[Dict[str, Any]] = Field(default_factory=list)
    cached: bool
    cached_at: str


class AiClusterCompareResponse(ClusterComparisonSchema):
    cache_key: str
    cluster_key: str
    sources_count: int
    coverage_status: str
    coverage_note: str
    sources_meta: List[Dict[str, Any]] = Field(default_factory=list)
    cached: bool
    cached_at: str


class AiTop10SuggestResponse(BaseModel):
    edition_resume: str
    suggestions: List[Dict[str, Any]]
    hours: Literal[6, 12, 24]
    edition: str
    rubriques: List[str]
    cache_key: str
    cached: bool
    cached_at: str


class AiTop10DecideResponse(BaseModel):
    article_id: int
    decision: Literal["accepted", "rejected"]
    rubrique: str = ""
    workflow_status: str
    is_bookmarked: bool
    updated_cache_keys: List[str] = Field(default_factory=list)


class AiSemanticGraphResponse(SemanticGraphSchema):
    cache_key: str
    hours: Literal[6, 12, 24]
    articles_analyzed: int
    extra_nodes: List[Dict[str, Any]] = Field(default_factory=list)
    cached: bool
    cached_at: str


# -------------------------------------------------------------
# SCHÉMAS V9.5 — COPILOTE OPÉRATIONNEL PROACTIF « MODE JARVIS »
# -------------------------------------------------------------

# --- Schémas LLM plats (compatibles DeepSeek / Mammouth.ai) ---

class JarvisConcordanceAiSchema(BaseModel):
    threat_assessment: str = Field(
        description="Évaluation factuelle et concise de la menace en français citant les sources [type:ID]."
    )
    zone_impact: str = Field(
        description="Impact opérationnel sur la zone Djibouti / corridor frontalier / mer Rouge avec citations [type:ID]."
    )
    cross_flux_synthesis: str = Field(
        description="Synthèse du recoupement multi-flux (Presse/RSS, SOCMINT FB, Cyber/IOC, Diff Page) citant [type:ID]."
    )
    recommended_actions: List[str] = Field(
        default_factory=list,
        description="2 à 5 actions opérationnelles SDAT concrètes et sourcées.",
    )
    cited_refs: List[str] = Field(
        default_factory=list,
        description="Liste des références canoniques exactes utilisées (ex: article:12, fb_post:4, ioc:8, surface:3).",
    )


class JarvisBriefingAiSchema(BaseModel):
    headline: str = Field(
        description="Titre exécutif synthétique du briefing SDAT en français."
    )
    executive_brief: str = Field(
        description="Synthèse opérationnelle structurée des menaces et corridors prioritaires citant [type:ID]."
    )
    priority_zones: List[str] = Field(
        default_factory=list,
        description="Zones ou corridors Djibouti prioritaires sur la fenêtre.",
    )
    watchpoints_next_12h: List[str] = Field(
        default_factory=list,
        description="Points de vigilance pour les prochaines 12 heures citant [type:ID].",
    )
    cited_refs: List[str] = Field(
        default_factory=list,
        description="Références canoniques exactes citées (ex: article:12, surface:3).",
    )


class JarvisQueryAiSchema(BaseModel):
    answer: str = Field(
        description="Réponse directe, factuelle et structurée en français à la question de l'analyste citant [type:ID]."
    )
    key_findings: List[str] = Field(
        default_factory=list,
        description="3 à 6 constatations factuelles clés appuyées sur [type:ID].",
    )
    confidence_note: str = Field(
        description="Note courte de confiance et de couverture des flux disponibles."
    )
    cited_refs: List[str] = Field(
        default_factory=list,
        description="Références canoniques exactes citées (ex: article:12, fb_event:2, ioc:5).",
    )


# --- Modèles API / Contrats FastAPI Jarvis ---

class JarvisSourceRef(BaseModel):
    ref_id: str
    source_type: str
    source_id: int
    title: str
    source_name: str
    published_at: str = ""
    url: Optional[str] = ""


class JarvisZoneSummary(BaseModel):
    zone_id: str
    zone_label: str
    ring: int = 1
    ring_label: str = "Djibouti"
    concordances_count: int = 0
    critical_count: int = 0
    high_count: int = 0
    max_score: int = 0
    active_fluxes: List[str] = Field(default_factory=list)
    latest_seen_at: Optional[str] = None


class JarvisConcordanceItem(BaseModel):
    concordance_key: str
    zone_id: str
    zone_label: str
    ring: int = 1
    ring_label: str = "Djibouti"
    threat_type: str
    severity: str
    threat_score: int
    title: str
    summary_deterministic: str
    ai_analysis: Optional[JarvisConcordanceAiSchema] = None
    source_refs: List[str] = Field(default_factory=list)
    verified_sources: List[JarvisSourceRef] = Field(default_factory=list)
    flux_types: List[str] = Field(default_factory=list)
    entities: List[str] = Field(default_factory=list)
    geo_points: List[Any] = Field(default_factory=list)
    state_hash: str
    llm_analyzed: bool = False
    llm_state_hash: str = ""
    status: str = "active"
    first_seen_at: str
    last_seen_at: str
    created_at: Optional[str] = None
    updated_at: Optional[str] = None
    expires_at: Optional[str] = None


class JarvisBudgetStatusResponse(BaseModel):
    monthly_budget_usd: float
    monthly_spent_usd: float
    monthly_remaining_usd: float
    monthly_pct: float
    daily_soft_cap_usd: float
    daily_spent_usd: float
    daily_calls: int
    daily_max_calls: int
    total_input_tokens: int
    total_output_tokens: int
    auto_calls_today: int
    circuit_breaker_open: bool
    circuit_reason: Optional[str] = None
    provider: str
    model: str
    sovereign_strict_mode: bool
    last_auto_trigger_at: Optional[str] = None


class JarvisSettingsSchema(BaseModel):
    monthly_budget_usd: float = 3.00
    daily_soft_cap_usd: float = 0.12
    daily_max_calls: int = 20
    min_auto_cooldown_minutes: int = 30
    auto_analyze_critical: bool = True
    auto_trigger_threshold: int = 75
    proactive_briefings_enabled: bool = True
    midday_hour_eat: int = 11
    evening_hour_eat: int = 18
    price_per_1m_input_usd: float = 0.30
    price_per_1m_output_usd: float = 0.90
    max_prompt_chars: int = 9500


class JarvisSettingsUpdate(BaseModel):
    monthly_budget_usd: Optional[float] = Field(default=None, ge=0.05, le=1000.0)
    daily_soft_cap_usd: Optional[float] = Field(default=None, ge=0.01, le=100.0)
    daily_max_calls: Optional[int] = Field(default=None, ge=1, le=500)
    min_auto_cooldown_minutes: Optional[int] = Field(default=None, ge=1, le=1440)
    auto_analyze_critical: Optional[bool] = None
    auto_trigger_threshold: Optional[int] = Field(default=None, ge=30, le=100)
    proactive_briefings_enabled: Optional[bool] = None
    midday_hour_eat: Optional[int] = Field(default=None, ge=0, le=23)
    evening_hour_eat: Optional[int] = Field(default=None, ge=0, le=23)
    price_per_1m_input_usd: Optional[float] = Field(default=None, ge=0.0, le=100.0)
    price_per_1m_output_usd: Optional[float] = Field(default=None, ge=0.0, le=100.0)
    max_prompt_chars: Optional[int] = Field(default=None, ge=1500, le=32000)


class JarvisBriefingResponse(BaseModel):
    briefing_key: str
    slot: str
    briefing_date_eat: str
    window_hours: int
    llm_used: bool
    cached: bool
    fallback_reason: Optional[str] = None
    provider: str
    model: str
    stripped_citations_count: int = 0
    headline: str
    executive_brief: str
    priority_zones: List[str] = Field(default_factory=list)
    watchpoints_next_12h: List[str] = Field(default_factory=list)
    cited_refs: List[str] = Field(default_factory=list)
    verified_sources: List[JarvisSourceRef] = Field(default_factory=list)
    created_at: str
    expires_at: str


class JarvisQueryResponse(BaseModel):
    query_hash: str
    question: str
    zone_filter: str
    window_hours: int
    llm_used: bool
    cached: bool
    fallback_reason: Optional[str] = None
    provider: str
    model: str
    stripped_citations_count: int = 0
    answer: str
    key_findings: List[str] = Field(default_factory=list)
    confidence_note: str
    cited_refs: List[str] = Field(default_factory=list)
    verified_sources: List[JarvisSourceRef] = Field(default_factory=list)
    created_at: str
    expires_at: str


class JarvisLatestBriefingsMap(BaseModel):
    midday: Optional[JarvisBriefingResponse] = None
    evening: Optional[JarvisBriefingResponse] = None
    manual: Optional[JarvisBriefingResponse] = None


class JarvisOverviewResponse(BaseModel):
    generated_at: str
    window_hours: int
    zones: List[JarvisZoneSummary]
    concordances: List[JarvisConcordanceItem]
    latest_briefings: JarvisLatestBriefingsMap
    budget: JarvisBudgetStatusResponse
    settings: JarvisSettingsSchema


class JarvisCorrelateRequest(BaseModel):
    hours: Literal[6, 12, 24, 48] = 24
    allow_auto_llm: bool = True


class JarvisCorrelateResponse(BaseModel):
    status: str
    window_hours: int
    concordances_count: int
    critical_count: int
    auto_llm_triggered: bool
    llm_analyzed_key: Optional[str] = None
    fallback_reason: Optional[str] = None
    concordances: List[JarvisConcordanceItem]
    budget: JarvisBudgetStatusResponse


class JarvisAnalyzeRequest(BaseModel):
    force_refresh: bool = False


class JarvisAnalyzeResponse(BaseModel):
    concordance_key: str
    llm_used: bool
    cached: bool
    fallback_reason: Optional[str] = None
    provider: str
    model: str
    stripped_citations_count: int = 0
    analysis: JarvisConcordanceAiSchema
    verified_sources: List[JarvisSourceRef] = Field(default_factory=list)


class JarvisStatusUpdateRequest(BaseModel):
    status: Literal["active", "acknowledged", "dismissed"]


class JarvisStatusPatchResponse(BaseModel):
    status: str
    concordance_key: str
    new_status: str


class JarvisBriefingRequest(BaseModel):
    slot: Literal["midday", "evening", "manual"] = "manual"
    hours: Literal[6, 12, 24] = 12
    force_refresh: bool = False


class JarvisQueryRequest(BaseModel):
    question: str = Field(..., min_length=2, max_length=800)
    zone_id: Optional[str] = Field(default=None, max_length=80)
    hours: Literal[6, 12, 24, 48] = 24
    force_refresh: bool = False

    @field_validator("question")
    @classmethod
    def check_question_non_empty(cls, v: str) -> str:
        clean = re.sub(r"\s+", " ", (v or "")).strip()
        if len(clean) < 2:
            raise ValueError("La question ne peut pas être vide.")
        return clean
