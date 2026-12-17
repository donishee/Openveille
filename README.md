# OpenVeille V6 — Desk d'Intelligence & Veille Stratégique (SDAT)

> Plateforme souveraine de veille stratégique, OSINT multilingue, analyse assistée par IA hybride, alertes proactives et production de Revues de Presse SDAT — Corne de l'Afrique, Mer Rouge & Péninsule Arabique.

---

## Nouveautés majeures — Version 6.1 (« Suite Renseignement SDAT »)

- **Carte Tactique Corne de l'Afrique & Mer Rouge :** Géocodeur 100 % offline (FR/EN/AR/AM/SO), carte Leaflet sombre + mode SVG offline exportable pour la Revue SDAT, corridors stratégiques tracés (Djibouti–Addis, Bab el-Mandeb, Berbera) et foyers cliquables.
- **Dossiers d'Enquête Persistants (« Affaires / Classeurs ») :** Suivi long terme multi-semaines avec **protection permanente contre la purge**, journal chronologique de notes datées, cibles/lieux agrégés et export **Note de Synthèse Word (.docx) & HTML A4**.
- **Collecte YouTube (+ Sous-titres FR) & Diff Tracker Pages/PDF :** Abonnement natif aux chaînes YouTube par `@handle` ou `channel_id` (flux Atom gratuit + extraction sous-titres), et surveillance horaire des pages officielles/ministérielles avec détection de modifications (`difflib`) et ingestion automatique des nouveaux **PDF institutionnels (`pypdf`)**.
- **Graphe Relationnel, « Patient Zéro » & Détecteur de Campagnes Coordonnées :** Graphe interactif des co-occurrences entre cibles, chaînes chronologiques de primo-émission par cluster, détection de rafales de copié-collé multi-sources, et référentiel de fiabilité OTAN (`A..F`) par source.
- **RAG Souverain sur vos Archives :** Interrogation en français naturel de toute la base interne (hybride FTS5 + embeddings locaux Ollama optionnels) avec réponse strictement sourcée `[#ID]` cliquable (fonctionne aussi 100 % hors-IA).
- **Workflow Analyste → Chef de Service & Journal d'Audit (Sans Login) :** Profil léger (ou auto-détection `Tailscale-User-Name`), circuit *Proposé → Validé SDAT / Écarté* et journal d'audit complet des cotations et validations.

## Socle fondateur — Version 6.0

- **Sécurité & Architecture Durcies (Zero-Trust sur Réseau Privé Tailscale) :**
  - Accès direct fluide sur le maillage Tailscale (sans écran de login superflu), protégé par un pare-feu **Anti-SSRF unifié** bloquant IP privées, loopback, métadonnées cloud **et plage Tailscale CGNAT (`100.64.0.0/10`)** y compris sur les redirections HTTP.
  - Validation TLS stricte (`verify=True`), plafonds anti-DoS sur les téléchargements HTML/médias/OPML, zéro XSS (templates Jinja2 `autoescape=True` + frontend React strict + validation `http:`/`https:`), en-têtes HTTP de sécurité (`CSP`, `X-Frame-Options`, `nosniff`, `Referrer-Policy`) et conteneur Docker non-root (`UID 1000`).
- **Collecte OSINT Multilingue & Web Feeds (Sans RSS) :**
  - Couverture native **Français, Anglais, Arabe (العربية), Amharique (አማርኛ) et Somali** sur Google News, Bing News, Yahoo News, GDELT 2.0, Telegram public (`t.me/s/`), Flux RSS directs (41 sources régionales curatées — sans flux UKMTO) et **Web Feeds** (scraping ciblé des sites officiels/ministériels dépourvus de flux RSS).
  - Décodeur Google News `Fbv4je` JSON (`/articles/` & `/read/`), déduplication canonique unifiée, traducteur POST robuste avec réévaluation automatique des entités NER et des règles SDAT après traduction.
- **Intelligence, Clustering & Fiches Cibles :**
  - Clustering d'événements persistant en base (`event_clusters`), détection automatique des **signaux faibles / pics de vélocité**, tendances multi-jours (7j / 14j / 30j) et **Fiches Cibles** complètes (chronologie, co-occurrences cliquables, top sources).
- **IA Hybride & Souveraine (Optionnelle & Commutable à Chaud) :**
  - Mode `disabled` (100 % hors-IA), **Ollama local souverain** (`mistral:7b-instruct` / `llama3.1:8b`), **Google Gemini** (`google-genai` Interactions API avec `store=False`, zéro rétention), ou API **OpenAI-compatible** (vLLM / LM Studio).
  - Résumé tactique en 3 points, suggestion de rubrique SDAT & cotation OTAN, rédaction de la Note du Chef de Service et synthèse SITREP.
- **Alertes Proactives & Digest Matinal :**
  - Envoi temps réel sur **Telegram Bot**, **Email SMTP** (avec Revue `.docx` en pièce jointe) et **Webhook HTTPS** anti-SSRF, protégés par un journal anti-spam (`notification_log`).
  - Diffusion programmée du Digest Matinal en heure de Djibouti (**EAT — UTC+3**).
- **Revue de Presse SDAT V6 :**
  - **Quality Gate** pré-export (vérification rubriques, cotations OTAN unifiées `A1..F6`, traductions VF, doublons), **Comparateur d'éditions archivées**, rendu A4 HTML/PDF Jinja2 sécurisé et export Word `.docx` institutionnel à hauteurs d'images bornées.
- **Interface Moderne React 19 + TypeScript + Tailwind CSS v4 :**
  - Desk 3 volets ultra-rapide, raccourcis clavier Inoreader (`j/k/s/m/f/e/t/c/p/v/z/r/?` sans jamais bloquer `Cmd/Ctrl+C/R`), recherche FTS5 BM25 Unicode, graphiques interactifs Recharts et modales natives accessibles (`<dialog>`).

---

## Démarrage rapide

### 1. Déploiement Docker (Recommandé — Production & Tailscale)

```bash
cp .env.example .env
# (Optionnel) Éditer .env pour configurer Ollama / Gemini / Telegram / SMTP

# Build multi-stage (React + Python non-root) et démarrage
docker compose up -d --build

# Option : démarrer également Ollama en conteneur local souverain
docker compose --profile ollama up -d --build
```

Interface disponible sur **`http://127.0.0.1:8080`** (ou `http://<IP_TAILSCALE>:8080` en définissant `OPENVEILLE_BIND_HOST=<IP_TAILSCALE>` dans `.env`).

### 2. Développement local (macOS / Linux)

```bash
# Backend Python 3.12 via uv
uv sync --python 3.12 --extra dev
uv run --python 3.12 uvicorn app.main:app --host 127.0.0.1 --port 8080 --reload

# Frontend React 19 + Vite (dans un second terminal pour HMR)
cd frontend
npm install
npm run dev
```

### 3. Tests automatisés & qualité

```bash
# Tests Backend (sécurité SSRF/XSS/CORS, SQLite/FTS5, OSINT, Bulletin SDAT)
uv run --python 3.12 pytest -v tests/

# Tests & Typecheck Frontend (TypeScript strict + Vitest)
cd frontend && npm run typecheck && npm run test -- --run && npm run build
```

---

## Exploitation & Sauvegarde

```bash
# Sauvegarde SQLite à chaud (portable : lit DATABASE_PATH et BACKUP_DIR)
./scripts/backup.sh

# Ou via l'API REST
curl -X POST http://127.0.0.1:8080/api/backup

# Vérification de santé
curl http://127.0.0.1:8080/api/health
```

---

## Documentation d'Ingénierie (`docs/`)

- **[Doc 11 — Architecture V6, Sécurité, IA Hybride & Guide d'Exploitation](docs/DOC_11_ARCHITECTURE_V6_ET_GUIDE_EXPLOITATION.md)** *(Nouveau — Référence V6)*
- [Doc 00 — Cadrage & Charte Projet](docs/DOC_00_CADRAGE_ET_CHARTE_PROJET.md)
- [Doc 01 — Cahier des Charges Fonctionnel (CdCF)](docs/DOC_01_CAHIER_DES_CHARGES_FONCTIONNEL.md)
- [Doc 02 — Dossier d'Architecture Technique (DAT)](docs/DOC_02_DOSSIER_ARCHITECTURE_TECHNIQUE.md)
- [Doc 03 — PSSI & Dossier de Sécurité](docs/DOC_03_PSSI_ET_DOSSIER_SECURITE.md)
- [Doc 04 — Documentation des API & Contrats d'Échange](docs/DOC_04_DOCUMENTATION_API_ET_CONTRATS_ECHANGE.md)
- [Doc 05 — Plan d'Assurance Qualité & Recette (PAQ)](docs/DOC_05_PLAN_ASSURANCE_QUALITE_ET_RECETTE.md)
- [Doc 06 — Dossier d'Exploitation (DEX / Runbook)](docs/DOC_06_DOSSIER_EXPLOITATION_ET_DETTE.md)
- [Doc 07 — Benchmark & Rétroconception Inoreader](docs/DOC_07_BENCHMARK_ET_RETROCONCEPTION_INOREADER.md)
- [Doc 08 — Plan d'Action Collecte Avancée](docs/DOC_08_PLAN_ACTION_COLLECTE_AVANCEE_INOREADER_PLUS.md)
- [Doc 09 — Analyse des Écarts & Roadmap Parité Inoreader](docs/DOC_09_ANALYSE_ECARTS_ET_ROADMAP_PARITE_INOREADER.md)
- [Doc 10 — Suivi des Tâches Inoreader Pro](docs/DOC_10_SUIVI_TACHES_INOREADER_PRO.md)
