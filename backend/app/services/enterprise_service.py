import base64
import hashlib
import sqlite3
from datetime import datetime, timezone
from pathlib import Path

from cryptography.fernet import Fernet

from app.core.config import get_settings

settings = get_settings()
BACKUP_DIR = Path(__file__).resolve().parents[2] / "data" / "backups"
BACKUP_DIR.mkdir(parents=True, exist_ok=True)


def _get_fernet() -> Fernet:
    key_bytes = hashlib.sha256(settings.SECRET_KEY.encode("utf-8")).digest()
    return Fernet(base64.urlsafe_b64encode(key_bytes))


def encrypt_secret(plaintext: str) -> str:
    return _get_fernet().encrypt(plaintext.encode("utf-8")).decode("utf-8")


def decrypt_secret(ciphertext: str) -> str:
    return _get_fernet().decrypt(ciphertext.encode("utf-8")).decode("utf-8")


def create_sqlite_backup() -> tuple[str, str, int, str]:
    """Create a consistent SQLite backup using sqlite3.Connection.backup()."""
    db_path = settings.DATABASE_URL.replace("sqlite:///", "", 1)
    ts = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
    filename = f"nexusops_backup_{ts}.db"
    dest = BACKUP_DIR / filename

    src_conn = sqlite3.connect(db_path)
    dst_conn = sqlite3.connect(str(dest))
    try:
        src_conn.backup(dst_conn)
    finally:
        dst_conn.close()
        src_conn.close()

    sha256 = hashlib.sha256()
    with open(dest, "rb") as f:
        while chunk := f.read(1024 * 1024):
            sha256.update(chunk)

    return filename, str(dest), dest.stat().st_size, sha256.hexdigest()


def verify_backup_checksum(file_path: str, expected_sha256: str) -> bool:
    p = Path(file_path)
    if not p.exists():
        return False
    sha256 = hashlib.sha256()
    with open(p, "rb") as f:
        while chunk := f.read(1024 * 1024):
            sha256.update(chunk)
    return sha256.hexdigest() == expected_sha256
