import pytest
from fastapi.testclient import TestClient

from app.core.database import SessionLocal
from app.core.init_db import init_db
from app.main import app


@pytest.fixture(scope="module")
def client():
    db = SessionLocal()
    try:
        init_db(db)
    finally:
        db.close()
    with TestClient(app) as c:
        yield c


def test_health(client):
    res = client.get("/api/health")
    assert res.status_code == 200
    assert res.json()["status"] == "ok"


def test_login_and_me(client):
    # Invalid login
    bad = client.post(
        "/api/auth/login",
        data={"username": "admin", "password": "wrongpassword"},
    )
    assert bad.status_code == 401

    # Valid login
    res = client.post(
        "/api/auth/login",
        data={"username": "admin", "password": "admin"},
    )
    assert res.status_code == 200
    token = res.json()["access_token"]
    assert token

    me = client.get("/api/auth/me", headers={"Authorization": f"Bearer {token}"})
    assert me.status_code == 200
    assert me.json()["username"] == "admin"
    assert me.json()["role"] == "administrator"


def test_rbac_and_dashboard(client):
    res = client.post(
        "/api/auth/login",
        data={"username": "admin", "password": "admin"},
    )
    token = res.json()["access_token"]
    headers = {"Authorization": f"Bearer {token}"}

    # Unauthenticated dashboard fails
    assert client.get("/api/dashboard/stats").status_code == 401

    # Authenticated dashboard succeeds
    dash = client.get("/api/dashboard/stats", headers=headers)
    assert dash.status_code == 200
    data = dash.json()
    assert "total_hosts" in data
    assert "recent_jobs" in data
