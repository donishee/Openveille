# DOC 12 — Plan Directeur, Plan de Tâches & Feuille de Route Opérationnelle (OpenVeille V6.1 → V6.2+)

**Destinataire :** Cellule de Veille Numérique & Stratégique — SDAT (Police Nationale de Djibouti)  
**Branche Git de référence :** `feature/openveille-v6` (`HEAD` initial `1e9343a`, socle V6.0 + Suite Renseignement V6.1 + durcissements)  
**Modèle d'exploitation confirmé :** Développement sur Mac → relais GitHub (`donishee/Openveille`) → `git clone` et exécution sur une **tour Windows dédiée du service (LAN interne, CPU uniquement, sans GPU, sans Tailscale obligatoire)**  
**Date de cadrage :** Décembre 2026  
**Statut :** ✅ IMPLÉMENTATION COMPLÈTE (V6.4 — Phase 0 + ⭐⭐⭐ + ⭐⭐ + ⭐ validées localement ; prêt pour transfert GitHub → tour Windows du service & pilote terrain Phase 1)  
**Documents associés :** [DOC 10 — Suivi des tâches](DOC_10_SUIVI_TACHES_INOREADER_PRO.md) · [DOC 11 — Architecture V6 & Guide d'exploitation](DOC_11_ARCHITECTURE_V6_ET_GUIDE_EXPLOITATION.md) · [DOC 03 — PSSI & Sécurité](DOC_03_PSSI_ET_DOSSIER_SECURITE.md)

---

## 1. Contraintes permanentes & Audit réel vérifié du dépôt

### 1.1 Quatre invariants non négociables (à contrôler à chaque jalon)

| # | Contrainte permanente | Traduction technique concrète |
| :---: | :--- | :--- |
| **I1** | **Pas d'UKMTO** | Aucune source, règle, entité ou alias UKMTO dans le catalogue, les seeds ou les tests (contrôlé par `tests/test_e2e_routes.py`, `tests/test_database_and_fts5.py` et la commande bloquante d'Annexe D). |
| **I2** | **Pas d'écran de login & pas de Tailscale obligatoire** | Accès direct sur le réseau local du service (`http://<ip-tour-windows>:8080`) sans écran de connexion. Le rôle privilégié « Chef de Service » s'active uniquement via un **code PIN Chef** vérifié côté serveur (`SDAT_CHIEF_PIN` + cookie `HttpOnly` signé HMAC), tandis que tout le reste demeure 100 % ouvert sans login. |
| **I3** | **Tour cible Windows CPU uniquement (sans GPU)** | Zéro dépendance CUDA/GPU et zéro `torch` en runtime. Exécution native Python 3.12 / Windows prioritaire (`scripts/install_windows.ps1`, `scripts/start_windows.bat`, Docker conservé en option Linux). Tous les moteurs locaux (NLLB-200 CT2 `int8`, `faster-whisper` `int8`) tournent sur CPU avec file sérialisée (`1` job lourd à la fois). |
| **I4** | **Langue française & souveraineté SDAT** | Interface, exports officiels (Revue A4/Word, SITREP, Rapports mensuels Word/Excel) et documentation en français. Objectif : zéro fuite de dépêches AR/AM/SO vers des services tiers gratuits non officiels. |

### 1.2 Photographie réelle vérifiée de `/Users/souley/openveille`

L'inspection directe du code, des tests et de la base locale (en lecture seule `mode=ro`) établit la ligne de base exacte sur laquelle ce plan s'appuie :

- **État Git (`feature/openveille-v6`, `HEAD` = `1e9343a`) :** **107 fichiers** applicatifs/tests/docs en attente de commit sécurisé hors présent plan (**23 modifiés**, **6 supprimés** hérités de la V5 dont `app/static/*`, `app/test_engines.py`, `scripts/test_*.py`, et **78 nouveaux fichiers** couvrant `app/core/`, `app/models/`, `app/routers/`, `app/services/`, `app/templates/`, `frontend/`, `tests/`, `pyproject.toml`, `uv.lock`, `.env.example`, `.dockerignore`, `docs/DOC_11_*` ; **108 fichiers** en comptant `docs/DOC_12_*`). Le `.gitignore` exclut `data/`, `backups/`, `.venv/`, `frontend/node_modules/`, `frontend/dist/`, `.env` et `*.tsbuildinfo`. Le scan de secrets (`AIza`, `sk-`, tokens Telegram, clés privées) sur les fichiers suivis/non-suivis retourne `0` fuite.
- **Base de tests automatisés (référence verte exécutée) :**
  - Backend : **`47 passed`** (`uv run --python 3.12 pytest -v tests/`), incluant le test de contrat OpenAPI (`test_frontend_api_contract_matches_backend_openapi`) qui garantit que 100 % des routes `/api/...` appelées dans `frontend/src` existent côté FastAPI.
  - Frontend : **`0` erreur TypeScript** (`npm run typecheck`) et **`9 passed`** sur 2 suites (`npm run test -- --run`).
  - Audit UKMTO : `0` source, règle ou entité UKMTO active (uniquement commentaires de cadrage et migration de nettoyage `DELETE FROM entity_aliases WHERE upper(alias) = 'UKMTO'`).
- **État réel de `data/veille.db` (`PRAGMA user_version = 5`, taille `~15 Mo`, `backups/` = `~24 Mo`) :**
  - **1 318 articles** (dont **1 047** sur les dernières 24 h), **37 sources** actives, **64 alias** pour **30 cibles canoniques**, **4 règles SDAT**. *(Note : une instance locale `uvicorn` sur `127.0.0.1:8090` met à jour les compteurs en direct pendant la phase d'audit.)*
  - **1 source en coupe-circuit ouvert :** `Shabait (Eritrea Ministry of Information)` avec **35 erreurs consécutives** (`Résolution DNS impossible pour shabait.com`).
  - **Crise traduction mesurée :** `211 completed`, **`260 failed`** (**55,2 % d'échec** sur les articles non-FR traités !), `159 french_native`, `688 none` en attente — démonstration chiffrée de l'urgence de **T0.5** et **T2.1**.
- **Cinq défauts / pièges techniques réels détectés à l'inspection du code et pris en charge dans ce plan :**
  1. **Permissions bind-mount UID 1000 sur Linux (`Dockerfile:34-35` + `docker-compose.yml:12-14`) :** le conteneur tourne sous `USER openveille` (`UID 1000`), mais sur Linux un bind-mount `./data:/data` et `./backups:/backups` créé en `root:root` sur l'hôte écrase les droits du `Dockerfile` → **traité en T0.2.2**.
  2. **HTTP 404 prouvé sur les 5 cibles canoniques contenant un `/` (`app/routers/intelligence.py:246` + `EntityDossierModal.tsx:36`) :** `Houthis / Ansar Allah`, `Mer Rouge / Bab-el-Mandeb`, `AUSSOM / ATMIS`, `AQPA / AQAP` et `OLA / OLF-Shene` retournent **HTTP 404** sur `GET /api/entities/{canonical_name}/dossier` (Starlette décode `%2F` avant le routage et `{canonical_name}` ne capture pas `/`), laissant `EntityDossierModal` bloqué sur son squelette de chargement → **correctif ciblé prévu en T0.3/T1.3 et design anti-slash obligatoire en T2.2.4**.
  3. **Bug HTML Telegram sur le Digest (`app/services/notifier.py:421-424`) :** `broadcast_bulletin_digest()` envoie `<h3>...</h3><pre style='...'>` à `send_telegram_message(..., parse_mode="HTML")`, balises/attributs rejetés par Telegram Bot API (HTTP 400) → **correctif avancé dès la validation T0.3 / fin Phase 0 (avant T1.1) et consolidé en T3.1**.
  4. **Auto-Heal silencieux (`app/collector.py:1511-1570`) :** quand `_auto_heal_rss_via_google_news()` répare un flux bloqué (403/404/520/HTTP2), la ligne 1565 efface `consecutive_errors = 0, last_error = NULL` sans aucune trace d'historique Auto-Heal (et la ligne 1422 omet les codes `521`/`522` présents ligne 1514) → **instrumentation complète en T2.3**.
  5. **Purge rétention 48 h / 10 j vs métriques historiques (`app/database.py:1093-1194`) :** la suppression automatique des articles bruts après 48 h fausse à la fois la moyenne 14 jours de vélocité des cibles (**T2.2**) et les volumes du rapport mensuel (**T3.2**) → **table de delta purgé atomique `daily_activity_metrics` avancée dès la migration `user_version = 6` (Phase 2) et utilisée par T2.2 ET T3.2 (zéro double-comptage)**.

---

## 2. Tableau de bord maître des tâches (Roadmap & Suivi)

| ID | Phase | Priorité | Intitulé de la tâche | Dépendances | Effort indicatif | Statut |
| :---: | :---: | :---: | :--- | :---: | :---: | :---: |
| **T0.1** | Phase 0 | 🔒 Bloquant | Commit Git propre (sans push) sur `feature/openveille-v6` | — | 0,5 h | `[x]` |
| **T0.2** | Phase 0 | 🔒 Bloquant | Scripts d'installation/lancement Windows (`install_windows.ps1`, `start_windows.bat`) + Docker optionnel | T0.1 | 1–2 h | `[x]` |
| **T0.3** | Phase 0 | 🔒 Bloquant | Recette manuelle navigateur + micro-correctifs urgents (`M0.1` Telegram HTML, `M0.2` 404 cibles `/`) | T0.1 | 1,5 h | `[~]` *(M0.1/M0.2 faits, recette visuelle à faire sur PC/tour)* |
| **T0.4** | Phase 0 | 🔒 Bloquant | Restriction du rôle « Chef de Service » par code PIN serveur (`SDAT_CHIEF_PIN` + cookie `HttpOnly`, sans login) | T0.1 | 0,5 j | `[x]` |
| **T0.5** | Phase 0 | 🔒 Bloquant | Plan de sortie de Google GTX / MyMemory (coupure MyMemory, abstraction, télémétrie, retry-failed) | T0.1 | 0,5 j | `[x]` *(Jalon A actif)* |
| **T0.6** | Phase 0 | 🔒 Bloquant | Sauvegardes chiffrées portables (`scripts/backup_encrypted.py` Windows/macOS/Linux → USB/NAS) + drill restauration | T0.1 | 0,5 j | `[x]` |
| **T1.1** | Phase 1 | 🧪 Pilote | Exploitation pilote en usage réel du service SDAT (J+1 à J+7) | T0.1–T0.6 | 3–7 j | `[ ]` |
| **T1.2** | Phase 1 | 🧪 Pilote | Relevé quotidien des métriques terrain (CPU/RAM, SQLite, collecte, traduction, UX) | T1.1 | Continu | `[ ]` |
| **T1.3** | Phase 1 | 🧪 Pilote | Porte Go / No-Go & lot de micro-correctifs issus du terrain | T1.2 | 0,5 j | `[ ]` |
| **T2.1** | Phase 2 | ⭐⭐⭐ | Traduction souveraine locale sur CPU (NLLB-200 CTranslate2 `int8` + option Ollama) | T0.5, T1.3 | 2–3 j | `[x]` |
| **T2.2** | Phase 2 | ⭐⭐⭐ | Alertes de surveillance par cible sur Telegram (pics de mentions / vélocité fiable) | T1.3 | 1,5–2 j | `[x]` |
| **T2.3** | Phase 2 | ⭐⭐⭐ | Page « Santé des sources » (mortes, bloquées, silencieuses, réparées Auto-Heal) | T1.3 | 1,5–2 j | `[x]` |
| **T3.1** | Phase 3 | ⭐⭐ | SITREP automatique du matin à 07h00 EAT (synthèse + carte tactique PNG + signaux faibles) | T2.2, T2.3 | 2 j | `[x]` |
| **T3.2** | Phase 3 | ⭐⭐ | Rapport mensuel d'activité (Word `.docx` + Excel `.xlsx`, compteurs exacts anti-purge) | T2.2, T2.3 | 2–2,5 j | `[x]` |
| **T3.3** | Phase 3 | ⭐⭐ | Application mobile installable (PWA & lecteur plein écran mobile) | T0.4, T1.3 | 1,5 j | `[x]` |
| **T4.1** | Phase 4 | ⭐ | Détection d'images recyclées (dHash 64-bit Pillow + archive 180 j + anti-logos) | T1.3 | 1,5 j | `[x]` |
| **T4.2** | Phase 4 | ⭐ | Transcription radio/TV locale (`faster-whisper` CPU `int8`, limites linguistiques explicites) | T2.1 | 2,5–3 j | `[x]` |

---

## 3. Dimensionnement matériel CPU uniquement (sans GPU)

Le serveur cible étant **CPU uniquement (sans GPU)**, les services lourds sont découpés en profils Docker Compose indépendants et bornés pour éviter toute saturation RAM/CPU de FastAPI et SQLite :

| Service / Profil Docker | RAM moyenne | RAM pic | Charge CPU | Recommandation CPU-only |
| :--- | :---: | :---: | :---: | :--- |
| `openveille-desk` (FastAPI + React + SQLite + collecteurs) | 250–450 Mo | 700 Mo | Faible (pics courts collecte) | Toujours actif (`mem_limit: 1.5g`) |
| `translator-nllb` (Phase 2 — `NLLB-200-distilled-600M` CT2 `int8`, sans `torch`) | 1,0–1,2 Go | 1,6 Go | Modérée (2–4 threads) | **Recommandé par défaut** (`OMP_NUM_THREADS=2..4`, file sérialisée `1`) |
| `ollama` (Optionnel — `qwen2.5:3b` ou `mistral:7b-instruct-q4_K_M`) | 2,5–5,0 Go | 6,0 Go | Forte à la demande | À la demande uniquement (synthèses SITREP / Note Chef, pas pour traduction de masse) |
| `audio-transcriber` (Phase 4 — `faster-whisper` `small` / `medium` `int8`) | 0,9–1,8 Go | 2,5 Go | Forte (0,5–3× temps réel) | Profil isolé `audio`, **1 job à la fois**, `nice -n 10`, hors créneau 07h00 EAT |

- **Socle minimal viable (Phases 0 à 3 avec NLLB, sans Ollama résident) :** **4 vCPU / 8 Go RAM / 40 Go SSD**.
- **Socle recommandé confortable (Phases 0 à 4 complètes : NLLB + Ollama 7B ponctuel + Whisper) :** **8 vCPU / 16 Go RAM / 80 Go SSD**.
- **Règle d'or CPU :** ne jamais exécuter simultanément traduction NLLB de masse + génération Ollama + transcription Whisper. Chaque worker lourd possède un verrou dédié (`BoundedSemaphore(1)`) et des plafonds Docker (`cpus`, `mem_limit`).

---

## 4. PHASE 0 — Sécurisation préalable (« À faire avant toute nouveauté »)

> **Règle de blocage stricte :** aucune évolution fonctionnelle (Phase 2+) ne doit démarrer tant que les 6 tâches `T0.1` à `T0.6` ne sont pas cochées et validées.

---

### T0.1 — Commit Git propre (sans push) sur `feature/openveille-v6`

**Objectif :** Sécuriser dans l'historique Git local l'intégralité du travail V6.0, V6.1 et des durcissements en attente sur `feature/openveille-v6` (**107 fichiers** applicatifs/tests/docs, ou **108** avec ce plan), **sans exécuter de `git push`**.

**Sous-tâches :**
- [ ] **T0.1.1 — Audit pré-commit des secrets, fichiers runtime et exclusions `.gitignore` :**
  - Vérifier que les fichiers runtime sont bien ignorés :
    ```bash
    git check-ignore -v .env data/veille.db backups/ frontend/node_modules/ frontend/dist/
    ```
  - Vérifier qu'aucun secret n'est présent dans les fichiers suivis ou non-suivis (`AIza`, `sk-`, tokens Telegram `[0-9]{8,10}:[A-Za-z0-9_-]{30,}`, `BEGIN PRIVATE KEY`).
  - Arrêter provisoirement tout serveur local de dev (ex. `uvicorn` sur `127.0.0.1:8090`) ou vérifier qu'il n'écrit que dans `data/` (ignoré).
- [ ] **T0.1.2 — Validation verte de la suite complète avant commit :**
  - Backend : `uv run --python 3.12 pytest -v tests/` → attendu **`47 passed`**.
  - Frontend : `cd frontend && npm run typecheck && npm run test -- --run && npm run build && cd ..` → attendu `0` erreur TS, **`9 passed`**, build Vite OK.
- [ ] **T0.1.3 — Découpage en 3 commits atomiques locaux TOUS importables et compilables (SANS `git push`) :**
  > *Important :* `app/main.py`, `app/collector.py` et `app/translator.py` importent directement `app/routers/v61_suite.py` et `app/services/{geo_engine,page_monitor,youtube_collector}.py`, et `Dockerfile` copie `frontend/`. Ils doivent donc rester dans le même commit applicatif pour qu'aucun commit intermédiaire ne soit cassé (`git bisect` sain).
  1. **Commit 1 (`feat(v6.1): plateforme OpenVeille V6 + Suite Renseignement SDAT V6.1, frontend React 19 & Docker non-root`) :**
     `.gitignore`, `.dockerignore`, `.env.example`, `Dockerfile`, `docker-compose.yml`, `docker-compose.dev.yml`, `pyproject.toml`, `requirements.txt`, `uv.lock`, `app/` (complet, incluant suppressions V5 `app/static/*` et `app/test_engines.py`), `frontend/` (complet), `scripts/` (incluant suppressions `scripts/test_ch03_features.py` et `scripts/test_lang_scoring.py`).
  2. **Commit 2 (`test(v6.1): suite automatisée pytest (47 tests), contrats OpenAPI et sécurité`) :**
     `tests/` (`conftest.py`, `test_database_and_fts5.py`, `test_e2e_routes.py`, `test_osint_and_bulletin.py`, `test_security.py`, `test_v61_suite.py`).
  3. **Commit 3 (`docs(v6.1): documentation architecture V6, README et plan directeur V6.2+`) :**
     `README.md`, `docs/DOC_11_ARCHITECTURE_V6_ET_GUIDE_EXPLOITATION.md` (et `docs/DOC_12_PLAN_TACHES_SECURISATION_ET_EVOLUTIONS_V6_2.md` si vous souhaitez le versionner dans la foulée).
  - *(Alternative acceptable : 1 commit consolidé unique si l'équipe préfère un jalon V6.1 monolithique avant d'ouvrir les branches/commits Phase 0–4.)*
- [ ] **T0.1.4 — Vérification post-commit :**
  - `git status` strictement propre.
  - `git log -n 4 --stat` cohérent sur `feature/openveille-v6`.
  - Confirmer qu'aucun `git push` n'a été lancé (`git status -sb` indique l'avance locale uniquement).

**Critères d'acceptation :** Arbre propre, zéro fichier `data/`/`.env`/secret dans l'historique, chaque commit individuel importable/compilable, 100 % des tests verts à `HEAD`, dépôt distant intact.

---

### T0.2 — Test & validation du build Docker sur le serveur cible avant déploiement

**Objectif :** Prouver que l'image multi-stage (`node:22-alpine` + `python:3.12-slim`, utilisateur non-root `openveille` UID 1000) compile, démarre et persiste ses données sans erreur **sur le serveur Linux cible** avant toute bascule en production.

**Fichiers de référence :** `Dockerfile`, `docker-compose.yml`, `.dockerignore`, `.env.example`, `requirements.txt`, `frontend/package-lock.json`.

**Sous-tâches :**
- [ ] **T0.2.1 — Contrôle des prérequis sur le serveur Linux cible :**
  - Vérifier l'architecture CPU (`uname -m` : `x86_64` vs `aarch64`), la RAM (`free -h`), l'espace disque (`df -h` — min 15 Go libres pour cache Docker + volumes), le moteur Docker ET le plugin Compose v2 (`docker --version && docker compose version` — installer `docker-compose-plugin` si absent ; *note : le poste macOS d'audit ne dispose pas du plugin `compose`*).
  - Vérifier la connectivité sortante de build (`registry.npmjs.org`, `pypi.org`, `hub.docker.com`).
- [ ] **T0.2.2 — Préparation des permissions bind-mount non-root (point critique Linux) :**
  - Créer l'arborescence persistante avant le premier `up` et aligner le propriétaire sur `UID 1000` (`Dockerfile:34-35`) :
    ```bash
    mkdir -p ./data/media ./data/bulletins ./backups
    chown -R 1000:1000 ./data ./backups
    ```
  - Vérifier qu'en cas de configuration `.env`, `APP_BASE_URL` pointe vers l'URL Tailscale réelle du serveur (et non `http://127.0.0.1:8080`) et que si le profil `ollama` est utilisé en Docker, `OLLAMA_BASE_URL=http://ollama:11434` (jamais `http://127.0.0.1:11434` qui vise le conteneur lui-même !).
- [ ] **T0.2.3 — Build propre sans cache & contrôle des wheels binaires :**
  - Exécuter `docker compose config -q && docker compose build --no-cache openveille-desk`.
  - Confirmer la réussite sans erreur de `npm ci && npm run build` (Stage 1) et `pip install -r requirements.txt` (Stage 2 : vérifier en particulier les wheels manylinux pour `curl_cffi`, `lxml[html_clean]`, `Pillow`, `google-genai`, `pypdf`, `python-docx`, notamment si serveur `aarch64`).
- [ ] **T0.2.4 — Qualification en staging sur une COPIE de `veille.db` (sans bruit externe) :**
  - Faire une copie dédiée de `veille.db` dans un répertoire de pré-recette (`/opt/openveille-staging/`).
  - **Passe A (smoke test isolé, zéro alerte externe) :** démarrer avec `DISABLE_SCHEDULER=true` dans `.env` de staging afin d'empêcher tout déclenchement intempestif de `purge_old_articles`, collecte ou alerte Telegram sur des canaux de production.
    - Contrôler `docker inspect --format='{{.State.Health.Status}}' openveille-desk` → `healthy`.
    - Contrôler l'identité non-root : `docker exec openveille-desk id` → `uid=1000(openveille) gid=1000(openveille)`.
    - Contrôler les routes clés :
      - `curl -fsS http://127.0.0.1:8080/api/health` → `{"status":"ok", ...}`
      - `curl -fsS http://127.0.0.1:8080/api/stats` → compteurs cohérents
      - `curl -fsSI http://127.0.0.1:8080/` → `HTTP 200` + `Content-Security-Policy`, `X-Content-Type-Options: nosniff`, `X-Frame-Options: SAMEORIGIN`.
  - **Passe B (validation ordonnanceur) :** désactiver les canaux de notification de production sur la copie staging, repasser `DISABLE_SCHEDULER=false`, redémarrer et vérifier dans `docker compose logs --tail=100 openveille-desk` le démarrage des **9 tâches APScheduler**, zéro `PermissionError`, zéro traceback.
- [ ] **T0.2.5 — Test d'écriture `/data` et `/backups` depuis le conteneur UID 1000 :**
  - Exécuter `curl -fsS -X POST http://127.0.0.1:8080/api/backup` et vérifier la création d'un fichier `veille_*.db` valide dans `./backups` appartenant à `1000:1000`.

**Critères d'acceptation :** Build sans cache réussi sur le serveur cible, conteneur `healthy` sous `UID 1000`, écriture `/data` + `/backups` prouvée, 9 jobs APScheduler démarrés sans erreur.

---

### T0.3 — Protocole de vérification manuelle de l'interface dans le navigateur

**Objectif :** Exécuter une recette manuelle complète dans un vrai navigateur (Chrome/Edge + Firefox, puis mobile/tablette) sur l'instance déployée via Tailscale avant ouverture à la cellule.

**Grille de recette manuelle cochable (G1 à G10) :**
- [ ] **G1 — Chargement initial, Console & En-têtes (DevTools F12) :**
  - Ouvrir l'URL Tailscale dans le navigateur, onglets `Console` et `Network`.
  - Vérifier **0 erreur JS**, **0 violation CSP**, **0 statut 404/500** sur `/assets/*`, `/api/stats`, `/api/folders`, `/api/articles`, `/api/actor/whoami`.
  - Vérifier l'**absence totale d'écran de login** (arrivée directe sur le Desk).
- [ ] **G2 — Onglet Desk (`FeedStream.tsx`, `Sidebar.tsx`, `ReaderPane.tsx`) :**
  - Tester les 3 mises en page (`cards`, `magazine`, `list`), la pagination, les périodes (`1h`, `8h`, `24h`, `48h`, `7j`, `Tout`), les filtres théâtre, source, tag, non-lus, étoilés.
  - Tester la recherche FTS5 : mot simple (`Djibouti`), expression (`"Port de Doraleh"`), booléens (`Djibouti OR Berbera -football`), arabe (`جيبوتي`), amharique (`ኢትዮጵያ`).
  - Dans le lecteur : basculer VO/VF, tester **Extraction texte complet**, **Traduction**, **Note analyste**, **Cote OTAN (`A1`..`F6`)**, favori (`★`), **Fiche Incident A4** (impression propre), lien profond `?article=<id>` dans un nouvel onglet.
  - Vérifier les raccourcis clavier (`j`, `k`, `s`, `m`, `f`, `e`, `t`, `z`, `/`, `?`) ET confirmer que `Ctrl/Cmd+C` et `Ctrl/Cmd+R` ne sont jamais interceptés.
- [ ] **G3 — Onglet Carte (`GeoMapView.tsx`) :**
  - Vérifier tuiles Leaflet sombres, 4 corridors stratégiques, clic sur un foyer (liste des dépêches), filtres pays/urgent, bascule **Mode SVG offline** et export SVG.
- [ ] **G4 — Onglet Dossiers (`CasesView.tsx`) :**
  - Créer un dossier test, rattacher 1 dépêche, ajouter 1 note chronologique, vérifier l'aperçu **HTML A4** et l'export **Word `.docx`** (ouvrir dans Word/LibreOffice), puis supprimer le dossier test.
- [ ] **G5 — Onglet SITREP (`SitrepView.tsx`, `PropagationAndRagPanels.tsx`) :**
  - Vérifier KPIs, pression par théâtre, courbes Recharts 14 j, clusters multi-sources, sous-onglet **Propagation / Patient Zéro**, et une question dans **RAG Archives** (citations `[#ID]` cliquables).
- [ ] **G6 — Onglet Cibles (`EntitiesView.tsx`, `EntityDossierModal.tsx`, `EntityGraphPanel.tsx`) :**
  - Vérifier l'annuaire des cibles (**zéro UKMTO**), ouvrir une **Fiche Cible** simple (`IGAD`, `Djibouti`) **ET** vérifier la prise en compte du bug identifié sur les noms avec `/` (`Houthis / Ansar Allah`, `Mer Rouge / Bab-el-Mandeb` — à corriger dans le lot de micro-correctifs pré-Phase 1), vérifier le **Graphe Relationnel**.
- [ ] **G7 — Onglet Revue SDAT (`BulletinAtelierView.tsx`) :**
  - Étoiler 2–3 dépêches, vérifier **Quality Gate**, **Préparer tout**, réorganisation, Note du Chef, aperçu **HTML A4**, export **Word `.docx`** (images propres, zéro balise brute/XSS), archivage d'une édition test, consultation de l'archive et du **Journal d'Audit**.
- [ ] **G8 — Onglet Sources (`SourcesManagerView.tsx`, `YouTubeAndMonitorsPanels.tsx`) :**
  - Vérifier la liste des sources, grades OTAN (`A..F`), auto-discovery, aperçu Web Feed, aperçu YouTube, Diff Tracker Pages/PDF, catalogue (**zéro UKMTO**), export OPML.
- [ ] **G9 — Onglets Alertes & IA (`RulesAndAlertsView.tsx`, `AiSettingsView.tsx`) :**
  - Vérifier les règles SDAT, le bouton **Tester** sur un canal Telegram réel, les réglages Digest EAT et le panneau IA (`disabled` ou `ollama`). *(Note : avant de tester le bouton « Envoyer le digest maintenant » sur un canal Telegram, appliquer le correctif HTML 5 lignes sur `app/services/notifier.py:421-424` !)*
- [ ] **G10 — Responsive (tablette 768 px et mobile 390 px) :**
  - Vérifier repli de la sidebar, lisibilité du flux et du lecteur (noter le comportement `ReaderPane` sur `< 1024 px`, qui sera passé en plein écran tactile en T3.3.3 ou micro-correctif T1.3).

**Micro-correctifs recommandés à passer dès la fin de Phase 0 (faible risque, fort impact avant Phase 1) :**
- [ ] **M0.1 — Correctif HTML Telegram Digest (`app/services/notifier.py:421-424`) :** séparer `telegram_html` (uniquement `<b>`, `<i>`, `<pre>`, `<a href>`) de `email_html` (`<h3>`, CSS) pour éliminer les HTTP 400 Telegram si le Digest est utilisé en Phase 1.
- [ ] **M0.2 — Correctif HTTP 404 Fiches Cibles contenant `/` (`app/routers/intelligence.py:246`, `frontend/src/api/client.ts:246`, `EntityDossierModal.tsx:36`) :** ajouter `GET /api/entities/dossier?name=...` (en conservant `/api/entities/{canonical_name:path}/dossier` pour compatibilité) et afficher un état d'erreur explicite dans `EntityDossierModal.tsx` au lieu d'un squelette infini.

**Critères d'acceptation :** Grilles G1–G10 exécutées et signées, zéro erreur console bloquante, M0.1 et M0.2 validés.

---

### T0.4 — Restriction du rôle « Chef de Service » par code PIN serveur (sans écran de login, sans Tailscale requis)

**Objectif :** Empêcher un analyste de s'auto-attribuer le rôle « Chef de Service » ou d'annuler une validation Chef, **sans imposer d'écran de login ni dépendre de Tailscale** (adapté à une tour Windows sur le réseau local du service).

**Architecture retenue (simple, sûre et compatible LAN Windows HTTP & HTTPS) :**
- **Accès direct 100 % sans login :** tout opérateur arrive directement sur le Desk en mode `analyst` et peut lire, traduire, coter OTAN, annoter, créer des dossiers et proposer des dépêches à la Revue.
- **Activation ponctuelle du mode Chef par PIN (`SDAT_CHIEF_PIN`) :**
  - Si `SDAT_CHIEF_PIN` est défini dans `.env` (recommandé en production sur la tour du service), un champ PIN dans `ProfileModal.tsx` appelle `POST /api/actor/chief-unlock`.
  - Vérification côté serveur à temps constant (`hmac.compare_digest`) + limitation anti-brute-force par IP (5 essais / 5 min → HTTP 429).
  - En cas de succès, émission d'un cookie `HttpOnly`, `SameSite=Lax` signé HMAC-SHA256 (`sdat_chief_session`, durée configurable `SDAT_CHIEF_SESSION_HOURS=12`, verrouillable en 1 clic via `POST /api/actor/chief-lock`).
  - L'en-tête `X-SDAT-Role: chief` et le `localStorage` ne sont **jamais** crus lorsque `SDAT_CHIEF_PIN` est configuré ; si `SDAT_CHIEF_PIN` est vide (développement local sans PIN), le sélecteur libre reste possible et signalé comme « non verrouillé ».
- **Protection des transitions & routes sensibles :**
  - `PATCH /api/articles/{id}/workflow` : `validated` et `rejected` exigent `role == "chief"` (sinon `HTTP 403` + écriture `access_denied_chief_only` dans `audit_log`), **ET** un analyste ne peut jamais modifier/repasser en `raw` ou `proposed` un article déjà `validated` ou `rejected`.
  - Routes destructives / moteur IA (`DELETE /api/bulletin/archives/{id}`, `POST /api/purge`, `POST /api/admin/purge-retention`, `PUT /api/ai/settings`) protégées par `require_chief_role` lorsque le PIN Chef est actif.
- *(Note : si un déploiement futur utilise `tailscale serve` + `SDAT_CHIEF_TAILSCALE_LOGINS`, la compatibilité reste optionnellement prise en charge en complément.)*

#### Architecture réseau étanche (attention au piège Docker bridge !)

> **⚠️ Point critique réseau Docker + `tailscale serve` :**
> Lorsque `tailscale serve` tourne sur l'hôte Linux et transfère vers `http://127.0.0.1:8080` mappé sur un conteneur Docker en mode bridge (`127.0.0.1:8080:8080`), **Uvicorn dans le conteneur ne voit PAS `request.client.host == "127.0.0.1"`**, mais l'adresse de la passerelle bridge Docker (ex. `172.18.0.1` ou `172.30.0.1`).
> - Si `TRUSTED_PROXY_IPS` ne contient que `127.0.0.1,::1`, **le Chef de Service est verrouillé hors de ses droits (HTTP 403) !**
> - À l'inverse, si l'on fait confiance à la passerelle Docker (`172.30.0.1`) **tout en exposant le port sur `0.0.0.0:8080` ou `100.x.y.z:8080`**, Docker userland-proxy réécrit (SNAT) aussi les connexions directes avec l'IP `172.30.0.1` — ce qui permettrait à n'importe quel analyste de forger `Tailscale-User-Login` !

**Deux topologies sûres au choix (une seule à déployer) :**

1. **Topologie 1 (Recommandée — simple et prête pour la PWA T3.3) : `tailscale serve` hôte + réseau bridge Docker dédié + bind loopback strict :**
   - Dans `docker-compose.yml` :
     - Déclarer un réseau bridge dédié à sous-réseau fixe (`openveille_net`, `subnet: 172.30.0.0/24`, `gateway: 172.30.0.1`).
     - **Bind strictement loopback obligatoire :** `"127.0.0.1:8080:8080"` (`OPENVEILLE_BIND_HOST=127.0.0.1` — **ne jamais** mettre `0.0.0.0` ni `100.x.y.z` lorsque `SDAT_ENFORCE_TAILSCALE_CHIEF=true`). Ainsi, seul l'hôte local (`tailscale serve`) peut atteindre le port 8080.
   - Sur le serveur cible : activer *MagicDNS + HTTPS Certificates* dans la console Tailscale, puis exécuter :
     ```bash
     tailscale serve --bg http://127.0.0.1:8080
     ```
   - `tailscaled` termine TLS (`https://<machine>.<tailnet>.ts.net`), authentifie WireGuard et injecte `Tailscale-User-Login` et `Tailscale-User-Name` (en écrasant tout en-tête client du même nom).
   - Dans `.env` :
     - `TRUSTED_PROXY_IPS=127.0.0.1,::1,172.30.0.1` (parsé via `ipaddress.ip_network` pour accepter IP exactes ou CIDR).
     - `APP_BASE_URL=https://<machine>.<tailnet>.ts.net` *(indispensable pour tous les liens profonds Telegram/Email et la PWA T3.3)*.
     - **Ne pas** activer `--proxy-headers` avec `--forwarded-allow-ips='*'` sur Uvicorn.
2. **Topologie 2 (Alternative ultra-étanche / sans dépendance IP bridge) :**
   - **Option 2A :** Sidecar officiel `tailscale/tailscale` dans `docker-compose.yml` partageant le namespace réseau (`network_mode: service:tailscale`), faisant communiquer `tailscale serve` et Uvicorn sur le vrai loopback `127.0.0.1` intra-pod (aucun port 8080 exposé sur l'hôte).
   - **Option 2B (si HTTPS Tailscale indisponible à court terme) :** monter `/var/run/tailscale/tailscaled.sock:ro` dans le conteneur et résoudre l'identité via l'API locale Tailscale `GET http://local-tailscaled.sock/localapi/v0/whois?addr=<client_ip>:<port>` (nécessite alors que l'IP source `100.64.x.y` ne soit pas masquée par Docker SNAT).

#### Liste blanche, autorisations backend & durcissement complet

**Variables à ajouter dans `app/core/config.py` et `.env.example` :**
- `SDAT_CHIEF_TAILSCALE_LOGINS=""` : liste séparée par virgules d'identifiants Tailscale autorisés (ex. `chef.sdat@tailnet.ts.net,adjoint.sdat@tailnet.ts.net`, comparés après `.strip().lower()`).
- `SDAT_ENFORCE_TAILSCALE_CHIEF=true` : en production, **seules** les identités présentes dans `SDAT_CHIEF_TAILSCALE_LOGINS` via un pair dans `TRUSTED_PROXY_IPS` reçoivent `role="chief"` ; tout en-tête `X-SDAT-Role: chief` est ignoré et ramené à `analyst`.
- `TRUSTED_PROXY_IPS="127.0.0.1,::1,172.30.0.1"`.
- Mise à jour de `CORS_ORIGIN_REGEX` (`app/core/config.py:50-61`) pour autoriser les origines HTTPS MagicDNS : `|[a-z0-9-]+\.[a-z0-9-]+\.ts\.net`.

**Matrice des permissions backend à appliquer :**
| Action / Endpoint | Analyste (`role="analyst"`) | Chef de Service (`role="chief"`) | Journal `audit_log` |
| :--- | :---: | :---: | :---: |
| `PATCH /api/articles/{id}/workflow` → `proposed` ou `raw` *(sur article `raw`/`proposed` uniquement)* | ✅ Autorisé | ✅ Autorisé | Enregistré |
| `PATCH /api/articles/{id}/workflow` → `validated` ou `rejected` | ❌ **`HTTP 403`** | ✅ Autorisé | Enregistré (y compris `403` !) |
| `PATCH /api/articles/{id}/workflow` → **toute transition** *(y compris `raw`/`proposed`)* sur un article **déjà `validated` ou `rejected`** *(corrige le contournement `v61_suite.py:490-494`)* | ❌ **`HTTP 403`** | ✅ Autorisé | Enregistré (y compris `403` !) |
| `DELETE /api/bulletin/archives/{id}`, `POST /api/purge`, `POST /api/admin/purge-retention`, `PUT /api/ai/settings` *(contient `ollama_base_url`)* | ❌ **`HTTP 403`** *(si `SDAT_ENFORCE_TAILSCALE_CHIEF=true`)* | ✅ Autorisé | Enregistré |
| Notes analyste, cotation OTAN, dossiers d'enquête, signets, traductions | ✅ Autorisé | ✅ Autorisé | Enregistré |

**Plan de sous-tâches :**
- [ ] **T0.4.1 — Configuration & sécurité backend (`app/core/config.py`, `app/core/security.py`, `.env.example`, `docker-compose.yml`) :**
  - Ajouter `sdat_chief_tailscale_logins`, `sdat_enforce_tailscale_chief`, `trusted_proxy_ips`, helper `chief_tailscale_logins_set`, helper `_is_trusted_proxy(client_host)` supportant IP exactes et CIDR (`ipaddress.ip_network`) + chaîne spéciale `"testclient"` uniquement si explicitement présente dans `TRUSTED_PROXY_IPS` en test.
  - Refondre `get_request_actor(request)` pour retourner `{actor, tailscale_login, role, is_chief, via_tailscale, chief_restricted, client_ip}`.
  - Ajouter la dépendance `require_chief_role(request)` levant `HTTP 403 Forbidden` + écriture dans `audit_log` (`action="access_denied_chief_only"`).
  - Configurer le réseau bridge fixe (`172.30.0.0/24`, gateway `172.30.0.1`) dans `docker-compose.yml` et documenter le bind strict `127.0.0.1:8080:8080`.
- [ ] **T0.4.2 — Verrouillage des routes (`app/routers/v61_suite.py`, `app/routers/bulletin.py`, `app/routers/system.py`, `app/routers/ai_notifications.py`) :**
  - `GET /api/actor/whoami` : retourner `{actor, tailscale_login, role, can_validate, via_tailscale, chief_restricted}`.
  - `PATCH /api/articles/{id}/workflow` : vérifier **à la fois** la cible demandée (`validated`/`rejected` → Chef requis) **ET** l'état courant en base (si l'article est déjà `validated` ou `rejected`, un analyste ne peut plus le remettre en `raw`/`proposed` → `HTTP 403`).
  - Protéger les routes destructives / configuration moteur (`DELETE /api/bulletin/archives/{id}`, `POST /api/purge`, `POST /api/admin/purge-retention`, `PUT /api/ai/settings`) via `require_chief_role`.
- [ ] **T0.4.3 — Frontend autoritaire serveur (`useDeskStore.ts`, `client.ts`, `App.tsx`, `ProfileModal.tsx`, `TopHeader.tsx`) :**
  - Dans `useDeskStore.ts` : **ne plus jamais charger ni persister `analystRole` depuis `localStorage`** (toujours initialiser à `"analyst"` puis hydrater exclusivement depuis `GET /api/actor/whoami` au montage dans `App.tsx`, avec `canValidate`, `viaTailscale`, `tailscaleLogin`, `chiefRestricted`).
  - Dans `client.ts` : cesser d'envoyer `X-SDAT-Role` lorsque le rôle est imposé par le serveur (garder uniquement `X-SDAT-Analyst` pour le nom d'affichage hors Tailscale).
  - Dans `ProfileModal.tsx` : supprimer le sélecteur cliquable « Chef de Service » lorsque `chiefRestricted === true` ; afficher un badge verrouillé indiquant l'identité Tailscale et le rôle attribué par le serveur.
- [ ] **T0.4.4 — Mise à jour des fixtures et tests (`tests/conftest.py`, `tests/test_security.py`, `tests/test_v61_suite.py`) :**
  - **Attention (impact tests existants identifié) :** `tests/test_v61_suite.py` (lignes 259, 272, 299, 319) envoie des requêtes de validation sans `Tailscale-User-Login` via Starlette `TestClient` (`client.host == "testclient"`). Mettre à jour `tests/conftest.py` (`TRUSTED_PROXY_IPS="127.0.0.1,::1,testclient"`, `SDAT_CHIEF_TAILSCALE_LOGINS="chef.sdat@tailnet.ts.net"`) et adapter `test_v61_suite.py` pour envoyer `Tailscale-User-Login: chef.sdat@tailnet.ts.net` dans les tests de validation Chef — **sans affaiblir le défaut de production `SDAT_ENFORCE_TAILSCALE_CHIEF=true` !**
  - Ajouter 6 tests dédiés dans `tests/test_security.py` :
    1. Login Tailscale autorisé depuis proxy de confiance → `role="chief"`, `validated` = `200` ;
    2. Login Tailscale non autorisé + en-tête forgé `X-SDAT-Role: chief` → `role="analyst"`, `validated`/`rejected` = `403` ;
    3. En-tête `Tailscale-User-Login` envoyé depuis une IP hors `TRUSTED_PROXY_IPS` (`100.64.0.50`) → ignoré → `403` ;
    4. Analyste essayant de repasser un article déjà `validated` à `raw` ou `proposed` → `403` ;
    5. Analyste passant un article `raw` à `proposed` → `200` ;
    6. Vérification qu'un événement `access_denied_chief_only` est écrit dans `audit_log` sur refus `403`.
- [ ] **T0.4.5 — Test terrain réel sur le serveur cible via Tailscale :**
  - Depuis le poste du Chef de Service : vérifier `https://<serveur>.<tailnet>.ts.net/api/actor/whoami` → `role="chief"`, `via_tailscale=true`.
  - Depuis un poste Analyste : vérifier `role="analyst"`, bouton Valider masqué, appel `curl` forgé avec `-H "X-SDAT-Role: chief"` → `HTTP 403`.

**Critères d'acceptation :** Impossible d'obtenir le rôle « Chef de Service », de valider/rejeter une dépêche ou de dé-valider une dépêche du Chef sans identité Tailscale listée dans `SDAT_CHIEF_TAILSCALE_LOGINS` via proxy de confiance. Zéro écran de login.

---

### T0.5 — Plan de sortie de la dépendance aux services gratuits non officiels de traduction (Google GTX, MyMemory)

**Constat chiffré :** Sur `data/veille.db`, la chaîne actuelle (`app/translator.py:161-224` : Tier 1 Google GTX POST, Tier 2 `deep-translator`, Tier 3 MyMemory) enregistre **260 échecs pour 211 réussites (55,2 % d'échec)** et envoie des textes sensibles AR/AM/SO vers des endpoints publics sans garantie de confidentialité (MyMemory réinjecte même les segments dans sa mémoire publique !).

**Sortie ordonnée en 3 jalons (zéro coupure de service) :**

1. **Jalon A — Phase 0 (Immédiat, préparatoire, zéro modèle lourd encore installé) :**
   - [ ] **Couper MyMemory immédiatement :** `DISABLE_MYMEMORY=true` par défaut dès la Phase 0 dans `app/translator.py` (élimine la fuite vers la mémoire partagée publique MyMemory).
   - [ ] **Découpler les fournisseurs dans `app/translator.py` et `app/core/config.py` :**
     - `TRANSLATION_PROVIDER=local_nllb | ollama | unofficial_legacy | disabled` (temporairement `unofficial_legacy` en Phase 0/1 le temps de déployer `T2.1`, puis bascule immédiate vers `local_nllb`).
     - `ALLOW_UNOFFICIAL_TRANSLATE_FALLBACK=false` (interrupteur souverain : dès qu'il vaut `false`, **zéro requête** ne sort vers `translate.googleapis.com` ni `api.mymemory.translated.net`).
   - [ ] **Circuit-breaker & priorisation :** ajouter un circuit-breaker par fournisseur (pause exponentielle sur HTTP 429/403), prioriser la traduction des articles **étoilés / prioritaires / récents (< 12 h)** dans `auto_translate_pending_batch()`, et remplacer le `time.sleep(0.35)` figé par un pacing adaptatif.
   - [ ] **Observabilité & reprise :** exposer les compteurs traduction (`completed`, `title_only`, `failed`, `french_native`, `none`, fournisseur actif, taux de succès 24 h) dans `GET /api/stats` et créer `POST /api/admin/translation/retry-failed` (remet `translation_attempts = 0, translation_status = 'none'` sur les articles en échec pour reprise propre après bascule vers `local_nllb`).

2. **Jalon B — Phase 2 (`T2.1`) :**
   - [ ] Déployer le micro-service souverain local **`translator-nllb`** (`NLLB-200-distilled-600M` CTranslate2 `int8` CPU).
   - [ ] Basculer `.env` sur `TRANSLATION_PROVIDER=local_nllb` et `ALLOW_UNOFFICIAL_TRANSLATE_FALLBACK=false`.
   - [ ] Exécuter `POST /api/admin/translation/retry-failed` sur les articles précédemment en échec.

3. **Jalon C — Nettoyage définitif (fin Phase 2, après 7 jours sans incident en local) :**
   - [ ] Supprimer définitivement les blocs Tier 1 (Google GTX), Tier 2 (`deep-translator`) et Tier 3 (MyMemory) de `app/translator.py`.
   - [ ] Retirer `deep-translator` de `pyproject.toml` et `requirements.txt`, régénérer `uv.lock`.
   - [ ] Ajouter un test dans `tests/test_security.py` garantissant qu'aucun appel sortant vers `translate.googleapis.com` ou `mymemory.translated.net` n'est émis lorsque `ALLOW_UNOFFICIAL_TRANSLATE_FALLBACK=false`.

**Critères d'acceptation (Jalon A en Phase 0) :** MyMemory coupé, architecture fournisseur pluggable prête, télémétrie visible dans `/api/stats`, bascule future vers `local_nllb` réduite à un changement `.env`.

---

### T0.6 — Sauvegardes chiffrées hors machine + test complet de restauration

**Objectif :** Garantir la résilience totale des données SDAT (`veille.db`, médias sanctuarisés, archives Revues `.docx`, dossiers d'enquête, `.env`) contre panne disque, erreur humaine ou ransomware, avec **confidentialité cryptographique hors machine** et **preuve vérifiée de restauration**.

**Limites de l'existant (`scripts/backup.sh` & `backup_database()`) :** sauvegarde uniquement `veille.db` en clair, sur le même disque (`./backups/`), sans `data/media/`, ni `data/bulletins/`, ni `.env`, et sans test de restauration.

**Architecture de sauvegarde sécurisée (simple, souveraine, sans cloud public) :**
- **Prérequis paquets hôte Linux :** `age`, `openssh-client` (`scp`/`sftp`) ou `rsync`, `tar`, `gzip` (ou `zstd`).
- **Capture SQLite WAL sans casse de permissions (`UID 1000` vs `root`) :**
  > *Piège évité :* ne jamais lancer `sqlite3 ./data/veille.db` en `root` sur l'hôte pendant que le conteneur `UID 1000` écrit en mode WAL (risque de fichier `veille.db-shm` créé en `root:root`).
  - Exécuter le hot backup **dans le conteneur sous l'utilisateur `openveille` (`sqlite3` est déjà installé dans `Dockerfile:30`)** :
    ```bash
    docker exec -u openveille openveille-desk sqlite3 /data/veille.db ".backup '/backups/.staging_veille.db'"
    docker exec -u openveille openveille-desk sqlite3 /backups/.staging_veille.db "PRAGMA integrity_check;"
    ```
    *(Hors Docker, exécuter le script sous l'utilisateur applicatif `UID 1000`.)*
- **Périmètre de l'archive chiffrée :**
  1. `.staging_veille.db` validé `PRAGMA integrity_check = ok` ;
  2. `data/media/` (images JPEG sanctuarisées) et `data/bulletins/` (archives `.docx`) ;
  3. `.env` (permissions `600`, contenant la config et secrets d'exploitation).
- **Hygiène mémoire/disque temporaire :** `umask 077`, répertoire temporaire dédié (`mktemp -d`), et `trap 'rm -rf "$TMP_DIR"' EXIT` garantissant qu'aucun fichier en clair ne subsiste en cas d'erreur.
- **Chiffrement asymétrique `age` (clé publique sur le serveur, clé privée hors-ligne) :**
  - Paire de clés générée hors-ligne sur un poste sécurisé du Chef de Service : `age-keygen -o sdat_backup_private.key` (conservée hors serveur en coffre sécurisé SDAT).
  - Seule la clé publique (`age1...`) est déposée sur le serveur (`/etc/openveille/backup.pub`). Une compromission du serveur ne permet pas de déchiffrer les archives historiques externalisées.
  - *(Alternative équivalente : `restic` sur dépôt SFTP/NAS Tailscale avec déduplication et chiffrement AES-256-CTR + Poly1305.)*
- **Externalisation hors machine (via Tailscale privé) :**
  - Transfert automatique `rsync`/`sftp` avec clé SSH dédiée (`/etc/openveille/backup_ed25519`, compte restreint `backup` sur le NAS / serveur de secours du tailnet) :
    `BACKUP_OFFSITE_TARGET=backup@nas-sdat.tailnet.ts.net:/volume1/openveille-backups/`
  - Fichier compagnon `.sha256` vérifié après transfert.
  - Politique GFS : **7 quotidiens** + **4 hebdomadaires (dimanche)** + **6 mensuels (1er du mois)**.
- **Planification & alerte échec :**
  - Systemd timer ou cron hôte quotidien à **03:30 EAT (`00:30 UTC`)**.
  - En cas d'échec (code retour ≠ 0 à toute étape), envoi d'une notification Telegram opérationnelle d'alerte sauvegarde.

**Sous-tâches :**
- [ ] **T0.6.1** — Créer `scripts/backup_offsite.sh` (hot backup via `docker exec -u openveille` + `PRAGMA integrity_check` + archive `data/media`, `data/bulletins`, `.env` + chiffrement `age -r` + empreinte `sha256sum` + transfert hors machine Tailscale + rotation GFS + alerte échec Telegram).
- [ ] **T0.6.2** — Créer `scripts/restore_drill.sh` (exercice de restauration **100 % non destructif et isolé réseau**) :
  1. Télécharge la dernière archive `.tar.gz.age` et son `.sha256` depuis la cible hors machine ;
  2. Vérifie `sha256sum -c` ;
  3. Déchiffre dans un répertoire `mktemp -d` (`umask 077`, `trap` nettoyage) avec la clé privée PRA ;
  4. Extrait `veille.db`, `media/`, `bulletins/`, applique `chown -R 1000:1000` ;
  5. Vérifie `sqlite3 veille.db "PRAGMA integrity_check;"` (`ok`), `PRAGMA foreign_key_check;` (vide) et `SELECT COUNT(*) FROM articles_fts;` ;
  6. Démarre un conteneur éphémère **strictement isolé** (`--network none -e DISABLE_SCHEDULER=true` — **aucune collecte ni alerte Telegram possible !**), puis vérifie `docker exec <drill_container> curl -fsS http://127.0.0.1:8080/api/health` et `/api/stats`, avant de détruire le conteneur et le dossier temporaire en enregistrant le **RTO mesuré**.
- [ ] **T0.6.3** — Exécuter **au moins 1 exercice réel complet de restauration** avant clôture de la Phase 0 et consigner le procès-verbal (date, archive, taille, RTO, nombre d'articles/dossiers/revues restaurés).
- [ ] **T0.6.4** — Rédiger la fiche PRA (restauration complète sur serveur vierge en < 15 minutes).

**Critères d'acceptation :** Archive chiffrée vérifiée hors machine, clé privée absente du serveur de production, exercice `restore_drill.sh` réussi de bout en bout avec `integrity_check = ok` et conteneur éphémère `--network none` validé.

---

## 5. PHASE 1 — Phase de tests en usage réel (3 à 7 jours sur le service SDAT)

> **Objectif :** Valider OpenVeille V6.1 dans les conditions réelles de la cellule SDAT sur plusieurs jours avant d'engager les développements Phase 2+, pour observer la charge CPU/RAM réelle, les faux positifs de règles/collecte et les irritants UX terrain.

### T1.1 — Protocole d'exploitation pilote (J+1 à J+7)

- [ ] **Jour 1 (Mise en ligne pilote) :**
  - Lancer la stack (`docker compose up -d`) derrière `tailscale serve --bg http://127.0.0.1:8080`, avec `APP_BASE_URL=https://<machine>.<tailnet>.ts.net` et `SDAT_CHIEF_TAILSCALE_LOGINS` renseigné.
  - Vérifier sur 1 poste Chef et ≥ 1 poste Analyste que les rôles sont correctement imposés sans écran de login.
  - Activer au moins 1 canal Telegram d'alerte prioritaire, 1–2 moniteurs de pages officielles (`page_monitors`) et 2–3 chaînes YouTube régionales.
- [ ] **Jours 2 à 5 (Routine opérationnelle réelle) :**
  - Exécuter le cycle complet chaque jour : triage matinal → cotation OTAN → proposition Analyste → validation Chef de Service → génération et archivage de la Revue de Presse SDAT (A4 + `.docx`).
  - Ouvrir ≥ 2 Dossiers d'Enquête (`case_files`), y rattacher des dépêches et vérifier qu'elles survivent bien aux cycles de purge 48 h.
  - Tester FTS5 et RAG Archives sur de vraies requêtes opérationnelles de la cellule.
- [ ] **Jours 6 à 7 (Endurance & maintenance) :**
  - Vérifier le passage sans incident d'un cycle complet de purge 48 h, de 7 backups chiffrés hors machine et d'un `VACUUM` dominical (`weekly_vacuum_job`).

### T1.2 — Grille de métriques terrain à relever

| Indicateur | Commande / Source | Seuil sain | J+1 | J+4 | J+7 |
| :--- | :--- | :--- | :---: | :---: | :---: |
| RAM / CPU `openveille-desk` | `docker stats --no-stream` | RAM < 800 Mo, CPU moy < 25 % | — | — | — |
| Redémarrages conteneur | `docker inspect -f '{{.RestartCount}}' openveille-desk` | `0` redémarrage inattendu | — | — | — |
| Taille `veille.db` + WAL | `ls -lh data/veille.db*` | Stable après 48 h | — | — | — |
| Sources en erreur / coupe-circuit | `/api/sources` (`consecutive_errors > 0`) | Inventaire sources mortes réelles | — | — | — |
| Taux d'échec traduction | `/api/stats` (`failed` / `completed`) | Référence avant T2.1 | — | — | — |
| Faux positifs règles SDAT | Retour analystes + onglet Alertes | < 10 % d'alertes bruitées | — | — | — |
| Backups chiffrés hors machine | Journal `backup_offsite.sh` | 7/7 réussis | — | — | — |

### T1.3 — Porte Go / No-Go & micro-correctifs terrain

- [ ] **0 crash** et **0 corruption SQLite** sur la fenêtre pilote.
- [ ] **100 % des sauvegardes chiffrées hors machine** réussies.
- [ ] **Liste consolidée** des micro-irritants UX/règles réglés avant démarrage Phase 2.
- [ ] **Feu vert du Chef de Service** pour ouvrir la Phase 2 (Priorité ⭐⭐⭐).

---

## 6. PHASE 2 — Évolutions Priorité ⭐⭐⭐ (Serveur CPU uniquement)

---

### T2.1 — Traduction souveraine locale sur CPU (NLLB-200 CTranslate2 `int8` + option Ollama)

**Objectif :** Traduire **100 % localement sur CPU** les dépêches en **arabe, amharique, somali et anglais** (plus turc/russe/chinois) vers le français afin qu'aucune donnée sensible ne quitte le serveur et que le taux d'échec de 55 % soit éliminé.

#### Choix technique CPU-only (sans GPU)

| Option CPU-only | Arabe → FR | Amharique → FR | Somali → FR | Anglais → FR | RAM | Vitesse CPU (4–8 vCPU) | Verdict |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :--- |
| **`NLLB-200-distilled-600M` (CTranslate2 `int8`)** | ⭐⭐⭐⭐ | ⭐⭐⭐⭐ | ⭐⭐⭐⭐ | ⭐⭐⭐⭐ | **~1,2–1,6 Go** | **0,3–1,0 s / phrase** | ✅ **Moteur principal retenu** (natif sur `arb_Arab`, `amh_Ethi`, `som_Latn`, `eng_Latn` → `fra_Latn`) |
| **Ollama CPU (`qwen2.5:3b` / `mistral:7b-instruct-q4_K_M`)** | ⭐⭐⭐⭐ | ⭐⭐ | ⭐⭐ | ⭐⭐⭐⭐⭐ | 2,5–5,0 Go | 5–15 tok/s (~15–40 s/article) | ➕ **Option complémentaire à la demande** (polissage/traduction d'articles étoilés EN/AR) |
| **Argos / LibreTranslate** | ⭐⭐⭐ | ❌ Absent/faible | ❌ Absent | ⭐⭐⭐⭐ | 1–2 Go | Rapide | ❌ Inadapté à la Corne de l'Afrique |

#### Architecture cible & pièges techniques résolus

1. **Micro-service Docker léger sans `torch` en runtime (`translator-nllb`, profil `translator`) :**
   - **Séparation conversion / runtime :** la conversion `ct2-transformers-converter --model facebook/nllb-200-distilled-600M --quantization int8` (qui nécessite `torch` + `transformers`) s'effectue **une seule fois** via un script/job d'initialisation dédié vers le volume persistant `nllb_models:/models` (~620 Mo + `sentencepiece.bpe.model`).
   - Le conteneur runtime `services/translator_nllb/` n'embarque que **`fastapi`, `uvicorn`, `ctranslate2`, `sentencepiece`** (image < 350 Mo, non-root UID 1000, `mem_limit: 2g`, `cpus: 2.0`, `no-new-privileges:true`, **aucun port exposé sur l'hôte**, accessible uniquement sur `openveille_net` à `http://translator-nllb:8090`).
   - API interne : `GET /health` et `POST /translate` (`{texts: [...], src_lang, tgt_lang}`) utilisant un client `httpx` interne dédié *(ne PAS passer par `safe_fetch()` qui bloque les IP privées Docker, et ne jamais autoriser une URL fournie par un utilisateur !)* .
   - Mapping FLORES-200 : `ar → arb_Arab`, `am → amh_Ethi`, `so → som_Latn`, `en → eng_Latn`, `es → spa_Latn`, `tr → tur_Latn`, `ru → rus_Cyrl`, `zh → zho_Hans` → cible `fra_Latn`.
2. **Découpage respectant la limite 512 tokens de NLLB-200 (point critique !) :**
   - `app/translator.py:237` découpe actuellement à 1 400–2 000 caractères, ce qui **dépasse la limite de 512 tokens SentencePiece de NLLB-200** (notamment sur l'arabe et l'amharique) et tronquerait silencieusement la fin des paragraphes !
   - `LocalNllbProvider` doit découper par phrases/blocs bornés à **≤ 380 tokens** (≈ **450 car. max** pour AR/AM/ZH/RU et **600 car. max** pour EN/SO/ES/TR) avec regroupement par mini-batch (`batch_size=8`).
3. **Stratégie 2 vitesses CPU-friendly avec statut explicite `title_only` :**
   - **Passe 1 (automatique en arrière-plan) :** traduit **titre + chapô (300 car.)** des dépêches récentes et positionne **`translation_status = 'title_only'`** (et NON `'completed'` !), puis déclenche `_post_translation_enrich()` (NER + géolocalisation + règles SDAT sur le titre FR).
   - **Passe 2 (à la demande / prioritaire) :** traduit le **corps complet** dès l'ouverture dans `ReaderPane`, l'étoilage (`★`), une règle prioritaire, ou `Préparer tout` dans la Revue SDAT, puis passe `translation_status = 'completed'`.
   - **Adaptations obligatoires du code existant :**
     - `app/translator.py:26` : passer `_TRANSLATION_SEMAPHORE` à `threading.BoundedSemaphore(1)` en mode local CPU (configurable via `TRANSLATION_WORKERS=1`).
     - `app/translator.py:368` : ne sauter la traduction que si `translation_status == "completed"` (jamais si `'title_only'`, afin que Passe 2 s'exécute bien !).
     - `app/main.py:127-128, 167-174` : cadencer `auto_translate_job` à toutes les **2 minutes**, `batch=10` (au lieu de `limit=25` chaque minute).
     - `app/bulletin_engine.py:246` : corriger `art["is_translated"]` pour exiger `translation_status in ("completed", "french_native")` (retirer le `or bool(art.get("title_fr"))` qui masquerait un corps non traduit dans le Quality Gate !).
     - `app/translator.py:69-73, 123-144` : enrichir `SOMALI_STOP` (au moins 60 mots-outils somalis) et les indices domaines (`bbc.com/somali`, `voasomali`, `garoweonline`, `hiiraan`, `fanabc`, `ena.et`) pour fiabiliser la détection `so`/`am` sur les titres courts.
4. **Cache SQLite `translation_cache` (`SHA-256(src_lang, text)`) :** évite de retraduire sur CPU les titres identiques multi-agrégateurs.
5. **Mode `ollama` optionnel :** réutilise `OLLAMA_BASE_URL=http://ollama:11434` (`app/services/ai_engine.py`) pour une reformulation/traduction LLM locale à la demande sur dépêches étoilées.

**Sous-tâches :**
- [ ] **T2.1.1** — Créer `services/translator_nllb/` (`Dockerfile` léger sans `torch`, `app.py`, `requirements.txt`, script de provisionnement/conversion `scripts/init_nllb_model.sh`) et ajouter le service `translator-nllb` (profil `translator`) dans `docker-compose.yml`.
- [ ] **T2.1.2** — Implémenter `LocalNllbProvider` (chunking ≤ 380 tokens) et `OllamaTranslationProvider` dans `app/translator.py`, la table `translation_cache` (migration `user_version = 6`), le statut `'title_only'`, l'enrichissement `SOMALI_STOP`, le sémaphore configurable, et les correctifs `app/main.py:167-174` + `app/bulletin_engine.py:246`.
- [ ] **T2.1.3** — Exposer `/api/translation/status`, `PUT /api/translation/settings` (Chef de Service uniquement) et `POST /api/admin/translation/retry-failed` dans `app/routers/ai_notifications.py` + panneau « Moteur de Traduction Souverain » dans `frontend/src/components/settings/AiSettingsView.tsx`.
- [ ] **T2.1.4** — Benchmark CPU réel sur 20 dépêches de la base (`5 EN`, `5 AR`, `5 AM`, `5 SO`) : mesurer latence médiane, pic RAM, validation qualité linguistique par un analyste, puis relancer `retry-failed` sur les articles en échec.
- [ ] **T2.1.5** — Tests automatisés (`tests/test_osint_and_bulletin.py` + `tests/test_security.py`) : mock HTTP `translator-nllb`, vérification du chunking long AR/AM, cycle `title_only → completed` + Quality Gate, zéro sortie externe lorsque `ALLOW_UNOFFICIAL_TRANSLATE_FALLBACK=false`.
- [ ] **T2.1.6** — Exécuter le Jalon C de T0.5 après 7 jours stables : retrait définitif de Google GTX, `deep-translator` et MyMemory.

**Critères d'acceptation :** Traduction 100 % locale hors-Internet pour EN/AR/AM/SO → FR, RAM conteneur < 1,8 Go, taux de succès > 98 %, zéro troncature sur paragraphes longs, zéro appel réseau tiers.

---

### T2.2 — Alertes de surveillance par cible sur Telegram (pics de mentions au-delà des règles mots-clés)

**Objectif :** Déclencher automatiquement une alerte Telegram structurée dès qu'une cible suivie (personnalité, faction, organisation, infrastructure ou lieu de `entity_aliases`) connaît un pic anormal de mentions corroboré par plusieurs sources, même sans règle par mot-clé dédiée.

#### Points d'architecture critiques résolus en amont

1. **Correction de la distorsion de la purge 48 h sur la moyenne 14 jours (indispensable !) :**
   - Comme `purge_old_articles()` supprime les articles bruts après **48 h**, calculer `avg_daily_14d = mentions_in_articles_14d / 14` directement sur `articles` produit un biais d'environ `×7` (faux pics permanents sur toute cible fréquente comme `Djibouti` !).
   - **Solution unifiée (partagée avec T3.2 dès `user_version = 6`) :** créer dès cette phase la table de compteurs anti-purge **`daily_activity_metrics`** alimentée par **delta atomique dans la transaction de purge** (`DELETE FROM articles WHERE id IN (...)` dans `app/database.py:1174` incrémente `purged_count_total` une seule fois par article supprimé).
   - Le volume journalier exact d'une cible pour chaque jour `D` des 14 derniers jours vaut alors exactement :
     `mentions(D) = purged_count(D, 'entity', canonical_name) + live_count(D)` (zéro perte, zéro double-comptage !).
   - Tant que moins de 3 jours d'historique consolidé existent (amorçage), utiliser un repli prudent basé sur les jours réellement observés (`observed_days = max(1, min(14, span_days))` ou comparaison 24 h vs 24–48 h précédente) afin d'éviter toute tempête d'alertes au jour 1.
2. **Design d'API immunisé contre les noms canoniques contenant `/` (bug prouvé) :**
   - 5 cibles majeures contiennent un `/` (`Houthis / Ansar Allah`, `Mer Rouge / Bab-el-Mandeb`, `AUSSOM / ATMIS`, `AQPA / AQAP`, `OLA / OLF-Shene`).
   - **Ne jamais** mettre `{canonical_name}` en segment intermédiaire d'URL (`/.../{canonical_name}/watch-rule` renvoie 404 sous FastAPI/Starlette !). Utiliser le corps JSON et l'ID numérique (`PUT /api/entities/watch-rules`, `DELETE /api/entities/watch-rules/{rule_id}`).

**Modèle de données (Migration SQLite → `user_version = 6`) :**
- Table `daily_activity_metrics` (voir détail exact en T3.2 & Annexe A : couvre `global`, `theater`, `source`, `engine`, `language`, `entity`, `workflow`).
- Table `entity_watch_rules` :
  - `id INTEGER PRIMARY KEY AUTOINCREMENT`
  - `canonical_name TEXT NOT NULL UNIQUE`
  - `is_active INTEGER DEFAULT 1`
  - `min_mentions_24h INTEGER DEFAULT 4` (plancher anti-bruit)
  - `min_velocity_ratio REAL DEFAULT 2.0` (`mentions_24h / max(avg_daily_baseline, 0.5)`)
  - `min_distinct_sources INTEGER DEFAULT 2` (corroboration multi-sources obligatoire)
  - `cooldown_hours INTEGER DEFAULT 6` (délai minimal entre 2 alertes Telegram pour la même cible)
  - `channel_ids_json TEXT DEFAULT '[]'` (vide = tous les canaux Telegram actifs avec `trigger_priority = 1`)
  - `last_alert_at TEXT NULL`, `last_peak_value INTEGER DEFAULT 0`, `created_at TEXT`, `updated_at TEXT`.

**Sous-tâches :**
- [ ] **T2.2.1 — Migration SQLite (`user_version = 6`) & hook anti-purge atomique :**
  - Créer `daily_activity_metrics` et `entity_watch_rules` dans `app/database.py`.
  - Implémenter `app/services/activity_rollup.py` (`record_purged_articles_metrics(conn, del_ids)` appelé **dans la même transaction** que `DELETE FROM articles` dans `purge_old_articles()`, + `get_exact_daily_series(dimension, days)` sommant `purged + live`).
  - Ajouter les schémas Pydantic (`EntityWatchRuleUpsert`, `EntityWatchRuleToggle`) dans `app/models/schemas.py`.
- [ ] **T2.2.2 — Moteur de détection de pics (`app/services/entity_alerts.py`) :**
  - Évaluer les cibles surveillées actives en combinant `articles` (fenêtre 24 h : `mentions_24h`, `distinct_sources`, top 3 dépêches, top 3 co-occurrences) + `get_exact_daily_series('entity', 14)` pour la ligne de base 14 j (coût < 30 ms CPU).
  - Déclencher uniquement si `mentions_24h >= min_mentions_24h` **ET** `velocity >= min_velocity_ratio` **ET** `distinct_sources >= min_distinct_sources`.
  - Anti-spam strict : vérifier `last_alert_at` + `notification_log` (`event_type='entity_spike'`, `cluster_key='entity:<canonical_name>'`, fenêtre `cooldown_hours`).
  - Construire un message Telegram **HTML strictement valide** (`<b>`, `<i>`, `<a href>`) contenant : cible, catégorie/rôle, volume 24 h vs moyenne 14 j (`×2.8`), nb sources distinctes, top 3 dépêches, top 3 co-occurrences, et lien profond `{APP_BASE_URL}/?entity=<urlencoded>` ouvrant la Fiche Cible.
- [ ] **T2.2.3 — Planification APScheduler (`app/main.py`) :**
  - Ajouter le job asynchrone `entity_spike_alerts_job` toutes les 20 minutes (juste après `clustering_job`).
- [ ] **T2.2.4 — Endpoints API (`app/routers/intelligence.py`, compatibles noms avec `/`) :**
  - `GET /api/entities/watch-rules` (liste des règles + métriques temps réel).
  - `PUT /api/entities/watch-rules` (upsert via JSON `{canonical_name, is_active, min_mentions_24h, min_velocity_ratio, min_distinct_sources, cooldown_hours, channel_ids}`).
  - `DELETE /api/entities/watch-rules/{rule_id}` (suppression par ID numérique).
  - `POST /api/entities/watch-rules/evaluate` (évaluation manuelle / `dry_run=true` testable depuis l'UI).
  - Confirmer que `GET /api/entities/dossier?name=...` (M0.2) fonctionne pour les 5 cibles contenant `/`.
- [ ] **T2.2.5 — Interface Frontend & lien profond `?entity=` :**
  - Dans `frontend/src/App.tsx` : lire `?entity=<nom>` au chargement pour ouvrir directement `EntityDossierModal`.
  - Dans `EntitiesView.tsx` & `EntityDossierModal.tsx` : interrupteur « 🔔 Alerte pic Telegram » + réglage des seuils.
  - Dans `RulesAndAlertsView.tsx` : ajouter un 3e sous-onglet **« Surveillance par Cibles »** (en plus de `rules` et `channels`) listant les cibles suivies, leur dernier pic et un bouton « Simuler / Tester ».
- [ ] **T2.2.6 — Tests automatisés :**
  - Tester : pic réel multi-sources sur cible contenant `/` (`Houthis / Ansar Allah`), blocage sur mono-source, respect du `cooldown_hours`, non-distorsion de la moyenne après exécution réelle de `purge_old_articles()`, HTML Telegram valide, et contrat OpenAPI.

**Critères d'acceptation :** Une cible suivie (y compris `Houthis / Ansar Allah`) passant de 1 mention/j à ≥ 4 mentions/24 h sur ≥ 2 sources distinctes déclenche une alerte Telegram en < 20 min, sans faux pic post-purge 48 h, sans doublon pendant le cooldown, avec lien profond fonctionnel vers sa Fiche Cible.

---

### T2.3 — Page « Santé des sources » (sources mortes, bloquées ou réparées par l'Auto-Heal)

**Objectif :** Fournir une vue dédiée permettant d'identifier et de réparer en 1 clic les sources mortes, bloquées (DNS/403/5xx), silencieuses, en coupe-circuit ou maintenues en vie par l'Auto-Heal Google News.

**Modèle de données (Migration SQLite → `user_version = 6`) :**
- Colonnes ajoutées à `sources` (`app/database.py:_ensure_columns_for_legacy_dbs`) :
  - `health_status TEXT DEFAULT 'unknown'` (`healthy | auto_healed | degraded | silent | blocked | circuit_open | disabled`)
  - `last_http_status INTEGER NULL`
  - `last_success_at TEXT NULL`
  - `last_article_at TEXT NULL` *(mis à jour à chaque ingestion d'article, jamais effacé par la purge 48 h — backfilled une fois lors de la migration 6 depuis `MAX(published_at)`)*
  - `last_latency_ms INTEGER NULL`
  - `auto_healed_at TEXT NULL`
  - `auto_heal_count INTEGER DEFAULT 0`
  - `auto_heal_reason TEXT NULL` (ex. `"HTTP 403 Cloudflare → secours Google News site:addisstandard.com"`)
- Table `source_health_events` (journal glissant 14 jours purgé par `retention_purge_job`) :
  - `id INTEGER PRIMARY KEY AUTOINCREMENT`, `source_id INTEGER NOT NULL REFERENCES sources(id) ON DELETE CASCADE`, `status TEXT NOT NULL`, `http_status INTEGER NULL`, `latency_ms INTEGER NULL`, `articles_added INTEGER DEFAULT 0`, `detail TEXT DEFAULT ''`, `created_at TEXT`.

**Règles de classification déterministes :**
| État | Badge | Condition exacte |
| :--- | :---: | :--- |
| `disabled` | ⚪ Désactivée | `is_active = 0` |
| `circuit_open` | ⛔ Coupe-circuit | `consecutive_errors >= 25` (pause 6 h — ex. `Shabait` à 35 erreurs DNS) |
| `blocked` | 🔴 Bloquée / Morte | `5 <= consecutive_errors < 25` (DNS mort, HTTP 403/404/5xx non réparé) |
| `auto_healed` | 🟡 Réparée (Auto-Heal) | Flux direct en échec, mais `_auto_heal_rss_via_google_news` a alimenté le dernier poll réussi |
| `degraded` | 🟠 Dégradée | `1 <= consecutive_errors < 5` |
| `silent` | 🟣 Silencieuse | `is_active = 1`, `consecutive_errors = 0`, et **`sources.last_article_at`** absent ou > 7 jours *(jamais calculé via `COUNT(*) FROM articles` à cause de la purge 48 h !)* |
| `healthy` | 🟢 Saine | Active, `consecutive_errors = 0`, non auto-healed, poll OK et activité < 7 j |

**Sous-tâches :**
- [ ] **T2.3.1 — Instrumentation complète de la collecte (`app/collector.py`, `app/services/web_feed_scraper.py`, `app/services/youtube_collector.py`) :**
  - Faire remonter `http_status: Optional[int]` depuis `scrape_web_feed`, `scrape_telegram_channel` et `fetch_youtube_channel_videos`.
  - Mesurer `latency_ms` (`time.monotonic()`).
  - Harmoniser les codes éligibles Auto-Heal entre `app/collector.py:1422` et `1514` (inclure `521`/`522` aux deux endroits).
  - Sur le chemin **HTTP 304 Not Modified (`app/collector.py:1490-1497`)** : mettre aussi à jour `health_status = 'healthy'`, `last_http_status = 304`, `last_success_at = now_iso`, `last_latency_ms`.
  - Sur succès via `_auto_heal_rss_via_google_news()` : renseigner `health_status = 'auto_healed'`, `auto_healed_at = now_iso`, `auto_heal_count = auto_heal_count + 1`, `auto_heal_reason = original_error` (au lieu d'effacer sans trace).
  - Mettre à jour `sources.last_article_at` à chaque nouvel article ingéré.
  - Écrire une ligne dans `source_health_events` uniquement sur changement d'état, erreur ou réparation Auto-Heal (évite l'inflation SQLite).
- [ ] **T2.3.2 — Endpoints API Santé (`app/routers/sources.py` + `app/routers/system.py`) :**
  - Déclarer les routes statiques **au-dessus** des routes `/{source_id}` dans `app/routers/sources.py` :
    - `GET /api/sources/health` (KPIs par statut + liste filtrable `?status=...&source_type=...` + moniteurs `page_monitors` en erreur).
    - `POST /api/sources/health/recheck-failing` (relance bornée sémaphore 4 des sources en erreur/dégradées).
    - `GET /api/sources/{source_id}/health-history?limit=30`.
    - `POST /api/sources/{source_id}/reset-circuit` (réarme `consecutive_errors = 0`, `last_error = NULL`, relance `poll_direct_source(source_id)`).
  - Ajouter `sources_failing_count` et `sources_auto_healed_count` dans `GET /api/stats` (`app/routers/system.py`) afin que `TopHeader.tsx` affiche la pastille d'alerte sans requête supplémentaire.
- [ ] **T2.3.3 — Interface Frontend « Santé des sources » :**
  - Créer `frontend/src/components/settings/SourcesHealthPanel.tsx` intégré en premier sous-onglet de `SourcesManagerView.tsx` + pastille d'alerte rouge discrète sur l'onglet `Sources` de `TopHeader.tsx` quand `sources_failing_count > 0`.
  - 5 cartes KPI cliquables servant de filtres (`Saines`, `Réparées Auto-Heal`, `Dégradées / Silencieuses`, `Bloquées / Mortes`, `Coupe-circuit`), tableau triable et actions 1-clic (*Retester*, *Réarmer coupe-circuit*, *Éditer URL/sélecteur*, *Désactiver*, *Historique*).
- [ ] **T2.3.4 — Tests automatisés :**
  - Étendre `test_auto_heal_rss_via_google_news_on_cloudflare_403` (`tests/test_v61_suite.py`) pour vérifier `health_status == "auto_healed"`, `auto_heal_count == 1`, `auto_heal_reason` contenant `403`, et insertion dans `source_health_events`.
  - Tester HTTP 304, classification `silent` (post-purge 48 h), `blocked`, `circuit_open` et `POST /reset-circuit`.

**Critères d'acceptation :** `Shabait` apparaît immédiatement en `circuit_open` avec son erreur DNS ; toute source sauvée par Google News apparaît en `auto_healed` avec motif et compteur ; réarmement 1-clic opérationnel.

---

## 7. PHASE 3 — Évolutions Priorité ⭐⭐

---

### T3.1 — SITREP automatique du matin à 07h00 (EAT) : synthèse + carte tactique + signaux faibles

**Objectif :** Diffuser automatiquement chaque matin à **07h00 heure de Djibouti (EAT = UTC+3)** un **SITREP Matinal** autonome (synthèse 24 h + carte tactique PNG hors-ligne + signaux faibles + pics cibles + bilan santé sources), **distinct et complémentaire** de la Revue de Presse SDAT (qui reste éditorialisée et validée par le Chef de Service).

#### Séparation opérationnelle avec le Digest existant (`scheduled_digest_job`)
- **07h00 EAT — SITREP Matinal Automatique (`trigger_sitrep = 1`) :** 100 % automatique, non bloqué par une validation humaine, couvre toute l'activité 24 h + carte tactique PNG + signaux faibles.
- **Revue de Presse SDAT / Digest (`trigger_digest = 1`) :** sélection étoilée et validée par le Chef de Service, diffusée à un horaire distinct (ex. 08h30 EAT ou diffusion manuelle depuis l'Atelier Revue SDAT). Ne pas programmer les deux à la même minute sur les mêmes canaux.

#### Architecture 100 % CPU & offline (zéro navigateur headless)

1. **Rendu Carte Tactique côté serveur (`app/services/geo_map_render.py`) :**
   - Réutilise `STRATEGIC_CORRIDORS` et `get_tactical_map_data(hours=24)` de `app/services/geo_engine.py` *(en portant la limite SQL interne `app/services/geo_engine.py:305` de `LIMIT 600` à `LIMIT 2000` afin de ne pas tronquer une journée de 1 000+ dépêches !)* et la projection équirectangulaire `GeoMapView.tsx` (`minLon=24, maxLon=55, minLat=-5, maxLat=31`).
   - Produit sans Chrome/Playwright/Cairo :
     - un **SVG vectoriel** embarqué dans le template Jinja2 `app/templates/sitrep_morning_a4.html` ;
     - un **PNG haute lisibilité (`1200×780`, fond tactique sombre, contours géographiques simplifiés Corne/Mer Rouge embarqués en GeoJSON léger, corridors, bulles proportionnelles + halos urgences, légende & horodatage EAT)** généré en **< 80 ms** par **Pillow (`ImageDraw`)**.
   - **Prérequis police TrueType en Docker :** ajouter `fonts-dejavu-core` dans `Dockerfile` (`apt-get install`) — ou embarquer `DejaVuSans.ttf` / `DejaVuSans-Bold.ttf` dans `app/templates/fonts/` — car `python:3.12-slim` n'embarque aucune police TrueType et la police bitmap par défaut de Pillow rend mal les accents français (`Éthiopie`, `Yémen`, `Détroit`) ! *(Réutilisé aussi pour les graphiques PNG Word de T3.2.)*
2. **Contenu du SITREP Matinal (`app/services/sitrep_scheduler.py`) :**
   - **Synthèse exécutive :** générée par l'IA locale si Ollama/IA actif (`generate_sitrep_brief_with_ai()`), ou par un **moteur extractif déterministe propre** si `AI_PROVIDER=disabled` (fonctionnement garanti sans LLM).
   - **Pression par théâtre (24 h vs moyenne 14 j exacte)** + **Top clusters multi-sources corroborés**.
   - **Signaux faibles & pics de cibles** (anomalies `clustering.get_multiday_trends()` + pics `entity_alerts` T2.2).
   - **Carte tactique 24 h PNG** + **encadré Santé des sources** (T2.3).
3. **Planification dynamique & idempotence anti-doublon :**
   - Table `sitrep_editions` (`id`, `ref_code UNIQUE`, `sitrep_date_eat TEXT UNIQUE` ex. `2026-12-16`, `period_hours`, `summary_json`, `map_png_path`, `html_snapshot`, `sent_channels_count`, `created_at`).
   - Colonne `trigger_sitrep INTEGER DEFAULT 0` sur `notification_channels`.
   - **Ordonnanceur APScheduler (`app/main.py`) :** ne PAS coder `hour=4` en dur (ce qui ignorerait le réglage `hour_eat` de `app_settings` !). Utiliser un job horaire (`cron`, `minute=0`, comme `_scheduled_digest_check`) vérifiant `now_eat.hour == int(cfg["hour_eat"])` (défaut `7`) + vérification `NOT EXISTS (SELECT 1 FROM sitrep_editions WHERE sitrep_date_eat = today_eat)`. Ainsi, un changement d'heure en UI prend effet immédiatement et un redémarrage à 07h05 EAT ne renvoie jamais de doublon.
   - Ajout de `send_telegram_photo(bot_token, chat_id, png_bytes, caption_html)` dans `app/services/notifier.py` : envoie la carte PNG (légende ≤ 1 024 car.) suivie du texte SITREP HTML strict (≤ 4 000 car.) avec lien `{APP_BASE_URL}/api/sitrep/morning/{id}/html` + prise en charge de l'image PNG inline CID en Email SMTP.

**Sous-tâches :**
- [ ] **T3.1.1** — Ajouter `fonts-dejavu-core` dans `Dockerfile` (ou polices embarquées), ajouter `send_telegram_photo()` + PNG inline CID dans `app/services/notifier.py`, et relever la limite de `get_tactical_map_data()` à `2000`.
- [ ] **T3.1.2** — Implémenter `app/services/geo_map_render.py` (SVG + PNG Pillow 100 % offline avec fond géographique simplifié Corne de l'Afrique / Mer Rouge / Péninsule Arabique).
- [ ] **T3.1.3** — Migration SQLite (`user_version = 7`) : créer `sitrep_editions`, ajouter `notification_channels.trigger_sitrep`, créer `app/templates/sitrep_morning_a4.html` (`autoescape=True`) et `app/services/sitrep_scheduler.py`.
- [ ] **T3.1.4** — Brancher `/api/sitrep/morning/settings` (`GET`/`PUT`), `/api/sitrep/morning/generate-now` (`POST`), `/api/sitrep/morning/archives` (`GET`), `/api/sitrep/morning/{id}/html` (`GET`), `/api/sitrep/morning/{id}/map.png` (`GET`) et le job horaire `morning_sitrep_job` dans `app/main.py`.
- [ ] **T3.1.5** — UI « SITREP Matinal 07h00 EAT » dans `SitrepView.tsx` et `RulesAndAlertsView.tsx` (activation, choix heure EAT, case `trigger_sitrep` sur les canaux, aperçu carte PNG, archives, bouton « Générer & diffuser maintenant »).
- [ ] **T3.1.6** — Tests unitaires & E2E : signature `\x89PNG`, rendu accents français sans erreur police, Jinja2 anti-XSS, idempotence sur la même `sitrep_date_eat`, respect de l'heure dynamique `sitrep_schedule`, HTML Telegram strictement valide.

**Critères d'acceptation :** À 07h00 EAT, le SITREP est généré, archivé et diffusé (carte PNG + synthèse + signaux faibles) avec zéro doublon sur redémarrage et séparation nette de la Revue de Presse.

---

### T3.2 — Rapport mensuel d'activité (Word `.docx` + Excel `.xlsx` : volumes, thèmes, sources et dossiers traités)

**Objectif :** Permettre d'exporter en 1 clic le bilan mensuel officiel d'activité SDAT (Word prêt à transmettre + Excel exploitable), avec **100 % d'exactitude sur les volumes du mois malgré la purge 48 h / 10 j**.

#### Garantie mathématique anti-purge & zéro double-comptage (`daily_activity_metrics`)

- Créée dès la migration `user_version = 6` (T2.2) afin d'accumuler l'historique dès la Phase 2 :
  - `daily_activity_metrics` (`metric_date TEXT`, `dimension TEXT` ∈ `global | theater | source | engine | language | tag | entity | workflow`, `dimension_key TEXT`, `purged_total INTEGER DEFAULT 0`, `purged_priority INTEGER DEFAULT 0`, `purged_translated INTEGER DEFAULT 0`, `purged_nato_graded INTEGER DEFAULT 0`, `purged_validated INTEGER DEFAULT 0`, `purged_rejected INTEGER DEFAULT 0`, `updated_at TEXT`, `PRIMARY KEY (metric_date, dimension, dimension_key)`).
- **Mécanisme exact :** `record_purged_articles_metrics(conn, del_ids)` est exécuté **dans la même transaction SQLite** juste avant `DELETE FROM articles WHERE id IN (...)` dans `purge_old_articles()`. Comme un article ne peut être supprimé qu'une seule fois, chaque compteur `purged_*` est strictement additif sans aucun risque d'écrasement ni de double-comptage.
- Pour tout mois `YYYY-MM` (clos ou en cours), le total exact d'une dimension vaut :
  **`exact_count = SUM(purged_*) [daily_activity_metrics] + COUNT(*) [articles encore en base]`**.
- Taille estimée : **< 2 Mo/an**, aucun texte brut conservé (conforme à la politique de rétention SDAT).

#### Contenu des deux livrables (`month=YYYY-MM`)

1. **Rapport Word officiel (`Rapport_Activite_SDAT_YYYY_MM.docx`, `python-docx` + graphiques PNG Pillow avec police DejaVu) :**
   - Page de garde officielle SDAT (République de Djibouti / Police Nationale / Cellule de Veille Numérique & Stratégique, mois couvert, référence, date d'édition).
   - **Section 1 — Synthèse chiffrée & évolution journalière/hebdomadaire :** volumes collectés, ventilation multilingue (FR/EN/AR/AM/SO), volume traduit localement, qualifiés, cotés OTAN, validés/écartés, alertes Telegram/Email émises (`notification_log`).
   - **Section 2 — Thèmes / Théâtres & Top 15 cibles :** volumes par théâtre (graphique barres PNG intégré) + top 15 cibles/entités canoniques et pics déclenchés.
   - **Section 3 — Performance & santé des sources :** top 15 sources productives, répartition grades OTAN (`A..F`), bilan pannes & réparations Auto-Heal (`source_health_events`).
   - **Section 4 — Production éditoriale & dossiers traités :** Revues de Presse SDAT archivées (`bulletin_editions`), SITREP matinaux (`sitrep_editions`), Dossiers d'Enquête (`case_files` : créés, actifs, clôturés, pièces rattachées, notes), synthèse d'activité `audit_log`.
2. **Classeur Excel multi-onglets (`Rapport_Activite_SDAT_YYYY_MM.xlsx`, via `openpyxl`) :**
   - 6 onglets formatés (en-têtes figés, filtres automatiques, largeurs ajustées, graphiques natifs Excel) : `Synthese_KPI` (avec comparaison M vs M-1), `Evolution_Journaliere`, `Theatres_Themes`, `Sources_Fiabilite`, `Top_Cibles`, `Revues_et_Dossiers`.

**Sous-tâches :**
- [ ] **T3.2.1** — Ajouter `openpyxl>=3.1.5,<4.0.0` (pur Python, zéro compilation native) dans `pyproject.toml` et `requirements.txt`, puis régénérer `uv.lock`.
- [ ] **T3.2.2** — Compléter `app/services/activity_rollup.py` avec les agrégations mensuelles fusionnant `daily_activity_metrics` + `articles` vivants + `bulletin_editions` + `sitrep_editions` + `case_files` + `notification_log` + `audit_log` + `source_health_events`.
- [ ] **T3.2.3** — Implémenter `app/services/monthly_report.py` : générateur Word `.docx` (avec graphiques Pillow `DejaVuSans`) et générateur Excel `.xlsx` 6 onglets.
- [ ] **T3.2.4** — Exposer les endpoints dans `app/routers/reports.py` (enregistré dans `app/main.py`) :
  - `GET /api/reports/monthly/preview?month=YYYY-MM`
  - `GET /api/reports/monthly/export/docx?month=YYYY-MM`
  - `GET /api/reports/monthly/export/xlsx?month=YYYY-MM`
- [ ] **T3.2.5** — Intégrer la vue « Rapports Mensuels » dans `BulletinAtelierView.tsx` (ou sous-onglet dédié dans `SitrepView.tsx`) : sélecteur `YYYY-MM`, prévisualisation KPIs & tableaux, téléchargements **Word `.docx`** et **Excel `.xlsx`**.
- [ ] **T3.2.6** — Tests automatisés : vérifier qu'après 3 exécutions successives de `purge_old_articles()` sur des articles datés, le total mensuel `purged + live` reste **strictement égal au nombre initial exact** (zéro perte, zéro double-comptage) ; valider l'ouverture OOXML du `.docx` (`python-docx`) et du `.xlsx` (`openpyxl`, 6 onglets).

**Critères d'acceptation :** Volumes mensuels exacts à l'article près même après purges 48 h/10 j ; fichiers `.docx` et `.xlsx` ouvrables sans erreur ni avertissement sous Microsoft Office et LibreOffice.

---

### T3.3 — Application mobile installable (PWA via Tailscale)

**Objectif :** Rendre OpenVeille installable sur l'écran d'accueil des smartphones Android et iOS des analystes et du Chef de Service via Tailscale (mode plein écran, lancement depuis un lien Telegram, confort tactile), **sans store public ni écran de login**.

**Prérequis HTTPS obligatoire :** Chrome Android et Safari iOS exigent HTTPS valide pour installer une PWA et enregistrer un Service Worker. L'exposition **`tailscale serve --bg http://127.0.0.1:8080`** avec *MagicDNS + HTTPS Certificates* (mise en place dès **T0.4**) fournit nativement `https://<machine>.<tailnet>.ts.net` avec certificat valide privé.

**Sous-tâches :**
- [ ] **T3.3.1 — Manifeste Web & Icônes (`frontend/public/`) :**
  - Créer `frontend/public/icons/{icon-192,icon-512,icon-maskable-512,apple-touch-icon-180}.png`.
  - Créer `frontend/public/manifest.webmanifest` (`name: "OpenVeille SDAT"`, `short_name: "OpenVeille"`, `start_url: "/?source=pwa"`, `display: "standalone"`, `theme_color: "#020617"`, `background_color: "#020617"`, raccourcis `Desk`, `SITREP`, `Revue SDAT`).
  - Mettre à jour `frontend/index.html` : `<link rel="manifest" href="/manifest.webmanifest" />`, `<meta name="theme-color" content="#020617" />`, `<meta name="mobile-web-app-capable" content="yes" />`, `<meta name="apple-mobile-web-app-capable" content="yes" />`, `<meta name="apple-mobile-web-app-status-bar-style" content="black-translucent" />`, `<link rel="apple-touch-icon" ... />`, `viewport-fit=cover`.
- [ ] **T3.3.2 — Service Worker sobre & sécurisé pour le renseignement (`frontend/public/sw.js`, `frontend/src/main.tsx`, `app/main.py`, `app/core/security.py`) :**
  - `/assets/*` et `/icons/*` (fichiers hashés Vite) : `Cache-First` avec purge automatique à chaque incrément de `CACHE_VERSION`.
  - Navigation `/` : `Network-First` avec page de secours hors-ligne claire (« Connexion Tailscale interrompue — vérifiez que Tailscale est activé »).
  - `/api/articles` / `/api/articles/{id}` (`GET` uniquement) : `Network-First`, cache de secours lecture seule accompagné d'un bandeau visuel « Mode hors-ligne — copie en cache ».
  - **Exclusion stricte du cache (confidentialité mobile SDAT) :** ne **jamais** cacher `POST/PUT/PATCH/DELETE`, `/api/cases/*`, `/api/audit-logs`, `/api/notifications/*`, `/api/actor/whoami`, les exports `.docx`/`.xlsx`/A4, ni les tuiles CARTO externes (sur coupure réseau, basculer automatiquement sur la carte SVG offline).
  - Ajouter un bouton 1-clic « Vider le cache local » dans `ProfileModal.tsx`.
  - Dans `app/main.py` : servir explicitement `/manifest.webmanifest` avec **`media_type="application/manifest+json"`** + `Cache-Control: no-cache`, et `/sw.js` avec **`media_type="application/javascript"`** + `Cache-Control: no-cache` + `Service-Worker-Allowed: /` (évite les défauts MIME sur `python:3.12-slim`).
  - Dans `app/core/security.py` : ajouter explicitement `worker-src 'self'; manifest-src 'self';` dans la CSP.
- [ ] **T3.3.3 — Ergonomie tactile mobile (< 768 px / < 1024 px) :**
  - Dans `ReaderPane.tsx:357` : passer le lecteur en overlay plein écran sur mobile/tablette (`fixed inset-0 z-40 lg:static lg:z-auto lg:w-[46%] xl:w-[44%]`) afin qu'ouvrir une dépêche sur smartphone ne partage pas l'écran en flex bloqué avec `FeedStream`.
  - Dans `TopHeader.tsx` & `App.tsx` : masquer la barre d'onglets horizontale sur `< md` (`hidden md:flex`) au profit d'une barre de navigation basse tactile compacte (`Desk`, `Carte`, `SITREP`, `Revue`, `Plus`) respectant `env(safe-area-inset-bottom)` et des cibles tactiles ≥ 44×44 px.
  - Bandeau discret d'installation (`beforeinstallprompt` sur Android + aide rapide « Partager → Sur l'écran d'accueil » sur iOS).
- [ ] **T3.3.4 — Recette PWA réelle :**
  - Audit Lighthouse Installability dans DevTools.
  - Test d'installation sur 1 smartphone Android (Chrome via Tailscale) et 1 iPhone (Safari via Tailscale), y compris l'ouverture directe dans la PWA d'un lien Telegram `?article=<id>` et `?entity=<nom>` (via `APP_BASE_URL` HTTPS).

**Critères d'acceptation :** Installable sans avertissement sur Android et iOS via `https://<machine>.<tailnet>.ts.net`, lecteur plein écran fluide sur mobile, gestion propre des coupures Tailscale, zéro mise en cache de données sensibles (`cases`, `audit-logs`).

---

## 8. PHASE 4 — Évolutions Priorité ⭐

---

### T4.1 — Détection d'images recyclées (empreintes perceptuelles dHash 64-bit)

**Objectif :** Signaler immédiatement lorsqu'une illustration accompagnant une dépêche (Telegram OSINT, blogs, sites secondaires) réutilise une photo ancienne parue semaines/mois auparavant (même redimensionnée ou recompressée), et intégrer cette alerte au Quality Gate de la Revue SDAT.

**Approche CPU-only ultra-légère :**
- **0 modèle IA, 0 GPU :** calcul purement déterministe via **Pillow** (déjà installé) :
  - **dHash 64-bit** (`9×8` niveaux de gris → entier 64 bits / hex 16 car., **~2 ms/image CPU**) + distance de Hamming native Python 3.12 `(int(h1, 16) ^ int(h2, 16)).bit_count()`.
  - Empreinte exacte **SHA-256** en parallèle pour les copies bit-à-bit.

**Modèle de données (Migration SQLite → `user_version = 8`) :**
- Table **`media_fingerprints`** (rétention **180 jours**, indépendante de la purge 48 h/10 j des articles bruts !) :
  - `id INTEGER PRIMARY KEY AUTOINCREMENT`
  - `article_id INTEGER NULL` *(sans `ON DELETE CASCADE` : conserve les métadonnées ci-dessous après purge de l'article brut !)*
  - `article_title TEXT NOT NULL`, `source_name TEXT NOT NULL`, `article_url TEXT DEFAULT ''`, `published_at TEXT NOT NULL`
  - `image_url TEXT DEFAULT ''`, `sha256 TEXT NOT NULL`, `dhash_hex TEXT NOT NULL`, `dhash_hi INTEGER`, `dhash_lo INTEGER`
  - `is_generic_logo INTEGER DEFAULT 0` (filtre anti-faux-positifs : marqué automatiquement générique si le même hash proche apparaît `≥ 4` fois sur une **même source** OU `≥ 8` fois sur des dépêches distinctes en `< 48 h` — couvre logos d'agences et bannières RSS reprises par plusieurs agrégateurs ! — plus marquage manuel 1-clic).
  - `created_at TEXT`.
- Colonnes sur `articles` : `image_recycled_flag INTEGER DEFAULT 0`, `image_recycled_match_json TEXT NULL`.

**Sous-tâches :**
- [x] **T4.1.1 — Moteur `app/services/image_forensics.py` :**
  - `compute_dhash_hex(img) -> str`, `hamming_distance_hex(h1, h2) -> int` (via `.bit_count()`), détection logos génériques, et recherche d'occurrence antérieure (`distance <= 6` bits **ET** écart `article.published_at - earliest.published_at >= 7 jours` — comparé sur `published_at`, jamais `created_at`, afin de distinguer un recyclage ancien d'une reprise multi-médias le jour même).
- [x] **T4.1.2 — Intégration média (`app/media_manager.py` + job de fond léger) :**
  - Faire retourner `(dhash_hex, sha256)` par `_convert_and_save_jpeg_atomic()` (qui reste pur fichier/Pillow), et exécuter l'enregistrement SQLite + détection de recyclage dans `sanctuarize_article_media()` (qui détient `article_id` et la connexion DB).
  - Ajouter un job léger APScheduler (`media_fingerprint_job`, toutes les 30 min, max 20 images/cycle via `safe_fetch` plafonné à 3 Mo) priorisant `telegram`, `web_feed`, `prioritaire` et `bookmarked`.
  - Ajouter la purge `media_fingerprints` > 180 jours dans `retention_purge_job`.
- [x] **T4.1.3 — Exposition API & Quality Gate :**
  - Exposer `image_recycled_flag` et `image_recycled_match` dans `GET /api/articles/{id}`.
  - Ajouter une vérification dans `evaluate_bulletin_quality()` (`app/bulletin_engine.py`) si une dépêche de la Revue SDAT porte une image recyclée.
  - Endpoints `POST /api/articles/{id}/check-image-reuse` et `POST /api/media/fingerprints/{id}/mark-generic`.
- [x] **T4.1.4 — Interface Frontend :**
  - Dans `ReaderPane.tsx` : bandeau ambre au-dessus de l'image (« ⚠️ Image potentiellement recyclée — déjà parue le DD/MM/YYYY sur *Source X* (distance 2/64) » + bouton « Ignorer / logo générique »).
  - Dans `BulletinAtelierView.tsx` : alerte visible dans le Quality Gate.
- [x] **T4.1.5 — Tests automatisés :**
  - Image Pillow synthétique + copie redimensionnée/recompressée JPEG q=60 datée de J+10 (match `distance <= 6` + alerte), image distincte (0 match), 4 occurrences même source / 8 occurrences multi-sources < 48 h (`is_generic_logo = 1`, 0 alerte).

**Critères d'acceptation :** Coût CPU < 5 ms/image, zéro faux positif sur les logos récurrents, détection fiable des photos recompressées/redimensionnées déjà parues ≥ 7 jours plus tôt.

---

### T4.2 — Transcription radio/TV locale (Whisper sur CPU)

**Objectif :** Transcrire localement sur CPU des extraits audio/vidéo (radio, JT TV, vidéos YouTube sans sous-titres) puis les injecter dans le pipeline OpenVeille (traduction locale T2.1 → NER → géolocalisation → FTS5 → règles SDAT).

#### Cadrage linguistique réaliste CPU (affiché explicitement dans l'interface)

| Langue | Modèle `faster-whisper` CPU | Qualité attendue | Consigne opérationnelle SDAT |
| :--- | :--- | :---: | :--- |
| **Français (`fr`)** | `small` (`int8`) | ⭐⭐⭐⭐ Très bonne | Exploitable après relecture rapide |
| **Anglais (`en`)** | `small` (`int8`) | ⭐⭐⭐⭐ Très bonne | Exploitable après relecture rapide |
| **Arabe (`ar`)** | `small` ou `medium` (`int8`) | ⭐⭐⭐ Correcte (MSA) | Correcte sur journaux TV/radio (arabe standard) ; dégradée sur dialectes rapides/bruit |
| **Amharique (`am`)** | `medium` (`int8`) | ⭐⭐ Moyenne | **Relecture humaine obligatoire** (noms propres/localités fragiles) ; balisé `[Transcription auto — à vérifier]` |
| **Somali (`so`)** | `medium` (`int8`) | ⭐⭐ Moyenne | **Relecture humaine obligatoire** ; balisé `[Transcription auto — à vérifier]` |
| **Afar (`aa`)** | ❌ **Non pris en charge** | ❌ **Indisponible** | **Rejet explicite côté API et bandeau UI** — Whisper ne prend pas en charge l'afar |

#### Architecture isolée, sécurisée & CPU-safe

1. **Conteneur isolé (`audio-transcriber`, profil `audio` dans `docker-compose.yml`) :**
   - Contient **`faster-whisper`** (CTranslate2 `compute_type="int8"`, `cpu_threads=4`, **`vad_filter=True`** Silero VAD pour ignorer musiques/silences) + **`ffmpeg`** (et `yt-dlp` si Mode 2 activé), **sans aucun accès à `/data`, `.env` ou secrets** (isolation stricte, utilisateur non-root, `cpus: 4.0`, `mem_limit: 2.5g`).
   - Modèles stockés dans le volume `whisper_models:/models` (`small` ≈ 480 Mo, `medium` ≈ 1,5 Go) — zéro téléchargement runtime.
   - **File strictement sérialisée (`1` transcription à la fois)**, durée plafonnée à **20 min max** par job. Performances indicatives (4–8 vCPU) : `small` `int8` ≈ 0,5–1,2× temps réel ; `medium` `int8` ≈ 1,5–3× temps réel.
2. **Trois modes d'entrée sécurisés :**
   - **Mode 1 (Prioritaire) — Upload manuel** (`.mp3`, `.wav`, `.m4a`, `.ogg`, `.mp4`, plafond **`50 Mo`** lu **en streaming par blocs de 1 Mo** — jamais `await file.read()` non borné en RAM !) avec choix de langue (`fr`, `en`, `ar`, `am`, `so`, rejet HTTP 400 explicite pour `aa`/afar).
   - **Mode 2 (Complément YouTube) — Bouton à la demande « Transcrire l'audio »** sur toute dépêche `engine == 'youtube'` (ou URL `youtube.com/watch`) dont le texte ne contient pas déjà `[Transcription vidéo YouTube` *(note : `articles` ne stocke pas de colonne `has_captions` ; `collector.py:1449-1459` préfixe la description quand les sous-titres existent)*. Extraction audio bornée en durée/taille dans `audio-transcriber`.
   - **Mode 3 (Optionnel) — Capture radio/TV programmée (`audio_streams`) :**
     > **⚠️ Garde-fou critique Anti-SSRF FFmpeg :** `ffmpeg` supporte nativement des protocoles dangereux (`file://`, `concat:`, `crypto:`, sous-playlists HLS pointant sur des IP internes).
     - Restreindre la création/modification de flux `audio_streams` au **Chef de Service** (`require_chief_role`).
     - Valider chaque URL via `validate_external_url()` **ET** lancer `ffmpeg` systématiquement avec **`-protocol_whitelist http,https,tcp,tls`** + durée bornée `-t 900` + timeout processus strict.
3. **Intégration pipeline Desk :**
   - Création d'article avec `engine = 'audio_transcript'`, horodatages `[MM:SS]`, mention de qualité linguistique, puis passage automatique : Traduction locale T2.1 → NER → Géolocalisation → FTS5 → Règles SDAT.
   - **Mise à jour compteurs :** ajouter `youtube`, `page_monitor` et `audio_transcript` dans `by_engine` de `app/routers/system.py:98-107` et dans les filtres moteur du frontend (`Sidebar.tsx` / `types/api.ts`).

**Sous-tâches :**
- [x] **T4.2.1** — Créer `services/audio_transcriber/` (`Dockerfile` non-root `ffmpeg` + `faster-whisper`, `GET /health`, `POST /transcribe`, `-protocol_whitelist http,https,tcp,tls`) et mode natif embarqué CPU (`faster-whisper` sans Docker pour la tour Windows).
- [x] **T4.2.2** — Migration SQLite unifiée (`user_version = 8`) : tables `audio_transcription_jobs` et `audio_streams` ; créer `app/services/audio_service.py` (streaming upload borné 50 Mo, rejet explicite `aa`/afar, file sérialisée, ingestion `engine='audio_transcript'` + enrichissement) et mettre à jour `by_engine` dans `app/routers/system.py`.
- [x] **T4.2.3** — Exposer `/api/audio/status`, `/api/audio/upload` (`POST` multipart streamé), `/api/audio/jobs` (`GET`), `/api/audio/streams` (CRUD + capture réservés Chef de Service), et `/api/articles/{id}/transcribe-youtube` (`POST`).
- [x] **T4.2.4** — Panneau « Radio / Audio (Whisper CPU) » (`AudioTranscriberPanel.tsx`) dans `SourcesManagerView.tsx` (dépôt fichier, sélecteur langue avec indicateurs qualité + avertissement Afar indisponible, suivi historique, flux radio/TV) + bouton « Transcrire l'audio » sur dépêches YouTube sans sous-titres dans `ReaderPane.tsx`.
- [x] **T4.2.5** — Tests automatisés (`tests/test_phase4_forensics_audio.py`) : dépassement taille streaming `413`, rejet `lang='aa'` (`400`), contrôle `-protocol_whitelist http,https,tcp,tls` + `-t <= 900`, garde Chef PIN + Anti-SSRF, ingestion `engine='audio_transcript'` + NER/FTS5/stats.

**Critères d'acceptation :** Extrait audio FR/EN/AR transcrit localement sur CPU sans ralentir l'interface web, ingéré et recherchable en FTS5, avertissements AM/SO visibles, Afar explicitement bloqué/signalé comme non pris en charge.

---

## 9. Annexes opérationnelles & Référentiel d'implémentation

### Annexe A — Plan unifié des migrations SQLite (`PRAGMA user_version`)

Toutes les migrations respectent le mécanisme strictement idempotent d'`app/database.py` (`_create_base_schema` + `_ensure_columns_for_legacy_dbs` + `_run_versioned_migrations`), sans perte de données.

| `user_version` | Phase / Tâches | Nouvelles tables | Nouvelles colonnes |
| :---: | :---: | :--- | :--- |
| **`5` (actuel)** | Socle V6.1 | *(en place)* | *(en place)* |
| **`6`** | Phase 2 (`T2.1`, `T2.2`, `T2.3`) | `translation_cache`, `daily_activity_metrics` *(delta purgé anti-purge partagé T2.2 & T3.2)*, `entity_watch_rules`, `source_health_events` | `sources`: `health_status`, `last_http_status`, `last_success_at`, `last_article_at`, `last_latency_ms`, `auto_healed_at`, `auto_heal_count`, `auto_heal_reason` ; `articles`: `translation_provider` |
| **`7`** | Phase 3 (`T3.1`, `T3.2`) | `sitrep_editions` | `notification_channels`: `trigger_sitrep` |
| **`8` (actuel V6.4)** | Phase 4 (`T4.1` + `T4.2`) | `media_fingerprints`, `audio_transcription_jobs`, `audio_streams` | `articles`: `image_recycled_flag`, `image_recycled_match_json` (`engine='audio_transcript'`) |

> **Règle absolue base de données :** avant toute montée de `SCHEMA_VERSION` en production, exécuter `./scripts/backup_offsite.sh` (T0.6).

---

### Annexe B — Variables d'environnement de référence (`.env`) par phase

```dotenv
# --- Phase 0 (T0.2 / T0.4) : URL publique Tailscale, proxy de confiance & rôle Chef ---
APP_BASE_URL=https://openveille-sdat.votre-tailnet.ts.net
OPENVEILLE_BIND_HOST=127.0.0.1
# Inclut la passerelle du réseau Docker dédié (172.30.0.1) — UNIQUEMENT avec OPENVEILLE_BIND_HOST=127.0.0.1 !
TRUSTED_PROXY_IPS=127.0.0.1,::1,172.30.0.1
SDAT_ENFORCE_TAILSCALE_CHIEF=true
SDAT_CHIEF_TAILSCALE_LOGINS=chef.sdat@tailnet.ts.net

# --- Docker Ollama optionnel (ne PAS laisser 127.0.0.1 en Docker Compose !) ---
OLLAMA_BASE_URL=http://ollama:11434

# --- Phase 0 (T0.5) & Phase 2 (T2.1) : Traduction souveraine locale CPU ---
TRANSLATION_PROVIDER=local_nllb          # local_nllb | ollama | unofficial_legacy | disabled
ALLOW_UNOFFICIAL_TRANSLATE_FALLBACK=false
DISABLE_MYMEMORY=true
NLLB_BASE_URL=http://translator-nllb:8090
TRANSLATION_TWO_SPEED=true               # Passe 1 titre/chapô (title_only) + Passe 2 corps complet
TRANSLATION_WORKERS=1
TRANSLATION_BATCH_SIZE=10

# --- Phase 0 (T0.6) : Sauvegardes chiffrées hors machine ---
BACKUP_AGE_PUBLIC_KEY_FILE=/etc/openveille/backup.pub
BACKUP_SSH_KEY=/etc/openveille/backup_ed25519
BACKUP_OFFSITE_TARGET=backup@nas-sdat.tailnet.ts.net:/volume1/openveille-backups/

# --- Phase 3 (T3.1) : SITREP automatique 07h00 EAT (distinct du Digest Revue SDAT) ---
MORNING_SITREP_ENABLED=true
MORNING_SITREP_HOUR_EAT=7
DIGEST_ENABLED=false                     # Garder distinct du SITREP 07h (ex. manuel ou 08h30 EAT)

# --- Phase 4 (T4.2) : Transcription radio/TV locale (Whisper CPU optionnel) ---
AUDIO_TRANSCRIBER_ENABLED=false
AUDIO_TRANSCRIBER_URL=http://audio-transcriber:8095
AUDIO_MAX_UPLOAD_MB=50
AUDIO_WHISPER_MODEL=small                # small (FR/EN/AR rapide) | medium (si AM/SO prioritaire)
```

---

### Annexe C — Topologie cible CPU-only sur réseau privé Tailscale

```text
[Postes Analystes / Chef de Service / Smartphones PWA]
          │  (WireGuard Tailscale chiffré — zéro port public Internet, zéro écran login)
          ▼
   tailscale serve (HTTPS MagicDNS *.ts.net + injection authentifiée Tailscale-User-Login)
          │  (loopback hôte 127.0.0.1:8080 EXCLUSIVEMENT)
          ▼  (passerelle bridge fixe 172.30.0.1 ∈ TRUSTED_PROXY_IPS)
┌─────────────────────────────────────────────────────────────────────────┐
│ Docker Compose — réseau isolé openveille_net (172.30.0.0/24, non-root)  │
│                                                                         │
│  ┌────────────────────────────────────┐   ┌──────────────────────────┐  │
│  │ openveille-desk (FastAPI + React)  │──▶│ translator-nllb (Ph. 2)  │  │
│  │ • SQLite WAL + FTS5 (/data)        │   │ NLLB-200-600M CT2 int8   │  │
│  │ • APScheduler + Anti-SSRF          │   │ sans torch (profil: tr.) │  │
│  │ • Exports DOCX / XLSX / PNG / A4   │   └──────────────────────────┘  │
│  │                                    │                                 │
│  │                                    │──▶┌──────────────────────────┐  │
│  │                                    │   │ ollama (optionnel)       │  │
│  │                                    │   │ http://ollama:11434      │  │
│  │                                    │   └──────────────────────────┘  │
│  │                                    │                                 │
│  │                                    │──▶┌──────────────────────────┐  │
│  │                                    │   │ audio-transcriber (Ph.4) │  │
│  └────────────────────────────────────┘   │ faster-whisper int8 CPU  │  │
│                                           │ isolé sans /data (audio) │  │
│                                           └──────────────────────────┘  │
└─────────────────────────────────────────────────────────────────────────┘
          │
          ▼  (Cron 03:30 EAT : docker exec -u openveille sqlite3 .backup -> tar + age -> SFTP)
   [Stockage chiffré hors machine (NAS / serveur de secours Tailscale)]
```

---

### Annexe D — Définition de « Fini » (DoD) & Commandes bloquantes de validation

Aucune tâche d'implémentation (Phases 0 à 4) n'est considérée terminée tant que ces 5 contrôles ne passent pas tous au vert :

```bash
# 1. Tests backend (contrats OpenAPI frontend/backend, sécurité SSRF/XSS/Tailscale, SQLite/FTS5)
uv run --python 3.12 pytest -v tests/

# 2. Typecheck, tests unitaires et build de production frontend
cd frontend && npm run typecheck && npm run test -- --run && npm run build && cd ..

# 3. Contrôle bloquant d'absence totale d'UKMTO dans les sources applicatives (échoue avec exit 1 si détecté !)
if grep -rn -i --exclude-dir=__pycache__ "ukmto" app/ frontend/src/ \
  | grep -v -E "sans .*UKMTO|DELETE FROM entity_aliases|Migration 2"; then
  echo "ERREUR: référence UKMTO active détectée !" >&2
  exit 1
else
  echo "OK: 0 UKMTO actif"
fi

# 4. Scan anti-fuite de secrets dans le code source
if grep -rnE "AIza[0-9A-Za-z_-]{20,}|sk-[0-9A-Za-z]{20,}|[0-9]{8,10}:[A-Za-z0-9_-]{30,}|BEGIN (RSA |EC |OPENSSH )?PRIVATE KEY" \
  app/ frontend/src/ scripts/ tests/ .env.example Dockerfile docker-compose*.yml; then
  echo "ERREUR: secret potentiel détecté dans les sources !" >&2
  exit 1
else
  echo "OK: 0 secret détecté"
fi

# 5. Intégrité Docker Compose & image (à exécuter sur le serveur Linux cible doté de docker-compose-plugin)
docker compose config -q && docker compose build openveille-desk
```

---

*Fin du Plan Directeur OpenVeille V6.1 → V6.2+ — Prêt pour exécution séquentielle en commençant par **T0.1**.*
