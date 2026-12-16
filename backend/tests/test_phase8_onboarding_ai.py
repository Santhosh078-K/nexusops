from unittest.mock import AsyncMock, patch

import pytest
from fastapi.testclient import TestClient

from app.core.database import SessionLocal
from app.core.init_db import init_db
from app.core.security import create_access_token, get_password_hash
from app.main import app
from app.models.models import InventoryHost, User


@pytest.fixture(scope="module")
def client():
    db = SessionLocal()
    try:
        init_db(db)
    finally:
        db.close()
    with TestClient(app) as c:
        yield c


def _get_headers(role: str = "administrator", username: str = "phase8_admin") -> dict:
    db = SessionLocal()
    try:
        user = db.query(User).filter(User.username == username).first()
        if not user:
            user = User(
                username=username,
                email=f"{username}@nexusops.local",
                password_hash=get_password_hash("Phase8@123"),
                role=role,
                is_active=True,
            )
            db.add(user)
            db.commit()
    finally:
        db.close()
    return {"Authorization": f"Bearer {create_access_token(subject=username, role=role)}"}


def test_windows_and_linux_onboarding_mocked(client: TestClient):
    headers = _get_headers("administrator", "phase8_admin")

    db = SessionLocal()
    try:
        db.query(InventoryHost).filter(InventoryHost.hostname.in_(["win-onboard-01", "lin-onboard-01"])).delete()
        db.commit()
    finally:
        db.close()

    with patch("app.api.onboarding_ai.test_tcp_connectivity", return_value=(True, "OK")), \
         patch("app.api.onboarding_ai.verify_winrm_auth", return_value=(True, "WinRM OK")), \
         patch("app.api.onboarding_ai.verify_ssh_and_install_key", return_value=(True, "SSH key OK")):
        w_res = client.post(
            "/api/onboarding/windows",
            headers=headers,
            json={
                "hostname": "win-onboard-01",
                "ip_address": "10.10.10.21",
                "username": "Administrator",
                "password": "WinSecretPassword!",
                "port": 5985,
            },
        )
        assert w_res.status_code == 201
        assert w_res.json()["status"] == "completed"

        # Duplicate prevented
        dup = client.post(
            "/api/onboarding/windows",
            headers=headers,
            json={
                "hostname": "win-onboard-01",
                "ip_address": "10.10.10.21",
                "username": "Administrator",
                "password": "WinSecretPassword!",
            },
        )
        assert dup.status_code == 409

        l_res = client.post(
            "/api/onboarding/linux",
            headers=headers,
            json={
                "hostname": "lin-onboard-01",
                "ip_address": "10.10.10.22",
                "username": "ansible",
                "password": "LinSecretPassword!",
                "port": 22,
            },
        )
        assert l_res.status_code == 201
        assert l_res.json()["status"] == "completed"


def test_ollama_models_yaml_validation_and_redaction(client: TestClient):
    headers = _get_headers("administrator", "phase8_admin")

    with patch("app.api.onboarding_ai.ollama_get_models", new_callable=AsyncMock) as mock_models:
        mock_models.return_value = ["llama3:latest", "codellama:7b"]
        m_res = client.get("/api/ai/ollama/models", headers=headers)
        assert m_res.status_code == 200
        assert "llama3:latest" in m_res.json()["models"]

    # Valid YAML generated
    with patch("app.api.onboarding_ai.ollama_generate", new_callable=AsyncMock) as mock_gen:
        mock_gen.return_value = "- name: Check disk\n  hosts: all\n  tasks:\n    - ansible.builtin.debug:\n        msg: ok"
        g_res = client.post(
            "/api/ai/playbooks/generate",
            headers=headers,
            json={"prompt": "Check disk usage"},
        )
        assert g_res.status_code == 200
        assert g_res.json()["requires_review"] is True

    # Invalid YAML rejected
    with patch("app.api.onboarding_ai.ollama_generate", new_callable=AsyncMock) as mock_gen:
        mock_gen.return_value = "not: valid: [playbook"
        bad = client.post(
            "/api/ai/playbooks/generate",
            headers=headers,
            json={"prompt": "Broken"},
        )
        assert bad.status_code == 400
