# Image de base légère et sécurisée
FROM python:3.12-slim

# Empêcher Python d'écrire des fichiers .pyc et forcer l'affichage immédiat des logs
ENV PYTHONDONTWRITEBYTECODE=1
ENV PYTHONUNBUFFERED=1
ENV DATABASE_PATH=/root/veille/data/veille.db
ENV BACKUP_DIR=/root/veille/backups

# Dépendances système minimales (curl pour le healthcheck et sqlite3)
RUN apt-get update && apt-get install -y --no-install-recommends \
    curl \
    sqlite3 \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app

# Installation des dépendances Python
COPY requirements.txt .
RUN pip install --no-cache-dir --upgrade pip && \
    pip install --no-cache-dir -r requirements.txt

# Copie du code applicatif
COPY app /app/app
COPY scripts /app/scripts

# Création des répertoires de données et logs
RUN mkdir -p /root/veille/data /root/veille/backups

EXPOSE 8080

# Healthcheck Docker standard
HEALTHCHECK --interval=30s --timeout=5s --start-period=10s --retries=3 \
    CMD curl -f http://127.0.0.1:8080/api/health || exit 1

# Lancement d'Uvicorn
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8080"]
