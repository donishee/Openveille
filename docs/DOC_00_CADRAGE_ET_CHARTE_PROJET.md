# DOC 00 — NOTE DE CADRAGE & CHARTE PROJET
**Projet :** Plateforme de Veille Géopolitique et Stratégique — *Desk Intelligence OSINT*  
**Auteur :** Architecte Solutions & Systèmes d'Information  
**Date :** Octobre 2026  
**Statut :** Validé pour Cadrage Initial  
**Version :** 1.0.0  

---

## 1. Contexte & Enjeux Stratégiques (Le « Pourquoi »)

### 1.1 Contexte Opérationnel
Le responsable de la cellule de veille pilote la surveillance informationnelle et géopolitique sur des zones critiques et instables :
- **Zones prioritaires :** Djibouti, Somalie, Éthiopie, Corne de l'Afrique, Somaliland, Zone maritime Bab-el-Mandeb / Houthis / Mer Rouge.
- **Problématique constatée :** La veille est actuellement réalisée manuellement (consultation de multiples sites web, requêtes manuelles répétitives sur les moteurs de recherche, copier-coller de liens). Ce processus artisanal est :
  - **Chronophage :** Consommation disproportionnée de temps au détriment de l'analyse et de la synthèse décisionnelle.
  - **Peu fiable & lacunaire :** Risque permanent de rater des alertes critiques ou des signaux faibles pendant les créneaux sans surveillance manuelle.
  - **Non pérenne :** Absence de base de données unifiée permettant l'historisation, l'analyse rétrospective et la capitalisation de l'information.

### 1.2 Objectif Global du Projet
Concevoir, déployer et exploiter une **plateforme souveraine et automatisée de collecte, d'enrichissement et d'affichage de veille stratégique**, offrant une expérience utilisateur digne des standards de l'art (Inoreader / Feedly), à coût d'infrastructure nul (100% Open Source), accessible de façon sécurisée via un tunnel privé Tailscale.

---

## 2. Périmètre du Projet : Phase 1 vs Phase 2

Afin de respecter le principe fondamental d'ingénierie logicielle *« Commencer simple, éprouver, puis enrichir »*, le projet est scindé en deux phases distinctes et étanches.

```
┌────────────────────────────────────────────────────────────────────────┐
│                        PHASE 1 (Périmètre Immédiat)                     │
│  - Collecte automatisée multi-mots-clés (Google News RSS & flux clés)  │
│  - Ajout/retrait dynamique de mots-clés via Interface Graphique (UI)   │
│  - Dédoublonnage, scraping de métadonnées & images haute résolution    │
│  - Interface Magazine moderne (Cards visuelles, filtres temporels)     │
│  - Lecteur immersif intégré & système d'épinglage (Bookmarks)          │
│  - Zéro coût, déploiement conteneurisé sur serveur sécurisé Tailscale   │
└────────────────────────────────────┬───────────────────────────────────┘
                                     │
                                     ▼ Préparation des modèles de données
┌────────────────────────────────────────────────────────────────────────┐
│                        PHASE 2 (Évolution Future)                      │
│  - Synthèse automatique des actualités par IA (LLM local ou API)       │
│  - Détection automatique de tendances / clustering d'événements        │
│  - Génération quotidienne d'un Bulletin / Revue de presse PDF & Mail   │
│  - Diffusion automatisée aux collaborateurs et subordonnés             │
└────────────────────────────────────────────────────────────────────────┘
```

### 2.1 Périmètre Inclus en Phase 1 (Engagement Actuel)
1. **Moteur d'ingestion automatique multi-sources :**
   - Surveillance continue des mots-clés prioritaires sur 6 bouquets simultanés (Google News FR, EN, AR, Global, RSS directs, Inoreader Search) pour garantir une couverture exhaustive (jusqu'à 10× plus de dépêches).
   - Bouclier anti-pollution RGPD : neutralisation automatique des bandeaux de consentement Google et redirection transparente vers les sites de presse d'origine.
   - Extraction des métadonnées (titre, source, date de publication, lien pérenne, résumé, image d'illustration, temps de lecture).
   - Nettoyage du contenu et dédoublonnage strict SHA-256 pour éviter la saturation d'articles identiques.
2. **Gestionnaire dynamique de mots-clés :**
   - Interface intuitive permettant à un non-technicien d'ajouter un nouveau terme (ex: *« Yémen »*) en quelques clics.
   - Outil de prévisualisation en temps réel pour tester la volumétrie d'un mot-clé avant son enregistrement.
   - Prise en compte immédiate avec déclenchement d'un rattrapage d'actualité sans aucun redémarrage serveur.
3. **Interface utilisateur ergonomique & visuelle :**
   - Présentation « Magazine » moderne (cartes avec visuels percutants, typographie soignée, thème sobre et professionnel).
   - Vue Liste compacte alternative pour balayage rapide de l'information.
   - Lecteur intégré « Zen » permettant de consulter le corps de l'article sans distraction publicitaire.
4. **Moteur de filtrage temporel & synchronisation réactive :**
   - Boutons d'accès instantané : Dernières 24h, 48h, 7 jours, 30 jours, Tout l'historique.
   - Sélecteur de période personnalisée (date à date, ex : du 1er au 15 octobre).
   - Badges de comptage dynamiques synchronisés en temps réel avec la période active.
   - Auto-synchronisation intelligente au rechargement (F5) et lors du retour sur l'onglet de veille (`focus`).
   - Combinaison en temps réel : [Mot-clé] + [Période] + [Recherche textuelle libre].
5. **Pré-sélection pour la Phase 2 :**
   - Bouton de mise en favori / tag « Retenu pour la Revue de Presse » (⭐) afin de marquer les faits saillants avec exclusion définitive des purges cycliques.

### 2.2 Périmètre Exclu de la Phase 1 (Réservé à la Phase 2)
- Génération rédactionnelle automatisée par Intelligence Artificielle (résumé exécutif, synthèse diplomatique/militaire).
- Envoi automatique de newsletters ou notifications par email / messagerie instantanée (Telegram/Signal).
- Analyse de sentiment avancée ou graphes de corrélation d'entités nommées.

---

## 3. Contraintes & Facteurs Critiques de Succès (FCS)

| Domaine | Contrainte / Exigence | Solution Retenue |
| :--- | :--- | :--- |
| **Profil Utilisateur** | Débutant technique, zéro ligne de commande requise au quotidien. | Interface graphique 100% autonome pour la configuration, les filtres et la consultation. |
| **Budget** | 0,00 € (Strictement gratuit, aucun abonnement SaaS, aucune clé API payante). | Stack 100% open-source, flux RSS de moteurs d'actualités publics, scraping libre. |
| **Environnement Serveur** | Serveur Linux existant sous SSH avec réseau maillé privé Tailscale. | Conteneurisation Docker standard, exposition exclusive sur l'adresse IP Tailscale (zéro port public ouvert sur Internet). |
| **Performance & Ressources** | Serveur 30 Go RAM / 156 Go disque libre. | Stack légère (Python FastAPI + SQLite WAL + UI Web moderne) consommant moins de 250 Mo de RAM, laissant toute la ressource disponible pour la future IA. |
| **Rapidité & Ergonomie** | L'utilisateur veut une expérience fluide, visuelle et valorisante type Inoreader. | UI Single-Page moderne, dark mode stratégique, cartes riches avec images, transition instantanée sans rechargement de page. |

---

## 4. Gouvernance & Calendrier Cible

- **Commanditaire & Responsable Métier :** Responsable Cellule de Veille Stratégique.
- **Maîtrise d'Œuvre & Architecture :** Architecte Solutions / IA Pair Programmer.
- **Livrables Préalables :** Suite documentaire complète (Doc 00 à Doc 06) + Plan d'implémentation.
- **Jalon de Déploiement :** Implémentation directe après validation documentaire et mise en service sur le serveur.
