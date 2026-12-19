"""Fixtures Pytest isolées pour OpenVeille V6 (SQLite temporaire, 0 appel réseau réel)."""

import os
import pytest
from fastapi.testclient import TestClient

from app.core.config import reload_settings
from app.database import init_db
from app.entity_engine import get_entity_matcher
from app.main import create_app


@pytest.fixture()
def isolated_env(tmp_path, monkeypatch):
    db_path = tmp_path / "data" / "veille_test.db"
    backup_dir = tmp_path / "backups"
    media_dir = tmp_path / "data" / "media"
    bulletins_dir = tmp_path / "data" / "bulletins"
    evidence_dir = tmp_path / "data" / "evidence"
    videos_dir = tmp_path / "data" / "videos"
    verify_dir = tmp_path / "data" / "verify_media"

    monkeypatch.setenv("DATABASE_PATH", str(db_path))
    monkeypatch.setenv("BACKUP_DIR", str(backup_dir))
    monkeypatch.setenv("MEDIA_DIR", str(media_dir))
    monkeypatch.setenv("BULLETINS_DIR", str(bulletins_dir))
    monkeypatch.setenv("EVIDENCE_DIR", str(evidence_dir))
    monkeypatch.setenv("VIDEOS_DIR", str(videos_dir))
    monkeypatch.setenv("VERIFY_DIR", str(verify_dir))
    monkeypatch.setenv("DISABLE_SCHEDULER", "true")
    monkeypatch.setenv("AI_PROVIDER", "disabled")

    reload_settings()
    init_db()
    get_entity_matcher().reload()
    return {
        "tmp_path": tmp_path,
        "db_path": db_path,
        "backup_dir": backup_dir,
        "media_dir": media_dir,
        "bulletins_dir": bulletins_dir,
        "evidence_dir": evidence_dir,
        "videos_dir": videos_dir,
        "verify_dir": verify_dir,
    }


@pytest.fixture()
def client(isolated_env):
    app = create_app()
    with TestClient(app) as tc:
        yield tc
