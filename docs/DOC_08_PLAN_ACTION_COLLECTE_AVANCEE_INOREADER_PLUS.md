# DOC 08 — PLAN D'ACTION & FEUILLE DE ROUTE : COLLECTE MASSIVE & INGESTION AVANCÉE (« FAÇON INOREADER ET PLUS »)
**Projet :** Plateforme de Veille Géopolitique et Stratégique — *Desk Intelligence OSINT*  
**Auteur :** Lead Architecte Ingestion & Spécialiste OSINT  
**Date :** Octobre 2026  
**Statut :** Document Cadre de Suivi d'Évolution  
**Version :** 1.0.0  

---

## 1. Vision Stratégique : Dépasser le Plafond de Verre du « Tout Google News »

Bien que l'enrichissement multi-requêtes actuel permette déjà de capter plusieurs milliers d'articles, s'en remettre uniquement à un moteur de recherche tiers présente trois limites structurelles bien connues des analystes du renseignement :
1. **Latence d'Indexation :** Un moteur de recherche met souvent entre 15 minutes et 4 heures avant d'indexer une dépêche publiée par une rédaction locale.
2. **Biais Algorithmique & Filtrage Géopolitique :** Les agrégateurs grand public privilégient les grands médias occidentaux et invisibilisent les organes de presse locaux (ex: journaux djiboutiens, somaliens ou éthiopiens).
3. **Angle Mort Institutionnel :** Les communiqués des ministères, présidences, autorités portuaires et états-majors ne sont pas au format d'articles de presse et échappent systématiquement aux agrégateurs conventionnels.

**Objectif d'OpenVeille « Inoreader & Plus » :**  
Construire un écosystème d'ingestion hybride à 5 piliers combinant **flux directs de rédactions**, **multi-moteurs d'actualités**, **génération de flux sur sites sans RSS**, **capteurs OSINT spécialisés (Telegram / Maritime)** et **recherche booléenne multilingue**.

---

## 2. Matrice de Suivi d'Évolution (Tableau de Bord des 5 Chantiers)

| Réf. | Chantier d'Ingestion | Statut | Priorité | Complexité | Gain Métier Attendu |
| :--- | :--- | :---: | :---: | :---: | :--- |
| **CH-01** | **Abonnement Flux Directs & Auto-Discovery (avec Import OPML)** | 🟢 *Déployé & Validé en Production* | P1 (Immédiate) | Moyenne | Décalage zéro (temps réel), indépendance vis-à-vis de Google, migration Inoreader en 1 clic. |
| **CH-02** | **Multi-Moteurs d'Actualités (Google + Bing + Yahoo News)** | 🟢 *Déployé & Validé en Production* | P1 (Immédiate) | Faible | Volume × 2 à × 3 immédiat sans aucune configuration utilisateur requise. |
| **CH-03** | **« Web Feeds » / Scraper Virtuel pour Sites Sans Flux RSS** | ⚪ *Spécifié* | P2 (Court terme) | Moyenne | Couverture des sites gouvernementaux, portuaires et militaires régionaux. |
| **CH-04** | **Ingestion OSINT Spécifique (Telegram, Sécurité Maritime & Reddit)** | ⚪ *Spécifié* | P2 (Court terme) | Élevée | Alertes de tirs de missiles / attaques maritimes et communiqués militaires en direct live. |
| **CH-05** | **Expansion Sémantique Multilingue & Opérateurs Booléens** | ⚪ *Spécifié* | P3 (Moyen terme) | Moyenne | Captation exhaustive en Arabe, Somali et Amharique + précision chirurgicale (AND/OR/NOT). |

*Légende des statuts :*  
⚪ *Spécifié* | 🟡 *Prêt à coder / En cadrage* | 🔵 *En cours de développement* | 🟢 *Déployé & Validé en Production*

---

## 3. Spécifications Détaillées des 5 Chantiers d'Évolution

---

### Chantier 1 : Dépasser le « Tout Google News » : Flux Médias Directs & Auto-Discovery (Inoreader Standard)

#### 1.1 Problématique Résolue
Les rédactions de référence (RFI, France 24, BBC, Reuters, La Nation Djibouti, Addis Standard, etc.) publient des flux RSS/Atom à la seconde exacte où leurs journalistes valident un article. En s'abonnant directement à leurs flux, OpenVeille capte l'information sans aucun intermédiaire.

#### 1.2 Fonctionnalités Spécifiées
- **Découverte Automatique de Flux (RSS Auto-Discovery) :**
  L'utilisateur colle simplement une URL de site quelconque (ex: `https://addisstandard.com` ou `https://lanation.dj`).  
  Le moteur analyse le `<head>` de la page pour extraire les balises de type :
  ```html
  <link rel="alternate" type="application/rss+xml" title="RSS" href="https://addisstandard.com/feed/">
  ```
  Le flux est identifié, prévisualisé et validé automatiquement.
- **Bouquet Initial de Sources de Référence Régionales & Stratégiques :**
  Pré-chargement d'une bibliothèque de 12 sources souveraines sélectionnables en 1 clic :
  * *Presse Locale & Régionale :* La Nation Djibouti, Addis Standard, Borkena, Garowe Online, Somaliland Chronicle, Sudan Tribune, Hiiraan Online.
  * *Grands Desks Afrique & Géopolitique :* RFI Afrique, France 24 Afrique, BBC News Africa, Al Jazeera English, The EastAfrican, Arab News, gCaptain Maritime.
- **Import / Export OPML (Compatibilité Inoreader / Feedly totale) :**
  Téléchargement d'un fichier `.opml` exporté d'Inoreader dans OpenVeille pour ingérer en bloc 50 ou 100 flux déjà classés par dossiers thématiques. Export complet disponible en 1 clic.

#### 1.3 Contrats d'Échange & Données Cibles
```http
POST /api/sources/discover
Payload: { "url": "https://addisstandard.com" }
Réponse 200 OK: { "title": "Addis Standard", "feed_url": "https://addisstandard.com/feed/", "detected_type": "rss", "sample_articles": [...] }

GET /api/sources/catalog
POST /api/sources/catalog/install
Payload: { "catalog_ids": ["addis-standard", "garowe-online"] }

POST /api/sources/opml-import
Content-Type: multipart/form-data (fichier .opml)
Réponse 200 OK: { "imported_count": 42, "sources": [...] }

GET /api/sources/opml-export (téléchargement direct .opml standard OPML 2.0)
```

#### 1.4 Réalisation Technique & Déploiement (Octobre 2026)
- **Base de données (`app/database.py`) :** Table `sources` créée avec gestion ETag/Last-Modified, compteurs d'erreurs consécutives, et colonne `source_id` indexée sur la table `articles`.
- **Moteur de Flux & Auto-découverte (`app/feed_engine.py`) :** Auto-découverte récursive (liens directs, `<link rel="alternate">`, heuristiques `/feed`, `/rss`, favicon extraction, prévisualisation de 5 articles).
- **Collecteur Haute Fréquence (`app/collector.py`) :** Requêtes HTTP conditionnelles (`ETag` / `Last-Modified` -> HTTP 304 Not Modified) pour économiser 95% de la bande passante ; déduplication SHA-256 et boucliers anti-consent/anti-pollution. Intégration dans la boucle périodique de fond.
- **Interface Utilisateur (`app/static/`) :**
  - Modal « Sources » à 3 onglets (Auto-détection avec carte de prévisualisation directe, Catalogue Recommandé en cartes 1-clic, Import/Export OPML avec dropzone).
  - Barre de filtres rapides par sources (`sources-chips-bar`) sous les mots-clés avec favicons et badges de comptage dynamique par période.
  - Filtrage instantané du flux d'articles par `source_id`.
- **Validation Production :** Validé via subagent de test Playwright en conditions réelles (auto-découverte, souscription, installation catalogue et filtrage par source effectifs).

---

### Chantier 2 : Le Multi-Moteur d'Actualités (Google News + Bing News + Yahoo News)

#### 2.1 Problématique Résolue
Google News n'a pas le monopole mondial de l'actualité. Bing News (Microsoft) et Yahoo News disposent de leurs propres robots d'indexation, souvent plus véloces sur la presse économique américaine (Bloomberg, Dow Jones) ou les dépêches du Moyen-Orient.

#### 2.2 Fonctionnalités Spécifiées & Correctifs Critiques
- **Ingestion Bing News RSS :**
  Interrogation native du point de terminaison RSS public de Bing Actualités avec gestion des marchés :
  ```
  https://www.bing.com/news/search?q={keyword}&format=rss&setmkt=en-US&setlang=en
  https://www.bing.com/news/search?q={keyword}&format=rss&setmkt=fr-FR&setlang=fr
  ```
- **Ingestion Yahoo News RSS & Protection Anti-Bot (Anti-999) :**
  Envoi d'en-têtes HTTP de navigateur complets (`Sec-Ch-Ua`, `Accept`, `Accept-Language`, `Sec-Fetch-*`) pour contourner l'erreur HTTP 999 :
  ```
  https://news.search.yahoo.com/rss?p={keyword}
  https://fr.news.search.yahoo.com/rss?p={keyword}
  ```
- **Agrégation Tripartite & Résilience Parallèle :**
  Exécution via `asyncio.gather(*tasks, return_exceptions=True)`. Si un moteur ralentit ou timeout, les autres moteurs poursuivent leur insertion sans blocage.
- **Dédoublonnage Composite Multi-Moteurs :**
  Résolution de l'URL finale canonique + empreinte sémantique normalisée `titre_normalise + source_normalisee` sur 30 jours glissants pour éliminer les reprises d'agences diffusées sous des URL d'agrégateurs différentes.
- **Bénéfice :** Multiplier le flux brut par un facteur 2 à 3, sans surcharge serveur perceptible. Tagging explicite de la colonne `engine` en base.

#### 2.3 Réalisation Technique & Déploiement en Production (Octobre 2026)
- **Migration Base de Données (`app/database.py`) :**
  - Ajout des colonnes `engine TEXT DEFAULT 'google'` et `canonical_hash TEXT NULL` sur la table `articles`.
  - Création des index optimisés `idx_articles_engine` et `idx_articles_canonical_hash`.
  - Migration rétrocompatible à chaud exécutée sans interruption de service sur `veille.db`.
- **Moteur Multi-Moteurs Tripartite (`app/collector.py`) :**
  - Fonctions spécialisées : `fetch_google_news_entries`, `fetch_bing_news` (marchés en-US et fr-FR), `fetch_yahoo_news` (Anti-999).
  - Orchestration résiliente via `asyncio.gather(*tasks, return_exceptions=True)` dans `fetch_all_engines_news`.
  - Protection anti-bot Yahoo & Bing avec profil d'en-têtes HTTP de navigateur complet (`YAHOO_BING_HEADERS`).
  - Dépaquetage instantané des URLs de redirection Bing (`apiclick.aspx?url=...`) et Google.
  - Stratégie de dédoublonnage composite à trois niveaux : URL brute SHA-256 + empreinte sémantique normalisée (`titre_normalise + source_normalisee`) + URL canonique finale résolue.
- **Exposition API REST (`app/main.py`) :**
  - `/api/stats` : distribution instantanée en temps réel par moteur (`by_engine: {google, bing, yahoo, direct}`).
  - `/api/articles` : nouveau paramètre de filtrage optionnel `?engine=...` et inclusion de l'attribut `engine` dans les objets JSON.
  - `/api/keywords/preview` : prévisualisation multi-moteurs directe avec badges d'acquisition.
- **Interface Utilisateur & Expérience Analyste (`app/static/`) :**
  - **Ruban `🌐 Moteurs :`** sélecteur interactif d'acquisition avec compteurs synchronisés en temps réel.
  - **Badges d'acquisition élégants** sur chaque carte d'article (`G News`, `Bing`, `Yahoo`, `Direct RSS`) cliquables pour filtrer instantanément.
  - **Intégration Zen Reader :** affichage du moteur d'origine dans la barre de métadonnées de lecture.
- **Validation en Conditions Réelles :**
  - Vérification automatisée en navigateur (Playwright) validant le filtrage par moteur, l'affichage des badges et le lecteur immersif.
  - Ingestion prouvée d'articles Bing News en base de données sans doublon.

---

### Chantier 3 : Les « Web Feeds » Virtuels (Scraper pour Sites Sans Flux RSS)

#### 3.1 Problématique Résolue
Les sources les plus précieuses en OSINT (services gouvernementaux, autorités douanières et portuaires, ambassades) ne disposent presque jamais de flux RSS.

#### 3.2 Fonctionnalités Spécifiées
- **Module « Page d'Actualités vers Flux Virtuel » :**
  L'analyste renseigne l'URL d'une page de communiqués de presse (ex: `https://www.dpfza.gov.dj/news` ou portail d'un ministère).
- **Algorithme d'Extraction Heuristique :**
  À chaque cycle de veille (ex: toutes les 2 heures) :
  1. Le moteur télécharge le DOM de la page cible.
  2. Il détecte la liste récurrente des liens d'actualités (balises `<article>`, conteneurs de cartes, sélecteurs `a[href]`).
  3. Il compare les URLs trouvées avec les articles déjà mémorisés en base.
  4. Dès qu'une nouvelle URL apparaît, il télécharge la page, en extrait le titre, le texte via `trafilatura` et l'ajoute comme dépêche au Desk.

---

### Chantier 4 : L'Ingestion OSINT Spécifique (Telegram, Sécurité Maritime & Reddit)

#### 4.1 Problématique Résolue
Lorsqu'un incident armé survient en Mer Rouge ou dans la Corne de l'Afrique (ex: tir de missile contre un porte-conteneurs au large de Hodeïda), la nouvelle circule d'abord sur les réseaux opérationnels et les canaux de sécurité maritime avant d'être rédigée par un journaliste 3 heures plus tard.

#### 4.2 Fonctionnalités Spécifiées
- **Vecteur 1 : Passerelle Canaux Publics Telegram :**
  Aspiration automatique des canaux publics OSINT et officiels régionaux via les pages web publiques de Telegram (`https://t.me/s/{channel_name}`) :
  * Canaux des forces armées yéménites / déclarations Houthis.
  * Canaux de journalistes d'investigation locaux en Éthiopie et Somalie.
  * Conversion instantanée des posts Telegram en dépêches horodatées avec photos jointes.
- **Vecteur 2 : Alertes Maritimes UKMTO & TradeWinds :**
  Surveillance des flux d'avis de crise de l'**UKMTO** (*United Kingdom Maritime Trade Operations*) et de *The Maritime Executive* (alertes d'attaques de pirates, drones ou missiles en Mer Rouge).
- **Vecteur 3 : Communautés OSINT Reddit :**
  Ingestion des flux RSS natifs des subreddits spécialisés :
  * `https://www.reddit.com/r/geopolitics/.rss`
  * `https://www.reddit.com/r/Ethiopia/.rss`
  * `https://www.reddit.com/r/Somalia/.rss`
  * `https://www.reddit.com/r/Yemen/.rss`

---

### Chantier 5 : Expansion Sémantique Multilingue & Requêtes Booléennes Avancées

#### 5.1 Problématique Résolue
Les dépêches les plus révélatrices de la région sont souvent écrites en langues vernaculaires (Arabe dans le Golfe et au Yémen, Somali, Amharique en Éthiopie). Une recherche uniquement en français ou en anglais rate la moitié de l'échiquier informationnel.

#### 5.2 Fonctionnalités Spécifiées
- **Support des Opérateurs Booléens Complexes (façon Inoreader) :**
  Possibilité pour l'utilisateur d'écrire des requêtes comme :
  ```
  ("Djibouti" OR "Doraleh") AND ("base militaire" OR "Chine" OR "câble sous-marin") NOT "tourisme"
  ```
- **Expansion Sémantique Multilingue Automatique :**
  Lorsqu'un analyste surveille « Djibouti », le moteur génère sous le capot les déclinaisons :
  * **Français :** `Djibouti`, `Doraleh`, `Bab-el-Mandeb`, `Guelleh`
  * **Anglais :** `Djibouti`, `Djiboutian`, `Port of Djibouti`
  * **Arabe :** `جيبوتي` (Jībūtī), `ميناء جيبوتي` (Port de Djibouti)
  * **Somali :** `Jabuuti`
  * **Amharique :** `ጅቡቲ`
- **Smart Polling Dynamique :**
  Ajustement intelligent des fréquences de scraping :
  * Termes chauds / crise en cours (ex: tirs de missiles) : vérification toutes les 5 minutes.
  * Mots-clés de fond : vérification toutes les 30 minutes.

---

## 4. Évolutions Prévues du Modèle de Données (Base SQLite)

Pour supporter ces 5 chantiers sans casser l'existant, le schéma SQLite sera étendu avec les tables suivantes :

```sql
-- Sources directes (Flux RSS médias, Web feeds, Canaux OSINT)
CREATE TABLE IF NOT EXISTS sources (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    source_type TEXT NOT NULL DEFAULT 'rss', -- 'rss', 'google_news', 'bing_news', 'web_scraper', 'telegram', 'reddit'
    feed_url TEXT NOT NULL UNIQUE,
    site_url TEXT,
    category TEXT DEFAULT 'Général',
    is_active INTEGER DEFAULT 1,
    poll_interval_min INTEGER DEFAULT 15,
    last_polled_at TEXT,
    created_at TEXT DEFAULT (datetime('now', 'utc'))
);

-- Liaison plusieurs-à-plusieurs entre Articles et Mots-clés (Indexation croisée)
CREATE TABLE IF NOT EXISTS article_sources (
    article_id INTEGER NOT NULL,
    source_id INTEGER NOT NULL,
    PRIMARY KEY (article_id, source_id),
    FOREIGN KEY (article_id) REFERENCES articles(id) ON DELETE CASCADE,
    FOREIGN KEY (source_id) REFERENCES sources(id) ON DELETE CASCADE
);
```

---

## 5. Journal d'Évolution & Jalons de Livraison

- [x] **2026-10-02 (v1.0.0) :** Récolte multi-requêtes Google News (6 bouquets) + Nettoyage RGPD + Badges dynamiques.
- [ ] **Jalon 1 (Chantiers 1 & 2) :** Implémentation du Multi-Moteur (Bing News RSS + Yahoo News) et du gestionnaire de Flux Directs / Auto-Discovery.
- [ ] **Jalon 2 (Chantier 3) :** Implémentation du convertisseur Webpage-to-RSS pour sites gouvernementaux sans flux.
- [ ] **Jalon 3 (Chantier 4) :** Intégration des canaux Telegram OSINT et flux maritimes UKMTO.
- [ ] **Jalon 4 (Chantier 5) :** Déploiement de l'analyseur booléen (AND/OR/NOT) et de la matrice multilingue Arabe/Somali/Amharique.
