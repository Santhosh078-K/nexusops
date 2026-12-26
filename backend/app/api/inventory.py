import json
import math
from datetime import datetime, timezone
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from sqlalchemy import asc, desc, func, or_
from sqlalchemy.orm import Session, joinedload

from app.core.database import get_db
from app.core.deps import require_admin, require_operator, require_viewer
from app.models.models import (
    AuditLog,
    ConnectivityCheck,
    ConnectivityJob,
    InventoryChangeLog,
    InventoryGroup,
    InventoryHost,
    Job,
    JobResult,
    User,
)
from app.schemas.inventory import (
    AutomationHistoryItem,
    BulkDeleteHostsRequest,
    ConnectivityCheckOut,
    ConnectivityJobOut,
    ConnectivityTestResponse,
    GroupCreateRequest,
    GroupOut,
    GroupUpdateRequest,
    HostCreateRequest,
    HostDetailResponse,
    HostListResponse,
    HostOut,
    HostUpdateRequest,
    InventoryImportCommitRequest,
    InventoryImportCommitResponse,
    InventoryImportPreviewRequest,
    InventoryImportPreviewResponse,
    InventorySummaryResponse,
    ParsedGroupPreview,
    ParsedHostPreview,
)
from app.services.connectivity import test_host_connectivity
from app.services.inventory_importer import load_ini_content, parse_ansible_ini, sanitize_vars
from app.workers.connectivity_worker import enqueue_connectivity_job

router = APIRouter(prefix="/api/inventory", tags=["inventory"])


def _host_to_out(host: InventoryHost) -> HostOut:
    vars_dict = {}
    if host.host_vars:
        try:
            vars_dict = json.loads(host.host_vars)
        except json.JSONDecodeError:
            vars_dict = {}

    return HostOut(
        id=host.id,
        hostname=host.hostname,
        ip_address=host.ip_address,
        operating_system=host.operating_system,
        os_version=host.os_version,
        connection_type=host.connection_type,
        status=host.status,
        inventory_group_id=host.inventory_group_id,
        group_name=host.group.name if host.group else None,
        ansible_port=host.ansible_port,
        ansible_user=host.ansible_user,
        host_vars=vars_dict,
        source_inventory=host.source_inventory,
        last_seen=host.last_seen,
        last_checked=host.last_checked,
        is_active=host.is_active,
        created_at=host.created_at,
    )


@router.get("/summary", response_model=InventorySummaryResponse)
def get_inventory_summary(
    db: Session = Depends(get_db),
    _: User = Depends(require_viewer),
):
    active_q = db.query(func.count(InventoryHost.id)).filter(InventoryHost.is_active.is_(True))
    total = active_q.scalar() or 0
    linux = (
        active_q.filter(
            or_(
                InventoryHost.connection_type == "ssh",
                func.lower(func.coalesce(InventoryHost.operating_system, "")).contains("linux"),
            )
        ).scalar()
        or 0
    )
    windows = (
        active_q.filter(
            or_(
                InventoryHost.connection_type == "winrm",
                func.lower(func.coalesce(InventoryHost.operating_system, "")).contains("win"),
            )
        ).scalar()
        or 0
    )
    online = active_q.filter(InventoryHost.status == "online").scalar() or 0
    offline = active_q.filter(InventoryHost.status == "offline").scalar() or 0
    unknown = active_q.filter(InventoryHost.status == "unknown").scalar() or 0

    return InventorySummaryResponse(
        total_hosts=total,
        linux_hosts=linux,
        windows_hosts=windows,
        online_hosts=online,
        offline_hosts=offline,
        unknown_hosts=unknown,
    )


@router.get("/groups", response_model=list[GroupOut])
def list_groups(
    db: Session = Depends(get_db),
    _: User = Depends(require_viewer),
):
    groups = db.query(InventoryGroup).order_by(InventoryGroup.name.asc()).all()
    counts = dict(
        db.query(InventoryHost.inventory_group_id, func.count(InventoryHost.id))
        .filter(InventoryHost.is_active.is_(True))
        .group_by(InventoryHost.inventory_group_id)
        .all()
    )
    return [
        GroupOut(
            id=g.id,
            name=g.name,
            description=g.description,
            operating_system=g.operating_system,
            host_count=counts.get(g.id, 0),
        )
        for g in groups
    ]


@router.get("/hosts", response_model=HostListResponse)
def list_hosts(
    search: Optional[str] = Query(default=None),
    group_id: Optional[int] = Query(default=None),
    os: Optional[str] = Query(default=None),
    status_filter: Optional[str] = Query(default=None, alias="status"),
    connection_type: Optional[str] = Query(default=None),
    include_inactive: bool = Query(default=False),
    sort_by: str = Query(default="hostname"),
    sort_dir: str = Query(default="asc"),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=15, ge=1, le=100),
    db: Session = Depends(get_db),
    _: User = Depends(require_viewer),
):
    query = db.query(InventoryHost).options(joinedload(InventoryHost.group))
    if not include_inactive:
        query = query.filter(InventoryHost.is_active.is_(True))

    if search and search.strip():
        term = f"%{search.strip()}%"
        query = query.filter(
            or_(
                InventoryHost.hostname.ilike(term),
                InventoryHost.ip_address.ilike(term),
                InventoryHost.operating_system.ilike(term),
                InventoryHost.os_version.ilike(term),
            )
        )
    if group_id is not None:
        query = query.filter(InventoryHost.inventory_group_id == group_id)
    if os and os.strip():
        query = query.filter(func.lower(func.coalesce(InventoryHost.operating_system, "")).contains(os.strip().lower()))
    if status_filter and status_filter.strip():
        query = query.filter(InventoryHost.status == status_filter.strip().lower())
    if connection_type and connection_type.strip():
        query = query.filter(InventoryHost.connection_type == connection_type.strip().lower())

    sort_map = {
        "hostname": InventoryHost.hostname,
        "ip_address": InventoryHost.ip_address,
        "operating_system": InventoryHost.operating_system,
        "connection_type": InventoryHost.connection_type,
        "status": InventoryHost.status,
        "last_checked": InventoryHost.last_checked,
        "created_at": InventoryHost.created_at,
    }
    sort_col = sort_map.get(sort_by, InventoryHost.hostname)
    order_fn = desc if sort_dir.lower() == "desc" else asc

    total = query.count()
    total_pages = max(1, math.ceil(total / page_size))
    items = (
        query.order_by(order_fn(sort_col))
        .offset((page - 1) * page_size)
        .limit(page_size)
        .all()
    )

    return HostListResponse(
        items=[_host_to_out(h) for h in items],
        total=total,
        page=page,
        page_size=page_size,
        total_pages=total_pages,
    )


@router.get("/hosts/{host_id}", response_model=HostDetailResponse)
def get_host_detail(
    host_id: int,
    db: Session = Depends(get_db),
    _: User = Depends(require_viewer),
):
    host = (
        db.query(InventoryHost)
        .options(joinedload(InventoryHost.group))
        .filter(InventoryHost.id == host_id, InventoryHost.is_active.is_(True))
        .first()
    )
    if not host:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Host not found")

    facts = None
    if host.facts_json:
        try:
            facts = json.loads(host.facts_json)
        except json.JSONDecodeError:
            facts = None

    checks = (
        db.query(ConnectivityCheck)
        .filter(ConnectivityCheck.host_id == host.id)
        .order_by(ConnectivityCheck.checked_at.desc())
        .limit(20)
        .all()
    )

    job_results = (
        db.query(JobResult)
        .options(joinedload(JobResult.job).joinedload(Job.playbook))
        .filter(JobResult.hostname == host.hostname)
        .order_by(JobResult.id.desc())
        .limit(20)
        .all()
    )

    automation_history = [
        AutomationHistoryItem(
            job_id=jr.job_id,
            playbook_name=jr.job.playbook.name if jr.job and jr.job.playbook else None,
            status=jr.job.status if jr.job else "unknown",
            changed=jr.status == "changed",
            failed=jr.status in {"failed", "unreachable"},
            started_at=jr.job.started_at if jr.job else None,
            finished_at=jr.job.completed_at if jr.job else None,
        )
        for jr in job_results
    ]

    base = _host_to_out(host)
    return HostDetailResponse(
        **base.model_dump(),
        facts=facts,
        connectivity_history=[
            ConnectivityCheckOut(
                id=c.id,
                host_id=c.host_id,
                connection_type=c.connection_type,
                status=c.status,
                error_type=c.error_type,
                message=c.message,
                latency_ms=c.latency_ms,
                checked_at=c.checked_at,
            )
            for c in checks
        ],
        automation_history=automation_history,
    )


@router.post("/hosts/{host_id}/test-connectivity", response_model=ConnectivityTestResponse)
def run_connectivity_test(
    host_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_operator),
):
    host = (
        db.query(InventoryHost)
        .options(joinedload(InventoryHost.group))
        .filter(InventoryHost.id == host_id, InventoryHost.is_active.is_(True))
        .first()
    )
    if not host:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Host not found")

    result = test_host_connectivity(host)

    host.status = result["status"]
    host.last_checked = result["checked_at"]
    if result["status"] == "online":
        host.last_seen = result["checked_at"]
    if result.get("os_name"):
        host.operating_system = result["os_name"]
    if result.get("os_version"):
        host.os_version = result["os_version"]
    if result.get("facts"):
        host.facts_json = json.dumps(result["facts"])

    check = ConnectivityCheck(
        host_id=host.id,
        checked_by_id=current_user.id,
        connection_type=host.connection_type,
        status=result["status"],
        error_type=result.get("error_type"),
        message=result.get("message"),
        latency_ms=result.get("latency_ms"),
        checked_at=result["checked_at"],
    )
    db.add(check)
    db.commit()
    db.refresh(host)
    db.refresh(check)

    return ConnectivityTestResponse(
        host=_host_to_out(host),
        check=ConnectivityCheckOut(
            id=check.id,
            host_id=check.host_id,
            connection_type=check.connection_type,
            status=check.status,
            error_type=check.error_type,
            message=check.message,
            latency_ms=check.latency_ms,
            checked_at=check.checked_at,
        ),
    )


@router.post("/hosts/{host_id}/test-connectivity-async", response_model=ConnectivityJobOut, status_code=status.HTTP_202_ACCEPTED)
def run_connectivity_test_async(
    host_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_operator),
):
    host = db.query(InventoryHost).filter(InventoryHost.id == host_id, InventoryHost.is_active == True).first()
    if not host:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Host not found")
    job = enqueue_connectivity_job(db, host.id, current_user.id)
    return ConnectivityJobOut(
        id=job.id,
        host_id=job.host_id,
        status=job.status,
        error_message=job.error_message,
        check_id=job.check_id,
        created_at=job.created_at,
        started_at=job.started_at,
        completed_at=job.completed_at,
    )


@router.get("/connectivity-jobs/{job_id}", response_model=ConnectivityJobOut)
def get_connectivity_job_status(
    job_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_viewer),
):
    job = db.query(ConnectivityJob).filter(ConnectivityJob.id == job_id).first()
    if not job:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Connectivity job not found")
    if current_user.role != "administrator" and job.requested_by_id != current_user.id:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Not authorized to view this job")
    return ConnectivityJobOut(
        id=job.id,
        host_id=job.host_id,
        status=job.status,
        error_message=job.error_message,
        check_id=job.check_id,
        created_at=job.created_at,
        started_at=job.started_at,
        completed_at=job.completed_at,
    )


@router.post("/connectivity-jobs/{job_id}/cancel", response_model=ConnectivityJobOut)
def cancel_connectivity_job(
    job_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_operator),
):
    job = db.query(ConnectivityJob).filter(ConnectivityJob.id == job_id).first()
    if not job:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Connectivity job not found")
    if current_user.role != "administrator" and job.requested_by_id != current_user.id:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Not authorized to cancel this job")
    if job.status in {"successful", "failed", "cancelled"}:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=f"Job is already {job.status}")
    job.status = "cancelled"
    job.completed_at = datetime.now(timezone.utc)
    job.locked_by = None
    job.locked_at = None
    db.commit()
    db.refresh(job)
    return ConnectivityJobOut(
        id=job.id,
        host_id=job.host_id,
        status=job.status,
        error_message=job.error_message,
        check_id=job.check_id,
        created_at=job.created_at,
        started_at=job.started_at,
        completed_at=job.completed_at,
    )


@router.post("/import/preview", response_model=InventoryImportPreviewResponse)
def preview_inventory_import(
    payload: InventoryImportPreviewRequest,
    db: Session = Depends(get_db),
    _: User = Depends(require_operator),
):
    try:
        source, content = load_ini_content(payload.file_path, payload.ini_content)
    except PermissionError as exc:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc))
    except (FileNotFoundError, ValueError) as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc))

    parsed = parse_ansible_ini(source, content)
    existing_hosts = {h.hostname: h for h in db.query(InventoryHost).all()}

    groups_preview = [
        ParsedGroupPreview(
            name=g.name,
            operating_system=g.operating_system,
            host_count=len(g.hosts),
            group_vars=g.group_vars,
        )
        for g in parsed.groups.values()
    ]

    hosts_preview = []
    for h in parsed.hosts.values():
        existing = existing_hosts.get(h.hostname)
        if not existing:
            action = "create"
        elif (
            existing.ip_address != h.ip_address
            or existing.connection_type != h.connection_type
            or existing.ansible_port != h.ansible_port
            or existing.ansible_user != h.ansible_user
        ):
            action = "update"
        else:
            action = "unchanged"

        hosts_preview.append(
            ParsedHostPreview(
                hostname=h.hostname,
                ip_address=h.ip_address,
                group_name=h.group_name,
                operating_system=h.operating_system,
                connection_type=h.connection_type,
                ansible_port=h.ansible_port,
                ansible_user=h.ansible_user,
                host_vars=h.host_vars,
                action=action,
            )
        )

    removal_candidates = [
        h.hostname
        for h in existing_hosts.values()
        if h.is_active and h.hostname not in parsed.hosts
    ]

    return InventoryImportPreviewResponse(
        source=parsed.source,
        groups=groups_preview,
        hosts=hosts_preview,
        removal_candidates=removal_candidates,
        warnings=parsed.warnings,
    )


@router.post("/import/commit", response_model=InventoryImportCommitResponse)
def commit_inventory_import(
    payload: InventoryImportCommitRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_operator),
):
    if payload.deactivate_missing and current_user.role != "administrator":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only administrators can deactivate missing hosts during import.",
        )

    try:
        source, content = load_ini_content(payload.file_path, payload.ini_content)
    except PermissionError as exc:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc))
    except (FileNotFoundError, ValueError) as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc))

    parsed = parse_ansible_ini(source, content)
    created_groups = 0
    created_hosts = 0
    updated_hosts = 0
    skipped_hosts = 0
    deactivated_hosts = 0

    group_map = {g.name: g for g in db.query(InventoryGroup).all()}
    for g_name, g_data in parsed.groups.items():
        if g_name not in group_map:
            new_group = InventoryGroup(
                name=g_name,
                operating_system=g_data.operating_system,
                description=f"Imported from {source}",
            )
            db.add(new_group)
            db.flush()
            group_map[g_name] = new_group
            created_groups += 1

    existing_hosts = {h.hostname: h for h in db.query(InventoryHost).all()}
    for h_data in parsed.hosts.values():
        grp = group_map.get(h_data.group_name)
        existing = existing_hosts.get(h_data.hostname)
        vars_json = json.dumps(h_data.host_vars) if h_data.host_vars else None

        if not existing:
            new_host = InventoryHost(
                hostname=h_data.hostname,
                ip_address=h_data.ip_address,
                operating_system=h_data.operating_system,
                connection_type=h_data.connection_type,
                status="unknown",
                inventory_group_id=grp.id if grp else None,
                ansible_port=h_data.ansible_port,
                ansible_user=h_data.ansible_user,
                host_vars=vars_json,
                source_inventory=source,
            )
            db.add(new_host)
            db.flush()
            db.add(
                InventoryChangeLog(
                    host_id=new_host.id,
                    hostname=new_host.hostname,
                    action="create",
                    changed_by_id=current_user.id,
                    details=f"Imported from {source}",
                )
            )
            created_hosts += 1
        elif payload.overwrite_existing:
            existing.ip_address = h_data.ip_address
            existing.operating_system = existing.operating_system or h_data.operating_system
            existing.connection_type = h_data.connection_type
            existing.inventory_group_id = grp.id if grp else existing.inventory_group_id
            existing.ansible_port = h_data.ansible_port
            existing.ansible_user = h_data.ansible_user
            existing.host_vars = vars_json
            existing.source_inventory = source
            existing.is_active = True
            existing.deactivated_at = None
            db.add(
                InventoryChangeLog(
                    host_id=existing.id,
                    hostname=existing.hostname,
                    action="update",
                    changed_by_id=current_user.id,
                    details=f"Updated from {source}",
                )
            )
            updated_hosts += 1
        else:
            skipped_hosts += 1

    if payload.deactivate_missing:
        now = datetime.now(timezone.utc)
        for h_name, existing in existing_hosts.items():
            if existing.is_active and h_name not in parsed.hosts:
                existing.is_active = False
                existing.deactivated_at = now
                db.add(
                    InventoryChangeLog(
                        host_id=existing.id,
                        hostname=existing.hostname,
                        action="deactivate",
                        changed_by_id=current_user.id,
                        details=f"Deactivated during sync from {source}",
                    )
                )
                deactivated_hosts += 1

    db.commit()
    return InventoryImportCommitResponse(
        created_groups=created_groups,
        created_hosts=created_hosts,
        updated_hosts=updated_hosts,
        skipped_hosts=skipped_hosts,
        deactivated_hosts=deactivated_hosts,
        warnings=parsed.warnings,
    )


@router.post("/hosts", response_model=HostOut, status_code=status.HTTP_201_CREATED)
def create_host(
    payload: HostCreateRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_operator),
):
    if db.query(InventoryHost).filter(InventoryHost.hostname == payload.hostname).first():
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Hostname already exists.")
    if db.query(InventoryHost).filter(InventoryHost.ip_address == payload.ip_address, InventoryHost.is_active == True).first():
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="IP address already assigned to an active host.")

    sanitized = sanitize_vars(payload.host_vars)
    host = InventoryHost(
        hostname=payload.hostname.strip(),
        ip_address=payload.ip_address.strip(),
        operating_system=payload.operating_system,
        os_version=payload.os_version,
        connection_type=payload.connection_type,
        status="unknown",
        inventory_group_id=payload.inventory_group_id,
        ansible_port=payload.ansible_port,
        ansible_user=payload.ansible_user,
        host_vars=json.dumps(sanitized) if sanitized else None,
        is_active=True,
    )
    db.add(host)
    db.flush()
    db.add(InventoryChangeLog(host_id=host.id, hostname=host.hostname, action="create", changed_by_id=current_user.id, details="Created via UI/API"))
    db.add(AuditLog(user_id=current_user.id, action="HOST_CREATE", target=host.hostname, details=f"Added host {host.ip_address}"))
    db.commit()
    db.refresh(host)
    return _host_to_out(host)


@router.put("/hosts/{host_id}", response_model=HostOut)
def update_host(
    host_id: int,
    payload: HostUpdateRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_operator),
):
    host = db.query(InventoryHost).filter(InventoryHost.id == host_id).first()
    if not host:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Host not found")

    if payload.hostname is not None and payload.hostname != host.hostname:
        if db.query(InventoryHost).filter(InventoryHost.hostname == payload.hostname, InventoryHost.id != host_id).first():
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Hostname already exists.")
        host.hostname = payload.hostname.strip()
    if payload.ip_address is not None:
        new_ip = payload.ip_address.strip()
        if db.query(InventoryHost).filter(InventoryHost.ip_address == new_ip, InventoryHost.id != host_id, InventoryHost.is_active == True).first():
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="IP address already assigned to another active host.")
        host.ip_address = new_ip
    if payload.operating_system is not None:
        host.operating_system = payload.operating_system
    if payload.os_version is not None:
        host.os_version = payload.os_version
    if payload.connection_type is not None:
        host.connection_type = payload.connection_type
    if payload.inventory_group_id is not None:
        host.inventory_group_id = payload.inventory_group_id
    if payload.ansible_port is not None:
        host.ansible_port = payload.ansible_port
    if payload.ansible_user is not None:
        host.ansible_user = payload.ansible_user
    if payload.host_vars is not None:
        sanitized = sanitize_vars(payload.host_vars)
        host.host_vars = json.dumps(sanitized) if sanitized else None
    if payload.is_active is not None:
        host.is_active = payload.is_active
        host.deactivated_at = None if payload.is_active else datetime.now(timezone.utc)

    db.add(InventoryChangeLog(host_id=host.id, hostname=host.hostname, action="update", changed_by_id=current_user.id, details="Updated via UI/API"))
    db.add(AuditLog(user_id=current_user.id, action="HOST_UPDATE", target=host.hostname, details="Updated host configuration"))
    db.commit()
    db.refresh(host)
    return _host_to_out(host)


@router.delete("/hosts/{host_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_host(
    host_id: int,
    confirm: bool = Query(default=False),
    db: Session = Depends(get_db),
    current_user: User = Depends(require_admin),
):
    if not confirm:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Explicit confirmation (confirm=true) required.")
    host = db.query(InventoryHost).filter(InventoryHost.id == host_id).first()
    if not host:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Host not found")
    hostname = host.hostname
    db.add(AuditLog(user_id=current_user.id, action="HOST_DELETE", target=hostname, details="Removed host from NexusOps inventory"))
    db.delete(host)
    db.commit()


@router.post("/hosts/bulk-delete")
def bulk_delete_hosts(
    payload: BulkDeleteHostsRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_admin),
):
    if not payload.confirm:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Explicit confirmation (confirm=true) required.")
    hosts = db.query(InventoryHost).filter(InventoryHost.id.in_(payload.host_ids)).all()
    deleted_names = [h.hostname for h in hosts]
    for h in hosts:
        db.delete(h)
    db.add(AuditLog(user_id=current_user.id, action="HOST_BULK_DELETE", target=",".join(deleted_names[:10]), details=f"Bulk deleted {len(hosts)} hosts"))
    db.commit()
    return {"deleted_count": len(hosts), "deleted_hosts": deleted_names}


@router.post("/groups", response_model=GroupOut, status_code=status.HTTP_201_CREATED)
def create_group(
    payload: GroupCreateRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_operator),
):
    if db.query(InventoryGroup).filter(InventoryGroup.name == payload.name.strip()).first():
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Group name already exists.")
    grp = InventoryGroup(name=payload.name.strip(), description=payload.description, operating_system=payload.operating_system)
    db.add(grp)
    db.add(AuditLog(user_id=current_user.id, action="GROUP_CREATE", target=grp.name, details="Created inventory group"))
    db.commit()
    db.refresh(grp)
    return GroupOut(id=grp.id, name=grp.name, description=grp.description, operating_system=grp.operating_system, host_count=0)


@router.put("/groups/{group_id}", response_model=GroupOut)
def update_group(
    group_id: int,
    payload: GroupUpdateRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_operator),
):
    grp = db.query(InventoryGroup).filter(InventoryGroup.id == group_id).first()
    if not grp:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Group not found")
    if payload.name is not None:
        new_name = payload.name.strip()
        if db.query(InventoryGroup).filter(InventoryGroup.name == new_name, InventoryGroup.id != group_id).first():
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Group name already exists.")
        grp.name = new_name
    if payload.description is not None:
        grp.description = payload.description
    if payload.operating_system is not None:
        grp.operating_system = payload.operating_system
    db.add(AuditLog(user_id=current_user.id, action="GROUP_UPDATE", target=grp.name, details="Updated inventory group"))
    db.commit()
    db.refresh(grp)
    count = (
        db.query(InventoryHost)
        .filter(
            InventoryHost.inventory_group_id == grp.id,
            InventoryHost.is_active.is_(True),
        )
        .count()
    )
    return GroupOut(id=grp.id, name=grp.name, description=grp.description, operating_system=grp.operating_system, host_count=count)


@router.delete("/groups/{group_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_group(
    group_id: int,
    confirm: bool = Query(default=False),
    db: Session = Depends(get_db),
    current_user: User = Depends(require_admin),
):
    if not confirm:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Explicit confirmation (confirm=true) required.")
    grp = db.query(InventoryGroup).filter(InventoryGroup.id == group_id).first()
    if not grp:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Group not found")
    host_count = db.query(InventoryHost).filter(InventoryHost.inventory_group_id == grp.id).count()
    if host_count > 0:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Cannot delete group '{grp.name}': {host_count} host(s) (active or inactive) still assigned.",
        )
    db.add(AuditLog(user_id=current_user.id, action="GROUP_DELETE", target=grp.name, details="Deleted empty inventory group"))
    db.delete(grp)
    db.commit()


@router.get("/export")
def export_inventory(
    format: str = Query(default="ini", pattern="^(ini|yaml)$"),
    db: Session = Depends(get_db),
    _: User = Depends(require_viewer),
):
    import yaml as pyyaml

    groups = db.query(InventoryGroup).order_by(InventoryGroup.name.asc()).all()
    hosts = db.query(InventoryHost).filter(InventoryHost.is_active == True).order_by(InventoryHost.hostname.asc()).all()

    if format == "yaml":
        data: dict = {"all": {"children": {}}}
        for g in groups:
            g_hosts = {}
            for h in hosts:
                if h.inventory_group_id == g.id:
                    g_hosts[h.hostname] = {"ansible_host": h.ip_address, "ansible_connection": h.connection_type}
                    if h.ansible_user:
                        g_hosts[h.hostname]["ansible_user"] = h.ansible_user
                    if h.ansible_port:
                        g_hosts[h.hostname]["ansible_port"] = h.ansible_port
            data["all"]["children"][g.name] = {"hosts": g_hosts}
        content = pyyaml.safe_dump(data, sort_keys=False)
        return Response(content=content, media_type="application/x-yaml")

    lines = []
    for g in groups:
        lines.append(f"[{g.name}]")
        for h in hosts:
            if h.inventory_group_id == g.id:
                parts = [h.hostname, f"ansible_host={h.ip_address}", f"ansible_connection={h.connection_type}"]
                if h.ansible_user:
                    parts.append(f"ansible_user={h.ansible_user}")
                if h.ansible_port:
                    parts.append(f"ansible_port={h.ansible_port}")
                lines.append(" ".join(parts))
        lines.append("")
    return Response(content="\n".join(lines), media_type="text/plain")
