"""
Tests Phase 0 (Sécurisation & Micro-correctifs OpenVeille V6.1+) :
- M0.1 : HTML strict Telegram sur broadcast_bulletin_digest (pas de <h3> ni style=)
- M0.2 : Fiches cibles contenant '/' (Houthis / Ansar Allah, Mer Rouge / Bab-el-Mandeb)
- T0.4 : Mode PIN Chef de Service (cookie HttpOnly HMAC, anti-brute-force 429,
         verrouillage validations/rétrogradations/routes destructives, audit_log)
- T0.5 : Coupure MyMemory par défaut, zéro appel tiers si désactivé, stats traduction, retry-failed
- T0.6 : Sauvegarde chiffrée AES-256-GCM + copie externe + exercice de restauration non destructif
"""

from __future__ import annotations

import json
import urllib.parse
from pathlib import Path
from unittest.mock import AsyncMock, patch

import pytest

from app.core.config import reload_settings
from app.core.security import clear_chief_pin_rate_limits
from app.database import get_db_connection, utc_now_iso
from app.services.notifier import broadcast_bulletin_digest
from app.translator import _translate_single_chunk, reset_translation_circuit_breaker


def _insert_sample_article(title: str = "Incident maritime près de Bab-el-Mandeb") -> int:
    now = utc_now_iso()
    with get_db_connection() as conn:
        cur = conn.execute(
            """
            INSERT INTO articles (guid_hash, title, url, source_name, published_at, summary, content_clean,
                                  engine, translation_status, translation_attempts, is_bookmarked, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, 'direct', 'failed', 3, 1, ?)
            """,
            (
                f"hash_{abs(hash(title))}_{now}",
                title,
                "https://example.org/depeche-phase0",
                "Source Test",
                now,
                "Synthèse test Bab-el-Mandeb et Houthis.",
                "Contenu détaillé de test sur les Houthis et la Mer Rouge.",
                now,
            ),
        )
        conn.commit()
        return int(cur.lastrowid)


def test_m02_entity_dossier_supports_slash_in_canonical_names(client, isolated_env):
    for target in ("Houthis / Ansar Allah", "Mer Rouge / Bab-el-Mandeb", "AUSSOM / ATMIS"):
        # Route query string recommandée (utilisée par le frontend)
        r_query = client.get("/api/entities/dossier", params={"name": target, "days": 14})
        assert r_query.status_code == 200, f"Échec query dossier pour {target}: {r_query.text}"
        assert r_query.json()["canonical_name"] == target

        # Route path rétrocompatible (:path)
        r_path = client.get(f"/api/entities/{urllib.parse.quote(target, safe='')}/dossier?days=14")
        assert r_path.status_code == 200, f"Échec path dossier pour {target}: {r_path.text}"
        assert r_path.json()["canonical_name"] == target


@pytest.mark.asyncio
async def test_m01_telegram_digest_uses_strict_telegram_html(isolated_env):
    _insert_sample_article("Alerte maritime <script>alert(1)</script> Bab-el-Mandeb")
    with get_db_connection() as conn:
        conn.execute(
            """
            INSERT INTO notification_channels (name, channel_type, config_json, is_active, trigger_priority, trigger_digest)
            VALUES ('TG SDAT', 'telegram', ?, 1, 1, 1)
            """,
            (json.dumps({"bot_token": "12345:TEST_TOKEN", "chat_id": "-100123456"}),),
        )
        conn.commit()

    captured = {}

    async def _fake_send_tg(bot_token: str, chat_id: str, text_html: str):
        captured["html"] = text_html
        return True, "ok"

    with patch("app.services.notifier.send_telegram_message", new=AsyncMock(side_effect=_fake_send_tg)):
        res = await broadcast_bulletin_digest(edition="Matinée", period_filter="all", include_docx=False)

    assert res["sent"] == 1
    tg_html = captured["html"]
    assert "<h3>" not in tg_html.lower()
    assert "style=" not in tg_html.lower()
    assert "<script>" not in tg_html.lower()
    assert "<b>REVUE DE PRESSE SDAT" in tg_html
    assert "<pre>" in tg_html


def test_t04_chief_pin_mode_enforces_roles_prevents_downgrade_and_rate_limits(client, isolated_env, monkeypatch):
    clear_chief_pin_rate_limits()
    monkeypatch.setenv("SDAT_CHIEF_PIN", "246810")
    reload_settings()

    aid = _insert_sample_article("Dépêche soumise à validation Chef")

    # 1. Sans cookie PIN, un en-tête X-SDAT-Role: chief forgé est ignoré
    who = client.get("/api/actor/whoami", headers={"X-SDAT-Analyst": "Analyste A", "X-SDAT-Role": "chief"})
    assert who.status_code == 200
    body = who.json()
    assert body["role"] == "analyst"
    assert body["is_chief"] is False
    assert body["chief_pin_required"] is True

    # 2. L'analyste peut proposer, mais ne peut ni valider, ni écarter, ni purger, ni modifier l'IA
    assert client.patch(f"/api/articles/{aid}/workflow", json={"workflow_status": "proposed"}).status_code == 200
    assert (
        client.patch(
            f"/api/articles/{aid}/workflow",
            json={"workflow_status": "validated"},
            headers={"X-SDAT-Role": "chief"},
        ).status_code
        == 403
    )
    assert client.post("/api/purge?hours=48").status_code == 403
    assert client.put("/api/ai/settings", json={"ai_provider": "disabled"}).status_code == 403

    # 3. Anti-brute-force : 5 mauvais PIN -> 6e renvoie 429
    for _ in range(5):
        r_bad = client.post("/api/actor/chief-unlock", json={"pin": "000000", "actor_name": "Intrus"})
        assert r_bad.status_code == 403
    r_rl = client.post("/api/actor/chief-unlock", json={"pin": "246810"})
    assert r_rl.status_code == 429

    # 4. Déverrouillage légitime avec le bon PIN -> cookie HttpOnly signé -> validation autorisée
    clear_chief_pin_rate_limits()
    r_ok = client.post("/api/actor/chief-unlock", json={"pin": "246810", "actor_name": "Chef SDAT"})
    assert r_ok.status_code == 200
    assert "sdat_chief_session" in r_ok.cookies

    who_chief = client.get("/api/actor/whoami").json()
    assert who_chief["role"] == "chief"
    assert who_chief["is_chief"] is True

    r_val = client.patch(f"/api/articles/{aid}/workflow", json={"workflow_status": "validated"})
    assert r_val.status_code == 200

    # 5. Verrouillage retour analyste -> impossible pour un analyste de rétrograder un article déjà validé !
    r_lock = client.post("/api/actor/chief-lock")
    assert r_lock.status_code == 200
    assert client.get("/api/actor/whoami").json()["role"] == "analyst"

    r_downgrade = client.patch(f"/api/articles/{aid}/workflow", json={"workflow_status": "raw"})
    assert r_downgrade.status_code == 403

    # 6. Vérifier la traçabilité complète dans audit_log
    actions = [ev["action"] for ev in client.get("/api/audit-logs?limit=50").json()]
    assert "access_denied_chief_only" in actions
    assert "chief_pin_failed" in actions
    assert "chief_pin_unlocked" in actions
    assert "chief_pin_locked" in actions


def test_default_admin_full_access_mode_when_pin_not_configured(client, isolated_env, monkeypatch):
    """Sans SDAT_CHIEF_PIN, l'application démarre en mode Administrateur complet (pleins pouvoirs par défaut)."""
    monkeypatch.delenv("SDAT_CHIEF_PIN", raising=False)
    reload_settings()

    who = client.get("/api/actor/whoami")
    assert who.status_code == 200
    body = who.json()
    assert body["role"] == "chief"
    assert body["is_chief"] is True
    assert body["chief_pin_required"] is False
    assert body["actor"] == "Admin SDAT"

    aid = _insert_sample_article("Dépêche validée immédiatement en mode Admin")
    r_val = client.patch(f"/api/articles/{aid}/workflow", json={"workflow_status": "validated"})
    assert r_val.status_code == 200


def test_t05_translation_sovereignty_stats_and_retry_failed(client, isolated_env, monkeypatch):
    reset_translation_circuit_breaker()
    aid = _insert_sample_article("English dispatch pending retry")

    # 1. Mode disabled ou fallback=false -> zéro appel réseau sortant
    monkeypatch.setenv("TRANSLATION_PROVIDER", "local_nllb")
    monkeypatch.setenv("NLLB_BASE_URL", "")
    monkeypatch.setenv("ALLOW_UNOFFICIAL_TRANSLATE_FALLBACK", "false")
    reload_settings()

    with patch("httpx.Client") as mock_httpx:
        txt, ok = _translate_single_chunk("Horn of Africa maritime update", "en")
        assert ok is False
        assert txt == "Horn of Africa maritime update"
        mock_httpx.assert_not_called()

    # 2. Stats traduction exposées dans /api/stats + retry-failed
    stats = client.get("/api/stats").json()
    assert "translation" in stats
    assert stats["translation"]["disable_mymemory"] is True
    assert stats["translation"]["failed"] >= 1
    assert "youtube" in stats["by_engine"]
    assert "page_monitor" in stats["by_engine"]

    r_retry = client.post("/api/admin/translation/retry-failed")
    assert r_retry.status_code == 200
    assert r_retry.json()["reset_count"] >= 1

    with get_db_connection() as conn:
        row = conn.execute(
            "SELECT translation_status, translation_attempts FROM articles WHERE id = ?",
            (aid,),
        ).fetchone()
    assert row["translation_status"] == "none"
    assert row["translation_attempts"] == 0


def test_t06_encrypted_backup_and_non_destructive_restore_drill(isolated_env, tmp_path):
    from scripts.backup_encrypted import create_encrypted_backup, verify_restore_drill

    _insert_sample_article("Dépêche critique pour exercice sauvegarde chiffrée")
    offsite_dir = tmp_path / "usb_offsite"
    passphrase = "SDAT-Phrase-Test-2026!"

    res = create_encrypted_backup(
        project_root=tmp_path,
        db_path=Path(isolated_env["db_path"]),
        backup_dir=Path(isolated_env["backup_dir"]),
        passphrase=passphrase,
        offsite_dir=offsite_dir,
        keep_last=5,
    )
    archive = Path(res["archive"])
    assert archive.is_file()
    assert Path(res["offsite_copy"]).is_file()
    # Vérifier que le contenu est chiffré (pas de chaîne SQLite en clair)
    raw = archive.read_bytes()
    assert raw.startswith(b"OVBK")
    assert b"SQLite format 3" not in raw

    # Exercice de restauration non destructif avec la bonne phrase de passe
    drill = verify_restore_drill(Path(res["offsite_copy"]), passphrase)
    assert drill["ok"] is True
    assert drill["counts"]["articles"] >= 1
    assert drill["schema_version"] >= 5

    # Mauvaise phrase de passe -> échec cryptographique garanti
    with pytest.raises(Exception):
        verify_restore_drill(Path(res["offsite_copy"]), "Mauvaise-Phrase-999")
