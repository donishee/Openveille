#!/bin/bash
# ==============================================================================
# SCRIPT DE SAUVEGARDE À CHAUD SQLITE — OPENVEILLE DESK (Spécification 4)
# Sauvegarde la base de données sans interruption de service et purge > 7 jours.
# ==============================================================================

set -euo pipefail

DB_FILE="/root/veille/data/veille.db"
BACKUP_DIR="/root/veille/backups"
TIMESTAMP=$(date +"%Y%m%d_%H%M%S")
BACKUP_FILE="${BACKUP_DIR}/veille_${TIMESTAMP}.db"

mkdir -p "${BACKUP_DIR}"

if [ -f "${DB_FILE}" ]; then
    echo "[$(date -Iseconds)] Lancement du backup SQLite à chaud vers ${BACKUP_FILE}..."
    sqlite3 "${DB_FILE}" ".backup '${BACKUP_FILE}'"
    echo "[$(date -Iseconds)] Sauvegarde réussie : $(du -h "${BACKUP_FILE}" | cut -f1)"

    # Rotation automatique des sauvegardes de plus de 7 jours
    echo "[$(date -Iseconds)] Rotation des anciennes sauvegardes (> 7 jours)..."
    find "${BACKUP_DIR}" -type f -name "veille_*.db" -mtime +7 -exec rm -f {} \;
    echo "[$(date -Iseconds)] Rotation terminée."
else
    echo "[$(date -Iseconds)] Erreur : Fichier base de données introuvable (${DB_FILE})"
    exit 1
fi
