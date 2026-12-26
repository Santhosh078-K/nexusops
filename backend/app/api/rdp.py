import re
import uuid
from datetime import datetime, timezone
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, Field
from sqlalchemy import func, or_
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.database import get_db
from app.core.deps import require_admin
from app.models.models import AuditLog, InventoryHost, RdpConnectionProfile, RdpSession, User
from app.services.enterprise_service import (
    CredentialEncryptionError,
    decrypt_secret,
    encrypt_secret,
)
from app.services.guacamole_service import (
    GuacamoleError,
    check_guacamole_health,
    create_guacamole_rdp_session,
    is_guacamole_configured,
    revoke_guacamole_token,
)
from app.services.onboarding_service import test_tcp_connectivity
from app.services.software_service import redact_secrets

router = APIRouter(prefix="/api/rdp", tags=["Windows Remote Desktop (RDP)"])

_RESOLUTION_RE = re.compile(r"^(\d{3,5})x(\d{3,5})$")
_ALLOWED_COLOR_DEPTHS = {8, 16, 24, 32}


def _audit(db: Session, user_id: int, action: str, target: str, details: str) -> None:
    db.add(AuditLog(user_id=user_id, action=action, target=target, details=redact_secrets(details)))


def _parse_resolution(resolution: str) -> tuple[int, int]:
    match = _RESOLUTION_RE.match((resolution or "").strip())
    if not match:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Resolution must be formatted as WIDTHxHEIGHT (e.g. 1920x1080).",
        )
    width, height = int(match.group(1)), int(match.group(2))
    if width < 640 or height < 480 or width > 7680 or height > 4320:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Resolution dimensions must be between 640x480 and 7680x4320.",
        )
    return width, height


def _validate_color_depth(depth: int) -> None:
    if depth not in _ALLOWED_COLOR_DEPTHS:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="color_depth must be one of 8, 16, 24, or 32.",
        )


def _is_windows_host(host: InventoryHost) -> bool:
    if host.connection_type == "winrm":
        return True
    os_name = (host.operating_system or "").lower()
    return "win" in os_name


def _require_windows_host(
    db: Session, host_id: int, *, require_active: bool = True
) -> InventoryHost:
    host = db.query(InventoryHost).filter(InventoryHost.id == host_id).first()
    if not host or not _is_windows_host(host):
        raise HTTPException(status_code=404, detail="Windows inventory host not found")
    if require_active and not host.is_active:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Windows host '{host.hostname}' is inactive. Reactivate it in Inventory before connecting.",
        )
    return host


def _get_owned_rdp_profile(db: Session, profile_id: int, user: User) -> RdpConnectionProfile:
    prof = db.query(RdpConnectionProfile).filter(RdpConnectionProfile.id == profile_id).first()
    if not prof:
        raise HTTPException(status_code=404, detail="RDP profile not found")
    if prof.created_by is not None and prof.created_by != user.id:
        raise HTTPException(status_code=403, detail="Not authorized to access this RDP profile")
    return prof


def _serialize_rdp_profile(
    p: RdpConnectionProfile,
    host_map: dict[int, InventoryHost],
) -> dict:
    host = host_map.get(p.host_id)
    return {
        "id": p.id,
        "name": p.name,
        "host_id": p.host_id,
        "hostname": host.hostname if host else None,
        "ip_address": host.ip_address if host else None,
        "operating_system": host.operating_system if host else None,
        "host_status": host.status if host else "unknown",
        "host_active": bool(host.is_active) if host else False,
        "rdp_port": p.rdp_port,
        "username": p.username,
        "domain": p.domain,
        "resolution": p.resolution,
        "color_depth": p.color_depth,
        "clipboard_enabled": p.clipboard_enabled,
        "file_transfer_enabled": p.file_transfer_enabled,
        "nla_enabled": p.nla_enabled,
        "is_favorite": p.is_favorite,
        "has_password": bool(p.encrypted_password),
        "last_connected_at": p.last_connected_at.isoformat() if p.last_connected_at else None,
        "created_by": p.created_by,
        "created_at": p.created_at.isoformat() if p.created_at else None,
    }


class RdpProfileIn(BaseModel):
    name: str = Field(..., min_length=1, max_length=128)
    host_id: int
    rdp_port: int = Field(default=3389, ge=1, le=65535)
    username: str = Field(..., min_length=1, max_length=128)
    password: Optional[str] = None
    domain: Optional[str] = Field(default=None, max_length=128)
    resolution: str = Field(default="1920x1080", max_length=32)
    color_depth: int = Field(default=24)
    clipboard_enabled: bool = True
    file_transfer_enabled: bool = True
    nla_enabled: bool = True
    is_favorite: bool = False


class RdpProfileUpdateIn(BaseModel):
    name: Optional[str] = Field(default=None, min_length=1, max_length=128)
    host_id: Optional[int] = None
    rdp_port: Optional[int] = Field(default=None, ge=1, le=65535)
    username: Optional[str] = Field(default=None, min_length=1, max_length=128)
    password: Optional[str] = None
    domain: Optional[str] = Field(default=None, max_length=128)
    resolution: Optional[str] = Field(default=None, max_length=32)
    color_depth: Optional[int] = None
    clipboard_enabled: Optional[bool] = None
    file_transfer_enabled: Optional[bool] = None
    nla_enabled: Optional[bool] = None
    is_favorite: Optional[bool] = None


class RdpCredentialsUpdateIn(BaseModel):
    password: str = Field(..., min_length=1)
    domain: Optional[str] = Field(default=None, max_length=128)


@router.get("/status")
def get_rdp_gateway_status(_: User = Depends(require_admin)):
    settings = get_settings()
    return {
        "configured": is_guacamole_configured(),
        "public_url_configured": bool(settings.GUACAMOLE_PUBLIC_URL.strip()),
        "tls_verification_enabled": settings.GUACAMOLE_VERIFY_TLS,
        "token_ttl_seconds": settings.GUACAMOLE_TOKEN_TTL_SECONDS,
    }


@router.get("/gateway/health")
async def get_rdp_gateway_health(_: User = Depends(require_admin)):
    """Actively probe Guacamole web endpoint and /api/tokens availability."""
    return await check_guacamole_health()


@router.get("/hosts")
def list_windows_hosts(db: Session = Depends(get_db), _: User = Depends(require_admin)):
    hosts = (
        db.query(InventoryHost)
        .filter(
            InventoryHost.is_active.is_(True),
            or_(
                InventoryHost.connection_type == "winrm",
                func.lower(InventoryHost.operating_system).contains("win"),
            ),
        )
        .order_by(InventoryHost.hostname.asc())
        .all()
    )
    return [
        {
            "id": h.id,
            "hostname": h.hostname,
            "ip_address": h.ip_address,
            "operating_system": h.operating_system,
            "connection_type": h.connection_type,
            "status": h.status,
        }
        for h in hosts
    ]


@router.get("/profiles")
def list_rdp_profiles(
    search: Optional[str] = Query(default=None),
    favorites_only: bool = Query(default=False),
    recent_only: bool = Query(default=False),
    db: Session = Depends(get_db),
    admin: User = Depends(require_admin),
):
    query = db.query(RdpConnectionProfile).filter(
        or_(
            RdpConnectionProfile.created_by == admin.id,
            RdpConnectionProfile.created_by.is_(None),
        )
    )
    if favorites_only:
        query = query.filter(RdpConnectionProfile.is_favorite.is_(True))
    if recent_only:
        query = query.filter(RdpConnectionProfile.last_connected_at.is_not(None))
        rows = query.order_by(RdpConnectionProfile.last_connected_at.desc()).all()
    else:
        rows = query.order_by(
            RdpConnectionProfile.is_favorite.desc(),
            RdpConnectionProfile.id.desc(),
        ).all()

    host_ids = {p.host_id for p in rows}
    hosts = (
        db.query(InventoryHost).filter(InventoryHost.id.in_(host_ids)).all()
        if host_ids
        else []
    )
    host_map = {h.id: h for h in hosts}
    items = [_serialize_rdp_profile(p, host_map) for p in rows]

    if search and search.strip():
        needle = search.strip().lower()
        items = [
            item
            for item in items
            if needle in (item["name"] or "").lower()
            or needle in (item["hostname"] or "").lower()
            or needle in (item["ip_address"] or "").lower()
            or needle in (item["username"] or "").lower()
            or needle in (item["domain"] or "").lower()
        ]
    return items


@router.get("/profiles/{profile_id}")
def get_rdp_profile(
    profile_id: int,
    db: Session = Depends(get_db),
    admin: User = Depends(require_admin),
):
    prof = _get_owned_rdp_profile(db, profile_id, admin)
    host = db.query(InventoryHost).filter(InventoryHost.id == prof.host_id).first()
    host_map = {host.id: host} if host else {}
    return _serialize_rdp_profile(prof, host_map)


@router.post("/profiles", status_code=status.HTTP_201_CREATED)
def create_rdp_profile(
    payload: RdpProfileIn,
    db: Session = Depends(get_db),
    admin: User = Depends(require_admin),
):
    host = _require_windows_host(db, payload.host_id)
    _parse_resolution(payload.resolution)
    _validate_color_depth(payload.color_depth)

    name = payload.name.strip()
    if db.query(RdpConnectionProfile).filter(RdpConnectionProfile.name == name).first():
        raise HTTPException(status_code=409, detail="RDP profile name already exists")

    data = payload.model_dump(exclude={"password", "name"})
    enc_pw = encrypt_secret(payload.password) if payload.password else None
    prof = RdpConnectionProfile(
        name=name,
        **data,
        encrypted_password=enc_pw,
        created_by=admin.id,
    )
    db.add(prof)
    _audit(db, admin.id, "RDP_PROFILE_CREATED", prof.name, f"host={host.hostname}:{prof.rdp_port}")
    db.commit()
    db.refresh(prof)
    return _serialize_rdp_profile(prof, {host.id: host})


@router.put("/profiles/{profile_id}")
def update_rdp_profile(
    profile_id: int,
    payload: RdpProfileUpdateIn,
    db: Session = Depends(get_db),
    admin: User = Depends(require_admin),
):
    prof = _get_owned_rdp_profile(db, profile_id, admin)

    if payload.name is not None:
        new_name = payload.name.strip()
        existing = (
            db.query(RdpConnectionProfile)
            .filter(RdpConnectionProfile.name == new_name, RdpConnectionProfile.id != prof.id)
            .first()
        )
        if existing:
            raise HTTPException(status_code=409, detail="RDP profile name already exists")
        prof.name = new_name

    if payload.host_id is not None:
        host = _require_windows_host(db, payload.host_id)
        prof.host_id = host.id
    else:
        host = db.query(InventoryHost).filter(InventoryHost.id == prof.host_id).first()

    if payload.resolution is not None:
        _parse_resolution(payload.resolution)
        prof.resolution = payload.resolution.strip()
    if payload.color_depth is not None:
        _validate_color_depth(payload.color_depth)
        prof.color_depth = payload.color_depth
    if payload.rdp_port is not None:
        prof.rdp_port = payload.rdp_port
    if payload.username is not None:
        prof.username = payload.username.strip()
    if payload.domain is not None:
        prof.domain = payload.domain.strip() or None
    if payload.clipboard_enabled is not None:
        prof.clipboard_enabled = payload.clipboard_enabled
    if payload.file_transfer_enabled is not None:
        prof.file_transfer_enabled = payload.file_transfer_enabled
    if payload.nla_enabled is not None:
        prof.nla_enabled = payload.nla_enabled
    if payload.is_favorite is not None:
        prof.is_favorite = payload.is_favorite
    if payload.password is not None and payload.password != "":
        prof.encrypted_password = encrypt_secret(payload.password)

    _audit(db, admin.id, "RDP_PROFILE_UPDATED", prof.name, f"id={prof.id}")
    db.commit()
    db.refresh(prof)
    return _serialize_rdp_profile(prof, {host.id: host} if host else {})


@router.put("/profiles/{profile_id}/credentials")
def update_rdp_credentials(
    profile_id: int,
    payload: RdpCredentialsUpdateIn,
    db: Session = Depends(get_db),
    admin: User = Depends(require_admin),
):
    prof = _get_owned_rdp_profile(db, profile_id, admin)
    prof.encrypted_password = encrypt_secret(payload.password)
    if payload.domain is not None:
        prof.domain = payload.domain.strip() or None
    _audit(db, admin.id, "RDP_CREDENTIALS_UPDATED", prof.name, f"id={prof.id}")
    db.commit()
    return {"id": prof.id, "has_password": True}


@router.delete("/profiles/{profile_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_rdp_profile(
    profile_id: int,
    db: Session = Depends(get_db),
    admin: User = Depends(require_admin),
):
    prof = _get_owned_rdp_profile(db, profile_id, admin)
    active_sessions = (
        db.query(RdpSession)
        .filter(RdpSession.profile_id == prof.id, RdpSession.status == "active")
        .all()
    )
    now = datetime.now(timezone.utc)
    revoked_count = 0
    pending_count = 0
    failed_count = 0
    for sess in active_sessions:
        try:
            revoked = await revoke_guacamole_token(sess.session_uuid)
            if revoked:
                revoked_count += 1
                sess.close_reason = "RDP profile deleted"
            else:
                pending_count += 1
                sess.close_reason = "RDP profile deleted (token revocation pending)"
        except Exception:
            failed_count += 1
            sess.close_reason = "RDP profile deleted (token revocation failed)"
        sess.status = "closed"
        sess.ended_at = now
    _audit(
        db,
        admin.id,
        "RDP_PROFILE_DELETED",
        prof.name,
        (
            f"id={prof.id}, closed_sessions={len(active_sessions)}, "
            f"revoked_tokens={revoked_count}, pending_revocations={pending_count}, "
            f"failed_cleanups={failed_count}"
        ),
    )
    db.delete(prof)
    try:
        db.commit()
    except Exception:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to delete RDP profile due to a database error.",
        )


@router.post("/profiles/{profile_id}/favorite")
def toggle_rdp_favorite(
    profile_id: int,
    db: Session = Depends(get_db),
    admin: User = Depends(require_admin),
):
    prof = _get_owned_rdp_profile(db, profile_id, admin)
    prof.is_favorite = not prof.is_favorite
    _audit(
        db,
        admin.id,
        "RDP_PROFILE_FAVORITE_TOGGLED",
        prof.name,
        f"is_favorite={prof.is_favorite}",
    )
    db.commit()
    return {"id": prof.id, "is_favorite": prof.is_favorite}


@router.post("/profiles/{profile_id}/duplicate", status_code=status.HTTP_201_CREATED)
def duplicate_rdp_profile(
    profile_id: int,
    db: Session = Depends(get_db),
    admin: User = Depends(require_admin),
):
    orig = _get_owned_rdp_profile(db, profile_id, admin)
    dup = RdpConnectionProfile(
        name=f"{orig.name} (Copy {str(uuid.uuid4())[:4]})",
        host_id=orig.host_id,
        rdp_port=orig.rdp_port,
        username=orig.username,
        encrypted_password=orig.encrypted_password,
        domain=orig.domain,
        resolution=orig.resolution,
        color_depth=orig.color_depth,
        clipboard_enabled=orig.clipboard_enabled,
        file_transfer_enabled=orig.file_transfer_enabled,
        nla_enabled=orig.nla_enabled,
        is_favorite=False,
        created_by=admin.id,
    )
    db.add(dup)
    _audit(db, admin.id, "RDP_PROFILE_DUPLICATED", dup.name, f"source_id={orig.id}")
    db.commit()
    db.refresh(dup)
    host = db.query(InventoryHost).filter(InventoryHost.id == dup.host_id).first()
    return _serialize_rdp_profile(dup, {host.id: host} if host else {})


@router.post("/profiles/{profile_id}/test")
def test_rdp_connectivity(
    profile_id: int,
    db: Session = Depends(get_db),
    admin: User = Depends(require_admin),
):
    prof = _get_owned_rdp_profile(db, profile_id, admin)
    host = _require_windows_host(db, prof.host_id)

    ok, msg = test_tcp_connectivity(host.ip_address, prof.rdp_port)
    _audit(db, admin.id, "RDP_CONNECTIVITY_TEST", prof.name, f"tcp_only: {msg}")
    db.commit()
    if not ok:
        raise HTTPException(status_code=502, detail=f"TCP port {prof.rdp_port} unreachable: {msg}")
    return {
        "reachable": True,
        "tcp_reachable": True,
        "rdp_auth_verified": False,
        "check_level": "tcp_only",
        "message": f"TCP port {prof.rdp_port} reachable ({msg}). Note: this does NOT verify Guacamole or RDP authentication.",
    }


@router.post("/profiles/{profile_id}/connect")
async def connect_rdp_profile(
    profile_id: int,
    db: Session = Depends(get_db),
    admin: User = Depends(require_admin),
):
    prof = _get_owned_rdp_profile(db, profile_id, admin)
    host = _require_windows_host(db, prof.host_id)
    width, height = _parse_resolution(prof.resolution)
    _validate_color_depth(prof.color_depth)

    params: dict[str, str] = {
        "hostname": host.ip_address,
        "port": str(prof.rdp_port),
        "username": prof.username,
        "width": str(width),
        "height": str(height),
        "color-depth": str(prof.color_depth),
        "security": "nla" if prof.nla_enabled else "any",
        "ignore-cert": "false",
        "disable-copy": "false" if prof.clipboard_enabled else "true",
        "disable-paste": "false" if prof.clipboard_enabled else "true",
        "enable-drive": "true" if prof.file_transfer_enabled else "false",
        "create-drive-path": "true" if prof.file_transfer_enabled else "false",
    }
    if prof.domain:
        params["domain"] = prof.domain
    if prof.file_transfer_enabled:
        params["drive-name"] = "NexusOps"
        params["drive-path"] = f"/drive/user-{admin.id}"

    if prof.encrypted_password:
        try:
            params["password"] = decrypt_secret(prof.encrypted_password)
        except CredentialEncryptionError:
            _audit(db, admin.id, "RDP_SESSION_FAILED", prof.name, "Credential decryption error")
            db.commit()
            raise HTTPException(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                detail="Failed to decrypt saved RDP password. Verify CREDENTIAL_ENCRYPTION_KEY.",
            )

    session_uuid = str(uuid.uuid4())
    conn_name = f"nexusops-{prof.id}-{session_uuid[:8]}"

    try:
        guac = await create_guacamole_rdp_session(
            username=admin.username,
            connection_name=conn_name,
            parameters=params,
            session_uuid=session_uuid,
        )
    except GuacamoleError as exc:
        failed_sess = RdpSession(
            session_uuid=session_uuid,
            profile_id=prof.id,
            host_id=host.id,
            user_id=admin.id,
            guacamole_connection_id=conn_name,
            status="failed",
            ended_at=datetime.now(timezone.utc),
            close_reason=str(exc)[:250],
        )
        db.add(failed_sess)
        _audit(db, admin.id, "RDP_SESSION_FAILED", prof.name, f"host={host.hostname}:{prof.rdp_port} err={exc}")
        db.commit()
        raise HTTPException(status_code=exc.status_code, detail=str(exc))

    now = datetime.now(timezone.utc)
    sess = RdpSession(
        session_uuid=session_uuid,
        profile_id=prof.id,
        host_id=host.id,
        user_id=admin.id,
        guacamole_connection_id=guac["connection_id"],
        status="active",
        started_at=now,
    )
    prof.last_connected_at = now
    db.add(sess)
    _audit(
        db,
        admin.id,
        "RDP_SESSION_STARTED",
        prof.name,
        f"session={session_uuid} host={host.hostname}:{prof.rdp_port}",
    )
    try:
        db.commit()
    except Exception:
        db.rollback()
        await revoke_guacamole_token(session_uuid)
        raise

    return {
        "session_uuid": session_uuid,
        "profile_id": prof.id,
        "profile_name": prof.name,
        "host_id": host.id,
        "hostname": host.hostname,
        "ip_address": host.ip_address,
        "rdp_port": prof.rdp_port,
        "resolution": prof.resolution,
        "color_depth": prof.color_depth,
        "nla_enabled": prof.nla_enabled,
        "clipboard_enabled": prof.clipboard_enabled,
        "file_transfer_enabled": prof.file_transfer_enabled,
        "client_url": guac["client_url"],
        "expires_at": guac["expires_at"],
    }


@router.get("/sessions")
def list_rdp_sessions(
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=25, ge=1, le=100),
    db: Session = Depends(get_db),
    admin: User = Depends(require_admin),
):
    query = db.query(RdpSession).filter(RdpSession.user_id == admin.id)
    total = query.count()
    rows = (
        query.order_by(RdpSession.id.desc())
        .offset((page - 1) * page_size)
        .limit(page_size)
        .all()
    )
    host_ids = {r.host_id for r in rows}
    hosts = (
        db.query(InventoryHost).filter(InventoryHost.id.in_(host_ids)).all()
        if host_ids
        else []
    )
    host_map = {h.id: h for h in hosts}
    prof_ids = {r.profile_id for r in rows if r.profile_id is not None}
    profs = (
        db.query(RdpConnectionProfile).filter(RdpConnectionProfile.id.in_(prof_ids)).all()
        if prof_ids
        else []
    )
    prof_map = {p.id: p.name for p in profs}

    now = datetime.now(timezone.utc)
    items = []
    for s in rows:
        started = s.started_at
        if started and started.tzinfo is None:
            started = started.replace(tzinfo=timezone.utc)
        ended = s.ended_at
        if ended and ended.tzinfo is None:
            ended = ended.replace(tzinfo=timezone.utc)
        duration = int(((ended or now) - started).total_seconds()) if started else 0
        host = host_map.get(s.host_id)
        items.append(
            {
                "session_uuid": s.session_uuid,
                "profile_id": s.profile_id,
                "profile_name": prof_map.get(s.profile_id) if s.profile_id else None,
                "host_id": s.host_id,
                "hostname": host.hostname if host else None,
                "ip_address": host.ip_address if host else None,
                "status": s.status,
                "started_at": s.started_at.isoformat() if s.started_at else None,
                "ended_at": s.ended_at.isoformat() if s.ended_at else None,
                "duration_seconds": max(0, duration),
                "close_reason": s.close_reason,
            }
        )
    return {"items": items, "total": total, "page": page, "page_size": page_size}


@router.post("/sessions/{session_uuid}/close")
async def close_rdp_session(
    session_uuid: str,
    db: Session = Depends(get_db),
    admin: User = Depends(require_admin),
):
    sess = db.query(RdpSession).filter(RdpSession.session_uuid == session_uuid).first()
    if not sess:
        raise HTTPException(status_code=404, detail="RDP session not found")
    if sess.user_id is not None and sess.user_id != admin.id:
        raise HTTPException(status_code=403, detail="Not authorized to close this RDP session")

    token_revoked = await revoke_guacamole_token(session_uuid)
    if sess.status == "active":
        sess.status = "closed"
        sess.ended_at = datetime.now(timezone.utc)
        sess.close_reason = "Closed by administrator"
        _audit(
            db,
            admin.id,
            "RDP_SESSION_CLOSED",
            session_uuid,
            f"Closed by administrator (token_revoked={token_revoked})",
        )
        db.commit()
    return {
        "session_uuid": sess.session_uuid,
        "status": sess.status,
        "token_revoked": token_revoked,
    }
