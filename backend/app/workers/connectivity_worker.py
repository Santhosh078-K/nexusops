import json
import threading
from datetime import datetime, timedelta, timezone

from sqlalchemy.orm import Session

from app.core.database import SessionLocal
from app.models.models import ConnectivityCheck, ConnectivityJob, InventoryHost
from app.services.connectivity import test_host_connectivity


def recover_stale_jobs(
    db: Session,
    max_age_minutes: int = 5,
    recover_all_inflight: bool = False,
) -> int:
    """Mark abandoned running (and on startup, queued) jobs as failed."""
    now = datetime.now(timezone.utc)
    if recover_all_inflight:
        stale = (
            db.query(ConnectivityJob)
            .filter(ConnectivityJob.status.in_(["queued", "running"]))
            .all()
        )
        reason = "Recovered orphaned connectivity job after server restart."
    else:
        cutoff = now - timedelta(minutes=max_age_minutes)
        stale = (
            db.query(ConnectivityJob)
            .filter(ConnectivityJob.status == "running", ConnectivityJob.started_at < cutoff)
            .all()
        )
        reason = "Recovered stale/abandoned job after worker timeout."
    for job in stale:
        job.status = "failed"
        job.error_message = reason
        job.completed_at = now
    if stale:
        db.commit()
    return len(stale)


def run_connectivity_job(job_id: int) -> None:
    """Execute a queued connectivity job in a background thread with atomic claiming."""
    db: Session = SessionLocal()
    try:
        now = datetime.now(timezone.utc)
        claimed = (
            db.query(ConnectivityJob)
            .filter(ConnectivityJob.id == job_id, ConnectivityJob.status == "queued")
            .update({"status": "running", "started_at": now}, synchronize_session=False)
        )
        db.commit()
        if claimed == 0:
            return

        job = db.query(ConnectivityJob).filter(ConnectivityJob.id == job_id).first()
        if not job:
            return

        host = db.query(InventoryHost).filter(InventoryHost.id == job.host_id).first()
        if not host:
            job.status = "failed"
            job.error_message = "Host not found."
            job.completed_at = datetime.now(timezone.utc)
            db.commit()
            return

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
        db.commit()
    except Exception as exc:
        db.rollback()
        job = db.query(ConnectivityJob).filter(ConnectivityJob.id == job_id).first()
        if job:
            job.status = "failed"
            job.error_message = f"Worker error: {str(exc)[:200]}"
            job.completed_at = datetime.now(timezone.utc)
            db.commit()
    finally:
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
