import hashlib
import posixpath
import secrets
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Dict, Optional
from urllib.parse import unquote

import asyncssh
from fastapi import HTTPException, status
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.models.models import (
    ConnectionProfile,
    RemoteTerminalSession,
    SshHostFingerprint,
    User,
)
from app.services.enterprise_service import CredentialEncryptionError, decrypt_secret

MAX_SESSIONS_PER_USER = 5
WS_TICKET_TTL_SECONDS = 60
IDLE_TIMEOUT_SECONDS = 900
MAX_SESSION_DURATION_SECONDS = 3600
PROTECTED_DELETE_PATHS = {
    "/",
    "/bin",
    "/boot",
    "/dev",
    "/etc",
    "/home",
    "/lib",
    "/lib64",
    "/opt",
    "/proc",
    "/root",
    "/run",
    "/sbin",
    "/sys",
    "/usr",
    "/var",
}

# Active AsyncSSH connections keyed by session_uuid
_ACTIVE_CONNECTIONS: Dict[str, asyncssh.SSHClientConnection] = {}
# Active SSH tunnels keyed by tunnel_id
_ACTIVE_TUNNELS: Dict[str, dict] = {}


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

    sess = (
        db.query(RemoteTerminalSession)
        .filter(RemoteTerminalSession.session_uuid == session_uuid)
        .first()
    )
    if not sess:
        return None

    # Verify session owner is still active and authorized
    owner = db.query(User).filter(User.id == sess.user_id).first()
    if not owner or not owner.is_active or owner.role != "administrator":
        sess.status = "failed"
        sess.ended_at = now
        sess.close_reason = "User unauthorized or inactive"
        db.commit()
        return None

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
        try:
            conn.close()
        except Exception:
            pass


def close_all_active_connections() -> None:
    for session_uuid in list(_ACTIVE_CONNECTIONS.keys()):
        unregister_active_connection(session_uuid)


def register_active_tunnel(tunnel_id: str, info: dict) -> None:
    _ACTIVE_TUNNELS[tunnel_id] = info


def get_active_tunnels() -> Dict[str, dict]:
    return dict(_ACTIVE_TUNNELS)


def stop_active_tunnel(tunnel_id: str) -> Optional[dict]:
    import asyncio
    import inspect

    info = _ACTIVE_TUNNELS.pop(tunnel_id, None)
    if not info:
        return None
    for resource_key in ("listener", "conn"):
        resource = info.get(resource_key)
        if resource is not None:
            try:
                res = resource.close()
                if inspect.isawaitable(res):
                    try:
                        loop = asyncio.get_running_loop()
                        loop.create_task(res)
                    except RuntimeError:
                        res.close()
            except Exception:
                pass
    return info


def close_all_active_tunnels() -> None:
    for tunnel_id in list(_ACTIVE_TUNNELS.keys()):
        stop_active_tunnel(tunnel_id)


async def fetch_ssh_fingerprint(ip_address: str, port: int = 22) -> str:
    key = await asyncssh.get_server_host_key(ip_address, port=port)
    if not key:
        raise HTTPException(status_code=502, detail="Could not retrieve SSH host key")
    return key.get_fingerprint("sha256")


def build_ssh_auth_kwargs(
    db: Session,
    profile_id: Optional[int],
    default_key_path: Path,
) -> dict:
    """Build AsyncSSH authentication kwargs.

    FAIL-CLOSED semantics:
    - When profile_id is supplied, the profile's declared auth_method and encrypted
      credentials MUST be present and valid. Never silently fall back to the
      global control-node SSH key.
    - When profile_id is None, the control-node default SSH key must exist.
    """
    if profile_id is None:
        if not default_key_path.exists():
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Control-node SSH key is not configured. Select a saved profile with credentials.",
            )
        return {"client_keys": [str(default_key_path)], "preferred_auth": "publickey"}

    prof = db.query(ConnectionProfile).filter(ConnectionProfile.id == profile_id).first()
    if not prof:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Saved SSH connection profile not found.",
        )

    if prof.auth_method == "password":
        if not prof.encrypted_password:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Profile uses password authentication, but no password is saved.",
            )
        try:
            password = decrypt_secret(prof.encrypted_password)
        except CredentialEncryptionError:
            raise HTTPException(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                detail="Failed to decrypt saved SSH password. Verify CREDENTIAL_ENCRYPTION_KEY.",
            )
        return {
            "password": password,
            "client_keys": None,
            "preferred_auth": "password,keyboard-interactive",
        }

    if prof.auth_method == "ssh_key":
        if not prof.encrypted_private_key:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Profile uses private-key authentication, but no private key is saved.",
            )
        try:
            pem = decrypt_secret(prof.encrypted_private_key)
            passphrase = (
                decrypt_secret(prof.encrypted_passphrase)
                if prof.encrypted_passphrase
                else None
            )
        except CredentialEncryptionError:
            raise HTTPException(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                detail="Failed to decrypt saved SSH key or passphrase. Verify CREDENTIAL_ENCRYPTION_KEY.",
            )
        try:
            key_obj = asyncssh.import_private_key(pem, passphrase=passphrase)
        except (asyncssh.KeyImportError, ValueError, TypeError):
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Invalid SSH private key or incorrect passphrase.",
            )
        return {
            "client_keys": [key_obj],
            "password": None,
            "preferred_auth": "publickey",
        }

    raise HTTPException(
        status_code=status.HTTP_400_BAD_REQUEST,
        detail=f"Unsupported authentication method: {prof.auth_method}",
    )


def validate_remote_path(path: str) -> str:
    """Reject traversal, null bytes, and backslashes in remote POSIX SFTP paths."""
    raw = unquote(path or "").strip()
    if not raw:
        raise HTTPException(status_code=400, detail="Remote path is required")
    if "\x00" in raw or "\\" in raw:
        raise HTTPException(status_code=400, detail="Invalid characters in remote path")
    if ".." in raw.split("/"):
        raise HTTPException(status_code=400, detail="Path traversal ('..') is not permitted")
    normalized = posixpath.normpath(raw)
    if not normalized.startswith("/"):
        raise HTTPException(status_code=400, detail="Remote path must be absolute (start with '/')")
    return normalized


def validate_tunnel_config(
    tunnel_type: str,
    bind_address: str,
    listen_port: int,
    target_host: Optional[str],
    target_port: Optional[int],
) -> None:
    """Enforce safe SSH tunnel bind addresses, ports, and optional target allowlist."""
    if bind_address not in {"127.0.0.1", "localhost"}:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Unrestricted bind_address is forbidden; bind to 127.0.0.1 or localhost only.",
        )
    if listen_port < 1024 or listen_port > 65535:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="listen_port must be between 1024 and 65535.",
        )

    if tunnel_type in {"local", "remote"}:
        if not target_host or not target_host.strip():
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="target_host is required for local/remote port forwarding.",
            )
        if not target_port or target_port < 1 or target_port > 65535:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Valid target_port (1-65535) is required for local/remote port forwarding.",
            )

        settings = get_settings()
        allowlist_raw = settings.SSH_TUNNEL_ALLOWED_TARGETS.strip()
        if allowlist_raw:
            allowed = {item.strip().lower() for item in allowlist_raw.split(",") if item.strip()}
            th = target_host.strip().lower()
            if th not in allowed and f"{th}:{target_port}" not in allowed:
                raise HTTPException(
                    status_code=status.HTTP_403_FORBIDDEN,
                    detail=f"Tunnel destination '{target_host}:{target_port}' is not in SSH_TUNNEL_ALLOWED_TARGETS.",
                )
