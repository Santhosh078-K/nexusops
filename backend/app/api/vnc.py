import ipaddress
import re
import socket
import uuid
from datetime import datetime, timezone
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, Field
from sqlalchemy import or_
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.database import get_db
from app.core.deps import require_admin
from app.models.models import (
    AuditLog,
    ConnectionProfile,
    InventoryHost,
    SshHostFingerprint,
    User,
    VncConnectionProfile,
    VncSession,
)
from app.services.enterprise_service import (
    CredentialEncryptionError,
    decrypt_secret,
    encrypt_secret,
)
from app.services.guacamole_service import (
    GuacamoleError,
    check_guacamole_health,
    create_guacamole_vnc_session,
    is_guacamole_configured,
    revoke_guacamole_token,
)
from app.services.software_service import redact_secrets
from app.services.vnc_tunnel_service import (
    close_vnc_ssh_tunnel,
    get_active_vnc_tunnel_info,
    open_vnc_ssh_tunnel,
    probe_vnc_rfb_over_ssh_tunnel,
    reap_abandoned_vnc_sessions,
)

router = APIRouter(prefix="/api/vnc", tags=["VNC Remote Desktop"])

_ALLOWED_SERVER_TYPES = {"tigervnc", "tightvnc", "realvnc", "ultravnc", "other"}
_ALLOWED_AUTH_MODES = {"vnc_password", "username_password", "none"}
_ALLOWED_ENCRYPTION_MODES = {"standard", "ssh_tunnel", "tls_required"}
_ALLOWED_COLOR_DEPTHS = {8, 16, 24, 32}
_ALLOWED_CURSOR_MODES = {"local", "remote"}
_HOSTNAME_RE = re.compile(
    r"^(?=.{1,253}$)[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?"
    r"(?:\.[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?)*$"
)
_RFB_BANNER_RE = re.compile(r"^RFB (\d{3}\.\d{3})")


def _audit(db: Session, user_id: int, action: str, target: str, details: str) -> None:
    db.add(AuditLog(user_id=user_id, action=action, target=target, details=redact_secrets(details)))


def _is_loopback_host(host: str) -> bool:
    h = host.strip().lower()
    if h == "localhost":
        return True
    try:
        return ipaddress.ip_address(h).is_loopback
    except ValueError:
        return False


def validate_remote_vnc_host(host_str: str) -> str:
    """Validate the remote VNC host reached from the inside of an SSH tunnel."""
    target = (host_str or "").strip() or "127.0.0.1"
    if any(ch.isspace() for ch in target) or any(bad in target for bad in ("://", "/", "\\", "@", "\x00")):
        raise HTTPException(status_code=400, detail="Invalid characters in remote_vnc_host.")
    is_ip = False
    try:
        ip_obj = ipaddress.ip_address(target)
        is_ip = True
        if ip_obj.is_unspecified or ip_obj.is_multicast or ip_obj.is_link_local:
            raise HTTPException(status_code=403, detail="Forbidden remote_vnc_host address.")
    except ValueError:
        pass
    if not is_ip and not _HOSTNAME_RE.match(target):
        raise HTTPException(status_code=400, detail="Invalid remote_vnc_host hostname or IP.")
    return target


def validate_vnc_target(
    host_str: str,
    port: int,
    encryption_mode: str,
    ssh_profile_id: Optional[int] = None,
) -> str:
    """Validate VNC destination hostname/IP and port against SSRF and downgrade risks."""
    target = (host_str or "").strip()
    if not target:
        raise HTTPException(status_code=400, detail="VNC target host/IP is required.")
    if any(ch.isspace() for ch in target) or any(bad in target for bad in ("://", "/", "\\", "@", "\x00")):
        raise HTTPException(status_code=400, detail="Invalid characters in VNC target host.")

    if port < 1 or port > 65535:
        raise HTTPException(status_code=400, detail="VNC port must be between 1 and 65535.")
    if port == 4822:
        raise HTTPException(status_code=403, detail="Port 4822 is reserved for internal guacd.")

    is_ip = False
    try:
        ip_obj = ipaddress.ip_address(target)
        is_ip = True
        if ip_obj.is_unspecified or ip_obj.is_multicast:
            raise HTTPException(status_code=403, detail="Unspecified or multicast VNC target address is forbidden.")
        if ip_obj.is_link_local:
            raise HTTPException(status_code=403, detail="Link-local / cloud metadata addresses are forbidden.")
        if ip_obj.is_reserved and not ip_obj.is_loopback:
            raise HTTPException(status_code=403, detail="Reserved IP addresses are forbidden for VNC targets.")
    except ValueError:
        pass

    if not is_ip:
        if not _HOSTNAME_RE.match(target):
            raise HTTPException(status_code=400, detail="Invalid VNC target hostname or IP address.")
        if target.lower() in {"guacd", "guacamole"}:
            raise HTTPException(status_code=403, detail="Internal Guacamole service hostnames are forbidden.")

    if encryption_mode == "ssh_tunnel" and ssh_profile_id is None and not _is_loopback_host(target):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=(
                "SSH Tunnel encryption mode requires either a loopback target (127.0.0.1, ::1, or localhost) "
                "or a saved SSH tunnel profile (ssh_profile_id) so NexusOps can establish the tunnel securely."
            ),
        )

    settings = get_settings()
    allowlist_raw = settings.VNC_ALLOWED_TARGETS.strip()
    if allowlist_raw:
        allowed = {item.strip().lower() for item in allowlist_raw.split(",") if item.strip()}
        low = target.lower()
        if low not in allowed and f"{low}:{port}" not in allowed:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"VNC target '{target}:{port}' is not in VNC_ALLOWED_TARGETS.",
            )
    return target


def resolve_effective_vnc_port(vnc_port: int, display_number: Optional[int]) -> int:
    if display_number is not None:
        if display_number < 0 or display_number > 99:
            raise HTTPException(status_code=400, detail="display_number must be between 0 and 99.")
        derived = 5900 + display_number
        if vnc_port != 5900 and vnc_port != derived:
            raise HTTPException(
                status_code=400,
                detail=f"vnc_port ({vnc_port}) conflicts with display_number {display_number} (expected {derived}).",
            )
        return derived
    if vnc_port < 1 or vnc_port > 65535:
        raise HTTPException(status_code=400, detail="vnc_port must be between 1 and 65535.")
    return vnc_port


def _validate_vnc_options(
    *,
    server_type: str,
    auth_mode: str,
    encryption_mode: str,
    color_depth: int,
    compress_level: int,
    cursor_mode: str,
    timeout_seconds: int,
) -> None:
    if server_type not in _ALLOWED_SERVER_TYPES:
        raise HTTPException(status_code=400, detail=f"Unsupported server_type: {server_type}")
    if auth_mode not in _ALLOWED_AUTH_MODES:
        raise HTTPException(status_code=400, detail=f"Unsupported auth_mode: {auth_mode}")
    if encryption_mode not in _ALLOWED_ENCRYPTION_MODES:
        raise HTTPException(status_code=400, detail=f"Unsupported encryption_mode: {encryption_mode}")
    if color_depth not in _ALLOWED_COLOR_DEPTHS:
        raise HTTPException(status_code=400, detail="color_depth must be one of 8, 16, 24, or 32.")
    if compress_level < 0 or compress_level > 9:
        raise HTTPException(status_code=400, detail="compress_level must be between 0 and 9.")
    if cursor_mode not in _ALLOWED_CURSOR_MODES:
        raise HTTPException(status_code=400, detail="cursor_mode must be 'local' or 'remote'.")
    if timeout_seconds < 3 or timeout_seconds > 60:
        raise HTTPException(status_code=400, detail="timeout_seconds must be between 3 and 60.")


def probe_vnc_rfb_banner(host: str, port: int, timeout_seconds: int = 5) -> dict:
    """Safely test TCP connectivity and check for an RFB banner without sending credentials."""
    timeout = max(2, min(10, int(timeout_seconds)))
    try:
        with socket.create_connection((host, port), timeout=timeout) as sock:
            sock.settimeout(min(3, timeout))
            try:
                banner = sock.recv(12)
            except (socket.timeout, OSError):
                return {
                    "reachable": True,
                    "tcp_reachable": True,
                    "rfb_detected": False,
                    "rfb_version": None,
                    "vnc_auth_verified": False,
                    "check_level": "tcp_only",
                    "message": f"TCP port {port} reachable, but no RFB greeting received. VNC service and authentication are NOT verified.",
                }
            decoded = banner.decode("ascii", errors="ignore").strip()
            match = _RFB_BANNER_RE.match(decoded)
            if match:
                ver = match.group(1)
                return {
                    "reachable": True,
                    "tcp_reachable": True,
                    "rfb_detected": True,
                    "rfb_version": ver,
                    "vnc_auth_verified": False,
                    "check_level": "rfb_banner",
                    "message": f"TCP port {port} reachable and RFB {ver} banner detected. Password/desktop authentication is NOT verified until a live session connects.",
                }
            return {
                "reachable": True,
                "tcp_reachable": True,
                "rfb_detected": False,
                "rfb_version": None,
                "vnc_auth_verified": False,
                "check_level": "tcp_only",
                "message": f"TCP port {port} reachable, but response was not a valid VNC RFB banner.",
            }
    except (socket.timeout, TimeoutError):
        raise HTTPException(status_code=502, detail=f"Connection to {host}:{port} timed out.")
    except OSError:
        raise HTTPException(status_code=502, detail=f"TCP port {port} on {host} is unreachable.")


def _get_owned_vnc_profile(db: Session, profile_id: int, user: User) -> VncConnectionProfile:
    prof = db.query(VncConnectionProfile).filter(VncConnectionProfile.id == profile_id).first()
    if not prof:
        raise HTTPException(status_code=404, detail="VNC profile not found")
    if prof.created_by is not None and prof.created_by != user.id:
        raise HTTPException(status_code=403, detail="Not authorized to access this VNC profile")
    return prof


def _validate_owned_ssh_profile(
    db: Session, ssh_profile_id: Optional[int], admin: User
) -> Optional[ConnectionProfile]:
    if ssh_profile_id is None:
        return None
    prof = db.query(ConnectionProfile).filter(ConnectionProfile.id == ssh_profile_id).first()
    if not prof:
        raise HTTPException(status_code=404, detail="Selected SSH tunnel profile not found.")
    if prof.created_by is not None and prof.created_by != admin.id:
        raise HTTPException(status_code=403, detail="Not authorized to use this SSH tunnel profile.")
    return prof


def _serialize_vnc_profile(
    p: VncConnectionProfile,
    host_map: dict[int, InventoryHost],
    ssh_prof_map: Optional[dict[int, ConnectionProfile]] = None,
    fp_host_ids: Optional[set[int]] = None,
) -> dict:
    host = host_map.get(p.host_id) if p.host_id is not None else None
    ssh_prof = ssh_prof_map.get(p.ssh_profile_id) if (ssh_prof_map and p.ssh_profile_id is not None) else None
    ssh_fp_ok = (
        (ssh_prof.host_id in fp_host_ids)
        if (ssh_prof is not None and fp_host_ids is not None)
        else False
    )
    return {
        "id": p.id,
        "name": p.name,
        "host_source": p.host_source,
        "host_id": p.host_id,
        "hostname": host.hostname if host else p.target_host,
        "ip_address": host.ip_address if host else p.target_host,
        "target_host": host.ip_address if host else p.target_host,
        "operating_system": host.operating_system if host else None,
        "host_status": host.status if host else "manual",
        "vnc_port": p.vnc_port,
        "display_number": p.display_number,
        "effective_port": 5900 + p.display_number if p.display_number is not None else p.vnc_port,
        "server_type": p.server_type,
        "auth_mode": p.auth_mode,
        "encryption_mode": p.encryption_mode,
        "ssh_profile_id": p.ssh_profile_id,
        "ssh_profile_name": ssh_prof.name if ssh_prof else None,
        "ssh_fingerprint_verified": ssh_fp_ok,
        "remote_vnc_host": p.remote_vnc_host or "127.0.0.1",
        "username": p.username if p.auth_mode == "username_password" else None,
        "has_username": bool(p.username),
        "has_password": bool(p.encrypted_password),
        "color_depth": p.color_depth,
        "clipboard_enabled": p.clipboard_enabled,
        "read_only": p.read_only,
        "compress_level": p.compress_level,
        "cursor_mode": p.cursor_mode,
        "timeout_seconds": p.timeout_seconds,
        "is_favorite": p.is_favorite,
        "notes": p.notes,
        "last_connected_at": p.last_connected_at.isoformat() if p.last_connected_at else None,
        "created_by": p.created_by,
        "created_at": p.created_at.isoformat() if p.created_at else None,
    }


def _load_ssh_maps(db: Session, rows: list[VncConnectionProfile]) -> tuple[dict[int, ConnectionProfile], set[int]]:
    ssh_ids = {p.ssh_profile_id for p in rows if p.ssh_profile_id is not None}
    ssh_profs = (
        db.query(ConnectionProfile).filter(ConnectionProfile.id.in_(ssh_ids)).all()
        if ssh_ids
        else []
    )
    ssh_prof_map = {sp.id: sp for sp in ssh_profs}
    ssh_host_ids = {sp.host_id for sp in ssh_profs}
    fp_host_ids = (
        {
            fp.host_id
            for fp in db.query(SshHostFingerprint)
            .filter(SshHostFingerprint.host_id.in_(ssh_host_ids))
            .all()
        }
        if ssh_host_ids
        else set()
    )
    return ssh_prof_map, fp_host_ids


class VncProfileIn(BaseModel):
    name: str = Field(..., min_length=1, max_length=128)
    host_source: str = Field(default="inventory", pattern="^(inventory|manual)$")
    host_id: Optional[int] = None
    target_host: Optional[str] = Field(default=None, max_length=255)
    vnc_port: int = Field(default=5900, ge=1, le=65535)
    display_number: Optional[int] = Field(default=None, ge=0, le=99)
    server_type: str = Field(default="tigervnc", max_length=32)
    auth_mode: str = Field(default="vnc_password", max_length=32)
    encryption_mode: str = Field(default="standard", max_length=32)
    ssh_profile_id: Optional[int] = None
    remote_vnc_host: str = Field(default="127.0.0.1", max_length=255)
    username: Optional[str] = Field(default=None, max_length=128)
    password: Optional[str] = None
    color_depth: int = Field(default=24)
    clipboard_enabled: bool = True
    read_only: bool = False
    compress_level: int = Field(default=5, ge=0, le=9)
    cursor_mode: str = Field(default="local", max_length=16)
    timeout_seconds: int = Field(default=15, ge=3, le=60)
    is_favorite: bool = False
    notes: Optional[str] = Field(default=None, max_length=1000)


class VncProfileUpdateIn(BaseModel):
    name: Optional[str] = Field(default=None, min_length=1, max_length=128)
    host_source: Optional[str] = Field(default=None, pattern="^(inventory|manual)$")
    host_id: Optional[int] = None
    target_host: Optional[str] = Field(default=None, max_length=255)
    vnc_port: Optional[int] = Field(default=None, ge=1, le=65535)
    display_number: Optional[int] = Field(default=None, ge=0, le=99)
    clear_display_number: bool = False
    server_type: Optional[str] = Field(default=None, max_length=32)
    auth_mode: Optional[str] = Field(default=None, max_length=32)
    encryption_mode: Optional[str] = Field(default=None, max_length=32)
    ssh_profile_id: Optional[int] = None
    clear_ssh_profile: bool = False
    remote_vnc_host: Optional[str] = Field(default=None, max_length=255)
    username: Optional[str] = Field(default=None, max_length=128)
    password: Optional[str] = None
    color_depth: Optional[int] = None
    clipboard_enabled: Optional[bool] = None
    read_only: Optional[bool] = None
    compress_level: Optional[int] = Field(default=None, ge=0, le=9)
    cursor_mode: Optional[str] = Field(default=None, max_length=16)
    timeout_seconds: Optional[int] = Field(default=None, ge=3, le=60)
    is_favorite: Optional[bool] = None
    notes: Optional[str] = Field(default=None, max_length=1000)


class VncCredentialsUpdateIn(BaseModel):
    password: str = Field(..., min_length=1)
    username: Optional[str] = Field(default=None, max_length=128)


@router.get("/status")
def get_vnc_gateway_status(_: User = Depends(require_admin)):
    settings = get_settings()
    return {
        "configured": is_guacamole_configured(),
        "public_url_configured": bool(settings.GUACAMOLE_PUBLIC_URL.strip()),
        "tls_verification_enabled": settings.GUACAMOLE_VERIFY_TLS,
        "vnc_tls_supported": settings.GUACAMOLE_VNC_TLS_SUPPORTED,
        "token_ttl_seconds": settings.GUACAMOLE_TOKEN_TTL_SECONDS,
    }


@router.get("/gateway/health")
async def get_vnc_gateway_health(_: User = Depends(require_admin)):
    health = await check_guacamole_health()
    health["vnc_tls_supported"] = get_settings().GUACAMOLE_VNC_TLS_SUPPORTED
    return health


@router.get("/hosts")
def list_vnc_candidate_hosts(db: Session = Depends(get_db), _: User = Depends(require_admin)):
    """List inventory hosts as optional VNC targets without assuming VNC is installed."""
    hosts = (
        db.query(InventoryHost)
        .filter(InventoryHost.is_active.is_(True))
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
            "source": "inventory",
            "vnc_detected": False,
        }
        for h in hosts
    ]


@router.get("/ssh-profiles")
def list_vnc_ssh_tunnel_profiles(
    db: Session = Depends(get_db),
    admin: User = Depends(require_admin),
):
    """List saved SSH profiles eligible for VNC SSH tunneling (never exposes credentials)."""
    profs = (
        db.query(ConnectionProfile)
        .filter(
            or_(
                ConnectionProfile.created_by == admin.id,
                ConnectionProfile.created_by.is_(None),
            )
        )
        .order_by(ConnectionProfile.name.asc())
        .all()
    )
    host_ids = {p.host_id for p in profs}
    hosts = db.query(InventoryHost).filter(InventoryHost.id.in_(host_ids)).all() if host_ids else []
    host_map = {h.id: h for h in hosts}
    fps = (
        {
            f.host_id
            for f in db.query(SshHostFingerprint)
            .filter(SshHostFingerprint.host_id.in_(host_ids))
            .all()
        }
        if host_ids
        else set()
    )
    return [
        {
            "id": p.id,
            "name": p.name,
            "host_id": p.host_id,
            "hostname": host_map[p.host_id].hostname if p.host_id in host_map else None,
            "ip_address": host_map[p.host_id].ip_address if p.host_id in host_map else None,
            "ssh_username": p.ssh_username,
            "ssh_port": p.ssh_port,
            "auth_method": p.auth_method,
            "host_active": bool(host_map[p.host_id].is_active) if p.host_id in host_map else False,
            "fingerprint_verified": p.host_id in fps,
        }
        for p in profs
    ]


@router.get("/profiles")
def list_vnc_profiles(
    search: Optional[str] = Query(default=None),
    favorites_only: bool = Query(default=False),
    recent_only: bool = Query(default=False),
    server_type: Optional[str] = Query(default=None),
    db: Session = Depends(get_db),
    admin: User = Depends(require_admin),
):
    query = db.query(VncConnectionProfile).filter(
        or_(
            VncConnectionProfile.created_by == admin.id,
            VncConnectionProfile.created_by.is_(None),
        )
    )
    if favorites_only:
        query = query.filter(VncConnectionProfile.is_favorite.is_(True))
    if server_type:
        query = query.filter(VncConnectionProfile.server_type == server_type)
    if recent_only:
        query = query.filter(VncConnectionProfile.last_connected_at.is_not(None))
        rows = query.order_by(VncConnectionProfile.last_connected_at.desc()).all()
    else:
        rows = query.order_by(
            VncConnectionProfile.is_favorite.desc(),
            VncConnectionProfile.id.desc(),
        ).all()

    host_ids = {p.host_id for p in rows if p.host_id is not None}
    hosts = (
        db.query(InventoryHost).filter(InventoryHost.id.in_(host_ids)).all()
        if host_ids
        else []
    )
    host_map = {h.id: h for h in hosts}
    ssh_prof_map, fp_host_ids = _load_ssh_maps(db, rows)
    items = [_serialize_vnc_profile(p, host_map, ssh_prof_map, fp_host_ids) for p in rows]

    if search and search.strip():
        needle = search.strip().lower()
        items = [
            it
            for it in items
            if needle in (it["name"] or "").lower()
            or needle in (it["hostname"] or "").lower()
            or needle in (it["ip_address"] or "").lower()
            or needle in (it["server_type"] or "").lower()
            or needle in (it["operating_system"] or "").lower()
        ]
    return items


@router.get("/profiles/{profile_id}")
def get_vnc_profile(
    profile_id: int,
    db: Session = Depends(get_db),
    admin: User = Depends(require_admin),
):
    prof = _get_owned_vnc_profile(db, profile_id, admin)
    host = (
        db.query(InventoryHost).filter(InventoryHost.id == prof.host_id).first()
        if prof.host_id is not None
        else None
    )
    ssh_prof_map, fp_host_ids = _load_ssh_maps(db, [prof])
    return _serialize_vnc_profile(prof, {host.id: host} if host else {}, ssh_prof_map, fp_host_ids)


@router.post("/profiles", status_code=status.HTTP_201_CREATED)
def create_vnc_profile(
    payload: VncProfileIn,
    db: Session = Depends(get_db),
    admin: User = Depends(require_admin),
):
    _validate_vnc_options(
        server_type=payload.server_type,
        auth_mode=payload.auth_mode,
        encryption_mode=payload.encryption_mode,
        color_depth=payload.color_depth,
        compress_level=payload.compress_level,
        cursor_mode=payload.cursor_mode,
        timeout_seconds=payload.timeout_seconds,
    )
    effective_port = resolve_effective_vnc_port(payload.vnc_port, payload.display_number)
    _validate_owned_ssh_profile(db, payload.ssh_profile_id, admin)
    remote_vnc_host = validate_remote_vnc_host(payload.remote_vnc_host)

    host: Optional[InventoryHost] = None
    if payload.host_source == "inventory":
        if payload.host_id is None:
            raise HTTPException(status_code=400, detail="host_id is required when host_source is 'inventory'.")
        host = db.query(InventoryHost).filter(InventoryHost.id == payload.host_id).first()
        if not host:
            raise HTTPException(status_code=404, detail="Inventory host not found.")
        resolved_target = validate_vnc_target(
            host.ip_address, effective_port, payload.encryption_mode, payload.ssh_profile_id
        )
        resolved_host_id = host.id
    else:
        resolved_target = validate_vnc_target(
            payload.target_host or "", effective_port, payload.encryption_mode, payload.ssh_profile_id
        )
        resolved_host_id = None

    name = payload.name.strip()
    if db.query(VncConnectionProfile).filter(VncConnectionProfile.name == name).first():
        raise HTTPException(status_code=409, detail="VNC profile name already exists.")

    enc_pw = None
    if payload.auth_mode != "none" and payload.password:
        try:
            enc_pw = encrypt_secret(payload.password)
        except CredentialEncryptionError as exc:
            raise HTTPException(status_code=500, detail=str(exc))

    prof = VncConnectionProfile(
        name=name,
        host_id=resolved_host_id,
        host_source=payload.host_source,
        target_host=resolved_target,
        vnc_port=effective_port,
        display_number=payload.display_number,
        server_type=payload.server_type,
        auth_mode=payload.auth_mode,
        encryption_mode=payload.encryption_mode,
        ssh_profile_id=payload.ssh_profile_id,
        remote_vnc_host=remote_vnc_host,
        username=(payload.username.strip() if payload.username else None)
        if payload.auth_mode == "username_password"
        else None,
        encrypted_password=enc_pw,
        color_depth=payload.color_depth,
        clipboard_enabled=payload.clipboard_enabled,
        read_only=payload.read_only,
        compress_level=payload.compress_level,
        cursor_mode=payload.cursor_mode,
        timeout_seconds=payload.timeout_seconds,
        is_favorite=payload.is_favorite,
        notes=payload.notes.strip() if payload.notes else None,
        created_by=admin.id,
    )
    db.add(prof)
    _audit(
        db,
        admin.id,
        "VNC_PROFILE_CREATED",
        prof.name,
        f"source={prof.host_source} target={resolved_target}:{effective_port} server={prof.server_type} ssh_tunnel={bool(prof.ssh_profile_id)}",
    )
    db.commit()
    db.refresh(prof)
    ssh_prof_map, fp_host_ids = _load_ssh_maps(db, [prof])
    return _serialize_vnc_profile(prof, {host.id: host} if host else {}, ssh_prof_map, fp_host_ids)


@router.put("/profiles/{profile_id}")
def update_vnc_profile(
    profile_id: int,
    payload: VncProfileUpdateIn,
    db: Session = Depends(get_db),
    admin: User = Depends(require_admin),
):
    prof = _get_owned_vnc_profile(db, profile_id, admin)

    if payload.name is not None:
        new_name = payload.name.strip()
        dup = (
            db.query(VncConnectionProfile)
            .filter(VncConnectionProfile.name == new_name, VncConnectionProfile.id != prof.id)
            .first()
        )
        if dup:
            raise HTTPException(status_code=409, detail="VNC profile name already exists.")
        prof.name = new_name

    new_source = payload.host_source or prof.host_source
    new_server_type = payload.server_type or prof.server_type
    new_auth_mode = payload.auth_mode or prof.auth_mode
    new_enc_mode = payload.encryption_mode or prof.encryption_mode
    new_ssh_profile_id = (
        None
        if payload.clear_ssh_profile
        else (payload.ssh_profile_id if payload.ssh_profile_id is not None else prof.ssh_profile_id)
    )
    new_remote_vnc_host = validate_remote_vnc_host(
        payload.remote_vnc_host if payload.remote_vnc_host is not None else (prof.remote_vnc_host or "127.0.0.1")
    )
    _validate_owned_ssh_profile(db, new_ssh_profile_id, admin)

    new_color_depth = payload.color_depth if payload.color_depth is not None else prof.color_depth
    new_compress = payload.compress_level if payload.compress_level is not None else prof.compress_level
    new_cursor = payload.cursor_mode or prof.cursor_mode
    new_timeout = payload.timeout_seconds if payload.timeout_seconds is not None else prof.timeout_seconds

    _validate_vnc_options(
        server_type=new_server_type,
        auth_mode=new_auth_mode,
        encryption_mode=new_enc_mode,
        color_depth=new_color_depth,
        compress_level=new_compress,
        cursor_mode=new_cursor,
        timeout_seconds=new_timeout,
    )

    new_display = (
        None
        if payload.clear_display_number
        else (payload.display_number if payload.display_number is not None else prof.display_number)
    )
    raw_port = payload.vnc_port if payload.vnc_port is not None else prof.vnc_port
    if payload.display_number is not None and payload.vnc_port is None:
        raw_port = 5900
    effective_port = resolve_effective_vnc_port(raw_port, new_display)

    host: Optional[InventoryHost] = None
    if new_source == "inventory":
        target_host_id = payload.host_id if payload.host_id is not None else prof.host_id
        if target_host_id is None:
            raise HTTPException(status_code=400, detail="host_id is required when host_source is 'inventory'.")
        host = db.query(InventoryHost).filter(InventoryHost.id == target_host_id).first()
        if not host:
            raise HTTPException(status_code=404, detail="Inventory host not found.")
        resolved_target = validate_vnc_target(
            host.ip_address, effective_port, new_enc_mode, new_ssh_profile_id
        )
        prof.host_id = host.id
    else:
        raw_target = payload.target_host if payload.target_host is not None else prof.target_host
        resolved_target = validate_vnc_target(
            raw_target or "", effective_port, new_enc_mode, new_ssh_profile_id
        )
        prof.host_id = None

    prof.host_source = new_source
    prof.target_host = resolved_target
    prof.vnc_port = effective_port
    prof.display_number = new_display
    prof.server_type = new_server_type
    prof.auth_mode = new_auth_mode
    prof.encryption_mode = new_enc_mode
    prof.ssh_profile_id = new_ssh_profile_id
    prof.remote_vnc_host = new_remote_vnc_host
    prof.color_depth = new_color_depth
    prof.compress_level = new_compress
    prof.cursor_mode = new_cursor
    prof.timeout_seconds = new_timeout

    if payload.clipboard_enabled is not None:
        prof.clipboard_enabled = payload.clipboard_enabled
    if payload.read_only is not None:
        prof.read_only = payload.read_only
    if payload.is_favorite is not None:
        prof.is_favorite = payload.is_favorite
    if payload.notes is not None:
        prof.notes = payload.notes.strip() or None

    if new_auth_mode == "username_password":
        if payload.username is not None:
            prof.username = payload.username.strip() or None
    else:
        prof.username = None

    if new_auth_mode == "none":
        prof.encrypted_password = None
    elif payload.password:
        try:
            prof.encrypted_password = encrypt_secret(payload.password)
        except CredentialEncryptionError as exc:
            raise HTTPException(status_code=500, detail=str(exc))

    _audit(db, admin.id, "VNC_PROFILE_UPDATED", prof.name, f"id={prof.id} ssh_tunnel={bool(prof.ssh_profile_id)}")
    db.commit()
    db.refresh(prof)
    ssh_prof_map, fp_host_ids = _load_ssh_maps(db, [prof])
    return _serialize_vnc_profile(prof, {host.id: host} if host else {}, ssh_prof_map, fp_host_ids)


@router.put("/profiles/{profile_id}/credentials")
def update_vnc_credentials(
    profile_id: int,
    payload: VncCredentialsUpdateIn,
    db: Session = Depends(get_db),
    admin: User = Depends(require_admin),
):
    prof = _get_owned_vnc_profile(db, profile_id, admin)
    if prof.auth_mode == "none":
        raise HTTPException(status_code=400, detail="Cannot save password on a profile with auth_mode='none'.")
    try:
        prof.encrypted_password = encrypt_secret(payload.password)
    except CredentialEncryptionError as exc:
        raise HTTPException(status_code=500, detail=str(exc))
    if prof.auth_mode == "username_password" and payload.username is not None:
        prof.username = payload.username.strip() or None
    _audit(db, admin.id, "VNC_CREDENTIALS_UPDATED", prof.name, f"id={prof.id}")
    db.commit()
    return {"id": prof.id, "has_password": True}


@router.delete("/profiles/{profile_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_vnc_profile(
    profile_id: int,
    db: Session = Depends(get_db),
    admin: User = Depends(require_admin),
):
    prof = _get_owned_vnc_profile(db, profile_id, admin)
    active_sessions = (
        db.query(VncSession)
        .filter(VncSession.profile_id == prof.id, VncSession.status == "active")
        .all()
    )
    now = datetime.now(timezone.utc)
    revoked_count = 0
    pending_count = 0
    tunnels_closed = 0
    failed_cleanups = 0
    for sess in active_sessions:
        issues = []
        try:
            if await revoke_guacamole_token(sess.session_uuid):
                revoked_count += 1
            else:
                pending_count += 1
                issues.append("token revocation pending")
        except Exception:
            failed_cleanups += 1
            issues.append("token revocation failed")
        try:
            if await close_vnc_ssh_tunnel(sess.session_uuid):
                tunnels_closed += 1
            sess.tunnel_id = None
            sess.tunnel_local_port = None
        except Exception:
            failed_cleanups += 1
            issues.append("tunnel cleanup failed")
        sess.status = "closed"
        sess.ended_at = now
        sess.close_reason = (
            f"VNC profile deleted ({', '.join(issues)})"
            if issues
            else "VNC profile deleted"
        )
    _audit(
        db,
        admin.id,
        "VNC_PROFILE_DELETED",
        prof.name,
        (
            f"id={prof.id}, closed_sessions={len(active_sessions)}, "
            f"revoked_tokens={revoked_count}, pending_revocations={pending_count}, "
            f"tunnels_closed={tunnels_closed}, failed_cleanups={failed_cleanups}"
        ),
    )
    db.delete(prof)
    try:
        db.commit()
    except Exception:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to delete VNC profile due to a database error.",
        )


@router.post("/profiles/{profile_id}/favorite")
def toggle_vnc_favorite(
    profile_id: int,
    db: Session = Depends(get_db),
    admin: User = Depends(require_admin),
):
    prof = _get_owned_vnc_profile(db, profile_id, admin)
    prof.is_favorite = not prof.is_favorite
    _audit(db, admin.id, "VNC_PROFILE_FAVORITE_TOGGLED", prof.name, f"is_favorite={prof.is_favorite}")
    db.commit()
    return {"id": prof.id, "is_favorite": prof.is_favorite}


@router.post("/profiles/{profile_id}/duplicate", status_code=status.HTTP_201_CREATED)
def duplicate_vnc_profile(
    profile_id: int,
    db: Session = Depends(get_db),
    admin: User = Depends(require_admin),
):
    orig = _get_owned_vnc_profile(db, profile_id, admin)
    dup = VncConnectionProfile(
        name=f"{orig.name} (Copy {str(uuid.uuid4())[:4]})",
        host_id=orig.host_id,
        host_source=orig.host_source,
        target_host=orig.target_host,
        vnc_port=orig.vnc_port,
        display_number=orig.display_number,
        server_type=orig.server_type,
        auth_mode=orig.auth_mode,
        encryption_mode=orig.encryption_mode,
        ssh_profile_id=orig.ssh_profile_id,
        remote_vnc_host=orig.remote_vnc_host or "127.0.0.1",
        username=orig.username,
        encrypted_password=orig.encrypted_password,
        color_depth=orig.color_depth,
        clipboard_enabled=orig.clipboard_enabled,
        read_only=orig.read_only,
        compress_level=orig.compress_level,
        cursor_mode=orig.cursor_mode,
        timeout_seconds=orig.timeout_seconds,
        is_favorite=False,
        notes=orig.notes,
        created_by=admin.id,
    )
    db.add(dup)
    _audit(db, admin.id, "VNC_PROFILE_DUPLICATED", dup.name, f"source_id={orig.id}")
    db.commit()
    db.refresh(dup)
    host = (
        db.query(InventoryHost).filter(InventoryHost.id == dup.host_id).first()
        if dup.host_id is not None
        else None
    )
    ssh_prof_map, fp_host_ids = _load_ssh_maps(db, [dup])
    return _serialize_vnc_profile(dup, {host.id: host} if host else {}, ssh_prof_map, fp_host_ids)


@router.post("/profiles/{profile_id}/test")
async def test_vnc_connectivity(
    profile_id: int,
    db: Session = Depends(get_db),
    admin: User = Depends(require_admin),
):
    prof = _get_owned_vnc_profile(db, profile_id, admin)
    host = (
        db.query(InventoryHost).filter(InventoryHost.id == prof.host_id).first()
        if prof.host_id is not None
        else None
    )
    if prof.host_source == "inventory" and (not host or not host.is_active):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Linked inventory host is inactive or missing. Reactivate it before testing VNC.",
        )
    target = host.ip_address if host else prof.target_host
    port = 5900 + prof.display_number if prof.display_number is not None else prof.vnc_port
    validate_vnc_target(target, port, prof.encryption_mode, prof.ssh_profile_id)

    try:
        if prof.ssh_profile_id is not None:
            remote_host = validate_remote_vnc_host(prof.remote_vnc_host or "127.0.0.1")
            result = await probe_vnc_rfb_over_ssh_tunnel(
                db,
                ssh_profile_id=prof.ssh_profile_id,
                owner_id=admin.id,
                remote_vnc_host=remote_host,
                remote_vnc_port=port,
                timeout_seconds=prof.timeout_seconds,
            )
        else:
            result = probe_vnc_rfb_banner(target, port, timeout_seconds=prof.timeout_seconds)
    except HTTPException as exc:
        _audit(db, admin.id, "VNC_CONNECTIVITY_TEST_FAILED", prof.name, f"{target}:{port} {exc.detail}")
        db.commit()
        raise

    _audit(
        db,
        admin.id,
        "VNC_CONNECTIVITY_TEST",
        prof.name,
        f"{target}:{port} level={result['check_level']} rfb={result['rfb_version']}",
    )
    db.commit()
    return result


@router.post("/profiles/{profile_id}/connect")
async def connect_vnc_profile(
    profile_id: int,
    db: Session = Depends(get_db),
    admin: User = Depends(require_admin),
):
    await reap_abandoned_vnc_sessions(db)
    prof = _get_owned_vnc_profile(db, profile_id, admin)
    settings = get_settings()

    # Prevent duplicate active sessions for the same user and VNC profile.
    existing_active = (
        db.query(VncSession)
        .filter(
            VncSession.user_id == admin.id,
            VncSession.profile_id == prof.id,
            VncSession.status == "active",
        )
        .first()
    )
    if existing_active:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=(
                f"An active VNC session already exists for '{prof.name}' "
                f"(session_uuid={existing_active.session_uuid}). Disconnect it before reconnecting."
            ),
        )

    host = (
        db.query(InventoryHost).filter(InventoryHost.id == prof.host_id).first()
        if prof.host_id is not None
        else None
    )
    if prof.host_source == "inventory" and (not host or not host.is_active):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Linked inventory host is inactive or missing. Reactivate it before connecting via VNC.",
        )
    target = host.ip_address if host else prof.target_host
    port = 5900 + prof.display_number if prof.display_number is not None else prof.vnc_port
    validate_vnc_target(target, port, prof.encryption_mode, prof.ssh_profile_id)

    # Never silently downgrade an encryption-required profile
    if prof.encryption_mode == "tls_required" and not settings.GUACAMOLE_VNC_TLS_SUPPORTED:
        _audit(db, admin.id, "VNC_SESSION_BLOCKED", prof.name, "TLS required but not enabled on guacd")
        db.commit()
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=(
                "This profile requires TLS/VeNCrypt encryption, but GUACAMOLE_VNC_TLS_SUPPORTED is false. "
                "Use 'ssh_tunnel' loopback forwarding or enable verified TLS support on guacd; "
                "NexusOps will not silently downgrade to plaintext VNC."
            ),
        )

    params: dict[str, str] = {
        "hostname": target,
        "port": str(port),
        "color-depth": str(prof.color_depth),
        "read-only": "true" if prof.read_only else "false",
        "disable-copy": "false" if prof.clipboard_enabled else "true",
        "disable-paste": "false" if prof.clipboard_enabled else "true",
        "compress-level": str(prof.compress_level),
        "cursor": prof.cursor_mode,
        "autoretry": "0",
    }

    if prof.auth_mode == "vnc_password":
        if not prof.encrypted_password:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Profile uses VNC password authentication, but no password is saved.",
            )
        try:
            params["password"] = decrypt_secret(prof.encrypted_password)
        except CredentialEncryptionError:
            _audit(db, admin.id, "VNC_SESSION_FAILED", prof.name, "Credential decryption error")
            db.commit()
            raise HTTPException(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                detail="Failed to decrypt saved VNC password. Verify CREDENTIAL_ENCRYPTION_KEY.",
            )
    elif prof.auth_mode == "username_password":
        if not prof.username or not prof.encrypted_password:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Profile requires both username and password.",
            )
        params["username"] = prof.username
        try:
            params["password"] = decrypt_secret(prof.encrypted_password)
        except CredentialEncryptionError:
            _audit(db, admin.id, "VNC_SESSION_FAILED", prof.name, "Credential decryption error")
            db.commit()
            raise HTTPException(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                detail="Failed to decrypt saved VNC password. Verify CREDENTIAL_ENCRYPTION_KEY.",
            )

    session_uuid = str(uuid.uuid4())
    conn_name = f"nexusops-vnc-{prof.id}-{session_uuid[:8]}"

    # Fail fast before opening an SSH tunnel if Guacamole itself is unconfigured.
    if not is_guacamole_configured():
        err_msg = "Apache Guacamole is not configured. Set GUACAMOLE_URL and GUACAMOLE_JSON_SECRET_KEY."
        db.add(
            VncSession(
                session_uuid=session_uuid,
                profile_id=prof.id,
                host_id=prof.host_id,
                target_host=target,
                target_port=port,
                user_id=admin.id,
                guacamole_connection_id=conn_name,
                status="failed",
                ended_at=datetime.now(timezone.utc),
                close_reason=err_msg,
            )
        )
        _audit(db, admin.id, "VNC_SESSION_FAILED", prof.name, err_msg)
        db.commit()
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=err_msg)

    tunnel_info: Optional[dict] = None
    if prof.ssh_profile_id is not None:
        remote_host = validate_remote_vnc_host(prof.remote_vnc_host or "127.0.0.1")
        try:
            tunnel_info = await open_vnc_ssh_tunnel(
                db,
                ssh_profile_id=prof.ssh_profile_id,
                owner_id=admin.id,
                remote_vnc_host=remote_host,
                remote_vnc_port=port,
                session_uuid=session_uuid,
                timeout_seconds=prof.timeout_seconds,
            )
        except HTTPException as exc:
            db.add(
                VncSession(
                    session_uuid=session_uuid,
                    profile_id=prof.id,
                    host_id=prof.host_id,
                    target_host=target,
                    target_port=port,
                    user_id=admin.id,
                    guacamole_connection_id=conn_name,
                    status="failed",
                    ended_at=datetime.now(timezone.utc),
                    close_reason=str(exc.detail)[:250],
                )
            )
            _audit(db, admin.id, "VNC_TUNNEL_FAILED", prof.name, f"target={target}:{port} err={exc.detail}")
            db.commit()
            raise
        params["hostname"] = tunnel_info["guacd_target_host"]
        params["port"] = str(tunnel_info["local_port"])

    try:
        guac = await create_guacamole_vnc_session(
            username=admin.username,
            connection_name=conn_name,
            parameters=params,
            session_uuid=session_uuid,
            timeout_seconds=prof.timeout_seconds,
        )
    except GuacamoleError as exc:
        if tunnel_info:
            await close_vnc_ssh_tunnel(session_uuid)
        db.add(
            VncSession(
                session_uuid=session_uuid,
                profile_id=prof.id,
                host_id=prof.host_id,
                target_host=target,
                target_port=port,
                user_id=admin.id,
                guacamole_connection_id=conn_name,
                status="failed",
                ended_at=datetime.now(timezone.utc),
                close_reason=str(exc)[:250],
            )
        )
        _audit(db, admin.id, "VNC_SESSION_FAILED", prof.name, f"target={target}:{port} err={exc}")
        db.commit()
        raise HTTPException(status_code=exc.status_code, detail=str(exc))

    now = datetime.now(timezone.utc)
    db.add(
        VncSession(
            session_uuid=session_uuid,
            profile_id=prof.id,
            host_id=prof.host_id,
            target_host=target,
            target_port=port,
            user_id=admin.id,
            guacamole_connection_id=guac["connection_id"],
            tunnel_id=tunnel_info["tunnel_id"] if tunnel_info else None,
            tunnel_bind_host=tunnel_info["bind_host"] if tunnel_info else None,
            tunnel_local_port=tunnel_info["local_port"] if tunnel_info else None,
            status="active",
            started_at=now,
        )
    )
    prof.last_connected_at = now
    _audit(
        db,
        admin.id,
        "VNC_SESSION_STARTED",
        prof.name,
        (
            f"session={session_uuid} target={target}:{port} server={prof.server_type} "
            f"ssh_tunneled={bool(tunnel_info)}"
        ),
    )
    try:
        db.commit()
    except Exception:
        db.rollback()
        await revoke_guacamole_token(session_uuid)
        if tunnel_info:
            await close_vnc_ssh_tunnel(session_uuid)
        raise

    return {
        "session_uuid": session_uuid,
        "profile_id": prof.id,
        "profile_name": prof.name,
        "host_source": prof.host_source,
        "hostname": host.hostname if host else target,
        "target_host": target,
        "target_port": port,
        "server_type": prof.server_type,
        "auth_mode": prof.auth_mode,
        "encryption_mode": prof.encryption_mode,
        "ssh_tunneled": bool(tunnel_info),
        "tunnel_endpoint": (
            f"{tunnel_info['guacd_target_host']}:{tunnel_info['local_port']}"
            if tunnel_info
            else None
        ),
        "color_depth": prof.color_depth,
        "read_only": prof.read_only,
        "clipboard_enabled": prof.clipboard_enabled,
        "client_url": guac["client_url"],
        "expires_at": guac["expires_at"],
    }


@router.get("/sessions")
async def list_vnc_sessions(
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=25, ge=1, le=100),
    db: Session = Depends(get_db),
    admin: User = Depends(require_admin),
):
    await reap_abandoned_vnc_sessions(db)
    query = db.query(VncSession).filter(VncSession.user_id == admin.id)
    total = query.count()
    rows = (
        query.order_by(VncSession.id.desc())
        .offset((page - 1) * page_size)
        .limit(page_size)
        .all()
    )
    host_ids = {r.host_id for r in rows if r.host_id is not None}
    hosts = (
        db.query(InventoryHost).filter(InventoryHost.id.in_(host_ids)).all()
        if host_ids
        else []
    )
    host_map = {h.id: h for h in hosts}
    prof_ids = {r.profile_id for r in rows if r.profile_id is not None}
    profs = (
        db.query(VncConnectionProfile).filter(VncConnectionProfile.id.in_(prof_ids)).all()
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
        host = host_map.get(s.host_id) if s.host_id is not None else None
        active_t = get_active_vnc_tunnel_info(s.session_uuid)
        items.append(
            {
                "session_uuid": s.session_uuid,
                "profile_id": s.profile_id,
                "profile_name": prof_map.get(s.profile_id) if s.profile_id else None,
                "host_id": s.host_id,
                "hostname": host.hostname if host else s.target_host,
                "target_host": s.target_host,
                "target_port": s.target_port,
                "ssh_tunneled": bool(s.tunnel_id or active_t),
                "tunnel_active": bool(active_t),
                "tunnel_endpoint": (
                    f"{s.tunnel_bind_host}:{s.tunnel_local_port}"
                    if s.tunnel_bind_host and s.tunnel_local_port
                    else None
                ),
                "status": s.status,
                "started_at": s.started_at.isoformat() if s.started_at else None,
                "ended_at": s.ended_at.isoformat() if s.ended_at else None,
                "duration_seconds": max(0, duration),
                "close_reason": s.close_reason,
            }
        )
    return {"items": items, "total": total, "page": page, "page_size": page_size}


@router.post("/sessions/{session_uuid}/close")
async def close_vnc_session(
    session_uuid: str,
    db: Session = Depends(get_db),
    admin: User = Depends(require_admin),
):
    sess = db.query(VncSession).filter(VncSession.session_uuid == session_uuid).first()
    if not sess:
        raise HTTPException(status_code=404, detail="VNC session not found")
    if sess.user_id is not None and sess.user_id != admin.id:
        raise HTTPException(status_code=403, detail="Not authorized to close this VNC session")

    token_revoked = await revoke_guacamole_token(session_uuid)
    tunnel_closed = await close_vnc_ssh_tunnel(session_uuid)
    if sess.status == "active":
        sess.status = "closed"
        sess.ended_at = datetime.now(timezone.utc)
        sess.tunnel_id = None
        sess.tunnel_local_port = None
        sess.close_reason = "Closed by administrator"
        _audit(
            db,
            admin.id,
            "VNC_SESSION_CLOSED",
            session_uuid,
            f"Closed by administrator (token_revoked={token_revoked}, tunnel_closed={tunnel_closed})",
        )
        db.commit()
    return {
        "session_uuid": sess.session_uuid,
        "status": sess.status,
        "token_revoked": token_revoked,
        "tunnel_closed": tunnel_closed,
    }
