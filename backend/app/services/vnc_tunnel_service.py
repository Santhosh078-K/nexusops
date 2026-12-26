import asyncio
import ipaddress
import json
import re
import subprocess
import uuid
from datetime import datetime, timezone
from typing import Dict, Optional, Tuple

import asyncssh
from fastapi import HTTPException, status
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.database import SessionLocal
from app.models.models import (
    AuditLog,
    ConnectionProfile,
    InventoryHost,
    SshHostFingerprint,
    VncSession,
)
from app.services.guacamole_service import (
    retry_pending_guacamole_revocations,
    revoke_guacamole_token,
)
from app.services.onboarding_service import SSH_KEY_DIR
from app.services.software_service import redact_secrets
from app.services.terminal_service import (
    PinnedHostKeyClient,
    build_ssh_auth_kwargs,
    classify_ssh_error,
)

_DEFAULT_KEY_PATH = SSH_KEY_DIR / "nexusops_ed25519"
_RFB_BANNER_RE = re.compile(r"^RFB (\d{3}\.\d{3})")

# Active backend-managed VNC SSH tunnels keyed by session_uuid.
_ACTIVE_VNC_TUNNELS: Dict[str, dict] = {}


def _detect_guacd_bridge_gateway(container_name: str) -> Optional[str]:
    """Detect the Docker bridge gateway IP reachable from the guacd container."""
    name = (container_name or "").strip()
    if not name or not re.match(r"^[A-Za-z0-9._-]+$", name):
        return None
    try:
        proc = subprocess.run(
            ["docker", "inspect", name, "--format", "{{json .NetworkSettings.Networks}}"],
            capture_output=True,
            text=True,
            timeout=3,
            shell=False,
        )
        if proc.returncode != 0 or not proc.stdout.strip():
            return None
        nets = json.loads(proc.stdout)
        if not isinstance(nets, dict):
            return None
        for net_info in nets.values():
            if not isinstance(net_info, dict):
                continue
            gw = str(net_info.get("Gateway") or "").strip()
            if gw:
                ip_obj = ipaddress.ip_address(gw)
                if not ip_obj.is_unspecified and not ip_obj.is_multicast:
                    return gw
    except (OSError, ValueError, subprocess.TimeoutExpired):
        return None
    return None


def resolve_guacd_tunnel_endpoints() -> Tuple[str, str]:
    """Return (bind_host, guacd_target_host) without ever exposing tunnels on 0.0.0.0/::."""
    settings = get_settings()
    explicit_bind = settings.GUACAMOLE_TUNNEL_BIND_HOST.strip()
    explicit_target = settings.GUACAMOLE_TUNNEL_TARGET_HOST.strip()

    if explicit_bind:
        try:
            ip_obj = ipaddress.ip_address(explicit_bind)
            if ip_obj.is_unspecified or ip_obj.is_multicast:
                raise HTTPException(
                    status_code=500,
                    detail="GUACAMOLE_TUNNEL_BIND_HOST cannot be an unspecified (0.0.0.0/::) or multicast address.",
                )
        except ValueError:
            if explicit_bind.lower() != "localhost":
                raise HTTPException(
                    status_code=500,
                    detail="GUACAMOLE_TUNNEL_BIND_HOST must be a specific IP address or localhost.",
                )
        return explicit_bind, (explicit_target or explicit_bind)

    gw = _detect_guacd_bridge_gateway(settings.GUACAMOLE_GUACD_CONTAINER)
    if gw:
        return gw, (explicit_target or gw)

    return "127.0.0.1", (explicit_target or "127.0.0.1")


def get_active_vnc_tunnel_info(session_uuid: str) -> Optional[dict]:
    entry = _ACTIVE_VNC_TUNNELS.get(session_uuid)
    if not entry:
        return None
    return {
        "tunnel_id": entry["tunnel_id"],
        "bind_host": entry["bind_host"],
        "guacd_target_host": entry["guacd_target_host"],
        "local_port": entry["local_port"],
        "ssh_profile_id": entry["ssh_profile_id"],
        "started_at": entry["started_at"].isoformat(),
    }


def _resolve_ssh_profile_and_pin(
    db: Session, ssh_profile_id: int, owner_id: int
) -> tuple[ConnectionProfile, InventoryHost, SshHostFingerprint]:
    prof = db.query(ConnectionProfile).filter(ConnectionProfile.id == ssh_profile_id).first()
    if not prof:
        raise HTTPException(status_code=404, detail="Selected SSH tunnel profile not found.")
    if prof.created_by is not None and prof.created_by != owner_id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Not authorized to use this SSH tunnel profile.",
        )
    host = db.query(InventoryHost).filter(InventoryHost.id == prof.host_id).first()
    if not host or host.connection_type != "ssh":
        raise HTTPException(
            status_code=404,
            detail="Active SSH inventory host for tunnel profile not found.",
        )
    if not host.is_active:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=(
                f"SSH tunnel profile '{prof.name}' references deactivated host "
                f"'{host.hostname}' ({host.ip_address}). Reactivate '{host.hostname}' in "
                "Inventory or select an SSH tunnel profile for an active host."
            ),
        )
    fp = db.query(SshHostFingerprint).filter(SshHostFingerprint.host_id == host.id).first()
    if not fp:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=(
                f"SSH host key fingerprint for '{host.hostname}' ({host.ip_address}) is not pinned. "
                "Verify and approve the fingerprint in SSH Connections before tunneling VNC."
            ),
        )
    return prof, host, fp


async def probe_vnc_rfb_over_ssh_tunnel(
    db: Session,
    *,
    ssh_profile_id: int,
    owner_id: int,
    remote_vnc_host: str,
    remote_vnc_port: int,
    timeout_seconds: int = 15,
) -> dict:
    """Open a temporary verified SSH tunnel to verify a localhost-bound VNC RFB banner."""
    prof, host, fp = _resolve_ssh_profile_and_pin(db, ssh_profile_id, owner_id)
    auth_kwargs = build_ssh_auth_kwargs(db, prof.id, _DEFAULT_KEY_PATH)
    timeout = max(3, min(30, int(timeout_seconds)))

    try:
        async with asyncssh.connect(
            host.ip_address,
            port=prof.ssh_port,
            username=prof.ssh_username,
            client_factory=lambda: PinnedHostKeyClient(fp.fingerprint_sha256),
            login_timeout=timeout,
            **auth_kwargs,
        ) as conn:
            try:
                reader, writer = await asyncio.wait_for(
                    conn.open_connection(remote_vnc_host, remote_vnc_port),
                    timeout=min(10, timeout),
                )
            except (OSError, asyncssh.ChannelOpenError, asyncio.TimeoutError) as exc:
                raise HTTPException(
                    status_code=502,
                    detail=(
                        f"SSH connected to {host.ip_address}:{prof.ssh_port}, but VNC target "
                        f"{remote_vnc_host}:{remote_vnc_port} refused or timed out ({type(exc).__name__})."
                    ),
                )
            try:
                banner = await asyncio.wait_for(reader.read(12), timeout=3)
            except (asyncio.TimeoutError, OSError):
                banner = b""
            finally:
                writer.close()

            decoded = banner.decode("ascii", errors="ignore").strip()
            match = _RFB_BANNER_RE.match(decoded)
            if match:
                ver = match.group(1)
                return {
                    "reachable": True,
                    "tcp_reachable": True,
                    "ssh_connected": True,
                    "rfb_detected": True,
                    "rfb_version": ver,
                    "vnc_auth_verified": False,
                    "check_level": "ssh_tunnel_rfb_banner",
                    "message": (
                        f"SSH tunnel to {host.ip_address}:{prof.ssh_port} succeeded and detected RFB {ver} "
                        f"on {remote_vnc_host}:{remote_vnc_port}. VNC password login is NOT verified until Connect."
                    ),
                }
            return {
                "reachable": True,
                "tcp_reachable": True,
                "ssh_connected": True,
                "rfb_detected": False,
                "rfb_version": None,
                "vnc_auth_verified": False,
                "check_level": "tcp_only",
                "message": (
                    f"SSH tunnel reached {remote_vnc_host}:{remote_vnc_port}, but no valid RFB banner was returned."
                ),
            }
    except HTTPException:
        raise
    except Exception as exc:
        code, msg = classify_ssh_error(exc, "SSH tunnel probe")
        raise HTTPException(status_code=code, detail=msg)


async def _close_tunnel_resources(entry: dict) -> None:
    watcher: Optional[asyncio.Task] = entry.get("watcher")
    if watcher and not watcher.done() and watcher is not asyncio.current_task():
        watcher.cancel()
        try:
            await watcher
        except (asyncio.CancelledError, Exception):
            pass

    listener = entry.get("listener")
    if listener is not None:
        try:
            listener.close()
            await asyncio.wait_for(listener.wait_closed(), timeout=3)
        except Exception:
            pass

    conn = entry.get("conn")
    if conn is not None:
        try:
            conn.close()
            await asyncio.wait_for(conn.wait_closed(), timeout=3)
        except Exception:
            pass


async def _watch_vnc_tunnel(session_uuid: str, conn: asyncssh.SSHClientConnection, max_seconds: int) -> None:
    """Close tunnel, revoke Guacamole token, and update DB if SSH drops or max TTL elapses."""
    reason = "SSH tunnel closed unexpectedly"
    try:
        try:
            await asyncio.wait_for(conn.wait_closed(), timeout=max_seconds)
        except asyncio.TimeoutError:
            reason = f"Session exceeded maximum duration ({max_seconds}s)"
    except asyncio.CancelledError:
        return

    entry = _ACTIVE_VNC_TUNNELS.pop(session_uuid, None)
    if entry:
        await _close_tunnel_resources(entry)

    await revoke_guacamole_token(session_uuid)

    db = SessionLocal()
    try:
        sess = db.query(VncSession).filter(VncSession.session_uuid == session_uuid).first()
        if sess and sess.status == "active":
            sess.status = "closed"
            sess.ended_at = datetime.now(timezone.utc)
            sess.close_reason = reason
            sess.tunnel_id = None
            sess.tunnel_local_port = None
            db.add(
                AuditLog(
                    user_id=sess.user_id,
                    action="VNC_TUNNEL_TERMINATED",
                    target=session_uuid,
                    details=redact_secrets(reason),
                )
            )
            db.commit()
    except Exception:
        db.rollback()
    finally:
        db.close()


async def open_vnc_ssh_tunnel(
    db: Session,
    *,
    ssh_profile_id: int,
    owner_id: int,
    remote_vnc_host: str,
    remote_vnc_port: int,
    session_uuid: str,
    timeout_seconds: int = 15,
) -> dict:
    """Establish a pinned SSH local-forward tunnel reachable by guacd and verify RFB banner."""
    prof, host, fp = _resolve_ssh_profile_and_pin(db, ssh_profile_id, owner_id)
    auth_kwargs = build_ssh_auth_kwargs(db, prof.id, _DEFAULT_KEY_PATH)
    bind_host, guacd_target_host = resolve_guacd_tunnel_endpoints()
    timeout = max(3, min(30, int(timeout_seconds)))

    conn: Optional[asyncssh.SSHClientConnection] = None
    listener: Optional[asyncssh.SSHListener] = None
    try:
        conn = await asyncssh.connect(
            host.ip_address,
            port=prof.ssh_port,
            username=prof.ssh_username,
            client_factory=lambda: PinnedHostKeyClient(fp.fingerprint_sha256),
            login_timeout=timeout,
            keepalive_interval=30,
            keepalive_count_max=3,
            **auth_kwargs,
        )

        # Verify remote localhost-bound VNC service responds with an RFB greeting first.
        try:
            reader, writer = await asyncio.wait_for(
                conn.open_connection(remote_vnc_host, remote_vnc_port),
                timeout=min(10, timeout),
            )
            banner = await asyncio.wait_for(reader.read(12), timeout=3)
            writer.close()
        except (OSError, asyncssh.ChannelOpenError, asyncio.TimeoutError) as exc:
            raise HTTPException(
                status_code=502,
                detail=(
                    f"SSH tunnel connected to {host.ip_address}:{prof.ssh_port}, but VNC at "
                    f"{remote_vnc_host}:{remote_vnc_port} is not reachable ({type(exc).__name__})."
                ),
            )

        decoded = banner.decode("ascii", errors="ignore").strip()
        if not _RFB_BANNER_RE.match(decoded):
            raise HTTPException(
                status_code=502,
                detail=(
                    f"SSH tunnel reached {remote_vnc_host}:{remote_vnc_port}, but service did not "
                    "send a valid VNC RFB greeting."
                ),
            )

        listener = await conn.forward_local_port(
            bind_host, 0, remote_vnc_host, remote_vnc_port
        )
        local_port = listener.get_port()
        tunnel_id = str(uuid.uuid4())
        max_seconds = max(60, int(get_settings().VNC_SESSION_MAX_SECONDS))

        entry = {
            "tunnel_id": tunnel_id,
            "conn": conn,
            "listener": listener,
            "bind_host": bind_host,
            "guacd_target_host": guacd_target_host,
            "local_port": local_port,
            "ssh_profile_id": prof.id,
            "started_at": datetime.now(timezone.utc),
            "watcher": None,
        }
        _ACTIVE_VNC_TUNNELS[session_uuid] = entry
        entry["watcher"] = asyncio.create_task(
            _watch_vnc_tunnel(session_uuid, conn, max_seconds)
        )
        return {
            "tunnel_id": tunnel_id,
            "bind_host": bind_host,
            "guacd_target_host": guacd_target_host,
            "local_port": local_port,
            "ssh_host": f"{prof.ssh_username}@{host.ip_address}:{prof.ssh_port}",
            "rfb_version": _RFB_BANNER_RE.match(decoded).group(1),
        }
    except HTTPException:
        if listener is not None:
            try:
                listener.close()
            except Exception:
                pass
        if conn is not None:
            try:
                conn.close()
            except Exception:
                pass
        raise
    except Exception as exc:
        if listener is not None:
            try:
                listener.close()
            except Exception:
                pass
        if conn is not None:
            try:
                conn.close()
            except Exception:
                pass
        code, msg = classify_ssh_error(exc, "SSH tunnel")
        raise HTTPException(status_code=code, detail=msg)


async def close_vnc_ssh_tunnel(session_uuid: str) -> bool:
    """Tear down an active VNC SSH tunnel and its underlying SSH connection."""
    entry = _ACTIVE_VNC_TUNNELS.pop(session_uuid, None)
    if not entry:
        return False
    await _close_tunnel_resources(entry)
    return True


async def close_all_vnc_ssh_tunnels() -> None:
    for session_uuid in list(_ACTIVE_VNC_TUNNELS.keys()):
        await close_vnc_ssh_tunnel(session_uuid)


async def reap_abandoned_vnc_sessions(db: Session) -> int:
    """Close active VNC sessions whose managed SSH tunnel died or exceeded max TTL."""
    await retry_pending_guacamole_revocations()
    now = datetime.now(timezone.utc)
    max_seconds = max(60, int(get_settings().VNC_SESSION_MAX_SECONDS))
    active_rows = db.query(VncSession).filter(VncSession.status == "active").all()
    closed = 0
    for sess in active_rows:
        started = sess.started_at
        if started and started.tzinfo is None:
            started = started.replace(tzinfo=timezone.utc)
        expired = bool(started and (now - started).total_seconds() > max_seconds)
        tunnel_missing = bool(sess.tunnel_id and sess.session_uuid not in _ACTIVE_VNC_TUNNELS)

        if expired or tunnel_missing:
            await close_vnc_ssh_tunnel(sess.session_uuid)
            await revoke_guacamole_token(sess.session_uuid)
            sess.status = "closed"
            sess.ended_at = now
            sess.tunnel_id = None
            sess.tunnel_local_port = None
            sess.close_reason = (
                "Expired abandoned VNC session"
                if expired
                else "Managed SSH tunnel no longer active"
            )
            closed += 1
    if closed:
        db.commit()
    return closed
