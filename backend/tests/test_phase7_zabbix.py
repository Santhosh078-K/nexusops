from unittest.mock import AsyncMock, patch

import pytest
from fastapi.testclient import TestClient

from app.core.database import SessionLocal
from app.core.init_db import init_db
from app.core.security import create_access_token, get_password_hash
from app.main import app
from app.models.models import Playbook, User, ZabbixHostMapping, ZabbixProblem


@pytest.fixture(scope="module")
def client():
    db = SessionLocal()
    try:
        init_db(db)
    finally:
        db.close()
    with TestClient(app) as c:
        yield c


def _get_headers(role: str = "administrator", username: str = "phase7_admin") -> dict:
    db = SessionLocal()
    try:
        user = db.query(User).filter(User.username == username).first()
        if not user:
            user = User(
                username=username,
                email=f"{username}@nexusops.local",
                password_hash=get_password_hash("Phase7@123"),
                role=role,
                is_active=True,
            )
            db.add(user)
            db.commit()
    finally:
        db.close()
    return {"Authorization": f"Bearer {create_access_token(subject=username, role=role)}"}


def test_zabbix_connection_sync_problems_and_remediation(client: TestClient):
    headers = _get_headers("administrator", "phase7_admin")

    # 1. Save Zabbix config (token encrypted)
    cfg = client.post(
        "/api/zabbix/config",
        headers=headers,
        json={
            "server_url": "https://zabbix.company.lan",
            "api_token": "zbx-secret-token-123",
            "verify_tls": True,
            "timeout_seconds": 10,
        },
    )
    assert cfg.status_code == 200
    assert "zbx-secret-token-123" not in client.get("/api/zabbix/config", headers=headers).text

    # 2. Test connection (mocked RPC)
    with patch("app.api.zabbix.zabbix_rpc_call", new_callable=AsyncMock) as mock_rpc:
        mock_rpc.side_effect = ["7.0.3", "12"]
        t_res = client.post("/api/zabbix/test", headers=headers)
        assert t_res.status_code == 200
        assert t_res.json()["connected"] is True
        assert t_res.json()["api_version"] == "7.0.3"

    # 3. Sync hosts (mocked RPC)
    db = SessionLocal()
    try:
        db.query(ZabbixHostMapping).filter(ZabbixHostMapping.zabbix_host_id == "10105").delete()
        db.query(ZabbixProblem).filter(ZabbixProblem.event_id == "99001").delete()
        pb = db.query(Playbook).filter(Playbook.approved.is_(True)).first()
        if not pb:
            pb = Playbook(
                name="disk_audit_pb",
                file_path="audits/disk_audit.yml",
                category="audits",
                os_compatibility="linux",
                approved=True,
            )
            db.add(pb)
            db.commit()
            db.refresh(pb)
        pb_id = pb.id
        db.commit()
    finally:
        db.close()

    with patch("app.api.zabbix.zabbix_rpc_call", new_callable=AsyncMock) as mock_rpc:
        mock_rpc.return_value = [{"hostid": "10105", "host": "kali-test", "name": "Kali Test", "status": "0"}]
        s_res = client.post("/api/zabbix/hosts/sync", headers=headers)
        assert s_res.status_code == 200
        assert s_res.json()["synced"] == 1

    # 4. Sync problems & acknowledge
    with patch("app.api.zabbix.zabbix_rpc_call", new_callable=AsyncMock) as mock_rpc:
        mock_rpc.return_value = [{"eventid": "99001", "hostid": "10105", "hostname": "kali-test", "name": "High disk usage on /", "severity": "4", "acknowledged": "0"}]
        p_res = client.post("/api/zabbix/problems/sync", headers=headers)
        assert p_res.status_code == 200
        assert p_res.json()["synced"] == 1

    probs = client.get("/api/zabbix/problems", headers=headers).json()
    prob_id = probs[0]["id"]

    with patch("app.api.zabbix.zabbix_rpc_call", new_callable=AsyncMock) as mock_rpc:
        mock_rpc.return_value = {"eventids": ["99001"]}
        ack_res = client.post(f"/api/zabbix/problems/{prob_id}/acknowledge", headers=headers, json={"message": "Investigating"})
        assert ack_res.status_code == 200
        assert ack_res.json()["acknowledged"] is True
        assert ack_res.json()["status"] == "problem"

    # 5. Alert-to-Automation requires explicit confirmation & prevents duplicate execution
    unconfirmed = client.post(
        f"/api/zabbix/problems/{prob_id}/remediate",
        headers=headers,
        json={"playbook_id": pb_id, "confirmed": False},
    )
    assert unconfirmed.status_code == 400

    from app.models.models import InventoryHost

    db = SessionLocal()
    try:
        kh = db.query(InventoryHost).filter(InventoryHost.hostname == "kali-test").first()
        if not kh:
            db.add(
                InventoryHost(
                    hostname="kali-test",
                    ip_address="192.168.56.10",
                    operating_system="Linux",
                    connection_type="ssh",
                    status="online",
                    is_active=True,
                )
            )
            db.commit()
        elif not kh.is_active:
            kh.is_active = True
            db.commit()
    finally:
        db.close()

    with patch("app.api.zabbix.dispatch_existing_playbook_job") as mock_enq:
        rem = client.post(
            f"/api/zabbix/problems/{prob_id}/remediate",
            headers=headers,
            json={"playbook_id": pb_id, "confirmed": True},
        )
        assert rem.status_code == 201
        mock_enq.assert_called_once()

        dup_rem = client.post(
            f"/api/zabbix/problems/{prob_id}/remediate",
            headers=headers,
            json={"playbook_id": pb_id, "confirmed": True},
        )
        assert dup_rem.status_code == 409
