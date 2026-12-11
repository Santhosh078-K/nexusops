import threading
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List

from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.database import SessionLocal
from app.models.models import InventoryHost, Job, Playbook, User
from app.services.playbook_service import execute_playbook

_cancel_events: Dict[int, threading.Event] = {}
_events_lock = threading.Lock()


def request_job_cancellation(job_id: int) -> None:
    with _events_lock:
        ev = _cancel_events.get(job_id)
        if ev:
            ev.set()


def recover_stale_playbook_jobs(db: Session, max_age_minutes: int | None = None) -> int:
    """Mark abandoned running playbook jobs as failed after a worker restart/crash."""
    if max_age_minutes is None:
        max_age_minutes = get_settings().JOB_STALE_TIMEOUT_MINUTES
    cutoff = datetime.now(timezone.utc) - timedelta(minutes=max_age_minutes)
    stale = db.query(Job).filter(Job.status == "running", Job.started_at < cutoff).all()
    for job in stale:
        job.status = "failed"
        job.completed_at = datetime.now(timezone.utc)
    if stale:
        db.commit()
    return len(stale)


def run_playbook_job_async(
    job_id: int,
    playbook_id: int,
    host_ids: List[int],
    user_id: int,
    check_mode: bool,
    forks: int,
    extra_vars: Dict[str, Any],
) -> None:
    db: Session = SessionLocal()
    cancel_ev = threading.Event()
    with _events_lock:
        _cancel_events[job_id] = cancel_ev
    try:
        claimed = (
            db.query(Job)
            .filter(Job.id == job_id, Job.status == "queued")
            .update({"status": "running", "started_at": datetime.now(timezone.utc)}, synchronize_session=False)
        )
        db.commit()
        if claimed == 0:
            return

        job = db.query(Job).filter(Job.id == job_id).first()
        pb = db.query(Playbook).filter(Playbook.id == playbook_id).first()
        user = db.query(User).filter(User.id == user_id).first()
        hosts = db.query(InventoryHost).filter(InventoryHost.id.in_(host_ids)).all()
        if not job or not pb or not user or not hosts:
            if job and job.status != "cancelled":
                job.status = "failed"
                job.completed_at = datetime.now(timezone.utc)
                db.commit()
            return

        execute_playbook(
            db=db,
            playbook=pb,
            hosts=hosts,
            user=user,
            check_mode=check_mode,
            forks=forks,
            extra_vars=extra_vars,
            existing_job=job,
            cancel_event=cancel_ev,
        )
    except Exception:
        db.rollback()
        current = db.query(Job).filter(Job.id == job_id).first()
        if current and current.status != "cancelled":
            current.status = "failed"
            current.completed_at = datetime.now(timezone.utc)
            db.commit()
    finally:
        with _events_lock:
            _cancel_events.pop(job_id, None)
        db.close()


def enqueue_playbook_job(
    db: Session,
    playbook: Playbook,
    hosts: List[InventoryHost],
    user: User,
    check_mode: bool,
    forks: int,
    extra_vars: Dict[str, Any],
) -> Job:
    recover_stale_playbook_jobs(db)
    job = Job(
        job_name=f"Playbook: {playbook.name}",
        playbook_id=playbook.id,
        status="queued",
        target_hosts=", ".join(h.hostname for h in hosts),
        check_mode=check_mode,
        started_by=user.id,
    )
    db.add(job)
    db.commit()
    db.refresh(job)

    t = threading.Thread(
        target=run_playbook_job_async,
        args=(job.id, playbook.id, [h.id for h in hosts], user.id, check_mode, forks, extra_vars),
        daemon=True,
    )
    t.start()
    return job
