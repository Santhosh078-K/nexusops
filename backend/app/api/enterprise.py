import json
from datetime import datetime, timezone
from typing import Dict, List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.deps import get_current_user, require_admin, require_operator, require_viewer
from app.core.security import get_password_hash
from app.models.models import (
    ApplicationSetting,
    ApprovalRequest,
    AuditLog,
    BackupRecord,
    EncryptedSecret,
    InventoryHost,
    RoleDefinition,
    SoftwarePackage,
    User,
    UserSession,
)
from app.services.enterprise_service import (
    create_sqlite_backup,
    encrypt_secret,
    verify_backup_checksum,
)

router = APIRouter(tags=["Enterprise Security & Admin"])


def _audit(db: Session, user_id: int, action: str, target: str, details: str) -> None:
    db.add(AuditLog(user_id=user_id, action=action, target=target, details=details))


# ---------------------------------------------------------------------------
# Custom Roles & RBAC
# ---------------------------------------------------------------------------

class RoleCreate(BaseModel):
    name: str = Field(..., min_length=2, max_length=64)
    description: Optional[str] = None
    permissions: List[str] = Field(default_factory=list)


@router.get("/api/roles")
def list_roles(db: Session = Depends(get_db), _: User = Depends(require_admin)):
    roles = db.query(RoleDefinition).order_by(RoleDefinition.id.asc()).all()
    return [
        {
            "id": r.id,
            "name": r.name,
            "description": r.description,
            "permissions": json.loads(r.permissions),
            "is_builtin": r.is_builtin,
        }
        for r in roles
    ]


@router.post("/api/roles", status_code=status.HTTP_201_CREATED)
def create_role(payload: RoleCreate, db: Session = Depends(get_db), admin: User = Depends(require_admin)):
    if db.query(RoleDefinition).filter(RoleDefinition.name == payload.name).first():
        raise HTTPException(status_code=409, detail="Role already exists")
    role = RoleDefinition(
        name=payload.name,
        description=payload.description,
        permissions=json.dumps(payload.permissions),
        is_builtin=False,
    )
    db.add(role)
    db.flush()
    _audit(db, admin.id, "ROLE_CREATED", role.name, f"permissions={len(payload.permissions)}")
    db.commit()
    return {"id": role.id, "name": role.name, "permissions": payload.permissions}


# ---------------------------------------------------------------------------
# User Management & Session Revocation
# ---------------------------------------------------------------------------

class UserUpdate(BaseModel):
    email: Optional[str] = None
    role: Optional[str] = Field(default=None, pattern="^(administrator|operator|viewer)$")
    is_active: Optional[bool] = None


class PasswordReset(BaseModel):
    new_password: str = Field(..., min_length=8, max_length=128)


@router.put("/api/users/{user_id}")
def update_user(user_id: int, payload: UserUpdate, db: Session = Depends(get_db), admin: User = Depends(require_admin)):
    user = db.query(User).filter(User.id == user_id).first()
    if not user:
        raise HTTPException(status_code=404, detail="User not found")
    for k, v in payload.model_dump(exclude_unset=True).items():
        setattr(user, k, v)
    _audit(db, admin.id, "USER_UPDATED", user.username, f"role={user.role}, active={user.is_active}")
    db.commit()
    return {"id": user.id, "username": user.username, "role": user.role, "is_active": user.is_active}


@router.post("/api/users/{user_id}/reset-password")
def reset_user_password(user_id: int, payload: PasswordReset, db: Session = Depends(get_db), admin: User = Depends(require_admin)):
    user = db.query(User).filter(User.id == user_id).first()
    if not user:
        raise HTTPException(status_code=404, detail="User not found")
    user.password_hash = get_password_hash(payload.new_password)
    _audit(db, admin.id, "USER_PASSWORD_RESET", user.username, "Password reset by administrator")
    db.commit()
    return {"status": "password_reset"}


@router.get("/api/sessions")
def list_sessions(db: Session = Depends(get_db), current_user: User = Depends(get_current_user)):
    q = db.query(UserSession)
    if current_user.role != "administrator":
        q = q.filter(UserSession.user_id == current_user.id)
    sessions = q.order_by(UserSession.id.desc()).limit(50).all()
    return [
        {
            "id": s.id,
            "user_id": s.user_id,
            "is_revoked": s.is_revoked,
            "expires_at": s.expires_at.isoformat(),
            "created_at": s.created_at.isoformat(),
        }
        for s in sessions
    ]


@router.post("/api/sessions/{session_id}/revoke")
def revoke_session(session_id: int, db: Session = Depends(get_db), current_user: User = Depends(get_current_user)):
    s = db.query(UserSession).filter(UserSession.id == session_id).first()
    if not s:
        raise HTTPException(status_code=404, detail="Session not found")
    if current_user.role != "administrator" and s.user_id != current_user.id:
        raise HTTPException(status_code=403, detail="Not authorized to revoke this session")
    s.is_revoked = True
    _audit(db, current_user.id, "SESSION_REVOKED", f"session:{s.id}", f"user_id={s.user_id}")
    db.commit()
    return {"id": s.id, "is_revoked": True}


# ---------------------------------------------------------------------------
# Approval Workflows (Separation of Duties)
# ---------------------------------------------------------------------------

class ApprovalCreate(BaseModel):
    request_type: str = Field(..., pattern="^(software_deploy|destructive_playbook|schedule)$")
    target_id: Optional[int] = None
    target_name: str = Field(..., min_length=1, max_length=255)
    reason: Optional[str] = None


class ApprovalDecision(BaseModel):
    decision: str = Field(..., pattern="^(approved|rejected)$")
    reason: Optional[str] = None


@router.get("/api/approvals")
def list_approvals(db: Session = Depends(get_db), _: User = Depends(require_viewer)):
    reqs = db.query(ApprovalRequest).order_by(ApprovalRequest.id.desc()).limit(100).all()
    return [
        {
            "id": r.id,
            "request_type": r.request_type,
            "target_name": r.target_name,
            "requested_by": r.requested_by,
            "approved_by": r.approved_by,
            "status": r.status,
            "reason": r.reason,
            "created_at": r.created_at.isoformat(),
        }
        for r in reqs
    ]


@router.post("/api/approvals", status_code=status.HTTP_201_CREATED)
def create_approval(payload: ApprovalCreate, db: Session = Depends(get_db), user: User = Depends(require_operator)):
    req = ApprovalRequest(
        request_type=payload.request_type,
        target_id=payload.target_id,
        target_name=payload.target_name,
        requested_by=user.id,
        reason=payload.reason,
        status="pending",
    )
    db.add(req)
    db.flush()
    _audit(db, user.id, "APPROVAL_REQUESTED", req.target_name, f"type={req.request_type}")
    db.commit()
    return {"id": req.id, "status": req.status}


@router.post("/api/approvals/{req_id}/decide")
def decide_approval(req_id: int, payload: ApprovalDecision, db: Session = Depends(get_db), admin: User = Depends(require_admin)):
    req = db.query(ApprovalRequest).filter(ApprovalRequest.id == req_id).first()
    if not req:
        raise HTTPException(status_code=404, detail="Approval request not found")
    if req.requested_by == admin.id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Separation of duties: requester cannot approve their own request",
        )
    req.status = payload.decision
    req.approved_by = admin.id
    req.decided_at = datetime.now(timezone.utc)
    if payload.reason:
        req.reason = payload.reason
    _audit(db, admin.id, f"APPROVAL_{payload.decision.upper()}", req.target_name, f"id={req.id}")
    db.commit()
    return {"id": req.id, "status": req.status, "approved_by": admin.id}


# ---------------------------------------------------------------------------
# Secrets Vault (Fernet Encrypted, Never Exposes Plaintext)
# ---------------------------------------------------------------------------

class SecretCreate(BaseModel):
    name: str = Field(..., min_length=1, max_length=128)
    secret_type: str = Field(default="api_token", max_length=64)
    value: str = Field(..., min_length=1)


class SecretRotate(BaseModel):
    new_value: str = Field(..., min_length=1)


@router.get("/api/secrets")
def list_secrets(db: Session = Depends(get_db), _: User = Depends(require_admin)):
    secrets = db.query(EncryptedSecret).order_by(EncryptedSecret.id.desc()).all()
    return [
        {
            "id": s.id,
            "name": s.name,
            "secret_type": s.secret_type,
            "last_rotated_at": s.last_rotated_at.isoformat(),
        }
        for s in secrets
    ]


@router.post("/api/secrets", status_code=status.HTTP_201_CREATED)
def create_secret(payload: SecretCreate, db: Session = Depends(get_db), admin: User = Depends(require_admin)):
    if db.query(EncryptedSecret).filter(EncryptedSecret.name == payload.name).first():
        raise HTTPException(status_code=409, detail="Secret name already exists")
    sec = EncryptedSecret(
        name=payload.name,
        secret_type=payload.secret_type,
        encrypted_value=encrypt_secret(payload.value),
        created_by=admin.id,
    )
    db.add(sec)
    db.flush()
    _audit(db, admin.id, "SECRET_CREATED", sec.name, f"type={sec.secret_type}")
    db.commit()
    return {"id": sec.id, "name": sec.name, "secret_type": sec.secret_type}


@router.post("/api/secrets/{secret_id}/rotate")
def rotate_secret(secret_id: int, payload: SecretRotate, db: Session = Depends(get_db), admin: User = Depends(require_admin)):
    sec = db.query(EncryptedSecret).filter(EncryptedSecret.id == secret_id).first()
    if not sec:
        raise HTTPException(status_code=404, detail="Secret not found")
    sec.encrypted_value = encrypt_secret(payload.new_value)
    sec.last_rotated_at = datetime.now(timezone.utc)
    _audit(db, admin.id, "SECRET_ROTATED", sec.name, "Rotated encrypted secret")
    db.commit()
    return {"id": sec.id, "name": sec.name, "last_rotated_at": sec.last_rotated_at.isoformat()}


# ---------------------------------------------------------------------------
# Audit Logs, Compliance, Backups & System Settings
# ---------------------------------------------------------------------------

@router.get("/api/audit-logs")
def list_audit_logs(
    action: Optional[str] = Query(default=None),
    db: Session = Depends(get_db),
    _: User = Depends(require_viewer),
):
    q = db.query(AuditLog)
    if action:
        q = q.filter(AuditLog.action.ilike(f"%{action}%"))
    logs = q.order_by(AuditLog.id.desc()).limit(200).all()
    return [
        {
            "id": l.id,
            "user_id": l.user_id,
            "action": l.action,
            "target": l.target,
            "timestamp": l.timestamp.isoformat(),
            "details": l.details,
        }
        for l in logs
    ]


@router.get("/api/compliance/summary")
def get_compliance_summary(db: Session = Depends(get_db), _: User = Depends(require_viewer)):
    active_hosts = db.query(InventoryHost).filter(InventoryHost.is_active.is_(True))
    total_hosts = active_hosts.count()
    online_hosts = active_hosts.filter(InventoryHost.status == "online").count()
    ssh_hosts = active_hosts.filter(InventoryHost.connection_type == "ssh").count()
    winrm_hosts = active_hosts.filter(InventoryHost.connection_type == "winrm").count()
    verified_pkgs = db.query(SoftwarePackage).filter(SoftwarePackage.sha256_checksum.isnot(None)).count()

    return {
        "checks": [
            {"name": "Host Availability", "status": "measured", "detail": f"{online_hosts}/{total_hosts} hosts online"},
            {"name": "SSH Managed Hosts", "status": "measured", "detail": f"{ssh_hosts} hosts configured"},
            {"name": "WinRM Managed Hosts", "status": "measured", "detail": f"{winrm_hosts} hosts configured"},
            {"name": "Software Checksum Integrity", "status": "measured", "detail": f"{verified_pkgs} packages SHA-256 verified"},
            {"name": "OS Patch Compliance", "status": "not_measured", "detail": "Run OS audit playbook to measure"},
            {"name": "Disk Space Thresholds", "status": "not_measured", "detail": "Run disk audit playbook to measure"},
        ]
    }


@router.get("/api/backups")
def list_backups(db: Session = Depends(get_db), _: User = Depends(require_admin)):
    rows = db.query(BackupRecord).order_by(BackupRecord.id.desc()).all()
    return [
        {
            "id": b.id,
            "filename": b.filename,
            "size_bytes": b.size_bytes,
            "sha256_checksum": b.sha256_checksum,
            "status": b.status,
            "created_at": b.created_at.isoformat(),
        }
        for b in rows
    ]


@router.post("/api/backups", status_code=status.HTTP_201_CREATED)
def create_backup(db: Session = Depends(get_db), admin: User = Depends(require_admin)):
    filename, fpath, size_bytes, checksum = create_sqlite_backup()
    rec = BackupRecord(
        filename=filename,
        file_path=fpath,
        size_bytes=size_bytes,
        sha256_checksum=checksum,
        status="verified",
        created_by=admin.id,
    )
    db.add(rec)
    db.flush()
    _audit(db, admin.id, "DATABASE_BACKUP_CREATED", filename, f"size={size_bytes}")
    db.commit()
    return {"id": rec.id, "filename": rec.filename, "size_bytes": rec.size_bytes, "sha256_checksum": rec.sha256_checksum}


@router.post("/api/backups/{backup_id}/validate")
def validate_backup(backup_id: int, db: Session = Depends(get_db), _: User = Depends(require_admin)):
    rec = db.query(BackupRecord).filter(BackupRecord.id == backup_id).first()
    if not rec:
        raise HTTPException(status_code=404, detail="Backup not found")
    valid = verify_backup_checksum(rec.file_path, rec.sha256_checksum)
    return {"id": rec.id, "valid": valid}


@router.get("/api/settings")
def get_settings_map(db: Session = Depends(get_db), _: User = Depends(require_admin)):
    rows = db.query(ApplicationSetting).all()
    return {r.setting_key: r.setting_value for r in rows}


@router.put("/api/settings")
def update_settings_map(payload: Dict[str, str], db: Session = Depends(get_db), admin: User = Depends(require_admin)):
    for k, v in payload.items():
        if not k or len(k) > 128:
            raise HTTPException(status_code=400, detail=f"Invalid setting key: {k}")
        existing = db.query(ApplicationSetting).filter(ApplicationSetting.setting_key == k).first()
        if existing:
            existing.setting_value = v
        else:
            db.add(ApplicationSetting(setting_key=k, setting_value=v))
    _audit(db, admin.id, "SETTINGS_UPDATED", "application_settings", f"keys={','.join(payload.keys())}")
    db.commit()
    return {"status": "updated"}
