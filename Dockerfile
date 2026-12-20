# ==============================================================================
# STAGE 1 : Build du frontend React 19 + TypeScript + Vite + Tailwind CSS v4
# ==============================================================================
FROM node:22-alpine AS frontend-builder

WORKDIR /frontend

COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci

COPY frontend/ ./
RUN npm run build

# ==============================================================================
# STAGE 2 : Runtime Python 3.12 durci (utilisateur non-root UID 1000)
# ==============================================================================
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    OPENVEILLE_DOCKER=1 \
    DATABASE_PATH=/data/veille.db \
    BACKUP_DIR=/backups \
    MEDIA_DIR=/data/media \
    BULLETINS_DIR=/data/bulletins \
    EVIDENCE_DIR=/data/evidence \
    VIDEOS_DIR=/data/videos \
    VERIFY_DIR=/data/verify_media

# Dépendances système (curl healthcheck, sqlite3 backups, DejaVu TrueType, ffmpeg/ffprobe, OCR multilingue FR/EN/AR)
RUN apt-get update && apt-get install -y --no-install-recommends \
    curl \
    sqlite3 \
    fonts-dejavu-core \
    ffmpeg \
    tesseract-ocr \
    tesseract-ocr-fra \
    tesseract-ocr-eng \
    tesseract-ocr-ara \
    libgl1 \
    libglib2.0-0 \
    && rm -rf /var/lib/apt/lists/*

# Création de l'utilisateur non-privilégié openveille (UID/GID 1000)
RUN groupadd -g 1000 openveille && \
    useradd -u 1000 -g openveille -m -s /bin/bash openveille

WORKDIR /app

# Installation des dépendances Python (reproductible)
COPY requirements.txt ./
RUN pip install --no-cache-dir --upgrade pip && \
    pip install --no-cache-dir -r requirements.txt

# Copie du backend, des scripts portables et du bundle frontend compilé
COPY app /app/app
COPY scripts /app/scripts
COPY --from=frontend-builder /frontend/dist /app/frontend/dist

# Création et attribution des répertoires de persistance
RUN mkdir -p /data/media /data/media/proxy_cache /data/bulletins /data/evidence /data/evidence/socmint /data/videos /data/verify_media /backups && \
    chown -R openveille:openveille /app /data /backups

USER openveille

EXPOSE 8080

HEALTHCHECK --interval=30s --timeout=5s --start-period=15s --retries=3 \
    CMD curl -fsS http://127.0.0.1:8080/api/health || exit 1

CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8080"]
