# DOC 04 — DOCUMENTATION DES API & CONTRATS D'ÉCHANGE
**Projet :** Plateforme de Veille Géopolitique et Stratégique — *Desk Intelligence OSINT*  
**Auteur :** Architecte d'Intégration & API Designer  
**Date :** Octobre 2026  
**Format :** Spécification REST / OpenAPI 3.1  
**Version :** 1.0.0  

---

## 1. Principes d'Architecture d'API

- **Base URL :** `http://<IP-TAILSCALE>:8080/api`
- **Format d'échange :** JSON UTF-8 (`Content-Type: application/json`)
- **Documentation interactive Swagger UI :** Accessible nativement sur `http://<IP-TAILSCALE>:8080/docs`
- **Gestion des erreurs :** Codes HTTP standards avec payload d'erreur normalisé :
  ```json
  {
    "detail": "Message explicatif de l'erreur",
    "error_code": "ERR_RESOURCE_NOT_FOUND"
  }
  ```

---

## 2. Référentiel des Endpoints

### 2.1 Gestion des Mots-clés (`/api/keywords`)

#### `GET /api/keywords`
Retourne la liste de tous les mots-clés configurés, avec décomptes temporels détaillés (24h, 48h, 7j, 30j, archive totale) pour alimenter les badges dynamiques de l'interface.
- **Réponse 200 OK :**
  ```json
  [
    {
      "id": 1,
      "term": "Djibouti",
      "category": "Corne de l'Afrique",
      "color": "#3b82f6",
      "language": "fr",
      "is_active": true,
      "articles_count": 833,
      "articles_24h": 9,
      "articles_48h": 18,
      "articles_7d": 87,
      "articles_30d": 240,
      "last_article_at": "2026-10-02T22:05:00Z",
      "last_synced_at": "2026-10-02T22:15:00Z"
    },
    {
      "id": 6,
      "term": "Houthis / Mer Rouge",
      "category": "Sécurité Maritime",
      "color": "#ef4444",
      "language": "fr",
      "is_active": true,
      "articles_count": 403,
      "articles_24h": 19,
      "articles_48h": 24,
      "articles_7d": 54,
      "articles_30d": 233,
      "last_article_at": "2026-10-02T21:40:00Z",
      "last_synced_at": "2026-10-02T22:15:00Z"
    }
  ]
  ```

#### `GET /api/keywords/preview`
*(Rétroconception d'Inoreader Live Feed Preview)*  
Interroge en direct le flux d'actualités Google News sans écriture en base, retourne un échantillon de 25 dépêches et le volume total disponible pour valider la pertinence d'une requête avant ajout.
- **Paramètres de requête (Query Params) :**
  - `term` (string, requis) : Requête ou mot-clé à tester (min. 2 caractères)
  - `language` (string, optionnel) : `all` | `US:en` | `FR:fr` | `ET:en` | `KE:en` | `SA:ar` (Défaut : `all`)
  - `limit` (integer, optionnel, 1-50) : Nombre d'articles dans l'échantillon (Défaut : `25`)
- **Réponse 200 OK :**
  ```json
  {
    "term": "Djibouti port",
    "language": "all",
    "count": 25,
    "total_available": 284,
    "items": [
      {
        "title": "Red Sea Shipping: Doraleh Container Terminal Sets New Record",
        "source_name": "Maritime Executive",
        "published_at": "2026-10-02T19:30:00Z",
        "url": "https://news.google.com/..."
      }
    ]
  }
  ```

#### `POST /api/keywords`
Ajoute un nouveau mot-clé dans la cellule de veille et déclenche immédiatement une collecte asynchrone multi-sources.
- **Corps de la requête (Request Body) :**
  ```json
  {
    "term": "Yémen",
    "category": "Géopolitique",
    "color": "#10b981",
    "language": "all"
  }
  ```
- **Réponse 201 Created :**
  ```json
  {
    "id": 7,
    "term": "Yémen",
    "category": "Géopolitique",
    "color": "#10b981",
    "language": "all",
    "is_active": true,
    "message": "Mot-clé 'Yémen' ajouté avec succès. Ingestion des actualités initiée en arrière-plan."
  }
  ```

#### `POST /api/keywords/{id}/sync`
Déclenche immédiatement la synchronisation multi-sources ciblée d'un mot-clé spécifique sans attendre la tournée globale (bouton 🔄 dans la table).
- **Réponse 200 OK :**
  ```json
  {
    "message": "Collecte multi-sources lancée pour 'Djibouti'.",
    "status": "processing"
  }
  ```

#### `PATCH /api/keywords/{id}/toggle`
Active ou désactive temporairement la collecte sur un mot-clé.
- **Réponse 200 OK :**
  ```json
  {
    "id": 7,
    "is_active": false
  }
  ```

#### `DELETE /api/keywords/{id}`
Supprime un mot-clé de la cellule de veille.
- **Réponse 200 OK :**
  ```json
  {
    "message": "Mot-clé 'Yémen' supprimé avec succès."
  }
  ```

---

### 2.2 Consultation & Filtrage Temporel des Articles (`/api/articles`)

#### `GET /api/articles`
Endpoint principal du Desk de Veille. Permet la combinaison de tous les filtres en une seule requête avec pagination et recherche textuelle.
- **Paramètres de requête (Query Params) :**
  - `period` (string, optionnel) : `24h` | `48h` | `7d` | `30d` | `custom` | `all` (Défaut : `24h`). Le filtrage s'exécute sur le champ horodaté ISO-8601 UTC `published_at`.
  - `start_date` (string, optionnel) : Format ISO `YYYY-MM-DD` (requis si `period=custom`)
  - `end_date` (string, optionnel) : Format ISO `YYYY-MM-DD` (requis si `period=custom`)
  - `keyword_id` (integer, optionnel) : Filtrer par un mot-clé précis. *Note d'ingénierie :* La requête recherche à la fois les associations directes (`keyword_id = :id`) et les correspondances lexicales de titre (`a.title LIKE '%term%'`), garantissant qu'aucune dépêche pertinente multi-sources n'est omise.
  - `search` (string, optionnel) : Recherche textuelle plein-texte dans le titre et le résumé (`LIKE %search%`).
  - `bookmarked_only` (boolean, optionnel) : Ne retourner que les articles retenus pour la revue de presse.
  - `page` (integer, défaut `1`) : Numéro de page.
  - `limit` (integer, défaut `24`) : Nombre d'articles par page (grille 3 colonnes).
- **Réponse 200 OK :**
  ```json
  {
    "total": 134,
    "page": 1,
    "limit": 24,
    "pages_count": 6,
    "filters_applied": {
      "period": "48h",
      "keyword": "Djibouti",
      "search": "port"
    },
    "items": [
      {
        "id": 1054,
        "title": "Djibouti accélère le développement de son corridor logistique régional",
        "url": "https://www.rfi.fr/fr/afrique/...",
        "source_name": "RFI",
        "source_favicon": "https://www.rfi.fr/favicon.ico",
        "published_at": "2026-10-02T16:45:00Z",
        "published_relative": "Il y a 3 heures",
        "summary": "Les autorités djiboutiennes ont inauguré de nouvelles infrastructures portuaires...",
        "image_url": "https://s.rfi.fr/media/display/.../port.jpg",
        "reading_time_min": 3,
        "keyword_term": "Djibouti",
        "keyword_color": "#2563eb",
        "is_read": false,
        "is_bookmarked": true
      }
    ]
  }
  ```

#### `GET /api/articles/{id}`
Retourne les détails complets d'un article, y compris le corps du texte nettoyé pour le lecteur immersif (bouclier anti-consentement RGPD actif).
- **Réponse 200 OK :**
  ```json
  {
    "id": 1054,
    "title": "Djibouti accélère le développement de son corridor logistique régional",
    "content_clean": "Les autorités djiboutiennes ont inauguré ce vendredi de nouvelles infrastructures destinées à fluidifier les échanges commerciaux...",
    "url": "https://www.rfi.fr/fr/afrique/...",
    "source_name": "RFI",
    "published_at": "2026-10-02T16:45:00Z",
    "image_url": "https://s.rfi.fr/media/display/.../port.jpg",
    "is_bookmarked": true
  }
  ```

#### `POST /api/articles/{id}/bookmark`
Marque ou démarque un article pour la **Revue de Presse**.
- **Réponse 200 OK :**
  ```json
  {
    "id": 1054,
    "is_bookmarked": true,
    "message": "Article ajouté à la sélection de la revue de presse."
  }
  ```

#### `POST /api/articles/mark-all-read`
Marque tous les articles affichés (ou tous les articles de la base) comme lus. Déclenché via le raccourci clavier `Shift + A`.
- **Query Params :** `keyword_id` (integer, optionnel)
- **Réponse 200 OK :**
  ```json
  {
    "message": "Tous les articles ont été marqués comme lus."
  }
  ```

---

### 2.3 Opérations Système, Statistiques & Maintenance

#### `POST /api/sync`
Déclenche une synchronisation globale asynchrone de tous les mots-clés actifs sur les 6 bouquets de sources.
- **Réponse 202 Accepted :**
  ```json
  {
    "message": "Synchronisation globale lancée en arrière-plan.",
    "status": "processing"
  }
  ```

#### `GET /api/stats`
Fournit un résumé synthétique de l'activité du desk, ventilé par fenêtre temporelle pour alimenter l'en-tête et les badges dynamiques.
- **Réponse 200 OK :**
  ```json
  {
    "articles_24h": 52,
    "articles_48h": 118,
    "articles_7d": 640,
    "articles_30d": 1820,
    "articles_total": 2848,
    "keywords_active": 6,
    "bookmarked_count": 14,
    "last_sync": "2026-10-02T22:15:00Z"
  }
  ```

#### `POST /api/backup`
Génère un snapshot SQLite instantané via l'API de sauvegarde atomique SQLite dans `/root/veille/data/backups/`.
- **Réponse 200 OK :**
  ```json
  {
    "message": "Sauvegarde SQLite réussie.",
    "backup_file": "veille_backup_20261002_220000.db"
  }
  ```

#### `POST /api/purge`
Déclenche la purge des dépêches non sauvegardées antérieures à 48 heures (ou paramétré via `hours`). Les articles marqués `is_bookmarked = 1` sont strictement préservés.
- **Query Params :** `hours` (integer, défaut `48`)
- **Réponse 200 OK :**
  ```json
  {
    "message": "Purge effectuée : 412 article(s) supprimé(s).",
    "deleted_count": 412
  }
  ```

#### `POST /api/maintenance/sanitize-consent`
Exécute le scan d'assainissement de la base de données. Déroule les URLs masquées par Google (`consent.google.com/m?continue=...`), purge les résidus textuels du bandeau de consentement RGPD Google, et restaure le résumé d'origine.
- **Réponse 200 OK :**
  ```json
  {
    "message": "2832 article(s) assaini(s) avec succès. Bandeau Google Consent éliminé.",
    "cleaned_count": 2832
  }
  ```

#### `POST /api/maintenance/clean-garbage`
Supprime les snippets et faux articles corrompus (segments vidéos TF1+, tirets vides `- -`, titres de moins de 10 caractères).
- **Réponse 200 OK :**
  ```json
  {
    "message": "42 faux article(s) ou déchet(s) supprimé(s).",
    "deleted": 42
  }
  ```
