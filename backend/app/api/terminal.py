import asyncio
import errno
import json
import os
import posixpath
import subprocess
import tempfile
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

import asyncssh
from fastapi import (
    APIRouter,
    Depends,
    File,
    HTTPException,
    Query,
    UploadFile,
    WebSocket,
    WebSocketDisconnect,
    status,
)
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.database import SessionLocal, get_db
from app.core.deps import require_admin
from app.models.models import (
    AuditLog,
    ConnectionProfile,
    InventoryHost,
    RemoteTerminalSession,
    SftpTransferLog,
    SshHostFingerprint,
    SshTunnelProfile,
    User,
)
from app.services.enterprise_service import CredentialEncryptionError, encrypt_secret
from app.services.onboarding_service import SSH_KEY_DIR
from app.services.software_service import redact_secrets
from app.services.terminal_service import (
    IDLE_TIMEOUT_SECONDS,
    MAX_SESSION_DURATION_SECONDS,
    PROTECTED_DELETE_PATHS,
    PinnedHostKeyClient,
    build_ssh_auth_kwargs,
    classify_ssh_error,
    consume_ws_ticket_db,
    enforce_session_limit,
    fetch_ssh_fingerprint,
    get_active_tunnels,
    issue_ws_ticket_db,
    parse_resize_message,
    register_active_connection,
    register_active_tunnel,
    sanitize_sftp_filename,
    stop_active_tunnel_async,
    unregister_active_connection,
    validate_remote_path,
    validate_tunnel_config,
)

settings = get_settings()
router = APIRouter(tags=["Remote Access (SSH, SFTP, Tunnels, WinRM)"])

_DEFAULT_KEY_PATH = SSH_KEY_DIR / "nexusops_ed25519"


def _audit(db: Session, user_id: Optional[int], action: str, target: str, details: str) -> None:
    db.add(AuditLog(user_id=user_id, action=action, target=target, details=redact_secrets(details)))


def _log_sftp(
    db: Session,
    host_id: int,
    user_id: int,
    profile_id: Optional[int],
    operation: str,
    remote_path: str,
    size_bytes: int,
    op_status: str,
    error_message: Optional[str] = None,
) -> None:
    db.add(
        SftpTransferLog(
            host_id=host_id,
            user_id=user_id,
            profile_id=profile_id,
            operation=operation,
            remote_path=remote_path,
            size_bytes=size_bytes,
            status=op_status,
            error_message=redact_secrets(error_message) if error_message else None,
        )
    )


def _get_owned_profile(db: Session, profile_id: int, user: User) -> ConnectionProfile:
    prof = db.query(ConnectionProfile).filter(ConnectionProfile.id == profile_id).first()
    if not prof:
        raise HTTPException(status_code=404, detail="Connection profile not found")
    if prof.created_by is not None and prof.created_by != user.id:
        raise HTTPException(status_code=403, detail="Not authorized to access this connection profile")
    return prof


def _serialize_profile(p: ConnectionProfile, host_map: dict[int, InventoryHost], fp_ids: set[int]) -> dict:
    host = host_map.get(p.host_id)
    return {
        "id": p.id,
        "name": p.name,
        "host_id": p.host_id,
        "hostname": host.hostname if host else None,
        "ip_address": host.ip_address if host else None,
        "host_status": host.status if host else "unknown",
        "host_active": bool(host.is_active) if host else False,
        "fingerprint_verified": p.host_id in fp_ids,
        "ssh_username": p.ssh_username,
        "ssh_port": p.ssh_port,
        "auth_method": p.auth_method,
        "font_size": p.font_size,
        "is_favorite": p.is_favorite,
        "description": p.description,
        "tags": p.tags,
        "has_password": bool(p.encrypted_password),
        "has_private_key": bool(p.encrypted_private_key),
        "has_passphrase": bool(p.encrypted_passphrase),
        "last_connected_at": p.last_connected_at.isoformat() if p.last_connected_at else None,
        "created_by": p.created_by,
        "created_at": p.created_at.isoformat() if p.created_at else None,
    }


def _require_verified_linux_host(db: Session, host_id: int) -> tuple[InventoryHost, SshHostFingerprint]:
    host = db.query(InventoryHost).filter(InventoryHost.id == host_id).first()
    if not host or host.connection_type != "ssh":
        raise HTTPException(status_code=404, detail="Linux SSH inventory host not found")
    fp = db.query(SshHostFingerprint).filter(SshHostFingerprint.host_id == host.id).first()
    if not fp:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Host SSH fingerprint is not verified. Approve host key before connecting.",
        )
    return host, fp


def _resolve_connect_target(
    db: Session,
    host_id: int,
    profile_id: Optional[int],
    ssh_username: str,
    ssh_port: int,
    admin: User,
) -> tuple[InventoryHost, SshHostFingerprint, str, int, dict]:
    if profile_id is not None:
        prof = _get_owned_profile(db, profile_id, admin)
        if prof.host_id != host_id:
            raise HTTPException(status_code=400, detail="profile_id does not match host_id")
        host, fp = _require_verified_linux_host(db, prof.host_id)
        auth_kwargs = build_ssh_auth_kwargs(db, prof.id, _DEFAULT_KEY_PATH)
        return host, fp, prof.ssh_username, prof.ssh_port, auth_kwargs

    host, fp = _require_verified_linux_host(db, host_id)
    auth_kwargs = build_ssh_auth_kwargs(db, None, _DEFAULT_KEY_PATH)
    return host, fp, ssh_username, ssh_port, auth_kwargs


# ---------------------------------------------------------------------------
# Linux Hosts & SSH Host-Key Fingerprints
# ---------------------------------------------------------------------------

class ApproveFingerprintIn(BaseModel):
    port: int = Field(default=22, ge=1, le=65535)
    expected_fingerprint: str = Field(..., min_length=10, max_length=128)
    confirmed: bool = False
    rotate: bool = False


class CreateSessionIn(BaseModel):
    host_id: int
    ssh_username: str = Field(..., min_length=1, max_length=128)
    ssh_port: int = Field(default=22, ge=1, le=65535)
    profile_id: Optional[int] = None


@router.get("/api/terminal/health")
def get_remote_access_health(db: Session = Depends(get_db), admin: User = Depends(require_admin)):
    total_linux = db.query(InventoryHost).filter(InventoryHost.connection_type == "ssh").count()
    verified_linux = (
        db.query(SshHostFingerprint)
        .join(InventoryHost, InventoryHost.id == SshHostFingerprint.host_id)
        .filter(InventoryHost.connection_type == "ssh")
        .count()
    )
    active_terminals = (
        db.query(RemoteTerminalSession)
        .filter(
            RemoteTerminalSession.user_id == admin.id,
            RemoteTerminalSession.status.in_(["pending", "active"]),
        )
        .count()
    )
    active_tunnels = sum(
        1 for t in get_active_tunnels().values() if t.get("owner_id") == admin.id
    )
    return {
        "status": "ok",
        "total_linux_hosts": total_linux,
        "verified_linux_hosts": verified_linux,
        "active_terminals": active_terminals,
        "active_tunnels": active_tunnels,
    }


@router.get("/api/terminal/hosts")
def list_linux_terminal_hosts(db: Session = Depends(get_db), _: User = Depends(require_admin)):
    hosts = db.query(InventoryHost).filter(InventoryHost.connection_type == "ssh").order_by(InventoryHost.hostname.asc()).all()
    fps = {f.host_id: f for f in db.query(SshHostFingerprint).all()}
    return [
        {
            "id": h.id,
            "hostname": h.hostname,
            "ip_address": h.ip_address,
            "operating_system": h.operating_system,
            "status": h.status,
            "fingerprint_verified": h.id in fps,
            "fingerprint_sha256": fps[h.id].fingerprint_sha256 if h.id in fps else None,
            "fingerprint_port": fps[h.id].port if h.id in fps else None,
            "fingerprint_approved_at": fps[h.id].approved_at.isoformat() if h.id in fps and fps[h.id].approved_at else None,
        }
        for h in hosts
    ]


@router.get("/api/terminal/hosts/{host_id}/fingerprint/inspect")
async def inspect_host_fingerprint(
    host_id: int,
    port: int = Query(default=22, ge=1, le=65535),
    db: Session = Depends(get_db),
    _: User = Depends(require_admin),
):
    host = db.query(InventoryHost).filter(InventoryHost.id == host_id).first()
    if not host or host.connection_type != "ssh":
        raise HTTPException(status_code=404, detail="Linux SSH inventory host not found")
    fp = await fetch_ssh_fingerprint(host.ip_address, port)
    return {"host_id": host.id, "hostname": host.hostname, "port": port, "fingerprint_sha256": fp}


@router.post("/api/terminal/hosts/{host_id}/fingerprint/approve")
async def approve_host_fingerprint(
    host_id: int,
    payload: ApproveFingerprintIn,
    db: Session = Depends(get_db),
    admin: User = Depends(require_admin),
):
    if not payload.confirmed:
        raise HTTPException(status_code=400, detail="Explicit administrator confirmation is required")
    host = db.query(InventoryHost).filter(InventoryHost.id == host_id).first()
    if not host or host.connection_type != "ssh":
        raise HTTPException(status_code=404, detail="Linux SSH inventory host not found")

    fp = await fetch_ssh_fingerprint(host.ip_address, payload.port)
    if payload.expected_fingerprint.strip() != fp:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Presented fingerprint does not match expected_fingerprint",
        )
    existing = db.query(SshHostFingerprint).filter(SshHostFingerprint.host_id == host.id).first()
    if existing:
        if not payload.rotate and existing.fingerprint_sha256 != fp:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Host already has an approved fingerprint. Set rotate=true to explicitly rotate.",
            )
        old_fp = existing.fingerprint_sha256
        existing.fingerprint_sha256 = fp
        existing.port = payload.port
        existing.approved_by = admin.id
        existing.approved_at = datetime.now(timezone.utc)
        _audit(db, admin.id, "SSH_FINGERPRINT_ROTATED", host.hostname, f"old={old_fp}, new={fp}")
    else:
        db.add(
            SshHostFingerprint(
                host_id=host.id,
                hostname=host.hostname,
                ip_address=host.ip_address,
                port=payload.port,
                fingerprint_sha256=fp,
                approved_by=admin.id,
            )
        )
        _audit(db, admin.id, "SSH_FINGERPRINT_APPROVED", host.hostname, f"sha256={fp}")
    db.commit()
    return {"host_id": host.id, "fingerprint_sha256": fp}


# ---------------------------------------------------------------------------
# SSH Terminal Sessions & WebSocket Proxy
# ---------------------------------------------------------------------------

@router.post("/api/terminal/sessions", status_code=status.HTTP_201_CREATED)
def create_terminal_session(
    payload: CreateSessionIn,
    db: Session = Depends(get_db),
    admin: User = Depends(require_admin),
):
    host, _fp, ssh_user, ssh_port, _auth = _resolve_connect_target(
        db,
        payload.host_id,
        payload.profile_id,
        payload.ssh_username,
        payload.ssh_port,
        admin,
    )
    enforce_session_limit(db, admin.id)

    session_uuid = str(uuid.uuid4())
    sess = RemoteTerminalSession(
        session_uuid=session_uuid,
        host_id=host.id,
        user_id=admin.id,
        profile_id=payload.profile_id,
        ssh_username=ssh_user,
        ssh_port=ssh_port,
        status="pending",
    )
    db.add(sess)
    _audit(db, admin.id, "TERMINAL_SESSION_CREATED", host.hostname, f"session={session_uuid}")
    db.commit()
    db.refresh(sess)

    ticket = issue_ws_ticket_db(db, sess)
    return {
        "session_uuid": session_uuid,
        "ws_ticket": ticket,
        "host_id": host.id,
        "hostname": host.hostname,
        "ssh_username": ssh_user,
        "ssh_port": ssh_port,
    }


@router.get("/api/terminal/sessions")
def list_terminal_sessions(
    status_filter: Optional[str] = Query(default=None, alias="status"),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
    admin: User = Depends(require_admin),
):
    q = db.query(RemoteTerminalSession).filter(RemoteTerminalSession.user_id == admin.id)
    if status_filter:
        q = q.filter(RemoteTerminalSession.status == status_filter)
    rows = q.order_by(RemoteTerminalSession.id.desc()).offset(offset).limit(limit).all()
    host_map = {h.id: h for h in db.query(InventoryHost).all()}
    now = datetime.now(timezone.utc)
    result = []
    for r in rows:
        started = r.started_at if r.started_at.tzinfo else r.started_at.replace(tzinfo=timezone.utc)
        ended = (r.ended_at if r.ended_at.tzinfo else r.ended_at.replace(tzinfo=timezone.utc)) if r.ended_at else now
        host = host_map.get(r.host_id)
        result.append(
            {
                "id": r.id,
                "session_uuid": r.session_uuid,
                "host_id": r.host_id,
                "hostname": host.hostname if host else None,
                "ip_address": host.ip_address if host else None,
                "user_id": r.user_id,
                "profile_id": r.profile_id,
                "ssh_username": r.ssh_username,
                "ssh_port": r.ssh_port,
                "status": r.status,
                "started_at": r.started_at.isoformat(),
                "ended_at": r.ended_at.isoformat() if r.ended_at else None,
                "duration_seconds": max(0, int((ended - started).total_seconds())),
                "close_reason": r.close_reason,
            }
        )
    return result


@router.post("/api/terminal/sessions/{session_uuid}/close")
def close_terminal_session(
    session_uuid: str,
    db: Session = Depends(get_db),
    admin: User = Depends(require_admin),
):
    sess = db.query(RemoteTerminalSession).filter(RemoteTerminalSession.session_uuid == session_uuid).first()
    if not sess:
        raise HTTPException(status_code=404, detail="Terminal session not found")
    if sess.user_id != admin.id:
        raise HTTPException(status_code=403, detail="Not authorized to terminate this session")
    unregister_active_connection(session_uuid)
    sess.status = "closed"
    sess.ws_ticket_hash = None
    sess.ended_at = datetime.now(timezone.utc)
    sess.close_reason = "Terminated by administrator"
    _audit(db, admin.id, "TERMINAL_SESSION_CLOSED", session_uuid, "Closed via API")
    db.commit()
    return {"session_uuid": session_uuid, "status": "closed"}


@router.websocket("/ws/terminal/{session_uuid}")
async def terminal_websocket(
    websocket: WebSocket,
    session_uuid: str,
    ticket: str = "",
    cols: int = 120,
    rows: int = 32,
):
    origin = websocket.headers.get("origin")
    if not origin or origin not in settings.cors_origins_list:
        await websocket.close(code=1008)
        return

    init_cols = max(20, min(400, int(cols)))
    init_rows = max(5, min(200, int(rows)))

    db = SessionLocal()
    conn: Optional[asyncssh.SSHClientConnection] = None
    user_id: Optional[int] = None
    close_reason = "Disconnected"
    final_status = "closed"
    try:
        sess = consume_ws_ticket_db(db, session_uuid, ticket)
        if not sess:
            await websocket.close(code=1008)
            return
        user_id = sess.user_id

        await websocket.accept()

        host = db.query(InventoryHost).filter(InventoryHost.id == sess.host_id).first()
        fp = db.query(SshHostFingerprint).filter(SshHostFingerprint.host_id == sess.host_id).first()
        if not host or not fp:
            final_status = "failed"
            close_reason = "Host or fingerprint unavailable"
            await websocket.send_text("\r\n[NexusOps] Host or approved fingerprint not found.\r\n")
            await websocket.close(code=1008)
            return

        auth_kwargs = build_ssh_auth_kwargs(db, sess.profile_id, _DEFAULT_KEY_PATH)

        conn = await asyncssh.connect(
            host.ip_address,
            port=sess.ssh_port,
            username=sess.ssh_username,
            client_factory=lambda: PinnedHostKeyClient(fp.fingerprint_sha256),
            login_timeout=15,
            **auth_kwargs,
        )
        register_active_connection(session_uuid, conn)

        sess.status = "active"
        _audit(db, user_id, "TERMINAL_CONNECTED", host.hostname, f"session={session_uuid}")
        db.commit()

        process = await conn.create_process(
            term_type="xterm-256color",
            term_size=(init_cols, init_rows),
        )
        await websocket.send_text(
            f"\r\n[NexusOps] Connected to {host.hostname} ({host.ip_address}:{sess.ssh_port}) as {sess.ssh_username}.\r\n"
        )

        async def read_ssh():
            nonlocal close_reason
            try:
                while True:
                    data = await process.stdout.read(4096)
                    if not data:
                        close_reason = "Remote host closed session"
                        break
                    await websocket.send_text(data)
            except Exception:
                close_reason = "SSH stream closed"

        async def read_ws():
            nonlocal close_reason, final_status
            try:
                while True:
                    msg = await asyncio.wait_for(websocket.receive_text(), timeout=IDLE_TIMEOUT_SECONDS)
                    dims = parse_resize_message(msg)
                    if dims is not None:
                        try:
                            process.change_terminal_size(dims[0], dims[1])
                        except (BrokenPipeError, OSError):
                            close_reason = "SSH channel closed during resize"
                            break
                        continue
                    try:
                        process.stdin.write(msg)
                    except (BrokenPipeError, OSError):
                        close_reason = "Remote host closed input stream"
                        break
            except asyncio.TimeoutError:
                final_status = "timeout"
                close_reason = "Idle timeout"
                try:
                    await websocket.send_text("\r\n[NexusOps] Session idle timeout reached.\r\n")
                except Exception:
                    pass
            except WebSocketDisconnect:
                close_reason = "Client disconnected"

        async def watch_db_termination():
            """Detect cross-worker administrator termination requests via database status."""
            nonlocal close_reason
            while True:
                await asyncio.sleep(2.0)
                watch_db = SessionLocal()
                try:
                    row = (
                        watch_db.query(RemoteTerminalSession.status)
                        .filter(RemoteTerminalSession.session_uuid == session_uuid)
                        .first()
                    )
                    if not row or row[0] == "closed":
                        close_reason = "Terminated by administrator"
                        break
                finally:
                    watch_db.close()

        tasks = [
            asyncio.create_task(read_ssh()),
            asyncio.create_task(read_ws()),
            asyncio.create_task(watch_db_termination()),
        ]
        try:
            _done, pending = await asyncio.wait(
                tasks,
                timeout=MAX_SESSION_DURATION_SECONDS,
                return_when=asyncio.FIRST_COMPLETED,
            )
            if not _done:
                final_status = "timeout"
                close_reason = "Maximum session duration reached"
                try:
                    await websocket.send_text("\r\n[NexusOps] Maximum session duration reached.\r\n")
                except Exception:
                    pass
            for t in pending:
                t.cancel()
            await asyncio.gather(*pending, return_exceptions=True)
        finally:
            try:
                process.close()
            except Exception:
                pass
    except HTTPException as exc:
        final_status = "failed"
        close_reason = "Authentication or configuration rejected"
        try:
            await websocket.send_text(f"\r\n[NexusOps Security] {exc.detail}\r\n")
        except Exception:
            pass
    except asyncssh.HostKeyNotVerifiable:
        final_status = "failed"
        close_reason = "SSH host key verification failed"
        try:
            await websocket.send_text(
                "\r\n[NexusOps Security] SSH host key verification failed (key mismatch or changed).\r\n"
            )
        except Exception:
            pass
    except asyncssh.PermissionDenied:
        final_status = "failed"
        close_reason = "SSH authentication failed"
        try:
            await websocket.send_text(
                "\r\n[NexusOps] SSH authentication failed. Verify username and saved credentials.\r\n"
            )
        except Exception:
            pass
    except Exception:
        final_status = "failed"
        close_reason = "SSH connection failed"
        try:
            await websocket.send_text("\r\n[NexusOps] SSH connection failed.\r\n")
        except Exception:
            pass
    finally:
        unregister_active_connection(session_uuid)
        try:
            sess = db.query(RemoteTerminalSession).filter(RemoteTerminalSession.session_uuid == session_uuid).first()
            if sess and sess.status in {"pending", "active"}:
                sess.status = final_status
                sess.ended_at = datetime.now(timezone.utc)
                sess.close_reason = close_reason
                _audit(db, user_id, "TERMINAL_DISCONNECTED", session_uuid, f"status={final_status}, reason={close_reason}")
                db.commit()
        finally:
            db.close()
        try:
            await websocket.close()
        except Exception:
            pass


# ---------------------------------------------------------------------------
# SSH Client Manager: Connection Profiles CRUD, Credentials, Test, Connect
# ---------------------------------------------------------------------------

class ConnectionProfileIn(BaseModel):
    name: str = Field(..., min_length=1, max_length=128)
    host_id: int
    ssh_username: str = Field(..., min_length=1, max_length=128)
    ssh_port: int = Field(default=22, ge=1, le=65535)
    auth_method: str = Field(default="ssh_key", pattern="^(ssh_key|password)$")
    font_size: int = Field(default=13, ge=10, le=24)
    is_favorite: bool = False
    description: Optional[str] = Field(default=None, max_length=1000)
    tags: Optional[str] = Field(default=None, max_length=255)
    # Optional credentials supplied on create/update; always encrypted at rest, never returned
    password: Optional[str] = None
    private_key: Optional[str] = None
    passphrase: Optional[str] = None


class ProfileSecretUpdateIn(BaseModel):
    password: Optional[str] = None
    private_key: Optional[str] = None
    passphrase: Optional[str] = None


@router.get("/api/terminal/profiles")
def list_connection_profiles(
    search: Optional[str] = Query(default=None),
    favorites_only: bool = Query(default=False),
    recent_only: bool = Query(default=False),
    db: Session = Depends(get_db),
    admin: User = Depends(require_admin),
):
    q = db.query(ConnectionProfile).filter(
        (ConnectionProfile.created_by == admin.id) | (ConnectionProfile.created_by.is_(None))
    )
    if favorites_only:
        q = q.filter(ConnectionProfile.is_favorite.is_(True))
    if recent_only:
        q = q.filter(ConnectionProfile.last_connected_at.isnot(None)).order_by(
            ConnectionProfile.last_connected_at.desc()
        )
    else:
        q = q.order_by(ConnectionProfile.is_favorite.desc(), ConnectionProfile.id.desc())

    rows = q.all()
    host_map = {h.id: h for h in db.query(InventoryHost).all()}
    fp_ids = {f.host_id for f in db.query(SshHostFingerprint).all()}
    items = [_serialize_profile(p, host_map, fp_ids) for p in rows]
    if search:
        needle = search.lower()
        items = [
            it
            for it in items
            if needle in (it["name"] or "").lower()
            or needle in (it["hostname"] or "").lower()
            or needle in (it["ip_address"] or "").lower()
            or needle in (it["ssh_username"] or "").lower()
            or needle in (it["tags"] or "").lower()
        ]
    return items


@router.get("/api/terminal/profiles/{profile_id}")
def get_connection_profile(
    profile_id: int,
    db: Session = Depends(get_db),
    admin: User = Depends(require_admin),
):
    prof = _get_owned_profile(db, profile_id, admin)
    host_map = {h.id: h for h in db.query(InventoryHost).filter(InventoryHost.id == prof.host_id).all()}
    fp_ids = {f.host_id for f in db.query(SshHostFingerprint).filter(SshHostFingerprint.host_id == prof.host_id).all()}
    return _serialize_profile(prof, host_map, fp_ids)


@router.post("/api/terminal/profiles", status_code=status.HTTP_201_CREATED)
def create_connection_profile(
    payload: ConnectionProfileIn,
    db: Session = Depends(get_db),
    admin: User = Depends(require_admin),
):
    host = db.query(InventoryHost).filter(InventoryHost.id == payload.host_id).first()
    if not host or host.connection_type != "ssh":
        raise HTTPException(status_code=404, detail="Linux SSH inventory host not found")
    if db.query(ConnectionProfile).filter(ConnectionProfile.name == payload.name).first():
        raise HTTPException(status_code=409, detail="Profile name already exists")

    try:
        enc_pw = encrypt_secret(payload.password) if payload.password else None
        enc_key = encrypt_secret(payload.private_key) if payload.private_key else None
        enc_pass = encrypt_secret(payload.passphrase) if payload.passphrase else None
    except CredentialEncryptionError as exc:
        raise HTTPException(status_code=500, detail=str(exc))

    prof = ConnectionProfile(
        name=payload.name,
        host_id=payload.host_id,
        ssh_username=payload.ssh_username,
        ssh_port=payload.ssh_port,
        auth_method=payload.auth_method,
        font_size=payload.font_size,
        is_favorite=payload.is_favorite,
        description=payload.description,
        tags=payload.tags,
        encrypted_password=enc_pw,
        encrypted_private_key=enc_key,
        encrypted_passphrase=enc_pass,
        created_by=admin.id,
    )
    db.add(prof)
    _audit(db, admin.id, "SSH_PROFILE_CREATED", prof.name, f"host={host.hostname}, auth={prof.auth_method}")
    db.commit()
    db.refresh(prof)
    return _serialize_profile(
        prof,
        {host.id: host},
        {f.host_id for f in db.query(SshHostFingerprint).filter(SshHostFingerprint.host_id == host.id).all()},
    )


@router.put("/api/terminal/profiles/{profile_id}")
def update_connection_profile(
    profile_id: int,
    payload: ConnectionProfileIn,
    db: Session = Depends(get_db),
    admin: User = Depends(require_admin),
):
    prof = _get_owned_profile(db, profile_id, admin)
    host = db.query(InventoryHost).filter(InventoryHost.id == payload.host_id).first()
    if not host or host.connection_type != "ssh":
        raise HTTPException(status_code=404, detail="Linux SSH inventory host not found")

    dup = (
        db.query(ConnectionProfile)
        .filter(ConnectionProfile.name == payload.name, ConnectionProfile.id != profile_id)
        .first()
    )
    if dup:
        raise HTTPException(status_code=409, detail="Another profile with this name already exists")

    prof.name = payload.name
    prof.host_id = payload.host_id
    prof.ssh_username = payload.ssh_username
    prof.ssh_port = payload.ssh_port
    prof.auth_method = payload.auth_method
    prof.font_size = payload.font_size
    prof.is_favorite = payload.is_favorite
    prof.description = payload.description
    prof.tags = payload.tags

    try:
        if payload.password:
            prof.encrypted_password = encrypt_secret(payload.password)
        if payload.private_key:
            prof.encrypted_private_key = encrypt_secret(payload.private_key)
        if payload.passphrase is not None and payload.passphrase != "":
            prof.encrypted_passphrase = encrypt_secret(payload.passphrase)
    except CredentialEncryptionError as exc:
        raise HTTPException(status_code=500, detail=str(exc))

    _audit(db, admin.id, "SSH_PROFILE_UPDATED", prof.name, f"host={host.hostname}")
    db.commit()
    db.refresh(prof)
    return _serialize_profile(
        prof,
        {host.id: host},
        {f.host_id for f in db.query(SshHostFingerprint).filter(SshHostFingerprint.host_id == host.id).all()},
    )


@router.delete("/api/terminal/profiles/{profile_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_connection_profile(
    profile_id: int,
    db: Session = Depends(get_db),
    admin: User = Depends(require_admin),
):
    from app.models.models import VncConnectionProfile, VncSession
    from app.services.guacamole_service import revoke_guacamole_token
    from app.services.vnc_tunnel_service import close_vnc_ssh_tunnel

    prof = _get_owned_profile(db, profile_id, admin)
    tunnels_stopped = 0
    tunnel_failures = 0
    # Tear down active SSH tunnel profiles referencing this SSH credential profile
    tun_profs = (
        db.query(SshTunnelProfile)
        .filter(SshTunnelProfile.profile_id == prof.id)
        .all()
    )
    for tp in tun_profs:
        if tp.active_tunnel_id:
            try:
                await stop_active_tunnel_async(tp.active_tunnel_id)
                tp.active_tunnel_id = None
                tp.status = "stopped"
                tunnels_stopped += 1
            except Exception as exc:
                tunnel_failures += 1
                tp.status = "failed"
                tp.last_error = f"Cleanup failed after SSH profile deletion: {type(exc).__name__}"
        tp.profile_id = None

    # Tear down active VNC sessions tunneling through this SSH profile
    vnc_sessions_closed = 0
    vnc_tokens_revoked = 0
    vnc_tokens_pending = 0
    vnc_cleanups_failed = 0
    vnc_prof_ids = [
        vp.id
        for vp in db.query(VncConnectionProfile.id)
        .filter(VncConnectionProfile.ssh_profile_id == prof.id)
        .all()
    ]
    if vnc_prof_ids:
        now = datetime.now(timezone.utc)
        vnc_sessions = (
            db.query(VncSession)
            .filter(VncSession.profile_id.in_(vnc_prof_ids), VncSession.status == "active")
            .all()
        )
        for vs in vnc_sessions:
            issues = []
            try:
                if await revoke_guacamole_token(vs.session_uuid):
                    vnc_tokens_revoked += 1
                else:
                    vnc_tokens_pending += 1
                    issues.append("token revocation pending")
            except Exception:
                vnc_cleanups_failed += 1
                issues.append("token revocation failed")
            try:
                await close_vnc_ssh_tunnel(vs.session_uuid)
                vs.tunnel_id = None
                vs.tunnel_local_port = None
            except Exception:
                vnc_cleanups_failed += 1
                issues.append("tunnel cleanup failed")
            vs.status = "closed"
            vs.ended_at = now
            vs.close_reason = (
                f"Referenced SSH profile deleted ({', '.join(issues)})"
                if issues
                else "Referenced SSH profile deleted"
            )
            vnc_sessions_closed += 1

    _audit(
        db,
        admin.id,
        "SSH_PROFILE_DELETED",
        prof.name,
        (
            f"id={prof.id}, tunnels_stopped={tunnels_stopped}, tunnel_failures={tunnel_failures}, "
            f"vnc_sessions_closed={vnc_sessions_closed}, vnc_tokens_revoked={vnc_tokens_revoked}, "
            f"vnc_tokens_pending={vnc_tokens_pending}, failed_cleanups={vnc_cleanups_failed}"
        ),
    )
    db.delete(prof)
    try:
        db.commit()
    except Exception:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to delete SSH connection profile due to a database error.",
        )


@router.post("/api/terminal/profiles/{profile_id}/favorite")
def toggle_profile_favorite(
    profile_id: int,
    db: Session = Depends(get_db),
    admin: User = Depends(require_admin),
):
    prof = _get_owned_profile(db, profile_id, admin)
    prof.is_favorite = not prof.is_favorite
    _audit(db, admin.id, "SSH_PROFILE_FAVORITE", prof.name, f"is_favorite={prof.is_favorite}")
    db.commit()
    return {"id": prof.id, "is_favorite": prof.is_favorite}


@router.post("/api/terminal/profiles/{profile_id}/duplicate", status_code=status.HTTP_201_CREATED)
def duplicate_profile(
    profile_id: int,
    db: Session = Depends(get_db),
    admin: User = Depends(require_admin),
):
    orig = _get_owned_profile(db, profile_id, admin)
    copy_name = f"{orig.name} (Copy {str(uuid.uuid4())[:4]})"
    dup = ConnectionProfile(
        name=copy_name,
        host_id=orig.host_id,
        ssh_username=orig.ssh_username,
        ssh_port=orig.ssh_port,
        auth_method=orig.auth_method,
        font_size=orig.font_size,
        is_favorite=False,
        description=orig.description,
        tags=orig.tags,
        encrypted_password=orig.encrypted_password,
        encrypted_private_key=orig.encrypted_private_key,
        encrypted_passphrase=orig.encrypted_passphrase,
        created_by=admin.id,
    )
    db.add(dup)
    _audit(db, admin.id, "SSH_PROFILE_DUPLICATED", dup.name, f"from={orig.id}")
    db.commit()
    db.refresh(dup)
    return {"id": dup.id, "name": dup.name}


@router.put("/api/terminal/profiles/{profile_id}/credentials")
def update_profile_credentials(
    profile_id: int,
    payload: ProfileSecretUpdateIn,
    db: Session = Depends(get_db),
    admin: User = Depends(require_admin),
):
    prof = _get_owned_profile(db, profile_id, admin)
    try:
        if payload.password is not None:
            prof.encrypted_password = encrypt_secret(payload.password) if payload.password else None
        if payload.private_key is not None:
            prof.encrypted_private_key = encrypt_secret(payload.private_key) if payload.private_key else None
        if payload.passphrase is not None:
            prof.encrypted_passphrase = encrypt_secret(payload.passphrase) if payload.passphrase else None
    except CredentialEncryptionError as exc:
        raise HTTPException(status_code=500, detail=str(exc))

    _audit(db, admin.id, "SSH_PROFILE_CREDENTIALS_UPDATED", prof.name, "Encrypted credentials updated")
    db.commit()
    return {"id": prof.id, "status": "credentials_updated"}


@router.post("/api/terminal/profiles/{profile_id}/test")
async def test_connection_profile(
    profile_id: int,
    db: Session = Depends(get_db),
    admin: User = Depends(require_admin),
):
    prof = _get_owned_profile(db, profile_id, admin)
    host, fp = _require_verified_linux_host(db, prof.host_id)
    auth_kwargs = build_ssh_auth_kwargs(db, prof.id, _DEFAULT_KEY_PATH)

    try:
        async with asyncssh.connect(
            host.ip_address,
            port=prof.ssh_port,
            username=prof.ssh_username,
            client_factory=lambda: PinnedHostKeyClient(fp.fingerprint_sha256),
            login_timeout=10,
            **auth_kwargs,
        ):
            pass
        _audit(db, admin.id, "SSH_PROFILE_TEST_SUCCESS", prof.name, f"host={host.hostname}")
        db.commit()
        return {"connected": True, "profile_id": prof.id, "hostname": host.hostname}
    except HTTPException:
        raise
    except Exception as exc:
        code, detail = classify_ssh_error(exc, "SSH test")
        _audit(db, admin.id, "SSH_PROFILE_TEST_FAILED", prof.name, f"host={host.hostname}: {detail}")
        db.commit()
        raise HTTPException(status_code=code, detail=detail)


@router.post("/api/terminal/profiles/{profile_id}/connect", status_code=status.HTTP_201_CREATED)
def connect_using_profile(
    profile_id: int,
    db: Session = Depends(get_db),
    admin: User = Depends(require_admin),
):
    prof = _get_owned_profile(db, profile_id, admin)
    host, _fp = _require_verified_linux_host(db, prof.host_id)
    # Fail closed before creating session/ticket if saved credentials are missing or unreadable
    build_ssh_auth_kwargs(db, prof.id, _DEFAULT_KEY_PATH)
    enforce_session_limit(db, admin.id)

    session_uuid = str(uuid.uuid4())
    sess = RemoteTerminalSession(
        session_uuid=session_uuid,
        host_id=host.id,
        user_id=admin.id,
        profile_id=prof.id,
        ssh_username=prof.ssh_username,
        ssh_port=prof.ssh_port,
        status="pending",
    )
    db.add(sess)
    prof.last_connected_at = datetime.now(timezone.utc)
    _audit(db, admin.id, "TERMINAL_PROFILE_CONNECT", prof.name, f"session={session_uuid}")
    db.commit()
    db.refresh(sess)

    ticket = issue_ws_ticket_db(db, sess)
    return {
        "session_uuid": session_uuid,
        "ws_ticket": ticket,
        "host_id": host.id,
        "hostname": host.hostname,
        "profile_id": prof.id,
        "profile_name": prof.name,
        "ssh_username": prof.ssh_username,
        "ssh_port": prof.ssh_port,
        "font_size": prof.font_size,
    }


# ---------------------------------------------------------------------------
# SFTP File Manager (uses saved profile creds or verified control-node key)
# ---------------------------------------------------------------------------

class SftpMkdirIn(BaseModel):
    path: str = Field(..., min_length=1, max_length=512)
    ssh_username: str = Field(default="ansible", min_length=1, max_length=128)
    ssh_port: int = Field(default=22, ge=1, le=65535)
    profile_id: Optional[int] = None


class SftpRenameIn(BaseModel):
    old_path: str = Field(..., min_length=1, max_length=512)
    new_path: str = Field(..., min_length=1, max_length=512)
    ssh_username: str = Field(default="ansible", min_length=1, max_length=128)
    ssh_port: int = Field(default=22, ge=1, le=65535)
    profile_id: Optional[int] = None


class SftpChmodIn(BaseModel):
    path: str = Field(..., min_length=1, max_length=512)
    mode: int = Field(..., ge=0, le=0o777)
    ssh_username: str = Field(default="ansible", min_length=1, max_length=128)
    ssh_port: int = Field(default=22, ge=1, le=65535)
    profile_id: Optional[int] = None


class SftpDeleteIn(BaseModel):
    path: str = Field(..., min_length=1, max_length=512)
    confirmed: bool = False
    ssh_username: str = Field(default="ansible", min_length=1, max_length=128)
    ssh_port: int = Field(default=22, ge=1, le=65535)
    profile_id: Optional[int] = None


@router.get("/api/terminal/sftp/transfers")
def list_sftp_transfers(
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
    admin: User = Depends(require_admin),
):
    rows = (
        db.query(SftpTransferLog)
        .filter(SftpTransferLog.user_id == admin.id)
        .order_by(SftpTransferLog.id.desc())
        .offset(offset)
        .limit(limit)
        .all()
    )
    host_map = {h.id: h.hostname for h in db.query(InventoryHost).all()}
    return [
        {
            "id": r.id,
            "host_id": r.host_id,
            "hostname": host_map.get(r.host_id),
            "operation": r.operation,
            "remote_path": r.remote_path,
            "size_bytes": r.size_bytes,
            "status": r.status,
            "error_message": r.error_message,
            "created_at": r.created_at.isoformat(),
        }
        for r in rows
    ]


@router.get("/api/terminal/sftp/{host_id}/list")
async def sftp_list_directory(
    host_id: int,
    path: str = "/",
    ssh_username: str = "ansible",
    ssh_port: int = Query(default=22, ge=1, le=65535),
    profile_id: Optional[int] = None,
    db: Session = Depends(get_db),
    admin: User = Depends(require_admin),
):
    safe_path = validate_remote_path(path)
    host, fp, user, port, auth_kwargs = _resolve_connect_target(
        db, host_id, profile_id, ssh_username, ssh_port, admin
    )
    try:
        async with asyncssh.connect(
            host.ip_address,
            port=port,
            username=user,
            client_factory=lambda: PinnedHostKeyClient(fp.fingerprint_sha256),
            login_timeout=10,
            **auth_kwargs,
        ) as conn:
            async with conn.start_sftp_client() as sftp:
                entries = await sftp.readdir(safe_path)
                items = []
                for e in entries:
                    if e.filename in {".", ".."}:
                        continue
                    mtime = e.attrs.mtime
                    items.append(
                        {
                            "filename": e.filename,
                            "full_path": posixpath.join(safe_path, e.filename),
                            "is_dir": bool(e.attrs.type == asyncssh.FILEXFER_TYPE_DIRECTORY),
                            "size": e.attrs.size or 0,
                            "permissions": oct(e.attrs.permissions or 0)[-3:],
                            "mtime": datetime.fromtimestamp(mtime, tz=timezone.utc).isoformat() if mtime else None,
                            "uid": e.attrs.uid,
                            "gid": e.attrs.gid,
                        }
                    )
                items.sort(key=lambda x: (not x["is_dir"], x["filename"].lower()))
                _audit(db, admin.id, "SFTP_LIST", host.hostname, f"path={safe_path}")
                db.commit()
                return {"path": safe_path, "items": items}
    except HTTPException:
        raise
    except Exception as exc:
        code, detail = classify_ssh_error(exc, "SFTP list")
        raise HTTPException(status_code=code, detail=detail)


@router.post("/api/terminal/sftp/{host_id}/mkdir")
async def sftp_mkdir(
    host_id: int,
    payload: SftpMkdirIn,
    db: Session = Depends(get_db),
    admin: User = Depends(require_admin),
):
    safe_path = validate_remote_path(payload.path)
    host, fp, user, port, auth_kwargs = _resolve_connect_target(
        db, host_id, payload.profile_id, payload.ssh_username, payload.ssh_port, admin
    )
    try:
        async with asyncssh.connect(
            host.ip_address,
            port=port,
            username=user,
            client_factory=lambda: PinnedHostKeyClient(fp.fingerprint_sha256),
            login_timeout=10,
            **auth_kwargs,
        ) as conn:
            async with conn.start_sftp_client() as sftp:
                await sftp.mkdir(safe_path)
                _log_sftp(db, host.id, admin.id, payload.profile_id, "mkdir", safe_path, 0, "success")
                _audit(db, admin.id, "SFTP_MKDIR", host.hostname, f"path={safe_path}")
                db.commit()
                return {"status": "created", "path": safe_path}
    except HTTPException:
        raise
    except Exception as exc:
        code, detail = classify_ssh_error(exc, "SFTP mkdir")
        _log_sftp(db, host.id, admin.id, payload.profile_id, "mkdir", safe_path, 0, "failed", detail)
        db.commit()
        raise HTTPException(status_code=code, detail=detail)


@router.post("/api/terminal/sftp/{host_id}/rename")
async def sftp_rename(
    host_id: int,
    payload: SftpRenameIn,
    db: Session = Depends(get_db),
    admin: User = Depends(require_admin),
):
    old_p = validate_remote_path(payload.old_path)
    new_p = validate_remote_path(payload.new_path)
    host, fp, user, port, auth_kwargs = _resolve_connect_target(
        db, host_id, payload.profile_id, payload.ssh_username, payload.ssh_port, admin
    )
    try:
        async with asyncssh.connect(
            host.ip_address,
            port=port,
            username=user,
            client_factory=lambda: PinnedHostKeyClient(fp.fingerprint_sha256),
            login_timeout=10,
            **auth_kwargs,
        ) as conn:
            async with conn.start_sftp_client() as sftp:
                await sftp.rename(old_p, new_p)
                _log_sftp(db, host.id, admin.id, payload.profile_id, "rename", f"{old_p} -> {new_p}", 0, "success")
                _audit(db, admin.id, "SFTP_RENAME", host.hostname, f"{old_p} -> {new_p}")
                db.commit()
                return {"status": "renamed", "old_path": old_p, "new_path": new_p}
    except HTTPException:
        raise
    except Exception as exc:
        code, detail = classify_ssh_error(exc, "SFTP rename")
        _log_sftp(db, host.id, admin.id, payload.profile_id, "rename", old_p, 0, "failed", detail)
        db.commit()
        raise HTTPException(status_code=code, detail=detail)


@router.post("/api/terminal/sftp/{host_id}/chmod")
async def sftp_chmod(
    host_id: int,
    payload: SftpChmodIn,
    db: Session = Depends(get_db),
    admin: User = Depends(require_admin),
):
    safe_p = validate_remote_path(payload.path)
    host, fp, user, port, auth_kwargs = _resolve_connect_target(
        db, host_id, payload.profile_id, payload.ssh_username, payload.ssh_port, admin
    )
    try:
        async with asyncssh.connect(
            host.ip_address,
            port=port,
            username=user,
            client_factory=lambda: PinnedHostKeyClient(fp.fingerprint_sha256),
            login_timeout=10,
            **auth_kwargs,
        ) as conn:
            async with conn.start_sftp_client() as sftp:
                await sftp.chmod(safe_p, payload.mode)
                _log_sftp(db, host.id, admin.id, payload.profile_id, "chmod", safe_p, 0, "success")
                _audit(db, admin.id, "SFTP_CHMOD", host.hostname, f"{safe_p} mode={oct(payload.mode)}")
                db.commit()
                return {"status": "updated", "path": safe_p, "mode": oct(payload.mode)}
    except HTTPException:
        raise
    except Exception as exc:
        code, detail = classify_ssh_error(exc, "SFTP chmod")
        _log_sftp(db, host.id, admin.id, payload.profile_id, "chmod", safe_p, 0, "failed", detail)
        db.commit()
        raise HTTPException(status_code=code, detail=detail)


@router.post("/api/terminal/sftp/{host_id}/delete")
async def sftp_delete(
    host_id: int,
    payload: SftpDeleteIn,
    db: Session = Depends(get_db),
    admin: User = Depends(require_admin),
):
    if not payload.confirmed:
        raise HTTPException(status_code=400, detail="Explicit confirmation required to delete remote item")
    safe_p = validate_remote_path(payload.path)
    if safe_p in PROTECTED_DELETE_PATHS:
        raise HTTPException(status_code=403, detail="Cannot delete protected system directory")
    host, fp, user, port, auth_kwargs = _resolve_connect_target(
        db, host_id, payload.profile_id, payload.ssh_username, payload.ssh_port, admin
    )
    try:
        async with asyncssh.connect(
            host.ip_address,
            port=port,
            username=user,
            client_factory=lambda: PinnedHostKeyClient(fp.fingerprint_sha256),
            login_timeout=10,
            **auth_kwargs,
        ) as conn:
            async with conn.start_sftp_client() as sftp:
                attrs = await sftp.stat(safe_p)
                if attrs.type == asyncssh.FILEXFER_TYPE_DIRECTORY:
                    await sftp.rmdir(safe_p)
                else:
                    await sftp.remove(safe_p)
                _log_sftp(db, host.id, admin.id, payload.profile_id, "delete", safe_p, 0, "success")
                _audit(db, admin.id, "SFTP_DELETE", host.hostname, f"path={safe_p}")
                db.commit()
                return {"status": "deleted", "path": safe_p}
    except HTTPException:
        raise
    except Exception as exc:
        code, detail = classify_ssh_error(exc, "SFTP delete")
        _log_sftp(db, host.id, admin.id, payload.profile_id, "delete", safe_p, 0, "failed", detail)
        db.commit()
        raise HTTPException(status_code=code, detail=detail)


@router.post("/api/terminal/sftp/{host_id}/upload")
async def sftp_upload(
    host_id: int,
    remote_path: str,
    ssh_username: str = "ansible",
    ssh_port: int = Query(default=22, ge=1, le=65535),
    profile_id: Optional[int] = None,
    file: UploadFile = File(...),
    db: Session = Depends(get_db),
    admin: User = Depends(require_admin),
):
    safe_p = validate_remote_path(remote_path)
    host, fp, user, port, auth_kwargs = _resolve_connect_target(
        db, host_id, profile_id, ssh_username, ssh_port, admin
    )
    total_bytes = 0
    wrote_file = False
    try:
        async with asyncssh.connect(
            host.ip_address,
            port=port,
            username=user,
            client_factory=lambda: PinnedHostKeyClient(fp.fingerprint_sha256),
            login_timeout=10,
            **auth_kwargs,
        ) as conn:
            async with conn.start_sftp_client() as sftp:
                try:
                    async with sftp.open(safe_p, "wb") as rf:
                        wrote_file = True
                        while True:
                            chunk = await file.read(1024 * 1024)
                            if not chunk:
                                break
                            total_bytes += len(chunk)
                            if total_bytes > settings.SFTP_MAX_UPLOAD_BYTES:
                                raise HTTPException(
                                    status_code=413,
                                    detail=f"Upload exceeds limit ({settings.SFTP_MAX_UPLOAD_BYTES} bytes)",
                                )
                            await rf.write(chunk)
                except Exception:
                    if wrote_file:
                        try:
                            await sftp.remove(safe_p)
                        except Exception:
                            pass
                    raise
                _log_sftp(db, host.id, admin.id, profile_id, "upload", safe_p, total_bytes, "success")
                _audit(db, admin.id, "SFTP_UPLOAD", host.hostname, f"path={safe_p}, bytes={total_bytes}")
                db.commit()
                return {"status": "uploaded", "path": safe_p, "bytes": total_bytes}
    except HTTPException as exc:
        _log_sftp(db, host.id, admin.id, profile_id, "upload", safe_p, total_bytes, "failed", str(exc.detail))
        db.commit()
        raise
    except Exception as exc:
        code, detail = classify_ssh_error(exc, "SFTP upload")
        _log_sftp(db, host.id, admin.id, profile_id, "upload", safe_p, total_bytes, "failed", detail)
        db.commit()
        raise HTTPException(status_code=code, detail=detail)


@router.get("/api/terminal/sftp/{host_id}/download")
async def sftp_download(
    host_id: int,
    path: str,
    ssh_username: str = "ansible",
    ssh_port: int = Query(default=22, ge=1, le=65535),
    profile_id: Optional[int] = None,
    db: Session = Depends(get_db),
    admin: User = Depends(require_admin),
):
    safe_p = validate_remote_path(path)
    host, fp, user, port, auth_kwargs = _resolve_connect_target(
        db, host_id, profile_id, ssh_username, ssh_port, admin
    )
    host_ip = host.ip_address
    host_id_val = host.id
    hostname_val = host.hostname
    fp_val = fp.fingerprint_sha256
    admin_id_val = admin.id

    # Open SSH/SFTP and validate file size before returning headers so errors return real HTTP codes
    conn: Optional[asyncssh.SSHClientConnection] = None
    try:
        conn = await asyncssh.connect(
            host_ip,
            port=port,
            username=user,
            client_factory=lambda: PinnedHostKeyClient(fp_val),
            login_timeout=10,
            **auth_kwargs,
        )
        sftp = await conn.start_sftp_client()
        attrs = await sftp.stat(safe_p)
        if attrs.type == asyncssh.FILEXFER_TYPE_DIRECTORY:
            sftp.exit()
            conn.close()
            raise HTTPException(status_code=400, detail="Cannot download a directory.")
        file_size = int(attrs.size or 0)
        if file_size > settings.SFTP_MAX_UPLOAD_BYTES:
            sftp.exit()
            conn.close()
            raise HTTPException(
                status_code=413,
                detail=f"Download exceeds limit ({settings.SFTP_MAX_UPLOAD_BYTES} bytes)",
            )
    except HTTPException:
        raise
    except Exception as exc:
        if sftp is not None:
            try:
                sftp.exit()
            except Exception:
                pass
        if conn is not None:
            try:
                conn.close()
            except Exception:
                pass
        code, detail = classify_ssh_error(exc, "SFTP download")
        _log_sftp(db, host_id_val, admin_id_val, profile_id, "download", safe_p, 0, "failed", detail)
        db.commit()
        raise HTTPException(status_code=code, detail=detail)

    fname = sanitize_sftp_filename(Path(safe_p).name)

    async def _stream_file():
        sent = 0
        ok = False
        err_msg: Optional[str] = None
        try:
            async with sftp.open(safe_p, "rb") as rf:
                while True:
                    chunk = await rf.read(256 * 1024)
                    if not chunk:
                        break
                    sent += len(chunk)
                    yield chunk
            ok = True
        except Exception as exc:
            _, err_msg = classify_ssh_error(exc, "SFTP download")
        finally:
            try:
                sftp.exit()
            except Exception:
                pass
            try:
                conn.close()
            except Exception:
                pass
            log_db = SessionLocal()
            try:
                _log_sftp(
                    log_db,
                    host_id_val,
                    admin_id_val,
                    profile_id,
                    "download",
                    safe_p,
                    sent,
                    "success" if ok else "failed",
                    err_msg,
                )
                if ok:
                    _audit(
                        log_db,
                        admin_id_val,
                        "SFTP_DOWNLOAD",
                        hostname_val,
                        f"path={safe_p}, bytes={sent}",
                    )
                log_db.commit()
            finally:
                log_db.close()

    headers = {
        "Content-Disposition": f'attachment; filename="{fname}"',
        "Content-Length": str(file_size),
        "X-Content-Type-Options": "nosniff",
    }
    return StreamingResponse(_stream_file(), media_type="application/octet-stream", headers=headers)


# ---------------------------------------------------------------------------
# SSH Port Forwarding (Saved Tunnel Profiles + Real AsyncSSH Listeners)
# ---------------------------------------------------------------------------

class TunnelValidateIn(BaseModel):
    host_id: int
    tunnel_type: str = Field(..., pattern="^(local|remote|dynamic)$")
    bind_address: str = Field(default="127.0.0.1")
    listen_port: int = Field(..., ge=1024, le=65535)
    target_host: Optional[str] = "127.0.0.1"
    target_port: Optional[int] = Field(default=None, ge=1, le=65535)


class TunnelStartIn(TunnelValidateIn):
    ssh_username: str = Field(default="ansible", min_length=1, max_length=128)
    ssh_port: int = Field(default=22, ge=1, le=65535)
    profile_id: Optional[int] = None


class TunnelProfileIn(BaseModel):
    name: str = Field(..., min_length=1, max_length=128)
    host_id: int
    profile_id: Optional[int] = None
    ssh_username: str = Field(default="ansible", min_length=1, max_length=128)
    ssh_port: int = Field(default=22, ge=1, le=65535)
    tunnel_type: str = Field(..., pattern="^(local|remote|dynamic)$")
    bind_address: str = Field(default="127.0.0.1")
    listen_port: int = Field(..., ge=1024, le=65535)
    target_host: Optional[str] = "127.0.0.1"
    target_port: Optional[int] = Field(default=None, ge=1, le=65535)


def _serialize_tunnel_profile(t: SshTunnelProfile, host_map: dict[int, InventoryHost]) -> dict:
    active = get_active_tunnels()
    is_live = bool(t.active_tunnel_id and t.active_tunnel_id in active)
    host = host_map.get(t.host_id)
    return {
        "id": t.id,
        "name": t.name,
        "host_id": t.host_id,
        "hostname": host.hostname if host else None,
        "profile_id": t.profile_id,
        "ssh_username": t.ssh_username,
        "ssh_port": t.ssh_port,
        "tunnel_type": t.tunnel_type,
        "bind_address": t.bind_address,
        "listen_port": active[t.active_tunnel_id]["listen_port"] if is_live else t.listen_port,
        "target_host": t.target_host,
        "target_port": t.target_port,
        "status": "active" if is_live else ("stopped" if t.status == "active" else t.status),
        "active_tunnel_id": t.active_tunnel_id if is_live else None,
        "last_started_at": t.last_started_at.isoformat() if t.last_started_at else None,
        "last_error": t.last_error,
    }


async def _open_tunnel_listener(
    host: InventoryHost,
    fp: SshHostFingerprint,
    ssh_user: str,
    ssh_port: int,
    auth_kwargs: dict,
    tunnel_type: str,
    bind_address: str,
    listen_port: int,
    target_host: Optional[str],
    target_port: Optional[int],
    owner_id: int,
    tunnel_profile_id: Optional[int] = None,
) -> tuple[str, int]:
    conn: Optional[asyncssh.SSHClientConnection] = None
    try:
        conn = await asyncssh.connect(
            host.ip_address,
            port=ssh_port,
            username=ssh_user,
            client_factory=lambda: PinnedHostKeyClient(fp.fingerprint_sha256),
            login_timeout=10,
            **auth_kwargs,
        )
        if tunnel_type == "local":
            listener = await conn.forward_local_port(
                bind_address, listen_port, target_host or "127.0.0.1", int(target_port or 80)
            )
        elif tunnel_type == "remote":
            listener = await conn.forward_remote_port(
                bind_address, listen_port, target_host or "127.0.0.1", int(target_port or 80)
            )
        else:
            listener = await conn.forward_socks(bind_address, listen_port)

        tid = str(uuid.uuid4())
        actual_port = listener.get_port() if hasattr(listener, "get_port") else listen_port
        register_active_tunnel(
            tid,
            {
                "host_id": host.id,
                "owner_id": owner_id,
                "tunnel_profile_id": tunnel_profile_id,
                "tunnel_type": tunnel_type,
                "bind_address": bind_address,
                "listen_port": actual_port,
                "target_host": target_host,
                "target_port": target_port,
                "conn": conn,
                "listener": listener,
            },
        )
        return tid, actual_port
    except Exception:
        if conn is not None:
            try:
                conn.close()
            except Exception:
                pass
        raise


@router.post("/api/terminal/tunnels/validate")
def validate_ssh_tunnel(
    payload: TunnelValidateIn,
    db: Session = Depends(get_db),
    admin: User = Depends(require_admin),
):
    validate_tunnel_config(
        payload.tunnel_type,
        payload.bind_address,
        payload.listen_port,
        payload.target_host,
        payload.target_port,
    )
    _audit(
        db,
        admin.id,
        "SSH_TUNNEL_VALIDATED",
        f"host:{payload.host_id}",
        f"type={payload.tunnel_type}, port={payload.listen_port}",
    )
    db.commit()
    return {"valid": True, "tunnel_type": payload.tunnel_type, "listen_port": payload.listen_port}


@router.get("/api/terminal/tunnels/profiles")
def list_tunnel_profiles(db: Session = Depends(get_db), admin: User = Depends(require_admin)):
    rows = (
        db.query(SshTunnelProfile)
        .filter((SshTunnelProfile.created_by == admin.id) | (SshTunnelProfile.created_by.is_(None)))
        .order_by(SshTunnelProfile.id.desc())
        .all()
    )
    host_map = {h.id: h for h in db.query(InventoryHost).all()}
    return [_serialize_tunnel_profile(t, host_map) for t in rows]


@router.post("/api/terminal/tunnels/profiles", status_code=status.HTTP_201_CREATED)
def create_tunnel_profile(
    payload: TunnelProfileIn,
    db: Session = Depends(get_db),
    admin: User = Depends(require_admin),
):
    validate_tunnel_config(
        payload.tunnel_type,
        payload.bind_address,
        payload.listen_port,
        payload.target_host,
        payload.target_port,
    )
    host = db.query(InventoryHost).filter(InventoryHost.id == payload.host_id).first()
    if not host or host.connection_type != "ssh":
        raise HTTPException(status_code=404, detail="Linux SSH inventory host not found")
    if payload.profile_id is not None:
        prof = _get_owned_profile(db, payload.profile_id, admin)
        if prof.host_id != payload.host_id:
            raise HTTPException(status_code=400, detail="profile_id does not match host_id")
    if db.query(SshTunnelProfile).filter(SshTunnelProfile.name == payload.name).first():
        raise HTTPException(status_code=409, detail="Tunnel profile name already exists")

    data = payload.model_dump()
    if payload.tunnel_type == "dynamic":
        data["target_host"] = None
        data["target_port"] = None
    tp = SshTunnelProfile(
        **data,
        status="stopped",
        created_by=admin.id,
    )
    db.add(tp)
    _audit(db, admin.id, "SSH_TUNNEL_PROFILE_CREATED", tp.name, f"type={tp.tunnel_type}, listen={tp.listen_port}")
    db.commit()
    db.refresh(tp)
    return _serialize_tunnel_profile(tp, {host.id: host})


@router.put("/api/terminal/tunnels/profiles/{tunnel_profile_id}")
def update_tunnel_profile(
    tunnel_profile_id: int,
    payload: TunnelProfileIn,
    db: Session = Depends(get_db),
    admin: User = Depends(require_admin),
):
    tp = db.query(SshTunnelProfile).filter(SshTunnelProfile.id == tunnel_profile_id).first()
    if not tp:
        raise HTTPException(status_code=404, detail="Tunnel profile not found")
    if tp.created_by is not None and tp.created_by != admin.id:
        raise HTTPException(status_code=403, detail="Not authorized to update this tunnel profile")
    if tp.active_tunnel_id and tp.active_tunnel_id in get_active_tunnels():
        raise HTTPException(status_code=409, detail="Stop the active tunnel before editing it.")

    validate_tunnel_config(
        payload.tunnel_type,
        payload.bind_address,
        payload.listen_port,
        payload.target_host,
        payload.target_port,
    )
    host = db.query(InventoryHost).filter(InventoryHost.id == payload.host_id).first()
    if not host or host.connection_type != "ssh":
        raise HTTPException(status_code=404, detail="Linux SSH inventory host not found")
    if payload.profile_id is not None:
        prof = _get_owned_profile(db, payload.profile_id, admin)
        if prof.host_id != payload.host_id:
            raise HTTPException(status_code=400, detail="profile_id does not match host_id")
    dup = (
        db.query(SshTunnelProfile)
        .filter(SshTunnelProfile.name == payload.name, SshTunnelProfile.id != tunnel_profile_id)
        .first()
    )
    if dup:
        raise HTTPException(status_code=409, detail="Tunnel profile name already exists")

    tp.name = payload.name
    tp.host_id = payload.host_id
    tp.profile_id = payload.profile_id
    tp.ssh_username = payload.ssh_username
    tp.ssh_port = payload.ssh_port
    tp.tunnel_type = payload.tunnel_type
    tp.bind_address = payload.bind_address
    tp.listen_port = payload.listen_port
    tp.target_host = None if payload.tunnel_type == "dynamic" else payload.target_host
    tp.target_port = None if payload.tunnel_type == "dynamic" else payload.target_port
    tp.last_error = None
    _audit(db, admin.id, "SSH_TUNNEL_PROFILE_UPDATED", tp.name, f"type={tp.tunnel_type}, listen={tp.listen_port}")
    db.commit()
    db.refresh(tp)
    return _serialize_tunnel_profile(tp, {host.id: host})


@router.delete("/api/terminal/tunnels/profiles/{tunnel_profile_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_tunnel_profile(
    tunnel_profile_id: int,
    db: Session = Depends(get_db),
    admin: User = Depends(require_admin),
):
    tp = db.query(SshTunnelProfile).filter(SshTunnelProfile.id == tunnel_profile_id).first()
    if not tp:
        raise HTTPException(status_code=404, detail="Tunnel profile not found")
    if tp.created_by is not None and tp.created_by != admin.id:
        raise HTTPException(status_code=403, detail="Not authorized to delete this tunnel profile")
    if tp.active_tunnel_id:
        await stop_active_tunnel_async(tp.active_tunnel_id)
    _audit(db, admin.id, "SSH_TUNNEL_PROFILE_DELETED", tp.name, f"id={tp.id}")
    db.delete(tp)
    db.commit()


@router.post("/api/terminal/tunnels/profiles/{tunnel_profile_id}/start")
async def start_tunnel_profile(
    tunnel_profile_id: int,
    db: Session = Depends(get_db),
    admin: User = Depends(require_admin),
):
    tp = db.query(SshTunnelProfile).filter(SshTunnelProfile.id == tunnel_profile_id).first()
    if not tp:
        raise HTTPException(status_code=404, detail="Tunnel profile not found")
    if tp.created_by is not None and tp.created_by != admin.id:
        raise HTTPException(status_code=403, detail="Not authorized to start this tunnel profile")
    if tp.active_tunnel_id and tp.active_tunnel_id in get_active_tunnels():
        raise HTTPException(status_code=409, detail="Tunnel profile is already running")

    validate_tunnel_config(tp.tunnel_type, tp.bind_address, tp.listen_port, tp.target_host, tp.target_port)

    # Check in-memory port conflict for local/dynamic tunnels before opening SSH
    if tp.tunnel_type in {"local", "dynamic"}:
        for active in get_active_tunnels().values():
            if (
                active.get("tunnel_type") in {"local", "dynamic"}
                and active.get("bind_address") == tp.bind_address
                and active.get("listen_port") == tp.listen_port
            ):
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail=f"Listen port {tp.listen_port} is already used by an active tunnel on {tp.bind_address}.",
                )

    host, fp, user, port, auth_kwargs = _resolve_connect_target(
        db, tp.host_id, tp.profile_id, tp.ssh_username, tp.ssh_port, admin
    )
    try:
        tid, actual_port = await _open_tunnel_listener(
            host,
            fp,
            user,
            port,
            auth_kwargs,
            tp.tunnel_type,
            tp.bind_address,
            tp.listen_port,
            tp.target_host,
            tp.target_port,
            owner_id=admin.id,
            tunnel_profile_id=tp.id,
        )
        tp.status = "active"
        tp.active_tunnel_id = tid
        tp.last_started_at = datetime.now(timezone.utc)
        tp.last_error = None
        _audit(db, admin.id, "SSH_TUNNEL_STARTED", host.hostname, f"profile={tp.name}, id={tid}, type={tp.tunnel_type}")
        db.commit()
        return {"tunnel_id": tid, "profile_id": tp.id, "status": "active", "listen_port": actual_port}
    except OSError as exc:
        if exc.errno == errno.EADDRINUSE:
            msg = f"Listen port {tp.listen_port} is already in use on {tp.bind_address}."
            code = status.HTTP_409_CONFLICT
        else:
            code, msg = classify_ssh_error(exc, "SSH tunnel")
        tp.status = "failed"
        tp.active_tunnel_id = None
        tp.last_error = msg
        _audit(db, admin.id, "SSH_TUNNEL_FAILED", host.hostname, f"profile={tp.name} err={msg}")
        db.commit()
        raise HTTPException(status_code=code, detail=msg)
    except Exception as exc:
        code, msg = classify_ssh_error(exc, "SSH tunnel")
        tp.status = "failed"
        tp.active_tunnel_id = None
        tp.last_error = msg
        _audit(db, admin.id, "SSH_TUNNEL_FAILED", host.hostname, f"profile={tp.name} err={msg}")
        db.commit()
        raise HTTPException(status_code=code, detail=msg)


@router.post("/api/terminal/tunnels/profiles/{tunnel_profile_id}/stop")
async def stop_tunnel_profile(
    tunnel_profile_id: int,
    db: Session = Depends(get_db),
    admin: User = Depends(require_admin),
):
    tp = db.query(SshTunnelProfile).filter(SshTunnelProfile.id == tunnel_profile_id).first()
    if not tp:
        raise HTTPException(status_code=404, detail="Tunnel profile not found")
    if tp.created_by is not None and tp.created_by != admin.id:
        raise HTTPException(status_code=403, detail="Not authorized to stop this tunnel profile")
    if tp.active_tunnel_id:
        await stop_active_tunnel_async(tp.active_tunnel_id)
    tp.status = "stopped"
    tp.active_tunnel_id = None
    _audit(db, admin.id, "SSH_TUNNEL_STOPPED", tp.name, "Stopped by administrator")
    db.commit()
    return {"profile_id": tp.id, "status": "stopped"}


@router.get("/api/terminal/tunnels")
def list_active_tunnels(admin: User = Depends(require_admin)):
    return [
        {
            "tunnel_id": tid,
            "host_id": t["host_id"],
            "tunnel_profile_id": t.get("tunnel_profile_id"),
            "tunnel_type": t["tunnel_type"],
            "bind_address": t["bind_address"],
            "listen_port": t["listen_port"],
            "target_host": t["target_host"],
            "target_port": t["target_port"],
            "status": "active",
        }
        for tid, t in get_active_tunnels().items()
        if t.get("owner_id") == admin.id
    ]


@router.post("/api/terminal/tunnels/start", status_code=status.HTTP_201_CREATED)
async def start_ssh_tunnel(
    payload: TunnelStartIn,
    db: Session = Depends(get_db),
    admin: User = Depends(require_admin),
):
    validate_tunnel_config(
        payload.tunnel_type,
        payload.bind_address,
        payload.listen_port,
        payload.target_host,
        payload.target_port,
    )
    host, fp, user, port, auth_kwargs = _resolve_connect_target(
        db, payload.host_id, payload.profile_id, payload.ssh_username, payload.ssh_port, admin
    )
    try:
        tid, actual_port = await _open_tunnel_listener(
            host,
            fp,
            user,
            port,
            auth_kwargs,
            payload.tunnel_type,
            payload.bind_address,
            payload.listen_port,
            payload.target_host,
            payload.target_port,
            owner_id=admin.id,
        )
        _audit(db, admin.id, "SSH_TUNNEL_STARTED", host.hostname, f"id={tid}, type={payload.tunnel_type}")
        db.commit()
        return {"tunnel_id": tid, "status": "active", "listen_port": actual_port}
    except OSError as exc:
        if exc.errno == errno.EADDRINUSE:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=f"Listen port {payload.listen_port} is already in use on {payload.bind_address}.",
            )
        code, msg = classify_ssh_error(exc, "SSH tunnel")
        raise HTTPException(status_code=code, detail=msg)
    except Exception as exc:
        code, msg = classify_ssh_error(exc, "SSH tunnel")
        raise HTTPException(status_code=code, detail=msg)


@router.post("/api/terminal/tunnels/{tunnel_id}/stop")
async def stop_ssh_tunnel(
    tunnel_id: str,
    db: Session = Depends(get_db),
    admin: User = Depends(require_admin),
):
    existing = get_active_tunnels().get(tunnel_id)
    if not existing:
        raise HTTPException(status_code=404, detail="Active tunnel not found")
    if existing.get("owner_id") != admin.id:
        raise HTTPException(status_code=403, detail="Not authorized to stop this tunnel")
    await stop_active_tunnel_async(tunnel_id)
    tp = db.query(SshTunnelProfile).filter(SshTunnelProfile.active_tunnel_id == tunnel_id).first()
    if tp:
        tp.status = "stopped"
        tp.active_tunnel_id = None
    _audit(db, admin.id, "SSH_TUNNEL_STOPPED", f"tunnel:{tunnel_id}", "Stopped by administrator")
    db.commit()
    return {"tunnel_id": tunnel_id, "status": "stopped"}


# ---------------------------------------------------------------------------
# Windows WinRM PowerShell Execution (preserved from Phase 5.2)
# ---------------------------------------------------------------------------

class WinrmExecIn(BaseModel):
    host_id: int
    username: str = Field(..., min_length=1, max_length=128)
    password: str = Field(..., min_length=1)
    command: str = Field(..., min_length=1, max_length=2000)
    port: int = Field(default=5985, ge=1, le=65535)
    transport: str = Field(default="ntlm", pattern="^(ntlm|kerberos|basic)$")
    verify_tls: bool = True


@router.post("/api/terminal/winrm/execute")
def execute_winrm_powershell(
    payload: WinrmExecIn,
    db: Session = Depends(get_db),
    admin: User = Depends(require_admin),
):
    host = db.query(InventoryHost).filter(InventoryHost.id == payload.host_id).first()
    if not host or host.connection_type != "winrm":
        raise HTTPException(status_code=404, detail="Windows WinRM inventory host not found")

    cert_mode = "validate" if payload.verify_tls else "ignore"
    tmp_path: Path | None = None
    try:
        with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False) as tmp:
            os.chmod(tmp.name, 0o600)
            json.dump(
                {
                    "ansible_connection": "winrm",
                    "ansible_port": payload.port,
                    "ansible_winrm_transport": payload.transport,
                    "ansible_winrm_server_cert_validation": cert_mode,
                    "ansible_user": payload.username,
                    "ansible_password": payload.password,
                },
                tmp,
            )
            tmp_path = Path(tmp.name)

        res = subprocess.run(
            [
                "ansible",
                host.ip_address,
                "-i",
                f"{host.ip_address},",
                "-m",
                "ansible.windows.win_shell",
                "-a",
                payload.command,
                "-e",
                f"@{tmp_path}",
            ],
            capture_output=True,
            text=True,
            timeout=30,
        )
        _audit(db, admin.id, "WINRM_POWERSHELL_EXEC", host.hostname, f"rc={res.returncode}")
        db.commit()
        return {
            "host_id": host.id,
            "hostname": host.hostname,
            "returncode": res.returncode,
            "stdout": redact_secrets(res.stdout),
            "stderr": redact_secrets(res.stderr),
        }
    finally:
        if tmp_path and tmp_path.exists():
            tmp_path.unlink(missing_ok=True)
