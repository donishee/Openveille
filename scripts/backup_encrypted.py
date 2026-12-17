#!/usr/bin/env python3
"""
Sauvegarde chiffrée portable & exercice de restauration OpenVeille SDAT (Windows / macOS / Linux).

Fonctionnalités :
- Hot backup SQLite WAL-safe via `sqlite3.Connection.backup()` (aucun arrêt serveur requis)
- Vérification `PRAGMA integrity_check` et `PRAGMA foreign_key_check` avant archivage
- Inclusion complète : `veille.db`, `data/media/`, `data/bulletins/` et `.env` (si présent)
- Chiffrement authentifié AES-256-GCM + PBKDF2-HMAC-SHA256 (600 000 itérations, sel 16 octets, nonce 12 octets)
- Empreinte compagnon `.sha256` + copie vers dossier externe (clé USB Windows `E:\\Backups`, disque externe, partage LAN)
- Rotation automatique (conservation par défaut des 14 dernières archives chiffrées)
- Mode exercice de restauration 100 % non destructif (`--verify-restore <archive.ovbak>`)

Usage :
    # Créer une sauvegarde chiffrée (mot de passe lu depuis OPENVEILLE_BACKUP_PASSPHRASE ou --passphrase-file)
    python scripts/backup_encrypted.py --offsite-dir E:\\OpenVeille_Backups

    # Exercice complet de vérification / restauration sans toucher à la base active
    python scripts/backup_encrypted.py --verify-restore backups/openveille_20261217_063000.ovbak
"""

from __future__ import annotations

import argparse
import hashlib
import os
import shutil
import sqlite3
import struct
import sys
import tarfile
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, Optional

from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.pbkdf2 import PBKDF2HMAC

MAGIC_HEADER = b"OVBK"
FORMAT_VERSION = 1
PBKDF2_ITERATIONS = 600_000
SALT_LEN = 16
NONCE_LEN = 12


def _derive_key(passphrase: str, salt: bytes, iterations: int = PBKDF2_ITERATIONS) -> bytes:
    kdf = PBKDF2HMAC(
        algorithm=hashes.SHA256(),
        length=32,
        salt=salt,
        iterations=iterations,
    )
    return kdf.derive(passphrase.encode("utf-8"))


def encrypt_bytes(plaintext: bytes, passphrase: str) -> bytes:
    if not passphrase or len(passphrase) < 8:
        raise ValueError("La phrase de passe de sauvegarde doit contenir au moins 8 caractères.")
    salt = os.urandom(SALT_LEN)
    nonce = os.urandom(NONCE_LEN)
    key = _derive_key(passphrase, salt, PBKDF2_ITERATIONS)
    aad = MAGIC_HEADER + struct.pack(">BI", FORMAT_VERSION, PBKDF2_ITERATIONS) + salt + nonce
    ciphertext = AESGCM(key).encrypt(nonce, plaintext, aad)
    return aad + ciphertext


def decrypt_bytes(blob: bytes, passphrase: str) -> bytes:
    header_len = len(MAGIC_HEADER) + 1 + 4 + SALT_LEN + NONCE_LEN
    if len(blob) <= header_len:
        raise ValueError("Archive chiffrée tronquée ou invalide.")
    if blob[:4] != MAGIC_HEADER:
        raise ValueError("En-tête d'archive OpenVeille invalide.")
    version, iterations = struct.unpack(">BI", blob[4:9])
    if version != FORMAT_VERSION:
        raise ValueError(f"Version de format non prise en charge : {version}")
    salt = blob[9 : 9 + SALT_LEN]
    nonce = blob[9 + SALT_LEN : header_len]
    aad = blob[:header_len]
    ciphertext = blob[header_len:]
    key = _derive_key(passphrase, salt, iterations)
    return AESGCM(key).decrypt(nonce, ciphertext, aad)


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def hot_backup_sqlite(src_db: Path, dst_db: Path) -> None:
    if not src_db.is_file():
        raise FileNotFoundError(f"Base SQLite introuvable : {src_db}")
    src_conn = sqlite3.connect(f"file:{src_db}?mode=ro", uri=True, timeout=30.0)
    dst_conn = sqlite3.connect(str(dst_db), timeout=30.0)
    try:
        src_conn.backup(dst_conn)
        dst_conn.commit()
    finally:
        dst_conn.close()
        src_conn.close()

    chk = sqlite3.connect(str(dst_db))
    try:
        integrity = chk.execute("PRAGMA integrity_check;").fetchone()[0]
        if integrity != "ok":
            raise RuntimeError(f"Échec PRAGMA integrity_check sur la copie : {integrity}")
        fk_errors = chk.execute("PRAGMA foreign_key_check;").fetchall()
        if fk_errors:
            raise RuntimeError(f"Échec PRAGMA foreign_key_check : {len(fk_errors)} incohérence(s)")
    finally:
        chk.close()


def create_encrypted_backup(
    *,
    project_root: Path,
    db_path: Path,
    backup_dir: Path,
    passphrase: str,
    offsite_dir: Optional[Path] = None,
    keep_last: int = 14,
) -> Dict[str, object]:
    backup_dir.mkdir(parents=True, exist_ok=True)
    ts = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
    archive_name = f"openveille_{ts}.ovbak"
    out_file = backup_dir / archive_name
    sha_file = backup_dir / f"{archive_name}.sha256"

    with tempfile.TemporaryDirectory(prefix="openveille_bak_") as tmp:
        tmp_path = Path(tmp)
        staged_db = tmp_path / "veille.db"
        hot_backup_sqlite(db_path, staged_db)

        tar_path = tmp_path / "bundle.tar.gz"
        included = ["veille.db"]
        with tarfile.open(tar_path, "w:gz") as tar:
            tar.add(staged_db, arcname="data/veille.db")
            media_dir = db_path.parent / "media"
            if media_dir.is_dir():
                tar.add(media_dir, arcname="data/media")
                included.append("data/media")
            bulletins_dir = db_path.parent / "bulletins"
            if bulletins_dir.is_dir():
                tar.add(bulletins_dir, arcname="data/bulletins")
                included.append("data/bulletins")
            env_file = project_root / ".env"
            if env_file.is_file():
                tar.add(env_file, arcname=".env")
                included.append(".env")

        encrypted = encrypt_bytes(tar_path.read_bytes(), passphrase)
        out_file.write_bytes(encrypted)

    digest = sha256_file(out_file)
    sha_file.write_text(f"{digest}  {archive_name}\n", encoding="utf-8")

    offsite_copied: Optional[str] = None
    if offsite_dir is not None:
        offsite_dir.mkdir(parents=True, exist_ok=True)
        shutil.copy2(out_file, offsite_dir / archive_name)
        shutil.copy2(sha_file, offsite_dir / f"{archive_name}.sha256")
        if sha256_file(offsite_dir / archive_name) != digest:
            raise RuntimeError("L'empreinte SHA-256 de la copie externe ne correspond pas !")
        offsite_copied = str(offsite_dir / archive_name)
        _rotate_old_backups(offsite_dir, keep_last)

    _rotate_old_backups(backup_dir, keep_last)

    return {
        "archive": str(out_file),
        "sha256": digest,
        "size_bytes": out_file.stat().st_size,
        "included": included,
        "offsite_copy": offsite_copied,
    }


def _rotate_old_backups(directory: Path, keep_last: int) -> None:
    if keep_last <= 0:
        return
    files = sorted(directory.glob("openveille_*.ovbak"), reverse=True)
    for old in files[keep_last:]:
        try:
            old.unlink(missing_ok=True)
            sha = old.with_name(f"{old.name}.sha256")
            sha.unlink(missing_ok=True)
        except OSError:
            pass


def verify_restore_drill(archive_path: Path, passphrase: str) -> Dict[str, object]:
    """Exercice de restauration 100 % non destructif dans un dossier temporaire."""
    if not archive_path.is_file():
        raise FileNotFoundError(f"Archive introuvable : {archive_path}")

    actual_sha = sha256_file(archive_path)
    sha_sidecar = archive_path.with_name(f"{archive_path.name}.sha256")
    if sha_sidecar.is_file():
        expected_sha = sha_sidecar.read_text(encoding="utf-8").strip().split()[0]
        if expected_sha != actual_sha:
            raise RuntimeError(f"Empreinte SHA-256 invalide (attendu {expected_sha}, obtenu {actual_sha})")

    plaintext_tar = decrypt_bytes(archive_path.read_bytes(), passphrase)

    with tempfile.TemporaryDirectory(prefix="openveille_drill_") as tmp:
        tmp_path = Path(tmp)
        tar_path = tmp_path / "restored.tar.gz"
        tar_path.write_bytes(plaintext_tar)

        with tarfile.open(tar_path, "r:gz") as tar:
            # Protection anti path-traversal lors de l'extraction
            for member in tar.getmembers():
                dest = (tmp_path / member.name).resolve()
                if not dest.is_relative_to(tmp_path.resolve()):
                    raise RuntimeError(f"Chemin suspect dans l'archive : {member.name}")
            tar.extractall(tmp_path, filter="data")

        restored_db = tmp_path / "data" / "veille.db"
        if not restored_db.is_file():
            raise RuntimeError("data/veille.db absent de l'archive déchiffrée.")

        conn = sqlite3.connect(str(restored_db))
        try:
            integrity = conn.execute("PRAGMA integrity_check;").fetchone()[0]
            if integrity != "ok":
                raise RuntimeError(f"PRAGMA integrity_check échoué : {integrity}")
            tables = {
                r[0]
                for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()
            }
            counts: Dict[str, int] = {}
            for tbl in ("articles", "sources", "case_files", "bulletin_editions", "entity_aliases"):
                if tbl in tables:
                    counts[tbl] = int(conn.execute(f"SELECT COUNT(*) FROM {tbl}").fetchone()[0])
            user_ver = int(conn.execute("PRAGMA user_version;").fetchone()[0])
        finally:
            conn.close()

    return {
        "ok": True,
        "archive": str(archive_path),
        "sha256": actual_sha,
        "schema_version": user_ver,
        "counts": counts,
    }


def _resolve_passphrase(passphrase_file: Optional[str]) -> str:
    if passphrase_file:
        return Path(passphrase_file).read_text(encoding="utf-8").strip()
    env_pw = os.environ.get("OPENVEILLE_BACKUP_PASSPHRASE", "").strip()
    if env_pw:
        return env_pw
    raise SystemExit(
        "Erreur : définissez OPENVEILLE_BACKUP_PASSPHRASE ou passez --passphrase-file <fichier>."
    )


def main() -> int:
    parser = argparse.ArgumentParser(description="Sauvegarde chiffrée portable OpenVeille SDAT.")
    parser.add_argument("--project-root", default=str(Path(__file__).resolve().parent.parent))
    parser.add_argument("--db-path", default="")
    parser.add_argument("--backup-dir", default="")
    parser.add_argument("--offsite-dir", default="", help="Dossier externe (clé USB, disque externe, NAS)")
    parser.add_argument("--keep", type=int, default=14, help="Nombre d'archives chiffrées à conserver")
    parser.add_argument("--passphrase-file", default="", help="Fichier contenant la phrase de passe")
    parser.add_argument("--verify-restore", default="", help="Vérifie et teste la restauration d'une archive .ovbak")
    args = parser.parse_args()

    passphrase = _resolve_passphrase(args.passphrase_file or None)

    if args.verify_restore:
        res = verify_restore_drill(Path(args.verify_restore), passphrase)
        print(f"[OK] Exercice de restauration réussi : {res['archive']}")
        print(f"     SHA-256 : {res['sha256']}")
        print(f"     Schéma  : user_version={res['schema_version']} | Compteurs={res['counts']}")
        return 0

    root = Path(args.project_root).resolve()
    db_path = Path(args.db_path) if args.db_path else (root / "data" / "veille.db")
    backup_dir = Path(args.backup_dir) if args.backup_dir else (root / "backups")
    offsite = Path(args.offsite_dir) if args.offsite_dir else None

    res = create_encrypted_backup(
        project_root=root,
        db_path=db_path,
        backup_dir=backup_dir,
        passphrase=passphrase,
        offsite_dir=offsite,
        keep_last=args.keep,
    )
    print(f"[OK] Sauvegarde chiffrée créée : {res['archive']} ({res['size_bytes']} octets)")
    print(f"     SHA-256 : {res['sha256']}")
    print(f"     Inclus  : {', '.join(res['included'])}")
    if res["offsite_copy"]:
        print(f"     Copie externe vérifiée : {res['offsite_copy']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
