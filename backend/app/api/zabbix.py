from datetime import datetime, timezone
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.deps import require_admin, require_operator, require_viewer
from app.models.models import (
    AuditLog,
    InventoryHost,
    Job,
    Playbook,
    User,
    ZabbixConfig,
    ZabbixHostMapping,
    ZabbixProblem,
)
from app.services.enterprise_service import decrypt_secret, encrypt_secret
from app.services.zabbix_service import recommend_playbooks_for_problem, zabbix_rpc_call
from app.workers.playbook_worker import dispatch_existing_playbook_job, resolve_target_hosts

router = APIRouter(prefix="/api/zabbix", tags=["Zabbix Monitoring"])


def _audit(db: Session, user_id: int, action: str, target: str, details: str) -> None:
    db.add(AuditLog(user_id=user_id, action=action, target=target, details=details))


class ZabbixConfigIn(BaseModel):
    server_url: str = Field(..., min_length=8, max_length=512)
    api_token: str = Field(..., min_length=1)
    verify_tls: bool = True
    timeout_seconds: int = Field(default=15, ge=3, le=120)


class HostMapIn(BaseModel):
    inventory_host_id: int


class AcknowledgeIn(BaseModel):
    message: str = Field(default="Acknowledged via NexusOps", min_length=1, max_length=255)


class RemediateIn(BaseModel):
    playbook_id: int
    confirmed: bool = False


@router.get("/config")
def get_zabbix_config(db: Session = Depends(get_db), _: User = Depends(require_viewer)):
    cfg = db.query(ZabbixConfig).first()
    if not cfg:
        return {"configured": False, "is_connected": False}
    return {
        "configured": True,
        "server_url": cfg.server_url,
        "api_version": cfg.api_version,
        "is_connected": cfg.is_connected,
        "verify_tls": cfg.verify_tls,
        "timeout_seconds": cfg.timeout_seconds,
        "last_checked_at": cfg.last_checked_at.isoformat() if cfg.last_checked_at else None,
    }


@router.post("/config")
def save_zabbix_config(
    payload: ZabbixConfigIn,
    db: Session = Depends(get_db),
    admin: User = Depends(require_admin),
):
    cfg = db.query(ZabbixConfig).first()
    enc = encrypt_secret(payload.api_token)
    if cfg:
        cfg.server_url = payload.server_url.rstrip("/")
        cfg.encrypted_token = enc
        cfg.verify_tls = payload.verify_tls
        cfg.timeout_seconds = payload.timeout_seconds
    else:
        cfg = ZabbixConfig(
            server_url=payload.server_url.rstrip("/"),
            encrypted_token=enc,
            verify_tls=payload.verify_tls,
            timeout_seconds=payload.timeout_seconds,
        )
        db.add(cfg)
    _audit(db, admin.id, "ZABBIX_CONFIG_SAVED", cfg.server_url, "Updated Zabbix connection settings")
    db.commit()
    return {"status": "saved", "server_url": cfg.server_url}


@router.delete("/config", status_code=status.HTTP_204_NO_CONTENT)
def disconnect_zabbix(db: Session = Depends(get_db), admin: User = Depends(require_admin)):
    db.query(ZabbixConfig).delete()
    _audit(db, admin.id, "ZABBIX_DISCONNECTED", "zabbix", "Removed Zabbix configuration")
    db.commit()


@router.post("/test")
async def test_zabbix_connection(
    db: Session = Depends(get_db),
    admin: User = Depends(require_admin),
):
    cfg = db.query(ZabbixConfig).first()
    if not cfg:
        raise HTTPException(status_code=400, detail="Zabbix is not configured")
    token = decrypt_secret(cfg.encrypted_token)
    version = await zabbix_rpc_call(
        cfg.server_url, None, "apiinfo.version", {}, cfg.verify_tls, cfg.timeout_seconds
    )
    hosts = await zabbix_rpc_call(
        cfg.server_url, token, "host.get", {"countOutput": True}, cfg.verify_tls, cfg.timeout_seconds
    )
    cfg.api_version = str(version)
    cfg.is_connected = True
    cfg.last_checked_at = datetime.now(timezone.utc)
    _audit(db, admin.id, "ZABBIX_CONNECTION_TESTED", cfg.server_url, f"version={version}")
    db.commit()
    return {"connected": True, "api_version": cfg.api_version, "monitored_hosts": int(hosts or 0)}


@router.post("/hosts/sync")
async def sync_hosts(db: Session = Depends(get_db), user: User = Depends(require_operator)):
    cfg = db.query(ZabbixConfig).first()
    if not cfg:
        raise HTTPException(status_code=400, detail="Zabbix is not configured")
    token = decrypt_secret(cfg.encrypted_token)
    z_hosts = await zabbix_rpc_call(
        cfg.server_url,
        token,
        "host.get",
        {"output": ["hostid", "host", "name", "status"]},
        cfg.verify_tls,
        cfg.timeout_seconds,
    )
    synced = 0
    for zh in z_hosts or []:
        z_id = str(zh["hostid"])
        avail = "available" if str(zh.get("status", "0")) == "0" else "unavailable"
        existing = db.query(ZabbixHostMapping).filter(ZabbixHostMapping.zabbix_host_id == z_id).first()
        if existing:
            existing.zabbix_host_name = zh.get("name", zh["host"])
            existing.technical_name = zh["host"]
            existing.availability = avail
            existing.last_synced_at = datetime.now(timezone.utc)
        else:
            inv_match = db.query(InventoryHost).filter(InventoryHost.hostname == zh["host"]).first()
            already_mapped = (
                db.query(ZabbixHostMapping)
                .filter(ZabbixHostMapping.inventory_host_id == inv_match.id)
                .first()
                if inv_match
                else None
            )
            db.add(
                ZabbixHostMapping(
                    zabbix_host_id=z_id,
                    zabbix_host_name=zh.get("name", zh["host"]),
                    technical_name=zh["host"],
                    availability=avail,
                    inventory_host_id=inv_match.id if (inv_match and not already_mapped) else None,
                )
            )
        synced += 1
    _audit(db, user.id, "ZABBIX_HOSTS_SYNCED", "zabbix", f"synced={synced}")
    db.commit()
    return {"synced": synced}


@router.get("/hosts")
def list_zabbix_hosts(db: Session = Depends(get_db), _: User = Depends(require_viewer)):
    rows = db.query(ZabbixHostMapping).order_by(ZabbixHostMapping.id.desc()).all()
    return [
        {
            "id": r.id,
            "zabbix_host_id": r.zabbix_host_id,
            "zabbix_host_name": r.zabbix_host_name,
            "technical_name": r.technical_name,
            "availability": r.availability,
            "inventory_host_id": r.inventory_host_id,
            "last_synced_at": r.last_synced_at.isoformat(),
        }
        for r in rows
    ]


@router.post("/hosts/{mapping_id}/map")
def map_zabbix_host(
    mapping_id: int,
    payload: HostMapIn,
    db: Session = Depends(get_db),
    admin: User = Depends(require_admin),
):
    mapping = db.query(ZabbixHostMapping).filter(ZabbixHostMapping.id == mapping_id).first()
    if not mapping:
        raise HTTPException(status_code=404, detail="Zabbix host mapping not found")
    inv = db.query(InventoryHost).filter(InventoryHost.id == payload.inventory_host_id).first()
    if not inv:
        raise HTTPException(status_code=404, detail="Inventory host not found")
    dup = (
        db.query(ZabbixHostMapping)
        .filter(
            ZabbixHostMapping.inventory_host_id == payload.inventory_host_id,
            ZabbixHostMapping.id != mapping_id,
        )
        .first()
    )
    if dup:
        raise HTTPException(status_code=409, detail="Inventory host is already mapped to another Zabbix host")
    mapping.inventory_host_id = inv.id
    _audit(db, admin.id, "ZABBIX_HOST_MAPPED", mapping.technical_name, f"inventory_host_id={inv.id}")
    db.commit()
    return {"id": mapping.id, "inventory_host_id": mapping.inventory_host_id}


@router.get("/dashboard")
def get_zabbix_dashboard(db: Session = Depends(get_db), _: User = Depends(require_viewer)):
    hosts = db.query(ZabbixHostMapping).all()
    problems = db.query(ZabbixProblem).filter(ZabbixProblem.status == "problem").all()
    return {
        "total_monitored_hosts": len(hosts),
        "available_hosts": sum(1 for h in hosts if h.availability == "available"),
        "unavailable_hosts": sum(1 for h in hosts if h.availability == "unavailable"),
        "active_problems": len(problems),
        "problems_by_severity": {
            "disaster": sum(1 for p in problems if p.severity == "disaster"),
            "high": sum(1 for p in problems if p.severity == "high"),
            "average": sum(1 for p in problems if p.severity == "average"),
            "warning": sum(1 for p in problems if p.severity == "warning"),
        },
    }


@router.post("/problems/sync")
async def sync_problems(db: Session = Depends(get_db), user: User = Depends(require_operator)):
    cfg = db.query(ZabbixConfig).first()
    if not cfg:
        raise HTTPException(status_code=400, detail="Zabbix is not configured")
    token = decrypt_secret(cfg.encrypted_token)
    z_probs = await zabbix_rpc_call(
        cfg.server_url,
        token,
        "problem.get",
        {"output": ["eventid", "name", "severity", "acknowledged"], "recent": True},
        cfg.verify_tls,
        cfg.timeout_seconds,
    )
    sev_map = {"5": "disaster", "4": "high", "3": "average", "2": "warning", "1": "info", "0": "info"}
    synced = 0
    for zp in z_probs or []:
        ev_id = str(zp["eventid"])
        existing = db.query(ZabbixProblem).filter(ZabbixProblem.event_id == ev_id).first()
        sev = sev_map.get(str(zp.get("severity", "2")), "warning")
        ack = str(zp.get("acknowledged", "0")) == "1"
        if existing:
            existing.problem_name = zp["name"]
            existing.severity = sev
            existing.acknowledged = ack
        else:
            db.add(
                ZabbixProblem(
                    event_id=ev_id,
                    zabbix_host_id=str(zp.get("hostid", "")) or None,
                    hostname=zp.get("hostname", "unknown"),
                    problem_name=zp["name"],
                    severity=sev,
                    status="problem",
                    acknowledged=ack,
                )
            )
        synced += 1
    _audit(db, user.id, "ZABBIX_PROBLEMS_SYNCED", "zabbix", f"synced={synced}")
    db.commit()
    return {"synced": synced}


@router.get("/problems")
def list_problems(db: Session = Depends(get_db), _: User = Depends(require_viewer)):
    probs = db.query(ZabbixProblem).order_by(ZabbixProblem.id.desc()).limit(100).all()
    return [
        {
            "id": p.id,
            "event_id": p.event_id,
            "hostname": p.hostname,
            "problem_name": p.problem_name,
            "severity": p.severity,
            "status": p.status,
            "acknowledged": p.acknowledged,
            "occurred_at": p.occurred_at.isoformat(),
            "remediation_job_id": p.remediation_job_id,
        }
        for p in probs
    ]


@router.post("/problems/{problem_id}/acknowledge")
async def acknowledge_problem(
    problem_id: int,
    payload: AcknowledgeIn,
    db: Session = Depends(get_db),
    user: User = Depends(require_operator),
):
    prob = db.query(ZabbixProblem).filter(ZabbixProblem.id == problem_id).first()
    if not prob:
        raise HTTPException(status_code=404, detail="Problem not found")
    cfg = db.query(ZabbixConfig).first()
    if not cfg:
        raise HTTPException(status_code=400, detail="Zabbix is not configured")
    token = decrypt_secret(cfg.encrypted_token)
    await zabbix_rpc_call(
        cfg.server_url,
        token,
        "event.acknowledge",
        {"eventids": prob.event_id, "action": 6, "message": payload.message},
        cfg.verify_tls,
        cfg.timeout_seconds,
    )
    prob.acknowledged = True
    _audit(db, user.id, "ZABBIX_PROBLEM_ACKNOWLEDGED", prob.event_id, payload.message)
    db.commit()
    return {"id": prob.id, "acknowledged": True, "status": prob.status}


@router.get("/problems/{problem_id}/recommendations")
def get_problem_recommendations(
    problem_id: int,
    db: Session = Depends(get_db),
    _: User = Depends(require_viewer),
):
    prob = db.query(ZabbixProblem).filter(ZabbixProblem.id == problem_id).first()
    if not prob:
        raise HTTPException(status_code=404, detail="Problem not found")
    return {"problem_id": prob.id, "recommendations": recommend_playbooks_for_problem(prob.problem_name, db)}


@router.post("/problems/{problem_id}/remediate", status_code=status.HTTP_201_CREATED)
def remediate_problem(
    problem_id: int,
    payload: RemediateIn,
    db: Session = Depends(get_db),
    user: User = Depends(require_operator),
):
    if not payload.confirmed:
        raise HTTPException(status_code=400, detail="Explicit approval/confirmation is required before executing remediation")
    prob = db.query(ZabbixProblem).filter(ZabbixProblem.id == problem_id).first()
    if not prob:
        raise HTTPException(status_code=404, detail="Problem not found")
    if prob.remediation_job_id is not None:
        raise HTTPException(status_code=409, detail="Remediation job already executed for this problem")

    pb = db.query(Playbook).filter(Playbook.id == payload.playbook_id, Playbook.approved.is_(True)).first()
    if not pb:
        raise HTTPException(status_code=404, detail="Approved playbook not found")

    hosts = resolve_target_hosts(db, target_hosts_str=prob.hostname)
    if not hosts:
        raise HTTPException(
            status_code=400,
            detail=f"Target host '{prob.hostname}' is not an active inventory host.",
        )

    job = Job(
        job_name=f"Zabbix Remediation: {prob.problem_name[:80]}",
        playbook_id=pb.id,
        status="queued",
        target_hosts=prob.hostname,
        check_mode=False,
        forks=5,
        started_by=user.id,
    )
    db.add(job)
    db.flush()
    prob.remediation_job_id = job.id
    _audit(db, user.id, "ZABBIX_REMEDIATION_EXECUTED", prob.event_id, f"playbook={pb.name}, job_id={job.id}")
    db.commit()
    db.refresh(job)
    dispatch_existing_playbook_job(
        db=db,
        job=job,
        playbook=pb,
        hosts=hosts,
        user=user,
        check_mode=False,
        forks=5,
        extra_vars={},
    )
    return {"problem_id": prob.id, "job_id": job.id, "status": job.status}
