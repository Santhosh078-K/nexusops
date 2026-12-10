from unittest.mock import MagicMock, patch

from fastapi.testclient import TestClient

from app.main import app

client = TestClient(app)


def _get_admin_token() -> str:
    res = client.post(
        "/api/auth/login",
        data={"username": "admin", "password": "admin"},
    )
    assert res.status_code == 200
    return res.json()["access_token"]


SAMPLE_INI = """
[linux]
kali-test ansible_host=192.168.56.10 ansible_user=kali ansible_port=22 ansible_ssh_pass=secret123

[windows]
win-test ansible_host=192.168.56.20 ansible_user=Administrator ansible_connection=winrm ansible_port=5985 ansible_password=winsecret
"""


def test_inventory_import_preview_and_commit():
    token = _get_admin_token()
    headers = {"Authorization": f"Bearer {token}"}

    preview = client.post(
        "/api/inventory/import/preview",
        json={"ini_content": SAMPLE_INI},
        headers=headers,
    )
    assert preview.status_code == 200
    pdata = preview.json()
    assert len(pdata["groups"]) == 2
    assert len(pdata["hosts"]) == 2
    # Ensure passwords are never exposed
    for h in pdata["hosts"]:
        assert "ansible_ssh_pass" not in h["host_vars"]
        assert "ansible_password" not in h["host_vars"]

    commit = client.post(
        "/api/inventory/import/commit",
        json={"ini_content": SAMPLE_INI, "overwrite_existing": True},
        headers=headers,
    )
    assert commit.status_code == 200
    cdata = commit.json()
    assert cdata["created_hosts"] + cdata["updated_hosts"] >= 2

    summary = client.get("/api/inventory/summary", headers=headers)
    assert summary.status_code == 200
    sdata = summary.json()
    assert sdata["total_hosts"] >= 2
    assert sdata["linux_hosts"] >= 1
    assert sdata["windows_hosts"] >= 1


def test_inventory_list_filter_and_detail():
    token = _get_admin_token()
    headers = {"Authorization": f"Bearer {token}"}

    res = client.get("/api/inventory/hosts?search=kali-test", headers=headers)
    assert res.status_code == 200
    data = res.json()
    assert data["total"] >= 1
    host_id = data["items"][0]["id"]

    detail = client.get(f"/api/inventory/hosts/{host_id}", headers=headers)
    assert detail.status_code == 200
    ddata = detail.json()
    assert ddata["hostname"] == "kali-test"
    assert ddata["connection_type"] == "ssh"


def test_connectivity_test_ssh_and_winrm_errors():
    token = _get_admin_token()
    headers = {"Authorization": f"Bearer {token}"}

    kali_id = client.get("/api/inventory/hosts?search=kali-test", headers=headers).json()["items"][0]["id"]
    win_id = client.get("/api/inventory/hosts?search=win-test", headers=headers).json()["items"][0]["id"]

    # Mock SSH success + facts
    mock_ok = MagicMock()
    mock_ok.rc = 0
    mock_ok.events = [
        {
            "event": "runner_on_ok",
            "event_data": {
                "res": {
                    "ansible_facts": {
                        "ansible_os_family": "Debian",
                        "ansible_distribution": "Kali",
                        "ansible_distribution_version": "2024.4",
                        "ansible_kernel": "6.8.0",
                    }
                }
            },
        }
    ]

    with patch("app.services.connectivity.ansible_runner.run", return_value=mock_ok):
        res = client.post(f"/api/inventory/hosts/{kali_id}/test-connectivity", headers=headers)
        assert res.status_code == 200
        body = res.json()
        assert body["check"]["status"] == "online"
        assert body["host"]["operating_system"] == "Debian"

    # Mock WinRM auth error
    mock_win_fail = MagicMock()
    mock_win_fail.rc = 4
    mock_win_fail.events = [
        {
            "event": "runner_on_unreachable",
            "event_data": {"res": {"msg": "winrm: 401 Unauthorized credentials rejected"}},
        }
    ]

    with patch("app.services.connectivity.ansible_runner.run", return_value=mock_win_fail):
        res = client.post(f"/api/inventory/hosts/{win_id}/test-connectivity", headers=headers)
        assert res.status_code == 200
        body = res.json()
        assert body["check"]["status"] == "offline"
        assert body["check"]["error_type"] == "auth_error"
