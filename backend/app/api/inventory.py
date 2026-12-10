import json
import math
from datetime import datetime, timezone
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import asc, desc, func, or_
from sqlalchemy.orm import Session, joinedload

from app.core.database import get_db
from app.core.deps import require_operator, require_viewer
from app.models.models import (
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
    ConnectivityCheckOut,
    ConnectivityJobOut,
    ConnectivityTestResponse,
    GroupOut,
    HostDetailResponse,
    HostListResponse,
    HostOut,
    InventoryImportCommitRequest,
    InventoryImportCommitResponse,
    InventoryImportPreviewRequest,
    InventoryImportPreviewResponse,
    InventorySummaryResponse,
    ParsedGroupPreview,
    ParsedHostPreview,
)
from app.services.connectivity import test_host_connectivity
from app.services.inventory_importer import load_ini_content, parse_ansible_ini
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
        created_at=host.created_at,
    )


@router.get("/summary", response_model=InventorySummaryResponse)
def get_inventory_summary(
    db: Session = Depends(get_db),
    _: User = Depends(require_viewer),
):
    total = db.query(func.count(InventoryHost.id)).scalar() or 0
    linux = (
        db.query(func.count(InventoryHost.id))
        .filter(
            or_(
                InventoryHost.connection_type == "ssh",
                func.lower(func.coalesce(InventoryHost.operating_system, "")).contains("linux"),
            )
        )
        .scalar()
        or 0
    )
    windows = (
        db.query(func.count(InventoryHost.id))
        .filter(
            or_(
                InventoryHost.connection_type == "winrm",
                func.lower(func.coalesce(InventoryHost.operating_system, "")).contains("win"),
            )
        )
        .scalar()
        or 0
    )
    online = db.query(func.count(InventoryHost.id)).filter(InventoryHost.status == "online").scalar() or 0
    offline = db.query(func.count(InventoryHost.id)).filter(InventoryHost.status == "offline").scalar() or 0
    unknown = db.query(func.count(InventoryHost.id)).filter(InventoryHost.status == "unknown").scalar() or 0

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
    sort_by: str = Query(default="hostname"),
    sort_dir: str = Query(default="asc"),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=15, ge=1, le=100),
    db: Session = Depends(get_db),
    _: User = Depends(require_viewer),
):
    query = db.query(InventoryHost).options(joinedload(InventoryHost.group))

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
        .filter(InventoryHost.id == host_id)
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
        .filter(InventoryHost.id == host_id)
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
