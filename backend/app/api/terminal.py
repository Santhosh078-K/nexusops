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
    consume_ws_ticket,
    enforce_session_limit,
    fetch_ssh_fingerprint,
    issue_ws_ticket,
    register_active_connection,
    unregister_active_connection,
    verify_known_host_fingerprint,
)

settings = get_settings()
router = APIRouter(tags=["Remote SSH Terminal"])


def _audit(db: Session, user_id: Optional[int], action: str, target: str, details: str) -> None:
    db.add(AuditLog(user_id=user_id, action=action, target=target, details=details))


class ApproveFingerprintIn(BaseModel):
    port: int = Field(default=22, ge=1, le=65535)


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


@router.post("/api/terminal/hosts/{host_id}/fingerprint/approve")
async def approve_host_fingerprint(
    host_id: int,
    payload: ApproveFingerprintIn,
    db: Session = Depends(get_db),
    admin: User = Depends(require_admin),
):
    host = db.query(InventoryHost).filter(InventoryHost.id == host_id).first()
    if not host or host.connection_type != "ssh":
        raise HTTPException(status_code=404, detail="Linux SSH inventory host not found")

    fp = await fetch_ssh_fingerprint(host.ip_address, payload.port)
    existing = db.query(SshHostFingerprint).filter(SshHostFingerprint.host_id == host.id).first()
    if existing:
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

    ticket = issue_ws_ticket(
        session_uuid=session_uuid,
        user_id=admin.id,
        host_id=host.id,
        ssh_username=payload.ssh_username,
        ssh_port=payload.ssh_port,
    )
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
    if origin and origin not in settings.cors_origins_list:
        await websocket.close(code=1008)
        return

    ticket_data = consume_ws_ticket(ticket, session_uuid)
    if not ticket_data:
        await websocket.close(code=1008)
        return

    await websocket.accept()

    db = SessionLocal()
    conn: Optional[asyncssh.SSHClientConnection] = None
    try:
        sess = db.query(RemoteTerminalSession).filter(RemoteTerminalSession.session_uuid == session_uuid).first()
        host = db.query(InventoryHost).filter(InventoryHost.id == ticket_data.host_id).first()
        if not sess or not host or sess.user_id != ticket_data.user_id:
            await websocket.send_text("\r\n[NexusOps] Unauthorized or invalid session.\r\n")
            await websocket.close(code=1008)
            return

        presented_fp = await fetch_ssh_fingerprint(host.ip_address, ticket_data.ssh_port)
        verify_known_host_fingerprint(db, host.id, presented_fp)

        priv_key = SSH_KEY_DIR / "nexusops_ed25519"
        client_keys = [str(priv_key)] if priv_key.exists() else []

        conn = await asyncssh.connect(
            host.ip_address,
            port=ticket_data.ssh_port,
            username=ticket_data.ssh_username,
            client_keys=client_keys,
            known_hosts=None,  # Already strictly verified via verify_known_host_fingerprint above
        )
        register_active_connection(session_uuid, conn)

        sess.status = "active"
        _audit(db, ticket_data.user_id, "TERMINAL_CONNECTED", host.hostname, f"session={session_uuid}")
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

        await asyncio.wait_for(
            asyncio.gather(read_ssh(), read_ws()),
            timeout=MAX_SESSION_DURATION_SECONDS,
        )
    except HTTPException as exc:
        await websocket.send_text(f"\r\n[NexusOps Security] {exc.detail}\r\n")
    except Exception as exc:
        await websocket.send_text(f"\r\n[NexusOps] SSH connection error: {exc}\r\n")
    finally:
        unregister_active_connection(session_uuid)
        sess = db.query(RemoteTerminalSession).filter(RemoteTerminalSession.session_uuid == session_uuid).first()
        if sess and sess.status in {"pending", "active"}:
            sess.status = "closed"
            sess.ended_at = datetime.now(timezone.utc)
            sess.close_reason = "Disconnected"
            _audit(db, ticket_data.user_id, "TERMINAL_DISCONNECTED", session_uuid, "Session ended")
            db.commit()
        db.close()
        try:
            await websocket.close()
        except Exception:
            pass
