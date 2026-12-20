import io
from unittest.mock import MagicMock, patch

from fastapi.testclient import TestClient

from app.main import app

client = TestClient(app)


def _get_admin_token() -> str:
    res = client.post("/api/auth/login", data={"username": "admin", "password": "admin"})
    assert res.status_code == 200
    return res.json()["access_token"]


def test_playbook_approval_and_content_hash_enforcement():
    token = _get_admin_token()
    headers = {"Authorization": f"Bearer {token}"}

    # Create playbook -> defaults to approved=False, validation_status=not_validated
    pb_res = client.post(
        "/api/playbooks",
        json={
            "name": "remediation_test_pb",
            "relative_path": "audits/remediation_test_pb.yml",
            "category": "audits",
            "os_compatibility": "linux",
            "content": "---\n- name: Test\n  hosts: all\n  tasks:\n    - debug: msg=v1\n",
            "approved": True,  # Backend must ignore and force False
        },
        headers=headers,
    )
    assert pb_res.status_code == 201
    pb_id = pb_res.json()["id"]
    assert pb_res.json()["approved"] is False

    # Ensure host exists
    client.post(
        "/api/inventory/import/commit",
        json={"ini_content": "[linux]\nrem-host ansible_host=10.20.30.40\n", "overwrite_existing": True},
        headers=headers,
    )
    host_id = client.get("/api/inventory/hosts?search=rem-host", headers=headers).json()["items"][0]["id"]

    # Unapproved -> 403
    ex1 = client.post(
        f"/api/playbooks/{pb_id}/execute",
        json={"host_ids": [host_id], "confirm_execution": True},
        headers=headers,
    )
    assert ex1.status_code == 403

    # Approve before validation -> 400 (cannot bypass syntax-check)
    app_unval = client.post(f"/api/playbooks/{pb_id}/approve", headers=headers)
    assert app_unval.status_code == 400

    # Validate (mocked) -> valid
    mock_proc = MagicMock(returncode=0, stdout="ok", stderr="")
    with patch("app.services.playbook_service.subprocess.run", return_value=mock_proc):
        sc = client.post(f"/api/playbooks/{pb_id}/syntax-check", headers=headers)
        assert sc.status_code == 200
        assert sc.json()["validation_status"] == "valid"

    # Approve after validation -> 200
    app_ok = client.post(f"/api/playbooks/{pb_id}/approve", headers=headers)
    assert app_ok.status_code == 200
    assert app_ok.json()["approved"] is True

    # Modify file directly on disk after approval -> execute rejects stale hash with 400
    from app.services.playbook_service import resolve_playbook_path
    resolved = resolve_playbook_path("audits/remediation_test_pb.yml", must_exist=True)
    resolved.write_text("---\n- name: Test\n  hosts: all\n  tasks:\n    - debug: msg=v1-drifted\n", encoding="utf-8")
    ex2 = client.post(
        f"/api/playbooks/{pb_id}/execute",
        json={"host_ids": [host_id], "confirm_execution": True},
        headers=headers,
    )
    assert ex2.status_code == 400

    # Modify content -> creates version snapshot & resets approved/validation_status
    upd = client.put(
        f"/api/playbooks/{pb_id}",
        json={"content": "---\n- name: Test\n  hosts: all\n  tasks:\n    - debug: msg=v2\n"},
        headers=headers,
    )
    assert upd.status_code == 200
    assert upd.json()["approved"] is False
    assert upd.json()["validation_status"] == "not_validated"

    # Version snapshot exists
    vers = client.get(f"/api/playbooks/{pb_id}/versions", headers=headers)
    assert vers.status_code == 200
    assert len(vers.json()) >= 1

    # Cleanup
    client.delete(f"/api/playbooks/{pb_id}?confirm=true", headers=headers)


def test_inventory_duplicate_ip_on_update_and_inactive_group_delete():
    token = _get_admin_token()
    headers = {"Authorization": f"Bearer {token}"}

    grp = client.post("/api/inventory/groups", json={"name": "rem-grp", "operating_system": "Linux"}, headers=headers)
    grp_id = grp.json()["id"]

    h1 = client.post("/api/inventory/hosts", json={"hostname": "rem-h1", "ip_address": "10.99.0.1", "inventory_group_id": grp_id}, headers=headers).json()
    h2 = client.post("/api/inventory/hosts", json={"hostname": "rem-h2", "ip_address": "10.99.0.2", "inventory_group_id": grp_id}, headers=headers).json()

    # Duplicate IP on update -> 409
    dup = client.put(f"/api/inventory/hosts/{h2['id']}", json={"ip_address": "10.99.0.1"}, headers=headers)
    assert dup.status_code == 409

    # Deactivate hosts, group delete still blocked -> 409
    client.put(f"/api/inventory/hosts/{h1['id']}", json={"is_active": False}, headers=headers)
    client.put(f"/api/inventory/hosts/{h2['id']}", json={"is_active": False}, headers=headers)
    blocked = client.delete(f"/api/inventory/groups/{grp_id}?confirm=true", headers=headers)
    assert blocked.status_code == 409

    # Cleanup
    client.post("/api/inventory/hosts/bulk-delete", json={"host_ids": [h1["id"], h2["id"]], "confirm": True}, headers=headers)
    client.delete(f"/api/inventory/groups/{grp_id}?confirm=true", headers=headers)
