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
    """Atomically validate and consume a single-use WebSocket ticket from the database."""
    if not ticket:
        return None
    sess = (
        db.query(RemoteTerminalSession)
        .filter(RemoteTerminalSession.session_uuid == session_uuid)
        .first()
    )
    if not sess or sess.status != "pending" or not sess.ws_ticket_hash:
        return None

    now = datetime.now(timezone.utc)
    exp = sess.ws_ticket_expires_at
    if exp is None:
        return None
    if exp.tzinfo is None:
        exp = exp.replace(tzinfo=timezone.utc)
    if now > exp:
        sess.ws_ticket_hash = None
        db.commit()
        return None

    if not secrets.compare_digest(sess.ws_ticket_hash, _hash_ticket(ticket)):
        return None

    # Single-use: clear ticket hash immediately
    sess.ws_ticket_hash = None
    sess.ws_ticket_expires_at = None
    db.commit()
    return sess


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
