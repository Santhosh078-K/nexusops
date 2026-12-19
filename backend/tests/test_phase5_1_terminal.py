from unittest.mock import AsyncMock, patch

import pytest
from fastapi.testclient import TestClient

from app.core.database import SessionLocal
from app.core.init_db import init_db
from app.core.security import create_access_token, get_password_hash
from app.main import app
from app.models.models import InventoryHost, RemoteTerminalSession, SshHostFingerprint, User
from app.services.terminal_service import consume_ws_ticket, verify_known_host_fingerprint


@pytest.fixture(scope="module")
def client():
    db = SessionLocal()
    try:
        init_db(db)
    finally:
        db.close()
    with TestClient(app) as c:
        yield c


def _get_headers(role: str = "administrator", username: str = "phase5_1_admin") -> dict:
    db = SessionLocal()
    try:
        user = db.query(User).filter(User.username == username).first()
        if not user:
            user = User(
                username=username,
                email=f"{username}@nexusops.local",
                password_hash=get_password_hash("Phase51@123"),
                role=role,
                is_active=True,
            )
            db.add(user)
            db.commit()
    finally:
        db.close()
    return {"Authorization": f"Bearer {create_access_token(subject=username, role=role)}"}


def test_terminal_rbac_fingerprint_and_ws_ticket(client: TestClient):
    admin_headers = _get_headers("administrator", "phase5_1_admin")
    op_headers = _get_headers("operator", "phase5_1_op")

    # Operator blocked from terminal hosts
    assert client.get("/api/terminal/hosts", headers=op_headers).status_code == 403

    db = SessionLocal()
    try:
        host = db.query(InventoryHost).filter(InventoryHost.hostname == "term-linux-01").first()
        if not host:
            host = InventoryHost(
                hostname="term-linux-01",
                ip_address="127.0.0.1",
                operating_system="Linux",
                connection_type="ssh",
                status="online",
            )
            db.add(host)
            db.commit()
            db.refresh(host)
        host_id = host.id
        db.query(SshHostFingerprint).filter(SshHostFingerprint.host_id == host_id).delete()
        db.query(RemoteTerminalSession).filter(RemoteTerminalSession.host_id == host_id).delete()
        db.commit()
    finally:
        db.close()

    # Unverified host key blocks session creation
    unverified = client.post(
        "/api/terminal/sessions",
        headers=admin_headers,
        json={"host_id": host_id, "ssh_username": "root", "ssh_port": 22},
    )
    assert unverified.status_code == 403

    # Approve host fingerprint (mocked ssh-keyscan/asyncssh)
    with patch("app.api.terminal.fetch_ssh_fingerprint", new_callable=AsyncMock) as mock_fp:
        mock_fp.return_value = "SHA256:TestFingerprint123"
        app_res = client.post(
            f"/api/terminal/hosts/{host_id}/fingerprint/approve",
            headers=admin_headers,
            json={"port": 22},
        )
        assert app_res.status_code == 200
        assert app_res.json()["fingerprint_sha256"] == "SHA256:TestFingerprint123"

    # Mismatched fingerprint rejected
    db = SessionLocal()
    try:
        with pytest.raises(Exception):
            verify_known_host_fingerprint(db, host_id, "SHA256:WrongFingerprint")
    finally:
        db.close()

    # Create session & single-use WS ticket
    sess_res = client.post(
        "/api/terminal/sessions",
        headers=admin_headers,
        json={"host_id": host_id, "ssh_username": "root", "ssh_port": 22},
    )
    assert sess_res.status_code == 201
    s_uuid = sess_res.json()["session_uuid"]
    ticket = sess_res.json()["ws_ticket"]

    # Ticket is single-use
    assert consume_ws_ticket(ticket, s_uuid) is not None
    assert consume_ws_ticket(ticket, s_uuid) is None

    # Close session
    close_res = client.post(f"/api/terminal/sessions/{s_uuid}/close", headers=admin_headers)
    assert close_res.status_code == 200
    assert close_res.json()["status"] == "closed"
