import uuid
from datetime import datetime, timezone
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient

from app.core.database import SessionLocal
from app.core.init_db import init_db
from app.core.security import create_access_token, get_password_hash
from app.main import app
from app.models.models import (
    AuditLog,
    ConnectivityCheck,
    HostEnrollment,
    InventoryChangeLog,
    InventoryGroup,
    InventoryHost,
    Playbook,
    User,
)
from app.services.playbook_service import resolve_playbook_path

VALID_PLAYBOOK_YAML = """---
- name: Sprint Test Playbook
  hosts: all
  gather_facts: false
  tasks:
    - name: Echo message
      ansible.builtin.debug:
        msg: "ok"
"""

MODIFIED_PLAYBOOK_YAML = """---
- name: Sprint Test Playbook Modified
  hosts: all
  gather_facts: false
  tasks:
    - name: Echo updated message
      ansible.builtin.debug:
        msg: "updated"
"""

INVALID_SYNTAX_YAML = """---
- name: Broken Playbook
  hosts: all
  tasks:
    - name: Invalid module invocation
      unknown_nonexistent_module_xyz:
        foo: bar
"""


@pytest.fixture(scope="module")
def client():
    db = SessionLocal()
    try:
        init_db(db)
    finally:
        db.close()
    with TestClient(app) as c:
        yield c


def _headers(role: str = "administrator", username: str = "sprint_admin") -> dict:
    db = SessionLocal()
    try:
        user = db.query(User).filter(User.username == username).first()
        if not user:
            user = User(
                username=username,
                email=f"{username}@nexusops.local",
                password_hash=get_password_hash("SprintFix@123"),
                role=role,
                is_active=True,
            )
            db.add(user)
            db.commit()
    finally:
        db.close()
    return {"Authorization": f"Bearer {create_access_token(subject=username, role=role)}"}


def _create_temp_playbook(client: TestClient, headers: dict, content: str = VALID_PLAYBOOK_YAML) -> dict:
    suffix = uuid.uuid4().hex[:8]
    name = f"sprint_pb_{suffix}"
    rel_path = f"audits/{name}.yml"
    res = client.post(
        "/api/playbooks",
        headers=headers,
        json={
            "name": name,
            "relative_path": rel_path,
            "description": "Temporary sprint test playbook",
            "category": "audits",
            "os_compatibility": "linux",
            "content": content,
            "approved": True,
        },
    )
    assert res.status_code == 201, res.text
    data = res.json()
    assert data["approved"] is False
    assert data["validation_status"] == "not_validated"
    return data


def _cleanup_playbook(client: TestClient, headers: dict, pb_id: int, pb_name: str, rel_path: str) -> None:
    resolved = resolve_playbook_path(rel_path, must_exist=False)
    if resolved.exists():
        client.delete(f"/api/playbooks/{pb_id}?confirm=true", headers=headers)
    else:
        db = SessionLocal()
        try:
            db.query(Playbook).filter(Playbook.id == pb_id).delete()
            db.commit()
        finally:
            db.close()
    db = SessionLocal()
    try:
        db.query(AuditLog).filter(AuditLog.target == pb_name).delete()
        db.commit()
    finally:
        db.close()


def test_approve_unvalidated_playbook_rejected(client: TestClient):
    headers = _headers("administrator", "sprint_admin")
    pb = _create_temp_playbook(client, headers)
    try:
        res = client.post(f"/api/playbooks/{pb['id']}/approve", headers=headers)
        assert res.status_code == 400
        assert "syntax-check" in res.json()["detail"].lower()

        detail = client.get(f"/api/playbooks/{pb['id']}", headers=headers).json()
        assert detail["approved"] is False
    finally:
        _cleanup_playbook(client, headers, pb["id"], pb["name"], pb["relative_path"])


def test_approve_syntax_invalid_playbook_rejected(client: TestClient):
    headers = _headers("administrator", "sprint_admin")
    pb = _create_temp_playbook(client, headers, content=INVALID_SYNTAX_YAML)
    try:
        with patch(
            "app.api.playbooks.run_ansible_syntax_check",
            return_value=(False, "Ansible syntax-check failed.", "", "ERROR! couldn't resolve module"),
        ):
            chk = client.post(f"/api/playbooks/{pb['id']}/syntax-check", headers=headers)
            assert chk.status_code == 200
            assert chk.json()["valid"] is False
            assert chk.json()["validation_status"] == "validation_failed"

        res = client.post(f"/api/playbooks/{pb['id']}/approve", headers=headers)
        assert res.status_code == 400
        assert "validation_failed" in res.json()["detail"]

        # Invalid YAML status is also rejected
        db = SessionLocal()
        try:
            row = db.query(Playbook).filter(Playbook.id == pb["id"]).first()
            row.validation_status = "invalid"
            db.commit()
        finally:
            db.close()

        res_inv = client.post(f"/api/playbooks/{pb['id']}/approve", headers=headers)
        assert res_inv.status_code == 400
        assert "invalid" in res_inv.json()["detail"]
    finally:
        _cleanup_playbook(client, headers, pb["id"], pb["name"], pb["relative_path"])


def test_approve_after_validation_and_reject_after_content_change_or_missing_file(client: TestClient):
    admin_headers = _headers("administrator", "sprint_admin")
    op_headers = _headers("operator", "sprint_operator")
    pb = _create_temp_playbook(client, admin_headers)
    resolved = resolve_playbook_path(pb["relative_path"], must_exist=True)
    try:
        with patch(
            "app.api.playbooks.run_ansible_syntax_check",
            return_value=(True, "Syntax check passed.", "playbook ok", ""),
        ):
            chk = client.post(f"/api/playbooks/{pb['id']}/syntax-check", headers=admin_headers)
            assert chk.status_code == 200
            assert chk.json()["validation_status"] == "valid"

        # Non-admin remains blocked
        forbidden = client.post(f"/api/playbooks/{pb['id']}/approve", headers=op_headers)
        assert forbidden.status_code == 403

        # Admin approval succeeds and writes audit log
        approved = client.post(f"/api/playbooks/{pb['id']}/approve", headers=admin_headers)
        assert approved.status_code == 200
        assert approved.json()["approved"] is True

        db = SessionLocal()
        try:
            audit = (
                db.query(AuditLog)
                .filter(AuditLog.action == "PLAYBOOK_APPROVE", AuditLog.target == pb["name"])
                .first()
            )
            assert audit is not None
        finally:
            db.close()

        # Modify file directly on disk (hash mismatch) -> reject approval
        client.post(f"/api/playbooks/{pb['id']}/reject", headers=admin_headers)
        resolved.write_text(MODIFIED_PLAYBOOK_YAML, encoding="utf-8")
        stale = client.post(f"/api/playbooks/{pb['id']}/approve", headers=admin_headers)
        assert stale.status_code == 400
        assert "changed since last validation" in stale.json()["detail"].lower()

        # Missing file on disk -> reject approval
        resolved.unlink()
        missing = client.post(f"/api/playbooks/{pb['id']}/approve", headers=admin_headers)
        assert missing.status_code == 400
        assert "cannot be verified" in missing.json()["detail"].lower()
    finally:
        _cleanup_playbook(client, admin_headers, pb["id"], pb["name"], pb["relative_path"])


def test_update_endpoint_cannot_bypass_approval_validation(client: TestClient):
    headers = _headers("administrator", "sprint_admin")
    pb = _create_temp_playbook(client, headers)
    resolved = resolve_playbook_path(pb["relative_path"], must_exist=True)
    try:
        # 1. Attempting approved=True on unvalidated playbook via PUT fails
        bypass_unval = client.put(
            f"/api/playbooks/{pb['id']}",
            headers=headers,
            json={"approved": True},
        )
        assert bypass_unval.status_code == 400

        # 2. Validate, then attempt content change + approved=True in same PUT -> fails and leaves file untouched
        with patch(
            "app.api.playbooks.run_ansible_syntax_check",
            return_value=(True, "Syntax check passed.", "ok", ""),
        ):
            chk = client.post(f"/api/playbooks/{pb['id']}/syntax-check", headers=headers)
            assert chk.json()["valid"] is True

        bypass_same_req = client.put(
            f"/api/playbooks/{pb['id']}",
            headers=headers,
            json={"content": MODIFIED_PLAYBOOK_YAML, "approved": True},
        )
        assert bypass_same_req.status_code == 400
        assert resolved.read_text(encoding="utf-8") == VALID_PLAYBOOK_YAML

        # 3. Approving via PUT when validly checked and hash matches succeeds
        ok_put = client.put(
            f"/api/playbooks/{pb['id']}",
            headers=headers,
            json={"description": "Validated and approved", "approved": True},
        )
        assert ok_put.status_code == 200
        assert ok_put.json()["approved"] is True

        # 4. Editing content resets approval & validation
        edited = client.put(
            f"/api/playbooks/{pb['id']}",
            headers=headers,
            json={"content": MODIFIED_PLAYBOOK_YAML},
        )
        assert edited.status_code == 200
        assert edited.json()["approved"] is False
        assert edited.json()["validation_status"] == "not_validated"

        # 5. Re-approving via PUT after edit without re-validation fails
        re_bypass = client.put(
            f"/api/playbooks/{pb['id']}",
            headers=headers,
            json={"approved": True},
        )
        assert re_bypass.status_code == 400

        # 6. Out-of-band file modification also blocks PUT approved=True
        with patch(
            "app.api.playbooks.run_ansible_syntax_check",
            return_value=(True, "Syntax check passed.", "ok", ""),
        ):
            assert client.post(f"/api/playbooks/{pb['id']}/syntax-check", headers=headers).json()["valid"] is True
        resolved.write_text(VALID_PLAYBOOK_YAML, encoding="utf-8")
        stale_put = client.put(
            f"/api/playbooks/{pb['id']}",
            headers=headers,
            json={"approved": True},
        )
        assert stale_put.status_code == 400
        assert "changed since last validation" in stale_put.json()["detail"].lower()
    finally:
        _cleanup_playbook(client, headers, pb["id"], pb["name"], pb["relative_path"])


def test_onboarding_reactivate_inactive_host_preserves_identity_and_history(client: TestClient):
    headers = _headers("administrator", "sprint_admin")
    suffix = uuid.uuid4().hex[:6]
    hostname = f"sprint-lin-{suffix}"
    ip_addr = "10.91.1.10"
    db = SessionLocal()
    try:
        grp = InventoryGroup(name=f"sprint-grp-{suffix}", operating_system="Linux")
        db.add(grp)
        db.flush()
        host = InventoryHost(
            hostname=hostname,
            ip_address=ip_addr,
            operating_system="Ubuntu 24.04",
            os_version="24.04",
            connection_type="ssh",
            status="offline",
            inventory_group_id=grp.id,
            ansible_port=2222,
            ansible_user="opsuser",
            host_vars='{"tier": "prod"}',
            facts_json='{"kernel": "6.8"}',
            is_active=False,
            deactivated_at=datetime.now(timezone.utc),
        )
        db.add(host)
        db.flush()
        check = ConnectivityCheck(
            host_id=host.id,
            connection_type="ssh",
            status="online",
            message="Historical check",
        )
        db.add(check)
        db.commit()
        host_id, grp_id, check_id = host.id, grp.id, check.id
    finally:
        db.close()

    try:
        # Without explicit opt-in -> actionable 409 explaining reactivation
        default_res = client.post(
            "/api/onboarding/linux",
            headers=headers,
            json={
                "hostname": hostname,
                "ip_address": ip_addr,
                "username": "opsuser",
                "password": "secret",
                "port": 2222,
            },
        )
        assert default_res.status_code == 409
        assert "reactivate_existing=true" in default_res.json()["detail"]

        # Mismatched IP -> rejected without overwriting existing config
        bad_ip = client.post(
            "/api/onboarding/linux",
            headers=headers,
            json={
                "hostname": hostname,
                "ip_address": "10.91.1.99",
                "username": "opsuser",
                "password": "secret",
                "port": 2222,
                "reactivate_existing": True,
            },
        )
        assert bad_ip.status_code == 409
        assert "will not be overwritten" in bad_ip.json()["detail"].lower()

        # Mismatched connection_type (windows winrm vs existing linux ssh) -> rejected
        bad_os = client.post(
            "/api/onboarding/windows",
            headers=headers,
            json={
                "hostname": hostname,
                "ip_address": ip_addr,
                "username": "Administrator",
                "password": "secret",
                "port": 5985,
                "reactivate_existing": True,
            },
        )
        assert bad_os.status_code == 409
        assert "connection_type" in bad_os.json()["detail"]

        # Auth failure during explicit reactivation must NOT reactivate host
        with (
            patch("app.api.onboarding_ai.test_tcp_connectivity", return_value=(True, "tcp ok")),
            patch("app.api.onboarding_ai.verify_ssh_and_install_key", return_value=(False, "auth failed")),
        ):
            fail_res = client.post(
                "/api/onboarding/linux",
                headers=headers,
                json={
                    "hostname": hostname,
                    "ip_address": ip_addr,
                    "username": "opsuser",
                    "password": "wrong",
                    "port": 2222,
                    "reactivate_existing": True,
                },
            )
            assert fail_res.status_code == 201
            assert fail_res.json()["status"] == "failed"

        db = SessionLocal()
        try:
            still_inactive = db.query(InventoryHost).filter(InventoryHost.id == host_id).first()
            assert still_inactive.is_active is False
        finally:
            db.close()

        # Successful explicit reactivation preserves ID, configuration, relationships & history
        with (
            patch("app.api.onboarding_ai.test_tcp_connectivity", return_value=(True, "tcp ok")),
            patch("app.api.onboarding_ai.verify_ssh_and_install_key", return_value=(True, "ssh key verified")),
        ):
            ok_res = client.post(
                "/api/onboarding/linux",
                headers=headers,
                json={
                    "hostname": hostname,
                    "ip_address": ip_addr,
                    "username": "opsuser",
                    "password": "secret",
                    "port": 2222,
                    "reactivate_existing": True,
                },
            )
            assert ok_res.status_code == 201
            body = ok_res.json()
            assert body["status"] == "completed"
            assert body["reactivated"] is True
            assert body["inventory_host_id"] == host_id

        db = SessionLocal()
        try:
            reactivated = db.query(InventoryHost).filter(InventoryHost.id == host_id).first()
            assert reactivated.is_active is True
            assert reactivated.deactivated_at is None
            assert reactivated.status == "online"
            assert reactivated.inventory_group_id == grp_id
            assert reactivated.ansible_port == 2222
            assert reactivated.ansible_user == "opsuser"
            assert reactivated.host_vars == '{"tier": "prod"}'
            assert reactivated.facts_json == '{"kernel": "6.8"}'
            assert reactivated.operating_system == "Ubuntu 24.04"
            assert db.query(ConnectivityCheck).filter(ConnectivityCheck.id == check_id).first() is not None
            assert (
                db.query(InventoryChangeLog)
                .filter(InventoryChangeLog.host_id == host_id, InventoryChangeLog.action == "reactivate")
                .first()
                is not None
            )
            assert (
                db.query(AuditLog)
                .filter(AuditLog.action == "LINUX_ENROLL_REACTIVATED", AuditLog.target == hostname)
                .first()
                is not None
            )
        finally:
            db.close()

        # Once active again, duplicate active hostname & duplicate active IP are rejected even with reactivate_existing=True
        dup_name = client.post(
            "/api/onboarding/linux",
            headers=headers,
            json={
                "hostname": hostname,
                "ip_address": "10.91.1.25",
                "username": "opsuser",
                "password": "secret",
                "port": 2222,
                "reactivate_existing": True,
            },
        )
        assert dup_name.status_code == 409
        assert "active host" in dup_name.json()["detail"].lower()

        dup_ip = client.post(
            "/api/onboarding/linux",
            headers=headers,
            json={
                "hostname": f"other-{suffix}",
                "ip_address": ip_addr,
                "username": "opsuser",
                "password": "secret",
                "port": 2222,
                "reactivate_existing": True,
            },
        )
        assert dup_ip.status_code == 409
        assert "active host" in dup_ip.json()["detail"].lower()
    finally:
        db = SessionLocal()
        try:
            db.query(HostEnrollment).filter(HostEnrollment.hostname == hostname).delete()
            db.query(InventoryChangeLog).filter(InventoryChangeLog.host_id == host_id).delete()
            db.query(AuditLog).filter(AuditLog.target == hostname).delete()
            db.query(InventoryHost).filter(InventoryHost.id == host_id).delete()
            db.query(InventoryGroup).filter(InventoryGroup.id == grp_id).delete()
            db.commit()
        finally:
            db.close()
