import json
from typing import List, Optional

from fastapi import APIRouter, Depends, File, HTTPException, Query, UploadFile, status
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.deps import get_current_user, require_admin, require_operator, require_viewer
from datetime import datetime, timezone
from app.models.models import (
    AuditLog,
    InstalledApplication,
    InventoryHost,
    SoftwareDeployment,
    SoftwareDeploymentResult,
    SoftwarePackage,
    SoftwareSource,
    User,
)
from app.schemas.software import (
    CompatibleHostInfo,
    DeploymentCreateRequest,
    DeploymentPreviewRequest,
    DeploymentPreviewResponse,
    ExcludedHostInfo,
    InstalledApplicationOut,
    SoftwareDeploymentOut,
    SoftwarePackageCreate,
    SoftwarePackageOut,
    SoftwarePackageUpdate,
    SoftwareSourceCreate,
    SoftwareSourceOut,
    SoftwareSourceUpdate,
    UpdateCheckRequest,
    UpgradeRequest,
)
from app.services.software_service import (
    SOFTWARE_STORAGE_ROOT,
    check_host_compatibility,
    download_and_cache_package,
    extract_domain,
    stream_save_package,
    validate_storage_path,
)
from app.workers.deployment_worker import launch_deployment_thread, request_deployment_cancel

router = APIRouter(prefix="/api/software", tags=["Software Deployment"])


def _audit(db: Session, user_id: int, action: str, target: str, details: str) -> None:
    db.add(AuditLog(user_id=user_id, action=action, target=target, details=details))


@router.get("/packages", response_model=List[SoftwarePackageOut])
def list_packages(
    search: Optional[str] = Query(default=None),
    os_filter: Optional[str] = Query(default=None, alias="os"),
    version: Optional[str] = Query(default=None),
    active_only: bool = Query(default=False),
    db: Session = Depends(get_db),
    current_user: User = Depends(require_viewer),
):
    q = db.query(SoftwarePackage)
    if current_user.role != "administrator" or active_only:
        q = q.filter(SoftwarePackage.is_active.is_(True))
    if os_filter:
        q = q.filter(SoftwarePackage.operating_system == os_filter.lower())
    if version:
        q = q.filter(SoftwarePackage.version == version)
    if search:
        like = f"%{search}%"
        q = q.filter(
            (SoftwarePackage.name.ilike(like))
            | (SoftwarePackage.display_name.ilike(like))
            | (SoftwarePackage.description.ilike(like))
        )
    return q.order_by(SoftwarePackage.id.desc()).all()


@router.post("/packages", response_model=SoftwarePackageOut, status_code=status.HTTP_201_CREATED)
def create_package(
    payload: SoftwarePackageCreate,
    db: Session = Depends(get_db),
    admin: User = Depends(require_admin),
):
    if payload.operating_system == "windows" and payload.package_type not in {"msi", "exe"}:
        raise HTTPException(status_code=400, detail="Windows packages must be 'msi' or 'exe'")
    if payload.operating_system == "linux" and payload.package_type != "deb":
        raise HTTPException(status_code=400, detail="Linux packages must be 'deb'")

    dup = (
        db.query(SoftwarePackage)
        .filter(
            SoftwarePackage.name == payload.name,
            SoftwarePackage.version == payload.version,
            SoftwarePackage.operating_system == payload.operating_system,
        )
        .first()
    )
    if dup:
        raise HTTPException(status_code=409, detail="Package with same name, version, and OS already exists")

    pkg = SoftwarePackage(
        name=payload.name,
        display_name=payload.display_name or payload.name,
        version=payload.version,
        operating_system=payload.operating_system,
        architecture=payload.architecture,
        package_type=payload.package_type,
        repository_path="",
        description=payload.description,
        silent_args=payload.silent_args,
        args_approved=payload.args_approved if payload.package_type == "exe" else True,
        is_active=payload.is_active,
        source_mode=payload.source_mode,
        source_origin=payload.source_origin,
        source_url=payload.source_url,
        source_id=payload.source_id,
        requires_reboot=payload.requires_reboot,
        uploaded_by=admin.id,
    )
    db.add(pkg)
    db.flush()
    _audit(db, admin.id, "SOFTWARE_PACKAGE_CREATED", f"{pkg.name}:{pkg.version}", f"OS={pkg.operating_system}")
    db.commit()
    db.refresh(pkg)
    return pkg


@router.get("/packages/{package_id}", response_model=SoftwarePackageOut)
def get_package(
    package_id: int,
    db: Session = Depends(get_db),
    _: User = Depends(require_viewer),
):
    pkg = db.query(SoftwarePackage).filter(SoftwarePackage.id == package_id).first()
    if not pkg:
        raise HTTPException(status_code=404, detail="Software package not found")
    return pkg


@router.put("/packages/{package_id}", response_model=SoftwarePackageOut)
def update_package(
    package_id: int,
    payload: SoftwarePackageUpdate,
    db: Session = Depends(get_db),
    admin: User = Depends(require_admin),
):
    pkg = db.query(SoftwarePackage).filter(SoftwarePackage.id == package_id).first()
    if not pkg:
        raise HTTPException(status_code=404, detail="Software package not found")

    for field, val in payload.model_dump(exclude_unset=True).items():
        setattr(pkg, field, val)

    _audit(db, admin.id, "SOFTWARE_PACKAGE_UPDATED", f"{pkg.name}:{pkg.version}", "Updated package metadata")
    db.commit()
    db.refresh(pkg)
    return pkg


@router.delete("/packages/{package_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_package(
    package_id: int,
    db: Session = Depends(get_db),
    admin: User = Depends(require_admin),
):
    pkg = db.query(SoftwarePackage).filter(SoftwarePackage.id == package_id).first()
    if not pkg:
        raise HTTPException(status_code=404, detail="Software package not found")

    if pkg.repository_path:
        file_path = validate_storage_path(SOFTWARE_STORAGE_ROOT / pkg.repository_path)
        if file_path.exists():
            file_path.unlink(missing_ok=True)

    _audit(db, admin.id, "SOFTWARE_PACKAGE_DELETED", f"{pkg.name}:{pkg.version}", f"Deleted package id={pkg.id}")
    db.delete(pkg)
    db.commit()


@router.post("/packages/{package_id}/upload", response_model=SoftwarePackageOut)
async def upload_package_file(
    package_id: int,
    file: UploadFile = File(...),
    db: Session = Depends(get_db),
    admin: User = Depends(require_admin),
):
    pkg = db.query(SoftwarePackage).filter(SoftwarePackage.id == package_id).first()
    if not pkg:
        raise HTTPException(status_code=404, detail="Software package not found")

    rel_path, size_bytes, checksum = await stream_save_package(file, pkg)
    pkg.repository_path = rel_path
    pkg.file_size = size_bytes
    pkg.sha256_checksum = checksum
    pkg.uploaded_by = admin.id

    _audit(
        db,
        admin.id,
        "SOFTWARE_PACKAGE_UPLOADED",
        f"{pkg.name}:{pkg.version}",
        f"size={size_bytes}, sha256={checksum[:12]}...",
    )
    db.commit()
    db.refresh(pkg)
    return pkg


@router.post("/deployments/preview", response_model=DeploymentPreviewResponse)
def preview_deployment(
    payload: DeploymentPreviewRequest,
    db: Session = Depends(get_db),
    _: User = Depends(require_operator),
):
    pkg = db.query(SoftwarePackage).filter(SoftwarePackage.id == payload.package_id).first()
    if not pkg:
        raise HTTPException(status_code=404, detail="Software package not found")
    if pkg.operating_system != payload.target_os:
        raise HTTPException(
            status_code=400,
            detail=f"Package '{pkg.name}' is for {pkg.operating_system}, not {payload.target_os}",
        )

    hosts_q = db.query(InventoryHost).filter(InventoryHost.is_active.is_(True))
    if payload.host_ids and payload.group_ids:
        hosts = hosts_q.filter(
            (InventoryHost.id.in_(payload.host_ids))
            | (InventoryHost.inventory_group_id.in_(payload.group_ids))
        ).all()
    elif payload.host_ids:
        hosts = hosts_q.filter(InventoryHost.id.in_(payload.host_ids)).all()
    elif payload.group_ids:
        hosts = hosts_q.filter(InventoryHost.inventory_group_id.in_(payload.group_ids)).all()
    else:
        hosts = []

    compatible, excluded = check_host_compatibility(pkg, hosts)
    return DeploymentPreviewResponse(
        package_id=pkg.id,
        package_name=pkg.name,
        package_version=pkg.version,
        compatible_hosts=[
            CompatibleHostInfo(
                id=h.id,
                hostname=h.hostname,
                ip_address=h.ip_address,
                operating_system=h.operating_system,
                connection_type=h.connection_type,
                status=h.status,
            )
            for h in compatible
        ],
        excluded_hosts=[
            ExcludedHostInfo(id=h.id, hostname=h.hostname, reason=reason)
            for h, reason in excluded
        ],
    )


@router.post("/deployments", response_model=SoftwareDeploymentOut, status_code=status.HTTP_201_CREATED)
def create_deployment(
    payload: DeploymentCreateRequest,
    db: Session = Depends(get_db),
    user: User = Depends(require_operator),
):
    if not payload.confirmed:
        raise HTTPException(status_code=400, detail="Explicit confirmation is required to deploy software")

    pkg = db.query(SoftwarePackage).filter(SoftwarePackage.id == payload.package_id).first()
    if not pkg:
        raise HTTPException(status_code=404, detail="Software package not found")
    if not pkg.is_active:
        raise HTTPException(status_code=400, detail="Package is inactive and cannot be deployed")
    if pkg.operating_system != payload.target_os:
        raise HTTPException(status_code=400, detail="Target OS does not match package OS")
    if pkg.package_type == "exe" and (not pkg.silent_args or not pkg.args_approved):
        raise HTTPException(
            status_code=400,
            detail="EXE packages require administrator-approved silent installation arguments",
        )

    hosts = (
        db.query(InventoryHost)
        .filter(InventoryHost.id.in_(payload.host_ids), InventoryHost.is_active.is_(True))
        .all()
    )
    if not hosts:
        raise HTTPException(status_code=400, detail="No valid target hosts selected")

    compatible, excluded = check_host_compatibility(pkg, hosts)
    if excluded or not compatible:
        reasons = "; ".join(f"{h.hostname}: {r}" for h, r in excluded) or "No compatible hosts"
        raise HTTPException(status_code=400, detail=f"Incompatible target hosts: {reasons}")

    hostnames = [h.hostname for h in compatible]
    deployment = SoftwareDeployment(
        package_id=pkg.id,
        package_name=pkg.name,
        package_version=pkg.version,
        target_os=payload.target_os,
        install_mode=payload.install_mode,
        target_hosts=json.dumps(hostnames),
        status="queued",
        started_by=user.id,
    )
    db.add(deployment)
    db.flush()

    for hostname in hostnames:
        db.add(
            SoftwareDeploymentResult(
                deployment_id=deployment.id,
                hostname=hostname,
                status="queued",
                verification_status="pending",
            )
        )

    _audit(
        db,
        user.id,
        "SOFTWARE_DEPLOYMENT_STARTED",
        f"{pkg.name}:{pkg.version}",
        f"mode={payload.install_mode}, hosts={','.join(hostnames)}",
    )
    db.commit()
    db.refresh(deployment)

    launch_deployment_thread(deployment.id)
    return deployment


@router.get("/deployments", response_model=List[SoftwareDeploymentOut])
def list_deployments(
    db: Session = Depends(get_db),
    current_user: User = Depends(require_viewer),
):
    q = db.query(SoftwareDeployment)
    if current_user.role == "operator":
        q = q.filter(SoftwareDeployment.started_by == current_user.id)
    return q.order_by(SoftwareDeployment.id.desc()).limit(100).all()


@router.get("/deployments/{deployment_id}", response_model=SoftwareDeploymentOut)
def get_deployment(
    deployment_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_viewer),
):
    dep = db.query(SoftwareDeployment).filter(SoftwareDeployment.id == deployment_id).first()
    if not dep:
        raise HTTPException(status_code=404, detail="Deployment not found")
    if current_user.role == "operator" and dep.started_by != current_user.id:
        raise HTTPException(status_code=403, detail="Not authorized to view this deployment")
    return dep


@router.post("/deployments/{deployment_id}/retry", response_model=SoftwareDeploymentOut)
def retry_failed_hosts(
    deployment_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(require_operator),
):
    dep = db.query(SoftwareDeployment).filter(SoftwareDeployment.id == deployment_id).first()
    if not dep:
        raise HTTPException(status_code=404, detail="Deployment not found")
    if user.role == "operator" and dep.started_by != user.id:
        raise HTTPException(status_code=403, detail="Not authorized to retry this deployment")
    if dep.status not in {"failed", "cancelled"}:
        raise HTTPException(
            status_code=400,
            detail=f"Cannot retry deployment in '{dep.status}' state",
        )

    failed_hosts = [r.hostname for r in dep.results if r.status in {"failed", "unreachable", "cancelled"}]
    if not failed_hosts:
        raise HTTPException(status_code=400, detail="No failed hosts to retry")

    for r in dep.results:
        if r.hostname in failed_hosts:
            r.status = "queued"
            r.verification_status = "pending"
            r.error_message = None

    dep.status = "queued"
    dep.completed_at = None
    dep.locked_by = None
    dep.locked_at = None
    _audit(
        db,
        user.id,
        "SOFTWARE_DEPLOYMENT_RETRY",
        f"deployment:{dep.id}",
        f"Retrying hosts: {','.join(failed_hosts)}",
    )
    db.commit()
    db.refresh(dep)

    launch_deployment_thread(dep.id, target_hostnames=failed_hosts)
    return dep


@router.post("/deployments/{deployment_id}/cancel", response_model=SoftwareDeploymentOut)
def cancel_deployment(
    deployment_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(require_operator),
):
    dep = db.query(SoftwareDeployment).filter(SoftwareDeployment.id == deployment_id).first()
    if not dep:
        raise HTTPException(status_code=404, detail="Deployment not found")
    if user.role == "operator" and dep.started_by != user.id:
        raise HTTPException(status_code=403, detail="Not authorized to cancel this deployment")
    if dep.status not in {"queued", "running"}:
        raise HTTPException(status_code=400, detail=f"Cannot cancel deployment in '{dep.status}' state")

    request_deployment_cancel(dep.id)
    dep.status = "cancelled"
    dep.completed_at = datetime.now(timezone.utc)
    dep.locked_by = None
    dep.locked_at = None
    for r in dep.results:
        if r.status in {"queued", "running"}:
            r.status = "cancelled"
            r.verification_status = "failed"

    _audit(db, user.id, "SOFTWARE_DEPLOYMENT_CANCELLED", f"deployment:{dep.id}", "Cancelled by user")
    db.commit()
    db.refresh(dep)
    return dep


# ---------------------------------------------------------------------------
# Approved Software Sources (Online / Hybrid Mode)
# ---------------------------------------------------------------------------

@router.get("/sources", response_model=List[SoftwareSourceOut])
def list_sources(
    db: Session = Depends(get_db),
    _: User = Depends(require_viewer),
):
    return db.query(SoftwareSource).order_by(SoftwareSource.id.desc()).all()


@router.post("/sources", response_model=SoftwareSourceOut, status_code=status.HTTP_201_CREATED)
def create_source(
    payload: SoftwareSourceCreate,
    db: Session = Depends(get_db),
    admin: User = Depends(require_admin),
):
    domain = extract_domain(payload.base_url)
    if db.query(SoftwareSource).filter(SoftwareSource.name == payload.name).first():
        raise HTTPException(status_code=409, detail="Software source name already exists")

    src = SoftwareSource(
        name=payload.name,
        base_url=payload.base_url.rstrip("/"),
        domain=domain,
        operating_system=payload.operating_system,
        approved=payload.approved,
        verify_tls=payload.verify_tls,
        created_by=admin.id,
    )
    db.add(src)
    db.flush()
    _audit(db, admin.id, "SOFTWARE_SOURCE_CREATED", src.name, f"domain={domain}, approved={src.approved}")
    db.commit()
    db.refresh(src)
    return src


@router.put("/sources/{source_id}", response_model=SoftwareSourceOut)
def update_source(
    source_id: int,
    payload: SoftwareSourceUpdate,
    db: Session = Depends(get_db),
    admin: User = Depends(require_admin),
):
    src = db.query(SoftwareSource).filter(SoftwareSource.id == source_id).first()
    if not src:
        raise HTTPException(status_code=404, detail="Software source not found")

    data = payload.model_dump(exclude_unset=True)
    if "base_url" in data and data["base_url"]:
        src.domain = extract_domain(data["base_url"])
        data["base_url"] = data["base_url"].rstrip("/")
    for k, v in data.items():
        setattr(src, k, v)

    _audit(db, admin.id, "SOFTWARE_SOURCE_UPDATED", src.name, f"approved={src.approved}")
    db.commit()
    db.refresh(src)
    return src


@router.delete("/sources/{source_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_source(
    source_id: int,
    db: Session = Depends(get_db),
    admin: User = Depends(require_admin),
):
    src = db.query(SoftwareSource).filter(SoftwareSource.id == source_id).first()
    if not src:
        raise HTTPException(status_code=404, detail="Software source not found")
    _audit(db, admin.id, "SOFTWARE_SOURCE_DELETED", src.name, f"id={src.id}")
    db.delete(src)
    db.commit()


# ---------------------------------------------------------------------------
# Hybrid Cache: Download from Approved External Source -> Internal Repo
# ---------------------------------------------------------------------------

@router.post("/packages/{package_id}/cache", response_model=SoftwarePackageOut)
async def cache_package_from_source(
    package_id: int,
    db: Session = Depends(get_db),
    admin: User = Depends(require_admin),
):
    pkg = db.query(SoftwarePackage).filter(SoftwarePackage.id == package_id).first()
    if not pkg:
        raise HTTPException(status_code=404, detail="Software package not found")
    if not pkg.source_url:
        raise HTTPException(status_code=400, detail="Package has no source_url configured")

    domain = extract_domain(pkg.source_url)
    approved_src = (
        db.query(SoftwareSource)
        .filter(SoftwareSource.domain == domain, SoftwareSource.approved.is_(True))
        .first()
    )
    if not approved_src:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=f"Domain '{domain}' is not in the approved software sources allowlist",
        )

    rel_path, size_bytes, checksum = await download_and_cache_package(
        pkg,
        pkg.source_url,
        verify_tls=approved_src.verify_tls,
        expected_sha256=pkg.sha256_checksum,
    )
    pkg.repository_path = rel_path
    pkg.file_size = size_bytes
    pkg.sha256_checksum = checksum
    pkg.source_origin = "internal_repo"
    pkg.source_id = approved_src.id
    pkg.cached_at = datetime.now(timezone.utc)

    _audit(
        db,
        admin.id,
        "SOFTWARE_PACKAGE_CACHED",
        f"{pkg.name}:{pkg.version}",
        f"domain={domain}, size={size_bytes}",
    )
    db.commit()
    db.refresh(pkg)
    return pkg


# ---------------------------------------------------------------------------
# Application Update Manager
# ---------------------------------------------------------------------------

@router.get("/updates", response_model=List[InstalledApplicationOut])
def list_installed_updates(
    db: Session = Depends(get_db),
    _: User = Depends(require_viewer),
):
    return db.query(InstalledApplication).order_by(InstalledApplication.id.desc()).all()


@router.post("/updates/check", response_model=List[InstalledApplicationOut])
def check_for_updates(
    payload: UpdateCheckRequest,
    db: Session = Depends(get_db),
    user: User = Depends(require_operator),
):
    has_filter = bool(payload.host_ids or payload.group_ids)
    hosts_q = db.query(InventoryHost).filter(InventoryHost.is_active.is_(True))
    if payload.host_ids and payload.group_ids:
        hosts_q = hosts_q.filter(
            (InventoryHost.id.in_(payload.host_ids))
            | (InventoryHost.inventory_group_id.in_(payload.group_ids))
        )
    elif payload.host_ids:
        hosts_q = hosts_q.filter(InventoryHost.id.in_(payload.host_ids))
    elif payload.group_ids:
        hosts_q = hosts_q.filter(InventoryHost.inventory_group_id.in_(payload.group_ids))
    hosts = hosts_q.all()

    packages = {p.name: p for p in db.query(SoftwarePackage).filter(SoftwarePackage.is_active.is_(True)).all()}
    if has_filter:
        apps = (
            db.query(InstalledApplication)
            .filter(InstalledApplication.host_id.in_([h.id for h in hosts]))
            .all()
            if hosts
            else []
        )
    else:
        apps = db.query(InstalledApplication).all()

    now = datetime.now(timezone.utc)
    for app in apps:
        pkg = packages.get(app.app_name)
        app.last_checked = now
        if pkg and pkg.version != app.installed_version:
            app.latest_version = pkg.version
            app.update_available = True
            app.update_status = "available"
            app.update_source = pkg.source_origin
        else:
            app.latest_version = app.installed_version
            app.update_available = False
            app.update_status = "up_to_date"

    _audit(db, user.id, "UPDATE_CHECK_RUN", f"apps={len(apps)}", "Checked installed application versions")
    db.commit()
    return apps


@router.post("/updates/upgrade", response_model=SoftwareDeploymentOut, status_code=status.HTTP_201_CREATED)
def upgrade_application(
    payload: UpgradeRequest,
    db: Session = Depends(get_db),
    user: User = Depends(require_operator),
):
    if not payload.confirmed:
        raise HTTPException(status_code=400, detail="Explicit confirmation is required for application upgrades")

    pkg = db.query(SoftwarePackage).filter(SoftwarePackage.id == payload.package_id).first()
    if not pkg or not pkg.is_active:
        raise HTTPException(status_code=404, detail="Approved software package not found")
    if pkg.package_type == "exe" and (not pkg.silent_args or not pkg.args_approved):
        raise HTTPException(
            status_code=400,
            detail="EXE packages require administrator-approved silent installation arguments",
        )

    hosts_q = db.query(InventoryHost).filter(InventoryHost.is_active.is_(True))
    if payload.host_ids and payload.group_ids:
        hosts_q = hosts_q.filter(
            (InventoryHost.id.in_(payload.host_ids))
            | (InventoryHost.inventory_group_id.in_(payload.group_ids))
        )
    elif payload.host_ids:
        hosts_q = hosts_q.filter(InventoryHost.id.in_(payload.host_ids))
    elif payload.group_ids:
        hosts_q = hosts_q.filter(InventoryHost.inventory_group_id.in_(payload.group_ids))
    hosts = hosts_q.all()

    compatible, _ = check_host_compatibility(pkg, hosts)
    if not compatible:
        raise HTTPException(status_code=400, detail="No compatible target hosts for upgrade")

    hostnames = [h.hostname for h in compatible]
    dep = SoftwareDeployment(
        package_id=pkg.id,
        package_name=pkg.name,
        package_version=pkg.version,
        target_os=pkg.operating_system,
        install_mode="upgrade",
        target_hosts=json.dumps(hostnames),
        status="queued",
        started_by=user.id,
    )
    db.add(dep)
    db.flush()
    for hostname in hostnames:
        db.add(
            SoftwareDeploymentResult(
                deployment_id=dep.id,
                hostname=hostname,
                status="queued",
                verification_status="pending",
            )
        )

    _audit(db, user.id, "APP_UPGRADE_STARTED", f"{pkg.name}:{pkg.version}", f"hosts={','.join(hostnames)}")
    db.commit()
    db.refresh(dep)
    launch_deployment_thread(dep.id)
    return dep
