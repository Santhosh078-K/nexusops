import secrets
import time
from dataclasses import dataclass
from typing import Dict, Optional

import asyncssh
from fastapi import HTTPException, status
from sqlalchemy.orm import Session

from app.models.models import RemoteTerminalSession, SshHostFingerprint

MAX_SESSIONS_PER_USER = 5
WS_TICKET_TTL_SECONDS = 60
IDLE_TIMEOUT_SECONDS = 900
MAX_SESSION_DURATION_SECONDS = 3600


@dataclass
class WsTicket:
    session_uuid: str
    user_id: int
    host_id: int
    ssh_username: str
    ssh_port: int
    expires_at: float


# Single-use, short-lived WebSocket tickets (never put long-lived JWT in WS URLs)
_WS_TICKETS: Dict[str, WsTicket] = {}
# Active AsyncSSH connections keyed by session_uuid
_ACTIVE_CONNECTIONS: Dict[str, asyncssh.SSHClientConnection] = {}


def issue_ws_ticket(
    session_uuid: str,
    user_id: int,
    host_id: int,
    ssh_username: str,
    ssh_port: int,
) -> str:
    ticket = secrets.token_urlsafe(32)
    _WS_TICKETS[ticket] = WsTicket(
        session_uuid=session_uuid,
        user_id=user_id,
        host_id=host_id,
        ssh_username=ssh_username,
        ssh_port=ssh_port,
        expires_at=time.monotonic() + WS_TICKET_TTL_SECONDS,
    )
    return ticket


def consume_ws_ticket(ticket: str, session_uuid: str) -> Optional[WsTicket]:
    data = _WS_TICKETS.pop(ticket, None)
    if not data:
        return None
    if time.monotonic() > data.expires_at:
        return None
    if data.session_uuid != session_uuid:
        return None
    return data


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


def verify_known_host_fingerprint(
    db: Session, host_id: int, presented_fp: str
) -> None:
    """Strictly verify presented SSH host-key fingerprint against approved DB record."""
    rec = db.query(SshHostFingerprint).filter(SshHostFingerprint.host_id == host_id).first()
    if not rec:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Unknown SSH host key. Administrator must verify and approve the host fingerprint first.",
        )
    if rec.fingerprint_sha256 != presented_fp:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="SSH host key mismatch! Possible MITM or host key change detected.",
        )
