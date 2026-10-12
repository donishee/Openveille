# DOC 03 — POLITIQUE DE SÉCURITÉ DES SI (PSSI) & DOSSIER DE SÉCURITÉ
**Projet :** Plateforme de Veille Géopolitique et Stratégique — *Desk Intelligence OSINT*  
**Auteur :** Responsable Sécurité des SI (RSSI) / Architecte Cyber  
**Date :** Octobre 2026  
**Classification :** Diffusion Restreinte (Usage Interne Cellule de Veille)  
**Version :** 1.0.0  

---

## 1. Principes Fondamentaux de Sécurité (L'Approche Défense en Profondeur)

La plateforme manipule des informations géopolitiques sensibles et opère sur un serveur privé. La sécurité repose sur trois piliers :
1. **Cloisonnement Réseau Absolu (Zéro Exposition Publique) :** Aucun port (ni 80, ni 443, ni 8000) n'est exposé sur l'Internet public. L'accès s'effectue exclusivement au travers du tunnel chiffré Tailscale (WireGuard point-à-point).
2. **Neutralisation des Contenus Tiers (Anti-XSS & Sanitization) :** Le contenu des articles scrapés sur le Web public est systématiquement désinfecté avant tout affichage dans le navigateur de l'analyste.
3. **Protection contre le Rebond Réseau (Anti-SSRF) :** Le moteur d'ingestion ne peut pas être détourné pour scanner le réseau interne du serveur ou interroger des métadonnées locales.

---

## 2. Modèle de Menaces & Mesures de Remédiation (Matrice STRIDE)

| Menace (STRIDE) | Scénario d'Attaque Potentiel | Mesure d'Atténuation Mise en Œuvre | Niveau de Risque Résiduel |
| :--- | :--- | :--- | :--- |
| **Spoofing (Usurpation)** | Un tiers tente d'accéder au tableau de bord de veille depuis Internet. | **Tailscale Network Isolation :** Le service écoute uniquement sur l'adresse IP privée Tailscale (`100.x.y.z`) ou `127.0.0.1`. Tout paquet provenant de l'Internet public est rejeté au niveau kernel/pare-feu. | **NÉGLIGEABLE** |
| **Tampering (Altération)** | Injection de code HTML/JavaScript malveillant via un flux RSS ou un article frelaté (XSS Stored). | **Sanitization Stricte :** Utilisation systématique de filtres HTML (balises `<script>`, `<iframe>`, `onload` bannies). Le texte extrait est nettoyé par `trafilatura` avant stockage et affichage. | **TRÈS FAIBLE** |
| **Content Poisoning (Pollution)** | Substitution du contenu d'actualité par des pages de consentement RGPD (ex: Google Consent) ou des captchas Cloudflare dégradant l'intégrité de la veille. | **Bouclier Anti-Pollution & Rejet Sémantique :** Filtre `is_garbage_content` bloquant les bannières de cookies, démasquage des URLs sources réelles via paramètre `continue=`, et cookies d'autorisation `SOCS` pré-injectés. | **TRÈS FAIBLE** |
| **Repudiation (Reniement)** | Modification ou suppression de mots-clés sans traçabilité. | Journalisation horodatée de toutes les opérations de gestion (création/suppression de mots-clés) dans les logs applicatifs Docker. | **FAIBLE** |
| **Information Disclosure** | Fuite de la liste des mots-clés surveillés (dévoilant les intérêts stratégiques de la cellule). | La base de données `veille.db` réside sur un volume local chiffré par l'OS hôte, accessible uniquement par l'utilisateur `root` et le conteneur. Pas de télémétrie externe. | **TRÈS FAIBLE** |
| **Denial of Service (DoS)** | Blocage de l'application par un flux RSS volumineux ou une boucle infinie de redirection. | **Timeouts stricts** sur les requêtes HTTP (10 secondes max), limitation de la taille maximale des payloads (max 5 Mo), et pool asynchrone non bloquant. | **FAIBLE** |
| **Elevation of Privilege** | Évasion de conteneur en cas de faille d'une dépendance Python. | Exécution du conteneur en mode non-privilégié, montage en lecture seule des répertoires de code, seul le volume de données SQLite est inscriptible. | **TRÈS FAIBLE** |

---

## 3. Règles d'Ingestion Sécurisée (Anti-SSRF & Web Scraping Éthique)

### 3.1 Protection Anti-SSRF (Server-Side Request Forgery)
Lorsqu'un flux ou une page externe est ingéré :
1. **Validation des URL :** Seuls les schémas `https://` et `http://` sont autorisés. Tout schéma `file://`, `gopher://`, `ftp://` est formellement bloqué.
2. **Interdiction des IP Privées (Loopback & RFC 1918) :** L'ingesteur refuse catégoriquement d'effectuer des requêtes vers `127.0.0.1`, `localhost`, `10.0.0.0/8`, `172.16.0.0/12`, `192.168.0.0/16`, et les IP de métadonnées cloud (`169.254.169.254`).

### 3.2 Règles de Bon Voisinage & Résilience du Scraping
- **User-Agent Identifié :** Requêtes émises avec un User-Agent standard et transparent évitant les blocages automatiques de Cloudflare/Akamai.
- **Temporisation :** Délai de courtoisie entre les requêtes vers le même domaine.
- **Cache des Flux :** Respect des en-têtes HTTP `ETag` et `If-Modified-Since` pour ne pas solliciter inutilement la bande passante des serveurs de presse.

### 3.3 Bouclier d'Intégrité de Contenu & Neutralisation des Bandeaux Tiers
- **Bypass Automatique des Murs de Cookies :** Pré-injection de cookies de consentement conformes (`SOCS`, `CONSENT`) dans les requêtes sortantes vers les agrégateurs afin d'empêcher les redirections vers les portails de collecte de traceurs.
- **Déroulement Sécurisé des Liens :** Extraction cryptographique ou par analyse de paramètre de l'URL cible réelle dissimulée derrière les proxys d'agrégation.
- **Garde-fou Sémantique :** Analyse en rejet immédiat de tout contenu comportant des patterns textuels de captchas ou de bandeau de traceurs (« Avant d'accéder à Google », « Just a moment... »). Restauration automatique du résumé journalistique pur en cas de tentative d'écrasement.

---

## 4. Politique de Sauvegarde & Résilience des Données

- **Fichier Unique de Données :** L'ensemble des données (mots-clés, articles, historiques, sélections pour la revue de presse) réside dans `/root/veille/data/veille.db`.
- **Mode SQLite WAL :** Assure une tolérance aux pannes d'alimentation électrique et évite toute corruption de données lors des écritures concurrentes.
- **Procédure de Sauvegarde à Froid / à Chaud :**
  ```bash
  # Sauvegarde instantanée sans arrêt de service grâce à SQLite Backup API
  sqlite3 /root/veille/data/veille.db ".backup '/root/veille/backups/veille_$(date +%Y%m%d_%H%M%S).db'"
  ```
- **Rétention :** Rotation automatique des sauvegardes sur 30 jours glissants.

---

## 5. Checklist de Validation Cyber avant Mise en Production

- [x] L'application n'écoute sur aucune IP publique `0.0.0.0:80` sans tunnel Tailscale.
- [x] Aucun secret ou mot de passe n'est codé en dur dans le code source (utilisation de variables d'environnement).
- [x] Les en-têtes de sécurité HTTP (`X-Content-Type-Options: nosniff`, `X-Frame-Options: SAMEORIGIN`, `Content-Security-Policy`) sont configurés sur le serveur web.
- [x] Les requêtes SQL utilisent exclusivement le binding de paramètres préparés (immunité totale contre les injections SQL).
