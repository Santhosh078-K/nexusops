import json
import threading
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional

from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.database import SessionLocal
from app.core.worker_id import (
    LeaseHeartbeat,
    build_job_lock_owner,
    is_owned_by_worker,
)
from app.models.models import InventoryGroup, InventoryHost, Job, JobResult, Playbook, User
from app.services.playbook_service import execute_playbook

_cancel_events: Dict[int, threading.Event] = {}
_events_lock = threading.Lock()


def request_job_cancellation(job_id: int) -> None:
    with _events_lock:
        ev = _cancel_events.get(job_id)
        if ev:
            ev.set()


def _as_utc(dt: datetime | None) -> datetime | None:
    if dt is None:
        return None
    return dt if dt.tzinfo is not None else dt.replace(tzinfo=timezone.utc)


def recover_stale_playbook_jobs(
    db: Session,
    max_age_minutes: int | None = None,
    recover_all_inflight: bool = False,
    worker_owner: str | None = None,
) -> int:
    """Recover abandoned playbook jobs using worker ownership and lease expiration.

    Never marks another worker's actively leased job as failed while its lease is fresh.
    """
    now = datetime.now(timezone.utc)
    if max_age_minutes is None:
        max_age_minutes = get_settings().JOB_STALE_TIMEOUT_MINUTES
    cutoff = now - timedelta(minutes=max_age_minutes)
    candidates = db.query(Job).filter(Job.status.in_(["queued", "running"])).all()
    recovered = 0
    for job in candidates:
        lease_ts = _as_utc(job.locked_at) or _as_utc(job.started_at)
        owned_by_us = is_owned_by_worker(job.locked_by, worker_owner)
        unowned = job.locked_by is None
        lease_expired = lease_ts is not None and lease_ts < cutoff

        should_recover = False
        reason = "Recovered stale playbook job after worker lease timeout."
        if recover_all_inflight:
            if owned_by_us:
                should_recover = True
                reason = f"Recovered orphaned playbook job owned by restarted worker ({worker_owner})."
            elif lease_expired:
                should_recover = True
                reason = "Recovered expired playbook job after worker restart."
            elif unowned and job.status == "queued" and job.started_at is None:
                # Only recover unowned queued jobs that are not locked by any active worker.
                should_recover = False
        else:
            if job.status == "running" and lease_expired:
                should_recover = True
                reason = "Recovered stale playbook job after worker lease timeout."

        if should_recover:
            job.status = "failed"
            job.completed_at = now
            job.locked_by = None
            job.locked_at = None
            if not job.results:
                db.add(
                    JobResult(
                        job_id=job.id,
                        hostname="system",
                        status="failed",
                        error_message=reason,
                    )
                )
            recovered += 1
    if recovered:
        db.commit()
    return recovered


def resolve_target_hosts(
    db: Session,
    target_hosts_str: Optional[str] = None,
    target_group_str: Optional[str] = None,
) -> List[InventoryHost]:
    """Resolve comma-separated hostnames, group name, or 'all' to active inventory hosts."""
    hosts_by_id: Dict[int, InventoryHost] = {}
    raw_hosts = (target_hosts_str or "").strip()
    raw_group = (target_group_str or "").strip()

    if raw_group:
        if raw_group.lower() == "all":
            for h in db.query(InventoryHost).filter(InventoryHost.is_active.is_(True)).all():
                hosts_by_id[h.id] = h
        else:
            grp = db.query(InventoryGroup).filter(InventoryGroup.name == raw_group).first()
            if grp:
                for h in (
                    db.query(InventoryHost)
                    .filter(
                        InventoryHost.inventory_group_id == grp.id,
                        InventoryHost.is_active.is_(True),
                    )
                    .all()
                ):
                    hosts_by_id[h.id] = h

    if raw_hosts:
        if raw_hosts.lower() == "all":
            for h in db.query(InventoryHost).filter(InventoryHost.is_active.is_(True)).all():
                hosts_by_id[h.id] = h
        else:
            names = [n.strip() for n in raw_hosts.split(",") if n.strip()]
            if names:
                for h in (
                    db.query(InventoryHost)
                    .filter(InventoryHost.hostname.in_(names), InventoryHost.is_active.is_(True))
                    .all()
                ):
                    hosts_by_id[h.id] = h
                # Also match group name if a single group label was stored in target_hosts
                if len(names) == 1 and not hosts_by_id:
                    grp = db.query(InventoryGroup).filter(InventoryGroup.name == names[0]).first()
                    if grp:
                        for h in (
                            db.query(InventoryHost)
                            .filter(
                                InventoryHost.inventory_group_id == grp.id,
                                InventoryHost.is_active.is_(True),
                            )
                            .all()
                        ):
                            hosts_by_id[h.id] = h

    if not raw_hosts and not raw_group:
        for h in db.query(InventoryHost).filter(InventoryHost.is_active.is_(True)).all():
            hosts_by_id[h.id] = h

    return list(hosts_by_id.values())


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
    registered_cancel = False
    worker_id = build_job_lock_owner("playbook")
    try:
        now = datetime.now(timezone.utc)
        claimed = (
            db.query(Job)
            .filter(Job.id == job_id, Job.status == "queued", Job.locked_by.is_(None))
            .update(
                {
                    "status": "running",
                    "started_at": now,
                    "locked_by": worker_id,
                    "locked_at": now,
                },
                synchronize_session=False,
            )
        )
        db.commit()
        if claimed == 0:
            return

        with _events_lock:
            _cancel_events[job_id] = cancel_ev
            registered_cancel = True

        job = db.query(Job).filter(Job.id == job_id).first()
        pb = db.query(Playbook).filter(Playbook.id == playbook_id).first()
        user = db.query(User).filter(User.id == user_id).first()
        hosts = (
            db.query(InventoryHost)
            .filter(InventoryHost.id.in_(host_ids), InventoryHost.is_active.is_(True))
            .all()
        )
        if not job or not pb or not user or not hosts:
            if job and job.status != "cancelled" and job.locked_by == worker_id:
                job.status = "failed"
                job.completed_at = datetime.now(timezone.utc)
                db.commit()
            return

        with LeaseHeartbeat(Job, job_id, worker_id, interval_seconds=30.0):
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
        current = (
            db.query(Job)
            .filter(
                Job.id == job_id,
                Job.locked_by == worker_id,
                Job.status != "cancelled",
            )
            .first()
        )
        if current:
            current.status = "failed"
            current.completed_at = datetime.now(timezone.utc)
            db.commit()
    finally:
        try:
            db.query(Job).filter(Job.id == job_id, Job.locked_by == worker_id).update(
                {"locked_by": None, "locked_at": None}, synchronize_session=False
            )
            db.commit()
        except Exception:
            db.rollback()
        if registered_cancel:
            with _events_lock:
                if _cancel_events.get(job_id) is cancel_ev:
                    _cancel_events.pop(job_id, None)
        db.close()


def dispatch_existing_playbook_job(
    db: Session,
    job: Job,
    playbook: Playbook,
    hosts: List[InventoryHost],
    user: User,
    check_mode: bool = False,
    forks: int = 5,
    extra_vars: Optional[Dict[str, Any]] = None,
) -> Job:
    """Dispatch an already-persisted queued Job on a background worker thread."""
    recover_stale_playbook_jobs(db)
    clean_vars = extra_vars if isinstance(extra_vars, dict) else {}
    t = threading.Thread(
        target=run_playbook_job_async,
        args=(
            job.id,
            playbook.id,
            [h.id for h in hosts],
            user.id,
            check_mode,
            forks,
            clean_vars,
        ),
        daemon=True,
    )
    t.start()
    return job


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
        forks=forks,
        extra_vars=json.dumps(extra_vars) if extra_vars else None,
        started_by=user.id,
    )
    db.add(job)
    db.commit()
    db.refresh(job)

    return dispatch_existing_playbook_job(
        db=db,
        job=job,
        playbook=playbook,
        hosts=hosts,
        user=user,
        check_mode=check_mode,
        forks=forks,
        extra_vars=extra_vars,
    )
