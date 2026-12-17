#!/bin/bash
# ==============================================================================
# SCRIPT DE SAUVEGARDE À CHAUD SQLITE — OPENVEILLE V6
# Sauvegarde la base de données sans interruption de service et purge > 7 jours.
# Portable : utilise DATABASE_PATH et BACKUP_DIR si définis.
# ==============================================================================

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_ROOT="$(cd "${SCRIPT_DIR}/.." && pwd)"

DB_FILE="${DATABASE_PATH:-${PROJECT_ROOT}/data/veille.db}"
if [ ! -f "${DB_FILE}" ] && [ -f "/data/veille.db" ]; then
    DB_FILE="/data/veille.db"
fi

BACKUP_DIR="${BACKUP_DIR:-${PROJECT_ROOT}/backups}"
TIMESTAMP=$(date +"%Y%m%d_%H%M%S")
BACKUP_FILE="${BACKUP_DIR}/veille_${TIMESTAMP}.db"

mkdir -p "${BACKUP_DIR}"

if [ -f "${DB_FILE}" ]; then
    echo "[$(date -Iseconds)] Lancement du backup SQLite à chaud (${DB_FILE} -> ${BACKUP_FILE})..."
    sqlite3 "${DB_FILE}" ".backup '${BACKUP_FILE}'"
    echo "[$(date -Iseconds)] Sauvegarde réussie : $(du -h "${BACKUP_FILE}" | cut -f1)"

    echo "[$(date -Iseconds)] Rotation des anciennes sauvegardes (> 7 jours)..."
    find "${BACKUP_DIR}" -type f -name "veille_*.db" -mtime +7 -exec rm -f {} \;
    echo "[$(date -Iseconds)] Rotation terminée."
else
    echo "[$(date -Iseconds)] Erreur : Fichier base de données introuvable (${DB_FILE})"
    exit 1
fi
