from datetime import datetime, timezone
from typing import List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import or_
from sqlalchemy.orm import Session

from pydantic import BaseModel

from app.core.database import get_db
from app.core.deps import require_admin, require_operator, require_viewer
from app.models.models import AuditLog, InventoryGroup, InventoryHost, Job, Playbook, PlaybookVersion, User
from app.schemas.playbook import (
    PlaybookCreateRequest,
    PlaybookDetailOut,
    PlaybookExecuteRequest,
    PlaybookExecutionPreviewResponse,
    PlaybookExecutionResultOut,
    PlaybookOut,
    PlaybookSummaryResponse,
    PlaybookUpdateRequest,
    PlaybookValidationResponse,
)
from app.services.playbook_studio import (
    PLAYBOOK_TEMPLATES,
    detect_dangerous_tasks,
    generate_playbook_from_prompt,
    get_recommendations,
)
from app.services.playbook_service import (
    compute_content_hash,
    discover_playbooks,
    execute_playbook,
    extract_playbook_summary,
    resolve_playbook_path,
    run_ansible_syntax_check,
    validate_yaml_content,
)

router = APIRouter(prefix="/api/playbooks", tags=["playbooks"])


def _ensure_playbook_validated_for_approval(pb: Playbook) -> None:
    if pb.validation_status != "valid":
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=(
                "Playbook must pass Ansible syntax-check (validation_status='valid') "
                f"before approval (current status: {pb.validation_status})."
            ),
        )
    try:
        resolved = resolve_playbook_path(pb.file_path, must_exist=True)
    except PermissionError as exc:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc))
    except (FileNotFoundError, ValueError) as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Playbook file cannot be verified for approval: {exc}",
        )
    current_hash = compute_content_hash(resolved.read_text(encoding="utf-8"))
    if not pb.validated_content_hash or pb.validated_content_hash != current_hash:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Playbook content has changed since last validation. Re-run Ansible syntax-check before approving.",
        )


def _to_out(pb: Playbook) -> PlaybookOut:
    return PlaybookOut(
        id=pb.id,
        name=pb.name,
        description=pb.description,
        relative_path=pb.file_path,
        category=pb.category,
        os_compatibility=pb.os_compatibility,
        approved=pb.approved,
        validation_status=pb.validation_status,
        validation_message=pb.validation_message,
        validated_at=pb.validated_at,
        updated_at=pb.updated_at,
        created_at=pb.created_at,
    )


@router.get("/summary", response_model=PlaybookSummaryResponse)
def get_playbook_summary(
    db: Session = Depends(get_db),
    _: User = Depends(require_viewer),
):
    playbooks = discover_playbooks(db)
    total = len(playbooks)
    valid = sum(1 for p in playbooks if p.validation_status == "valid")
    invalid = sum(1 for p in playbooks if p.validation_status in {"invalid", "validation_failed"})
    not_val = sum(1 for p in playbooks if p.validation_status == "not_validated")
    return PlaybookSummaryResponse(
        total_playbooks=total,
        valid_playbooks=valid,
        invalid_playbooks=invalid,
        not_validated=not_val,
    )


@router.get("", response_model=List[PlaybookOut])
def list_playbooks(
    search: Optional[str] = Query(default=None),
    category: Optional[str] = Query(default=None),
    validation_status: Optional[str] = Query(default=None),
    db: Session = Depends(get_db),
    _: User = Depends(require_viewer),
):
    discover_playbooks(db)
    query = db.query(Playbook)
    if search and search.strip():
        term = f"%{search.strip()}%"
        query = query.filter(or_(Playbook.name.ilike(term), Playbook.description.ilike(term)))
    if category and category.strip():
        query = query.filter(Playbook.category == category.strip())
    if validation_status and validation_status.strip():
        query = query.filter(Playbook.validation_status == validation_status.strip())
    return [_to_out(p) for p in query.order_by(Playbook.name.asc()).all()]


class GeneratePlaybookRequest(BaseModel):
    prompt: str
    os_type: str = "linux"


@router.post("/generate")
def generate_playbook_draft(
    payload: GeneratePlaybookRequest,
    _: User = Depends(require_operator),
):
    draft = generate_playbook_from_prompt(payload.prompt, payload.os_type)
    draft["dangerous_warnings"] = detect_dangerous_tasks(draft["content"])
    return draft


@router.get("/templates")
def list_playbook_templates(_: User = Depends(require_viewer)):
    return PLAYBOOK_TEMPLATES


class FromTemplateRequest(BaseModel):
    template_id: str
    name: str
    relative_path: str


@router.post("/from-template", response_model=PlaybookDetailOut, status_code=status.HTTP_201_CREATED)
def create_from_template(
    payload: FromTemplateRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_admin),
):
    tpl = next((t for t in PLAYBOOK_TEMPLATES if t["id"] == payload.template_id), None)
    if not tpl:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Template not found")
    return create_playbook(
        PlaybookCreateRequest(
            name=payload.name,
            relative_path=payload.relative_path,
            description=tpl["description"],
            category=tpl["category"],
            os_compatibility=tpl["os_compatibility"],
            content=tpl["content"],
            approved=False,
        ),
        db=db,
        current_user=current_user,
    )


@router.get("/recommendations")
def get_playbook_recommendations(
    os_type: Optional[str] = Query(default=None),
    db: Session = Depends(get_db),
    _: User = Depends(require_viewer),
):
    if os_type:
        return {"os_type": os_type, "recommendations": get_recommendations(os_type)}

    active_hosts = db.query(InventoryHost).filter(InventoryHost.is_active == True).all()
    win_count = sum(1 for h in active_hosts if h.connection_type == "winrm" or "win" in (h.operating_system or "").lower())
    linux_count = len(active_hosts) - win_count
    detected_os = "windows" if win_count > linux_count else "linux"
    return {
        "os_type": detected_os,
        "inventory_summary": {"linux_hosts": linux_count, "windows_hosts": win_count},
        "recommendations": get_recommendations(detected_os),
    }


@router.get("/{playbook_id}", response_model=PlaybookDetailOut)
def get_playbook_detail(
    playbook_id: int,
    db: Session = Depends(get_db),
    _: User = Depends(require_viewer),
):
    pb = db.query(Playbook).filter(Playbook.id == playbook_id).first()
    if not pb:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Playbook not found")

    try:
        resolved = resolve_playbook_path(pb.file_path, must_exist=True)
        content = resolved.read_text(encoding="utf-8")
    except (PermissionError, FileNotFoundError, ValueError) as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc))

    tasks_summary, vars_overview = extract_playbook_summary(content)
    base = _to_out(pb)
    return PlaybookDetailOut(
        **base.model_dump(),
        content=content,
        tasks_summary=tasks_summary,
        variables_overview=vars_overview,
    )


@router.post("", response_model=PlaybookDetailOut, status_code=status.HTTP_201_CREATED)
def create_playbook(
    payload: PlaybookCreateRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_admin),
):
    if db.query(Playbook).filter(Playbook.name == payload.name).first():
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Playbook name already exists.")

    try:
        resolved = resolve_playbook_path(payload.relative_path, must_exist=False)
    except PermissionError as exc:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc))
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc))

    if resolved.exists():
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Playbook file already exists.")

    valid_yaml, yaml_msg = validate_yaml_content(payload.content)
    if not valid_yaml:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=yaml_msg)

    resolved.parent.mkdir(parents=True, exist_ok=True)
    resolved.write_text(payload.content, encoding="utf-8")

    pb = Playbook(
        name=payload.name,
        description=payload.description,
        file_path=payload.relative_path,
        category=payload.category,
        os_compatibility=payload.os_compatibility,
        approved=False,
        validation_status="not_validated",
        updated_at=datetime.now(timezone.utc),
        updated_by_id=current_user.id,
    )
    db.add(pb)
    db.add(
        AuditLog(
            user_id=current_user.id,
            action="PLAYBOOK_CREATE",
            target=payload.name,
            details=f"Created playbook {payload.relative_path}",
        )
    )
    db.commit()
    db.refresh(pb)

    tasks_summary, vars_overview = extract_playbook_summary(payload.content)
    return PlaybookDetailOut(
        **_to_out(pb).model_dump(),
        content=payload.content,
        tasks_summary=tasks_summary,
        variables_overview=vars_overview,
    )


@router.put("/{playbook_id}", response_model=PlaybookDetailOut)
def update_playbook(
    playbook_id: int,
    payload: PlaybookUpdateRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_admin),
):
    pb = db.query(Playbook).filter(Playbook.id == playbook_id).first()
    if not pb:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Playbook not found")

    try:
        resolved = resolve_playbook_path(pb.file_path, must_exist=True)
    except PermissionError as exc:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc))
    except (FileNotFoundError, ValueError) as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc))

    if payload.content is not None and payload.approved is True:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=(
                "Cannot approve a playbook in the same request that modifies its content. "
                "Save content, run Ansible syntax-check, then approve."
            ),
        )
    if payload.approved is True:
        _ensure_playbook_validated_for_approval(pb)

    if payload.content is not None:
        valid_yaml, yaml_msg = validate_yaml_content(payload.content)
        if not valid_yaml:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=yaml_msg)
        # Save version snapshot of previous content before overwriting
        old_content = resolved.read_text(encoding="utf-8")
        last_ver = (
            db.query(PlaybookVersion)
            .filter(PlaybookVersion.playbook_id == pb.id)
            .order_by(PlaybookVersion.version_number.desc())
            .first()
        )
        next_ver = (last_ver.version_number + 1) if last_ver else 1
        db.add(
            PlaybookVersion(
                playbook_id=pb.id,
                version_number=next_ver,
                content=old_content,
                created_by_id=current_user.id,
                change_note="Snapshot before edit",
            )
        )
        resolved.write_text(payload.content, encoding="utf-8")
        pb.approved = False
        pb.validation_status = "not_validated"
        pb.validated_content_hash = None
        pb.validation_message = "Modified; re-validation and approval required."

    if payload.description is not None:
        pb.description = payload.description
    if payload.category is not None:
        pb.category = payload.category
    if payload.os_compatibility is not None:
        pb.os_compatibility = payload.os_compatibility
    if payload.approved is not None:
        pb.approved = payload.approved

    pb.updated_at = datetime.now(timezone.utc)
    pb.updated_by_id = current_user.id
    db.add(
        AuditLog(
            user_id=current_user.id,
            action="PLAYBOOK_UPDATE",
            target=pb.name,
            details=f"Updated playbook {pb.file_path}",
        )
    )
    db.commit()
    db.refresh(pb)

    content = resolved.read_text(encoding="utf-8")
    tasks_summary, vars_overview = extract_playbook_summary(content)
    return PlaybookDetailOut(
        **_to_out(pb).model_dump(),
        content=content,
        tasks_summary=tasks_summary,
        variables_overview=vars_overview,
    )


@router.delete("/{playbook_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_playbook(
    playbook_id: int,
    confirm: bool = Query(default=False),
    db: Session = Depends(get_db),
    current_user: User = Depends(require_admin),
):
    if not confirm:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Explicit confirmation (confirm=true) is required to delete a playbook.",
        )
    pb = db.query(Playbook).filter(Playbook.id == playbook_id).first()
    if not pb:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Playbook not found")

    try:
        resolved = resolve_playbook_path(pb.file_path, must_exist=False)
        if resolved.exists() and resolved.is_file():
            resolved.unlink()
    except PermissionError as exc:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc))

    db.add(
        AuditLog(
            user_id=current_user.id,
            action="PLAYBOOK_DELETE",
            target=pb.name,
            details=f"Deleted playbook {pb.file_path}",
        )
    )
    db.delete(pb)
    db.commit()


@router.post("/{playbook_id}/validate", response_model=PlaybookValidationResponse)
def validate_playbook_yaml(
    playbook_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_operator),
):
    pb = db.query(Playbook).filter(Playbook.id == playbook_id).first()
    if not pb:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Playbook not found")

    resolved = resolve_playbook_path(pb.file_path, must_exist=True)
    content = resolved.read_text(encoding="utf-8")
    valid, msg = validate_yaml_content(content)
    now = datetime.now(timezone.utc)

    # Stage A alone does not mark playbook fully valid; only marks invalid if YAML fails
    if not valid:
        pb.validation_status = "invalid"
        pb.validation_message = msg
        pb.validated_at = now
        pb.validated_by_id = current_user.id
        db.commit()

    return PlaybookValidationResponse(
        playbook_id=pb.id,
        stage="yaml",
        validation_status=pb.validation_status,
        valid=valid,
        message=msg,
        validated_at=now,
    )


@router.post("/{playbook_id}/syntax-check", response_model=PlaybookValidationResponse)
def syntax_check_playbook(
    playbook_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_operator),
):
    pb = db.query(Playbook).filter(Playbook.id == playbook_id).first()
    if not pb:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Playbook not found")

    resolved = resolve_playbook_path(pb.file_path, must_exist=True)
    content = resolved.read_text(encoding="utf-8")
    now = datetime.now(timezone.utc)

    valid_yaml, yaml_msg = validate_yaml_content(content)
    if not valid_yaml:
        pb.validation_status = "invalid"
        pb.validation_message = yaml_msg
        pb.validated_at = now
        pb.validated_by_id = current_user.id
        db.commit()
        return PlaybookValidationResponse(
            playbook_id=pb.id,
            stage="yaml",
            validation_status="invalid",
            valid=False,
            message=yaml_msg,
            validated_at=now,
        )

    ok, msg, stdout, stderr = run_ansible_syntax_check(resolved)
    pb.validation_status = "valid" if ok else "validation_failed"
    pb.validated_content_hash = compute_content_hash(content) if ok else None
    pb.validation_message = msg
    pb.validated_at = now
    pb.validated_by_id = current_user.id
    db.add(
        AuditLog(
            user_id=current_user.id,
            action="PLAYBOOK_VALIDATE",
            target=pb.name,
            details=f"Syntax-check result: {pb.validation_status}",
        )
    )
    db.commit()

    return PlaybookValidationResponse(
        playbook_id=pb.id,
        stage="syntax_check",
        validation_status=pb.validation_status,
        valid=ok,
        message=msg,
        stdout=stdout,
        stderr=stderr,
        validated_at=now,
    )


@router.get("/{playbook_id}/execution-preview", response_model=PlaybookExecutionPreviewResponse)
def get_execution_preview(
    playbook_id: int,
    db: Session = Depends(get_db),
    _: User = Depends(require_viewer),
):
    pb = db.query(Playbook).filter(Playbook.id == playbook_id).first()
    if not pb:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Playbook not found")

    hosts_count = db.query(InventoryHost).filter(InventoryHost.is_active == True).count()
    groups_count = db.query(InventoryGroup).count()
    return PlaybookExecutionPreviewResponse(
        playbook=_to_out(pb),
        available_hosts_count=hosts_count,
        available_groups_count=groups_count,
        check_mode_note="Note: Ansible check mode (--check) is a dry-run hint; some modules or shell/command tasks may not support check mode.",
    )


@router.post("/{playbook_id}/execute", response_model=PlaybookExecutionResultOut)
def execute_playbook_endpoint(
    playbook_id: int,
    payload: PlaybookExecuteRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_operator),
):
    if not payload.confirm_execution:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Explicit confirmation (confirm_execution=true) is required before executing a playbook.",
        )

    pb = db.query(Playbook).filter(Playbook.id == playbook_id).first()
    if not pb:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Playbook not found")
    if not pb.approved:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="This playbook is not approved for execution.",
        )
    if pb.validation_status != "valid":
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Playbook must pass Ansible syntax-check (validation_status=valid) before execution.",
        )
    resolved_pb = resolve_playbook_path(pb.file_path, must_exist=True)
    current_hash = compute_content_hash(resolved_pb.read_text(encoding="utf-8"))
    if pb.validated_content_hash != current_hash:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Playbook content has changed since last validation. Re-validate before executing.",
        )

    target_hosts_map = {}
    if payload.host_ids:
        hosts = (
            db.query(InventoryHost)
            .filter(InventoryHost.id.in_(payload.host_ids), InventoryHost.is_active == True)
            .all()
        )
        for h in hosts:
            target_hosts_map[h.id] = h

    if payload.group_ids:
        group_hosts = (
            db.query(InventoryHost)
            .filter(InventoryHost.inventory_group_id.in_(payload.group_ids), InventoryHost.is_active == True)
            .all()
        )
        for h in group_hosts:
            target_hosts_map[h.id] = h

    target_hosts = list(target_hosts_map.values())
    if not target_hosts:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="No valid active inventory hosts or groups selected.",
        )

    try:
        job, stdout, stderr = execute_playbook(
            db=db,
            playbook=pb,
            hosts=target_hosts,
            user=current_user,
            check_mode=payload.check_mode,
            forks=payload.forks,
            extra_vars=payload.extra_vars,
        )
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc))

    return PlaybookExecutionResultOut(
        job_id=job.id,
        playbook_id=pb.id,
        status=job.status,
        check_mode=job.check_mode,
        target_hosts=[h.hostname for h in target_hosts],
        started_at=job.started_at,
        completed_at=job.completed_at,
        stdout=stdout,
        stderr=stderr,
    )


@router.post("/{playbook_id}/favorite")
def toggle_favorite_playbook(
    playbook_id: int,
    db: Session = Depends(get_db),
    _: User = Depends(require_operator),
):
    pb = db.query(Playbook).filter(Playbook.id == playbook_id).first()
    if not pb:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Playbook not found")
    pb.is_favorite = not pb.is_favorite
    db.commit()
    return {"id": pb.id, "is_favorite": pb.is_favorite}


@router.get("/{playbook_id}/versions")
def list_playbook_versions(
    playbook_id: int,
    db: Session = Depends(get_db),
    _: User = Depends(require_viewer),
):
    versions = (
        db.query(PlaybookVersion)
        .filter(PlaybookVersion.playbook_id == playbook_id)
        .order_by(PlaybookVersion.version_number.desc())
        .all()
    )
    return [
        {
            "id": v.id,
            "version_number": v.version_number,
            "change_note": v.change_note,
            "created_at": v.created_at,
        }
        for v in versions
    ]


@router.post("/{playbook_id}/restore-version/{version_id}", response_model=PlaybookDetailOut)
def restore_playbook_version(
    playbook_id: int,
    version_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_admin),
):
    pb = db.query(Playbook).filter(Playbook.id == playbook_id).first()
    ver = db.query(PlaybookVersion).filter(PlaybookVersion.id == version_id, PlaybookVersion.playbook_id == playbook_id).first()
    if not pb or not ver:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Playbook or version not found")
    return update_playbook(
        playbook_id,
        PlaybookUpdateRequest(content=ver.content),
        db=db,
        current_user=current_user,
    )


@router.post("/{playbook_id}/approve", response_model=PlaybookOut)
def approve_playbook(
    playbook_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_admin),
):
    pb = db.query(Playbook).filter(Playbook.id == playbook_id).first()
    if not pb:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Playbook not found")
    _ensure_playbook_validated_for_approval(pb)
    pb.approved = True
    pb.updated_at = datetime.now(timezone.utc)
    pb.updated_by_id = current_user.id
    db.add(AuditLog(user_id=current_user.id, action="PLAYBOOK_APPROVE", target=pb.name, details="Administrator approved playbook"))
    db.commit()
    db.refresh(pb)
    return _to_out(pb)


@router.post("/{playbook_id}/reject", response_model=PlaybookOut)
def reject_playbook(
    playbook_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_admin),
):
    pb = db.query(Playbook).filter(Playbook.id == playbook_id).first()
    if not pb:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Playbook not found")
    pb.approved = False
    pb.updated_at = datetime.now(timezone.utc)
    pb.updated_by_id = current_user.id
    db.add(AuditLog(user_id=current_user.id, action="PLAYBOOK_REJECT", target=pb.name, details="Administrator rejected/revoked playbook approval"))
    db.commit()
    db.refresh(pb)
    return _to_out(pb)


@router.post("/{playbook_id}/execute-async", status_code=status.HTTP_202_ACCEPTED)
def execute_playbook_async_endpoint(
    playbook_id: int,
    payload: PlaybookExecuteRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_operator),
):
    # pyrefly: ignore[missing-import]
    from app.workers.playbook_worker import enqueue_playbook_job

    if not payload.confirm_execution:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Explicit confirmation required.")
    pb = db.query(Playbook).filter(Playbook.id == playbook_id).first()
    if not pb:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Playbook not found")
    if not pb.approved:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Playbook is not approved.")
    if pb.validation_status != "valid":
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Playbook must be validated before execution.")
    resolved_pb = resolve_playbook_path(pb.file_path, must_exist=True)
    if pb.validated_content_hash != compute_content_hash(resolved_pb.read_text(encoding="utf-8")):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Playbook modified since validation.")

    target_hosts_map = {}
    if payload.host_ids:
        for h in db.query(InventoryHost).filter(InventoryHost.id.in_(payload.host_ids), InventoryHost.is_active == True).all():
            target_hosts_map[h.id] = h
    if payload.group_ids:
        for h in db.query(InventoryHost).filter(InventoryHost.inventory_group_id.in_(payload.group_ids), InventoryHost.is_active == True).all():
            target_hosts_map[h.id] = h
    target_hosts = list(target_hosts_map.values())
    if not target_hosts:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="No valid active targets selected.")

    job = enqueue_playbook_job(db, pb, target_hosts, current_user, payload.check_mode, payload.forks, payload.extra_vars)
    return {"job_id": job.id, "status": job.status, "target_hosts": [h.hostname for h in target_hosts]}


@router.get("/jobs/{job_id}")
def get_playbook_job_status(
    job_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_viewer),
):
    job = db.query(Job).filter(Job.id == job_id).first()
    if not job:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Job not found")
    if current_user.role != "administrator" and job.started_by != current_user.id:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Not authorized to view this job")
    return {
        "job_id": job.id,
        "status": job.status,
        "target_hosts": job.target_hosts,
        "check_mode": job.check_mode,
        "started_at": job.started_at,
        "completed_at": job.completed_at,
    }


@router.post("/jobs/{job_id}/cancel")
def cancel_playbook_job(
    job_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_operator),
):
    from app.workers.playbook_worker import request_job_cancellation

    job = db.query(Job).filter(Job.id == job_id).first()
    if not job:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Job not found")
    if current_user.role != "administrator" and job.started_by != current_user.id:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Not authorized to cancel this job")
    updated = (
        db.query(Job)
        .filter(Job.id == job_id, Job.status.in_(["queued", "running"]))
        .update(
            {
                "status": "cancelled",
                "cancel_requested": True,
                "completed_at": datetime.now(timezone.utc),
                "locked_by": None,
                "locked_at": None,
            },
            synchronize_session=False,
        )
    )
    if updated == 0:
        db.refresh(job)
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=f"Job is already {job.status}")
    request_job_cancellation(job.id)
    db.commit()
    db.refresh(job)
    return {"job_id": job.id, "status": job.status}
