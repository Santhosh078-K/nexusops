import asyncio
import socket
import threading

import asyncssh
import pytest
from fastapi.testclient import TestClient

from app.core.database import SessionLocal
from app.core.init_db import init_db
from app.core.security import create_access_token, get_password_hash
from app.main import app
from app.models.models import ConnectionProfile, InventoryHost, SshHostFingerprint, User


class _DisposableSSHServer(asyncssh.SSHServer):
    def __init__(self, expected_user: str, expected_pass: str, expected_pub_key: asyncssh.SSHKey):
        self.expected_user = expected_user
        self.expected_pass = expected_pass
        self.expected_pub_key = expected_pub_key

    def password_auth_supported(self) -> bool:
        return True

    def validate_password(self, username: str, password: str) -> bool:
        return username == self.expected_user and password == self.expected_pass

    def public_key_auth_supported(self) -> bool:
        return True

    def validate_public_key(self, username: str, key: asyncssh.SSHKey) -> bool:
        return username == self.expected_user and key == self.expected_pub_key


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


@pytest.fixture(scope="module")
def ssh_test_server():
    host_key = asyncssh.generate_private_key("ssh-ed25519")
    client_key = asyncssh.generate_private_key("ssh-ed25519")
    port = _free_port()
    loop = asyncio.new_event_loop()
    ready = threading.Event()

    client_pub = asyncssh.import_public_key(client_key.export_public_key())

    async def _run():
        server = await asyncssh.create_server(
            lambda: _DisposableSSHServer("testuser", "CorrectPass!123", client_pub),
            "127.0.0.1",
            port,
            server_host_keys=[host_key],
        )
        ready.set()
        await server.wait_closed()

    def _thread():
        asyncio.set_event_loop(loop)
        loop.run_until_complete(_run())

    t = threading.Thread(target=_thread, daemon=True)
    t.start()
    ready.wait(timeout=5)
    yield {
        "port": port,
        "host_fp": host_key.get_fingerprint("sha256"),
        "client_key_pem": client_key.export_private_key(format_name="pkcs8-pem", passphrase="KeyPass!99").decode("utf-8"),
    }
    loop.call_soon_threadsafe(loop.stop)


def test_real_ssh_password_and_encrypted_key_auth(ssh_test_server):
    db = SessionLocal()
    try:
        init_db(db)
        user = db.query(User).filter(User.username == "phase1_1_admin").first()
        if not user:
            user = User(
                username="phase1_1_admin",
                email="phase1_1_admin@nexusops.local",
                password_hash=get_password_hash("Phase11@123"),
                role="administrator",
                is_active=True,
            )
            db.add(user)
            db.commit()
            db.refresh(user)

        host = db.query(InventoryHost).filter(InventoryHost.hostname == "real-ssh-test").first()
        if not host:
            host = InventoryHost(
                hostname="real-ssh-test",
                ip_address="127.0.0.1",
                operating_system="Linux",
                connection_type="ssh",
                status="online",
            )
            db.add(host)
            db.commit()
            db.refresh(host)
        host_id = host.id

        db.query(SshHostFingerprint).filter(SshHostFingerprint.host_id == host_id).delete()
        db.add(
            SshHostFingerprint(
                host_id=host_id,
                hostname=host.hostname,
                ip_address="127.0.0.1",
                port=ssh_test_server["port"],
                fingerprint_sha256=ssh_test_server["host_fp"],
                approved_by=user.id,
            )
        )
        db.query(ConnectionProfile).filter(ConnectionProfile.name.like("RealSSH-%")).delete(synchronize_session=False)
        db.commit()
    finally:
        db.close()

    headers = {"Authorization": f"Bearer {create_access_token(subject='phase1_1_admin', role='administrator')}"}
    with TestClient(app) as client:
        # 1. Password auth profile -> Test Connection succeeds
        p_res = client.post(
            "/api/terminal/profiles",
            headers=headers,
            json={
                "name": "RealSSH-Pass",
                "host_id": host_id,
                "ssh_username": "testuser",
                "ssh_port": ssh_test_server["port"],
                "auth_method": "password",
            },
        )
        assert p_res.status_code == 201
        pid = p_res.json()["id"]

        client.put(
            f"/api/terminal/profiles/{pid}/credentials",
            headers=headers,
            json={"password": "CorrectPass!123"},
        )
        ok_test = client.post(f"/api/terminal/profiles/{pid}/test", headers=headers)
        assert ok_test.status_code == 200
        assert ok_test.json()["connected"] is True

        # 2. Wrong password -> rejected (502)
        client.put(
            f"/api/terminal/profiles/{pid}/credentials",
            headers=headers,
            json={"password": "WrongPassword!"},
        )
        bad_test = client.post(f"/api/terminal/profiles/{pid}/test", headers=headers)
        assert bad_test.status_code == 502

        # 3. Encrypted private key + passphrase -> Test Connection succeeds
        k_res = client.post(
            "/api/terminal/profiles",
            headers=headers,
            json={
                "name": "RealSSH-Key",
                "host_id": host_id,
                "ssh_username": "testuser",
                "ssh_port": ssh_test_server["port"],
                "auth_method": "ssh_key",
            },
        )
        assert k_res.status_code == 201
        kid = k_res.json()["id"]

        client.put(
            f"/api/terminal/profiles/{kid}/credentials",
            headers=headers,
            json={
                "private_key": ssh_test_server["client_key_pem"],
                "passphrase": "KeyPass!99",
            },
        )
        key_test = client.post(f"/api/terminal/profiles/{kid}/test", headers=headers)
        assert key_test.status_code == 200
        assert key_test.json()["connected"] is True

        # Cleanup
        client.delete(f"/api/terminal/profiles/{pid}", headers=headers)
        client.delete(f"/api/terminal/profiles/{kid}", headers=headers)
