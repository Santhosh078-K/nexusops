import os
import uuid
from datetime import datetime, timezone
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.deps import require_admin, require_viewer
from app.models.models import AuditLog, InventoryHost, RdpConnectionProfile, User
from app.services.enterprise_service import encrypt_secret
from app.services.onboarding_service import test_tcp_connectivity

router = APIRouter(prefix="/api/rdp", tags=["Windows Remote Desktop (RDP)"])


def _audit(db: Session, user_id: int, action: str, target: str, details: str) -> None:
    db.add(AuditLog(user_id=user_id, action=action, target=target, details=details))


class RdpProfileIn(BaseModel):
    name: str = Field(..., min_length=1, max_length=128)
    host_id: int
    rdp_port: int = Field(default=3389, ge=1, le=65535)
    username: str = Field(..., min_length=1, max_length=128)
    password: Optional[str] = None
    domain: Optional[str] = None
    resolution: str = Field(default="1920x1080", max_length=32)
    color_depth: int = Field(default=24, ge=8, le=32)
    clipboard_enabled: bool = True
    file_transfer_enabled: bool = True
    nla_enabled: bool = True


@router.get("/hosts")
def list_windows_hosts(db: Session = Depends(get_db), _: User = Depends(require_admin)):
    hosts = db.query(InventoryHost).filter(InventoryHost.connection_type == "winrm").all()
    return [
        {
            "id": h.id,
            "hostname": h.hostname,
            "ip_address": h.ip_address,
            "operating_system": h.operating_system,
            "status": h.status,
        }
        for h in hosts
    ]


@router.get("/profiles")
def list_rdp_profiles(db: Session = Depends(get_db), _: User = Depends(require_admin)):
    rows = db.query(RdpConnectionProfile).order_by(RdpConnectionProfile.id.desc()).all()
    return [
        {
            "id": p.id,
            "name": p.name,
            "host_id": p.host_id,
            "rdp_port": p.rdp_port,
            "username": p.username,
            "domain": p.domain,
            "resolution": p.resolution,
            "color_depth": p.color_depth,
            "clipboard_enabled": p.clipboard_enabled,
            "file_transfer_enabled": p.file_transfer_enabled,
            "nla_enabled": p.nla_enabled,
            "is_favorite": p.is_favorite,
            "last_connected_at": p.last_connected_at.isoformat() if p.last_connected_at else None,
        }
        for p in rows
    ]


@router.post("/profiles", status_code=status.HTTP_201_CREATED)
def create_rdp_profile(
    payload: RdpProfileIn,
    db: Session = Depends(get_db),
    admin: User = Depends(require_admin),
):
    host = db.query(InventoryHost).filter(InventoryHost.id == payload.host_id).first()
    if not host:
        raise HTTPException(status_code=404, detail="Windows inventory host not found")
    if db.query(RdpConnectionProfile).filter(RdpConnectionProfile.name == payload.name).first():
        raise HTTPException(status_code=409, detail="RDP profile name already exists")

    data = payload.model_dump(exclude={"password"})
    enc_pw = encrypt_secret(payload.password) if payload.password else None
    prof = RdpConnectionProfile(**data, encrypted_password=enc_pw, created_by=admin.id)
    db.add(prof)
    _audit(db, admin.id, "RDP_PROFILE_CREATED", prof.name, f"host={host.hostname}")
    db.commit()
    db.refresh(prof)
    return {"id": prof.id, "name": prof.name}


@router.delete("/profiles/{profile_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_rdp_profile(
    profile_id: int,
    db: Session = Depends(get_db),
    admin: User = Depends(require_admin),
):
    prof = db.query(RdpConnectionProfile).filter(RdpConnectionProfile.id == profile_id).first()
    if not prof:
        raise HTTPException(status_code=404, detail="RDP profile not found")
    _audit(db, admin.id, "RDP_PROFILE_DELETED", prof.name, f"id={prof.id}")
    db.delete(prof)
    db.commit()


@router.post("/profiles/{profile_id}/favorite")
def toggle_rdp_favorite(
    profile_id: int,
    db: Session = Depends(get_db),
    admin: User = Depends(require_admin),
):
    prof = db.query(RdpConnectionProfile).filter(RdpConnectionProfile.id == profile_id).first()
    if not prof:
        raise HTTPException(status_code=404, detail="RDP profile not found")
    prof.is_favorite = not prof.is_favorite
    db.commit()
    return {"id": prof.id, "is_favorite": prof.is_favorite}


@router.post("/profiles/{profile_id}/duplicate", status_code=status.HTTP_201_CREATED)
def duplicate_rdp_profile(
    profile_id: int,
    db: Session = Depends(get_db),
    admin: User = Depends(require_admin),
):
    orig = db.query(RdpConnectionProfile).filter(RdpConnectionProfile.id == profile_id).first()
    if not orig:
        raise HTTPException(status_code=404, detail="RDP profile not found")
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
    db.commit()
    db.refresh(dup)
    return {"id": dup.id, "name": dup.name}


@router.post("/profiles/{profile_id}/test")
def test_rdp_connectivity(
    profile_id: int,
    db: Session = Depends(get_db),
    admin: User = Depends(require_admin),
):
    prof = db.query(RdpConnectionProfile).filter(RdpConnectionProfile.id == profile_id).first()
    if not prof:
        raise HTTPException(status_code=404, detail="RDP profile not found")
    host = db.query(InventoryHost).filter(InventoryHost.id == prof.host_id).first()
    if not host:
        raise HTTPException(status_code=404, detail="Inventory host not found")

    ok, msg = test_tcp_connectivity(host.ip_address, prof.rdp_port)
    _audit(db, admin.id, "RDP_CONNECTIVITY_TEST", prof.name, msg)
    db.commit()
    if not ok:
        raise HTTPException(status_code=502, detail=msg)
    return {"reachable": True, "message": msg}


@router.post("/profiles/{profile_id}/connect")
def connect_rdp_profile(
    profile_id: int,
    db: Session = Depends(get_db),
    admin: User = Depends(require_admin),
):
    prof = db.query(RdpConnectionProfile).filter(RdpConnectionProfile.id == profile_id).first()
    if not prof:
        raise HTTPException(status_code=404, detail="RDP profile not found")
    host = db.query(InventoryHost).filter(InventoryHost.id == prof.host_id).first()
    if not host:
        raise HTTPException(status_code=404, detail="Inventory host not found")

    prof.last_connected_at = datetime.now(timezone.utc)
    _audit(db, admin.id, "RDP_SESSION_STARTED", prof.name, f"host={host.hostname}:{prof.rdp_port}")
    db.commit()

    guac_url = os.getenv("GUACAMOLE_URL", "http://localhost:8085/guacamole")
    return {
        "profile_id": prof.id,
        "hostname": host.hostname,
        "guacamole_url": guac_url,
        "resolution": prof.resolution,
        "nla_enabled": prof.nla_enabled,
    }
