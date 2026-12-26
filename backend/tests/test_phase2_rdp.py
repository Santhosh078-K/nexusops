from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient

from app.core.database import SessionLocal
from app.core.init_db import init_db
from app.core.security import create_access_token, get_password_hash
from app.main import app
from app.models.models import InventoryHost, RdpConnectionProfile, User


@pytest.fixture(scope="module")
def client():
    db = SessionLocal()
    try:
        init_db(db)
    finally:
        db.close()
    with TestClient(app) as c:
        yield c


def _get_headers(role: str = "administrator", username: str = "phase2_rdp_admin") -> dict:
    db = SessionLocal()
    try:
        user = db.query(User).filter(User.username == username).first()
        if not user:
            user = User(
                username=username,
                email=f"{username}@nexusops.local",
                password_hash=get_password_hash("Phase2Rdp@123"),
                role=role,
                is_active=True,
            )
            db.add(user)
            db.commit()
    finally:
        db.close()
    return {"Authorization": f"Bearer {create_access_token(subject=username, role=role)}"}


def test_rdp_profile_crud_encryption_and_rbac(client: TestClient):
    admin_headers = _get_headers("administrator", "phase2_rdp_admin")
    op_headers = _get_headers("operator", "phase2_rdp_op")

    # Operator blocked
    assert client.get("/api/rdp/profiles", headers=op_headers).status_code == 403

    db = SessionLocal()
    try:
        win_host = db.query(InventoryHost).filter(InventoryHost.hostname == "win-rdp-test").first()
        if not win_host:
            win_host = InventoryHost(
                hostname="win-rdp-test",
                ip_address="192.168.100.80",
                operating_system="Windows 11",
                connection_type="winrm",
                status="online",
                is_active=True,
            )
            db.add(win_host)
            db.commit()
            db.refresh(win_host)
        else:
            win_host.is_active = True
            db.commit()
        host_id = win_host.id
        db.query(RdpConnectionProfile).filter(RdpConnectionProfile.name.like("Win11-RDP%")).delete(synchronize_session=False)
        db.commit()
    finally:
        db.close()

    # Create RDP profile with encrypted password
    res = client.post(
        "/api/rdp/profiles",
        headers=admin_headers,
        json={
            "name": "Win11-RDP",
            "host_id": host_id,
            "rdp_port": 3389,
            "username": "Administrator",
            "password": "RdpSecretPassword!99",
        },
    )
    assert res.status_code == 201
    pid = res.json()["id"]

    # Never expose password in GET
    list_res = client.get("/api/rdp/profiles", headers=admin_headers)
    assert "RdpSecretPassword!99" not in list_res.text

    # Test connectivity (mocked TCP)
    with patch("app.api.rdp.test_tcp_connectivity", return_value=(True, "TCP 3389 OK")):
        t_res = client.post(f"/api/rdp/profiles/{pid}/test", headers=admin_headers)
        assert t_res.status_code == 200
        assert t_res.json()["reachable"] is True

    # Connect RDP fails cleanly (503) when Guacamole gateway is not configured
    with patch("app.services.guacamole_service.get_settings") as mock_settings:
        mock_cfg = mock_settings.return_value
        mock_cfg.GUACAMOLE_URL = ""
        mock_cfg.GUACAMOLE_PUBLIC_URL = ""
        mock_cfg.GUACAMOLE_JSON_SECRET_KEY = ""
        c_unconf = client.post(f"/api/rdp/profiles/{pid}/connect", headers=admin_headers)
    assert c_unconf.status_code == 503

    # Connect RDP succeeds with mocked Guacamole token exchange (never placeholder URL)
    fake_guac = {
        "connection_id": f"nexusops-{pid}-test",
        "client_identifier": "bmV4dXNvcHM=",
        "client_url": "https://guac.local/#/client/bmV4dXNvcHM%3D?token=tok123",
        "expires_at": "2030-01-01T00:00:00+00:00",
    }
    with patch("app.api.rdp.create_guacamole_rdp_session", return_value=fake_guac):
        c_res = client.post(f"/api/rdp/profiles/{pid}/connect", headers=admin_headers)
    assert c_res.status_code == 200
    body = c_res.json()
    assert body["client_url"] == fake_guac["client_url"]
    assert "session_uuid" in body
    assert client.post(f"/api/rdp/sessions/{body['session_uuid']}/close", headers=admin_headers).status_code == 200

    # Cleanup
    assert client.delete(f"/api/rdp/profiles/{pid}", headers=admin_headers).status_code == 204
