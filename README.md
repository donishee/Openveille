# OpenVeille V9.5 — Centre SOCMINT, Pages Facebook (Coffre Médias & Identity Drift), Anti-Avatar & Cyber SDAT

> Plateforme souveraine 100 % CPU de veille stratégique, OSINT multilingue, Cyber Threat Intelligence (CTI), forensique probatoire, suivi passif de pages publiques Facebook (sanctuarisation locale SHA-256 anti-expiration `oe=`, détection d'Identity Drift, éditions et suppressions de publications) & Telegram, démasquage d'avatars et production de Revues de Presse SDAT — Djibouti, Corne de l'Afrique, Mer Rouge & Péninsule Arabique.

---

## Démarrage rapide — Tour Windows avec Docker Desktop (Recommandé, 0 config)

Aucune installation de Python ni de Node.js requise sur Windows : Docker construit et démarre toute la plateforme V9.5 (Backend + Interface React + FFmpeg/ffprobe + OCR AR/FR/EN + YuNet ONNX + SOCMINT/Anti-Avatar/Pages Facebook V9.5 + Persistance `./data` et `./backups`) en **une seule commande**, sans aucune clé API obligatoire.

```bash
# 1. Récupérer le projet (branche active V9.5)
git clone -b feature/openveille-v6 https://github.com/donishee/Openveille.git
cd Openveille

# 2. Démarrer immédiatement (zéro configuration obligatoire)
docker compose up -d --build
```

Ouvrez **`http://localhost:8080`** dans votre navigateur : tout fonctionne immédiatement (collecte, Auto-FR, Carte, Dossiers, Revue SDAT et onglet **Cyber**).

### Options utiles dans `.env` (facultatif)

Copiez `.env.example` vers `.env` uniquement si vous souhaitez activer l'une de ces options :

```bash
cp .env.example .env
```

- **Partager OpenVeille aux collègues sur le réseau local (LAN du bureau)** :
  ```env
  OPENVEILLE_BIND_HOST=0.0.0.0
  ```
  *(Les postes du bureau y accèdent ensuite via `http://<IP_DE_LA_TOUR>:8080`.)*
- **Verrouiller le rôle « Chef de Service » par code PIN (sans écran de login)** :
  ```env
  SDAT_CHIEF_PIN=123456
  ```
- **Activer l'IA locale 100 % souveraine (Ollama CPU)** :
  ```bash
  docker compose --profile ollama up -d --build
  ```
- **Activer la transcription Audio / Radio / YouTube locale (Whisper CPU)** :
  ```bash
  docker compose --profile audio up -d --build
  ```
- **Routage OPSEC sortant (VPN/Proxy dédié) ou Mode Souverain Strict** :
  ```env
  OUTBOUND_HTTP_PROXY=http://proxy.interne:3128
  SOVEREIGN_STRICT_MODE=true
  ```

### Mise à jour ultérieure sur la tour Windows

Vos données SQLite, médias, bulletins et preuves scellées SHA-256 restent en sécurité dans `./data` et `./backups` :

```bash
git pull origin feature/openveille-v6
docker compose up -d --build
```

---

## Fonctionnalités majeures — Version 9.0 (« Centre SOCMINT & Anti-Avatar SDAT » — 0 clé API)

- **Démasquage de Comptes Avatars & SOCMINT Multi-Réseaux** (`Onglet Cyber & OSINT` → **`SOCMINT & Anti-Avatar`**) :
  - **Chasseur de Pseudos 62 Plateformes + Mutations** (inspiré *Maigret / Blackbird*) : teste un pseudo et ses variantes (`_`, `.`, `253`, `dj`) via votre Proxy OPSEC, extrait noms affichés, bios, photos de profil et **`@pseudos` / emails secondaires** pour pivot récursif (API officielles GitHub, Reddit, Bluesky, Gravatar + pages publiques Telegram, TikTok, Instagram, X, YouTube, Linktree…).
  - **Autopsie Forensique d'Avatar (StyleGAN Bellingcat + Clustering Multi-Comptes)** : superpose la **grille d'alignement oculaire fixe StyleGAN**, analyse symétrie/FFT/EXIF/C2PA, détecte la réutilisation d'un même avatar (même miroir/recadré) via **`pHash DCT`** dans la base SDAT, et bascule en 1 clic vers **Vérif Image** (TinEye/Yandex/Google Lens).
  - **SOCMINT Telegram Profond, Fils & Campagnes Coordonnées (CIB / DISARM)** : scanne les canaux Telegram publics (abonnés, bio, **graphe des transferts `Forwarded from`**, mentions `@`, hashtags, chronobiologie auto), profile les liens sociaux publics, analyse les fils de commentaires Facebook/TikTok/X/WhatsApp (**détection bots copiés-collés / astroturfing**, `+253`, tonalité), détecte les **campagnes coordonnées internes (Patient Zéro)** et génère des **opérateurs SOCMINT Pro**.
  - **Stylométrie Forensique Multilingue (FR / AR / EN / SO — 100 % CPU Offline)** : comparaison *Burrows' Delta* + n-grammes de caractères (`2–4`) + structure + emojis partagés pour attribuer un compte anonyme à un suspect ou relier deux avatars.
  - **Chronobiologie & Inférence du Vrai Fuseau Horaire (Heatmap 24h × 7j)** : isole la fenêtre de sommeil, alerte sur toute **incohérence géographique**, détecte les bots programmés et corrèle les relais rapides entre deux comptes (< 15 min) + **Rapport d'Attribution A4 (SHA-256)** & rattachement **Dossier SDAT**.

## Fonctionnalités majeures — Version 8.2 (« Labo Média SDAT XXL » — 0 clé API)

- **Poste Autonome de Vérification Média & Labo Forensique** (`Onglet Cyber & OSINT` → **`Vérif Image / Vidéo`**, totalement indépendant des dépêches) :
  - **Entrée libre (Lien ou Fichier)** : collez **n'importe quel lien** (Facebook, TikTok, YouTube, X/Twitter, Instagram, Telegram, ou image directe) **ou déposez un fichier local** (JPG/PNG/WebP/MP4/MOV/WebM reçu par WhatsApp ou Telegram).
  - **Auto-Crop anti-bandeaux + Sélection de Zone Précise (Crop ROI à la souris)** : suppression automatique des barres noires/blanches TikTok/WhatsApp et traçage interactif sur un visage, véhicule, écusson, plaque ou bâtiment pour cibler la recherche inversée & l'OCR uniquement sur ce détail.
  - **Vidéo inversée Pro (InVID / AFP)** : extraction automatique des **plans clés FFmpeg** classés par score de netteté/entropie et **scan parallèle automatique des 3 meilleurs plans clés**.
  - **Recherche inversée multi-moteurs 100 % sans clé API** (`PicImageSearch`) : **TinEye** trié par date d'indexation croissante (*1ère apparition exacte*), **Yandex Images** (lieux, visages, architectures), **Google Lens pré-chargé** en 1 clic et **Baidu**.
  - **Labo Forensique Visuel Pro (100 % CPU)** : **ELA réglable** (curseurs qualité/échelle + score d'anomalie 0–100), **Carte de Bruit Capteur** (*Noise Residual*), **Détecteur de Clones** (*Copy-Move Forgery*), **Tables de Quantisation JPEG (`DQT`) & FFT 2D**, **C2PA / IA**, **Audit Vidéo profond `ffprobe`** et **Spectrogramme Audio FFmpeg** (repérage de collages/doublages audio).
  - **OCR Multilingue CPU & Audio Whisper** : lecture des textes incrustés (Tesseract `FR/EN/AR` dans Docker + `RapidOCR ONNX`) + auto-traduction FR + extraction dates/`@comptes`/IOC + extraction/transcription audio Whisper 1-clic.
  - **Météo Historique Officielle + Ombres Solaires (0 clé API)** : archives horaires mondiales depuis 1940 via **Open-Meteo Archive** couplées au calculateur solaire NOAA offline pour vérifier ou démentir une date/lieu sur des vidéos inédites.
  - **Mémoire Interne Multi-Invariante & Passerelle Judiciaire 1-Clic** : mémorisation automatique des 5 empreintes (`dHash`, miroir, `pHash DCT`, crop central) de chaque vérification SDAT, **Rattachement Dossier d'Enquête**, **Scellé Probatoire SHA-256** (`SDAT-EV-...`), capture **Wayback Machine / Archive.today** et **Fiche A4 / PDF**.

## Fonctionnalités majeures — Version 8.0 (« Suite OSINT XXL & Capture Vidéo HD »)

- **Capture & Archivage Vidéo HD Probatoire** (`yt-dlp` + impersonation Chrome `curl_cffi` + `ffmpeg`) : collez un lien **Facebook, TikTok (sans filigrane), YouTube, X/Twitter, Instagram, Telegram** (+1 800 sites), aperçu qualité/résolution, téléchargement meilleure qualité MP4 ou Audio MP3 192k, lecteur intégré, téléchargement sur poste, **empreinte SHA-256**, vérification d'intégrité et **Certificat A4 imprimable** (persisté dans `./data/videos`).
- **Enrichisseur Technique IOC 1-Clic** : sur n'importe quel domaine, IPv4, hash, CVE ou wallet crypto — DNS passif (DoH), RDAP/WHOIS (âge du domaine anti-phishing), ASN/pays, **MalwareBazaar / URLhaus** (Abuse.ch), solde BTC public et score de risque 0–100 (cache 24 h).
- **Flux Menaces Temps Réel** : synchronisation automatique sans clé API **Ransomware.live** (alertes automatiques sur les victimes Afrique de l'Est / Corne / Mer Rouge), **OpenPhish** et **Abuse.ch Feodo Tracker (C2)**.
- **Criblage Sanctions ONU 100 % Offline** : synchronisation locale de la Liste Consolidée officielle du Conseil de Sécurité de l'ONU (XML via `defusedxml`), recherche hors-ligne et criblage automatique de toutes vos **Cibles SDAT**.
- **Atelier Pivot OSINT & Google Dorks SDAT** : croisement en 1 saisie (Nom, Domaine, IP, Email, `@pseudo`, `+253`, Hash, Crypto) sur toute la base interne + **Wayback Machine** + Google Dorks & liens pivots prêts à cliquer.
- **Forensique Étendu & Corrélation Multi-Affaires** : inspection locale **Word (`.docx`) & Excel (`.xlsx`)** (en plus d'EXIF & PDF), capture du **HTML brut** dans les scellés probatoires, **Calculateur Solaire de Chronolocalisation 100 % offline** (vérification des ombres) et détection des **IOC / Cibles partagés entre plusieurs Dossiers**.

## Pack Cyber SDAT — Version 7.0

### Lot 1 — OPSEC, Intégrité & Souveraineté
- **Proxy Média Anti-Fuite IP (`/api/media/proxy`)** : toutes les images distantes transitent par le serveur (anti-SSRF, blocage SVG/HTML, suppression totale EXIF via Pillow JPEG, cache 48 h, `CSP: default-src 'none'`). Les navigateurs analystes ne contactent plus les serveurs d'images externes.
- **Journal d'Audit Chaîné SHA-256** : chaque action critique est liée cryptographiquement à la précédente (`prev_hash` → `entry_hash`) avec vérificateur d'intégrité en 1 clic (`GET /api/audit-logs/verify`).
- **Mode Souverain Strict (1 clic, Chef de Service)** : bloque les IA cloud (Gemini/OpenAI), coupe les traducteurs externes non officiels, force la carte en mode **SVG 100 % hors-ligne** et maintient le Proxy Média actif.
- **HTTPS LAN optionnel** : générateur de certificat SAN autonome (`scripts/generate_lan_tls.py`) si vous déployez hors Docker sur un LAN partagé.

### Lot 2 — Cœur CTI (Onglet `Cyber`)
- **Extracteur IOC Déterministe & Défangé** : indexe automatiquement à l'ingestion `CVE`, `IPv4` publiques, `SHA-256`/`SHA-1`/`MD5`, domaines défangés/`.onion`, portefeuilles crypto (`BTC`, `ETH`, `TRON/USDT`), emails et canaux Telegram. Export en 1 clic aux standards **CSV (anti-injection)**, **STIX 2.1 Bundle** et **MISP Event JSON**.
- **Radar Vulnérabilités CISA KEV + CERT-FR** : synchronisation automatique toutes les 2 h croisée avec le **parc technologique surveillé** (`cyber_watch_stack`, pré-chargé pour Djibouti / Corne de l'Afrique : Fortinet, Cisco, Microsoft Exchange, Windows Server, VMware, MikroTik, Huawei, Apache/Nginx, Ivanti, Oracle).
- **Veille Passive Surface `.dj` & Anti-Phishing** : interrogation passive Certificate Transparency (`crt.sh`) sur les entités stratégiques `.dj` (hors domaines officiels) + détection locale des revendications ransomware / hacktivistes / câbles sous-marins.

### Lot 3 — Forensique EXIF/PDF, Scellement Probatoire SHA-256 & Timeline Dossiers
- **Laboratoire Forensique Local EXIF / GPS / PDF** : analyse d'une image de dépêche ou d'un fichier uploadé (image ou PDF) : détection GPS, appareil photo, logiciel de retouche/IA, décalage de prise de vue > 7 j et IOC embarqués dans les PDF.
- **Scellement Probatoire SHA-256 (1 clic)** : fige un bundle JSON canonique dans `./data/evidence/`, calcule l'empreinte **SHA-256** du bundle et du média, **immunise la dépêche contre la purge**, vérifie l'intégrité disque à la demande et génère un **Certificat A4 / PDF imprimable**.
- **Timeline Unifiée des Dossiers** : frise chronologique regroupant dépêches, notes d'analystes et scellés SHA-256 + IOC rattachés au dossier.

---

## Socle OSINT & Veille Stratégique (V6.0 → V6.4)

- **Collecte Multi-Moteurs & Auto-Heal 3 niveaux** : Google News (6 éditions), Bing News, Yahoo News, GDELT 2.0, Telegram public (`t.me/s/`), YouTube (+ sous-titres FR), Flux RSS/Atom directs, Web Feeds (sites officiels sans RSS), Diff Tracker pages/PDF et transcription audio/radio locale **Whisper CPU**. Auto-découverte RSS intelligente et bascule de secours automatique sur erreurs 403/520/DNS/HTML.
- **Traduction Auto-FR Rapide & Souveraine** : détection de langue multilingue (FR/EN/AR/AM/SO), traduction par lots multi-`q` en 2 vitesses (aperçus cartes instantanés + texte complet à l'ouverture), avec mode souverain local **NLLB-200 CPU** (`scripts/setup_local_nllb.py`) ou **Ollama**.
- **Carte Tactique Corne de l'Afrique & Mer Rouge** : géocodeur 100 % offline, fonds Esri **Tactique Sombre / Satellite / Topographique** (0 clé API) + **SVG Offline** complet (côtes, pays, mers, corridors stratégiques) exportable pour la Revue SDAT.
- **Forensique dHash 64-bit** : détection automatique des photos recyclées (> 7 jours, tolérante au redimensionnement et à la recompression JPEG).
- **Revue de Presse SDAT, SITREP Matinal 07h EAT & Rapports Mensuels** : Quality Gate pré-export, cotations OTAN `A1..F6`, exports **HTML A4 / PDF**, **Word (.docx)**, **Excel (.xlsx)**, diffusion Telegram/Email/Webhook et sauvegarde SQLite chiffrée (`scripts/backup_encrypted.py`).

---

## Développement local (macOS / Linux)

```bash
# Backend Python 3.12 via uv
uv sync --python 3.12 --extra dev
uv run --python 3.12 uvicorn app.main:app --host 127.0.0.1 --port 8090 --reload

# Frontend React 19 + Vite (HMR)
cd frontend
npm install
npm run dev
```

### Tests automatisés & qualité

```bash
# Backend (92 tests : sécurité SSRF/XSS/CORS, SQLite/FTS5, OSINT, Bulletin, Pack Cyber V7, Suite OSINT V8.0, Labo Média V8.1/V8.2, SOCMINT/Anti-Avatar V9.0, parité OpenAPI)
uv run --python 3.12 pytest -v tests/

# Frontend (TypeScript strict + Vitest + Build production)
cd frontend && npm run typecheck && npm run test -- --run && npm run build
```

---

## Exploitation & Sauvegarde

```bash
# Sauvegarde SQLite à chaud
curl -X POST http://127.0.0.1:8080/api/backup

# Sauvegarde chiffrée AES-256 (Fernet) + test de restauration non destructif
python scripts/backup_encrypted.py backup --verify

# Vérification de santé & intégrité de la chaîne d'audit SHA-256
curl http://127.0.0.1:8080/api/health
curl http://127.0.0.1:8080/api/audit-logs/verify
```

---

## Documentation d'Ingénierie (`docs/`)

- [Doc 12 — Plan de Sécurisation & Évolutions V6.2 → V6.4](docs/DOC_12_PLAN_TACHES_SECURISATION_ET_EVOLUTIONS_V6_2.md)
- [Doc 11 — Architecture V6, Sécurité, IA Hybride & Guide d'Exploitation](docs/DOC_11_ARCHITECTURE_V6_ET_GUIDE_EXPLOITATION.md)
- [Doc 00 à Doc 10](docs/) — Cadrage, CdCF, DAT, PSSI, Contrats API, PAQ, Runbook & Roadmap
