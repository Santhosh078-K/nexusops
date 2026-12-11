import json
import os
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest
from fastapi.testclient import TestClient

from app.core.config import get_settings
from app.main import app
from app.models.models import InventoryHost
from app.services.connectivity import _build_structured_inventory, _classify_error
from app.services.inventory_importer import load_ini_content

client = TestClient(app)


def _get_admin_token() -> str:
    res = client.post("/api/auth/login", data={"username": "admin", "password": "admin"})
    assert res.status_code == 200
    return res.json()["access_token"]


def test_path_traversal_and_file_validation(tmp_path: Path):
    approved_dir = tmp_path / "approved"
    outside_dir = tmp_path / "outside"
    approved_dir.mkdir()
    outside_dir.mkdir()

    valid_file = approved_dir / "hosts.ini"
    valid_file.write_text("[linux]\nweb1 ansible_host=10.0.0.10\n", encoding="utf-8")

    outside_file = outside_dir / "secret.txt"
    outside_file.write_text("root:x:0:0:root:/root:/bin/bash\n", encoding="utf-8")

    symlink_escape = approved_dir / "escape.ini"
    os.symlink(outside_file, symlink_escape)

    oversized = approved_dir / "big.ini"
    oversized.write_text("A" * (1048576 + 10), encoding="utf-8")

    with patch.object(get_settings(), "ALLOWED_INVENTORY_DIRS", str(approved_dir)):
        # Valid file
        src, content = load_ini_content(str(valid_file), None)
        assert src == "hosts.ini"
        assert "web1" in content

        # Path traversal
        with pytest.raises(PermissionError):
            load_ini_content(str(approved_dir / ".." / "outside" / "secret.txt"), None)

        # Outside approved directory
        with pytest.raises(PermissionError):
            load_ini_content(str(outside_file), None)

        # Symlink escape
        with pytest.raises(PermissionError):
            load_ini_content(str(symlink_escape), None)

        # Missing file
        with pytest.raises(FileNotFoundError):
            load_ini_content(str(approved_dir / "missing.ini"), None)

        # Oversized file
        with pytest.raises(ValueError):
            load_ini_content(str(oversized), None)


def test_inventory_injection_prevention():
    # Valid Linux host
    valid_linux = InventoryHost(
        hostname="kali-01",
        ip_address="192.168.56.10",
        connection_type="ssh",
        ansible_port=22,
        ansible_user="kali",
    )
    inv = _build_structured_inventory(valid_linux)
    assert inv["target"]["hosts"]["kali-01"]["ansible_host"] == "192.168.56.10"

    # Malicious hostname with newline
    bad_host = InventoryHost(
        hostname="kali-01\n[all:vars]\nansible_connection=local",
        ip_address="192.168.56.10",
        connection_type="ssh",
    )
    with pytest.raises(ValueError):
        _build_structured_inventory(bad_host)

    # Invalid IP / injection
    bad_ip = InventoryHost(
        hostname="kali-01",
        ip_address="192.168.56.10 ansible_ssh_common_args='-o ProxyCommand=id'",
        connection_type="ssh",
    )
    with pytest.raises(ValueError):
        _build_structured_inventory(bad_ip)

    # Invalid port
    bad_port = InventoryHost(
        hostname="kali-01",
        ip_address="192.168.56.10",
        connection_type="ssh",
        ansible_port=99999,
    )
    with pytest.raises(ValueError):
        _build_structured_inventory(bad_port)

    # Unexpected connection type
    bad_conn = InventoryHost(
        hostname="kali-01",
        ip_address="192.168.56.10",
        connection_type="local",
    )
    with pytest.raises(ValueError):
        _build_structured_inventory(bad_conn)

    # Malicious host_vars value
    bad_vars = InventoryHost(
        hostname="kali-01",
        ip_address="192.168.56.10",
        connection_type="ssh",
        host_vars=json.dumps({"ansible_python_interpreter": "/usr/bin/python3\nwhoami"}),
    )
    with pytest.raises(ValueError):
        _build_structured_inventory(bad_vars)


def test_ssh_host_key_verification_enabled_and_error_classification():
    settings = get_settings()
    assert settings.ANSIBLE_HOST_KEY_CHECKING is True

    err_type, msg = _classify_error("ssh", "Host key verification failed.")
    assert err_type == "host_key_error"
    assert "known_hosts" in msg

    err_type2, _ = _classify_error("ssh", "WARNING: REMOTE HOST IDENTIFICATION HAS CHANGED!")
    assert err_type2 == "host_key_error"


def test_security_headers_present():
    res = client.get("/api/health")
    assert res.status_code == 200
    assert res.headers.get("X-Content-Type-Options") == "nosniff"
    assert res.headers.get("X-Frame-Options") == "DENY"


def test_async_connectivity_job_and_safe_sync():
    token = _get_admin_token()
    headers = {"Authorization": f"Bearer {token}"}

    # Import a host
    ini = "[linux]\nsec-test-host ansible_host=192.168.56.99 ansible_user=kali\n"
    res = client.post("/api/inventory/import/commit", json={"ini_content": ini, "overwrite_existing": True}, headers=headers)
    assert res.status_code == 200

    hosts_res = client.get("/api/inventory/hosts?search=sec-test-host", headers=headers)
    host_id = hosts_res.json()["items"][0]["id"]

    # Queue async connectivity job (mocked)
    mock_ok = MagicMock()
    mock_ok.rc = 0
    mock_ok.events = []
    with patch("app.services.connectivity.ansible_runner.run", return_value=mock_ok):
        job_res = client.post(f"/api/inventory/hosts/{host_id}/test-connectivity-async", headers=headers)
        assert job_res.status_code == 202
        job_id = job_res.json()["id"]

        status_res = client.get(f"/api/inventory/connectivity-jobs/{job_id}", headers=headers)
        assert status_res.status_code == 200
        assert status_res.json()["host_id"] == host_id

    # Safe sync preview shows removal candidates without deleting
    preview = client.post(
        "/api/inventory/import/preview",
        json={"ini_content": "[linux]\nother-host ansible_host=10.0.0.5\n"},
        headers=headers,
    )
    assert preview.status_code == 200
    assert "sec-test-host" in preview.json()["removal_candidates"]
