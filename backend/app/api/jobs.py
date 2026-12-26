import json
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.deps import require_admin, require_operator, require_viewer
from app.models.models import (
    AuditLog,
    Job,
    JobResult,
    MaintenanceWindow,
    Notification,
    Playbook,
    Schedule,
    User,
)
from app.schemas.jobs import (
    JobRetryRequest,
    JobSummaryStats,
    MaintenanceWindowCreate,
    MaintenanceWindowOut,
    NotificationOut,
    ScheduleCreate,
    ScheduleOut,
    ScheduleUpdate,
)
from app.services.scheduler_service import (
    compute_next_run_utc,
    create_notification,
    is_within_maintenance_window,
    release_job_lock,
    validate_schedule_expression,
)
from app.workers.playbook_worker import (
    dispatch_existing_playbook_job,
    request_job_cancellation,
    resolve_target_hosts,
)

router = APIRouter(tags=["Jobs & Scheduling"])


def _audit(db: Session, user_id: int, action: str, target: str, details: str) -> None:
    db.add(AuditLog(user_id=user_id, action=action, target=target, details=details))


def _ensure_utc(dt: Optional[datetime]) -> Optional[datetime]:
    if dt is None:
        return None
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def _parse_extra_vars_json(raw: Optional[str]) -> Dict[str, Any]:
    if not raw or not raw.strip():
        return {}
    try:
        parsed = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise HTTPException(
            status_code=400, detail=f"extra_vars must be valid JSON: {exc.msg}"
        ) from exc
    if not isinstance(parsed, dict):
        raise HTTPException(status_code=400, detail="extra_vars must be a JSON object")
    return parsed


# ---------------------------------------------------------------------------
# Job Management Dashboard & Controls
# ---------------------------------------------------------------------------

@router.get("/api/jobs/summary", response_model=JobSummaryStats)
def get_jobs_summary(
    db: Session = Depends(get_db),
    current_user: User = Depends(require_viewer),
):
    q = db.query(Job)
    if current_user.role == "operator":
        q = q.filter(Job.started_by == current_user.id)
    jobs = q.all()
    durations = [j.execution_duration for j in jobs if j.execution_duration is not None]
    return JobSummaryStats(
        total_jobs=len(jobs),
        queued_jobs=sum(1 for j in jobs if j.status == "queued"),
        running_jobs=sum(1 for j in jobs if j.status == "running"),
        successful_jobs=sum(1 for j in jobs if j.status in {"completed", "success"}),
        failed_jobs=sum(1 for j in jobs if j.status == "failed"),
        cancelled_jobs=sum(1 for j in jobs if j.status == "cancelled"),
        avg_execution_duration=round(sum(durations) / len(durations), 2) if durations else 0.0,
    )


@router.get("/api/jobs/worker/health")
def get_worker_health(_: User = Depends(require_viewer), db: Session = Depends(get_db)):
    running = db.query(Job).filter(Job.status == "running").count()
    queued = db.query(Job).filter(Job.status == "queued").count()
    locked = db.query(Job).filter(Job.locked_by.isnot(None)).count()
    return {
        "status": "healthy",
        "running_jobs": running,
        "queued_jobs": queued,
        "active_locks": locked,
    }


@router.get("/api/jobs")
def list_jobs(
    status_filter: Optional[str] = Query(default=None, alias="status"),
    playbook_id: Optional[int] = Query(default=None),
    host: Optional[str] = Query(default=None),
    user_id: Optional[int] = Query(default=None),
    start_date: Optional[datetime] = Query(default=None),
    end_date: Optional[datetime] = Query(default=None),
    db: Session = Depends(get_db),
    current_user: User = Depends(require_viewer),
):
    q = db.query(Job)
    if current_user.role == "operator":
        q = q.filter(Job.started_by == current_user.id)
    elif user_id is not None:
        q = q.filter(Job.started_by == user_id)
    if status_filter:
        q = q.filter(Job.status == status_filter)
    if playbook_id is not None:
        q = q.filter(Job.playbook_id == playbook_id)
    if host:
        q = q.filter(Job.target_hosts.ilike(f"%{host}%"))
    if start_date:
        q = q.filter(Job.started_at >= start_date)
    if end_date:
        q = q.filter(Job.started_at <= end_date)

    jobs = q.order_by(Job.priority.asc(), Job.id.desc()).limit(100).all()
    return [
        {
            "id": j.id,
            "job_name": j.job_name,
            "playbook_id": j.playbook_id,
            "status": j.status,
            "priority": j.priority,
            "check_mode": j.check_mode,
            "forks": j.forks,
            "target_hosts": j.target_hosts,
            "started_by": j.started_by,
            "started_at": j.started_at.isoformat() if j.started_at else None,
            "completed_at": j.completed_at.isoformat() if j.completed_at else None,
            "execution_duration": j.execution_duration,
            "cancel_requested": j.cancel_requested,
        }
        for j in jobs
    ]


@router.get("/api/jobs/{job_id}")
def get_job_detail(
    job_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_viewer),
):
    job = db.query(Job).filter(Job.id == job_id).first()
    if not job:
        raise HTTPException(status_code=404, detail="Job not found")
    if current_user.role == "operator" and job.started_by != current_user.id:
        raise HTTPException(status_code=403, detail="Not authorized to view this job")
    results = db.query(JobResult).filter(JobResult.job_id == job.id).all()
    return {
        "id": job.id,
        "job_name": job.job_name,
        "playbook_id": job.playbook_id,
        "status": job.status,
        "priority": job.priority,
        "check_mode": job.check_mode,
        "forks": job.forks,
        "extra_vars": job.extra_vars,
        "target_hosts": job.target_hosts,
        "started_by": job.started_by,
        "started_at": job.started_at.isoformat() if job.started_at else None,
        "completed_at": job.completed_at.isoformat() if job.completed_at else None,
        "execution_duration": job.execution_duration,
        "cancel_requested": job.cancel_requested,
        "results": [
            {
                "id": r.id,
                "hostname": r.hostname,
                "status": r.status,
                "output": r.output,
                "error_message": r.error_message,
            }
            for r in results
        ],
    }


@router.post("/api/jobs/{job_id}/cancel")
def cancel_job(
    job_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(require_operator),
):
    job = db.query(Job).filter(Job.id == job_id).first()
    if not job:
        raise HTTPException(status_code=404, detail="Job not found")
    if user.role == "operator" and job.started_by != user.id:
        raise HTTPException(status_code=403, detail="Not authorized to cancel this job")

    now = datetime.now(timezone.utc)
    updated = (
        db.query(Job)
        .filter(Job.id == job_id, Job.status.in_(["queued", "running"]))
        .update(
            {
                "cancel_requested": True,
                "status": "cancelled",
                "completed_at": now,
                "locked_by": None,
                "locked_at": None,
            },
            synchronize_session=False,
        )
    )
    if updated == 0:
        db.refresh(job)
        raise HTTPException(status_code=400, detail=f"Cannot cancel job in '{job.status}' state")

    request_job_cancellation(job.id)
    create_notification(
        db,
        event_type="job_cancelled",
        title=f"Job #{job.id} Cancelled",
        message=f"Job '{job.job_name}' was cancelled by {user.username}.",
        user_id=user.id,
        job_id=job.id,
    )
    _audit(db, user.id, "JOB_CANCELLED", f"job:{job.id}", "Real cancellation requested")
    db.commit()
    db.refresh(job)
    return {"id": job.id, "status": job.status, "cancel_requested": job.cancel_requested}


@router.post("/api/jobs/{job_id}/retry", status_code=status.HTTP_201_CREATED)
def retry_job(
    job_id: int,
    payload: JobRetryRequest,
    db: Session = Depends(get_db),
    user: User = Depends(require_operator),
):
    orig = db.query(Job).filter(Job.id == job_id).first()
    if not orig:
        raise HTTPException(status_code=404, detail="Job not found")
    if user.role == "operator" and orig.started_by != user.id:
        raise HTTPException(status_code=403, detail="Not authorized to retry this job")
    if orig.status not in {"failed", "cancelled"}:
        raise HTTPException(status_code=400, detail="Only failed or cancelled jobs can be retried")

    target_hosts_str = orig.target_hosts or "all"
    if payload.failed_hosts_only:
        failed_res = (
            db.query(JobResult)
            .filter(JobResult.job_id == orig.id, JobResult.status.in_(["failed", "unreachable"]))
            .all()
        )
        if not failed_res:
            raise HTTPException(status_code=400, detail="No failed hosts found to retry")
        target_hosts_str = ",".join(dict.fromkeys(r.hostname for r in failed_res))

    pb: Optional[Playbook] = None
    hosts = []
    extra_vars_dict: Dict[str, Any] = {}
    if orig.playbook_id is not None:
        pb = db.query(Playbook).filter(Playbook.id == orig.playbook_id).first()
        if not pb:
            raise HTTPException(
                status_code=400,
                detail="Original playbook no longer exists and cannot be retried.",
            )
        if not pb.approved:
            raise HTTPException(
                status_code=403,
                detail="Original playbook is no longer approved for execution.",
            )
        extra_vars_dict = _parse_extra_vars_json(orig.extra_vars)
        hosts = resolve_target_hosts(db, target_hosts_str=target_hosts_str)
        if not hosts:
            raise HTTPException(
                status_code=400,
                detail=f"No active inventory hosts match retry targets: {target_hosts_str}",
            )

    new_job = Job(
        job_name=f"{orig.job_name} (Retry #{orig.id})",
        playbook_id=orig.playbook_id,
        status="queued",
        target_hosts=target_hosts_str,
        check_mode=orig.check_mode,
        forks=orig.forks or 5,
        extra_vars=orig.extra_vars,
        priority=orig.priority,
        parent_job_id=orig.id,
        started_by=user.id,
    )
    db.add(new_job)
    db.flush()

    create_notification(
        db,
        event_type="job_started",
        title=f"Retry Job #{new_job.id} Queued",
        message=f"Retrying '{orig.job_name}' on targets: {target_hosts_str}",
        user_id=user.id,
        job_id=new_job.id,
    )
    _audit(
        db,
        user.id,
        "JOB_RETRIED",
        f"job:{new_job.id}",
        f"parent={orig.id}, failed_only={payload.failed_hosts_only}",
    )
    db.commit()
    db.refresh(new_job)

    if pb is not None and hosts:
        dispatch_existing_playbook_job(
            db=db,
            job=new_job,
            playbook=pb,
            hosts=hosts,
            user=user,
            check_mode=new_job.check_mode,
            forks=new_job.forks,
            extra_vars=extra_vars_dict,
        )
    return {"id": new_job.id, "status": new_job.status, "target_hosts": new_job.target_hosts}


# ---------------------------------------------------------------------------
# Scheduling Engine
# ---------------------------------------------------------------------------

@router.get("/api/schedules", response_model=List[ScheduleOut])
def list_schedules(db: Session = Depends(get_db), _: User = Depends(require_viewer)):
    return db.query(Schedule).order_by(Schedule.id.desc()).all()


@router.post("/api/schedules", response_model=ScheduleOut, status_code=status.HTTP_201_CREATED)
def create_schedule(
    payload: ScheduleCreate,
    db: Session = Depends(get_db),
    user: User = Depends(require_operator),
):
    pb = db.query(Playbook).filter(Playbook.id == payload.playbook_id).first()
    if not pb or not pb.approved:
        raise HTTPException(status_code=400, detail="Playbook must exist and be approved for scheduling")

    validate_schedule_expression(payload.schedule_type, payload.schedule_expression, payload.timezone)
    _parse_extra_vars_json(payload.extra_vars)

    if payload.start_at and payload.end_at and _ensure_utc(payload.start_at) >= _ensure_utc(payload.end_at):
        raise HTTPException(status_code=400, detail="start_at must be earlier than end_at")

    if payload.maintenance_window_id is not None:
        win = (
            db.query(MaintenanceWindow)
            .filter(MaintenanceWindow.id == payload.maintenance_window_id)
            .first()
        )
        if not win:
            raise HTTPException(status_code=404, detail="Maintenance window not found")

    dup = (
        db.query(Schedule)
        .filter(
            Schedule.name == payload.name,
            Schedule.playbook_id == payload.playbook_id,
        )
        .first()
    )
    if dup:
        raise HTTPException(status_code=409, detail="Duplicate schedule name for this playbook")

    try:
        next_run = compute_next_run_utc(
            payload.schedule_type, payload.schedule_expression, payload.timezone
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))

    sched = Schedule(
        name=payload.name,
        playbook_id=payload.playbook_id,
        schedule_type=payload.schedule_type,
        schedule_expression=payload.schedule_expression,
        timezone=payload.timezone,
        target_group=payload.target_group,
        target_hosts=payload.target_hosts,
        extra_vars=payload.extra_vars,
        enabled=payload.enabled,
        start_at=payload.start_at,
        end_at=payload.end_at,
        next_run_at=next_run,
        maintenance_window_id=payload.maintenance_window_id,
        created_by=user.id,
    )
    db.add(sched)
    db.flush()
    _audit(db, user.id, "SCHEDULE_CREATED", sched.name, f"type={sched.schedule_type}, tz={sched.timezone}")
    db.commit()
    db.refresh(sched)
    return sched


@router.put("/api/schedules/{schedule_id}", response_model=ScheduleOut)
def update_schedule(
    schedule_id: int,
    payload: ScheduleUpdate,
    db: Session = Depends(get_db),
    user: User = Depends(require_operator),
):
    sched = db.query(Schedule).filter(Schedule.id == schedule_id).first()
    if not sched:
        raise HTTPException(status_code=404, detail="Schedule not found")

    new_type = payload.schedule_type if payload.schedule_type is not None else sched.schedule_type
    new_expr = (
        payload.schedule_expression
        if payload.schedule_expression is not None
        else sched.schedule_expression
    )
    new_tz = payload.timezone if payload.timezone is not None else sched.timezone

    validate_schedule_expression(new_type, new_expr, new_tz)
    if payload.extra_vars is not None:
        _parse_extra_vars_json(payload.extra_vars)

    new_start = payload.start_at if payload.start_at is not None else sched.start_at
    new_end = payload.end_at if payload.end_at is not None else sched.end_at
    if new_start and new_end and _ensure_utc(new_start) >= _ensure_utc(new_end):
        raise HTTPException(status_code=400, detail="start_at must be earlier than end_at")

    if payload.maintenance_window_id is not None:
        win = (
            db.query(MaintenanceWindow)
            .filter(MaintenanceWindow.id == payload.maintenance_window_id)
            .first()
        )
        if not win:
            raise HTTPException(status_code=404, detail="Maintenance window not found")

    if payload.name is not None and payload.name != sched.name:
        dup = (
            db.query(Schedule)
            .filter(
                Schedule.name == payload.name,
                Schedule.playbook_id == sched.playbook_id,
                Schedule.id != sched.id,
            )
            .first()
        )
        if dup:
            raise HTTPException(status_code=409, detail="Duplicate schedule name for this playbook")
        sched.name = payload.name

    sched.schedule_type = new_type
    sched.schedule_expression = new_expr
    sched.timezone = new_tz
    if payload.target_group is not None:
        sched.target_group = payload.target_group
    if payload.target_hosts is not None:
        sched.target_hosts = payload.target_hosts
    if payload.extra_vars is not None:
        sched.extra_vars = payload.extra_vars
    if payload.enabled is not None:
        sched.enabled = payload.enabled
    if payload.start_at is not None:
        sched.start_at = payload.start_at
    if payload.end_at is not None:
        sched.end_at = payload.end_at
    if payload.maintenance_window_id is not None:
        sched.maintenance_window_id = payload.maintenance_window_id

    try:
        sched.next_run_at = compute_next_run_utc(new_type, new_expr, new_tz)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))

    _audit(db, user.id, "SCHEDULE_UPDATED", sched.name, f"type={sched.schedule_type}, tz={sched.timezone}")
    db.commit()
    db.refresh(sched)
    return sched


@router.post("/api/schedules/{schedule_id}/toggle", response_model=ScheduleOut)
def toggle_schedule(
    schedule_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(require_operator),
):
    sched = db.query(Schedule).filter(Schedule.id == schedule_id).first()
    if not sched:
        raise HTTPException(status_code=404, detail="Schedule not found")
    sched.enabled = not sched.enabled
    if sched.enabled:
        now = datetime.now(timezone.utc)
        next_dt = _ensure_utc(sched.next_run_at)
        if next_dt is None or next_dt <= now:
            if sched.schedule_type == "once":
                raise HTTPException(
                    status_code=400,
                    detail="Cannot re-enable an expired one-time schedule. Update its date first.",
                )
            try:
                sched.next_run_at = compute_next_run_utc(
                    sched.schedule_type, sched.schedule_expression, sched.timezone, now
                )
            except ValueError as exc:
                raise HTTPException(status_code=400, detail=str(exc))

    _audit(db, user.id, "SCHEDULE_TOGGLED", sched.name, f"enabled={sched.enabled}")
    db.commit()
    db.refresh(sched)
    return sched


@router.delete("/api/schedules/{schedule_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_schedule(
    schedule_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(require_admin),
):
    sched = db.query(Schedule).filter(Schedule.id == schedule_id).first()
    if not sched:
        raise HTTPException(status_code=404, detail="Schedule not found")
    _audit(db, user.id, "SCHEDULE_DELETED", sched.name, f"id={sched.id}")
    db.delete(sched)
    db.commit()


@router.post("/api/schedules/tick")
def evaluate_due_schedules(
    db: Session = Depends(get_db),
    user: User = Depends(require_operator),
):
    now = datetime.now(timezone.utc)
    due = (
        db.query(Schedule)
        .filter(Schedule.enabled.is_(True), Schedule.next_run_at <= now)
        .all()
    )
    triggered = []
    delayed = []
    pending_dispatches = []

    for sched in due:
        start_at = _ensure_utc(sched.start_at)
        end_at = _ensure_utc(sched.end_at)
        if start_at and now < start_at:
            delayed.append({"schedule_id": sched.id, "reason": "Before schedule start_at window"})
            continue
        if end_at and now > end_at:
            sched.enabled = False
            delayed.append({"schedule_id": sched.id, "reason": "Schedule end_at window has expired"})
            create_notification(
                db,
                event_type="schedule_missed",
                title=f"Schedule '{sched.name}' Expired",
                message="Schedule disabled because end_at window has passed.",
                user_id=sched.created_by,
            )
            continue

        if not is_within_maintenance_window(db, sched.maintenance_window_id, now):
            delayed.append({"schedule_id": sched.id, "reason": "Outside approved maintenance window"})
            create_notification(
                db,
                event_type="schedule_missed",
                title=f"Schedule '{sched.name}' Delayed",
                message="Execution delayed: outside approved maintenance window.",
                user_id=sched.created_by,
            )
            continue

        pb = db.query(Playbook).filter(Playbook.id == sched.playbook_id).first()
        if not pb or not pb.approved:
            delayed.append({"schedule_id": sched.id, "reason": "Playbook missing or not approved"})
            create_notification(
                db,
                event_type="schedule_missed",
                title=f"Schedule '{sched.name}' Skipped",
                message="Assigned playbook is missing or no longer approved.",
                user_id=sched.created_by,
            )
            continue

        try:
            extra_vars_dict = _parse_extra_vars_json(sched.extra_vars)
        except HTTPException as exc:
            delayed.append({"schedule_id": sched.id, "reason": str(exc.detail)})
            continue

        hosts = resolve_target_hosts(
            db,
            target_hosts_str=sched.target_hosts,
            target_group_str=sched.target_group,
        )
        if not hosts:
            delayed.append({"schedule_id": sched.id, "reason": "No active inventory hosts matched target"})
            create_notification(
                db,
                event_type="schedule_missed",
                title=f"Schedule '{sched.name}' Skipped",
                message="No active inventory hosts matched the configured targets.",
                user_id=sched.created_by,
            )
            continue

        owner = (
            db.query(User).filter(User.id == sched.created_by).first()
            if sched.created_by
            else user
        ) or user

        original_next_run = sched.next_run_at
        if sched.schedule_type == "once":
            claim_values = {"enabled": False, "last_run_at": now}
        else:
            next_run = compute_next_run_utc(
                sched.schedule_type, sched.schedule_expression, sched.timezone, now
            )
            claim_values = {"next_run_at": next_run, "last_run_at": now}

        # Atomically claim this schedule occurrence to prevent duplicate concurrent dispatch.
        claimed = (
            db.query(Schedule)
            .filter(
                Schedule.id == sched.id,
                Schedule.enabled.is_(True),
                Schedule.next_run_at == original_next_run,
            )
            .update(claim_values, synchronize_session=False)
        )
        if claimed == 0:
            continue

        job = Job(
            job_name=f"Scheduled: {sched.name}",
            playbook_id=sched.playbook_id,
            status="queued",
            target_hosts=", ".join(h.hostname for h in hosts),
            check_mode=False,
            forks=5,
            extra_vars=json.dumps(extra_vars_dict) if extra_vars_dict else None,
            schedule_id=sched.id,
            started_by=owner.id,
        )
        db.add(job)
        db.flush()

        triggered.append({"schedule_id": sched.id, "job_id": job.id})
        pending_dispatches.append((job, pb, hosts, owner, extra_vars_dict))

    # Commit queued jobs and schedule updates BEFORE starting background threads.
    db.commit()
    for job, pb, hosts, owner, extra_vars_dict in pending_dispatches:
        db.refresh(job)
        dispatch_existing_playbook_job(
            db=db,
            job=job,
            playbook=pb,
            hosts=hosts,
            user=owner,
            check_mode=False,
            forks=5,
            extra_vars=extra_vars_dict,
        )

    return {"triggered": triggered, "delayed": delayed}


# ---------------------------------------------------------------------------
# Maintenance Windows & Notifications
# ---------------------------------------------------------------------------

@router.get("/api/maintenance-windows", response_model=List[MaintenanceWindowOut])
def list_maintenance_windows(db: Session = Depends(get_db), _: User = Depends(require_viewer)):
    return db.query(MaintenanceWindow).order_by(MaintenanceWindow.id.desc()).all()


@router.post("/api/maintenance-windows", response_model=MaintenanceWindowOut, status_code=status.HTTP_201_CREATED)
def create_maintenance_window(
    payload: MaintenanceWindowCreate,
    db: Session = Depends(get_db),
    admin: User = Depends(require_admin),
):
    if db.query(MaintenanceWindow).filter(MaintenanceWindow.name == payload.name).first():
        raise HTTPException(status_code=409, detail="Maintenance window name already exists")
    win = MaintenanceWindow(**payload.model_dump(), created_by=admin.id)
    db.add(win)
    db.flush()
    _audit(db, admin.id, "MAINTENANCE_WINDOW_CREATED", win.name, f"hours={win.start_hour_utc}-{win.end_hour_utc}")
    db.commit()
    db.refresh(win)
    return win


@router.delete("/api/maintenance-windows/{window_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_maintenance_window(
    window_id: int,
    db: Session = Depends(get_db),
    admin: User = Depends(require_admin),
):
    win = db.query(MaintenanceWindow).filter(MaintenanceWindow.id == window_id).first()
    if not win:
        raise HTTPException(status_code=404, detail="Maintenance window not found")
    _audit(db, admin.id, "MAINTENANCE_WINDOW_DELETED", win.name, f"id={win.id}")
    db.delete(win)
    db.commit()


@router.get("/api/notifications", response_model=List[NotificationOut])
def list_notifications(
    db: Session = Depends(get_db),
    current_user: User = Depends(require_viewer),
):
    q = db.query(Notification)
    if current_user.role != "administrator":
        q = q.filter((Notification.user_id == current_user.id) | (Notification.user_id.is_(None)))
    return q.order_by(Notification.id.desc()).limit(50).all()


@router.post("/api/notifications/{notif_id}/read", response_model=NotificationOut)
def mark_notification_read(
    notif_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_viewer),
):
    notif = db.query(Notification).filter(Notification.id == notif_id).first()
    if not notif:
        raise HTTPException(status_code=404, detail="Notification not found")
    if (
        current_user.role != "administrator"
        and notif.user_id is not None
        and notif.user_id != current_user.id
    ):
        raise HTTPException(status_code=403, detail="Not authorized to modify this notification")
    notif.is_read = True
    db.commit()
    db.refresh(notif)
    return notif
