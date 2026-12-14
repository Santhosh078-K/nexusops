from datetime import datetime, timezone
import pytest
from fastapi.testclient import TestClient

from app.core.database import SessionLocal
from app.core.init_db import init_db
from app.core.security import create_access_token, get_password_hash
from app.main import app
from app.models.models import AuditLog, Job, JobResult, User


@pytest.fixture(scope="module")
def client():
    db = SessionLocal()
    try:
        init_db(db)
    finally:
        db.close()
    with TestClient(app) as c:
        yield c


def _get_headers(role: str = "administrator", username: str = "report_admin") -> dict:
    db = SessionLocal()
    try:
        user = db.query(User).filter(User.username == username).first()
        if not user:
            user = User(
                username=username,
                email=f"{username}@nexusops.local",
                password_hash=get_password_hash("ReportTest@123"),
                role=role,
                is_active=True,
            )
            db.add(user)
            db.commit()
    finally:
        db.close()
    token = create_access_token(subject=username, role=role)
    return {"Authorization": f"Bearer {token}"}


def test_reports_rbac_and_empty_exports(client: TestClient):
    # Unauthenticated blocked
    assert client.get("/api/reports/executions").status_code == 401
    assert client.get("/api/reports/executions/export/csv").status_code == 401

    headers = _get_headers("viewer", "report_viewer")
    res = client.get("/api/reports/executions", headers=headers)
    assert res.status_code == 200
    assert "summary" in res.json()

    pdf_empty = client.get("/api/reports/executions/export/pdf", headers=headers)
    assert pdf_empty.status_code == 200
    assert pdf_empty.content.startswith(b"%PDF")


def test_csv_pdf_generation_redaction_and_audit(client: TestClient):
    headers = _get_headers("administrator", "report_admin")

    db = SessionLocal()
    try:
        job = Job(
            job_name="test-audit-report-job",
            status="failed",
            target_hosts="kali-test",
            started_at=datetime.now(timezone.utc),
            completed_at=datetime.now(timezone.utc),
            execution_duration=2.5,
        )
        db.add(job)
        db.flush()
        db.add(
            JobResult(
                job_id=job.id,
                hostname="kali-test",
                status="failed",
                error_message="Connection failed: password=SuperSecretValue123",
            )
        )
        db.commit()
        job_id = job.id
    finally:
        db.close()

    # CSV export with secret redaction
    csv_res = client.get("/api/reports/executions/export/csv?status=failed", headers=headers)
    assert csv_res.status_code == 200
    csv_text = csv_res.content.decode("utf-8-sig")
    assert "Execution ID" in csv_text
    assert "SuperSecretValue123" not in csv_text
    assert "[REDACTED]" in csv_text

    # Single execution PDF
    pdf_res = client.get(f"/api/reports/executions/{job_id}/pdf", headers=headers)
    assert pdf_res.status_code == 200
    assert pdf_res.content.startswith(b"%PDF")

    # Audit log recorded
    db = SessionLocal()
    try:
        logs = db.query(AuditLog).filter(AuditLog.action.in_(["REPORT_EXPORTED_CSV", "REPORT_EXPORTED_PDF"])).all()
        assert len(logs) >= 2
        db.query(Job).filter(Job.id == job_id).delete()
        db.commit()
    finally:
        db.close()
