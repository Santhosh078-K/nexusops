from datetime import datetime, timezone
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.deps import require_admin, require_operator, require_viewer
from app.models.models import AuditLog, HostEnrollment, Job, OllamaConfig, Playbook, User
from app.services.ollama_service import (
    ollama_generate,
    ollama_get_models,
    validate_generated_playbook_yaml,
)
from app.services.onboarding_service import (
    check_duplicate_host,
    ensure_ed25519_keypair,
    reactivate_host_in_inventory,
    register_host_in_inventory,
    test_tcp_connectivity,
    validate_host_input,
    verify_ssh_and_install_key,
    verify_winrm_auth,
)
from app.services.software_service import redact_secrets

router = APIRouter(tags=["Onboarding & Local AI"])


def _audit(db: Session, user_id: int, action: str, target: str, details: str) -> None:
    db.add(AuditLog(user_id=user_id, action=action, target=target, details=details))


# ---------------------------------------------------------------------------
# Host Onboarding (Windows & Linux)
# ---------------------------------------------------------------------------

class WindowsEnrollIn(BaseModel):
    hostname: str = Field(..., min_length=1, max_length=255)
    ip_address: str = Field(..., min_length=1, max_length=64)
    username: str = Field(..., min_length=1, max_length=128)
    password: str = Field(..., min_length=1)
    port: int = Field(default=5985, ge=1, le=65535)
    transport: str = Field(default="ntlm", pattern="^(ntlm|kerberos|basic)$")
    reactivate_existing: bool = False


class LinuxEnrollIn(BaseModel):
    hostname: str = Field(..., min_length=1, max_length=255)
    ip_address: str = Field(..., min_length=1, max_length=64)
    username: str = Field(..., min_length=1, max_length=128)
    password: str = Field(..., min_length=1)
    port: int = Field(default=22, ge=1, le=65535)
    reactivate_existing: bool = False


@router.post("/api/onboarding/windows", status_code=status.HTTP_201_CREATED)
def enroll_windows_host(
    payload: WindowsEnrollIn,
    db: Session = Depends(get_db),
    admin: User = Depends(require_admin),
):
    validate_host_input(payload.hostname, payload.ip_address)
    existing_inactive = check_duplicate_host(
        db,
        payload.hostname,
        payload.ip_address,
        reactivate_existing=payload.reactivate_existing,
        connection_type="winrm",
    )

    enr = HostEnrollment(
        hostname=payload.hostname,
        ip_address=payload.ip_address,
        os_type="windows",
        username=payload.username,
        port=payload.port,
        status="connecting",
        step_detail="Testing WinRM TCP connectivity",
        created_by=admin.id,
    )
    db.add(enr)
    db.flush()

    ok, msg = test_tcp_connectivity(payload.ip_address, payload.port)
    if not ok:
        enr.status = "failed"
        enr.error_message = msg
        _audit(db, admin.id, "WINDOWS_ENROLL_FAILED", payload.hostname, msg)
        db.commit()
        return {"id": enr.id, "status": enr.status, "error_message": enr.error_message}

    auth_ok, auth_msg = verify_winrm_auth(
        payload.ip_address, payload.port, payload.username, payload.password, payload.transport
    )
    if not auth_ok:
        enr.status = "failed"
        enr.step_detail = "TCP port reachable, but WinRM authentication failed"
        enr.error_message = auth_msg
        _audit(db, admin.id, "WINDOWS_ENROLL_AUTH_FAILED", payload.hostname, auth_msg)
        db.commit()
        return {"id": enr.id, "status": enr.status, "error_message": enr.error_message}

    if existing_inactive is not None:
        inv_host = reactivate_host_in_inventory(db, existing_inactive, changed_by_id=admin.id)
        action = "WINDOWS_ENROLL_REACTIVATED"
    else:
        inv_host = register_host_in_inventory(db, payload.hostname, payload.ip_address, "windows")
        action = "WINDOWS_ENROLL_COMPLETED"
    enr.inventory_host_id = inv_host.id
    enr.status = "completed"
    enr.step_detail = auth_msg
    _audit(db, admin.id, action, payload.hostname, f"ip={payload.ip_address}, host_id={inv_host.id}")
    db.commit()
    return {
        "id": enr.id,
        "status": enr.status,
        "inventory_host_id": inv_host.id,
        "reactivated": existing_inactive is not None,
    }


@router.post("/api/onboarding/linux", status_code=status.HTTP_201_CREATED)
def enroll_linux_host(
    payload: LinuxEnrollIn,
    db: Session = Depends(get_db),
    admin: User = Depends(require_admin),
):
    validate_host_input(payload.hostname, payload.ip_address)
    existing_inactive = check_duplicate_host(
        db,
        payload.hostname,
        payload.ip_address,
        reactivate_existing=payload.reactivate_existing,
        connection_type="ssh",
    )

    enr = HostEnrollment(
        hostname=payload.hostname,
        ip_address=payload.ip_address,
        os_type="linux",
        username=payload.username,
        port=payload.port,
        status="connecting",
        step_detail="Testing SSH TCP connectivity",
        created_by=admin.id,
    )
    db.add(enr)
    db.flush()

    ok, msg = test_tcp_connectivity(payload.ip_address, payload.port)
    if not ok:
        enr.status = "failed"
        enr.error_message = msg
        _audit(db, admin.id, "LINUX_ENROLL_FAILED", payload.hostname, msg)
        db.commit()
        return {"id": enr.id, "status": enr.status, "error_message": enr.error_message}

    auth_ok, auth_msg = verify_ssh_and_install_key(
        payload.ip_address, payload.port, payload.username, payload.password
    )
    if not auth_ok:
        enr.status = "failed"
        enr.step_detail = "TCP port reachable, but SSH authentication/key verification failed"
        enr.error_message = auth_msg
        _audit(db, admin.id, "LINUX_ENROLL_AUTH_FAILED", payload.hostname, auth_msg)
        db.commit()
        return {"id": enr.id, "status": enr.status, "error_message": enr.error_message}

    if existing_inactive is not None:
        inv_host = reactivate_host_in_inventory(db, existing_inactive, changed_by_id=admin.id)
        action = "LINUX_ENROLL_REACTIVATED"
    else:
        inv_host = register_host_in_inventory(db, payload.hostname, payload.ip_address, "linux")
        action = "LINUX_ENROLL_COMPLETED"
    enr.inventory_host_id = inv_host.id
    enr.status = "completed"
    enr.step_detail = auth_msg
    _audit(db, admin.id, action, payload.hostname, f"ip={payload.ip_address}, host_id={inv_host.id}")
    db.commit()
    return {
        "id": enr.id,
        "status": enr.status,
        "inventory_host_id": inv_host.id,
        "reactivated": existing_inactive is not None,
    }


@router.get("/api/onboarding/enrollments")
def list_enrollments(db: Session = Depends(get_db), _: User = Depends(require_viewer)):
    rows = db.query(HostEnrollment).order_by(HostEnrollment.id.desc()).limit(100).all()
    return [
        {
            "id": r.id,
            "hostname": r.hostname,
            "ip_address": r.ip_address,
            "os_type": r.os_type,
            "username": r.username,
            "port": r.port,
            "status": r.status,
            "step_detail": r.step_detail,
            "error_message": r.error_message,
            "inventory_host_id": r.inventory_host_id,
            "created_at": r.created_at.isoformat(),
        }
        for r in rows
    ]


# ---------------------------------------------------------------------------
# Local Ollama AI Integration
# ---------------------------------------------------------------------------

class OllamaConfigIn(BaseModel):
    endpoint_url: str = Field(default="http://localhost:11434", min_length=8, max_length=512)
    selected_model: Optional[str] = None
    timeout_seconds: int = Field(default=60, ge=5, le=300)


class AiPromptIn(BaseModel):
    prompt: str = Field(..., min_length=3, max_length=2000)


class AiTroubleshootIn(BaseModel):
    job_id: Optional[int] = None
    error_text: str = Field(..., min_length=3, max_length=4000)


@router.get("/api/ai/ollama/config")
def get_ollama_config(db: Session = Depends(get_db), _: User = Depends(require_viewer)):
    cfg = db.query(OllamaConfig).first()
    if not cfg:
        return {"endpoint_url": "http://localhost:11434", "selected_model": None, "is_connected": False}
    return {
        "endpoint_url": cfg.endpoint_url,
        "selected_model": cfg.selected_model,
        "timeout_seconds": cfg.timeout_seconds,
        "is_connected": cfg.is_connected,
    }


@router.post("/api/ai/ollama/config")
def save_ollama_config(payload: OllamaConfigIn, db: Session = Depends(get_db), admin: User = Depends(require_admin)):
    cfg = db.query(OllamaConfig).first()
    if cfg:
        cfg.endpoint_url = payload.endpoint_url.rstrip("/")
        cfg.selected_model = payload.selected_model
        cfg.timeout_seconds = payload.timeout_seconds
    else:
        cfg = OllamaConfig(**payload.model_dump())
        db.add(cfg)
    _audit(db, admin.id, "OLLAMA_CONFIG_SAVED", cfg.endpoint_url, f"model={cfg.selected_model}")
    db.commit()
    return {"status": "saved", "endpoint_url": cfg.endpoint_url}


@router.get("/api/ai/ollama/models")
async def list_ollama_models(db: Session = Depends(get_db), _: User = Depends(require_viewer)):
    cfg = db.query(OllamaConfig).first()
    url = cfg.endpoint_url if cfg else "http://localhost:11434"
    timeout = cfg.timeout_seconds if cfg else 15
    models = await ollama_get_models(url, timeout)
    if cfg:
        cfg.is_connected = True
        cfg.last_checked_at = datetime.now(timezone.utc)
        db.commit()
    return {"models": models}


@router.post("/api/ai/playbooks/generate")
async def generate_ai_playbook(
    payload: AiPromptIn,
    db: Session = Depends(get_db),
    user: User = Depends(require_operator),
):
    cfg = db.query(OllamaConfig).first()
    url = cfg.endpoint_url if cfg else "http://localhost:11434"
    model = (cfg.selected_model if cfg else None) or "llama3"
    structured_prompt = (
        "Generate a valid, read-only Ansible playbook YAML (no markdown explanation, only YAML) for: "
        + payload.prompt
    )
    raw = await ollama_generate(url, model, structured_prompt, cfg.timeout_seconds if cfg else 60)
    validated = validate_generated_playbook_yaml(raw)
    _audit(db, user.id, "AI_PLAYBOOK_GENERATED", model, f"plays={validated['plays']}")
    db.commit()
    return {"yaml": validated["yaml"], "plays": validated["plays"], "requires_review": True}


@router.post("/api/ai/troubleshoot")
async def troubleshoot_with_ai(
    payload: AiTroubleshootIn,
    db: Session = Depends(get_db),
    user: User = Depends(require_operator),
):
    cfg = db.query(OllamaConfig).first()
    url = cfg.endpoint_url if cfg else "http://localhost:11434"
    model = (cfg.selected_model if cfg else None) or "llama3"
    safe_err = redact_secrets(payload.error_text)
    analysis = await ollama_generate(
        url,
        model,
        f"Summarize this Ansible error, likely causes, and safe troubleshooting steps:\n{safe_err}",
        cfg.timeout_seconds if cfg else 60,
    )
    _audit(db, user.id, "AI_TROUBLESHOOT_RUN", f"job:{payload.job_id or 'manual'}", "Analyzed error locally")
    db.commit()
    return {"analysis": analysis}
