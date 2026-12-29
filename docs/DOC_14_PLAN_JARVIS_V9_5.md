# DOC 14 — Plan d'Implémentation du Copilote Opérationnel Proactif « Mode Jarvis » (OpenVeille V9.5)

**Destinataire :** Cellule Cyber & Veille Numérique — SDAT (Police Nationale de Djibouti)  
**Branche Git exclusive :** `feature/openveille-v6` (`main` strictement intacte)  
**Serveur local de référence :** `http://127.0.0.1:8090`  
**Modèle d'exploitation cible :** Tour / serveur Windows 100 % CPU (`docker compose up -d --build`), 0 GPU, Mode Administrateur unique (0 écran de login), purge stricte 48 h, 2 revues quotidiennes (Mi-Journée 12h & Soirée)  
**Date de cadrage :** Décembre 2026  
**Statut :** 📋 PLAN VALIDÉ (Jalon M0) — Préalable obligatoire avant toute modification de code  
**Documents associés :** [DOC 13 — Plan des Modules IA V6 (R1–R5)](DOC_13_PLAN_MODULES_IA_V6.md) · [DOC 11 — Architecture V6 & Guide d'exploitation](DOC_11_ARCHITECTURE_V6_ET_GUIDE_EXPLOITATION.md)

---

## 1. Contexte Opérationnel SDAT V9.5 & Contraintes Non-Négociables

### 1.1 Objectif opérationnel
Faire évoluer OpenVeille V9.5 en un **copilote opérationnel proactif (« Mode Jarvis »)** au profit de la Cellule Cyber & Veille Numérique de la **SDAT (Police Nationale de Djibouti)**. Jarvis doit **mettre en concordance en continu tous les flux hétérogènes** déjà collectés par OpenVeille afin de détecter précocement les menaces visant Djibouti, ses frontières et ses corridors stratégiques, **tout en respectant strictement l'enveloppe budgétaire Mammouth.ai Starter de 3 $/mois**.

### 1.2 Contraintes d'exploitation et d'architecture
- **Branche Git exclusive** : travailler uniquement sur `feature/openveille-v6`. Interdiction absolue de modifier, commiter ou fusionner sur `main`.
- **Déploiement cible 100 % CPU / Windows Docker** : exécution complète via `docker compose up -d --build` sans GPU, sans modèle local lourd obligatoire et sans dépendance ML bloquante.
- **Mode Administrateur unique (0 écran de login)** : aucun flux d'authentification ajouté ; compatibilité préservée avec le contrôle `require_chief_role` (`SDAT_CHIEF_PIN` vide par défaut → rôle `'chief'` actif, ou verrouillage optionnel sur les réglages sensibles).
- **Design System institutionnel** : conformité totale à **Palantir Blueprint × OpenCTI × IBM Plex** (`#111418`, `#1c2127`, `#252a31`, `#2f343c`, `#4c90f0`, rayons `2px–6px`, classes `.ov-card`, `.ov-tabular`, `.ov-mono`).
- **Rétention stricte 48 h** : toute donnée OSINT brute et toute donnée dérivée ou mise en cache par Jarvis expire à **48 h maximum** et est purgée de manière **inconditionnelle** par `purge_old_articles()`.
- **Fournisseur IA cible** : `openai_compat` via **Mammouth.ai** (`https://api.mammouth.ai/v1`, modèle `deepseek-v4.1-flash-1214`), budget Starter **3 $/mois**. Prise en charge native des replis existants (`ollama` local souverain, `gemini` `store=False`, `disabled` 100 % déterministe) et respect du **Mode Souverain Strict** (`opsec.is_sovereign_strict_mode()` bloquant les API cloud externes).
- **Cadence opérationnelle SDAT** : préparation proactive automatisée pour les deux revues quotidiennes **Mi-Journée (12h EAT)** et **Soirée**, avec pré-génération respectivement à **11h EAT** et **18h EAT** (UTC+3).
- **Non-régression absolue de l'existant** :
  - Préserver à 100 % les modules **R1–R5** (`app/services/ai_analysis_modules.py`, `app/routers/ai_notifications.py`), SITREP, Desk, Carte Tactique, Radar Cyber, SOCMINT et Labo Média.
  - Conserver l'invariant vérifié par `tests/test_ai_modules_v6.py::test_app_main_has_zero_background_jobs_for_r1_to_r5` : **`app/main.py` ne doit jamais importer ni référencer `ai_analysis_modules` ou les symboles R1–R5**. Le scheduler Jarvis est isolé dans son propre module `app/services/jarvis_scheduler.py`.
  - Conserver la signature et le type de retour `ai_engine.run_structured_ai(...) -> BaseModel` pour garantir la compatibilité des appelants R1–R5 et des tests unitaires existants.
  - Garantir dans l'UI que les composants transverses (`AppRail`, `TopHeader`, `CommandPalette`) tolèrent des réponses `fetch` partielles `{}` dans la suite Vitest existante (`gov_ui.test.tsx`, `ai_modules.test.tsx`).

---

## 2. Architecture du Pipeline Hybride à 2 Étages

L'architecture repose sur une séparation stricte entre un **Étage A déterministe (0 token LLM)** exécuté fréquemment sur l'ensemble des flux locaux, et un **Étage B LLM ciblé (« Mode Jarvis »)** sollicité uniquement sur seuils critiques, créneaux pré-revue ou demande explicite de l'analyste.

```
┌───────────────────────────────────────────────────────────────────────────────┐
│ COLLECTE MULTI-FLUX SQLITE (Fenêtre ≤ 48h : articles, SOCMINT, cyber, diffs) │
└───────────────────────────────────────┬───────────────────────────────────────┘
                                        ▼
┌───────────────────────────────────────────────────────────────────────────────┐
│ ÉTAGE A — Moteur Déterministe `jarvis_correlator.py` (100% CPU · 0 token LLM) │
│ 1. Normalisation & déduplication inter-tables (fb_post/articles, diff/monitor)│
│ 2. Classification sur 7 zones & corridors Djibouti (`DJIBOUTI_THREAT_ZONES`) │
│ 3. Anti-auto-corroboration (`origin_key` / `parent_article_id`)               │
│ 4. Regroupement en concordances, scoring [0..100], `concordance_key`          │
│ 5. Calcul `state_hash` → persistance `jarvis_concordances`                    │
└───────────────────┬───────────────────────────────────────┬───────────────────┘
                    │ Sous-seuil / state_hash inchangé      │ Déclencheur strict
                    ▼ (0 appel LLM)                         ▼
         [Restitution immédiate]           ┌────────────────────────────────────┐
                                           │ ÉTAGE B — `jarvis_engine.py`       │
                                           │ 1. Cache `state_hash`/`query_hash` │
                                           │ 2. Verrou `asyncio.Lock` & Budget  │
                                           │ 3. Appel LLM hors connexion SQLite │
                                           │ 4. Scrub anti-hallucination        │
                                           │    `verify_and_scrub_jarvis_citations`
                                           │ 5. Fallback extractif si blocage   │
                                           └────────────────────────────────────┘
```

### 2.1 Étage A — Moteur Déterministe de Pré-Scoring & Concordance (0 Token LLM)

Nouveau module : `app/services/jarvis_correlator.py` (100 % CPU, 0 requête réseau, 0 appel LLM).

#### 2.1.1 Référentiel Géostratégique & Menaces Djibouti (`DJIBOUTI_THREAT_ZONES`)
7 zones/domaines canoniques couverts par des expressions régulières Unicode précompilées (FR / EN / AR / AM / SO), s'appuyant sur `geo_engine.STRATEGIC_LOCATIONS` et `entity_engine` :

| # | Identifiant (`zone_id`) | Intitulé opérationnel | Lieux, axes & signaux couverts | Acteurs & menaces ciblés |
| :-: | :--- | :--- | :--- | :--- |
| 1 | `corridor_ethiopie` | Corridor Éthiopie (Addis–Djibouti, Galafi, Guelileh, Afar, Amhara) | `Addis-Abeba`, `Addis Ababa`, `corridor Addis-Djibouti`, `Galafi`, `Guelileh`, `Dire Dawa`, `Semera`, `Afar`, `Amhara`, `Bahir Dar`, `Gondar`, `Mekelle`, `Tigré`, `Tigray`, `Oromia`, `Jijiga`, `Dikhil`, `Ali Sabieh`, `chemin de fer`, `EDR`, `غالافي`, `ጋላፊ` | `Abiy Ahmed`, `FANO`, `TPLF`, `OLA / OLF-Shene` |
| 2 | `frontiere_somalie_somaliland` | Frontière Somalie & Somaliland (Loyada, Zeila, Berbera) | `Loyada`, `Lowya Caddo`, `Zeila`, `Saylac`, `Berbera`, `Hargeisa`, `Somaliland`, `Somalie`, `Somalia`, `Mogadiscio`, `Mogadishu`, `Las Anod`, `Puntland`, `Bosaso`, `Garowe`, `Kismayo`, `لويادا`, `زيلع`, `بربرة` | `Al-Shabaab`, `Al-Chabab`, `Hassan Sheikh Mohamud`, `AUSSOM / ATMIS` |
| 3 | `frontiere_erythree` | Frontière Érythrée (Ras Doumeira, Assab) | `Ras Doumeira`, `Doumeira`, `Dumeira`, `Assab`, `Aseb`, `Massawa`, `Asmara`, `Érythrée`, `Eritrea`, `Obock` (voisinage nord), `رأس دميرة`, `عصب` | `Isaias Afwerki` |
| 4 | `maritime_mer_rouge_yemen` | Mer Rouge, Détroit de Bab el-Mandeb, Golfe d'Aden & Yémen | `Bab el-Mandeb`, `Bab-el-Mandeb`, `Bab al-Mandab`, `Mer Rouge`, `Red Sea`, `Golfe d'Aden`, `Gulf of Aden`, `Périm`, `Mayyun`, `Hodeïda`, `Hodeidah`, `Mokha`, `Aden`, `Sanaa`, `Yémen`, `Yemen`, `câble sous-marin`, `submarine cable`, `subsea cable`, `باب المندب`, `البحر الأحمر` | `Houthis / Ansar Allah`, `Yahya Saree`, `EUNAVFOR Aspides`, `AQPA / AQAP` |
| 5 | `ports_bases_djibouti` | Ports, Infrastructures & Bases Militaires (Djibouti) | `Djibouti`, `Djibouti-Ville`, `Port de Doraleh`, `Doraleh`, `SGTD`, `DMP`, `DPFZA`, `Damerjog`, `Tadjourah`, `Obock`, `Camp Lemonnier`, `Lemonnier`, `base militaire`, `Chabelley`, `FAD`, `Forces Armées Djiboutiennes`, `Garde-Côtes`, `Djibouti Telecom`, `جيبوتي`, `دوراليه` | `Ismail Omar Guelleh`, `Mahamoud Ali Youssouf` |
| 6 | `cyber_surface_dj` | Cybermenaces Surface `.dj`, Infrastructures Critiques & IOCs | `cyber_iocs` (rattachés à un article régional ou `.dj`/CVE critiques), `cyber_surface_alerts` (`crt_lookalike` ou `threat_claim` ciblant `.dj`, `djiboutitelecom`, `presidence`, `police`, `doraleh`, `lanation`, `evisa`, banques), `cyber_advisories` matchés au parc (`matched_techs_json != '[]'`), `cyber_threat_feeds` (`is_regional = 1`), mentions `.dj`, `ransomware`, `phishing`, `ddos`, `exfiltration`, `apt`, `sabotage câble` | Groupes APT, ransomwares, domaines typosquattés `.dj` |
| 7 | `terrorisme_trafics_desinfo` | Menaces Terroristes, Trafics Transfrontaliers & Désinformation | Terrorisme (`al-shabaab`, `aqpa`, `houthis`, `attentat`, `ied`, `missile`, `drone`, `frappe`, `embuscade`, `otage`, `cellule terroriste`), Trafics (`trafic d'armes`, `contrebande`, `trafic de migrants`, `passeurs`, `stupéfiants`, `khat`, `saisie douanière`, `blanchiment`), Désinformation (`image_recycled_flag = 1`, posts FB supprimés/édités, événements FB `name_changed`/`bio_changed`/`followers_spike`...) | Cellules terroristes, réseaux de contrebande, campagnes coordonnées |

#### 2.1.2 Collecte Multi-Flux Unifiée & Déduplications Exactes
Sur la fenêtre `hours ∈ [1..48]` (défaut `24h`, bornée par `retention_cutoff = utc_offset_iso(hours=min(hours, retention_raw_hours))`), toutes les entrées sont normalisées en `SignalRecord` à partir des 5 flux SQLite :

1. **Articles & Dépêches (`article:{id}`)** depuis `articles` (+ `article_tags` + `sources`, `published_at >= retention_cutoff`) :
   - Routage exact de `flux_type` selon `articles.engine` :
     - `engine == 'facebook'` → `flux_type = "socmint_fb"`
     - `engine == 'monitor'` → `flux_type = "page_diff"`
     - tout autre moteur (`rss`, `google`, `bing`, `telegram`, `webfeed`, `youtube`, `direct`, etc.) → `flux_type = "article"`.
   - Conservation de `url` et `guid_hash` pour les déduplications inter-tables.
2. **Posts SOCMINT Facebook (`fb_post:{id}`)** depuis `facebook_page_posts` JOIN `facebook_watched_pages` (`is_active = 1`, `published_at >= retention_cutoff OR deleted_detected_at >= retention_cutoff OR edited_detected_at >= retention_cutoff`) :
   - **Déduplication exacte avec `articles`** : calcul de `sha256(f"fb_post:{post_uid}")`. Si ce hash existe déjà dans `articles.guid_hash` (`engine = 'facebook'`), les métadonnées SOCMINT (`is_deleted`, `is_edited`, `iocs_json`, `phones_json`) sont fusionnées sur le signal `article:{id}` sans créer un doublon `fb_post:{id}` ; sinon émission de `fb_post:{id}` (`flux_type = "socmint_fb"`).
3. **Événements SOCMINT Facebook (`fb_event:{id}`)** depuis `facebook_page_events` JOIN `facebook_watched_pages` (`detected_at >= retention_cutoff`, `flux_type = "socmint_fb"`) :
   - Couvre l'intégralité des types d'événements réels : `name_changed`, `avatar_changed`, `bio_changed`, `followers_spike`, `page_unavailable`, `page_restored`, `post_edited`, `post_deleted`, `post_restored`.
4. **Signaux Cyber (`ioc:{id}`, `surface:{id}`, `advisory:{id}`, `threat_feed:{id}`, `flux_type = "cyber"`)**, tous strictement bornés à `retention_cutoff` (≤ 48 h) :
   - `cyber_iocs` (`first_seen_at >= retention_cutoff`) : porte `parent_article_id = article_id` si non nul.
   - `cyber_surface_alerts` (`detected_at >= retention_cutoff`, quelle que soit la valeur de `status`, donc y compris `'open'`, jamais au-delà de 48 h) : si `alert_type == 'threat_claim'` et `indicator LIKE 'ARTICLE-%'`, extraction du `parent_article_id` depuis le préfixe `ARTICLE-{id}:...`.
   - `cyber_advisories` (`published_at >= retention_cutoff` et `matched_techs_json != '[]'`).
   - `cyber_threat_feeds` (`published_at >= retention_cutoff` et `is_regional = 1`).
5. **Surveillance Pages Officielles & PDF Diff (`diff:{id}`, `flux_type = "page_diff"`)** depuis `page_monitor_events` JOIN `page_monitors` (`created_at >= retention_cutoff`) :
   - **Déduplication exacte avec `articles` (`engine = 'monitor'`)** : si une ligne `articles` existe avec `engine = 'monitor'`, `url LIKE '%#diff-%'` et `source_name = 'Diff • ' || page_monitors.name` dans la même fenêtre temporelle (`±10 min` autour de `page_monitor_events.created_at`), le signal redondant `diff:{id}` n'est pas ré-émis (l'article `[Changement Officiel]` déjà typé `flux_type = "page_diff"` le porte). En revanche, les articles `[PDF]` (`source_name LIKE 'PDF Officiel • %'`), qui ne génèrent pas de ligne `page_monitor_events` dédiée, sont intégralement conservés.

#### 2.1.3 Algorithme de Concordance, Anti-Auto-Corroboration & Scoring `[0..100]`
1. **Liaison en composantes connexes (`jarvis_concordances`)** :
   - Deux signaux `S1`, `S2` dans la fenêtre temporelle sont reliés s'ils partagent au moins **une zone commune** (ou si l'un relève de `cyber_surface_dj` en visant une entité/institution de l'autre) **ET** au moins un ancrage concret :
     - ≥ 1 entité canonique commune, **OU**
     - ≥ 1 poste frontalier / lieu exact commun (`Galafi`, `Guelileh`, `Loyada`, `Doraleh`, `Bab el-Mandeb`, etc.), **OU**
     - ≥ 1 IOC / domaine `.dj` / CVE / marque commune, **OU**
     - même `ai_cluster_id`, **OU**
     - chevauchement sémantique ≥ 2 tokens significatifs (`clustering.extract_semantic_tokens`) ou indice de Jaccard ≥ `0.22`.
   - Un signal **mono-flux critique** (ex. `crt_lookalike` critique visant une institution `.dj`, `threat_claim` ransomware Djibouti, ou alerte prioritaire terrorisme frontalière) peut former une concordance autonome `mono_flux_critique` si son score atteint `>= 45`.
2. **Règle d'anti-auto-corroboration (Signaux Cyber Dérivés d'Articles)** :
   - Tout signal porte un `origin_key` canonique : pour un `cyber_iocs` issu d'un `article_id` ou un `cyber_surface_alerts` (`threat_claim`) issu de `ARTICLE-{id}:...`, si `article:{id}` est présent dans la même concordance, `origin_key` pointe vers l'article parent `article:{id}`.
   - Conséquence stricte : un couple `(article:42, ioc:10)` dérivé du même article ne compte ni comme un 2e flux indépendant (`distinct_flux_count` reste 1), ni comme une 2e source indépendante (`distinct_sources_count` reste 1), et ne peut pas déclencher à lui seul l'auto-analyse LLM.
3. **Formule déterministe de scoring (`threat_score ∈ [0..100]`)** :
   - `base_zone` : `+20` (zone directe Djibouti / postes frontières / ports / Bab el-Mandeb / `.dj`), `+12` (corridor régional élargi).
   - `corroboration_flux` : `+15 * (distinct_flux_count - 1)` (plafonné à `+40`) + `+4 * min(distinct_sources_count - 1, 4)` (plafonné à `+16`).
   - `threat_cue` : `+20` (`terrorisme`), `+18` (`cyber` KEV / lookalike `.dj` / `threat_claim`), `+16` (`maritime` / câble sous-marin / attaque), `+15` (`frontalier`), `+14` (`trafics`), `+12` (`desinformation` / image recyclée / post FB supprimé ou drift).
   - `recency_boost` : `+8` si dernier signal ≤ 6h, `+4` si ≤ 12h.
   - Classification de sévérité : `critical` (`>= 75`), `high` (`55..74`), `medium` (`35..54`), `low` (`< 35`).
4. **Identifiants stables de déduplication** :
   - `concordance_key = "jrv_" + sha1(f"{zone_id}|{'_'.join(sorted(anchor_tokens)[:4])}")[:12]`
   - `state_hash = sha256("|".join(sorted(source_refs)) + f"|{threat_score}")[:24]`
   - Tant que `state_hash` ne varie pas entre deux cycles, aucune ré-analyse LLM n'est déclenchée.

---

### 2.2 Étage B — Couche LLM Ciblée (« Mode Jarvis »)

Nouveau module : `app/services/jarvis_engine.py`.

#### 2.2.1 Trois déclencheurs stricts (zéro appel hors de ces cas)
1. **Seuil critique automatique (`critical_threshold`)** :
   - `threat_score >= auto_trigger_threshold` (défaut `75`)
   - **ET** `(distinct_sources_count >= 2 OR has_independent_critical_cyber)` *(où `has_independent_critical_cyber` désigne exclusivement un `crt_lookalike` critique `.dj`, un `cyber_advisories` `is_kev = 1` matché au parc ou un `cyber_threat_feeds` `is_regional = 1` critique — jamais un simple signal dérivé d'un unique article)*
   - **ET** `auto_analyze_critical == True`
   - **ET** `llm_state_hash != state_hash`
   - **ET** budget et cooldown (`min_auto_cooldown_minutes = 30`) respectés.
   - *Sous le seuil* : **0 appel LLM automatique**.
2. **Briefings proactifs pré-revue (`midday` / `evening`)** :
   - Fenêtres EAT (UTC+3) configurables : `midday_hour_eat = 11` (prépare la revue de Mi-Journée 12h) et `evening_hour_eat = 18` (prépare la revue de Soirée).
   - **Idempotence journalière** sur `(briefing_date_eat, slot)` : maximum 1 briefing automatique par créneau et par jour ; si `state_hash` inchangé et `force_refresh=False`, restitution directe depuis `jarvis_briefings` (`0` token).
   - **Indépendant du cooldown critique** : le `min_auto_cooldown_minutes` (30 min) s'applique uniquement aux auto-triggers `critical_threshold`, jamais aux briefings pré-revue de 11h/18h.
   - Également invocable à la demande via `POST /api/jarvis/briefings/generate`.
3. **Requête ou action explicite de l'analyste (`analyst_query` / `manual_concordance`)** :
   - Analyse manuelle ciblée sur une concordance (`POST /api/jarvis/concordances/{concordance_key}/analyze`) avec cache par `state_hash`.
   - Question en langage naturel dans le Copilote (`POST /api/jarvis/query`) avec clé de cache `query_hash = sha256(f"{question_norm}|{zone_filter}|{hours}|{context_state_hash}")` où `question_norm` est la question normalisée (minuscules, espaces condensés) et `context_state_hash` le hash des concordances/références actives dans le périmètre `(zone_filter, hours)`.

#### 2.2.2 Validation Post-LLM Anti-Hallucination (`verify_and_scrub_jarvis_citations`)
Chaque signal injecté dans le prompt LLM est préfixé par sa référence canonique exacte : `[article:ID]`, `[fb_post:ID]`, `[fb_event:ID]`, `[ioc:ID]`, `[surface:ID]`, `[advisory:ID]`, `[threat_feed:ID]`, `[diff:ID]`.

Après réception et validation Pydantic, `verify_and_scrub_jarvis_citations(schema_obj, valid_refs_index)` est exécuté systématiquement sur **tous** les schémas (`JarvisConcordanceAiSchema`, `JarvisBriefingAiSchema`, `JarvisQueryAiSchema`) :
1. **Filtrage strict de `cited_refs`** :
   - Accepte les formes `[type:ID]`, `type:ID` nu, `[#ID]` et `#ID` nu (mappés vers `article:ID`).
   - Ne conserve que les références présentes dans `valid_refs_index` (préalablement vérifié contre les lignes SQLite réelles chargées pour la requête) et déduplique en préservant l'ordre.
2. **Assainissement de l'ensemble des champs texte libres et listes de chaînes** (`threat_assessment`, `zone_impact`, `cross_flux_synthesis`, `recommended_actions[]`, `headline`, `executive_brief`, `priority_zones[]`, `watchpoints_next_12h[]`, `answer`, `key_findings[]`, `confidence_note`) :
   - Scanne toute occurrence de `[type:ID]`, `type:ID` ou `[#ID]`.
   - Normalise les références valides sous la forme canonique `[type:ID]`.
   - Remplace **toute référence absente de SQLite / hors-contexte** par `[réf. invalide filtrée]` et incrémente le compteur `stripped_citations_count`.
3. **Résolution structurée** : construit `verified_sources: List[JarvisSourceRef]` (`ref_id`, `source_type`, `source_id`, `title`, `source_name`, `published_at`, `url`) pour alimenter les liens profonds UI.

#### 2.2.3 Dégradation Gracieuse (Hors-ligne / Mode Souverain Strict / Budget Épuisé)
Si `provider == 'disabled'`, `blocked_by_sovereign_mode == True`, `monthly_spent_usd >= monthly_budget_usd`, `daily_calls >= daily_max_calls`, `daily_spent_usd >= daily_soft_cap_usd`, cooldown actif, ou erreur réseau/HTTP fournisseur :
- **Aucune exception 500** sur l'interface Cockpit : repli immédiat vers la **synthèse extractive déterministe Stage A**, retournant `llm_used: false` et un code explicite `fallback_reason` ∈ `{"budget_exhausted", "daily_cap", "ai_disabled", "sovereign_strict", "cooldown", "provider_error"}`.

---

## 3. Stratégie de Maîtrise des Coûts & Estimation Chiffrée (Budget 3 $/mois)

### 3.1 Comptabilité tokens & sûreté concurrence (`ai_engine.py` + `jarvis_engine.py`)
1. **Évolution rétrocompatible de `app/services/ai_engine.py`** :
   - Ajout de `run_structured_ai_with_usage(system_prompt, user_prompt, schema_cls, timeout_seconds=None) -> Tuple[BaseModel, Dict[str, Any]]`.
   - En cas d'auto-réparation 1-shot dans `_call_openai_compat_json`, **cumuler** les `prompt_tokens` et `completion_tokens` de la 1re tentative **et** de la tentative de réparation (lus depuis `data.get("usage")`, avec fallback déterministe `ceil(len(chars) / 3.8)` si le fournisseur omet `usage`).
   - `run_structured_ai(...)` délègue ou préserve exactement son contrat `-> BaseModel` pour 100 % de rétrocompatibilité avec R1–R5.
2. **Verrouillage asynchrone et hygiène SQLite** :
   - Verrou dédié `_JARVIS_BUDGET_LOCK = asyncio.Lock()` encadrant la vérification/réservation de budget et l'écriture du ledger.
   - **Zéro connexion SQLite ouverte pendant un `await` réseau** :
     1. Transaction SQLite courte (fermée avant réseau) : lecture contexte, lookup cache `state_hash`/`query_hash`, contrôle budget/cooldown.
     2. Appel HTTP asynchrone LLM hors connexion SQLite.
     3. Nouvelle transaction SQLite courte sous `_JARVIS_BUDGET_LOCK` : persistance résultat + écriture `jarvis_llm_ledger`.

### 3.2 Paramètres de garde-fou (`app_settings['jarvis_config']`)
| Paramètre | Valeur par défaut | Rôle de protection |
| :--- | :---: | :--- |
| `monthly_budget_usd` | `3.00` | Plafond mensuel strict aligné Mammouth.ai Starter |
| `daily_soft_cap_usd` | `0.12` | Plafond journalier ($0.12 × 30j = $3.60 max théorique, modulé par plafond mensuel) |
| `daily_max_calls` | `20` | Plafond volumétrique quotidien d'appels LLM Jarvis |
| `min_auto_cooldown_minutes` | `30` | Cooldown entre auto-analyses `critical_threshold` (n'affecte pas les briefings 11h/18h) |
| `auto_analyze_critical` | `true` | Active/désactive l'auto-enrichissement Stage B sur seuil critique |
| `auto_trigger_threshold` | `75` | Score minimal `[0..100]` requis pour auto-déclenchement |
| `proactive_briefings_enabled` | `true` | Active la génération automatique 11h EAT / 18h EAT |
| `midday_hour_eat` / `evening_hour_eat` | `11` / `18` | Heures EAT (UTC+3) préparatoires aux revues 12h & Soirée |
| `price_per_1m_input_usd` | `0.30` | Tarif de référence entrée (`deepseek-v4.1-flash-1214`) |
| `price_per_1m_output_usd` | `0.90` | Tarif de référence sortie |
| `max_prompt_chars` | `9500` | Troncature stricte du contexte injecté (~2 500 tokens max en entrée) |

### 3.3 Modèle de coût unitaire & simulation mensuelle
- **Coût moyen par appel Jarvis** (contexte borné à `max_prompt_chars = 9 500` car.) :
  - Entrée : **~2 500 tokens** × `$0.30 / 1 000 000` = **`$0.00075`**
  - Sortie JSON plate : **~500 tokens** × `$0.90 / 1 000 000` = **`$0.00045`**
  - **Coût total moyen par appel = `~$0.00120`** (marge jusqu'à `~$0.0025` en cas de réparation 1-shot).

| Scénario mensuel (30 jours) | Appels / jour | Tokens IN / mois | Tokens OUT / mois | Coût estimé / mois | Statut budget `$3.00` |
| :--- | :---: | :---: | :---: | :---: | :---: |
| **Nominal SDAT** (2 briefings 11h/18h + ~3 alertes critiques + ~4 requêtes analyste) | ~9 appels/j (270/mois) | ~675 000 | ~135 000 | **~$0.32 / mois** | ✅ Large marge (~11 % du budget) |
| **Crise régionale soutenue** (2 briefings + ~6 critiques cooldown 30 min + ~10 requêtes, cache `state_hash` actif) | ~18 appels/j (540/mois) | ~1 350 000 | ~270 000 | **~$0.65 / mois** | ✅ Large marge (~22 % du budget) |
| **Plafond dur maximal (hard cap)** (`daily_max_calls = 20`, avec 20 % d'auto-réparation 1-shot) | 20 appels/j (600/mois) | ~1 800 000 | ~360 000 | **~$0.86 / mois** (bloqué avant `$3.00` même sur prompts longs à `$0.004/appel`) | ✅ Garanti `<= $3.00 / mois` |

Grâce à la combinaison **Stage A 0-token + cache `state_hash`/`query_hash` + troncature 9 500 car. + cooldown 30 min + plafond journalier (`$0.12` / `20 appels`) + consolidation `jarvis_budget_rollups`**, le budget Starter de **3,00 $/mois** est mathématiquement sécurisé tout en conservant de la réserve pour les appels manuels ponctuels R1–R5.

---

## 4. Évolutions Schéma SQLite (`SCHEMA_VERSION = 18`) & Purge Stricte 48h

Fichier : `app/database.py` (`SCHEMA_VERSION = 18`, bloc de migration pour `current_version < 18`).

### 4.1 Nouvelles tables SQLite
1. **`jarvis_concordances`** :
   - Colonnes : `id INTEGER PRIMARY KEY AUTOINCREMENT`, `concordance_key TEXT NOT NULL UNIQUE`, `zone_id TEXT NOT NULL`, `zone_label TEXT NOT NULL`, `threat_type TEXT NOT NULL`, `severity TEXT NOT NULL`, `threat_score INTEGER NOT NULL`, `title TEXT NOT NULL`, `summary_deterministic TEXT NOT NULL`, `ai_analysis_json TEXT DEFAULT ''`, `source_refs_json TEXT NOT NULL DEFAULT '[]'`, `flux_types_json TEXT NOT NULL DEFAULT '[]'`, `entities_json TEXT NOT NULL DEFAULT '[]'`, `geo_points_json TEXT NOT NULL DEFAULT '[]'`, `state_hash TEXT NOT NULL`, `llm_analyzed INTEGER DEFAULT 0`, `llm_state_hash TEXT DEFAULT ''`, `status TEXT NOT NULL DEFAULT 'active'` (`active|acknowledged|dismissed`), `first_seen_at TEXT NOT NULL`, `last_seen_at TEXT NOT NULL`, `created_at TEXT NOT NULL`, `updated_at TEXT NOT NULL`, `expires_at TEXT NOT NULL`.
   - Index sur `(zone_id, threat_score DESC)`, `(expires_at)`, `(status)`.
2. **`jarvis_briefings`** :
   - Colonnes : `id INTEGER PRIMARY KEY AUTOINCREMENT`, `briefing_key TEXT NOT NULL UNIQUE`, `slot TEXT NOT NULL` (`midday|evening|manual`), `briefing_date_eat TEXT NOT NULL`, `window_hours INTEGER NOT NULL`, `state_hash TEXT NOT NULL`, `llm_used INTEGER DEFAULT 0`, `provider TEXT DEFAULT ''`, `model TEXT DEFAULT ''`, `payload_json TEXT NOT NULL`, `source_refs_json TEXT NOT NULL DEFAULT '[]'`, `created_at TEXT NOT NULL`, `expires_at TEXT NOT NULL`.
3. **`jarvis_query_cache`** :
   - Colonnes : `query_hash TEXT PRIMARY KEY`, `question_norm TEXT NOT NULL`, `zone_filter TEXT DEFAULT ''`, `state_hash TEXT NOT NULL`, `llm_used INTEGER DEFAULT 0`, `payload_json TEXT NOT NULL`, `source_refs_json TEXT NOT NULL DEFAULT '[]'`, `created_at TEXT NOT NULL`, `expires_at TEXT NOT NULL`.
4. **`jarvis_llm_ledger`** :
   - Colonnes : `id INTEGER PRIMARY KEY AUTOINCREMENT`, `call_type TEXT NOT NULL`, `cache_key TEXT DEFAULT ''`, `provider TEXT NOT NULL`, `model TEXT DEFAULT ''`, `input_tokens INTEGER DEFAULT 0`, `output_tokens INTEGER DEFAULT 0`, `est_cost_usd REAL DEFAULT 0.0`, `is_auto INTEGER DEFAULT 0`, `status TEXT NOT NULL`, `created_at TEXT NOT NULL`, `expires_at TEXT NOT NULL`.
5. **`jarvis_budget_rollups`** :
   - Colonnes : `period_month TEXT NOT NULL`, `period_date TEXT NOT NULL`, `purged_calls INTEGER DEFAULT 0`, `purged_auto_calls INTEGER DEFAULT 0`, `purged_input_tokens INTEGER DEFAULT 0`, `purged_output_tokens INTEGER DEFAULT 0`, `purged_cost_usd REAL DEFAULT 0.0`, `updated_at TEXT NOT NULL`, `PRIMARY KEY (period_month, period_date)`.
   - *Invariant confidentialité/rétention* : ne contient **exclusivement** que des compteurs numériques agrégés (zéro texte OSINT, zéro titre, zéro identifiant source), à l'image de `daily_activity_metrics`.

### 4.2 Comportement inconditionnel de `purge_old_articles()`
Dans `app/database.py::purge_old_articles(raw_hours, qualified_days)`, le bloc Jarvis s'exécute **systématiquement hors du `if to_delete:`** (même si `0` article est supprimé) :
1. **Consolidation anti-dépassement budgétaire puis purge de `jarvis_llm_ledger`** :
   - Agréger par `(substr(created_at, 1, 7), substr(created_at, 1, 10))` dans `jarvis_budget_rollups` (via `INSERT ... ON CONFLICT(period_month, period_date) DO UPDATE SET ...`) toutes les lignes de `jarvis_llm_ledger` répondant à `expires_at < now_iso OR created_at < raw_cutoff`.
   - Supprimer ces lignes : `DELETE FROM jarvis_llm_ledger WHERE expires_at < ? OR created_at < ?`.
2. **Purge des tables de données/caches Jarvis** :
   - `DELETE FROM jarvis_concordances WHERE expires_at < ? OR last_seen_at < ?` (avec `(now_iso, raw_cutoff)`).
   - `DELETE FROM jarvis_briefings WHERE expires_at < ? OR created_at < ?` (avec `(now_iso, raw_cutoff)`).
   - `DELETE FROM jarvis_query_cache WHERE expires_at < ? OR created_at < ?` (avec `(now_iso, raw_cutoff)`).
3. **Entretien glissant de `jarvis_budget_rollups`** :
   - `DELETE FROM jarvis_budget_rollups WHERE period_date < ?` (au-delà de 90 jours).
4. **Bornage strict à l'écriture** :
   - Toute insertion dans `jarvis_briefings`, `jarvis_query_cache` et `jarvis_llm_ledger` garantit `expires_at <= created_at + min(ttl_hours, RETENTION_RAW_HOURS)`.
   - Pour `jarvis_concordances` (`INSERT` et `ON CONFLICT(concordance_key) DO UPDATE`), `expires_at` est borné à `min(now + ttl, last_seen_at + RETENTION_RAW_HOURS)` afin de ne pas supprimer prématurément une concordance active alimentée par de nouveaux signaux tout en garantissant son expiration à 48h dès que son dernier signal vieillit.

---

## 5. Contrats API (`/api/jarvis/*`), Schémas Pydantic & Scheduler Dédié

### 5.1 Routeur FastAPI `app/routers/jarvis.py`
Enregistré dans `app/main.py` via `application.include_router(jarvis.router)`.

| Méthode & Route | Payload / Query | Réponse & Règles |
| :--- | :--- | :--- |
| `GET /api/jarvis/overview` | `?hours=24&zone=all&min_score=0` | Retourne `{ zones, concordances, latest_briefings, budget, settings, generated_at }`. **0 appel LLM**. |
| `POST /api/jarvis/correlate` | `{ hours: 6\|12\|24\|48 = 24, allow_auto_llm: bool = true }` | Exécute Stage A (+ au plus 1 appel critique Stage B si seuil atteint et autorisé). |
| `POST /api/jarvis/concordances/{concordance_key}/analyze` | `{ force_refresh: bool = false }` | Analyse Stage B ciblée (hit cache `state_hash` si inchangé, ou repli extractif si budget/IA off ; `404` si clé inconnue). |
| `PATCH /api/jarvis/concordances/{concordance_key}/status` | `{ status: "active"\|"acknowledged"\|"dismissed" }` | Met à jour le statut et enregistre une entrée chaînée dans `audit_log`. |
| `POST /api/jarvis/briefings/generate` | `{ slot: "midday"\|"evening"\|"manual" = "manual", hours: 6\|12\|24 = 12, force_refresh: bool = false }` | Génère ou restitue le briefing Mi-Journée / Soirée / Manuel avec citations vérifiées. |
| `POST /api/jarvis/query` | `{ question: str, zone_id: Optional[str] = None, hours: 6\|12\|24\|48 = 24, force_refresh: bool = false }` | Réponse Copilote sourcée et vérifiée (`422` si question vide). |
| `GET /api/jarvis/budget` | — | Télémétrie mensuelle (`rollups + ledger vivant`), compteurs du jour, état du circuit-breaker. |
| `PUT /api/jarvis/settings` | Champs `JarvisSettingsUpdate` | Protégé par `Depends(require_chief_role)`. Met à jour `jarvis_config` et journalise dans `audit_log`. |

### 5.2 Schémas Pydantic plats (compatibles DeepSeek / Mammouth.ai)
Dans `app/models/schemas.py` :
- **Schémas LLM structurés (plats)** :
  - `JarvisConcordanceAiSchema` : `threat_assessment: str`, `zone_impact: str`, `cross_flux_synthesis: str`, `recommended_actions: List[str]`, `cited_refs: List[str]`
  - `JarvisBriefingAiSchema` : `headline: str`, `executive_brief: str`, `priority_zones: List[str]`, `watchpoints_next_12h: List[str]`, `cited_refs: List[str]`
  - `JarvisQueryAiSchema` : `answer: str`, `key_findings: List[str]`, `confidence_note: str`, `cited_refs: List[str]`
- **Schémas d'entrée/sortie API** : `JarvisSourceRef`, `JarvisCorrelateRequest`, `JarvisAnalyzeRequest`, `JarvisStatusUpdateRequest`, `JarvisBriefingRequest`, `JarvisQueryRequest`, `JarvisSettingsUpdate`.

### 5.3 Scheduler dédié (`app/services/jarvis_scheduler.py`) & Invariant AST
- Nouveau module `app/services/jarvis_scheduler.py` exposant `async def run_jarvis_background_cycle() -> Dict[str, Any]` :
  1. Exécute le moteur Stage A (`correlate_recent_signals(hours=24)`) — **0 token**.
  2. Vérifie les fenêtres pré-revue EAT (`11h` `midday`, `18h` `evening`) pour générer les briefings manquants du jour (idempotence par `(briefing_date_eat, slot)`).
  3. Sinon, déclenche au plus **1** analyse critique Stage B si une concordance remplit toutes les conditions (`threat_score >= threshold`, sources indépendantes, budget & cooldown ok).
- Dans `app/main.py` (`lifespan`, lorsque `not settings.disable_scheduler`), enregistrement du seul job `_job_jarvis_cycle` (`interval`, `minutes=25`, `id="jarvis_cycle_job"`).
- **Respect strict de l'invariant AST** : `app/main.py` n'importe ni `ai_analysis_modules` ni aucun identifiant R1–R5 (`test_app_main_has_zero_background_jobs_for_r1_to_r5` reste 100 % vert).

---

## 6. Écrans, Navigation & UX Cockpit Jarvis (`frontend/`)

Respect intégral du thème **Palantir Blueprint × OpenCTI × IBM Plex**, sans écran de login (Mode Administrateur unique).

### 6.1 Intégration Navigation & Store
- `frontend/src/stores/useDeskStore.ts` :
  - Ajout de `"jarvis"` au type `AppSection`.
  - Ajout de `activeSourcesTab: "health" | "list" | "discover" | "webfeed" | "youtube" | "audio" | "monitors" | "catalog" | "opml"` et `setActiveSourcesTab` (défaut `"health"`).
- `frontend/src/components/settings/SourcesManagerView.tsx` : synchronisation de l'onglet affiché avec `activeSourcesTab` du store pour permettre l'ouverture directe sur `"monitors"` (Surveillance Pages/PDF Diff).
- `frontend/src/components/layout/AppRail.tsx` : ajout de l'entrée `"Jarvis"` dans le groupe `Veille` avec badge numérique discret pour les concordances critiques actives (appel `api.getJarvisOverview()` tolérant `{}` / échec silencieux dans les tests unitaires).
- `frontend/src/components/layout/TopHeader.tsx` : libellé `"Jarvis · Copilote SDAT"`.
- `frontend/src/components/ui/CommandPalette.tsx` : action rapide `"Copilote Jarvis — Concordance & Menaces Djibouti"`.
- `frontend/src/App.tsx` : ajout de `"jarvis"` dans la liste blanche `?section=...` et rendu de `<JarvisCockpitView />`.

### 6.2 Architecture de `frontend/src/components/jarvis/JarvisCockpitView.tsx`
1. **Bandeau Télémétrie & Budget IA** :
   - Affichage du fournisseur/modèle actif (`deepseek-v4.1-flash-1214` / `ollama` / `Hors-ligne`), jauge budgétaire `$X.XX / $3.00`, appels du jour (`N / 20`), indicateur d'état circuit-breaker, bouton `"Corréler maintenant (0 token)"`, et panneau pliable de réglage (`PUT /api/jarvis/settings` : seuils, cooldown, heures EAT 11h/18h, toggle auto-critique).
2. **Matrice Tactique des 7 Zones & Corridors Djibouti** :
   - Cartes filtrables par zone (`Corridor Éthiopie`, `Frontière Somalie/Somaliland`, `Frontière Érythrée`, `Mer Rouge / Bab el-Mandeb`, `Ports & Bases Djibouti`, `Surface Cyber .dj & IOC`, `Terrorisme, Trafics & Désinfo`) affichant le score max, le nombre de concordances actives et les alertes critiques.
3. **Copilote Analyste (`POST /api/jarvis/query`)** :
   - Zone de saisie + suggestions opérationnelles rapides (ex. *"Situation corridor Galafi & Addis sur 24h ?"*, *"Menaces cyber .dj et Bab el-Mandeb ?"*), affichage structuré de la réponse, badge de provenance (`LLM` / `Déterministe (0 token)` / `Cache`), et pilules cliquables vers les sources vérifiées.
4. **Briefings Proactifs Mi-Journée (12h) & Soirée** :
   - Onglets/cartes des derniers briefings générés (`midday` / `evening` / `manual`) + boutons de génération manuelle 1-clic.
5. **Flux des Concordances Multi-Sources & Liens Profonds Vérifiés** :
   - Chaque carte expose : `threat_score` `[0..100]`, badge sévérité, `zone_label`, `flux_types` croisés, entités détectées, synthèse déterministe + analyse IA (si présente), boutons `"Analyser avec Jarvis"` / `"Acquitter"` / `"Écarter"`, et **liens profonds vérifiés** pour chaque référence :

| Préfixe de référence | Destination Store Zustand (`useDeskStore`) |
| :--- | :--- |
| `article:ID` | `activeSection = "desk"`, `selectArticle(ID)` |
| `fb_post:ID` / `fb_event:ID` | `activeSection = "cyber"`, `activeCyberTab = "socmint"`, `socmintSubTab = "facebook"` |
| `ioc:ID` | `activeSection = "cyber"`, `activeCyberTab = "iocs"` |
| `surface:ID` | `activeSection = "cyber"`, `activeCyberTab = "surface"` |
| `advisory:ID` / `threat_feed:ID` | `activeSection = "cyber"`, `activeCyberTab = "radar"` |
| `diff:ID` | `activeSection = "sources"`, `activeSourcesTab = "monitors"` |

---

## 7. Plan d'Exécution par Jalons & Plan de Tests / Vérification

### 7.1 Découpage en jalons à propriété disjointe
- **M0 (ce document)** : Rédaction et validation de `docs/DOC_14_PLAN_JARVIS_V9_5.md` avant toute modification applicative.
- **M1 (DB, Usage Tokens & Stage A)** : `app/database.py` (`SCHEMA_VERSION = 18`, 5 tables Jarvis, purge 48h inconditionnelle + rollups), `app/services/ai_engine.py` (`run_structured_ai_with_usage` avec cumul 1-shot repair), `app/services/jarvis_correlator.py`.
- **M2 (Stage B, API & Scheduler)** : `app/models/schemas.py`, `app/services/jarvis_engine.py`, `app/services/jarvis_scheduler.py`, `app/routers/jarvis.py`, `app/main.py`.
- **M3 (Frontend Cockpit Jarvis)** : `frontend/src/types/api.ts`, `frontend/src/api/client.ts`, `frontend/src/stores/useDeskStore.ts`, `frontend/src/components/settings/SourcesManagerView.tsx`, `frontend/src/components/jarvis/JarvisCockpitView.tsx`, `frontend/src/components/layout/AppRail.tsx`, `frontend/src/components/layout/TopHeader.tsx`, `frontend/src/components/ui/CommandPalette.tsx`, `frontend/src/App.tsx`.
- **M4 (Tests Synthétiques & Recette)** : `tests/test_jarvis_v95.py`, `frontend/src/test/jarvis.test.tsx`, validation complète + vérification live `http://127.0.0.1:8090`.

### 7.2 Scénarios synthétiques Djibouti / Frontières & Assertions Clés (`tests/test_jarvis_v95.py`)
1. **Stage A (0 token LLM)** :
   - Scénarios synthétiques couvrant **Galafi/Corridor Éthiopie**, **Guelileh**, **Loyada/Al-Shabaab**, **Ras Doumeira**, **Bab el-Mandeb/Houthis**, **Port de Doraleh**, et **Lookalike `.dj` + IOC + Post/Event Facebook + Page Diff**.
   - Vérification qu'aucun appel HTTP/LLM n'est émis, que la déduplication `fb_post` vs `engine='facebook'` et `diff` vs `engine='monitor'` empêche tout double-comptage (tout en préservant `[PDF]`), et que les signaux cyber dérivés d'un même article (`article_id` / `ARTICLE-{id}:...`) ne déclenchent **pas** d'auto-corroboration.
2. **Gating par seuil, fenêtres pré-revue & cache** :
   - Scénarios sous-seuil (`< 75`) → `0` appel LLM automatique.
   - Scénario critique (`>= 75` + ≥ 2 sources indépendantes ou cyber critique indépendant) → `1` appel LLM validé Pydantic, puis **cache hit (`0` appel)** sur `state_hash` / `query_hash` identique.
   - Scénarios pré-revue EAT (`11h` `midday`, `18h` `evening`) → idempotence journalière par `(briefing_date_eat, slot)` et non-blocage par le cooldown critique de 30 min.
3. **Validation anti-hallucination** :
   - Injection volontaire de citations fictives (`[article:999999]`, `[#888888]`, `[ioc:777777]`, `ioc:777777`) dans la réponse mockée LLM sur `cited_refs` et dans les champs texte/listes → vérification du filtrage complet et du remplacement par `[réf. invalide filtrée]`.
4. **Budget, concurrence & purge 48h** :
   - Vérification du cumul de tokens lors de l'auto-réparation 1-shot, du verrou `asyncio.Lock` sans fuite de connexion SQLite, du blocage propre quand `monthly_budget_usd` (`3.00 $`) ou `daily_max_calls` (`20`) ou Mode Souverain Strict est atteint (repli extractif sans HTTP 500).
   - Vérification de `purge_old_articles(hours=48)` même lorsque `0` article est supprimé : nettoyage complet de `jarvis_concordances`, `jarvis_briefings`, `jarvis_query_cache`, `jarvis_llm_ledger` et consolidation exacte des compteurs dans `jarvis_budget_rollups`.
5. **Tests UI & Non-régression** (`frontend/src/test/jarvis.test.tsx`) :
   - Rendu de `JarvisCockpitView`, filtrage des 7 corridors, affichage du budget `$3.00`, soumission d'une requête analyste, déclenchement des liens profonds (vérifiant `useDeskStore` pour `article:`, `fb_post:`, `ioc:`, `surface:`, `advisory:`, `diff:`), et non-régression de `gov_ui.test.tsx` et `ai_modules.test.tsx`.

### 7.3 Commandes de Vérification & Recette Finale
```bash
# 1. Vérification branche exclusive (main strictement intacte)
git branch --show-current   # attendu : feature/openveille-v6
git status

# 2. Suite backend complète (incluant test_ai_modules_v6.py et test_jarvis_v95.py)
.venv/bin/pytest -q

# 3. Contrôle TypeScript, suite Vitest & build production frontend
cd frontend && npm run typecheck && npx vitest run && npm run build

# 4. Vérification serveur live après redémarrage sur http://127.0.0.1:8090
curl -fsS http://127.0.0.1:8090/api/jarvis/overview
curl -fsS http://127.0.0.1:8090/api/jarvis/budget
```
