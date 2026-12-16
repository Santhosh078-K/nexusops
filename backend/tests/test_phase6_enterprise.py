from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient

from app.core.database import SessionLocal
from app.core.init_db import init_db
from app.core.security import create_access_token, get_password_hash
from app.main import app
from app.models.models import EncryptedSecret, RoleDefinition, User, UserSession
from app.services.enterprise_service import decrypt_secret


@pytest.fixture(scope="module")
def client():
    db = SessionLocal()
    try:
        init_db(db)
    finally:
        db.close()
    with TestClient(app) as c:
        yield c


def _get_headers(role: str = "administrator", username: str = "phase6_admin") -> tuple[dict, int]:
    db = SessionLocal()
    try:
        user = db.query(User).filter(User.username == username).first()
        if not user:
            user = User(
                username=username,
                email=f"{username}@nexusops.local",
                password_hash=get_password_hash("Phase6@123"),
                role=role,
                is_active=True,
            )
            db.add(user)
            db.commit()
            db.refresh(user)
        uid = user.id
    finally:
        db.close()
    return {"Authorization": f"Bearer {create_access_token(subject=username, role=role)}"}, uid


def test_custom_roles_secrets_and_backups(client: TestClient):
    headers, _ = _get_headers("administrator", "phase6_admin")

    # Custom role
    db = SessionLocal()
    try:
        db.query(RoleDefinition).filter(RoleDefinition.name == "auditor_custom").delete()
        db.query(EncryptedSecret).filter(EncryptedSecret.name == "phase6_api_key").delete()
        db.commit()
    finally:
        db.close()

    r_res = client.post(
        "/api/roles",
        headers=headers,
        json={"name": "auditor_custom", "permissions": ["audit:read", "reports:read"]},
    )
    assert r_res.status_code == 201

    # Secret encryption & never exposed in GET
    s_res = client.post(
        "/api/secrets",
        headers=headers,
        json={"name": "phase6_api_key", "secret_type": "api_token", "value": "TopSecretToken999"},
    )
    assert s_res.status_code == 201
    list_res = client.get("/api/secrets", headers=headers)
    assert "TopSecretToken999" not in list_res.text

    db = SessionLocal()
    try:
        sec = db.query(EncryptedSecret).filter(EncryptedSecret.name == "phase6_api_key").first()
        assert sec is not None
        assert decrypt_secret(sec.encrypted_value) == "TopSecretToken999"
    finally:
        db.close()

    # Backup creation & checksum validation
    b_res = client.post("/api/backups", headers=headers)
    assert b_res.status_code == 201
    b_id = b_res.json()["id"]
    v_res = client.post(f"/api/backups/{b_id}/validate", headers=headers)
    assert v_res.status_code == 200
    assert v_res.json()["valid"] is True


def test_approval_separation_of_duties_and_session_revocation(client: TestClient):
    admin_headers, admin_id = _get_headers("administrator", "phase6_admin")
    op_headers, op_id = _get_headers("operator", "phase6_op")

    # Admin requests approval, cannot approve own request
    req = client.post(
        "/api/approvals",
        headers=admin_headers,
        json={"request_type": "destructive_playbook", "target_name": "reboot_all.yml"},
    )
    assert req.status_code == 201
    req_id = req.json()["id"]

    self_approve = client.post(
        f"/api/approvals/{req_id}/decide",
        headers=admin_headers,
        json={"decision": "approved"},
    )
    assert self_approve.status_code == 403

    # Operator requests, admin approves
    op_req = client.post(
        "/api/approvals",
        headers=op_headers,
        json={"request_type": "software_deploy", "target_name": "7zip.msi"},
    )
    assert op_req.status_code == 201
    op_req_id = op_req.json()["id"]
    dec = client.post(
        f"/api/approvals/{op_req_id}/decide",
        headers=admin_headers,
        json={"decision": "approved", "reason": "Change ticket #101"},
    )
    assert dec.status_code == 200
    assert dec.json()["status"] == "approved"

    # Session revocation
    db = SessionLocal()
    try:
        sess = UserSession(
            user_id=op_id,
            jti=f"jti-{datetime.now(timezone.utc).timestamp()}",
            expires_at=datetime.now(timezone.utc) + timedelta(hours=1),
        )
        db.add(sess)
        db.commit()
        db.refresh(sess)
        sess_id = sess.id
    finally:
        db.close()

    rev = client.post(f"/api/sessions/{sess_id}/revoke", headers=admin_headers)
    assert rev.status_code == 200
    assert rev.json()["is_revoked"] is True
