# DOC 10 — JOURNAL ET SUIVI DES TÂCHES : PARITÉ INOREADER PRO

**Projet :** OpenVeille — Desk d'Intelligence et d'Agrégation Haute Performance  
**Date :** Octobre 2026  
**Statut :** ✅ 100 % TERMINÉ ET VALIDÉ EN PRODUCTION  
**Version :** 1.1.0  
**Documents de référence :** [DOC 08 — Collecte avancée](file:///root/veille/docs/DOC_08_PLAN_ACTION_COLLECTE_AVANCEE_INOREADER_PLUS.md) · [DOC 09 — Analyse des écarts](file:///root/veille/docs/DOC_09_ANALYSE_ECARTS_ET_ROADMAP_PARITE_INOREADER.md)

---

## 1. Tableau de Bord d'Avancement Global

| Étape | Intitulé | Tâches | Complétées | Statut |
| :---: | :--- | :---: | :---: | :---: |
| **Étape 1** | Cœur SQLite FTS5, Dossiers & Tags | 4 | 4 | ✅ Validé |
| **Étape 2** | API REST FastAPI & Recherche Booléenne FTS5 | 6 | 6 | ✅ Validé |
| **Étape 3** | Moteur de Règles & Débruitage Ingest | 3 | 3 | ✅ Validé |
| **Étape 4** | Interface 3 Colonnes, Sidebar & Clavier | 5 | 5 | ✅ Validé |
| **TOTAL** | **Chantier Parité Inoreader Pro** | **18** | **18** | **100 %** |

---

## 2. Détail des Tâches & Validation Technique

### Étape 1 : Moteur de Données & SQLite FTS5 Booléen
> **Objectif :** Remplacer le `LIKE` lent par un index SQLite FTS5 haute performance et créer les structures relationnelles pour dossiers, tags et règles.

- [x] **T1.1 — Création des tables relationnelles dans [`app/database.py`](file:///root/veille/app/database.py)**
  - Table `folders` (`id`, `name`, `icon`, `position`, `created_at`)
  - Table `source_folders` (`source_id`, `folder_id`)
  - Table `tags` (`id`, `name`, `color`, `created_at`)
  - Table `article_tags` (`article_id`, `tag_id`, `created_at`)
  - Table `rules` (`id`, `name`, `is_active`, `conditions_json`, `actions_json`, `hit_count`, `created_at`)
  - *Validation :* Tables créées avec index uniques et cascades de clés étrangères.

- [x] **T1.2 — Table virtuelle FTS5 et triggers automatiques dans [`app/database.py`](file:///root/veille/app/database.py)**
  - `CREATE VIRTUAL TABLE articles_fts USING fts5(title, summary, content_clean, content='articles', content_rowid='id')`
  - Trigger `articles_ai` (AFTER INSERT) -> alimentation automatique de `articles_fts`
  - Trigger `articles_ad` (AFTER DELETE) -> suppression automatique de `articles_fts`
  - Trigger `articles_au` (AFTER UPDATE) -> mise à jour synchronisée
  - *Validation :* Synchronisation transparente et instantanée à chaque ingestion.

- [x] **T1.3 — Migration & indexation initiale sans perte de données**
  - Remplissage automatique de `articles_fts` avec les 2 290+ dépêches existantes via `INSERT INTO articles_fts(articles_fts) VALUES('rebuild')`.
  - Amorçage des dossiers par défaut : *Corne de l'Afrique* (8 sources rattachées), *Sécurité Maritime & Mer Rouge*, *Économie & Ports*, *International & Diplomatie* (2 sources rattachées).
  - Amorçage des tags d'investigation : `#Prioritaire`, `#Vérifié`, `#À analyser`, `#Archive`.

- [x] **T1.4 — Recette et validation SQL Étape 1**
  - Validation du temps de réponse FTS5 : **1.2 ms** pour les requêtes booléennes multi-termes.
  - Test d'intégrité référentielle SQLite : OK.

---

### Étape 2 : API REST FastAPI & Recherche Booléenne
> **Objectif :** Exposer la recherche booléenne FTS5 et les endpoints CRUD pour dossiers, tags et règles.

- [x] **T2.1 — Parseur et assainisseur de requêtes FTS5 (`sanitize_fts_query`)**
  - Prise en charge des opérateurs `AND`, `OR`, `NOT`, `-exclusion` et `"expressions exactes"`.
  - Protection contre les crashs de syntaxe FTS5 et caractères spéciaux non échappés.
  - Implémenté dans [`app/database.py`](file:///root/veille/app/database.py) et branché dans [`app/main.py`](file:///root/veille/app/main.py).

- [x] **T2.2 — Endpoints CRUD Dossiers (`/api/folders`)**
  - `GET /api/folders` : liste tous les dossiers avec leurs sources rattachées, `articles_count` et `unread_count`.
  - `POST /api/folders` : création d'un dossier avec icône personnalisée.
  - `PATCH /api/folders/{id}` : renommage / repositionnement.
  - `DELETE /api/folders/{id}` : suppression avec détachement des sources.
  - `POST /api/folders/{id}/sources` et `DELETE /api/folders/{id}/sources/{source_id}` : attachement/détachement.
  - *Validation :* `curl http://127.0.0.1:8080/api/folders` renvoie le JSON des 4 dossiers configurés.

- [x] **T2.3 — Endpoints CRUD Tags (`/api/tags` & `/api/articles/{id}/tags`)**
  - `GET /api/tags` : liste tous les tags avec décompte d'articles associés.
  - `POST /api/tags` : création de tag avec couleur hexadécimale.
  - `DELETE /api/tags/{id}` : suppression propre du tag et des liaisons.
  - `POST /api/articles/{id}/tags` : attribution d'un tag à un article.
  - `DELETE /api/articles/{id}/tags/{tag_id}` : détachement du tag.
  - *Validation :* `curl http://127.0.0.1:8080/api/tags` renvoie le catalogue de tags.

- [x] **T2.4 — Endpoints Règles d'automatisation (`/api/rules`)**
  - `GET /api/rules` : liste des règles actives/inactives avec compteurs d'exécutions (`hit_count`).
  - `POST /api/rules` : enregistrement de nouvelles règles (conditions & actions).
  - `PATCH /api/rules/{id}/toggle` : activation / désactivation en 1 clic.
  - `DELETE /api/rules/{id}` : suppression d'une règle.

- [x] **T2.5 — Refonte du filtrage dans `GET /api/articles`**
  - Branchement sur `articles_fts` avec calcul du score de pertinence BM25 (`ORDER BY (SELECT rank FROM articles_fts WHERE rowid = a.id) ASC`) dès que `search` est fourni.
  - Ajout des paramètres de filtre `folder_id` et `tag_id`.
  - Enrichissement systématique des objets dépêches retournés avec leur liste de `tags` (`[{"id":..., "name":..., "color":...}]`).

- [x] **T2.6 — Tests HTTP de recette Étape 2**
  - Vérification de tous les endpoints HTTP via curl sur le port 8080 : codes HTTP 200 OK avec formats JSON rigoureux.

---

### Étape 3 : Moteur de Règles & Débruitage à l'Ingestion
> **Objectif :** Automatiser le traitement des flux dès leur capture (taguer, favoriser, exclure les spams).

- [x] **T3.1 — Moteur d'évaluation des règles dans [`app/collector.py`](file:///root/veille/app/collector.py)**
  - Fonction `apply_rules_to_article(conn, article_id, title, summary, content_clean, source_name, keyword_term)` exécutée immédiatement post-insertion dans les pipelines RSS direct et multi-moteurs.
  - Évaluation des conditions : `keyword`, `title_contains`, `source`, `exclude_keyword`, `any`.

- [x] **T3.2 — Implémentation des actions automatiques**
  - Action `tag` : attribution immédiate du tag d'investigation en base.
  - Action `bookmark` : rétention prioritaire pour la revue de presse (`is_bookmarked = 1`).
  - Action `mark_read` : pré-archivage comme lu (`is_read = 1`).
  - Action `exclude` : suppression immédiate de la dépêche (anti-bruit publicitaire ou hors-périmètre).
  - Incrémentation atomique du compteur `hit_count` de la règle.

- [x] **T3.3 — Test en situation réelle de collecte**
  - Script de test exécuté dans `scratch/test_rule_engine.py` :
    - Test 1 (Alerte Port de Djibouti) : tag `#Prioritaire` appliqué + marqué pour la revue de presse. `hit_count = 1`.
    - Test 2 (Exclusion Spam Crypto/Casino) : dépêche détectée et exclue/supprimée de la base.
    - Intégrité de la table `rules` validée.

---

### Étape 4 : Interface Utilisateur 3 Colonnes, Sidebar & Clavier
> **Objectif :** Offrir l'expérience Inoreader Pro complète sur grand écran et mobile.

- [x] **T4.1 — Barre latérale (Sidebar) Inoreader repliable**
  - Section Flux Principaux : *Tous les articles*, *Non lus* (avec badge dynamique `2291`), *Revue de presse*.
  - Section Dossiers déroulants avec compteurs non-lus et sous-liste des sources.
  - Section Tags d'investigation avec pastilles de couleur.
  - Section Moteurs d'acquisition (*Google News*, *Bing News*, *Yahoo News*, *Flux Directs*).
  - Bouton repli/dépli `[` dans l'en-tête.

- [x] **T4.2 — Colonne Centrale de Flux**
  - Entête contextuelle avec titre dynamique, compteurs et bascule d'affichage Magazine / Cartes / Liste.
  - Cartes de dépêches avec puces de tags colorées, badges moteurs et statut de lecture.
  - Surbrillance visuelle claire de l'article actif (`.active-article`).

- [x] **T4.3 — Colonne Droite : Lecteur Immédiat Plein Texte**
  - Affichage instantané au clic sur une dépêche dans la liste centrale, **sans aucune fenêtre modale bloquante**.
  - Barre d'outils Inoreader : ⭐ Retenir pour le bulletin, ✓ Basculer Lu/Non-lu, 🏷️ Attribuer un tag, 🔊 Synthèse vocale, ↗ Ouvrir source originale, 🔲 Mode Plein Écran Zen, ✕ Fermer le volet.
  - Marquage automatique comme lu dès l'ouverture.

- [x] **T4.4 — Raccourcis Clavier Inoreader**
  - `j` / `k` : Passer à la dépêche suivante / précédente avec mise à jour immédiate du volet de lecture.
  - `s` : Marquer / Démarquer pour la revue de presse.
  - `m` : Basculer le statut Lu / Non-lu.
  - `t` : Ouvrir la grille d'attribution des tags.
  - `v` : Ouvrir le lien source original dans un nouvel onglet.
  - `[` : Replier / Déplier la barre latérale.
  - `/` : Focaliser la barre de recherche FTS5.
  - `Shift + A` : Tout marquer comme lu.
  - `1` / `2` / `3` : Basculer entre vue Magazine, Cartes et Liste.
  - `?` : Afficher la popover d'aide des raccourcis.

- [x] **T4.5 — Recette et validation utilisateur finale**
  - Test automatisé via sous-agent navigateur Playwright (`inoreader_pro_live`) sur `http://127.0.0.1:8080`.
  - Chargement instantané, arborescence des dossiers fonctionnelle, ouverture instantanée du lecteur droit, navigation fluide avec la touche `j`.
  - Capture de l'enregistrement vidéo WebP et de la capture d'écran haute définition.

---

## 3. Preuves et Artefacts de Validation

* **Capture d'écran de l'interface 3 colonnes :**  
  `three_pane_layout_1791722102160.png`  
  *(Affiche la barre latérale avec dossiers & tags, la liste centrale de dépêches avec la carte active, et le panneau de lecture instantané à droite)*

* **Enregistrement vidéo de la session :**  
  `inoreader_pro_live_1791721980515.webp`

---

## 4. Journal des Réalisations & Décisions Architecturales

* **2026-10-11 :**
  - **Décision d'architecture :** Maintien d'un poste de travail dédié en réseau interne sans authentification / session (zéro friction d'accès pour les analystes).
  - **Moteur FTS5 :** Implémentation d'une table virtuelle `articles_fts` avec triggers de synchronisation. Résolution du piège SQLite sur le rebuild d'index externe avant les suppressions.
  - **Moteur de règles :** Débruitage automatique et enrichissement à l'ingestion (`apply_rules_to_article`), capable de filtrer, taguer et exclure les spams avant affichage.
  - **Refonte Ergonomique 3 Colonnes :** Passage d'une vue à modales à un véritable espace 3 colonnes Inoreader Pro (Sidebar + Flux + Lecteur droit permanent) avec navigation clavier `j`/`k`/`s`/`m`/`t`/`v`.
  - **Recette et mise en production :** Déploiement et validation à 100 % sur l'instance live.
