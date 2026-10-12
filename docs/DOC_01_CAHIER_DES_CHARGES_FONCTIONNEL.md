# DOC 01 — CAHIER DES CHARGES FONCTIONNEL (CdCF)
**Projet :** Plateforme de Veille Géopolitique et Stratégique — *Desk Intelligence OSINT*  
**Auteur :** Architecte Solutions / Product Owner  
**Date :** Octobre 2026  
**Version :** 1.0.0  

---

## 1. Personas & Besoins Métier

### 1.1 Persona Principal : Le Responsable de Veille (« L'Analyste Principal »)
- **Profil :** Expert thématique et géopolitique, responsable de l'information stratégique. Non-technicien, ne souhaite pas manipuler de scripts ou de fichiers de configuration en console.
- **Objectif quotidien :** Prendre connaissance dès le matin des 30 à 100 dépêches pertinentes sur la Corne de l'Afrique et la Mer Rouge, repérer les événements critiques, marquer les articles majeurs et réajuster les thèmes de recherche selon l'actualité brûlante (ex : crise politique au Somaliland, incident maritime en Mer Rouge).
- **Frustration actuelle :** Passer 2h30 par jour à écumer Google, Twitter/X, et 15 sites de presse pour un résultat incomplet.

---

## 2. Epics et User Stories Détaillées

### EPIC 1 : Gestion Dynamique & Autonome des Mots-clés de Veille
- **US 1.1 — Liste initiale prête à l'emploi :**  
  *En tant qu'analyste*, je veux disposer dès le premier démarrage d'un jeu de mots-clés préconfigurés (*Djibouti, Somalie, Éthiopie, Corne de l'Afrique, Somaliland, Houthis / Mer Rouge*) afin d'avoir immédiatement de la matière exploitable.
- **US 1.2 — Ajout immédiat d'un mot-clé :**  
  *En tant qu'analyste*, je veux pouvoir cliquer sur un bouton « + Ajouter un mot-clé », saisir un terme (ex: « Yémen »), sélectionner une catégorie ou couleur optionnelle, et valider afin que la collecte commence instantanément sans aucune configuration technique supplémentaire.
- **US 1.3 — Activation / Désactivation temporaire :**  
  *En tant qu'analyste*, je veux pouvoir suspendre la collecte d'un mot-clé temporairement sans le supprimer, afin de calmer le flux sans perdre ma configuration.
- **US 1.4 — Suppression d'un mot-clé obsolète :**  
  *En tant qu'analyste*, je veux pouvoir supprimer un mot-clé qui n'est plus pertinent en 1 clic avec confirmation.

### EPIC 2 : Collecte, Ingestion & Enrichissement Automatique
- **US 2.1 — Collecte automatique continue :**  
  *En tant qu'analyste*, je veux que le système scrute périodiquement (toutes les 30 à 60 minutes, configurable) les flux d'actualités mondiaux pour chacun de mes mots-clés actifs.
- **US 2.2 — Dédoublonnage intelligent :**  
  *En tant qu'analyste*, je veux que deux dépêches identiques ou une même dépêche répercutée sur plusieurs flux ne polluent pas mon fil deux fois.
- **US 2.3 — Extraction visuelle & résumé :**  
  *En tant qu'analyste*, je veux voir pour chaque article l'image d'en-tête (illustration de presse), le titre complet, le nom du média source (ex: RFI, Reuters, Le Monde, BBC), la date exacte et relative, et un résumé de 2 à 3 lignes.
- **US 2.4 — Déclenchement manuel « Rafraîchir maintenant » :**  
  *En tant qu'analyste*, lors d'un événement de crise, je veux cliquer sur un bouton « Actualiser les flux » pour forcer une collecte immédiate.
- **US 2.5 — Dépaquetage & Protection Anti-Consentement RGPD Google :**  
  *En tant qu'analyste*, je veux que les liens Google News soient automatiquement résolus vers les éditeurs réels (Firstpost, BBC, etc.) et que le corps du texte soit strictement protégé contre toute pollution par les bannières de cookies ou murs de consentement (`consent.google.com`).
- **US 2.6 — Synchronisation Automatique au Rechargement & au Retour d'Onglet :**  
  *En tant qu'analyste*, lorsque je rafraîchis la page (F5) ou que je reviens sur l'onglet après consultation d'un autre document, je veux que la cellule de veille interroge et rafraîchisse automatiquement les dépêches récentes en arrière-plan sans interrompre ma navigation.

### EPIC 3 : Affichage Visuel Moderne & Expérience de Lecture
- **US 3.1 — Vue Magazine (Type Inoreader / Feedly) :**  
  *En tant qu'analyste*, je veux un affichage par cartes visuelles élégantes, aérées, avec mise en avant de l'image, de la source et des tags de mots-clés associés.
- **US 3.2 — Vue Liste compacte :**  
  *En tant qu'analyste*, je veux pouvoir basculer en un clic sur une vue tabulaire condensée lorsque j'ai un grand volume d'articles à parcourir très vite.
- **US 3.3 — Mode Lecture Immersive (« Zen Reader ») :**  
  *En tant qu'analyste*, en cliquant sur une carte d'article, je veux qu'une fenêtre modale s'ouvre avec le texte intégral débarrassé des bannières publicitaires et traceurs, avec la possibilité d'ouvrir l'article original sur le site source dans un nouvel onglet via un lien direct assaini.
- **US 3.4 — Marquer comme Lu / Tout marquer comme Lu :**  
  *En tant qu'analyste*, je veux distinguer visuellement les articles non lus des articles déjà consultés.

### EPIC 4 : Filtrage Temporel Avancé & Recherche Croisée
- **US 4.1 — Filtres temporels rapides :**  
  *En tant qu'analyste*, je veux filtrer en 1 clic mon flux selon :
  - **Dernières 24 heures** (actualité chaude du jour)
  - **48 heures** (suivi de crise récent)
  - **7 derniers jours** (synthèse hebdomadaire)
  - **30 derniers jours** (tendance mensuelle)
  - **Tout l'historique** (recherche documentaire)
- **US 4.2 — Sélecteur de période personnalisée (Date Picker) :**  
  *En tant qu'analyste*, je veux pouvoir sélectionner une période précise (ex : *« Du 01/10/2026 au 15/10/2026 »*) pour reconstituer la chronologie d'une crise passée.
- **US 4.3 — Combinaison multi-critères :**  
  *En tant qu'analyste*, je veux pouvoir combiner simultanément :
  - Un ou plusieurs mots-clés (ex: *Yémen* ET/OU *Houthis*)
  - Une période temporelle (ex: *7 derniers jours*)
  - Une recherche textuelle libre dans le titre ou le contenu (ex: *drone*)
  Le filtrage doit être instantané sans latence perceptible.
- **US 4.4 — Compteurs & Badges Dynamiques Synchronisés :**  
  *En tant qu'analyste*, je veux que le nombre affiché sur chaque badge de mot-clé et sur le bouton global corresponde exactement au volume d'articles disponible pour la période temporelle sélectionnée (ex: affiche le décompte 24h lorsque le filtre 24h est actif, et non le volume cumulé d'archive), avec infobulle explicative au survol.
- **US 4.5 — Synchronisation Ciblée par Sujet (Bouton 🔄) :**  
  *En tant qu'analyste*, dans le panneau de gestion des mots-clés, je veux pouvoir déclencher la synchronisation multi-sources d'un mot-clé spécifique sans attendre le cycle global.

### EPIC 5 : Préparation à la Phase 2 (Sélection pour Revue de Presse)
- **US 5.1 — Épinglage / Sélection stratégique :**  
  *En tant qu'analyste*, je veux pouvoir cocher une étoile ou un marqueur « Retenu pour la Revue de Presse » sur un article pertinent.
- **US 5.2 — Onglet / Vue dédiée « Sélection Revue » :**  
  *En tant qu'analyste*, je veux pouvoir afficher uniquement les articles que j'ai retenus pour la journée, facilitant ainsi la future phase de synthèse assistée par IA.

---

## 3. Matrice de Traçabilité des Exigences

| Code Exigence | Description | Priorité (MoSCoW) | Critère d'Acceptation |
| :--- | :--- | :--- | :--- |
| **EXG-F-01** | Collecte sur mots-clés multi-sources | **Must Have** | Collecte multilingue (FR, EN, AR, Régional) sur les sujets cibles. |
| **EXG-F-02** | Ajout de mot-clé par formulaire UI | **Must Have** | Saisie d'un terme -> article(s) visible(s) sans redémarrer le serveur. |
| **EXG-F-03** | Interface vue magazine avec images | **Must Have** | Grille responsive, images de couverture réelles, titre, source, date. |
| **EXG-F-04** | Filtre 24h / 48h / 7j / 30j / Plage libre | **Must Have** | Prise en compte de la date de publication pour l'affichage filtré. |
| **EXG-F-05** | Combinaison Filtre Temporel + Mot-clé | **Must Have** | L'intersection logique [Période] ∩ [Mot-clé] est respectée à 100%. |
| **EXG-F-06** | Lecteur d'article intégré épuré | **Must Have** | Modal lisible, texte extrait sans pub, lien direct assaini vers la source. |
| **EXG-F-07** | Marqueur « Retenu pour la Revue » | **Should Have** | Bouton bookmark mémorisant l'état en base de données. |
| **EXG-F-08** | Recherche plein texte instantanée | **Should Have** | Recherche dans les titres et résumés en moins de 100ms. |
| **EXG-F-09** | Exportation des données (JSON/CSV) | **Could Have** | Export de la sélection pour archivage ou transmission. |
| **EXG-F-10** | Génération de synthèse par IA | **Won't Have (Phase 1)** | Reporté formellement à la Phase 2. |
| **EXG-F-11** | Protection Anti-Consentement RGPD | **Must Have** | Zéro pollution de cookies Google dans le texte des dépêches et URLs. |
| **EXG-F-12** | Compteurs de période dynamiques | **Must Have** | Cohérence stricte entre les chiffres des badges et les listes filtrées. |
| **EXG-F-13** | Auto-actualisation au Focus / Onglet | **Should Have** | Rafraîchissement silencieux en tâche de fond dès le retour sur l'onglet. |

---

## 4. Parcours Utilisateur Cible (UX Flow)

```
1. Connexion via navigateur web sur l'adresse Tailscale (ex: http://100.x.y.z:8080)
   ├── Accueil direct sur le « Desk de Veille » (Vue Magazine Dark Mode)
   ├── Visualisation immédiate des articles des dernières 24h
   │
2. Consultation & Analyse :
   ├── Filtrage par mot-clé (clic sur le chip « Houthis / Mer Rouge »)
   ├── Changement de période temporelle (clic sur « 7 derniers jours »)
   ├── Clic sur une carte -> Ouverture du lecteur immersif sans pub
   └── Clic sur « ⭐ Retenir pour le bulletin » pour les articles capitaux
   │
3. Gestion des Mots-clés :
   ├── Clic sur « Gérer les Mots-clés » dans le menu latéral
   ├── Saisie d'un nouveau mot-clé (« Yémen ») -> Clic sur « Ajouter »
   └── Notification : « Mot-clé ajouté. Synchronisation lancée... » -> Actualisation automatique
```
