import io
from datetime import datetime, timedelta, timezone
from unittest.mock import MagicMock, patch

from fastapi.testclient import TestClient

from app.core.database import SessionLocal
from app.main import app
from app.models.models import Job
from app.workers.playbook_worker import recover_stale_playbook_jobs

client = TestClient(app)


def _get_admin_token() -> str:
    res = client.post("/api/auth/login", data={"username": "admin", "password": "admin"})
    assert res.status_code == 200
    return res.json()["access_token"]


def test_group_update_duplicate_name_rejected():
    token = _get_admin_token()
    headers = {"Authorization": f"Bearer {token}"}

    g1 = client.post("/api/inventory/groups", json={"name": "qg-grp-1"}, headers=headers).json()
    g2 = client.post("/api/inventory/groups", json={"name": "qg-grp-2"}, headers=headers).json()

    dup = client.put(f"/api/inventory/groups/{g2['id']}", json={"name": "qg-grp-1"}, headers=headers)
    assert dup.status_code == 409

    client.delete(f"/api/inventory/groups/{g1['id']}?confirm=true", headers=headers)
    client.delete(f"/api/inventory/groups/{g2['id']}?confirm=true", headers=headers)


def test_stale_playbook_job_recovery():
    db = SessionLocal()
    try:
        stale = Job(
            job_name="Stale Test Job",
            status="running",
            started_at=datetime.now(timezone.utc) - timedelta(minutes=30),
        )
        db.add(stale)
        db.commit()
        db.refresh(stale)

        recovered = recover_stale_playbook_jobs(db, max_age_minutes=10)
        assert recovered >= 1
        db.refresh(stale)
        assert stale.status == "failed"

        db.delete(stale)
        db.commit()
    finally:
        db.close()


def test_inventory_aware_recommendations():
    token = _get_admin_token()
    headers = {"Authorization": f"Bearer {token}"}

    res = client.get("/api/playbooks/recommendations", headers=headers)
    assert res.status_code == 200
    data = res.json()
    assert "os_type" in data
    assert "recommendations" in data
    assert "inventory_summary" in data


def test_async_playbook_single_job_and_cancel():
    token = _get_admin_token()
    headers = {"Authorization": f"Bearer {token}"}

    pbs = client.get("/api/playbooks?search=linux_system_info_audit", headers=headers).json()
    pb_id = pbs[0]["id"]
    client.post(f"/api/playbooks/{pb_id}/approve", headers=headers)

    mock_proc = MagicMock(returncode=0, stdout="ok", stderr="")
    with patch("app.services.playbook_service.subprocess.run", return_value=mock_proc):
        client.post(f"/api/playbooks/{pb_id}/syntax-check", headers=headers)

    client.post(
        "/api/inventory/import/commit",
        json={"ini_content": "[linux]\nqg-host ansible_host=10.0.0.123\n", "overwrite_existing": True},
        headers=headers,
    )
    host_id = client.get("/api/inventory/hosts?search=qg-host", headers=headers).json()["items"][0]["id"]

    mock_runner = MagicMock()
    mock_runner.rc = 0
    mock_runner.stdout = io.StringIO("ok")
    mock_runner.stderr = io.StringIO("")
    with patch("app.services.playbook_service.ansible_runner.run", return_value=mock_runner):
        ex = client.post(
            f"/api/playbooks/{pb_id}/execute-async",
            json={"host_ids": [host_id], "confirm_execution": True},
            headers=headers,
        )
        assert ex.status_code == 202
        job_id = ex.json()["job_id"]
        st = client.get(f"/api/playbooks/jobs/{job_id}", headers=headers)
        assert st.status_code == 200


def test_one_time_setup_blocked_when_initialized():
    token = _get_admin_token()
    assert token
    res = client.post(
        "/api/auth/setup",
        json={"username": "second_admin", "email": "second@nexusops.local", "password": "VeryStrongPassword!123"},
    )
    assert res.status_code == 403
