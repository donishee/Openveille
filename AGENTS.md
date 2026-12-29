---
description: Invariants opérationnels, Git et architecture d'OpenVeille (Cellule Cyber & Veille Numérique — SDAT Djibouti).
---

# Garde-fous OpenVeille SDAT

## 1. Discipline Git
- Travailler et pousser exclusivement sur la branche de travail active (actuellement `feature/openveille-v6`).
- **Ne jamais modifier, fusionner ni pousser sur `main`** sans ordre explicite de l'utilisateur.

## 2. Architecture & Déploiement Cible
- **Tour Windows de bureau, 100 % CPU (0 GPU)** : tout doit fonctionner immédiatement via `docker compose up -d --build` sans étape de configuration manuelle obligatoire.
- **Mode Admin unique par défaut (zéro écran de login)** : tant que `SDAT_CHIEF_PIN` n'est pas défini dans `.env`, l'opérateur dispose de tous les droits (`role="chief"`, validation directe en 1 clic) sans sélecteur de rôle ni blocage de validation hiérarchique.
- **Opérationnel immédiatement** : ne jamais conditionner une fonctionnalité cœur à une clé `.env` externe lorsqu'un moteur local, open-source ou déterministe peut fonctionner directement.

## 3. Rétention 48h & Revues Quotidiennes
- **Purge stricte à 48h (`RETENTION_RAW_HOURS`)** sur toutes les dépêches brutes et caches Jarvis (sans exempter les tags automatiques `#Prioritaire` ou `#Sécurité & Défense`), tout en préservant les compteurs budgétaires mensuels.
- Workflow aligné sur **2 revues quotidiennes** : `Revue de Mi-Journée (12h)` et `Revue de la Soirée`.

## 4. Garde-fous IA & Budget
- Toute fonction IA (Mammouth.ai / OpenAI-compat / Ollama) doit conserver un **repli déterministe 0-token** propre, respecter les plafonds budgétaires (référence Starter $3/mois) et filtrer post-LLM toute citation non vérifiée.
