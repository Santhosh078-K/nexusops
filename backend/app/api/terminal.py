import asyncio
import json
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

import asyncssh
from fastapi import APIRouter, Depends, HTTPException, WebSocket, WebSocketDisconnect, status
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.database import SessionLocal, get_db
from app.core.deps import require_admin, require_viewer
from app.models.models import (
    AuditLog,
    InventoryHost,
    RemoteTerminalSession,
    SshHostFingerprint,
    User,
)
from app.services.onboarding_service import SSH_KEY_DIR
from app.services.terminal_service import (
    IDLE_TIMEOUT_SECONDS,
    MAX_SESSION_DURATION_SECONDS,
    PinnedHostKeyClient,
    build_ssh_auth_kwargs,
    consume_ws_ticket_db,
    enforce_session_limit,
    fetch_ssh_fingerprint,
    issue_ws_ticket_db,
    register_active_connection,
    unregister_active_connection,
)

settings = get_settings()
router = APIRouter(tags=["Remote SSH Terminal"])


def _audit(db: Session, user_id: Optional[int], action: str, target: str, details: str) -> None:
    db.add(AuditLog(user_id=user_id, action=action, target=target, details=details))


class ApproveFingerprintIn(BaseModel):
    port: int = Field(default=22, ge=1, le=65535)
    expected_fingerprint: str = Field(..., min_length=10, max_length=128)
    confirmed: bool = False
    rotate: bool = False


class CreateSessionIn(BaseModel):
    host_id: int
    ssh_username: str = Field(..., min_length=1, max_length=128)
    ssh_port: int = Field(default=22, ge=1, le=65535)


@router.get("/api/terminal/hosts")
def list_linux_terminal_hosts(db: Session = Depends(get_db), _: User = Depends(require_admin)):
    hosts = db.query(InventoryHost).filter(InventoryHost.connection_type == "ssh").all()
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
        }
        for h in hosts
    ]


@router.get("/api/terminal/hosts/{host_id}/fingerprint/inspect")
async def inspect_host_fingerprint(
    host_id: int,
    port: int = 22,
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
    if payload.expected_fingerprint != fp:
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
        existing.fingerprint_sha256 = fp
        existing.port = payload.port
        existing.approved_by = admin.id
        existing.approved_at = datetime.now(timezone.utc)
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


@router.post("/api/terminal/sessions", status_code=status.HTTP_201_CREATED)
def create_terminal_session(
    payload: CreateSessionIn,
    db: Session = Depends(get_db),
    admin: User = Depends(require_admin),
):
    host = db.query(InventoryHost).filter(InventoryHost.id == payload.host_id).first()
    if not host or host.connection_type != "ssh":
        raise HTTPException(status_code=404, detail="Linux SSH inventory host not found")

    fp = db.query(SshHostFingerprint).filter(SshHostFingerprint.host_id == host.id).first()
    if not fp:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Host SSH fingerprint is not verified. Approve host key before connecting.",
        )

    enforce_session_limit(db, admin.id)

    session_uuid = str(uuid.uuid4())
    sess = RemoteTerminalSession(
        session_uuid=session_uuid,
        host_id=host.id,
        user_id=admin.id,
        ssh_username=payload.ssh_username,
        ssh_port=payload.ssh_port,
        status="pending",
    )
    db.add(sess)
    _audit(db, admin.id, "TERMINAL_SESSION_CREATED", host.hostname, f"session={session_uuid}")
    db.commit()
    db.refresh(sess)

    ticket = issue_ws_ticket_db(db, sess)
    return {"session_uuid": session_uuid, "ws_ticket": ticket, "host_id": host.id}


@router.get("/api/terminal/sessions")
def list_terminal_sessions(db: Session = Depends(get_db), admin: User = Depends(require_admin)):
    rows = db.query(RemoteTerminalSession).order_by(RemoteTerminalSession.id.desc()).limit(50).all()
    return [
        {
            "id": r.id,
            "session_uuid": r.session_uuid,
            "host_id": r.host_id,
            "user_id": r.user_id,
            "ssh_username": r.ssh_username,
            "ssh_port": r.ssh_port,
            "status": r.status,
            "started_at": r.started_at.isoformat(),
            "ended_at": r.ended_at.isoformat() if r.ended_at else None,
            "close_reason": r.close_reason,
        }
        for r in rows
    ]


@router.post("/api/terminal/sessions/{session_uuid}/close")
def close_terminal_session(
    session_uuid: str,
    db: Session = Depends(get_db),
    admin: User = Depends(require_admin),
):
    sess = db.query(RemoteTerminalSession).filter(RemoteTerminalSession.session_uuid == session_uuid).first()
    if not sess:
        raise HTTPException(status_code=404, detail="Terminal session not found")
    unregister_active_connection(session_uuid)
    sess.status = "closed"
    sess.ended_at = datetime.now(timezone.utc)
    sess.close_reason = "Terminated by administrator"
    _audit(db, admin.id, "TERMINAL_SESSION_CLOSED", session_uuid, "Closed via API")
    db.commit()
    return {"session_uuid": session_uuid, "status": "closed"}


@router.websocket("/ws/terminal/{session_uuid}")
async def terminal_websocket(websocket: WebSocket, session_uuid: str, ticket: str = ""):
    origin = websocket.headers.get("origin")
    if not origin or origin not in settings.cors_origins_list:
        await websocket.close(code=1008)
        return

    db = SessionLocal()
    conn: Optional[asyncssh.SSHClientConnection] = None
    user_id: Optional[int] = None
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
            await websocket.send_text("\r\n[NexusOps] Host or approved fingerprint not found.\r\n")
            await websocket.close(code=1008)
            return

        priv_key = SSH_KEY_DIR / "nexusops_ed25519"
        auth_kwargs = build_ssh_auth_kwargs(db, sess.profile_id, priv_key)

        conn = await asyncssh.connect(
            host.ip_address,
            port=sess.ssh_port,
            username=sess.ssh_username,
            client_factory=lambda: PinnedHostKeyClient(fp.fingerprint_sha256),
            **auth_kwargs,
        )
        register_active_connection(session_uuid, conn)

        sess.status = "active"
        _audit(db, user_id, "TERMINAL_CONNECTED", host.hostname, f"session={session_uuid}")
        db.commit()

        process = await conn.create_process(term_type="xterm-256color", term_size=(120, 32))

        async def read_ssh():
            try:
                while True:
                    data = await process.stdout.read(4096)
                    if not data:
                        break
                    await websocket.send_text(data)
            except Exception:
                pass

        async def read_ws():
            try:
                while True:
                    msg = await asyncio.wait_for(websocket.receive_text(), timeout=IDLE_TIMEOUT_SECONDS)
                    if msg.startswith("{") and '"resize"' in msg:
                        try:
                            parsed = json.loads(msg)
                            if "resize" in parsed:
                                cols = int(parsed["resize"].get("cols", 120))
                                rows = int(parsed["resize"].get("rows", 32))
                                process.change_terminal_size(cols, rows)
                                continue
                        except Exception:
                            pass
                    process.stdin.write(msg)
            except asyncio.TimeoutError:
                await websocket.send_text("\r\n[NexusOps] Session idle timeout reached.\r\n")
            except WebSocketDisconnect:
                pass

        tasks = [asyncio.create_task(read_ssh()), asyncio.create_task(read_ws())]
        try:
            done, pending = await asyncio.wait(
                tasks,
                timeout=MAX_SESSION_DURATION_SECONDS,
                return_when=asyncio.FIRST_COMPLETED,
            )
            for t in pending:
                t.cancel()
            await asyncio.gather(*pending, return_exceptions=True)
        finally:
            try:
                process.close()
            except Exception:
                pass
    except HTTPException:
        await websocket.send_text("\r\n[NexusOps Security] Connection rejected.\r\n")
    except Exception:
        await websocket.send_text("\r\n[NexusOps] SSH authentication or connection failed.\r\n")
    finally:
        unregister_active_connection(session_uuid)
        sess = db.query(RemoteTerminalSession).filter(RemoteTerminalSession.session_uuid == session_uuid).first()
        if sess and sess.status in {"pending", "active"}:
            sess.status = "closed"
            sess.ended_at = datetime.now(timezone.utc)
            sess.close_reason = "Disconnected"
            _audit(db, user_id, "TERMINAL_DISCONNECTED", session_uuid, "Session ended")
            db.commit()
        db.close()
        try:
            await websocket.close()
        except Exception:
            pass


# ---------------------------------------------------------------------------
# Bitvise-Style Connection Profiles & SFTP File Manager
# ---------------------------------------------------------------------------

class ConnectionProfileIn(BaseModel):
    name: str = Field(..., min_length=1, max_length=128)
    host_id: int
    ssh_username: str = Field(..., min_length=1, max_length=128)
    ssh_port: int = Field(default=22, ge=1, le=65535)
    auth_method: str = Field(default="ssh_key", pattern="^(ssh_key|password)$")
    font_size: int = Field(default=13, ge=10, le=24)


@router.get("/api/terminal/profiles")
def list_connection_profiles(db: Session = Depends(get_db), _: User = Depends(require_admin)):
    from app.models.models import ConnectionProfile

    rows = db.query(ConnectionProfile).order_by(ConnectionProfile.id.desc()).all()
    return [
        {
            "id": p.id,
            "name": p.name,
            "host_id": p.host_id,
            "ssh_username": p.ssh_username,
            "ssh_port": p.ssh_port,
            "auth_method": p.auth_method,
            "font_size": p.font_size,
        }
        for p in rows
    ]


@router.post("/api/terminal/profiles", status_code=status.HTTP_201_CREATED)
def create_connection_profile(
    payload: ConnectionProfileIn,
    db: Session = Depends(get_db),
    admin: User = Depends(require_admin),
):
    from app.models.models import ConnectionProfile

    if db.query(ConnectionProfile).filter(ConnectionProfile.name == payload.name).first():
        raise HTTPException(status_code=409, detail="Profile name already exists")
    prof = ConnectionProfile(**payload.model_dump(), created_by=admin.id)
    db.add(prof)
    _audit(db, admin.id, "SSH_PROFILE_CREATED", prof.name, f"host_id={prof.host_id}")
    db.commit()
    db.refresh(prof)
    return {"id": prof.id, "name": prof.name}


def _validate_remote_path(path: str) -> str:
    cleaned = (path or "/").strip()
    if ".." in cleaned.split("/"):
        raise HTTPException(status_code=400, detail="Path traversal ('..') is not permitted")
    return cleaned


@router.get("/api/terminal/sftp/{host_id}/list")
async def sftp_list_directory(
    host_id: int,
    path: str = "/",
    ssh_username: str = "ansible",
    ssh_port: int = 22,
    db: Session = Depends(get_db),
    admin: User = Depends(require_admin),
):
    safe_path = _validate_remote_path(path)
    host = db.query(InventoryHost).filter(InventoryHost.id == host_id).first()
    fp = db.query(SshHostFingerprint).filter(SshHostFingerprint.host_id == host_id).first()
    if not host or not fp:
        raise HTTPException(status_code=403, detail="Host not found or SSH fingerprint not verified")

    priv_key = SSH_KEY_DIR / "nexusops_ed25519"
    client_keys = [str(priv_key)] if priv_key.exists() else []
    try:
        async with asyncssh.connect(
            host.ip_address,
            port=ssh_port,
            username=ssh_username,
            client_keys=client_keys,
            client_factory=lambda: PinnedHostKeyClient(fp.fingerprint_sha256),
        ) as conn:
            async with conn.start_sftp_client() as sftp:
                entries = await sftp.readdir(safe_path)
                items = [
                    {
                        "filename": e.filename,
                        "is_dir": bool(e.attrs.type == asyncssh.FILEXFER_TYPE_DIRECTORY),
                        "size": e.attrs.size or 0,
                        "permissions": oct(e.attrs.permissions or 0)[-3:],
                    }
                    for e in entries
                    if e.filename not in {".", ".."}
                ]
                _audit(db, admin.id, "SFTP_LIST", host.hostname, f"path={safe_path}")
                db.commit()
                return {"path": safe_path, "items": items}
    except Exception:
        raise HTTPException(status_code=502, detail="SFTP connection or directory listing failed")


class SftpMkdirIn(BaseModel):
    path: str = Field(..., min_length=1, max_length=512)
    ssh_username: str = Field(default="ansible", min_length=1, max_length=128)
    ssh_port: int = Field(default=22, ge=1, le=65535)


class SftpDeleteIn(BaseModel):
    path: str = Field(..., min_length=1, max_length=512)
    confirmed: bool = False
    ssh_username: str = Field(default="ansible", min_length=1, max_length=128)
    ssh_port: int = Field(default=22, ge=1, le=65535)


@router.post("/api/terminal/sftp/{host_id}/mkdir")
async def sftp_mkdir(
    host_id: int,
    payload: SftpMkdirIn,
    db: Session = Depends(get_db),
    admin: User = Depends(require_admin),
):
    safe_path = _validate_remote_path(payload.path)
    host = db.query(InventoryHost).filter(InventoryHost.id == host_id).first()
    fp = db.query(SshHostFingerprint).filter(SshHostFingerprint.host_id == host_id).first()
    if not host or not fp:
        raise HTTPException(status_code=403, detail="Host not found or SSH fingerprint not verified")
    priv_key = SSH_KEY_DIR / "nexusops_ed25519"
    client_keys = [str(priv_key)] if priv_key.exists() else []
    try:
        async with asyncssh.connect(
            host.ip_address,
            port=payload.ssh_port,
            username=payload.ssh_username,
            client_keys=client_keys,
            client_factory=lambda: PinnedHostKeyClient(fp.fingerprint_sha256),
        ) as conn:
            async with conn.start_sftp_client() as sftp:
                await sftp.mkdir(safe_path)
                _audit(db, admin.id, "SFTP_MKDIR", host.hostname, f"path={safe_path}")
                db.commit()
                return {"status": "created", "path": safe_path}
    except Exception:
        raise HTTPException(status_code=502, detail="SFTP mkdir failed")


@router.post("/api/terminal/sftp/{host_id}/delete")
async def sftp_delete(
    host_id: int,
    payload: SftpDeleteIn,
    db: Session = Depends(get_db),
    admin: User = Depends(require_admin),
):
    if not payload.confirmed:
        raise HTTPException(status_code=400, detail="Explicit confirmation required to delete remote file")
    safe_path = _validate_remote_path(payload.path)
    if safe_path in {"/", "/etc", "/bin", "/usr", "/var", "/home"}:
        raise HTTPException(status_code=403, detail="Cannot delete protected system directory")
    host = db.query(InventoryHost).filter(InventoryHost.id == host_id).first()
    fp = db.query(SshHostFingerprint).filter(SshHostFingerprint.host_id == host_id).first()
    if not host or not fp:
        raise HTTPException(status_code=403, detail="Host not found or SSH fingerprint not verified")
    priv_key = SSH_KEY_DIR / "nexusops_ed25519"
    client_keys = [str(priv_key)] if priv_key.exists() else []
    try:
        async with asyncssh.connect(
            host.ip_address,
            port=payload.ssh_port,
            username=payload.ssh_username,
            client_keys=client_keys,
            client_factory=lambda: PinnedHostKeyClient(fp.fingerprint_sha256),
        ) as conn:
            async with conn.start_sftp_client() as sftp:
                await sftp.remove(safe_path)
                _audit(db, admin.id, "SFTP_DELETE", host.hostname, f"path={safe_path}")
                db.commit()
                return {"status": "deleted", "path": safe_path}
    except Exception:
        raise HTTPException(status_code=502, detail="SFTP delete failed")


class TunnelValidateIn(BaseModel):
    host_id: int
    tunnel_type: str = Field(..., pattern="^(local|remote|dynamic)$")
    bind_address: str = Field(default="127.0.0.1")
    listen_port: int = Field(..., ge=1024, le=65535)
    target_host: Optional[str] = "127.0.0.1"
    target_port: Optional[int] = Field(default=None, ge=1, le=65535)


@router.post("/api/terminal/tunnels/validate")
def validate_ssh_tunnel(
    payload: TunnelValidateIn,
    db: Session = Depends(get_db),
    admin: User = Depends(require_admin),
):
    if payload.bind_address not in {"127.0.0.1", "localhost"}:
        raise HTTPException(
            status_code=403,
            detail="Unrestricted bind_address is forbidden; bind to 127.0.0.1 or localhost only",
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


# ---------------------------------------------------------------------------
# Phase 5.2: Profile Update/Delete, SFTP Rename/Chmod/Upload/Download,
# Real SSH Port Forwarding, and Windows WinRM Execution
# ---------------------------------------------------------------------------

from fastapi import File, UploadFile
from fastapi.responses import Response


@router.put("/api/terminal/profiles/{profile_id}")
def update_connection_profile(
    profile_id: int,
    payload: ConnectionProfileIn,
    db: Session = Depends(get_db),
    admin: User = Depends(require_admin),
):
    from app.models.models import ConnectionProfile

    prof = db.query(ConnectionProfile).filter(ConnectionProfile.id == profile_id).first()
    if not prof:
        raise HTTPException(status_code=404, detail="Connection profile not found")
    for k, v in payload.model_dump().items():
        setattr(prof, k, v)
    _audit(db, admin.id, "SSH_PROFILE_UPDATED", prof.name, f"host_id={prof.host_id}")
    db.commit()
    return {"id": prof.id, "name": prof.name}


@router.delete("/api/terminal/profiles/{profile_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_connection_profile(
    profile_id: int,
    db: Session = Depends(get_db),
    admin: User = Depends(require_admin),
):
    from app.models.models import ConnectionProfile

    prof = db.query(ConnectionProfile).filter(ConnectionProfile.id == profile_id).first()
    if not prof:
        raise HTTPException(status_code=404, detail="Connection profile not found")
    _audit(db, admin.id, "SSH_PROFILE_DELETED", prof.name, f"id={prof.id}")
    db.delete(prof)
    db.commit()


class SftpRenameIn(BaseModel):
    old_path: str = Field(..., min_length=1, max_length=512)
    new_path: str = Field(..., min_length=1, max_length=512)
    ssh_username: str = Field(default="ansible", min_length=1, max_length=128)
    ssh_port: int = Field(default=22, ge=1, le=65535)


class SftpChmodIn(BaseModel):
    path: str = Field(..., min_length=1, max_length=512)
    mode: int = Field(..., ge=0, le=0o777)
    ssh_username: str = Field(default="ansible", min_length=1, max_length=128)
    ssh_port: int = Field(default=22, ge=1, le=65535)


@router.post("/api/terminal/sftp/{host_id}/rename")
async def sftp_rename(
    host_id: int,
    payload: SftpRenameIn,
    db: Session = Depends(get_db),
    admin: User = Depends(require_admin),
):
    old_p = _validate_remote_path(payload.old_path)
    new_p = _validate_remote_path(payload.new_path)
    host = db.query(InventoryHost).filter(InventoryHost.id == host_id).first()
    fp = db.query(SshHostFingerprint).filter(SshHostFingerprint.host_id == host_id).first()
    if not host or not fp:
        raise HTTPException(status_code=403, detail="Host not found or SSH fingerprint not verified")
    priv_key = SSH_KEY_DIR / "nexusops_ed25519"
    client_keys = [str(priv_key)] if priv_key.exists() else []
    try:
        async with asyncssh.connect(
            host.ip_address,
            port=payload.ssh_port,
            username=payload.ssh_username,
            client_keys=client_keys,
            client_factory=lambda: PinnedHostKeyClient(fp.fingerprint_sha256),
        ) as conn:
            async with conn.start_sftp_client() as sftp:
                await sftp.rename(old_p, new_p)
                _audit(db, admin.id, "SFTP_RENAME", host.hostname, f"{old_p} -> {new_p}")
                db.commit()
                return {"status": "renamed", "old_path": old_p, "new_path": new_p}
    except Exception:
        raise HTTPException(status_code=502, detail="SFTP rename failed")


@router.post("/api/terminal/sftp/{host_id}/chmod")
async def sftp_chmod(
    host_id: int,
    payload: SftpChmodIn,
    db: Session = Depends(get_db),
    admin: User = Depends(require_admin),
):
    safe_p = _validate_remote_path(payload.path)
    host = db.query(InventoryHost).filter(InventoryHost.id == host_id).first()
    fp = db.query(SshHostFingerprint).filter(SshHostFingerprint.host_id == host_id).first()
    if not host or not fp:
        raise HTTPException(status_code=403, detail="Host not found or SSH fingerprint not verified")
    priv_key = SSH_KEY_DIR / "nexusops_ed25519"
    client_keys = [str(priv_key)] if priv_key.exists() else []
    try:
        async with asyncssh.connect(
            host.ip_address,
            port=payload.ssh_port,
            username=payload.ssh_username,
            client_keys=client_keys,
            client_factory=lambda: PinnedHostKeyClient(fp.fingerprint_sha256),
        ) as conn:
            async with conn.start_sftp_client() as sftp:
                await sftp.chmod(safe_p, payload.mode)
                _audit(db, admin.id, "SFTP_CHMOD", host.hostname, f"{safe_p} mode={oct(payload.mode)}")
                db.commit()
                return {"status": "updated", "path": safe_p, "mode": oct(payload.mode)}
    except Exception:
        raise HTTPException(status_code=502, detail="SFTP chmod failed")


@router.post("/api/terminal/sftp/{host_id}/upload")
async def sftp_upload(
    host_id: int,
    remote_path: str,
    ssh_username: str = "ansible",
    ssh_port: int = 22,
    file: UploadFile = File(...),
    db: Session = Depends(get_db),
    admin: User = Depends(require_admin),
):
    safe_p = _validate_remote_path(remote_path)
    host = db.query(InventoryHost).filter(InventoryHost.id == host_id).first()
    fp = db.query(SshHostFingerprint).filter(SshHostFingerprint.host_id == host_id).first()
    if not host or not fp:
        raise HTTPException(status_code=403, detail="Host not found or SSH fingerprint not verified")
    data = await file.read()
    priv_key = SSH_KEY_DIR / "nexusops_ed25519"
    client_keys = [str(priv_key)] if priv_key.exists() else []
    try:
        async with asyncssh.connect(
            host.ip_address,
            port=ssh_port,
            username=ssh_username,
            client_keys=client_keys,
            client_factory=lambda: PinnedHostKeyClient(fp.fingerprint_sha256),
        ) as conn:
            async with conn.start_sftp_client() as sftp:
                async with sftp.open(safe_p, "wb") as rf:
                    await rf.write(data)
                _audit(db, admin.id, "SFTP_UPLOAD", host.hostname, f"path={safe_p}, bytes={len(data)}")
                db.commit()
                return {"status": "uploaded", "path": safe_p, "bytes": len(data)}
    except Exception:
        raise HTTPException(status_code=502, detail="SFTP upload failed")


@router.get("/api/terminal/sftp/{host_id}/download")
async def sftp_download(
    host_id: int,
    path: str,
    ssh_username: str = "ansible",
    ssh_port: int = 22,
    db: Session = Depends(get_db),
    admin: User = Depends(require_admin),
):
    safe_p = _validate_remote_path(path)
    host = db.query(InventoryHost).filter(InventoryHost.id == host_id).first()
    fp = db.query(SshHostFingerprint).filter(SshHostFingerprint.host_id == host_id).first()
    if not host or not fp:
        raise HTTPException(status_code=403, detail="Host not found or SSH fingerprint not verified")
    priv_key = SSH_KEY_DIR / "nexusops_ed25519"
    client_keys = [str(priv_key)] if priv_key.exists() else []
    try:
        async with asyncssh.connect(
            host.ip_address,
            port=ssh_port,
            username=ssh_username,
            client_keys=client_keys,
            client_factory=lambda: PinnedHostKeyClient(fp.fingerprint_sha256),
        ) as conn:
            async with conn.start_sftp_client() as sftp:
                async with sftp.open(safe_p, "rb") as rf:
                    content = await rf.read()
                _audit(db, admin.id, "SFTP_DOWNLOAD", host.hostname, f"path={safe_p}, bytes={len(content)}")
                db.commit()
                fname = Path(safe_p).name or "download.bin"
                return Response(
                    content=content,
                    media_type="application/octet-stream",
                    headers={"Content-Disposition": f'attachment; filename="{fname}"'},
                )
    except Exception:
        raise HTTPException(status_code=502, detail="SFTP download failed")


# ---------------------------------------------------------------------------
# Real AsyncSSH Port Forwarding & Windows WinRM PowerShell Execution
# ---------------------------------------------------------------------------

_ACTIVE_TUNNELS: dict[str, dict] = {}


class TunnelStartIn(TunnelValidateIn):
    ssh_username: str = Field(default="ansible", min_length=1, max_length=128)
    ssh_port: int = Field(default=22, ge=1, le=65535)


@router.get("/api/terminal/tunnels")
def list_active_tunnels(_: User = Depends(require_admin)):
    return [
        {
            "tunnel_id": tid,
            "host_id": t["host_id"],
            "tunnel_type": t["tunnel_type"],
            "bind_address": t["bind_address"],
            "listen_port": t["listen_port"],
            "target_host": t["target_host"],
            "target_port": t["target_port"],
            "status": "active",
        }
        for tid, t in _ACTIVE_TUNNELS.items()
    ]


@router.post("/api/terminal/tunnels/start", status_code=status.HTTP_201_CREATED)
async def start_ssh_tunnel(
    payload: TunnelStartIn,
    db: Session = Depends(get_db),
    admin: User = Depends(require_admin),
):
    if payload.bind_address not in {"127.0.0.1", "localhost"}:
        raise HTTPException(
            status_code=403,
            detail="Unrestricted bind_address is forbidden; bind to 127.0.0.1 or localhost only",
        )
    host = db.query(InventoryHost).filter(InventoryHost.id == payload.host_id).first()
    fp = db.query(SshHostFingerprint).filter(SshHostFingerprint.host_id == payload.host_id).first()
    if not host or not fp:
        raise HTTPException(status_code=403, detail="Host not found or SSH fingerprint not verified")

    priv_key = SSH_KEY_DIR / "nexusops_ed25519"
    client_keys = [str(priv_key)] if priv_key.exists() else []
    try:
        conn = await asyncssh.connect(
            host.ip_address,
            port=payload.ssh_port,
            username=payload.ssh_username,
            client_keys=client_keys,
            client_factory=lambda: PinnedHostKeyClient(fp.fingerprint_sha256),
        )
        if payload.tunnel_type == "local":
            listener = await conn.forward_local_port(
                payload.bind_address,
                payload.listen_port,
                payload.target_host or "127.0.0.1",
                payload.target_port or 80,
            )
        elif payload.tunnel_type == "remote":
            listener = await conn.forward_remote_port(
                payload.bind_address,
                payload.listen_port,
                payload.target_host or "127.0.0.1",
                payload.target_port or 80,
            )
        else:
            listener = await conn.forward_socks(payload.bind_address, payload.listen_port)

        tid = str(uuid.uuid4())
        _ACTIVE_TUNNELS[tid] = {
            "host_id": payload.host_id,
            "tunnel_type": payload.tunnel_type,
            "bind_address": payload.bind_address,
            "listen_port": listener.get_port() if hasattr(listener, "get_port") else payload.listen_port,
            "target_host": payload.target_host,
            "target_port": payload.target_port,
            "conn": conn,
            "listener": listener,
        }
        _audit(db, admin.id, "SSH_TUNNEL_STARTED", host.hostname, f"id={tid}, type={payload.tunnel_type}")
        db.commit()
        return {"tunnel_id": tid, "status": "active", "listen_port": _ACTIVE_TUNNELS[tid]["listen_port"]}
    except Exception:
        raise HTTPException(status_code=502, detail="Failed to start SSH tunnel")


@router.post("/api/terminal/tunnels/{tunnel_id}/stop")
def stop_ssh_tunnel(
    tunnel_id: str,
    db: Session = Depends(get_db),
    admin: User = Depends(require_admin),
):
    t = _ACTIVE_TUNNELS.pop(tunnel_id, None)
    if not t:
        raise HTTPException(status_code=404, detail="Active tunnel not found")
    try:
        t["listener"].close()
        t["conn"].close()
    except Exception:
        pass
    _audit(db, admin.id, "SSH_TUNNEL_STOPPED", f"tunnel:{tunnel_id}", "Stopped by administrator")
    db.commit()
    return {"tunnel_id": tunnel_id, "status": "stopped"}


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
    import os
    import subprocess
    import tempfile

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
            "stdout": res.stdout,
            "stderr": res.stderr,
        }
    finally:
        if tmp_path and tmp_path.exists():
            tmp_path.unlink(missing_ok=True)


# ---------------------------------------------------------------------------
# Phase 1: SSH Client Manager (Favourite, Duplicate, Test, Connect)
# ---------------------------------------------------------------------------

class ProfileSecretUpdateIn(BaseModel):
    password: Optional[str] = None
    private_key: Optional[str] = None
    passphrase: Optional[str] = None


@router.post("/api/terminal/profiles/{profile_id}/favorite")
def toggle_profile_favorite(
    profile_id: int,
    db: Session = Depends(get_db),
    admin: User = Depends(require_admin),
):
    from app.models.models import ConnectionProfile

    prof = db.query(ConnectionProfile).filter(ConnectionProfile.id == profile_id).first()
    if not prof:
        raise HTTPException(status_code=404, detail="Connection profile not found")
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
    from app.models.models import ConnectionProfile

    orig = db.query(ConnectionProfile).filter(ConnectionProfile.id == profile_id).first()
    if not orig:
        raise HTTPException(status_code=404, detail="Connection profile not found")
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
    from app.models.models import ConnectionProfile
    from app.services.enterprise_service import encrypt_secret

    prof = db.query(ConnectionProfile).filter(ConnectionProfile.id == profile_id).first()
    if not prof:
        raise HTTPException(status_code=404, detail="Connection profile not found")
    if payload.password is not None:
        prof.encrypted_password = encrypt_secret(payload.password)
    if payload.private_key is not None:
        prof.encrypted_private_key = encrypt_secret(payload.private_key)
    if payload.passphrase is not None:
        prof.encrypted_passphrase = encrypt_secret(payload.passphrase)
    _audit(db, admin.id, "SSH_PROFILE_CREDENTIALS_UPDATED", prof.name, "Encrypted credentials updated")
    db.commit()
    return {"id": prof.id, "status": "credentials_updated"}


@router.post("/api/terminal/profiles/{profile_id}/connect", status_code=status.HTTP_201_CREATED)
def connect_using_profile(
    profile_id: int,
    db: Session = Depends(get_db),
    admin: User = Depends(require_admin),
):
    from app.models.models import ConnectionProfile

    prof = db.query(ConnectionProfile).filter(ConnectionProfile.id == profile_id).first()
    if not prof:
        raise HTTPException(status_code=404, detail="Connection profile not found")
    host = db.query(InventoryHost).filter(InventoryHost.id == prof.host_id).first()
    fp = db.query(SshHostFingerprint).filter(SshHostFingerprint.host_id == prof.host_id).first()
    if not host or not fp:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Host not found or SSH fingerprint not verified",
        )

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
        "profile_id": prof.id,
    }


@router.get("/api/terminal/profiles/{profile_id}")
def get_connection_profile(
    profile_id: int,
    db: Session = Depends(get_db),
    _: User = Depends(require_admin),
):
    from app.models.models import ConnectionProfile

    p = db.query(ConnectionProfile).filter(ConnectionProfile.id == profile_id).first()
    if not p:
        raise HTTPException(status_code=404, detail="Connection profile not found")
    return {
        "id": p.id,
        "name": p.name,
        "host_id": p.host_id,
        "ssh_username": p.ssh_username,
        "ssh_port": p.ssh_port,
        "auth_method": p.auth_method,
        "font_size": p.font_size,
        "is_favorite": p.is_favorite,
        "description": p.description,
        "tags": p.tags,
        "last_connected_at": p.last_connected_at.isoformat() if p.last_connected_at else None,
    }


@router.post("/api/terminal/profiles/{profile_id}/test")
async def test_connection_profile(
    profile_id: int,
    db: Session = Depends(get_db),
    admin: User = Depends(require_admin),
):
    from app.models.models import ConnectionProfile

    prof = db.query(ConnectionProfile).filter(ConnectionProfile.id == profile_id).first()
    if not prof:
        raise HTTPException(status_code=404, detail="Connection profile not found")
    host = db.query(InventoryHost).filter(InventoryHost.id == prof.host_id).first()
    fp = db.query(SshHostFingerprint).filter(SshHostFingerprint.host_id == prof.host_id).first()
    if not host or not fp:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Host not found or SSH fingerprint not verified",
        )

    priv_key = SSH_KEY_DIR / "nexusops_ed25519"
    try:
        auth_kwargs = build_ssh_auth_kwargs(db, prof.id, priv_key)
        async with asyncssh.connect(
            host.ip_address,
            port=prof.ssh_port,
            username=prof.ssh_username,
            client_factory=lambda: PinnedHostKeyClient(fp.fingerprint_sha256),
            **auth_kwargs,
        ):
            pass
        _audit(db, admin.id, "SSH_PROFILE_TEST_SUCCESS", prof.name, f"host={host.hostname}")
        db.commit()
        return {"connected": True, "profile_id": prof.id, "hostname": host.hostname}
    except Exception:
        _audit(db, admin.id, "SSH_PROFILE_TEST_FAILED", prof.name, f"host={host.hostname}")
        db.commit()
        raise HTTPException(status_code=502, detail="SSH authentication or host-key verification failed")
