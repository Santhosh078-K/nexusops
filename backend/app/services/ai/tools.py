import asyncio
import json
import time
from datetime import datetime, timezone
from typing import Any, Callable, Dict, List, Optional, Tuple

from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.models.models import (
    AIPermission,
    AuditLog,
    ConnectionProfile,
    ConnectivityCheck,
    InventoryHost,
    Job,
    Playbook,
    RdpConnectionProfile,
    SoftwareDeployment,
    SshHostFingerprint,
    User,
    VncConnectionProfile,
    ZabbixHostMapping,
    ZabbixProblem,
)
from app.services.connectivity import test_host_connectivity
from app.services.guacamole_service import is_guacamole_configured
from app.services.ollama_service import validate_generated_playbook_yaml
from app.services.playbook_service import resolve_playbook_path
from app.services.software_service import redact_secrets
from app.workers.playbook_worker import enqueue_playbook_job


class ToolSpec(BaseModel):
    name: str
    description: str
    risk_level: str
    requires_approval: bool = False
    timeout_seconds: int = 15
    input_schema: Dict[str, Any] = Field(default_factory=dict)


TOOL_REGISTRY: Dict[str, ToolSpec] = {
    "read_inventory_hosts": ToolSpec(
        name="read_inventory_hosts",
        description="List active inventory hosts with OS, connection type, and reachability status.",
        risk_level="read_only",
        timeout_seconds=10,
        input_schema={"search": "optional string", "limit": "optional int (max 50)"},
    ),
    "get_host_detail": ToolSpec(
        name="get_host_detail",
        description="Inspect a specific host's OS facts, status, and recent connectivity checks.",
        risk_level="read_only",
        timeout_seconds=10,
        input_schema={"host_id": "required int"},
    ),
    "check_host_connectivity": ToolSpec(
        name="check_host_connectivity",
        description="Run a live connectivity test against an active inventory host.",
        risk_level="read_only",
        timeout_seconds=25,
        input_schema={"host_id": "required int"},
    ),
    "read_zabbix_alerts": ToolSpec(
        name="read_zabbix_alerts",
        description="Retrieve synced Zabbix hosts and active monitoring problems.",
        risk_level="read_only",
        timeout_seconds=10,
        input_schema={"limit": "optional int (max 25)"},
    ),
    "read_job_status": ToolSpec(
        name="read_job_status",
        description="Read recent Ansible job statuses and redacted host results.",
        risk_level="read_only",
        timeout_seconds=10,
        input_schema={"job_id": "optional int", "limit": "optional int (max 15)"},
    ),
    "read_deployment_history": ToolSpec(
        name="read_deployment_history",
        description="Inspect recent software deployment packages, statuses, and verification states.",
        risk_level="read_only",
        timeout_seconds=10,
        input_schema={"limit": "optional int (max 15)"},
    ),
    "list_playbooks": ToolSpec(
        name="list_playbooks",
        description="List discovered Ansible playbooks with validation and approval status.",
        risk_level="read_only",
        timeout_seconds=10,
        input_schema={"search": "optional string"},
    ),
    "read_playbook_content": ToolSpec(
        name="read_playbook_content",
        description="Read a playbook's YAML content (secrets redacted).",
        risk_level="read_only",
        timeout_seconds=10,
        input_schema={"playbook_id": "required int"},
    ),
    "validate_playbook_yaml": ToolSpec(
        name="validate_playbook_yaml",
        description="Validate Ansible playbook YAML structure without executing anything.",
        risk_level="low_risk",
        timeout_seconds=10,
        input_schema={"yaml_content": "required string"},
    ),
    "generate_draft_report": ToolSpec(
        name="generate_draft_report",
        description="Generate a redacted operational summary report across inventory, jobs, and alerts.",
        risk_level="low_risk",
        timeout_seconds=15,
        input_schema={"scope": "optional string (all|jobs|inventory|alerts)"},
    ),
    "diagnose_remote_access": ToolSpec(
        name="diagnose_remote_access",
        description="Inspect SSH/RDP/VNC profile health, host active flags, pinned keys, and Guacamole config (never exposes secrets).",
        risk_level="read_only",
        timeout_seconds=10,
        input_schema={"host_id": "optional int"},
    ),
    "run_approved_playbook": ToolSpec(
        name="run_approved_playbook",
        description="Start an approved Ansible playbook job on specified active hosts. ALWAYS requires human approval.",
        risk_level="requires_approval",
        requires_approval=True,
        timeout_seconds=30,
        input_schema={
            "playbook_id": "required int",
            "host_ids": "required list[int]",
            "check_mode": "optional bool (default true)",
        },
    ),
}


def check_tool_permission(db: Session, user: User, tool_name: str) -> Tuple[bool, bool, str]:
    """Return (allowed, requires_approval, risk_level) for user & tool."""
    spec = TOOL_REGISTRY.get(tool_name)
    if not spec:
        return False, False, "unknown"

    perm = (
        db.query(AIPermission)
        .filter(AIPermission.role == user.role, AIPermission.tool_name == tool_name)
        .first()
    )
    if perm:
        return bool(perm.allowed), bool(perm.requires_approval or spec.requires_approval), perm.risk_level
    return (user.role == "administrator"), spec.requires_approval, spec.risk_level


def _tool_read_inventory_hosts(db: Session, user: User, args: Dict[str, Any]) -> Dict[str, Any]:
    limit = max(1, min(50, int(args.get("limit") or 20)))
    q = db.query(InventoryHost).filter(InventoryHost.is_active.is_(True))
    search = str(args.get("search") or "").strip()
    if search:
        like = f"%{search}%"
        q = q.filter((InventoryHost.hostname.ilike(like)) | (InventoryHost.ip_address.ilike(like)))
    rows = q.order_by(InventoryHost.hostname.asc()).limit(limit).all()
    return {
        "count": len(rows),
        "hosts": [
            {
                "id": h.id,
                "hostname": h.hostname,
                "ip_address": h.ip_address,
                "operating_system": h.operating_system,
                "connection_type": h.connection_type,
                "status": h.status,
            }
            for h in rows
        ],
    }


def _tool_get_host_detail(db: Session, user: User, args: Dict[str, Any]) -> Dict[str, Any]:
    host_id = int(args["host_id"])
    h = db.query(InventoryHost).filter(InventoryHost.id == host_id).first()
    if not h:
        raise ValueError(f"Host {host_id} not found")
    checks = (
        db.query(ConnectivityCheck)
        .filter(ConnectivityCheck.host_id == h.id)
        .order_by(ConnectivityCheck.id.desc())
        .limit(5)
        .all()
    )
    return {
        "id": h.id,
        "hostname": h.hostname,
        "ip_address": h.ip_address,
        "operating_system": h.operating_system,
        "connection_type": h.connection_type,
        "status": h.status,
        "is_active": h.is_active,
        "recent_checks": [
            {
                "status": c.status,
                "error_type": c.error_type,
                "message": redact_secrets(c.message or ""),
                "latency_ms": c.latency_ms,
                "checked_at": c.checked_at.isoformat() if c.checked_at else None,
            }
            for c in checks
        ],
    }


def _tool_check_host_connectivity(db: Session, user: User, args: Dict[str, Any]) -> Dict[str, Any]:
    host_id = int(args["host_id"])
    h = db.query(InventoryHost).filter(InventoryHost.id == host_id, InventoryHost.is_active.is_(True)).first()
    if not h:
        raise ValueError(f"Active host {host_id} not found")
    res = test_host_connectivity(h)
    return {
        "host_id": h.id,
        "hostname": h.hostname,
        "status": res.get("status"),
        "error_type": res.get("error_type"),
        "message": redact_secrets(str(res.get("message") or "")),
        "latency_ms": res.get("latency_ms"),
    }


def _tool_read_zabbix_alerts(db: Session, user: User, args: Dict[str, Any]) -> Dict[str, Any]:
    limit = max(1, min(25, int(args.get("limit") or 15)))
    host_count = db.query(ZabbixHostMapping).count()
    problems = db.query(ZabbixProblem).order_by(ZabbixProblem.id.desc()).limit(limit).all()
    return {
        "synced_zabbix_hosts": host_count,
        "problem_count": len(problems),
        "problems": [
            {
                "event_id": p.event_id,
                "hostname": p.hostname,
                "problem_name": redact_secrets(p.problem_name),
                "severity": p.severity,
                "acknowledged": p.acknowledged,
                "status": p.status,
            }
            for p in problems
        ],
    }


def _tool_read_job_status(db: Session, user: User, args: Dict[str, Any]) -> Dict[str, Any]:
    if args.get("job_id") is not None:
        job = db.query(Job).filter(Job.id == int(args["job_id"])).first()
        if not job:
            raise ValueError("Job not found")
        if user.role == "operator" and job.started_by != user.id:
            raise PermissionError("Not authorized to inspect another operator's job")
        return {
            "id": job.id,
            "job_name": job.job_name,
            "status": job.status,
            "target_hosts": job.target_hosts,
            "execution_duration": job.execution_duration,
            "results": [
                {
                    "hostname": r.hostname,
                    "status": r.status,
                    "error_message": redact_secrets(r.error_message or "")[:500],
                }
                for r in job.results
            ],
        }
    limit = max(1, min(15, int(args.get("limit") or 10)))
    q = db.query(Job)
    if user.role == "operator":
        q = q.filter(Job.started_by == user.id)
    rows = q.order_by(Job.id.desc()).limit(limit).all()
    return {
        "count": len(rows),
        "jobs": [
            {
                "id": j.id,
                "job_name": j.job_name,
                "status": j.status,
                "target_hosts": j.target_hosts,
                "execution_duration": j.execution_duration,
            }
            for j in rows
        ],
    }


def _tool_read_deployment_history(db: Session, user: User, args: Dict[str, Any]) -> Dict[str, Any]:
    limit = max(1, min(15, int(args.get("limit") or 10)))
    q = db.query(SoftwareDeployment)
    if user.role == "operator":
        q = q.filter(SoftwareDeployment.started_by == user.id)
    rows = q.order_by(SoftwareDeployment.id.desc()).limit(limit).all()
    return {
        "count": len(rows),
        "deployments": [
            {
                "id": d.id,
                "package": f"{d.package_name} {d.package_version}",
                "target_os": d.target_os,
                "status": d.status,
                "results": [
                    {
                        "hostname": r.hostname,
                        "status": r.status,
                        "verification_status": r.verification_status,
                        "error_message": redact_secrets(r.error_message or "")[:200],
                    }
                    for r in d.results
                ],
            }
            for d in rows
        ],
    }


def _tool_list_playbooks(db: Session, user: User, args: Dict[str, Any]) -> Dict[str, Any]:
    q = db.query(Playbook)
    search = str(args.get("search") or "").strip()
    if search:
        q = q.filter(Playbook.name.ilike(f"%{search}%"))
    rows = q.order_by(Playbook.name.asc()).limit(50).all()
    return {
        "count": len(rows),
        "playbooks": [
            {
                "id": p.id,
                "name": p.name,
                "file_path": p.file_path,
                "os_compatibility": p.os_compatibility,
                "approved": p.approved,
                "validation_status": p.validation_status,
            }
            for p in rows
        ],
    }


def _tool_read_playbook_content(db: Session, user: User, args: Dict[str, Any]) -> Dict[str, Any]:
    pb = db.query(Playbook).filter(Playbook.id == int(args["playbook_id"])).first()
    if not pb:
        raise ValueError("Playbook not found")
    path = resolve_playbook_path(pb.file_path, must_exist=True)
    content = path.read_text(encoding="utf-8")
    return {
        "id": pb.id,
        "name": pb.name,
        "approved": pb.approved,
        "content": redact_secrets(content)[:6000],
    }


def _tool_validate_playbook_yaml(db: Session, user: User, args: Dict[str, Any]) -> Dict[str, Any]:
    yaml_text = str(args.get("yaml_content") or "")
    validated = validate_generated_playbook_yaml(yaml_text)
    return {"valid": True, "plays": validated["plays"], "yaml": redact_secrets(validated["yaml"])[:6000]}


def _tool_generate_draft_report(db: Session, user: User, args: Dict[str, Any]) -> Dict[str, Any]:
    hosts_active = db.query(InventoryHost).filter(InventoryHost.is_active.is_(True)).count()
    hosts_online = db.query(InventoryHost).filter(InventoryHost.is_active.is_(True), InventoryHost.status == "online").count()
    hosts_offline = db.query(InventoryHost).filter(InventoryHost.is_active.is_(True), InventoryHost.status == "offline").count()
    jobs_total = db.query(Job).count()
    jobs_failed = db.query(Job).filter(Job.status == "failed").count()
    problems = db.query(ZabbixProblem).count()
    return {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "inventory": {"active": hosts_active, "online": hosts_online, "offline": hosts_offline},
        "jobs": {"total": jobs_total, "failed": jobs_failed},
        "zabbix_problems": problems,
    }


def _tool_diagnose_remote_access(db: Session, user: User, args: Dict[str, Any]) -> Dict[str, Any]:
    host_id = args.get("host_id")
    ssh_q = db.query(ConnectionProfile)
    vnc_q = db.query(VncConnectionProfile)
    rdp_q = db.query(RdpConnectionProfile)
    if host_id is not None:
        hid = int(host_id)
        ssh_q = ssh_q.filter(ConnectionProfile.host_id == hid)
        vnc_q = vnc_q.filter(VncConnectionProfile.host_id == hid)
        rdp_q = rdp_q.filter(RdpConnectionProfile.host_id == hid)

    ssh_profs = ssh_q.all()
    vnc_profs = vnc_q.all()
    rdp_profs = rdp_q.all()
    all_host_ids = {p.host_id for p in ssh_profs} | {p.host_id for p in rdp_profs} | {p.host_id for p in vnc_profs if p.host_id}
    host_map = {h.id: h for h in db.query(InventoryHost).filter(InventoryHost.id.in_(all_host_ids)).all()} if all_host_ids else {}
    fp_ids = {f.host_id for f in db.query(SshHostFingerprint).filter(SshHostFingerprint.host_id.in_(all_host_ids)).all()} if all_host_ids else set()
    ssh_map = {p.id: p for p in db.query(ConnectionProfile).all()}

    issues: List[str] = []
    for vp in vnc_profs:
        if vp.ssh_profile_id and vp.ssh_profile_id in ssh_map:
            sp = ssh_map[vp.ssh_profile_id]
            sh = host_map.get(sp.host_id)
            if sh and not sh.is_active:
                issues.append(
                    f"VNC profile '{vp.name}' tunnels via SSH profile '{sp.name}' whose host '{sh.hostname}' is INACTIVE."
                )
            elif sp.host_id not in fp_ids:
                issues.append(
                    f"VNC profile '{vp.name}' tunnels via SSH profile '{sp.name}' with unpinned SSH fingerprint."
                )
    for sp in ssh_profs:
        h = host_map.get(sp.host_id)
        if h and not h.is_active:
            issues.append(f"SSH profile '{sp.name}' points to inactive host '{h.hostname}'.")
        elif sp.host_id not in fp_ids:
            issues.append(f"SSH profile '{sp.name}' has no pinned host-key fingerprint.")
    for rp in rdp_profs:
        h = host_map.get(rp.host_id)
        if h and not h.is_active:
            issues.append(f"RDP profile '{rp.name}' points to inactive host '{h.hostname}'.")

    return {
        "guacamole_configured": is_guacamole_configured(),
        "counts": {"ssh_profiles": len(ssh_profs), "vnc_profiles": len(vnc_profs), "rdp_profiles": len(rdp_profs)},
        "issues": issues,
    }


def _tool_run_approved_playbook(db: Session, user: User, args: Dict[str, Any]) -> Dict[str, Any]:
    pb_id = int(args["playbook_id"])
    host_ids = [int(x) for x in (args.get("host_ids") or [])]
    check_mode = bool(args.get("check_mode", True))
    pb = db.query(Playbook).filter(Playbook.id == pb_id).first()
    if not pb or not pb.approved:
        raise ValueError("Playbook does not exist or is not approved")
    hosts = db.query(InventoryHost).filter(InventoryHost.id.in_(host_ids), InventoryHost.is_active.is_(True)).all()
    if not hosts:
        raise ValueError("No active inventory hosts found for execution")
    job = enqueue_playbook_job(db, pb, hosts, user, check_mode=check_mode, forks=5, extra_vars={})
    return {
        "job_id": job.id,
        "status": job.status,
        "playbook": pb.name,
        "targets": [h.hostname for h in hosts],
        "check_mode": check_mode,
    }


_TOOL_HANDLERS: Dict[str, Callable[[Session, User, Dict[str, Any]], Dict[str, Any]]] = {
    "read_inventory_hosts": _tool_read_inventory_hosts,
    "get_host_detail": _tool_get_host_detail,
    "check_host_connectivity": _tool_check_host_connectivity,
    "read_zabbix_alerts": _tool_read_zabbix_alerts,
    "read_job_status": _tool_read_job_status,
    "read_deployment_history": _tool_read_deployment_history,
    "list_playbooks": _tool_list_playbooks,
    "read_playbook_content": _tool_read_playbook_content,
    "validate_playbook_yaml": _tool_validate_playbook_yaml,
    "generate_draft_report": _tool_generate_draft_report,
    "diagnose_remote_access": _tool_diagnose_remote_access,
    "run_approved_playbook": _tool_run_approved_playbook,
}


async def execute_tool_with_timeout(
    db: Session,
    user: User,
    tool_name: str,
    arguments: Dict[str, Any],
) -> Tuple[str, Optional[Dict[str, Any]], Optional[str], int]:
    """Execute an allowlisted tool with timeout and audit logging.

    Returns (status, result_dict, error_message, duration_ms).
    """
    spec = TOOL_REGISTRY.get(tool_name)
    handler = _TOOL_HANDLERS.get(tool_name)
    if not spec or not handler:
        return "failed", None, f"Tool '{tool_name}' is not allowlisted.", 0

    start = time.monotonic()
    try:
        result = await asyncio.wait_for(
            asyncio.to_thread(handler, db, user, arguments),
            timeout=float(spec.timeout_seconds),
        )
        duration_ms = int((time.monotonic() - start) * 1000)
        db.add(
            AuditLog(
                user_id=user.id,
                action="AI_TOOL_EXECUTED",
                target=tool_name,
                details=redact_secrets(f"status=completed duration_ms={duration_ms} args={json.dumps(arguments)[:300]}"),
            )
        )
        db.commit()
        return "completed", result, None, duration_ms
    except asyncio.TimeoutError:
        duration_ms = int((time.monotonic() - start) * 1000)
        db.add(AuditLog(user_id=user.id, action="AI_TOOL_TIMEOUT", target=tool_name, details=f"timeout={spec.timeout_seconds}s"))
        db.commit()
        return "timeout", None, f"Tool '{tool_name}' timed out after {spec.timeout_seconds}s.", duration_ms
    except PermissionError as exc:
        duration_ms = int((time.monotonic() - start) * 1000)
        return "failed", None, str(exc), duration_ms
    except Exception as exc:
        duration_ms = int((time.monotonic() - start) * 1000)
        safe_err = redact_secrets(str(exc))[:500]
        db.add(AuditLog(user_id=user.id, action="AI_TOOL_FAILED", target=tool_name, details=safe_err))
        db.commit()
        return "failed", None, safe_err, duration_ms
