import json
import threading
from datetime import datetime, timedelta, timezone

from sqlalchemy.orm import Session

from app.core.database import SessionLocal
from app.core.worker_id import (
    LeaseHeartbeat,
    build_job_lock_owner,
    is_owned_by_worker,
)
from app.models.models import ConnectivityCheck, ConnectivityJob, InventoryHost
from app.services.connectivity import test_host_connectivity


def _as_utc(dt: datetime | None) -> datetime | None:
    if dt is None:
        return None
    return dt if dt.tzinfo is not None else dt.replace(tzinfo=timezone.utc)


def recover_stale_jobs(
    db: Session,
    max_age_minutes: int = 5,
    recover_all_inflight: bool = False,
    worker_owner: str | None = None,
) -> int:
    """Recover abandoned connectivity jobs using worker ownership and lease expiration.

    Never marks another worker's actively leased job as failed while its lease is fresh.
    """
    now = datetime.now(timezone.utc)
    cutoff = now - timedelta(minutes=max_age_minutes)
    candidates = (
        db.query(ConnectivityJob)
        .filter(ConnectivityJob.status.in_(["queued", "running"]))
        .all()
    )
    recovered = 0
    for job in candidates:
        lease_ts = _as_utc(job.locked_at) or _as_utc(job.started_at) or _as_utc(job.created_at)
        owned_by_us = is_owned_by_worker(job.locked_by, worker_owner)
        unowned = job.locked_by is None
        lease_expired = lease_ts is not None and lease_ts < cutoff

        should_recover = False
        reason = "Recovered stale/abandoned job after lease expiration."
        if recover_all_inflight:
            if owned_by_us:
                should_recover = True
                reason = f"Recovered orphaned connectivity job owned by restarted worker ({worker_owner})."
            elif lease_expired:
                should_recover = True
                reason = "Recovered expired connectivity job after worker restart."
            elif unowned and job.status == "queued" and (_as_utc(job.created_at) or now) < cutoff:
                should_recover = True
                reason = "Recovered orphaned queued connectivity job after worker restart."
        else:
            if job.status == "running" and lease_expired:
                should_recover = True
                reason = "Recovered stale/abandoned job after worker lease timeout."

        if should_recover:
            job.status = "failed"
            job.error_message = reason
            job.completed_at = now
            job.locked_by = None
            job.locked_at = None
            recovered += 1
    if recovered:
        db.commit()
    return recovered


def run_connectivity_job(job_id: int) -> None:
    """Execute a queued connectivity job in a background thread with atomic claiming."""
    db: Session = SessionLocal()
    worker_id = build_job_lock_owner("connectivity")
    try:
        now = datetime.now(timezone.utc)
        claimed = (
            db.query(ConnectivityJob)
            .filter(
                ConnectivityJob.id == job_id,
                ConnectivityJob.status == "queued",
                ConnectivityJob.locked_by.is_(None),
            )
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

        job = db.query(ConnectivityJob).filter(ConnectivityJob.id == job_id).first()
        if not job:
            return

        host = db.query(InventoryHost).filter(InventoryHost.id == job.host_id).first()
        if not host:
            db.query(ConnectivityJob).filter(
                ConnectivityJob.id == job_id,
                ConnectivityJob.locked_by == worker_id,
                ConnectivityJob.status == "running",
            ).update(
                {
                    "status": "failed",
                    "error_message": "Host not found.",
                    "completed_at": datetime.now(timezone.utc),
                    "locked_by": None,
                    "locked_at": None,
                },
                synchronize_session=False,
            )
            db.commit()
            return

        with LeaseHeartbeat(ConnectivityJob, job_id, worker_id, interval_seconds=30.0):
            result = test_host_connectivity(host)

        # Re-read status to ensure we never overwrite a cancelled job or another worker's claim.
        db.expire_all()
        job = db.query(ConnectivityJob).filter(ConnectivityJob.id == job_id).first()
        host = db.query(InventoryHost).filter(InventoryHost.id == job.host_id).first() if job else None
        if not job or not host or job.status == "cancelled" or job.locked_by != worker_id:
            return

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
            checked_by_id=job.requested_by_id,
            connection_type=host.connection_type,
            status=result["status"],
            error_type=result.get("error_type"),
            message=result.get("message"),
            latency_ms=result.get("latency_ms"),
            checked_at=result["checked_at"],
        )
        db.add(check)
        db.flush()

        job.check_id = check.id
        job.status = "successful" if result["status"] == "online" else "failed"
        if result["status"] != "online":
            job.error_message = result.get("message")
        job.completed_at = datetime.now(timezone.utc)
        job.locked_by = None
        job.locked_at = None
        db.commit()
    except Exception as exc:
        db.rollback()
        job = (
            db.query(ConnectivityJob)
            .filter(
                ConnectivityJob.id == job_id,
                ConnectivityJob.locked_by == worker_id,
                ConnectivityJob.status != "cancelled",
            )
            .first()
        )
        if job:
            job.status = "failed"
            job.error_message = f"Worker error: {str(exc)[:200]}"
            job.completed_at = datetime.now(timezone.utc)
            job.locked_by = None
            job.locked_at = None
            db.commit()
    finally:
        try:
            db.query(ConnectivityJob).filter(
                ConnectivityJob.id == job_id,
                ConnectivityJob.locked_by == worker_id,
            ).update({"locked_by": None, "locked_at": None}, synchronize_session=False)
            db.commit()
        except Exception:
            db.rollback()
        db.close()


def enqueue_connectivity_job(db: Session, host_id: int, user_id: int) -> ConnectivityJob:
    """Queue a connectivity job, preventing duplicate simultaneous runs for the same host."""
    recover_stale_jobs(db)
    active = (
        db.query(ConnectivityJob)
        .filter(
            ConnectivityJob.host_id == host_id,
            ConnectivityJob.status.in_(["queued", "running"]),
        )
        .first()
    )
    if active:
        return active

    job = ConnectivityJob(
        host_id=host_id,
        requested_by_id=user_id,
        status="queued",
    )
    db.add(job)
    db.commit()
    db.refresh(job)

    t = threading.Thread(target=run_connectivity_job, args=(job.id,), daemon=True)
    t.start()
    return job
