# DOC 02 — DOSSIER D'ARCHITECTURE TECHNIQUE (DAT / CdCT)
**Projet :** Plateforme de Veille Géopolitique et Stratégique — *Desk Intelligence OSINT*  
**Auteur :** Architecte Technique & Solutions  
**Date :** Octobre 2026  
**Version :** 1.0.0  

---

## 1. Principes Directeurs & Justification des Choix Techniques

### 1.1 Critères d'Arbitrage d'Architecture
Pour satisfaire les exigences strictes :
1. **Budget 0 € :** Zéro abonnement payant (comme NewsAPI qui est bridé ou payant), utilisation exclusive de protocoles ouverts et flux d'actualités structurés gratuits.
2. **Utilisateur débutant :** Zéro intervention en ligne de commande pour le fonctionnement quotidien ; une application conteneurisée « All-in-One » prête à l'emploi.
3. **Pérennité & Performance :** Serveur puissant (30 Go RAM), mais nous adoptons une stack ultra-légère (< 250 Mo de RAM) pour garantir une réactivité instantanée et laisser 29 Go de RAM disponibles pour le déploiement d'un LLM local (Ollama / Mistral / Llama 3) en Phase 2.

### 1.2 Tableau Comparatif & Justification des Composants

| Composant | Technologie Choisie | Alternatives Envisagées | Pourquoi ce choix ? |
| :--- | :--- | :--- | :--- |
| **Backend & Ingestion** | **Python 3.12 + FastAPI + APScheduler** | Node.js / Express, Go, PHP/FreshRSS | Python est le standard absolu de l'OSINT, du scraping (`feedparser`, `trafilatura`, `readability`) et de l'IA (Phase 2). FastAPI offre des performances asynchrones élevées et génère automatiquement la documentation interactive OpenAPI/Swagger. |
| **Base de Données** | **SQLite 3 avec mode WAL (Write-Ahead Logging)** | PostgreSQL, MongoDB | SQLite en mode WAL est autonome (zéro serveur DB à administrer, zéro fuite mémoire), supporte des milliers de lectures simultanées, stocke tout dans un seul fichier sauvegardable par copie, et dispose d'un moteur de recherche plein texte ultra-rapide (FTS5). |
| **Moteur d'Ingestion** | **Google News RSS Engine + Custom Feeds** | API payantes (NewsAPI, EventRegistry) | Les requêtes Google News RSS structurées (`https://news.google.com/rss/search?q={keyword}&hl=fr&gl=FR&ceid=FR:fr`) fournissent des flux d'actualité mondiaux mis à jour en temps réel sur n'importe quel mot-clé, 100% gratuitement et légalement. |
| **Enrichissement & Scraping** | **Trafilatura + BeautifulSoup + Pyppeteer/HTTPX** | Scraping manuel Regex | `trafilatura` est la bibliothèque de pointe pour extraire le corps textuel des articles de presse, éliminer les bannières publicitaires et récupérer les balises OpenGraph (`og:image`). |
| **Frontend** | **Single Page App Moderne (HTML5/CSS3 Grid/JS ES6 Modules)** | React/Next.js complexe | Une SPA moderne sans dépendances d'outillage lourd (pas de `node_modules` de 500 Mo en production) se charge instantanément, offre un rendu fluide 60fps type Inoreader, et s'exécute directement via le serveur web FastAPI. |
| **Réseau & Sécurité** | **Tailscale VPN Mesh + Binding localhost** | Exposition IP Publique + Port Forwarding | Sécurité maximale : aucun port ouvert sur l'Internet public. L'application écoute sur l'interface Tailscale (`100.x.y.z`). Seuls les appareils authentifiés accèdent au tableau de bord. |
| **Conteneurisation** | **Docker & Docker Compose** | Installation brute sur l'OS | Déploiement reproductible, isolation totale de l'environnement hôte, mise à jour ou sauvegarde en 1 commande. |

---

## 2. Schéma d'Architecture Globale du Système

```
                                    RÉSEAU PRIVÉ TAILSCALE (Zéro exposition publique)
                               ┌─────────────────────────────────────────────────────────────┐
                               │                                                             │
  [ Postes de l'Analyste ]     │                 SERVEUR DÉDIÉ (Linux Ubuntu)                │
  (PC Bureau / Tablette / Tel) │                                                             │
            │                  │  ┌───────────────────────────────────────────────────────┐  │
            │                  │  │       CONTENEUR DOCKER : openveille-desk              │  │
            │                  │  │                                                       │  │
            │ HTTP/WebSocket   │  │   ┌───────────────────────────────────────────────┐   │  │
            └──────────────────┼──┼──►│  Frontend Web Moderne (Vue Magazine Inoreader)│   │  │
                               │  │   │  - Vue Cartes & Liste / Lecteur Immersif      │   │  │
                               │  │   │  - Sélecteur Temporel (24h/7j/30j/Custom)     │   │  │
                               │  │   │  - Gestionnaire Mots-clés Dynamique           │   │  │
                               │  │   └───────────────────────┬───────────────────────┘   │  │
                               │  │                           │ REST API                  │  │
                               │  │   ┌───────────────────────▼───────────────────────┐   │  │
                               │  │   │  FastAPI Application Server (Python 3.12)     │   │  │
                               │  │   │  - Endpoints REST (/api/articles, /keywords)  │   │  │
                               │  │   │  - Moteur de Filtrage Temporel & SQL          │   │  │
                               │  │   │  - Ordonnanceur Ingestion (APScheduler)       │   │  │
                               │  │   └───────────┬───────────────────────┬───────────┘   │  │
                               │  │               │                       │               │  │
                               │  │   ┌───────────▼──────────┐ ┌──────────▼───────────┐   │  │
                               │  │   │  Base SQLite (WAL)   │ │  Collecteur & Parser │   │  │
                               │  │   │  - articles          │ │  - Google News RSS   │   │  │
                               │  │   │  - keywords          │ │  - Enrichissement OG │   │  │
                               │  │   │  - review_picks      │ │  - Dédoublonnage URL │   │  │
                               │  │   └──────────────────────┘ └──────────┬───────────┘   │  │
                               │  └───────────────────────────────────────┼───────────────┘  │
                               └──────────────────────────────────────────┼──────────────────┘
                                                                          │ HTTPS (Sortant)
                                                                          ▼
                                                [ Sources d'Actualités Mondiales ]
                                                - Google News RSS (FR / EN / AR)
                                                - Dépêches de presse internationales
```

---

## 3. Modèle Logique de Données (MLD / Schéma Relationnel)

La base de données SQLite intègre d'ores et déjà les colonnes nécessaires à la **Phase 2 (IA)**, garantissant une évolution sans rupture de schéma.

```sql
-- Table des Mots-clés de Veille
CREATE TABLE IF NOT EXISTS keywords (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    term TEXT NOT NULL UNIQUE,              -- ex: "Houthis / Mer Rouge"
    category TEXT DEFAULT 'Géopolitique',   -- ex: "Sécurité Maritime", "Diplomatie"
    color TEXT DEFAULT '#3b82f6',          -- Couleur du badge UI
    language TEXT DEFAULT 'fr',             -- 'fr', 'en', 'ar'
    is_active BOOLEAN DEFAULT 1,            -- Activation/Désactivation en 1 clic
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    last_synced_at TIMESTAMP NULL
);

-- Table des Articles Collectés
CREATE TABLE IF NOT EXISTS articles (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    guid_hash TEXT NOT NULL UNIQUE,         -- SHA-256(url_canonique) pour dédoublonnage strict
    title TEXT NOT NULL,
    url TEXT NOT NULL,
    source_name TEXT NOT NULL,              -- ex: "RFI", "Le Monde", "Reuters"
    source_favicon TEXT,                    -- Favicon pour l'UI
    published_at TIMESTAMP NOT NULL,        -- Date de publication convertie UTC ISO-8601
    summary TEXT,                           -- Résumé initial du flux RSS
    content_clean TEXT,                     -- Texte propre extrait par trafilatura (sans pubs)
    image_url TEXT,                         -- Image héro / OpenGraph extraite
    reading_time_min INTEGER DEFAULT 2,     -- Temps de lecture calculé (mots / 200)
    keyword_id INTEGER,                     -- Mot-clé ayant déclenché la découverte
    keyword_term TEXT,                      -- Dénormalisation pour performance d'affichage
    is_read BOOLEAN DEFAULT 0,              -- État de lecture de l'analyste
    is_bookmarked BOOLEAN DEFAULT 0,        -- Sélectionné pour la Revue de Presse (Phase 1 & 2)
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    
    -- Colonnes réservées pour la PHASE 2 (Synthèse IA & Bulletins)
    ai_summary TEXT NULL,                   -- Résumé synthétique produit par LLM
    ai_category TEXT NULL,                  -- Classification automatique par thématique IA
    ai_cluster_id TEXT NULL,                -- Rapprochement d'articles traitant du même événement
    ai_sentiment REAL NULL,                 -- Indice de tonalité / criticité (-1.0 à +1.0)
    
    FOREIGN KEY(keyword_id) REFERENCES keywords(id) ON DELETE SET NULL
);

-- Index de performance indispensables pour le filtrage instantané
CREATE INDEX IF NOT EXISTS idx_articles_published_at ON articles(published_at DESC);
CREATE INDEX IF NOT EXISTS idx_articles_keyword_id ON articles(keyword_id);
CREATE INDEX IF NOT EXISTS idx_articles_bookmarked ON articles(is_bookmarked);
CREATE INDEX IF NOT EXISTS idx_articles_guid ON articles(guid_hash);
```

---

## 4. Pipeline de Collecte, Dédoublonnage & Enrichissement

```
  [ Mot-Clé Actif (ex: "Djibouti", "Houthis", "Éthiopie") ]
               │
               ▼
  1. Expansion Multi-Requêtes & Multi-Éditions (KEYWORD_MULTI_QUERIES) :
     - Mondial (US:en), Francophone (FR:fr), Régional (ET:en/KE:en), Arabe (SA:ar)
     - Déclinaisons stratégiques (ports, bases militaires, corridors maritimes, diplomatie)
               │
               ▼
  2. Ingestion & Normalisation (feedparser) :
     - Extraction du Titre, URL canonique, Source, Date de publication
               │
               ▼
  3. Dédoublonnage cryptographique double niveau :
     - Hash SHA-256 de l'URL normalisée (guid_hash)
     - Dédoublonnage par similarité stricte de titre par sujet
               │
               ▼ (Si nouvel article)
  4. Enrichissement asynchrone & Bouclier Anti-Consentement RGPD :
     - Injection des cookies d'autorisation Google (SOCS, CONSENT)
     - Interception catégorique de `consent.google.com` et dépaquetage de l'URL réelle (`continue=`)
     - Filtre de salubrité textuelle `is_garbage_content()` (rejet des bannières de cookies / captchas)
     - Extraction d'image OpenGraph / Twitter Cards (avec image thématique de secours)
     - Extraction du texte lisible débarrassé des publicités via trafilatura
     - Calcul du temps de lecture estimé
               │
               ▼
  5. Insertion atomique en Base SQLite (WAL Mode) & Décompte par Période :
     - Calcul dynamique des agrégats (24h, 48h, 7j, 30j, tout historique)
     - Attribution croisée intelligente (détection du mot-clé dans les titres des flux régionaux)
               │
               ▼
  6. Réactivité Frontend & Synchronisation au Focus :
     - Les badges de l'UI affichent exactement le volume de la période active (zéro divergence)
     - Auto-sync au rechargement de page (F5) et lors du retour sur l'onglet (`visibilitychange`)
```

---

## 5. Préparation Native pour la Phase 2 (Extension IA)

L'architecture est spécifiquement conçue pour que la Phase 2 se greffe sans modifier le cœur de l'application :
1. **Modèle de données prêt :** Les colonnes `ai_summary`, `ai_category`, `ai_cluster_id` sont déjà créées.
2. **Hook d'enrichissement asynchrone :** Un worker Python indépendant pourra interroger périodiquement les articles marqués `is_bookmarked = 1` ou les articles du jour pour :
   - Appeler un modèle local (via Ollama hébergé sur les 30 Go de RAM du serveur) ou une API souveraine.
   - Générer le briefing exécutif structuré : « *Points de situation géopolitique des dernières 24h* ».
   - Exporter un rapport PDF élégant prêt pour la diffusion.
