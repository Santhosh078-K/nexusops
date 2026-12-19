import hashlib
import secrets
from datetime import datetime, timedelta, timezone
from typing import Dict, Optional

import asyncssh
from fastapi import HTTPException, status
from sqlalchemy.orm import Session

from app.models.models import RemoteTerminalSession, SshHostFingerprint

MAX_SESSIONS_PER_USER = 5
WS_TICKET_TTL_SECONDS = 60
IDLE_TIMEOUT_SECONDS = 900
MAX_SESSION_DURATION_SECONDS = 3600

# Active AsyncSSH connections keyed by session_uuid
_ACTIVE_CONNECTIONS: Dict[str, asyncssh.SSHClientConnection] = {}


class PinnedHostKeyClient(asyncssh.SSHClient):
    """AsyncSSH client that pins and verifies the server's SHA-256 host key during handshake."""

    def __init__(self, expected_fingerprint: str):
        self.expected_fingerprint = expected_fingerprint

    def validate_host_public_key(
        self, host: str, addr: str, port: int, key: asyncssh.SSHKey
    ) -> bool:
        presented = key.get_fingerprint("sha256")
        return secrets.compare_digest(presented, self.expected_fingerprint)


def _hash_ticket(ticket: str) -> str:
    return hashlib.sha256(ticket.encode("utf-8")).hexdigest()


def issue_ws_ticket_db(db: Session, sess: RemoteTerminalSession) -> str:
    """Issue a single-use, short-lived WebSocket ticket stored hashed in the database."""
    ticket = secrets.token_urlsafe(32)
    sess.ws_ticket_hash = _hash_ticket(ticket)
    sess.ws_ticket_expires_at = datetime.now(timezone.utc) + timedelta(
        seconds=WS_TICKET_TTL_SECONDS
    )
    db.commit()
    return ticket


def consume_ws_ticket_db(
    db: Session, session_uuid: str, ticket: str
) -> Optional[RemoteTerminalSession]:
    """Atomically validate and consume a single-use WebSocket ticket via conditional SQL UPDATE."""
    if not ticket:
        return None
    now = datetime.now(timezone.utc)
    ticket_hash = _hash_ticket(ticket)

    updated = (
        db.query(RemoteTerminalSession)
        .filter(
            RemoteTerminalSession.session_uuid == session_uuid,
            RemoteTerminalSession.status == "pending",
            RemoteTerminalSession.ws_ticket_hash == ticket_hash,
            RemoteTerminalSession.ws_ticket_expires_at >= now,
        )
        .update(
            {"ws_ticket_hash": None, "ws_ticket_expires_at": None},
            synchronize_session=False,
        )
    )
    db.commit()
    if updated != 1:
        return None

    return (
        db.query(RemoteTerminalSession)
        .filter(RemoteTerminalSession.session_uuid == session_uuid)
        .first()
    )


def enforce_session_limit(db: Session, user_id: int) -> None:
    active_count = (
        db.query(RemoteTerminalSession)
        .filter(
            RemoteTerminalSession.user_id == user_id,
            RemoteTerminalSession.status.in_(["pending", "active"]),
        )
        .count()
    )
    if active_count >= MAX_SESSIONS_PER_USER:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail=f"Maximum concurrent terminal sessions ({MAX_SESSIONS_PER_USER}) reached",
        )


def register_active_connection(session_uuid: str, conn: asyncssh.SSHClientConnection) -> None:
    _ACTIVE_CONNECTIONS[session_uuid] = conn


def unregister_active_connection(session_uuid: str) -> None:
    conn = _ACTIVE_CONNECTIONS.pop(session_uuid, None)
    if conn:
        conn.close()


async def fetch_ssh_fingerprint(ip_address: str, port: int = 22) -> str:
    key = await asyncssh.get_server_host_key(ip_address, port=port)
    if not key:
        raise HTTPException(status_code=502, detail="Could not retrieve SSH host key")
    return key.get_fingerprint("sha256")


def build_ssh_auth_kwargs(db: Session, profile_id: Optional[int], default_key_path) -> dict:
    """Build AsyncSSH authentication kwargs from an encrypted ConnectionProfile."""
    from app.models.models import ConnectionProfile
    from app.services.enterprise_service import decrypt_secret

    if not profile_id:
        return {"client_keys": [str(default_key_path)] if default_key_path.exists() else []}

    prof = db.query(ConnectionProfile).filter(ConnectionProfile.id == profile_id).first()
    if not prof:
        return {"client_keys": [str(default_key_path)] if default_key_path.exists() else []}

    if prof.auth_method == "password" and prof.encrypted_password:
        return {"password": decrypt_secret(prof.encrypted_password)}

    if prof.auth_method == "ssh_key" and prof.encrypted_private_key:
        pem = decrypt_secret(prof.encrypted_private_key)
        passphrase = decrypt_secret(prof.encrypted_passphrase) if prof.encrypted_passphrase else None
        key_obj = asyncssh.import_private_key(pem, passphrase=passphrase)
        return {"client_keys": [key_obj]}

    return {"client_keys": [str(default_key_path)] if default_key_path.exists() else []}
