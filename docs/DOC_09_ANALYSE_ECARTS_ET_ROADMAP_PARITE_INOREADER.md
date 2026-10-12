# DOC 09 — FEUILLE DE ROUTE « MOTEUR DE VEILLE & EXPÉRIENCE INOREADER »
**Projet :** OpenVeille — Plateforme Autonome de Veille & Agrégation Haute Performance
**Date :** Octobre 2026
**Statut :** Document de référence & Plan d'évolution technique
**Version :** 2.1.0 (Focus Moteur, Robustesse & Ergonomie — Sans Authentification)
**Documents liés :** [DOC 07 — Benchmark Inoreader](DOC_07_BENCHMARK_ET_RETROCONCEPTION_INOREADER.md) · [DOC 08 — Collecte multi-moteurs](DOC_08_PLAN_ACTION_COLLECTE_AVANCEE_INOREADER_PLUS.md)

---

## 1. Objectif & Principes Directeurs

L'objectif est d'amener le **moteur d'OpenVeille** et ses **fonctionnalités de triage et de lecture** au niveau d'**Inoreader Pro** (et de le dépasser en rapidité et en personnalisation locale), en restant un outil universel, direct et réactif.

### Principes directeurs :
1. **Zéro Authentification :** Aucun écran de connexion, aucun mot de passe, aucun JWT. Accès direct et instantané pour l'analyste.
2. **Moteur Universel & Agnostique :** Le moteur ne dépend d'aucune thématique figée dans le marbre. Il est conçu pour avaler n'importe quel flux ou mot-clé avec une efficacité maximale.
3. **Performance & Vitesse Temps Réel :** Recherche plein texte instantanée (< 50 ms), pagination fluide sans latence, interface réactive sans rechargement lourd.
4. **Ergonomie de Traitement Massif :** Permettre de trier, lire et filtrer des centaines de dépêches par jour au clavier sans popups bloquantes.

---

## 2. Le Moteur et ses Fonctionnalités : État des Lieux & Écarts Inoreader

Légende : ✅ Réalisé · 🟡 Partiel · ❌ À Développer

### 2.1 Cœur du Moteur d'Acquisition & Ingestion

| Fonctionnalité | État actuel | Cible Inoreader & Amélioration Moteur | Priorité |
| :--- | :---: | :--- | :---: |
| **Collecte Directe RSS/Atom** | ✅ | Auto-discovery, gestion ETag/Last-Modified (304), fallback Google News. | Acquis |
| **Veille Mots-clés Multi-moteurs** | ✅ | Google News + Bing News + Yahoo News avec requêtes résilientes. | Acquis |
| **Dédoublonnage Intelligent** | 🟡 | Dédoublonnage URL + hash composite (titre normalisé + source). **À améliorer :** Similarité textuelle (détection des dépêches identiques reprises par des médias différents). | **P1** |
| **Santé & Gestion des Sources** | 🟡 | Auto-désactivation des flux en échec, édition en ligne des sources (renommer, réassigner, changer d'URL). | **P0** |
| **Cadence de Polling Adaptative** | ❌ | Adapter la fréquence selon l'activité réelle de la source (15 min pour les flux chauds, 2 h pour les flux lents) pour préserver les ressources. | **P1** |

---

### 2.2 Organisation du Contenu & Navigation

| Fonctionnalité | État actuel | Cible Inoreader & Amélioration Moteur | Priorité |
| :--- | :---: | :--- | :---: |
| **Barre Latérale Persistante (Sidebar)** | ❌ (chips en haut) | Remplacer les filtres horizontaux par une sidebar Inoreader : *Tous les articles*, *Non lus*, *Favoris*, *Dossiers*, *Tags*, *Sources*. | **P0** |
| **Dossiers de Flux (Folders)** | ❌ | Table `folders` + `source_folders`. Arborescence latérale avec compteurs d'articles non-lus par dossier. | **P0** |
| **Tags Libres & Colorés** | ❌ | Table `tags` + `article_tags`. Ajout de tags manuels ou automatiques pour classifier l'information. | **P0** |
| **Compteurs Non-Lus Dynamiques** | 🟡 (totaux fixes) | Calcul en direct du nombre d'articles non-lus par flux, par dossier et au global. | **P0** |
| **Vues Sauvegardées** | ❌ | Enregistrer une combinaison de filtres (mots-clés + sources + dates) sous un nom accessible dans la barre latérale. | **P1** |

---

### 2.3 Recherche Plein Texte Haute Vitesse

| Fonctionnalité | État actuel | Cible Inoreader & Amélioration Moteur | Priorité |
| :--- | :---: | :--- | :---: |
| **Recherche Plein Texte FTS5** | 🟡 (`LIKE %...%`) | Remplacement par **SQLite FTS5** (titre, résumé, contenu complet extrait) avec indexation BM25 instantanée. | **P0** |
| **Opérateurs Booléens Avancés** | ❌ | Support des syntaxes booléennes : `AND`, `OR`, `NOT`, `-exclusion`, et `"expressions exactes entre guillemets"`. | **P0** |
| **Recherche Sauvegardée / Monitoring** | 🟡 (keywords) | Créer des flux virtuels automatiques à partir d'une recherche booléenne. | **P1** |

---

### 2.4 Automatisation & Moteur de Règles

| Fonctionnalité | État actuel | Cible Inoreader & Amélioration Moteur | Priorité |
| :--- | :---: | :--- | :---: |
| **Moteur de Règles (Rules Engine)** | ❌ | Table `rules`. Déclenchement automatique à chaque nouvel article selon des conditions (titre, contenu, source, mot-clé). | **P0** |
| **Actions Automatisées** | ❌ | Actions en cascade : appliquer un tag, marquer lu/non lu, mettre en favori, déclencher un signal sonore ou un webhook. | **P0** |
| **Filtres d'Exclusion & Débruitage** | ❌ | Masquage ou suppression automatique des articles contenant des mots-clés indésirables (publicité, spam, sujets hors-périmètre). | **P0** |

---

### 2.5 Expérience de Lecture & Triage Massif

| Fonctionnalité | État actuel | Cible Inoreader & Amélioration Moteur | Priorité |
| :--- | :---: | :--- | :---: |
| **Vue 3 Colonnes (Split-View Desk)** | ❌ (modale plein écran) | Layout Inoreader : Colonne 1 (Dossiers) + Colonne 2 (Liste des flux) + Colonne 3 (Lecteur plein texte immédiat à droite). | **P0** |
| **Raccourcis Clavier Complets** | 🟡 | `j`/`k` (article suivant/précédent), `s` (favori), `m` (marquer lu/non-lu), `v` (ouvrir lien original), `/` (focus recherche). | **P0** |
| **Scroll Infini (Pagination par Curseur)** | 🟡 (`limit=48` fixe) | Remplacer la limite statique par un défilement infini sans rechargement complet de page. | **P0** |
| **Marquer lu au Défilement** | ❌ | Option activable : un article devient lu automatiquement lorsqu'il passe sous les yeux de l'analyste. | **P1** |
| **Extraction Plein Texte Améliorée** | 🟡 (trafilatura) | Rendu de l'article nettoyé directement dans le panneau de lecture avec bascule instantanée vers la page web d'origine. | **P0** |

---

## 3. Schéma Technique Cible (SQLite & FastAPI)

Un schéma relationnel épuré, sans tables utilisateurs, optimisé pour la rapidité :

```sql
-- 1. Dossiers de flux
CREATE TABLE IF NOT EXISTS folders (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL UNIQUE,
    icon TEXT DEFAULT 'folder',
    position INTEGER DEFAULT 0,
    created_at TEXT DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS source_folders (
    source_id INTEGER NOT NULL REFERENCES sources(id) ON DELETE CASCADE,
    folder_id INTEGER NOT NULL REFERENCES folders(id) ON DELETE CASCADE,
    PRIMARY KEY (source_id, folder_id)
);

-- 2. Tags d'organisation
CREATE TABLE IF NOT EXISTS tags (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL UNIQUE,
    color TEXT DEFAULT '#3b82f6',
    created_at TEXT DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS article_tags (
    article_id INTEGER NOT NULL REFERENCES articles(id) ON DELETE CASCADE,
    tag_id INTEGER NOT NULL REFERENCES tags(id) ON DELETE CASCADE,
    created_at TEXT DEFAULT (datetime('now')),
    PRIMARY KEY (article_id, tag_id)
);

-- 3. Moteur de règles automatiques
CREATE TABLE IF NOT EXISTS rules (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    is_active INTEGER DEFAULT 1,
    conditions_json TEXT NOT NULL,  -- {"all":[{"field":"title","op":"contains","val":"terme"}]}
    actions_json TEXT NOT NULL,     -- [{"action":"tag","tag_id":1},{"action":"bookmark"}]
    hit_count INTEGER DEFAULT 0,
    created_at TEXT DEFAULT (datetime('now'))
);

-- 4. Vues de recherche sauvegardées
CREATE TABLE IF NOT EXISTS saved_views (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    icon TEXT DEFAULT 'search',
    query_json TEXT NOT NULL,       -- {"q":"...","folder_id":1,"period":"24h"}
    created_at TEXT DEFAULT (datetime('now'))
);

-- 5. Indexation Plein Texte SQLite FTS5
CREATE VIRTUAL TABLE IF NOT EXISTS articles_fts USING fts5(
    title,
    summary,
    content_clean,
    content='articles',
    content_rowid='id'
);

-- Triggers de synchronisation FTS5 automatique
CREATE TRIGGER IF NOT EXISTS articles_ai AFTER INSERT ON articles BEGIN
    INSERT INTO articles_fts(rowid, title, summary, content_clean)
    VALUES (new.id, new.title, coalesce(new.summary, ''), coalesce(new.content_clean, ''));
END;

CREATE TRIGGER IF NOT EXISTS articles_ad AFTER DELETE ON articles BEGIN
    INSERT INTO articles_fts(articles_fts, rowid, title, summary, content_clean)
    VALUES ('delete', old.id, old.title, coalesce(old.summary, ''), coalesce(old.content_clean, ''));
END;

CREATE TRIGGER IF NOT EXISTS articles_au AFTER UPDATE ON articles BEGIN
    INSERT INTO articles_fts(articles_fts, rowid, title, summary, content_clean)
    VALUES ('delete', old.id, old.title, coalesce(old.summary, ''), coalesce(old.content_clean, ''));
    INSERT INTO articles_fts(rowid, title, summary, content_clean)
    VALUES (new.id, new.title, coalesce(new.summary, ''), coalesce(new.content_clean, ''));
END;
```

---

## 4. Feuille de Route d'Implémentation par Étapes

```
┌────────────────────────────────────────────────────────────────────────────────────────┐
│ PLAN D'ÉVOLUTION TECHNIQUE & FONCTIONNEL DU MOTEUR                                      │
├────────────────────────────┬────────────────────────────┬──────────────────────────────┤
│          ÉTAPE 1           │          ÉTAPE 2           │           ÉTAPE 3            │
│   Organisation, FTS5 &     │    Moteur de Règles &      │    Polling Adaptatif &       │
│     Vue 3 Colonnes         │   Filtres de Débruitage    │    Dédoublonnage Avancé      │
├────────────────────────────┼────────────────────────────┼──────────────────────────────┤
│ • Sidebar latérale         │ • Table `rules`            │ • Analyse de similarité      │
│ • Dossiers & Tags          │ • Déclencheur automatique  │ • Polling selon fréquence    │
│ • SQLite FTS5 booléen      │ • Exclusion de mots-clés   │ • Export de flux personnalisés│
│ • Vue 3 colonnes desk      │ • Alertes & signaux        │ • Vues sauvegardées avancées │
│ • Raccourcis clavier       │ • Gestion fine des flux    │ • Sauvegarde & optimisation  │
└────────────────────────────┴────────────────────────────┴──────────────────────────────┘
```

### Étape 1 : Socle Moteur & Ergonomie de Triage (Immédiat)
1. **Implémentation FTS5 :** Migration des recherches textuelles vers l'index FTS5 avec support des opérateurs booléens (`AND`, `OR`, `NOT`, expressions exactes).
2. **Dossiers et Tags en base et API :** Endpoints CRUD pour les dossiers, association des flux dans les dossiers, tags sur les articles.
3. **Refonte de l'interface (Vue 3 Colonnes) :**
   - Remplacement de la rangée de filtres par une vraie barre latérale repliable (Tous, Non lus, Favoris, Dossiers, Tags).
   - Affichage en 3 colonnes : navigation à gauche, flux de cartes/lignes au centre, lecteur direct à droite.
   - Intégration des raccourcis clavier Inoreader (`j`, `k`, `s`, `m`, `v`, `/`).

### Étape 2 : Moteur de Règles & Automatisation
1. **Création du moteur de règles :** Évaluation des critères lors de chaque insertion d'article (`collector.py`).
2. **Filtres de débruitage :** Possibilité de masquer ou supprimer automatiquement des articles selon des termes indésirables définis.
3. **Actions automatiques :** Attribution automatique de tags, passage en favori ou alertes visuelles/sonores.

### Étape 3 : Optimisation du Moteur de Collecte
1. **Dédoublonnage par similarité :** Regroupement des articles similaires provenant de sources différentes (mêmes faits avec des titres légèrement modifiés).
2. **Polling adaptatif :** Ajustement des fréquences de rafraîchissement des flux selon leur dynamisme.
3. **Gestion avancée des sources :** Renommage, déplacement dans les dossiers, réactivation des flux d'un simple clic.

---

## 5. Décision & Lancement

Le moteur reste **100% universel et modulaire** :
- Zéro couche d'authentification superflue.
- Aucune source prédéfinie imposée : l'utilisateur ajoute et gère ses sources à sa convenance.
- Focus prioritaire sur la **vitesse**, la **puissance de recherche FTS5**, les **dossiers/tags**, les **règles automatiques** et l'**interface 3 colonnes**.
