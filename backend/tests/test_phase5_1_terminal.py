from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from fastapi.testclient import TestClient

from app.core.database import SessionLocal
from app.core.init_db import init_db
from app.core.security import create_access_token, get_password_hash
from app.main import app
from app.models.models import InventoryHost, RemoteTerminalSession, SshHostFingerprint, User
from app.services.terminal_service import PinnedHostKeyClient, consume_ws_ticket_db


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


def test_terminal_rbac_fingerprint_pinning_and_db_ticket(client: TestClient):
    admin_headers = _get_headers("administrator", "phase5_1_admin")
    op_headers = _get_headers("operator", "phase5_1_op")

    # Operator blocked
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

    # Approve initial fingerprint (requires expected_fingerprint + confirmed=True)
    with patch("app.api.terminal.fetch_ssh_fingerprint", new_callable=AsyncMock) as mock_fp:
        mock_fp.return_value = "SHA256:TestFingerprint123"
        app_res = client.post(
            f"/api/terminal/hosts/{host_id}/fingerprint/approve",
            headers=admin_headers,
            json={
                "port": 22,
                "expected_fingerprint": "SHA256:TestFingerprint123",
                "confirmed": True,
            },
        )
        assert app_res.status_code == 200

    # Silent overwrite of changed fingerprint blocked without rotate=True
    with patch("app.api.terminal.fetch_ssh_fingerprint", new_callable=AsyncMock) as mock_fp:
        mock_fp.return_value = "SHA256:ChangedFingerprint999"
        blocked = client.post(
            f"/api/terminal/hosts/{host_id}/fingerprint/approve",
            headers=admin_headers,
            json={
                "port": 22,
                "expected_fingerprint": "SHA256:ChangedFingerprint999",
                "confirmed": True,
                "rotate": False,
            },
        )
        assert blocked.status_code == 409

        rotated = client.post(
            f"/api/terminal/hosts/{host_id}/fingerprint/approve",
            headers=admin_headers,
            json={
                "port": 22,
                "expected_fingerprint": "SHA256:ChangedFingerprint999",
                "confirmed": True,
                "rotate": True,
            },
        )
        assert rotated.status_code == 200

    # Handshake pinning client test
    pinned = PinnedHostKeyClient("SHA256:ChangedFingerprint999")
    good_key = MagicMock()
    good_key.get_fingerprint.return_value = "SHA256:ChangedFingerprint999"
    bad_key = MagicMock()
    bad_key.get_fingerprint.return_value = "SHA256:EvilMITMKey"
    assert pinned.validate_host_public_key("127.0.0.1", "127.0.0.1", 22, good_key) is True
    assert pinned.validate_host_public_key("127.0.0.1", "127.0.0.1", 22, bad_key) is False

    # Create session & DB-backed single-use WS ticket
    sess_res = client.post(
        "/api/terminal/sessions",
        headers=admin_headers,
        json={"host_id": host_id, "ssh_username": "ansible", "ssh_port": 22},
    )
    assert sess_res.status_code == 201
    s_uuid = sess_res.json()["session_uuid"]
    ticket = sess_res.json()["ws_ticket"]

    db = SessionLocal()
    try:
        assert consume_ws_ticket_db(db, s_uuid, ticket) is not None
        assert consume_ws_ticket_db(db, s_uuid, ticket) is None  # Replay blocked
    finally:
        db.close()

    close_res = client.post(f"/api/terminal/sessions/{s_uuid}/close", headers=admin_headers)
    assert close_res.status_code == 200


def test_phase5_2_profiles_sftp_tunnels_and_winrm_rbac(client: TestClient):
    admin_headers = _get_headers("administrator", "phase5_1_admin")
    op_headers = _get_headers("operator", "phase5_1_op")

    db = SessionLocal()
    try:
        host = db.query(InventoryHost).filter(InventoryHost.hostname == "term-linux-01").first()
        host_id = host.id
        from app.models.models import ConnectionProfile
        db.query(ConnectionProfile).filter(ConnectionProfile.name == "Test-Profile-52").delete()
        db.commit()
    finally:
        db.close()

    # Profile CRUD
    p_res = client.post(
        "/api/terminal/profiles",
        headers=admin_headers,
        json={"name": "Test-Profile-52", "host_id": host_id, "ssh_username": "ansible", "ssh_port": 22},
    )
    assert p_res.status_code == 201
    p_id = p_res.json()["id"]

    upd = client.put(
        f"/api/terminal/profiles/{p_id}",
        headers=admin_headers,
        json={"name": "Test-Profile-52", "host_id": host_id, "ssh_username": "ubuntu", "ssh_port": 2222},
    )
    assert upd.status_code == 200
    assert client.delete(f"/api/terminal/profiles/{p_id}", headers=admin_headers).status_code == 204

    # SFTP path traversal blocked
    trav = client.get(
        f"/api/terminal/sftp/{host_id}/list?path=../../etc",
        headers=admin_headers,
    )
    assert trav.status_code == 400

    # Unrestricted tunnel bind_address blocked
    bad_tun = client.post(
        "/api/terminal/tunnels/start",
        headers=admin_headers,
        json={"host_id": host_id, "tunnel_type": "local", "bind_address": "0.0.0.0", "listen_port": 9090},
    )
    assert bad_tun.status_code == 403

    # Operator blocked from WinRM execute
    win_op = client.post(
        "/api/terminal/winrm/execute",
        headers=op_headers,
        json={"host_id": host_id, "username": "Admin", "password": "pw", "command": "whoami"},
    )
    assert win_op.status_code == 403


def test_phase1_ssh_client_manager_profiles_and_credentials(client: TestClient):
    admin_headers = _get_headers("administrator", "phase5_1_admin")

    db = SessionLocal()
    try:
        host = db.query(InventoryHost).filter(InventoryHost.hostname == "term-linux-01").first()
        host_id = host.id
        from app.models.models import ConnectionProfile
        db.query(ConnectionProfile).filter(ConnectionProfile.name.like("Manager-Test%")).delete(synchronize_session=False)
        db.commit()
    finally:
        db.close()

    # Create profile (ssh_key default without key -> connect must fail closed with 400)
    res = client.post(
        "/api/terminal/profiles",
        headers=admin_headers,
        json={"name": "Manager-Test", "host_id": host_id, "ssh_username": "ansible", "ssh_port": 22},
    )
    assert res.status_code == 201
    pid = res.json()["id"]

    fail_closed = client.post(f"/api/terminal/profiles/{pid}/connect", headers=admin_headers)
    assert fail_closed.status_code == 400

    # Switch profile to password auth and store encrypted password
    upd = client.put(
        f"/api/terminal/profiles/{pid}",
        headers=admin_headers,
        json={
            "name": "Manager-Test",
            "host_id": host_id,
            "ssh_username": "ansible",
            "ssh_port": 22,
            "auth_method": "password",
        },
    )
    assert upd.status_code == 200

    # Toggle favourite
    fav = client.post(f"/api/terminal/profiles/{pid}/favorite", headers=admin_headers)
    assert fav.status_code == 200
    assert fav.json()["is_favorite"] is True

    # Store encrypted credentials & verify never exposed in GET
    cred = client.put(
        f"/api/terminal/profiles/{pid}/credentials",
        headers=admin_headers,
        json={"password": "SuperSecretSSHPassword!"},
    )
    assert cred.status_code == 200
    list_res = client.get("/api/terminal/profiles", headers=admin_headers)
    assert "SuperSecretSSHPassword!" not in list_res.text

    # Duplicate profile
    dup = client.post(f"/api/terminal/profiles/{pid}/duplicate", headers=admin_headers)
    assert dup.status_code == 201
    dup_id = dup.json()["id"]

    # Connect using saved password profile
    conn_res = client.post(f"/api/terminal/profiles/{pid}/connect", headers=admin_headers)
    assert conn_res.status_code == 201
    assert "ws_ticket" in conn_res.json()

    # Cleanup
    client.post(f"/api/terminal/sessions/{conn_res.json()['session_uuid']}/close", headers=admin_headers)
    client.delete(f"/api/terminal/profiles/{dup_id}", headers=admin_headers)
    client.delete(f"/api/terminal/profiles/{pid}", headers=admin_headers)
