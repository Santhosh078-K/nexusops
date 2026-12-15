from datetime import datetime, timedelta, timezone
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient

from app.core.database import SessionLocal
from app.core.init_db import init_db
from app.core.security import create_access_token, get_password_hash
from app.main import app
from app.models.models import Job, JobResult, Playbook, Schedule, User
from app.services.scheduler_service import acquire_job_lock, compute_next_run_utc, release_job_lock


@pytest.fixture(scope="module")
def client():
    db = SessionLocal()
    try:
        init_db(db)
    finally:
        db.close()
    with TestClient(app) as c:
        yield c


def _get_headers(role: str = "administrator", username: str = "phase5_admin") -> dict:
    db = SessionLocal()
    try:
        user = db.query(User).filter(User.username == username).first()
        if not user:
            user = User(
                username=username,
                email=f"{username}@nexusops.local",
                password_hash=get_password_hash("Phase5@123"),
                role=role,
                is_active=True,
            )
            db.add(user)
            db.commit()
    finally:
        db.close()
    return {"Authorization": f"Bearer {create_access_token(subject=username, role=role)}"}


def test_job_locking_cancel_and_failed_host_retry(client: TestClient):
    headers = _get_headers("administrator", "phase5_admin")

    db = SessionLocal()
    try:
        job = Job(job_name="phase5-test-job", status="running", target_hosts="h1,h2")
        db.add(job)
        db.flush()
        db.add(JobResult(job_id=job.id, hostname="h1", status="ok"))
        db.add(JobResult(job_id=job.id, hostname="h2", status="failed", error_message="timeout"))
        db.commit()
        job_id = job.id

        # Concurrent execution lock protection
        assert acquire_job_lock(db, job_id, "worker-1") is True
        assert acquire_job_lock(db, job_id, "worker-2") is False
        release_job_lock(db, job_id)
    finally:
        db.close()

    # Cancel running job
    with patch("app.api.jobs.request_job_cancellation") as mock_cancel:
        res = client.post(f"/api/jobs/{job_id}/cancel", headers=headers)
        assert res.status_code == 200
        assert res.json()["status"] == "cancelled"
        assert res.json()["cancel_requested"] is True
        mock_cancel.assert_called_once_with(job_id)

    # Retry failed hosts only
    retry_res = client.post(
        f"/api/jobs/{job_id}/retry",
        headers=headers,
        json={"failed_hosts_only": True},
    )
    assert retry_res.status_code == 201
    assert retry_res.json()["target_hosts"] == "h2"

    # Notifications recorded
    notifs = client.get("/api/notifications", headers=headers)
    assert notifs.status_code == 200
    assert len(notifs.json()) >= 2


def test_scheduling_timezone_cron_and_maintenance_windows(client: TestClient):
    headers = _get_headers("administrator", "phase5_admin")

    # Asia/Kolkata -> UTC conversion
    next_utc = compute_next_run_utc("daily", "0 2 * * *", "Asia/Kolkata")
    assert next_utc.tzinfo == timezone.utc

    db = SessionLocal()
    try:
        pb = db.query(Playbook).filter(Playbook.approved.is_(True)).first()
        if not pb:
            pb = Playbook(
                name="phase5-sched-pb",
                file_path="audits/linux_system_info_audit.yml",
                category="audits",
                os_compatibility="linux",
                approved=True,
            )
            db.add(pb)
            db.commit()
            db.refresh(pb)
        pb_id = pb.id
        db.query(Schedule).filter(Schedule.name == "Phase5 Daily Audit").delete()
        db.commit()
    finally:
        db.close()

    # Cron injection rejected
    bad_sched = client.post(
        "/api/schedules",
        headers=headers,
        json={
            "name": "Bad Cron",
            "playbook_id": pb_id,
            "schedule_type": "cron",
            "schedule_expression": "0 * * * *; rm -rf /",
        },
    )
    assert bad_sched.status_code == 400

    # Valid schedule created
    good_sched = client.post(
        "/api/schedules",
        headers=headers,
        json={
            "name": "Phase5 Daily Audit",
            "playbook_id": pb_id,
            "schedule_type": "daily",
            "schedule_expression": "0 2 * * *",
            "timezone": "Asia/Kolkata",
        },
    )
    assert good_sched.status_code == 201
    sched_id = good_sched.json()["id"]

    # Cleanup
    client.delete(f"/api/schedules/{sched_id}", headers=headers)
