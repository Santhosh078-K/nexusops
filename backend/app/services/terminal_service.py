import asyncio
import hashlib
import inspect
import json
import posixpath
import re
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
    RdpSession,
    RemoteTerminalSession,
    SshHostFingerprint,
    SshTunnelProfile,
    User,
    VncSession,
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
                        if inspect.iscoroutine(res):
                            res.close()
            except Exception:
                pass
    return info


async def stop_active_tunnel_async(tunnel_id: str) -> Optional[dict]:
    """Stop an active SSH tunnel and cleanly await async listener shutdown."""
    import logging

    info = _ACTIVE_TUNNELS.pop(tunnel_id, None)
    if not info:
        return None
    for resource_key in ("listener", "conn"):
        resource = info.get(resource_key)
        if resource is not None:
            try:
                res = resource.close()
                if inspect.isawaitable(res):
                    await res
            except Exception as exc:
                logging.getLogger("nexusops.terminal").warning(
                    "Failed closing SSH tunnel %s resource '%s': %s",
                    tunnel_id,
                    resource_key,
                    type(exc).__name__,
                )
    return info


def close_all_active_tunnels() -> None:
    for tunnel_id in list(_ACTIVE_TUNNELS.keys()):
        stop_active_tunnel(tunnel_id)


async def close_all_active_tunnels_async() -> None:
    for tunnel_id in list(_ACTIVE_TUNNELS.keys()):
        await stop_active_tunnel_async(tunnel_id)


def parse_resize_message(msg: str) -> Optional[tuple[int, int]]:
    """Strictly parse a terminal resize control message.

    Only accepts a JSON object whose sole top-level key is "resize" containing
    integer "cols" and "rows", e.g. {"resize":{"cols":120,"rows":32}}.
    Returns None for all regular shell input so JSON typed by the user is never swallowed.
    """
    if not msg or not msg.startswith("{") or len(msg) > 128:
        return None
    try:
        parsed = json.loads(msg)
    except (ValueError, TypeError):
        return None
    if not isinstance(parsed, dict) or set(parsed.keys()) != {"resize"}:
        return None
    resize_obj = parsed.get("resize")
    if not isinstance(resize_obj, dict) or set(resize_obj.keys()) != {"cols", "rows"}:
        return None
    cols = resize_obj.get("cols")
    rows = resize_obj.get("rows")
    if (
        isinstance(cols, bool)
        or isinstance(rows, bool)
        or not isinstance(cols, int)
        or not isinstance(rows, int)
    ):
        return None
    return max(20, min(400, cols)), max(5, min(200, rows))


def sanitize_sftp_filename(filename: str) -> str:
    """Sanitize a filename for HTTP Content-Disposition headers."""
    cleaned = re.sub(r'[\r\n"\\/:*?<>|]+', "_", (filename or "download.bin").strip())
    return cleaned[:180] or "download.bin"


def classify_ssh_error(exc: Exception, operation: str = "SSH") -> tuple[int, str]:
    """Map AsyncSSH / SFTP exceptions to sanitized HTTP status codes and messages."""
    if isinstance(exc, asyncssh.HostKeyNotVerifiable):
        return 502, "SSH host key verification failed (key mismatch or changed)."
    if isinstance(exc, asyncssh.PermissionDenied):
        return 502, "SSH authentication failed (check username and saved credentials)."
    if isinstance(exc, asyncssh.SFTPPermissionDenied):
        return 403, f"{operation} denied by remote server permissions."
    if isinstance(exc, asyncssh.SFTPNoSuchFile):
        return 404, "Remote file or directory does not exist."
    if isinstance(exc, asyncssh.SFTPError):
        return 502, f"{operation} error reported by remote SFTP server."
    if isinstance(exc, (TimeoutError, asyncio.TimeoutError)):
        return 502, "Connection to remote SSH host timed out."
    if isinstance(exc, OSError):
        return 502, "Unable to reach remote SSH host."
    return 502, f"{operation} operation failed."


def recover_stale_remote_access_state(db: Session) -> dict:
    """Clean up orphaned in-flight sessions and active tunnels after server restart."""
    now = datetime.now(timezone.utc)
    stale_terms = (
        db.query(RemoteTerminalSession)
        .filter(RemoteTerminalSession.status.in_(["pending", "active"]))
        .update(
            {
                "status": "failed",
                "ws_ticket_hash": None,
                "ws_ticket_expires_at": None,
                "ended_at": now,
                "close_reason": "Recovered stale session after server restart",
            },
            synchronize_session=False,
        )
    )
    stale_tunnels = (
        db.query(SshTunnelProfile)
        .filter(SshTunnelProfile.status == "active")
        .update(
            {
                "status": "stopped",
                "active_tunnel_id": None,
                "last_error": "Stopped during server restart",
            },
            synchronize_session=False,
        )
    )
    stale_rdp = (
        db.query(RdpSession)
        .filter(RdpSession.status == "active")
        .update(
            {
                "status": "closed",
                "ended_at": now,
                "close_reason": "Closed during server restart",
            },
            synchronize_session=False,
        )
    )
    stale_vnc = (
        db.query(VncSession)
        .filter(VncSession.status == "active")
        .update(
            {
                "status": "closed",
                "tunnel_id": None,
                "tunnel_bind_host": None,
                "tunnel_local_port": None,
                "ended_at": now,
                "close_reason": "Closed during server restart",
            },
            synchronize_session=False,
        )
    )
    if stale_terms or stale_tunnels or stale_rdp or stale_vnc:
        db.commit()
    return {
        "terminal_sessions": stale_terms,
        "tunnel_profiles": stale_tunnels,
        "rdp_sessions": stale_rdp,
        "vnc_sessions": stale_vnc,
    }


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
