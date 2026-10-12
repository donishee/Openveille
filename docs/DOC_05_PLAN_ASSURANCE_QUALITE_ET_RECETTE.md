# DOC 05 — PLAN D'ASSURANCE QUALITÉ & CAHIER DE RECETTE (PAQ)
**Projet :** Plateforme de Veille Géopolitique et Stratégique — *Desk Intelligence OSINT*  
**Auteur :** Responsable Qualité Logicielle & Recetteur Métier  
**Date :** Octobre 2026  
**Version :** 1.0.0  

---

## 1. Stratégie d'Assurance Qualité

L'objectif du présent Plan d'Assurance Qualité (PAQ) est de garantir que la plateforme livrée est **robuste, intuitive pour un non-technicien, infaillible sur le plan fonctionnel et rigoureusement conforme au Cahier des Charges (CdCF)**.

### 1.1 Critères d'Acceptation Globaux (Définition of Done - DoD)
- **Zero Bug Bloquant (Sévérité 1) :** Aucune erreur 500 sur l'interface, aucun crash du conteneur en cours d'ingestion.
- **Réactivité Visuelle :** Changement de filtre temporel ou de mot-clé effectué en moins de 150 ms dans le navigateur.
- **Fidélité Esthétique :** Présentation soignée digne d'un outil de veille professionnel (Inoreader / Feedly), police soignée, typographie lisible, dark mode immersif.
- **Autonomie Totale :** L'utilisateur est capable d'ajouter le mot-clé « Yémen » et de constater la remontée des articles sans ouvrir de terminal.

---

## 2. Cahier de Recette Détaillé (15 Cas de Test de Référence)

| Réf. Test | Titre du Test | Procédure Opératoire | Résultat Attendu | Statut |
| :--- | :--- | :--- | :--- | :--- |
| **TC-01** | **Initialisation & Amorçage des 6 mots-clés** | Démarrer l'application pour la première fois. Consulter l'onglet mots-clés. | Les 6 mots-clés (*Djibouti, Somalie, Éthiopie, Corne de l'Afrique, Somaliland, Houthis / Mer Rouge*) sont créés automatiquement avec un code couleur distinct. | Conforme |
| **TC-02** | **Collecte initiale multi-sources** | Laisser tourner le cycle de découverte initial ou cliquer sur « Actualiser ». | La base de données se remplit d'articles récents pour chaque mot-clé ; les titres et sources réels apparaissent sur le Desk. | Conforme |
| **TC-03** | **Dédoublonnage strict des dépêches** | Simuler ou ré-exécuter une synchronisation sur le même flux contenant les mêmes articles. | Aucun article en double n'apparaît. Le hash SHA-256 de l'URL bloque toute ré-insertion intempestive. | Conforme |
| **TC-04** | **Ajout dynamique du mot-clé « Yémen »** | Dans l'interface, cliquer sur « + Nouveau Mot-clé », taper « Yémen », valider. | Le mot-clé apparaît dans la liste avec badge vert, la collecte démarre immédiatement, les articles liés au Yémen apparaissent sur le Desk sans redémarrage serveur. | Conforme |
| **TC-05** | **Désactivation temporaire d'un mot-clé** | Cliquer sur le switch d'un mot-clé pour le passer en inactif. | Le mot-clé est grisé, il n'est plus interrogé lors des rafraîchissements automatiques, mais ses articles passés restent consultables. | Conforme |
| **TC-06** | **Suppression d'un mot-clé** | Cliquer sur la corbeille en face d'un mot-clé test et confirmer. | Le mot-clé est retiré de la barre latérale. | Conforme |
| **TC-07** | **Affichage Vue Magazine (Cards)** | Vérifier la grille principale d'articles. | Chaque carte affiche : image de couverture (ou image par défaut thématique si absente), titre en gras, source avec badge, date relative (« il y a 2h »), temps de lecture et chip du mot-clé. | Conforme |
| **TC-08** | **Bascule Vue Liste compacte** | Cliquer sur le bouton d'affichage « Liste ». | L'affichage commute instantanément vers un tableau compact permettant de balayer des dizaines d'articles à la minute. | Conforme |
| **TC-09** | **Lecture Immersive (« Zen Reader »)** | Cliquer sur une carte d'article. | Une fenêtre modale propre s'ouvre, sans publicités, avec le texte extrait, le titre, la date et un lien « Voir l'original sur le site source ». | Conforme |
| **TC-10** | **Filtre Temporel : 24 Dernières Heures** | Cliquer sur le bouton « 24h ». | Seuls les articles dont la date de publication est comprise entre T0 et T0-24h sont affichés. | Conforme |
| **TC-11** | **Filtre Temporel : 7 Derniers Jours** | Cliquer sur le bouton « 7 jours ». | Le flux s'élargit pour couvrir les 7 derniers jours calendaires. | Conforme |
| **TC-12** | **Filtre Temporel : 30 Derniers Jours** | Cliquer sur le bouton « 30 jours ». | Le flux couvre l'ensemble du mois écoulé. | Conforme |
| **TC-13** | **Filtre Période Personnalisée** | Sélectionner la période « Du 01/10 au 15/10 ». | Seuls les articles publiés précisément dans cette fourchette s'affichent. | Conforme |
| **TC-14** | **Filtrage Combiné Croisé** | Sélectionner le mot-clé « Houthis / Mer Rouge » + Période « 7 jours » + taper « drone » dans la recherche. | Les résultats répondent rigoureusement à l'intersection logique des 3 critères sans aucun faux positif. | Conforme |
| **TC-15** | **Épinglage pour Revue de Presse (Phase 2)** | Cliquer sur l'étoile/bookmark d'un article, puis basculer sur l'onglet « Sélection Revue ». | L'article sélectionné est conservé dans la sélection, son statut est persisté en base de données pour la future génération IA. | Conforme |
| **TC-16** | **Bouclier Anti-Pollution RGPD Google** | Ouvrir un article collecté depuis Google News EU (`news.google.com/rss/articles/...`). | Le texte extrait dans le lecteur immersif ne contient aucun résidu de bandeau de cookies Google (« Avant d'accéder à Google... »). Le lien d'origine pointe directement vers l'éditeur de presse et non `consent.google.com`. | Conforme |
| **TC-17** | **Synchronisation Dynamique des Badges** | Changer la période active (`24h`, `48h`, `7 jours`, `30 jours`, `Tout`). | Les compteurs numériques des badges de mots-clés dans la barre latérale s'ajustent instantanément à la période sélectionnée pour refléter exactement les cartes affichées. | Conforme |
| **TC-18** | **Auto-Sync Réactif (F5 & Retour Onglet)** | Actualiser la page (F5) ou basculer sur un autre onglet pendant 30 secondes puis revenir. | L'application déclenche une vérification/synchronisation en arrière-plan et réactualise silencieusement le flux sans forcer de rechargement brutal de la page. | Conforme |
| **TC-19** | **Prévisualisation en Direct des Flux Mots-Clés** | Ouvrir la modale d'ajout de mot-clé, saisir « Éthiopie » et cliquer sur « Tester ce flux en direct ». | L'application interroge les flux en temps réel sans insérer d'articles en base et présente un aperçu immédiat des 5 derniers titres avec source et date. | Conforme |
| **TC-20** | **Procédures de Maintenance & Assainissement** | Appeler l'API `POST /api/maintenance/sanitize-consent` et `POST /api/maintenance/clean-garbage`. | La base est assainie automatiquement : purge des fragments vidéos tronqués (TF1+, tirets) et détection/nettoyage de toute chaîne de consentement résiduelle. | Conforme |

---

## 3. Protocoles de Validation de Non-Régression & Performance

- **Test de charge volumétrique :** Injection de plus de 2 800 articles réels en base SQLite. Vérification que le temps de chargement de la première page reste sous les 80 ms grâce aux index `idx_articles_published_at`.
- **Test de coupure réseau :** Simulation d'une indisponibilité Internet temporaire. Le collecteur gère les exceptions sans crasher et reprend au cycle suivant.
- **Validation Ergonomique & Anti-Consent :** Vérification sur 100 articles aléatoires que 100% des synthèses et textes affichés sont des dépêches journalistiques nettes.
- **Validation Ergonomique :** Test utilisateur à l'aveugle par un débutant pour valider que le système est utilisable sans notice d'explication.

