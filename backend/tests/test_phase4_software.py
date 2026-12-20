import hashlib
import io
from unittest.mock import MagicMock, patch

import pytest
from fastapi.testclient import TestClient

from app.core.database import SessionLocal
from app.core.init_db import init_db
from app.main import app
from app.models.models import AuditLog, InventoryHost, SoftwareDeployment
from app.services.software_service import redact_secrets, sanitize_filename


@pytest.fixture(scope="module")
def client():
    db = SessionLocal()
    try:
        init_db(db)
    finally:
        db.close()
    with TestClient(app) as c:
        yield c


def _get_admin_headers(client: TestClient) -> dict:
    from app.core.security import create_access_token, get_password_hash
    from app.models.models import User

    db = SessionLocal()
    try:
        user = db.query(User).filter(User.username == "phase4_admin").first()
        if not user:
            user = User(
                username="phase4_admin",
                email="phase4_admin@nexusops.local",
                password_hash=get_password_hash("Phase4Admin@123"),
                role="administrator",
                is_active=True,
            )
            db.add(user)
            db.commit()
    finally:
        db.close()

    token = create_access_token(subject="phase4_admin", role="administrator")
    return {"Authorization": f"Bearer {token}"}


def test_secret_redaction_and_path_traversal():
    assert redact_secrets("password=SuperSecret123") == "[REDACTED]"
    assert redact_secrets("Bearer abc.def.ghi") == "[REDACTED]"
    assert sanitize_filename("../../etc/passwd") == "passwd"


def test_package_crud_upload_and_validation(client: TestClient):
    headers = _get_admin_headers(client)

    # Create Windows MSI package
    pkg_res = client.post(
        "/api/software/packages",
        headers=headers,
        json={
            "name": "7zip-test",
            "display_name": "7-Zip Test",
            "version": "24.08",
            "operating_system": "windows",
            "architecture": "x86_64",
            "package_type": "msi",
            "silent_args": "/qn /norestart",
            "is_active": True,
        },
    )
    assert pkg_res.status_code == 201
    pkg_id = pkg_res.json()["id"]

    # Duplicate rejected
    dup_res = client.post(
        "/api/software/packages",
        headers=headers,
        json={
            "name": "7zip-test",
            "version": "24.08",
            "operating_system": "windows",
            "package_type": "msi",
        },
    )
    assert dup_res.status_code == 409

    # Invalid extension rejected
    bad_upload = client.post(
        f"/api/software/packages/{pkg_id}/upload",
        headers=headers,
        files={"file": ("malware.sh", io.BytesIO(b"#!/bin/sh"), "application/octet-stream")},
    )
    assert bad_upload.status_code == 400

    # Valid MSI upload with SHA-256 verification
    content = b"MSI-BINARY-TEST-CONTENT"
    expected_sha = hashlib.sha256(content).hexdigest()
    good_upload = client.post(
        f"/api/software/packages/{pkg_id}/upload",
        headers=headers,
        files={"file": ("7z2408-x64.msi", io.BytesIO(content), "application/octet-stream")},
    )
    assert good_upload.status_code == 200
    assert good_upload.json()["sha256_checksum"] == expected_sha
    assert good_upload.json()["file_size"] == len(content)

    # Cleanup
    del_res = client.delete(f"/api/software/packages/{pkg_id}", headers=headers)
    assert del_res.status_code == 204


def test_compatibility_and_mocked_deployment(client: TestClient):
    headers = _get_admin_headers(client)

    db = SessionLocal()
    try:
        win_host = db.query(InventoryHost).filter(InventoryHost.hostname == "win-test-01").first()
        if not win_host:
            win_host = InventoryHost(
                hostname="win-test-01",
                ip_address="192.168.100.50",
                operating_system="Windows 11",
                connection_type="winrm",
                status="online",
                is_active=True,
            )
            db.add(win_host)
        else:
            win_host.is_active = True
        lin_host = db.query(InventoryHost).filter(InventoryHost.hostname == "lin-test-01").first()
        if not lin_host:
            lin_host = InventoryHost(
                hostname="lin-test-01",
                ip_address="192.168.100.51",
                operating_system="Ubuntu 24.04",
                connection_type="ssh",
                status="online",
                is_active=True,
            )
            db.add(lin_host)
        else:
            lin_host.is_active = True
        from app.models.models import SoftwarePackage
        db.query(SoftwarePackage).filter(SoftwarePackage.name == "app-exe-test").delete()
        db.commit()
        db.refresh(win_host)
        db.refresh(lin_host)
        win_id, lin_id = win_host.id, lin_host.id
    finally:
        db.close()

    # Create unapproved EXE package
    exe_res = client.post(
        "/api/software/packages",
        headers=headers,
        json={
            "name": "app-exe-test",
            "version": "1.0.0",
            "operating_system": "windows",
            "package_type": "exe",
            "silent_args": "/S",
            "args_approved": False,
        },
    )
    assert exe_res.status_code == 201
    exe_id = exe_res.json()["id"]

    # Preview compatibility: win_host compatible, lin_host excluded
    prev = client.post(
        "/api/software/deployments/preview",
        headers=headers,
        json={
            "package_id": exe_id,
            "target_os": "windows",
            "group_ids": [],
            "host_ids": [win_id, lin_id],
        },
    )
    assert prev.status_code == 200
    assert len(prev.json()["compatible_hosts"]) == 1
    assert len(prev.json()["excluded_hosts"]) == 1

    # Unapproved EXE deployment blocked
    blocked = client.post(
        "/api/software/deployments",
        headers=headers,
        json={
            "package_id": exe_id,
            "target_os": "windows",
            "install_mode": "install",
            "host_ids": [win_id],
            "confirmed": True,
        },
    )
    assert blocked.status_code == 400

    # Approve EXE args and deploy with mocked thread
    client.put(f"/api/software/packages/{exe_id}", headers=headers, json={"args_approved": True})
    with patch("app.api.software.launch_deployment_thread") as mock_launch:
        dep_res = client.post(
            "/api/software/deployments",
            headers=headers,
            json={
                "package_id": exe_id,
                "target_os": "windows",
                "install_mode": "install",
                "host_ids": [win_id],
                "confirmed": True,
            },
        )
        assert dep_res.status_code == 201
        dep_id = dep_res.json()["id"]
        mock_launch.assert_called_once_with(dep_id)

    # Cancel queued deployment
    cancel_res = client.post(f"/api/software/deployments/{dep_id}/cancel", headers=headers)
    assert cancel_res.status_code == 200
    assert cancel_res.json()["status"] == "cancelled"

    # Verify audit log recorded
    db = SessionLocal()
    try:
        logs = db.query(AuditLog).filter(AuditLog.action == "SOFTWARE_DEPLOYMENT_STARTED").all()
        assert len(logs) >= 1
        db.query(SoftwareDeployment).filter(SoftwareDeployment.id == dep_id).delete()
        db.commit()
    finally:
        db.close()

    client.delete(f"/api/software/packages/{exe_id}", headers=headers)


def test_online_sources_hybrid_cache_and_update_manager(client: TestClient):
    headers = _get_admin_headers(client)

    # Clean up any leftover test source/package
    from app.models.models import SoftwarePackage, SoftwareSource
    db = SessionLocal()
    try:
        db.query(SoftwarePackage).filter(SoftwarePackage.name == "hybrid-app").delete()
        db.query(SoftwareSource).filter(SoftwareSource.name == "Vendor Official").delete()
        db.commit()
    finally:
        db.close()

    # 1. Create an unapproved source
    src_res = client.post(
        "/api/software/sources",
        headers=headers,
        json={
            "name": "Vendor Official",
            "base_url": "https://downloads.vendor.example.com/pkg",
            "operating_system": "windows",
            "approved": False,
            "verify_tls": True,
        },
    )
    assert src_res.status_code == 201
    src_id = src_res.json()["id"]

    # 2. Create hybrid package pointing to that domain
    pkg_res = client.post(
        "/api/software/packages",
        headers=headers,
        json={
            "name": "hybrid-app",
            "version": "2.0.0",
            "operating_system": "windows",
            "package_type": "msi",
            "source_mode": "hybrid",
            "source_origin": "internet",
            "source_url": "https://downloads.vendor.example.com/pkg/app-2.0.0.msi",
        },
    )
    assert pkg_res.status_code == 201
    pkg_id = pkg_res.json()["id"]

    # 3. Caching blocked while source is unapproved
    blocked_cache = client.post(f"/api/software/packages/{pkg_id}/cache", headers=headers)
    assert blocked_cache.status_code == 403

    # 4. Approve source and cache with mocked download
    client.put(f"/api/software/sources/{src_id}", headers=headers, json={"approved": True})
    with patch(
        "app.api.software.download_and_cache_package",
        return_value=(f"{pkg_id}/app-2.0.0.msi", 2048, "a" * 64),
    ) as mock_dl:
        cached = client.post(f"/api/software/packages/{pkg_id}/cache", headers=headers)
        assert cached.status_code == 200
        assert cached.json()["source_origin"] == "internal_repo"
        assert cached.json()["sha256_checksum"] == "a" * 64
        mock_dl.assert_called_once()

    # 5. Update Manager: check & upgrade
    from app.models.models import InstalledApplication

    db = SessionLocal()
    try:
        win_host = db.query(InventoryHost).filter(InventoryHost.connection_type == "winrm").first()
        if win_host:
            app_rec = InstalledApplication(
                host_id=win_host.id,
                hostname=win_host.hostname,
                app_name="hybrid-app",
                installed_version="1.0.0",
                operating_system="windows",
            )
            db.add(app_rec)
            db.commit()
    finally:
        db.close()

    chk = client.post("/api/software/updates/check", headers=headers, json={})
    assert chk.status_code == 200
    assert any(a["app_name"] == "hybrid-app" and a["update_available"] for a in chk.json())

    # Cleanup
    client.delete(f"/api/software/packages/{pkg_id}", headers=headers)
    client.delete(f"/api/software/sources/{src_id}", headers=headers)
