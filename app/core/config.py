"""
Configuration centralisée et typée d'OpenVeille V6 via pydantic-settings.
Assure la portabilité complète entre macOS/Linux local et déploiement Docker.
"""

import os
from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


def _default_data_root() -> Path:
    """Résout le répertoire de données selon l'environnement (Docker /data, legacy /root/veille, ou local)."""
    if os.environ.get("OPENVEILLE_DOCKER") == "1" or os.path.isdir("/data"):
        return Path("/data").parent
    if os.path.isdir("/root/veille/data"):
        return Path("/root/veille")
    return Path.cwd()


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    # Identité & Runtime
    app_name: str = "OpenVeille V9.0 — Centre SOCMINT, Anti-Avatar, Labo Média & Cyber SDAT"
    app_version: str = "9.5.0"
    debug: bool = False
    app_base_url: str = Field(default="http://127.0.0.1:8080", alias="APP_BASE_URL")
    disable_scheduler: bool = Field(default=False, alias="DISABLE_SCHEDULER")

    # Stockage & persistance
    database_path: str = Field(default="", alias="DATABASE_PATH")
    backup_dir: str = Field(default="", alias="BACKUP_DIR")
    media_dir: str = Field(default="", alias="MEDIA_DIR")
    bulletins_dir: str = Field(default="", alias="BULLETINS_DIR")
    evidence_dir: str = Field(default="", alias="EVIDENCE_DIR")
    videos_dir: str = Field(default="", alias="VIDEOS_DIR")
    verify_dir: str = Field(default="", alias="VERIFY_DIR")
    video_max_mb: int = Field(default=500, ge=25, le=2048, alias="VIDEO_MAX_MB")
    virustotal_api_key: str = Field(default="", alias="VIRUSTOTAL_API_KEY")

    # Rétention SDAT
    retention_raw_hours: int = Field(default=48, ge=1, le=8760, alias="RETENTION_RAW_HOURS")
    retention_qualified_days: int = Field(default=10, ge=1, le=3650, alias="RETENTION_QUALIFIED_DAYS")

    # Sécurité réseau & CORS (Tailscale CGNAT strict 100.64.0.0/10 + RFC1918 + localhost)
    cors_origin_regex: str = Field(
        default=(
            r"^https?://("
            r"localhost|127\.0\.0\.1"
            r"|100\.(6[4-9]|[7-9]\d|1[01]\d|12[0-7])\.(25[0-5]|2[0-4]\d|[01]?\d\d?)\.(25[0-5]|2[0-4]\d|[01]?\d\d?)"
            r"|192\.168\.(25[0-5]|2[0-4]\d|[01]?\d\d?)\.(25[0-5]|2[0-4]\d|[01]?\d\d?)"
            r"|10\.(25[0-5]|2[0-4]\d|[01]?\d\d?)\.(25[0-5]|2[0-4]\d|[01]?\d\d?)\.(25[0-5]|2[0-4]\d|[01]?\d\d?)"
            r"|172\.(1[6-9]|2\d|3[01])\.(25[0-5]|2[0-4]\d|[01]?\d\d?)\.(25[0-5]|2[0-4]\d|[01]?\d\d?)"
            r")(:\d{1,5})?$"
        ),
        alias="CORS_ORIGIN_REGEX",
    )
    allow_insecure_tls: bool = Field(default=False, alias="ALLOW_INSECURE_TLS")
    outbound_http_proxy: str = Field(default="", alias="OUTBOUND_HTTP_PROXY")
    sovereign_strict_mode: bool = Field(default=False, alias="SOVEREIGN_STRICT_MODE")
    media_proxy_enabled: bool = Field(default=True, alias="MEDIA_PROXY_ENABLED")
    max_html_bytes: int = Field(default=5 * 1024 * 1024, alias="MAX_HTML_BYTES")
    max_media_bytes: int = Field(default=15 * 1024 * 1024, alias="MAX_MEDIA_BYTES")
    max_opml_bytes: int = Field(default=5 * 1024 * 1024, alias="MAX_OPML_BYTES")

    # Contrôle du rôle « Chef de Service » par code PIN (sans écran de login, sans Tailscale requis)
    sdat_chief_pin: str = Field(default="", alias="SDAT_CHIEF_PIN")
    sdat_chief_session_secret: str = Field(default="", alias="SDAT_CHIEF_SESSION_SECRET")
    sdat_chief_session_hours: int = Field(default=12, ge=1, le=168, alias="SDAT_CHIEF_SESSION_HOURS")

    # Traduction multilingue (Phase 0 T0.5 + Phase 2 T2.1 souveraine locale CPU)
    translation_provider: Literal["unofficial_legacy", "local_nllb", "ollama", "disabled"] = Field(
        default="unofficial_legacy", alias="TRANSLATION_PROVIDER"
    )
    allow_unofficial_translate_fallback: bool = Field(
        default=True, alias="ALLOW_UNOFFICIAL_TRANSLATE_FALLBACK"
    )
    disable_mymemory: bool = Field(default=True, alias="DISABLE_MYMEMORY")
    nllb_base_url: str = Field(default="", alias="NLLB_BASE_URL")
    nllb_model_dir: str = Field(
        default="./models/nllb-200-distilled-600M-ct2-int8", alias="NLLB_MODEL_DIR"
    )
    nllb_cpu_threads: int = Field(default=4, ge=1, le=16, alias="NLLB_CPU_THREADS")
    translation_two_speed: bool = Field(default=True, alias="TRANSLATION_TWO_SPEED")
    translation_batch_size: int = Field(default=10, ge=1, le=50, alias="TRANSLATION_BATCH_SIZE")
    translation_workers: int = Field(default=1, ge=1, le=8, alias="TRANSLATION_WORKERS")

    # Transcription audio / radio / TV locale sur CPU (Phase 4 T4.2 — faster-whisper int8)
    audio_transcriber_enabled: bool = Field(default=False, alias="AUDIO_TRANSCRIBER_ENABLED")
    audio_transcriber_url: str = Field(default="", alias="AUDIO_TRANSCRIBER_URL")
    audio_whisper_model: Literal["tiny", "base", "small", "medium"] = Field(
        default="small", alias="AUDIO_WHISPER_MODEL"
    )
    audio_max_upload_mb: int = Field(default=50, ge=5, le=200, alias="AUDIO_MAX_UPLOAD_MB")
    audio_cpu_threads: int = Field(default=4, ge=1, le=16, alias="AUDIO_CPU_THREADS")

    # IA Hybride
    ai_provider: Literal["disabled", "ollama", "gemini", "openai_compat"] = Field(
        default="disabled", alias="AI_PROVIDER"
    )
    ollama_base_url: str = Field(default="http://127.0.0.1:11434", alias="OLLAMA_BASE_URL")
    ollama_model: str = Field(default="mistral:7b-instruct", alias="OLLAMA_MODEL")
    gemini_api_key: str = Field(default="", alias="GEMINI_API_KEY")
    gemini_model: str = Field(default="gemini-4-hydrogen", alias="GEMINI_MODEL")
    openai_compat_base_url: str = Field(default="", alias="OPENAI_COMPAT_BASE_URL")
    openai_compat_api_key: str = Field(default="", alias="OPENAI_COMPAT_API_KEY")
    openai_compat_model: str = Field(default="", alias="OPENAI_COMPAT_MODEL")

    # Notifications & Digest
    telegram_bot_token: str = Field(default="", alias="TELEGRAM_BOT_TOKEN")
    telegram_chat_id: str = Field(default="", alias="TELEGRAM_CHAT_ID")
    smtp_host: str = Field(default="", alias="SMTP_HOST")
    smtp_port: int = Field(default=587, alias="SMTP_PORT")
    smtp_user: str = Field(default="", alias="SMTP_USER")
    smtp_password: str = Field(default="", alias="SMTP_PASSWORD")
    smtp_from: str = Field(default="", alias="SMTP_FROM")
    smtp_recipients: str = Field(default="", alias="SMTP_RECIPIENTS")
    smtp_use_tls: bool = Field(default=True, alias="SMTP_USE_TLS")
    digest_enabled: bool = Field(default=False, alias="DIGEST_ENABLED")
    digest_hour_eat: int = Field(default=7, ge=0, le=23, alias="DIGEST_HOUR_EAT")

    def model_post_init(self, __context) -> None:
        root = _default_data_root()
        if not self.database_path:
            self.database_path = str(root / "data" / "veille.db")
        if not self.backup_dir:
            self.backup_dir = str(root / "backups")
        if not self.media_dir:
            self.media_dir = str(Path(self.database_path).parent / "media")
        if not self.bulletins_dir:
            self.bulletins_dir = str(Path(self.database_path).parent / "bulletins")
        if not self.evidence_dir:
            self.evidence_dir = str(Path(self.database_path).parent / "evidence")
        if not self.videos_dir:
            self.videos_dir = str(Path(self.database_path).parent / "videos")
        if not self.verify_dir:
            self.verify_dir = str(Path(self.database_path).parent / "verify_media")

    def ensure_directories(self) -> None:
        """Crée les répertoires de persistance sans échouer sur chemins relatifs nus."""
        db_parent = os.path.dirname(os.path.abspath(self.database_path))
        for path in (db_parent, self.backup_dir, self.media_dir, self.bulletins_dir, self.evidence_dir, self.videos_dir, self.verify_dir):
            if path:
                os.makedirs(path, exist_ok=True)


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()


def reload_settings() -> Settings:
    get_settings.cache_clear()
    return get_settings()
