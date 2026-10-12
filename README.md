# OpenVeille — Desk d'Intelligence & Veille Stratégique

> Plateforme automatisée et souveraine de veille géopolitique sur la Corne de l'Afrique et la Mer Rouge.

## 🚀 Accès à l'Interface Web (Réseau Tailscale & Local)
Ouvrez directement dans votre navigateur (PC, smartphone ou tablette connecté à votre Tailscale) :
👉 **`http://100.123.96.105:8080`** *(ou `http://127.0.0.1:8080` en local)*

---

## 🧭 Fonctionnalités Clés

- **Collecte Multi-Sources Massive & Résiliente :**
  - Ingestion simultanée sur **6 bouquets complémentaires** par mot-clé (Google News FR, EN, AR, Global, Flux RSS directs, Inoreader Search).
  - Récolte démultipliée (jusqu'à 10× plus de dépêches capturées) sans aucun abonnement payant ni clé API externe.
- **Bouclier Anti-Pollution RGPD Google Consent :**
  - Détection automatique et blocage des pages d'interception de cookies Google (`consent.google.com`).
  - Déroulement automatique des URLs d'origine vers l'éditeur de presse et conservation des résumés journalistiques propres.
- **Synchronisation Automatique & Réactive :**
  - **Auto-Sync au rechargement (F5) :** Déclenchement automatique d'un cycle de collecte en arrière-plan avec rafraîchissement transparent différé (3.5s et 8s).
  - **Auto-Sync au retour d'onglet (`focus`) :** Détection de reprise d'activité via `document.visibilitychange` (rechargement automatique si inactivité > 20s).
- **Badges Dynamiques Fidèles à la Période Active :**
  - Les compteurs des mots-clés dans la barre latérale s'adaptent instantanément à la période sélectionnée (`24h`, `48h`, `7 jours`, `30 jours`, `Tout`).
  - Fin des discordances de chiffres entre les badges et les cartes affichées.
- **Prévisualisation & Audit en Direct des Mots-Clés :**
  - Lors de l'ajout d'un mot-clé, test immédiat des flux sans perturber la base (`GET /api/keywords/preview`).
  - Synchronisation ciblée mot-clé par mot-clé via le bouton dédié dans la modale.
- **Filtres Temporels Combinables & Recherche Plein-Texte :**
  - 24h, 48h, 7 jours, 30 jours, Tout l'historique ou plage calendaire libre (du JJ/MM au JJ/MM).
  - Filtre croisé : [Mot-clé] ∩ [Période] ∩ [Recherche textuelle] ∩ [Favoris].
- **Lecteur Zen Immersif :** Lecture plein écran du corps de texte nettoyé (`trafilatura`), sans bannières publicitaires ni traceurs.
- **Revue de Presse & Synthèse (⭐) :** Épinglage des dépêches majeures avec préservation définitive lors des purges cycliques.
- **Moteur SQLite WAL Haute Performance :** Index B-Tree ultra-rapide (> 2 800 articles indexés, temps de requête < 5 ms, empreinte RAM < 140 Mo).

---

## 🛠️ Commandes d'Exploitation & Maintenance

```bash
# Démarrer le desk en arrière-plan
cd /root/veille && docker compose up -d

# Consulter les journaux d'ingestion en direct
docker compose logs -f --tail=100

# Forcer une sauvegarde SQLite à chaud
curl -X POST http://127.0.0.1:8080/api/backup

# Assainir la base de données (purge résidus cookies Google Consent)
curl -X POST http://127.0.0.1:8080/api/maintenance/sanitize-consent

# Éliminer les fragments vidéos tronqués ou faux articles
curl -X POST http://127.0.0.1:8080/api/maintenance/clean-garbage

# Arrêter le desk
docker compose down
```

---

## 📚 Documentation Complète d'Ingénierie & Gouvernance

L'intégralité des dossiers d'ingénierie est consultable dans le répertoire `docs/` :
- [Doc 00 — Cadrage & Charte Projet](docs/DOC_00_CADRAGE_ET_CHARTE_PROJET.md)
- [Doc 01 — Cahier des Charges Fonctionnel (CdCF)](docs/DOC_01_CAHIER_DES_CHARGES_FONCTIONNEL.md)
- [Doc 02 — Dossier d'Architecture Technique (DAT)](docs/DOC_02_DOSSIER_ARCHITECTURE_TECHNIQUE.md)
- [Doc 03 — PSSI & Dossier de Sécurité](docs/DOC_03_PSSI_ET_DOSSIER_SECURITE.md)
- [Doc 04 — Documentation des API & Contrats d'Échange](docs/DOC_04_DOCUMENTATION_API_ET_CONTRATS_ECHANGE.md)
- [Doc 05 — Plan d'Assurance Qualité & Recette (PAQ)](docs/DOC_05_PLAN_ASSURANCE_QUALITE_ET_RECETTE.md)
- [Doc 06 — Dossier d'Exploitation (DEX / Runbook)](docs/DOC_06_DOSSIER_EXPLOITATION_ET_DETTE.md)
- [Doc 07 — Benchmark & Rétroconception Inoreader](docs/DOC_07_BENCHMARK_ET_RETROCONCEPTION_INOREADER.md)
- [Doc 08 — Feuille de Route Collecte Massive (« Inoreader & Plus »)](docs/DOC_08_PLAN_ACTION_COLLECTE_AVANCEE_INOREADER_PLUS.md)

