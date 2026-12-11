import io
import os
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.services.playbook_service import redact_secrets, resolve_playbook_path, validate_yaml_content

client = TestClient(app)


def _get_admin_token() -> str:
    res = client.post("/api/auth/login", data={"username": "admin", "password": "admin"})
    assert res.status_code == 200
    return res.json()["access_token"]


def test_playbook_discovery_and_nested_dirs():
    token = _get_admin_token()
    headers = {"Authorization": f"Bearer {token}"}

    res = client.get("/api/playbooks", headers=headers)
    assert res.status_code == 200
    names = [p["name"] for p in res.json()]
    assert "linux_system_info_audit" in names
    assert "disk_space_audit" in names

    summary = client.get("/api/playbooks/summary", headers=headers)
    assert summary.status_code == 200
    assert summary.json()["total_playbooks"] >= 4


def test_playbook_path_traversal_and_symlink_escape(tmp_path: Path):
    with pytest.raises(PermissionError):
        resolve_playbook_path("../etc/passwd.yml", must_exist=False)

    with pytest.raises(ValueError):
        resolve_playbook_path("/etc/passwd.yml", must_exist=False)

    with pytest.raises(ValueError):
        resolve_playbook_path("linux/evil.sh", must_exist=False)

    outside = tmp_path / "outside.yml"
    outside.write_text("---\n- hosts: all\n  tasks: []\n", encoding="utf-8")
    pb_root = resolve_playbook_path("audits/linux_system_info_audit.yml").parents[1]
    sym = pb_root / "escape_test.yml"
    try:
        os.symlink(outside, sym)
        with pytest.raises(PermissionError):
            resolve_playbook_path("escape_test.yml", must_exist=True)
    finally:
        if sym.is_symlink():
            sym.unlink()


def test_yaml_validation_and_secret_redaction():
    ok, _ = validate_yaml_content("---\n- name: Test\n  hosts: all\n  tasks:\n    - debug: msg=hi\n")
    assert ok is True

    bad, msg = validate_yaml_content("not: [valid: yaml")
    assert bad is False
    assert "YAML" in msg

    redacted = redact_secrets("ansible_password=SuperSecret123")
    assert "SuperSecret123" not in redacted
    assert "[REDACTED]" in redacted


def test_syntax_check_and_execution_mocked():
    token = _get_admin_token()
    headers = {"Authorization": f"Bearer {token}"}

    pbs = client.get("/api/playbooks?search=linux_system_info_audit", headers=headers).json()
    pb_id = pbs[0]["id"]

    # Stage B syntax-check mocked
    mock_proc = MagicMock()
    mock_proc.returncode = 0
    mock_proc.stdout = "playbook: audits/linux_system_info_audit.yml"
    mock_proc.stderr = ""
    with patch("app.services.playbook_service.subprocess.run", return_value=mock_proc):
        sc = client.post(f"/api/playbooks/{pb_id}/syntax-check", headers=headers)
        assert sc.status_code == 200
        assert sc.json()["valid"] is True
        assert sc.json()["validation_status"] == "valid"

    # Admin approves playbook before execution
    app_res = client.post(f"/api/playbooks/{pb_id}/approve", headers=headers)
    assert app_res.status_code == 200
    assert app_res.json()["approved"] is True

    # Ensure host exists for execution
    client.post(
        "/api/inventory/import/commit",
        json={"ini_content": "[linux]\npb-exec-host ansible_host=10.0.0.88\n", "overwrite_existing": True},
        headers=headers,
    )
    host_id = client.get("/api/inventory/hosts?search=pb-exec-host", headers=headers).json()["items"][0]["id"]

    # Requires confirmation
    no_conf = client.post(
        f"/api/playbooks/{pb_id}/execute",
        json={"host_ids": [host_id], "confirm_execution": False},
        headers=headers,
    )
    assert no_conf.status_code == 400

    # Mocked execution
    mock_runner = MagicMock()
    mock_runner.rc = 0
    mock_runner.stdout = io.StringIO("PLAY RECAP ***\npb-exec-host : ok=1\n")
    mock_runner.stderr = io.StringIO("")
    with patch("app.services.playbook_service.ansible_runner.run", return_value=mock_runner):
        ex = client.post(
            f"/api/playbooks/{pb_id}/execute",
            json={"host_ids": [host_id], "check_mode": True, "forks": 5, "confirm_execution": True},
            headers=headers,
        )
        assert ex.status_code == 200
        assert ex.json()["status"] == "completed"
        assert "pb-exec-host" in ex.json()["target_hosts"]
