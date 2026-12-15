from datetime import datetime, timezone
from typing import List, Optional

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
    acquire_job_lock,
    compute_next_run_utc,
    create_notification,
    is_within_maintenance_window,
    release_job_lock,
    validate_schedule_expression,
)
from app.workers.playbook_worker import enqueue_playbook_job, request_job_cancellation

router = APIRouter(tags=["Jobs & Scheduling"])


def _audit(db: Session, user_id: int, action: str, target: str, details: str) -> None:
    db.add(AuditLog(user_id=user_id, action=action, target=target, details=details))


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
    db: Session = Depends(get_db),
    current_user: User = Depends(require_viewer),
):
    q = db.query(Job)
    if current_user.role == "operator":
        q = q.filter(Job.started_by == current_user.id)
    if status_filter:
        q = q.filter(Job.status == status_filter)
    if playbook_id is not None:
        q = q.filter(Job.playbook_id == playbook_id)
    if host:
        q = q.filter(Job.target_hosts.ilike(f"%{host}%"))

    jobs = q.order_by(Job.priority.asc(), Job.id.desc()).limit(100).all()
    return [
        {
            "id": j.id,
            "job_name": j.job_name,
            "playbook_id": j.playbook_id,
            "status": j.status,
            "priority": j.priority,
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
    if job.status not in {"queued", "running"}:
        raise HTTPException(status_code=400, detail=f"Cannot cancel job in '{job.status}' state")

    job.cancel_requested = True
    request_job_cancellation(job.id)
    job.status = "cancelled"
    job.completed_at = datetime.now(timezone.utc)
    release_job_lock(db, job.id)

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
    if orig.status not in {"failed", "cancelled"}:
        raise HTTPException(status_code=400, detail="Only failed or cancelled jobs can be retried")

    target_hosts = orig.target_hosts or "all"
    if payload.failed_hosts_only:
        failed_res = (
            db.query(JobResult)
            .filter(JobResult.job_id == orig.id, JobResult.status.in_(["failed", "unreachable"]))
            .all()
        )
        if not failed_res:
            raise HTTPException(status_code=400, detail="No failed hosts found to retry")
        target_hosts = ",".join(r.hostname for r in failed_res)

    new_job = Job(
        job_name=f"{orig.job_name} (Retry #{orig.id})",
        playbook_id=orig.playbook_id,
        status="queued",
        target_hosts=target_hosts,
        check_mode=orig.check_mode,
        priority=orig.priority,
        parent_job_id=orig.id,
        started_by=user.id,
    )
    db.add(new_job)
    db.flush()

    if not acquire_job_lock(db, new_job.id, "api-retry-worker"):
        raise HTTPException(status_code=409, detail="Could not acquire execution lock")

    create_notification(
        db,
        event_type="job_started",
        title=f"Retry Job #{new_job.id} Queued",
        message=f"Retrying '{orig.job_name}' on targets: {target_hosts}",
        user_id=user.id,
        job_id=new_job.id,
    )
    _audit(db, user.id, "JOB_RETRIED", f"job:{new_job.id}", f"parent={orig.id}, failed_only={payload.failed_hosts_only}")
    db.commit()

    if new_job.playbook_id:
        enqueue_playbook_job(new_job.id)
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

    next_run = compute_next_run_utc(payload.schedule_type, payload.schedule_expression, payload.timezone)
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
    for sched in due:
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

        job = Job(
            job_name=f"Scheduled: {sched.name}",
            playbook_id=sched.playbook_id,
            status="queued",
            target_hosts=sched.target_hosts or sched.target_group or "all",
            schedule_id=sched.id,
            started_by=sched.created_by or user.id,
        )
        db.add(job)
        db.flush()
        sched.last_run_at = now
        sched.next_run_at = compute_next_run_utc(sched.schedule_type, sched.schedule_expression, sched.timezone, now)
        if sched.schedule_type == "once":
            sched.enabled = False
        triggered.append({"schedule_id": sched.id, "job_id": job.id})
        enqueue_playbook_job(job.id)

    db.commit()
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
    _: User = Depends(require_viewer),
):
    notif = db.query(Notification).filter(Notification.id == notif_id).first()
    if not notif:
        raise HTTPException(status_code=404, detail="Notification not found")
    notif.is_read = True
    db.commit()
    db.refresh(notif)
    return notif
