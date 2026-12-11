import threading
from datetime import datetime, timezone
from typing import Any, Dict, List

from sqlalchemy.orm import Session

from app.core.database import SessionLocal
from app.models.models import InventoryHost, Job, Playbook, User
from app.services.playbook_service import execute_playbook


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
    try:
        claimed = (
            db.query(Job)
            .filter(Job.id == job_id, Job.status == "queued")
            .update({"status": "running", "started_at": datetime.now(timezone.utc)}, synchronize_session=False)
        )
        db.commit()
        if claimed == 0:
            return

        pb = db.query(Playbook).filter(Playbook.id == playbook_id).first()
        user = db.query(User).filter(User.id == user_id).first()
        hosts = db.query(InventoryHost).filter(InventoryHost.id.in_(host_ids)).all()
        if not pb or not user or not hosts:
            db.query(Job).filter(Job.id == job_id).update(
                {"status": "failed", "completed_at": datetime.now(timezone.utc)},
                synchronize_session=False,
            )
            db.commit()
            return

        # Execute via existing ansible-runner service
        exec_job, _, _ = execute_playbook(
            db=db,
            playbook=pb,
            hosts=hosts,
            user=user,
            check_mode=check_mode,
            forks=forks,
            extra_vars=extra_vars,
        )

        # Ensure a cancelled job cannot later become completed
        current = db.query(Job).filter(Job.id == job_id).first()
        if current and current.status != "cancelled":
            current.status = exec_job.status
            current.completed_at = datetime.now(timezone.utc)
            db.commit()
    except Exception:
        db.rollback()
        current = db.query(Job).filter(Job.id == job_id).first()
        if current and current.status != "cancelled":
            current.status = "failed"
            current.completed_at = datetime.now(timezone.utc)
            db.commit()
    finally:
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
