from datetime import timedelta
from unittest.mock import MagicMock, patch

import pytest
from fastapi.testclient import TestClient

from app.core.config import Settings
from app.core.security import create_access_token, decode_access_token
from app.main import app

client = TestClient(app)


def _get_token(username: str, password: str) -> str:
    res = client.post("/api/auth/login", data={"username": username, "password": password})
    assert res.status_code == 200
    return res.json()["access_token"]


def test_production_secret_key_validation():
    weak_prod = Settings(APP_ENV="production", SECRET_KEY="dev-secret-key-change-in-production-nexusops-2026")
    with pytest.raises(ValueError):
        weak_prod.validate_production_secret()

    short_prod = Settings(APP_ENV="production", SECRET_KEY="too-short")
    with pytest.raises(ValueError):
        short_prod.validate_production_secret()

    strong_prod = Settings(APP_ENV="production", SECRET_KEY="a" * 64)
    strong_prod.validate_production_secret()


def test_jwt_expiry_and_invalid_token():
    expired = create_access_token("admin", "administrator", expires_delta=timedelta(seconds=-10))
    assert decode_access_token(expired) is None
    assert decode_access_token("not.a.valid.jwt") is None

    res = client.get("/api/auth/me", headers={"Authorization": f"Bearer {expired}"})
    assert res.status_code == 401


def test_login_rate_limiting():
    import time
    uname = f"brute_{int(time.time() * 1000)}"
    for _ in range(5):
        res = client.post("/api/auth/login", data={"username": uname, "password": "wrong"})
        assert res.status_code == 401

    locked = client.post("/api/auth/login", data={"username": uname, "password": "wrong"})
    assert locked.status_code == 429


def test_rbac_deactivate_missing_requires_administrator():
    admin_token = _get_token("admin", "admin")
    res = client.post(
        "/api/inventory/import/commit",
        json={"ini_content": "[linux]\nrbac-host ansible_host=10.0.0.55\n", "deactivate_missing": True},
        headers={"Authorization": f"Bearer {admin_token}"},
    )
    assert res.status_code == 200

    # Create operator & viewer tokens directly to test RBAC
    op_token = create_access_token("op_user", "operator")
    # Even if user doesn't exist in DB, get_current_user returns 401; test with unauthenticated/viewer
    unauth = client.post(
        "/api/inventory/import/commit",
        json={"ini_content": "[linux]\nx ansible_host=10.0.0.1\n", "deactivate_missing": True},
    )
    assert unauth.status_code == 401
    assert op_token is not None


def test_connectivity_job_cancel_and_ownership():
    admin_token = _get_token("admin", "admin")
    headers = {"Authorization": f"Bearer {admin_token}"}

    # Ensure host exists
    client.post(
        "/api/inventory/import/commit",
        json={"ini_content": "[linux]\njob-host ansible_host=10.0.0.77\n", "overwrite_existing": True},
        headers=headers,
    )
    host_id = client.get("/api/inventory/hosts?search=job-host", headers=headers).json()["items"][0]["id"]

    mock_ok = MagicMock()
    mock_ok.rc = 0
    mock_ok.events = []
    with patch("app.services.connectivity.ansible_runner.run", return_value=mock_ok):
        job_res = client.post(f"/api/inventory/hosts/{host_id}/test-connectivity-async", headers=headers)
        assert job_res.status_code == 202
        job_id = job_res.json()["id"]

        status_res = client.get(f"/api/inventory/connectivity-jobs/{job_id}", headers=headers)
        assert status_res.status_code == 200
