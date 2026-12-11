from fastapi.testclient import TestClient

from app.main import app
from app.services.playbook_studio import detect_dangerous_tasks

client = TestClient(app)


def _get_admin_token() -> str:
    res = client.post("/api/auth/login", data={"username": "admin", "password": "admin"})
    assert res.status_code == 200
    return res.json()["access_token"]


def test_inventory_host_and_group_crud_and_export():
    token = _get_admin_token()
    headers = {"Authorization": f"Bearer {token}"}

    # Create group
    grp = client.post("/api/inventory/groups", json={"name": "exp-group", "operating_system": "Linux"}, headers=headers)
    assert grp.status_code == 201
    grp_id = grp.json()["id"]

    # Create host
    host = client.post(
        "/api/inventory/hosts",
        json={"hostname": "exp-host-01", "ip_address": "10.10.10.11", "inventory_group_id": grp_id},
        headers=headers,
    )
    assert host.status_code == 201
    host_id = host.json()["id"]

    # Duplicate hostname rejected
    dup = client.post(
        "/api/inventory/hosts",
        json={"hostname": "exp-host-01", "ip_address": "10.10.10.12"},
        headers=headers,
    )
    assert dup.status_code == 409

    # Group delete blocked while host is active
    blocked = client.delete(f"/api/inventory/groups/{grp_id}?confirm=true", headers=headers)
    assert blocked.status_code == 409

    # Export INI & YAML
    ini_exp = client.get("/api/inventory/export?format=ini", headers=headers)
    assert ini_exp.status_code == 200
    assert "exp-host-01" in ini_exp.text

    yaml_exp = client.get("/api/inventory/export?format=yaml", headers=headers)
    assert yaml_exp.status_code == 200
    assert "exp-host-01" in yaml_exp.text

    # Bulk delete host, then delete empty group
    bulk = client.post("/api/inventory/hosts/bulk-delete", json={"host_ids": [host_id], "confirm": True}, headers=headers)
    assert bulk.status_code == 200
    assert bulk.json()["deleted_count"] == 1

    del_grp = client.delete(f"/api/inventory/groups/{grp_id}?confirm=true", headers=headers)
    assert del_grp.status_code == 204


def test_playbook_studio_and_recommendations():
    token = _get_admin_token()
    headers = {"Authorization": f"Bearer {token}"}

    gen = client.post("/api/playbooks/generate", json={"prompt": "Check disk usage on Linux", "os_type": "linux"}, headers=headers)
    assert gen.status_code == 200
    assert "df -h" in gen.json()["content"]

    tpls = client.get("/api/playbooks/templates", headers=headers)
    assert tpls.status_code == 200
    assert len(tpls.json()) >= 5

    recs = client.get("/api/playbooks/recommendations?os_type=windows", headers=headers)
    assert recs.status_code == 200
    assert len(recs.json()["recommendations"]) >= 1

    warnings = detect_dangerous_tasks("  - command: rm -rf /tmp/test")
    assert len(warnings) == 1
