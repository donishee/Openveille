# DOC 13 — Plan d'Implémentation des 5 Modules d'Analyse IA à la Demande (OpenVeille V9.5)

**Destinataire :** Cellule de Veille Numérique & Stratégique — SDAT (Police Nationale de Djibouti)  
**Branche Git de référence :** `feature/openveille-v6` (aucune modification sur `main`)  
**Modèle d'exploitation cible :** Tour / serveur Windows 100 % CPU (`docker compose up -d --build`), Mode Administrateur unique, purge stricte 48 h  
**Date de cadrage :** Décembre 2026  
**Statut :** 📋 PLAN VALIDÉ — Prêt pour exécution séquentielle/parallèle par jalons  
**Documents associés :** [DOC 11 — Architecture V6 & Guide d'exploitation](DOC_11_ARCHITECTURE_V6_ET_GUIDE_EXPLOITATION.md) · [DOC 12 — Plan Directeur V6.2+](DOC_12_PLAN_TACHES_SECURISATION_ET_EVOLUTIONS_V6_2.md)

---

## 1. Contexte, Périmètre & Contraintes Non-Négociables (R6)

- **Branche Git exclusive** : `feature/openveille-v6` uniquement. **Interdiction absolue** de modifier, commiter ou fusionner sur `main`.
- **Plan avant implémentation** : Ce document formalise le plan d'implémentation détaillé et les contrats techniques des modules R1 à R5 avant toute modification du code applicatif.
- **Déclenchement strictement à la demande** : Les 5 modules (R1–R5) sont **exclusivement** déclenchés par action explicite de l'opérateur (requête HTTP `POST` depuis un bouton UI). **Zéro job APScheduler**, zéro tâche de fond au démarrage ou en boucle dans `app/main.py` (`lifespan`).
- **Moteur IA hybride (`app/services/ai_engine.py`)** :
  - S'appuie sur `run_structured_ai(system_prompt, user_prompt, schema_cls)` et `get_effective_ai_config()`.
  - Supporte `openai_compat` (Mammouth.ai `deepseek-v4.1-flash-1214` via `/v1/chat/completions`), `ollama` (local souverain), `gemini` (`store=False`) et `disabled`.
  - Préserve le filtrage `<think>...</think>` (`_THINK_BLOCK_RE`), le déballage Markdown/enveloppes (`_extract_json_payload`, `_validate_structured_json`) et l'auto-réparation 1-shot (`_call_openai_compat_json`).
  - **Évolution ciblée dans `ai_engine.py`** : Mettre à niveau `_build_flat_json_template(schema_cls)` pour résoudre récursivement `$defs`, `$ref`, `items` (listes d'objets) et `anyOf` (`Optional[...]`) afin de générer un gabarit JSON plat concret sans métadonnées JSON Schema (`properties`, `type`, `required`) pour les schémas imbriqués de R1–R5.
  - **Budget timeout (End-to-End)** : Ajouter un paramètre optionnel `timeout_seconds: Optional[float] = None` à `run_structured_ai` (défaut conservé : `60.0s` OpenAI-compat / `90.0s` Ollama, pouvant monter à ~120 s avec l'auto-réparation 1-shot). Côté frontend (`frontend/src/api/client.ts`), les appels R1–R5 passent un `timeoutMs: 150_000` explicite (supérieur au défaut `45_000ms` de `apiFetch`) pour éviter toute coupure prématurée.
- **Mode Administrateur unique & Sécurité** :
  - Compatible avec le mode ouvert par défaut (`SDAT_CHIEF_PIN` vide → `role = 'chief'`) et le mode PIN Chef (`SDAT_CHIEF_PIN` défini).
  - Aucun HTML brut injecté côté UI (`CitedText` React pur, zéro `dangerouslySetInnerHTML`, URLs filtrées par `sanitize_safe_href` / `getCleanArticleUrl`).
  - Déploiement Docker Windows 100 % CPU (`docker compose up -d --build`) : aucune dépendance GPU ou lourde ajoutée.
- **Rétention stricte 48h & Design System** :
  - Fenêtres sélectionnables `6h`, `12h`, `24h` (toutes ≤ `RETENTION_RAW_HOURS = 48h`).
  - UI conforme au design system **Palantir Blueprint × OpenCTI × IBM Plex** (`#111418`, `#1c2127`, `#252a31`, `#2f343c`, `#4c90f0`, rayons 2px–6px, `.ov-card`, `.ov-tabular`, `.ov-mono`).

---

## 2. Architecture de Persistance, Cache & Purge 48h

### 2.1 Cache SQLite à la demande (`ai_module_cache`)
Pour éviter de recalculer inutilement des appels LLM lorsque l'analyste rouvre un volet ou change d'onglet, les résultats des 5 modules sont **mis en cache à la demande** dans SQLite (`SCHEMA_VERSION = 17`) :
1. **Lecture passive sans appel IA (`GET /api/ai/modules/cache`)** :
   - Paramètres query obligatoires : `module_name` (`r1_narratives` | `r2_context` | `r3_compare` | `r4_top10` | `r5_semantic`) et `cache_key`.
   - Retourne toujours HTTP `200 OK` (jamais `404`) :
     - Si entrée valide (`expires_at > now_utc` et `created_at >= raw_cutoff_48h`) : `{"cached": true, "cache_key": cache_key, "cached_at": created_at, "data": <payload_enrichi>}`.
     - En cas de miss, expiration ou purge : `{"cached": false, "cache_key": cache_key, "cached_at": null, "data": null}`.
2. **Dérivation déterministe de `cache_key` et précédence d'erreur fournisseur** :
   - Clés canoniques :
     - R1 : `f"r1_narratives:{hours}h"`
     - R2 : `f"r2_context:{article_id}"`
     - R3 : `f"r3_compare:{resolved_cluster_key}"` (résoudre `article_id` → `ai_cluster_id` ou clé cluster déterministe **avant** le lookup cache)
     - R4 : `f"r4_top10:{hours}h:{edition_norm}"`
     - R5 : `f"r5_semantic:{hours}h"`
   - Chaque réponse `POST /api/ai/...` inclut systématiquement `"cache_key": str`, `"cached": bool`, `"cached_at": str`.
   - **Précédence fournisseur désactivé / OPSEC sur `POST`** : Vérifier `cfg["provider"] == "disabled"` ou `blocked_by_sovereign_mode` via `get_effective_ai_config()` **avant** tout retour de cache sur `POST`, afin qu'une action utilisateur explicite alors que l'IA est désactivée renvoie systématiquement HTTP `503` (le `GET /api/ai/modules/cache` reste passif et ne déclenche jamais `503`).
   - Si `force_refresh=False` et fournisseur actif et entrée valide présente : retour immédiat avec `"cached": true` (0 appel LLM). Sinon **1 seul appel IA** via `run_structured_ai`, persisté avec `"cached": false`.
3. **Compatibilité stricte avec la purge 48h (`purge_old_articles`)** :
   - TTL de cache borné à `min(4 heures, retention_raw_hours)`.
   - `expires_at` ne dépasse jamais `created_at + RETENTION_RAW_HOURS`.
   - Dans `purge_old_articles()` (`app/database.py`), exécution **inconditionnelle** (y compris si `to_delete` est vide, hors du retour anticipé `if not to_delete: return 0`) de :
     - `DELETE FROM ai_module_cache WHERE expires_at < ? OR created_at < ?` (avec `utc_now_iso()` pour `expires_at` et `raw_cutoff` 48h pour `created_at`).
     - Nettoyage des caches `r3_compare` orphelins (`cluster_key NOT IN (SELECT cluster_key FROM event_clusters)`).
   - `ON DELETE CASCADE` sur `article_id` pour R2 (suppression automatique si la dépêche cible est purgée).

### 2.2 Schéma SQLite (`app/database.py`, `SCHEMA_VERSION = 17`)
```sql
CREATE TABLE IF NOT EXISTS ai_module_cache (
    cache_key TEXT PRIMARY KEY,
    module_name TEXT NOT NULL,
    window_hours INTEGER NULL,
    article_id INTEGER NULL REFERENCES articles(id) ON DELETE CASCADE,
    cluster_key TEXT NULL,
    provider TEXT NOT NULL DEFAULT '',
    model TEXT NOT NULL DEFAULT '',
    payload_json TEXT NOT NULL,
    source_article_ids_json TEXT NOT NULL DEFAULT '[]',
    created_at TEXT NOT NULL,
    expires_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_ai_module_cache_mod_exp ON ai_module_cache(module_name, expires_at);
CREATE INDEX IF NOT EXISTS idx_ai_module_cache_art ON ai_module_cache(article_id);
```

---

## 3. Spécifications Détaillées des Modules R1–R5

### R1. Détecteur de Narratifs & Liens de Propagande (`SITREP → Narratifs`)

- **Déclenchement** : Bouton `Analyser les narratifs` (+ `Actualiser` avec `force_refresh=true`) et sélecteur d'intervalle **`6h` | `12h` | `24h`** (défaut `24h`).
- **Budget IA** : **Strictement 1 seul appel** à `run_structured_ai(...)`.
- **Collecte & Classification des sources sur la fenêtre `[now - hours, now]`** :
  - Requête `articles` (`published_at >= cutoff`) jointe à `sources` (`source_type`, `reliability_grade`) :
    - **Dépêches presse & officiels** (`engine` hors `telegram`/`facebook`) : classés `officiel` si `sources.source_type == 'officiel'` ou `engine == 'monitor'`, sinon `presse`.
    - **Canaux Telegram** (`engine == 'telegram'` ou `sources.source_type == 'osint_terrain'`) : classés `militant_osint`.
    - **Pages Facebook suivies** (`engine == 'facebook'` dans `articles`), complétées par `facebook_page_posts` jointe à `facebook_watched_pages` avec filtre strict `facebook_watched_pages.is_active = 1 AND facebook_page_posts.is_deleted = 0` pour les posts récents non encore synchronisés vers `articles`.
      - **Déduplication exacte** : exclure tout post dont `sha256(f"fb_post:{post_uid}")` existe déjà dans `articles.guid_hash`.
      - **Anti-collision IDs** : pour un post `facebook_page_posts` non synchronisé dans `articles`, ne **jamais** le formater en `[#ID]` ni insérer `facebook_page_posts.id` dans `article_ids`. L'identifier dans le prompt par `[FB#<post_id>]` et conserver `facebook_post_ids: List[int]` séparé ; `article_ids` ne contient **strictement** que des `articles.id` valides de la fenêtre.
  - **Stratégie de budget d'entrée** : Sélection stratifiée jusqu'à **60 items max** (jusqu'à 20 presse/officiels, 20 Telegram, 20 Facebook), triés chronologiquement (`published_at ASC`) afin de permettre la reconstruction `source initiale → relais → dérive d'angle`. Plafond prompt ~13 500 car. Si 0 item dans la fenêtre → HTTP `400`.
- **Schéma Pydantic de sortie (`NarrativesAnalysisSchema`)** :
  - `window_summary: str`
  - `narratives: List[NarrativeItem]` (`narrative_title`, `these_poussee`, `elements_de_langage`, `acteurs_amplificateurs`, `chronologie_reprise` [`horodatage`, `source`, `canal_type`, `etape`: `source_initiale|relais|derive_angle`, `angle_observe`, `article_id`], `contradictions_factuelles` [`sujet`, `version_medias_officiels`, `version_canaux_militants`, `article_ids`], `article_ids`, `facebook_post_ids`).
- **Post-validation & Nettoyage `[#ID]`** : Filtrage strict contre les `articles.id` valides, `article_id = None` sur `chronologie_reprise` pour les items `[FB#...]`, et neutralisation de tout token inline `[#99999]` hors ensemble valide en `[réf. 99999 hors-fenêtre]`.
- **Contrat API & UI** :
  - `POST /api/ai/sitrep-narratives` (`{ hours: 6|12|24, force_refresh }`) → retourne `{ ...NarrativesAnalysisSchema, cache_key, hours, sources_breakdown, cached, cached_at }`.
  - Nouvel onglet `Narratifs` (`SitrepNarrativesPanel.tsx` dans `SitrepView.tsx`) avec sélecteur `6h`/`12h`/`24h`, frise `Source initiale → Relais → Dérive d'angle`, tableau comparatif `Médias officiels vs Canaux militants` et `[#ID]` cliquables.

### R2. Mise en Lien & Filiation d'une Dépêche (`Desk → volet lecteur → « Liens & Contexte IA »`)

- **Déclenchement** : Bouton `Liens & Contexte IA` dans `ReaderPane.tsx`.
- **Sélection déterministe avant 1 seul appel IA** :
  1. Dépêche cible `A` (`404` si introuvable).
  2. **8 à 10 dépêches les plus proches** en base (fenêtre 14j, scoring entités partagées `+4.0`, lieux `+3.0`, même `ai_cluster_id` `+3.5`, tokens sémantiques `+1.5`, bonus longitudinal `≥12h` antérieur `+1.5`).
  3. Dossiers d'enquête ouverts (`case_files WHERE status IN ('open', 'monitoring')`).
- **Schéma Pydantic (`ArticleContextLinksSchema`)** :
  - `synthese_filiation: str`
  - `liens_causaux`, `contradictions_sources`, `evolution_precedents_jours` (`List[ContextLinkItem]` avec `titre`, `detail` sourcé `[#ID]`, `article_ids`)
  - `dossier_suggere: Optional[SuggestedCaseSchema]` (`case_id`, `code_ref`, `title`, `raison`).
- **Invariants & Nettoyage `[#ID]`** : Filtrage `article_ids` contre `{A.id} ∪ {cand.id}`, neutralisation des `[#N]` hallucinés en `[réf. N hors-fenêtre]`, normalisation garantissant au moins un `[#ID]` valide sur chaque élément, et vérification `dossier_suggere.case_id` contre les Dossiers ouverts.
- **Contrat API & UI** :
  - `POST /api/ai/articles/{article_id}/context-links` (`{ force_refresh }`) → retourne schéma + `cache_key`, `candidates_articles`, `cached`, `cached_at`.
  - Encart dédié dans `ReaderPane.tsx` avec `<CitedText>` cliquable et bouton 1-clic `Rattacher à {code_ref}` (`api.attachArticleToCase`).

### R3. Synthèse Comparée Multi-Sources par Cluster (`Desk` & `SITREP`)

- **Déclenchement** : Bouton `Comparer les sources` dans **SITREP** (`SitrepView.tsx` sur chaque cluster) et **Desk** (`FeedStream.tsx` dans la barre d'actions inférieure en vue grille/magazine et à droite en vue liste — hors du bouton `selectArticle` — et `ReaderPane.tsx` dans l'encart Corroboration), conditionné à `Boolean(ai_cluster_id || corroboration_count > 0)`.
- **Résolution & Budget IA (5 à 20 sources)** : Déduplication par `lower(source_name)` plafonnée à 20 sources distinctes ; gestion gracieuse si `2 <= nb_sources < 5` (`coverage_status: "partial"`, `coverage_note`), `400` si `< 2` sources. **1 seul appel IA**.
- **Schéma Pydantic (`ClusterComparisonSchema`)** :
  - `evenement_resume: str`
  - `faits_confirmes_par_tous: List[ConfirmedFactSchema]` (`fait`, `sources`, `article_ids`)
  - `points_divergents_ou_non_confirmes: List[DivergentPointSchema]` (`point`, `versions_en_presence`, `statut`: `divergent | non_confirme`, `article_ids`)
  - `angles_biais_par_source: List[SourceAngleSchema]` (`source_name`, `article_id`, `angle_editorial`, `biais_detecte`, `tons_ou_cadre`)
- **Contrat API & UI** :
  - `POST /api/ai/clusters/compare` (`{ cluster_key?, article_id?, force_refresh }`) → retourne schéma + `cache_key`, `cluster_key`, `sources_count`, `coverage_status`, `coverage_note`, `sources_meta`, `cached`, `cached_at`.
  - Modale partagée `ClusterCompareModal.tsx` affichant les 3 tableaux structurés avec `[#ID]` cliquables.

### R4. Pré-sélection Intelligente « Top 10 Revue » (`Revue SDAT → Mi-Journée 12h / Soirée`)

- **Déclenchement** : Bouton `Suggérer Top 10` dans `BulletinAtelierView.tsx` avec sélecteur **`6h` | `12h` | `24h`**.
- **Contrainte stricte de données & budget IA** :
  - **1 seul appel IA** envoyant **UNIQUEMENT les titres et clusters** de la fenêtre (jusqu'à 120 titres + 25 clusters). **Interdiction absolue** d'inclure `summary`, `content_clean`, `content_fr`, `analyst_note` ou `ai_summary` dans le prompt.
- **5 rubriques SDAT exactes (`SDAT_RUBRIQUES_LIST`)** :
  1. `I. SITUATION SÉCURITAIRE & OPÉRATIONS`
  2. `II. CORRIDOR MER ROUGE & SÉCURITÉ MARITIME`
  3. `III. DIPLOMATIE, IGAD & RELATIONS BILATÉRALES`
  4. `IV. ÉCONOMIE, PORTS & INFRASTRUCTURES STRATÉGIQUES`
  5. `V. VEILLE RÉGIONALE & SIGNAUX FAIBLES`
- **Contrat API & Décision 1-clic** :
  - `POST /api/ai/bulletin-top10` (`{ hours: 6|12|24, edition, force_refresh }`) → jusqu'à 10 suggestions (`article_id`, `rubrique` normalisée dans les 5 rubriques, `justification` 1 ligne, `priorite_rang`, `decision`).
  - `POST /api/ai/bulletin-top10/{article_id}/decide` (`{ decision: "accept"|"reject", rubrique?, cache_key? }`) :
    - `404` si `article_id` absent.
    - `accept` : validation de `rubrique` contre `SDAT_RUBRIQUES_LIST` (`400` si invalide, repli `sdat_rubrique` / `auto_classify_rubrique` si omise), parité `403` avec `toggle_bookmark` si `chief_pin_required` et `workflow_status == 'rejected'` pour non-Chef, mise à jour `is_bookmarked = 1`, `bulletin_included = 1`, `sdat_rubrique`, `workflow_status`, `audit_log` (`top10_ai_accepted`).
    - `reject` : marque `"rejected"` dans le cache Top 10 + `audit_log` (`top10_ai_rejected`), **sans modifier `articles.is_bookmarked`**.
    - Si `cache_key` omis, met à jour toutes les entrées actives `r4_top10` contenant `article_id`.

### R5. Graphe de Relations Sémantiques Qualifiées (`Cibles → Graphe`)

- **Déclenchement** : Sélecteur **`6h` | `12h` | `24h`** + bouton `Extraire relations IA` dans `EntityGraphPanel.tsx`.
- **Préservation de l'existant** : `GET /api/intelligence/graph` (co-occurrences déterministes) reste 100 % intact.
- **Extraction (`POST /api/ai/entities/semantic-graph`)** :
  - Sélectionne jusqu'à 40 dépêches clés de la fenêtre (`6h`/`12h`/`24h`) ; **1 seul appel IA**.
  - Retourne `summary`, `relations` (`source_actor`, `relation_label`, `relation_category`: `hostile|cooperation|diplomatie|economie|operation|autre`, `target_actor`, `evidence`, `article_ids`) et `extra_nodes` pour les acteurs absents du top-32 / `entity_aliases`, avec mapping canonique via `entity_aliases` et filtrage anti-boucles / `[#ID]` invalides.
- **UI (`EntityGraphPanel.tsx`)** :
  - Fusionne `cooccurrenceNodes` + `extra_nodes` (dédupliqués par `id`), ajoute `Autre` à `catFilter`, conserve les extrémités des arêtes sémantiques actives dans `visibleIds`, ajoute les contrôles calque (`Co-occurrences | Relations IA | Hybride`) et filtre par catégorie relationnelle, et trace les arêtes orientées courbées avec marqueurs fléchés `<marker>` et étiquettes `[relation_label]`.

---

## 4. Plan d'Exécution par Jalons (Propriété Disjointe)

| Jalon | Rôle | Périmètre & Fichiers Possédés (Disjoints) |
| :---: | :--- | :--- |
| **J1** | `teamwork_implementer` | `app/database.py` (`SCHEMA_VERSION=17`, `ai_module_cache`, purge 48h inconditionnelle), `app/services/ai_engine.py` (`_build_flat_json_template` récursif, `timeout_seconds`), `app/models/schemas.py`, `app/services/ai_analysis_modules.py` *(nouveau)* |
| **J2** | `teamwork_implementer` | `app/routers/ai_notifications.py` (`GET /api/ai/modules/cache`, endpoints R1–R5, mapping `400`/`403`/`404`/`503`/`502`). *`app/main.py` non modifié.* |
| **J3** | `teamwork_implementer` | `frontend/src/types/api.ts`, `frontend/src/api/client.ts` (`timeoutMs: 150_000` sur R1–R5), `frontend/src/components/ui/CitedText.tsx` *(nouveau)*, `frontend/src/components/desk/ClusterCompareModal.tsx` *(nouveau)* |
| **J4A** | `teamwork_implementer` | `frontend/src/components/sitrep/SitrepNarrativesPanel.tsx` *(nouveau)*, `frontend/src/components/sitrep/SitrepView.tsx` (R1 + R3), `frontend/src/components/entities/EntityGraphPanel.tsx` (R5) |
| **J4B** | `teamwork_implementer` | `frontend/src/components/desk/ReaderPane.tsx` (R2 + R3), `frontend/src/components/desk/FeedStream.tsx` (R3), `frontend/src/components/bulletin/BulletinAtelierView.tsx` (R4) |
| **J5** | `teamwork_test_writer` | `tests/test_ai_modules_v6.py` *(nouveau)*, `frontend/src/test/ai_modules.test.tsx` *(nouveau)* + validation complète pytest / tsc / vitest / vite build |

---

## 5. Commandes de Vérification & Recette

```bash
# 1. Contrôle branche exclusive
git branch --show-current   # doit afficher: feature/openveille-v6

# 2. Suite backend complète (incluant mocks LLM R1-R5, purge 48h, zéro scheduler)
.venv/bin/pytest -q

# 3. TypeScript, tests unitaires & build production frontend
cd frontend && npm run typecheck && npm run test -- --run && npm run build
```
