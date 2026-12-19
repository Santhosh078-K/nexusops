import asyncio
import base64
import hashlib
import hmac
import json
import os
import socket
import struct
import tempfile
import threading
import time
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

import asyncssh
import httpx
import pytest
from cryptography.fernet import Fernet
from cryptography.hazmat.primitives import padding
from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes
from fastapi.testclient import TestClient

from app.core.config import get_settings
from app.core.database import SessionLocal
from app.core.init_db import init_db
from app.core.security import create_access_token, get_password_hash
from app.main import app
from app.models.models import (
    AuditLog,
    ConnectionProfile,
    InventoryHost,
    RdpConnectionProfile,
    RdpSession,
    RemoteTerminalSession,
    SftpTransferLog,
    SshHostFingerprint,
    SshTunnelProfile,
    User,
)
from app.services.enterprise_service import (
    CredentialEncryptionError,
    decrypt_secret,
    encrypt_secret,
    rotate_secret_ciphertext,
)
from app.services.guacamole_service import GuacamoleError, encrypt_guacamole_json


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def _make_user(username: str, role: str = "administrator") -> tuple[int, dict]:
    db = SessionLocal()
    try:
        user = db.query(User).filter(User.username == username).first()
        if not user:
            user = User(
                username=username,
                email=f"{username}@nexusops.local",
                password_hash=get_password_hash("Phase21Test@123"),
                role=role,
                is_active=True,
            )
            db.add(user)
            db.commit()
            db.refresh(user)
        uid = user.id
    finally:
        db.close()
    token = create_access_token(subject=username, role=role)
    return uid, {"Authorization": f"Bearer {token}"}


class _EchoShellSSHServer(asyncssh.SSHServer):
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

    def connection_requested(self, dest_host: str, dest_port: int, orig_host: str, orig_port: int):
        return dest_host in {"127.0.0.1", "localhost"}

    def server_requested(self, listen_host: str, listen_port: int):
        return listen_host in {"127.0.0.1", "localhost"}


async def _handle_pty_process(process: asyncssh.SSHServerProcess):
    process.stdout.write("READY\r\n")
    await process.stdout.drain()
    buf = ""
    while True:
        try:
            chunk = await process.stdin.read(1024)
        except asyncssh.TerminalSizeChanged:
            continue
        except asyncssh.BreakReceived:
            continue
        except Exception:
            break
        if not chunk:
            break
        buf += chunk
        while "\n" in buf or "\r" in buf:
            sep_idx = min([i for i in (buf.find("\n"), buf.find("\r")) if i >= 0])
            line = buf[:sep_idx].strip()
            buf = buf[sep_idx + 1 :]
            if line == "exit":
                process.stdout.write("BYE\r\n")
                await process.stdout.drain()
                process.exit(0)
                return
            if line:
                process.stdout.write(f"ECHO:{line}\r\n")
                await process.stdout.drain()
    process.exit(0)


@pytest.fixture(scope="module")
def real_ssh_env():
    """Spin up a disposable real local AsyncSSH server (PTY + SFTP + forwarding) and TCP echo server."""
    host_key = asyncssh.generate_private_key("ssh-ed25519")
    client_key = asyncssh.generate_private_key("ssh-ed25519")
    client_pub = asyncssh.import_public_key(client_key.export_public_key())
    ssh_port = _free_port()
    echo_port = _free_port()
    sftp_tmp = tempfile.TemporaryDirectory(prefix="nexusops_p21_sftp_")
    sftp_root = os.path.realpath(sftp_tmp.name)

    class _RootedSFTPServer(asyncssh.SFTPServer):
        def __init__(self, chan):
            super().__init__(chan, chroot=sftp_root)

    loop = asyncio.new_event_loop()
    ready = threading.Event()
    server_holder = {}

    async def _echo_handler(reader: asyncio.StreamReader, writer: asyncio.StreamWriter):
        try:
            data = await reader.read(1024)
            if data:
                writer.write(b"ECHO_TCP:" + data)
                await writer.drain()
        finally:
            writer.close()
            try:
                await writer.wait_closed()
            except Exception:
                pass

    async def _run():
        echo_srv = await asyncio.start_server(_echo_handler, "127.0.0.1", echo_port)
        ssh_srv = await asyncssh.create_server(
            lambda: _EchoShellSSHServer("p21user", "StrongSshPass!42", client_pub),
            "127.0.0.1",
            ssh_port,
            server_host_keys=[host_key],
            process_factory=_handle_pty_process,
            sftp_factory=_RootedSFTPServer,
            allow_scp=False,
        )
        server_holder["echo"] = echo_srv
        server_holder["ssh"] = ssh_srv
        ready.set()
        await ssh_srv.wait_closed()
        echo_srv.close()
        await echo_srv.wait_closed()

    def _thread():
        asyncio.set_event_loop(loop)
        loop.run_until_complete(_run())

    t = threading.Thread(target=_thread, daemon=True)
    t.start()
    assert ready.wait(timeout=5), "Disposable SSH/echo server failed to start"

    # Prepare DB rows and clean up afterwards
    db = SessionLocal()
    try:
        init_db(db)
        admin1_id, admin1_headers = _make_user("p21_admin_a", "administrator")
        admin2_id, admin2_headers = _make_user("p21_admin_b", "administrator")
        _, op_headers = _make_user("p21_operator", "operator")

        linux_host = InventoryHost(
            hostname="p21-linux-disposable",
            ip_address="127.0.0.1",
            operating_system="Ubuntu 24.04",
            connection_type="ssh",
            status="online",
        )
        win_host = InventoryHost(
            hostname="p21-win-disposable",
            ip_address="192.0.2.55",
            operating_system="Windows Server 2022",
            connection_type="ssh",  # verify Windows OS detection works regardless of connection_type
            status="online",
        )
        db.add_all([linux_host, win_host])
        db.commit()
        db.refresh(linux_host)
        db.refresh(win_host)
        linux_host_id = linux_host.id
        win_host_id = win_host.id

        db.add(
            SshHostFingerprint(
                host_id=linux_host_id,
                hostname=linux_host.hostname,
                ip_address="127.0.0.1",
                port=ssh_port,
                fingerprint_sha256=host_key.get_fingerprint("sha256"),
                approved_by=admin1_id,
            )
        )
        db.commit()
    finally:
        db.close()

    with TestClient(app) as client:
        yield {
            "client": client,
            "ssh_port": ssh_port,
            "echo_port": echo_port,
            "sftp_root": Path(sftp_root),
            "host_fp": host_key.get_fingerprint("sha256"),
            "wrong_fp": asyncssh.generate_private_key("ssh-ed25519").get_fingerprint("sha256"),
            "key_plain": client_key.export_private_key(format_name="openssh").decode("utf-8"),
            "key_enc": client_key.export_private_key(
                format_name="pkcs8-pem", passphrase="KeyPass!21"
            ).decode("utf-8"),
            "linux_host_id": linux_host_id,
            "win_host_id": win_host_id,
            "admin1_id": admin1_id,
            "admin1_headers": admin1_headers,
            "admin2_id": admin2_id,
            "admin2_headers": admin2_headers,
            "op_headers": op_headers,
        }

    # Cleanup test rows so nexusops.db stays clean
    db = SessionLocal()
    try:
        db.query(SftpTransferLog).filter(SftpTransferLog.host_id == linux_host_id).delete()
        db.query(SshTunnelProfile).filter(SshTunnelProfile.host_id == linux_host_id).delete()
        db.query(RemoteTerminalSession).filter(RemoteTerminalSession.host_id == linux_host_id).delete()
        db.query(ConnectionProfile).filter(ConnectionProfile.host_id == linux_host_id).delete()
        db.query(SshHostFingerprint).filter(SshHostFingerprint.host_id == linux_host_id).delete()
        db.query(RdpSession).filter(RdpSession.host_id == win_host_id).delete()
        db.query(RdpConnectionProfile).filter(RdpConnectionProfile.host_id == win_host_id).delete()
        db.query(InventoryHost).filter(InventoryHost.id.in_([linux_host_id, win_host_id])).delete(
            synchronize_session=False
        )
        db.query(AuditLog).filter(AuditLog.user_id.in_([admin1_id, admin2_id])).delete(
            synchronize_session=False
        )
        db.query(User).filter(User.username.in_(["p21_admin_a", "p21_admin_b", "p21_operator"])).delete(
            synchronize_session=False
        )
        db.commit()
    finally:
        db.close()

    def _shutdown():
        server_holder["ssh"].close()

    loop.call_soon_threadsafe(_shutdown)
    t.join(timeout=3)
    sftp_tmp.cleanup()


def test_credential_encryption_multifernet_and_legacy_fallback(monkeypatch):
    settings = get_settings()
    orig_key = settings.CREDENTIAL_ENCRYPTION_KEY
    legacy_fernet_key = base64.urlsafe_b64encode(
        hashlib.sha256(settings.SECRET_KEY.encode("utf-8")).digest()
    )
    legacy_cipher = Fernet(legacy_fernet_key)
    legacy_token = legacy_cipher.encrypt(b"LegacySecretValue!").decode("utf-8")

    try:
        new_key = Fernet.generate_key().decode("utf-8")
        monkeypatch.setattr(settings, "CREDENTIAL_ENCRYPTION_KEY", new_key)

        # Decrypt legacy ciphertext transparently using fallback
        assert decrypt_secret(legacy_token) == "LegacySecretValue!"

        # Rotate moves ciphertext onto new dedicated key
        rotated = rotate_secret_ciphertext(legacy_token)
        assert rotated != legacy_token
        assert Fernet(new_key.encode("utf-8")).decrypt(rotated.encode("utf-8")).decode("utf-8") == "LegacySecretValue!"

        # Fresh encrypt uses new key
        fresh = encrypt_secret("FreshSecret!")
        assert decrypt_secret(fresh) == "FreshSecret!"

        # Corrupted token fails closed with CredentialEncryptionError
        with pytest.raises(CredentialEncryptionError):
            decrypt_secret("not-a-valid-fernet-token")

        # Invalid configured CREDENTIAL_ENCRYPTION_KEY fails closed
        monkeypatch.setattr(settings, "CREDENTIAL_ENCRYPTION_KEY", "bad-key")
        with pytest.raises(CredentialEncryptionError):
            encrypt_secret("x")
    finally:
        monkeypatch.setattr(settings, "CREDENTIAL_ENCRYPTION_KEY", orig_key)


def test_ssh_fail_closed_and_ownership_isolation(real_ssh_env):
    c = real_ssh_env["client"]
    h1 = real_ssh_env["admin1_headers"]
    h2 = real_ssh_env["admin2_headers"]
    op = real_ssh_env["op_headers"]
    hid = real_ssh_env["linux_host_id"]
    port = real_ssh_env["ssh_port"]

    # Operator blocked across remote access APIs
    assert c.get("/api/terminal/profiles", headers=op).status_code == 403
    assert c.get("/api/terminal/sftp/transfers", headers=op).status_code == 403
    assert c.get("/api/terminal/tunnels/profiles", headers=op).status_code == 403

    # Missing password fails closed (400), never falls back to nexusops_ed25519
    p_res = c.post(
        "/api/terminal/profiles",
        headers=h1,
        json={
            "name": "P21-MissingPass",
            "host_id": hid,
            "ssh_username": "p21user",
            "ssh_port": port,
            "auth_method": "password",
        },
    )
    assert p_res.status_code == 201
    pid = p_res.json()["id"]
    assert c.post(f"/api/terminal/profiles/{pid}/connect", headers=h1).status_code == 400
    assert c.post(f"/api/terminal/profiles/{pid}/test", headers=h1).status_code == 400

    # Save valid password, verify non-exposure & metadata
    u_res = c.put(
        f"/api/terminal/profiles/{pid}/credentials",
        headers=h1,
        json={"password": "StrongSshPass!42"},
    )
    assert u_res.status_code == 200
    get_res = c.get(f"/api/terminal/profiles/{pid}", headers=h1)
    assert get_res.status_code == 200
    assert "StrongSshPass!42" not in get_res.text
    assert get_res.json()["has_password"] is True
    assert get_res.json()["fingerprint_verified"] is True

    # Real SSH test succeeds
    ok = c.post(f"/api/terminal/profiles/{pid}/test", headers=h1)
    assert ok.status_code == 200
    assert ok.json()["connected"] is True

    # Second admin cannot read/edit/test/connect/duplicate/favorite/delete
    assert c.get(f"/api/terminal/profiles/{pid}", headers=h2).status_code == 403
    assert c.put(
        f"/api/terminal/profiles/{pid}",
        headers=h2,
        json={"name": "P21-MissingPass", "host_id": hid, "ssh_username": "p21user", "ssh_port": port, "font_size": 16},
    ).status_code == 403
    assert c.post(f"/api/terminal/profiles/{pid}/test", headers=h2).status_code == 403
    assert c.post(f"/api/terminal/profiles/{pid}/connect", headers=h2).status_code == 403
    assert c.post(f"/api/terminal/profiles/{pid}/duplicate", headers=h2).status_code == 403
    assert c.post(f"/api/terminal/profiles/{pid}/favorite", headers=h2).status_code == 403
    assert c.delete(f"/api/terminal/profiles/{pid}", headers=h2).status_code == 403

    # Key profile with wrong passphrase fails closed (400)
    k_res = c.post(
        "/api/terminal/profiles",
        headers=h1,
        json={
            "name": "P21-EncKey",
            "host_id": hid,
            "ssh_username": "p21user",
            "ssh_port": port,
            "auth_method": "ssh_key",
            "private_key": real_ssh_env["key_enc"],
            "passphrase": "WrongPassphrase",
        },
    )
    assert k_res.status_code == 201
    kid = k_res.json()["id"]
    assert c.post(f"/api/terminal/profiles/{kid}/test", headers=h1).status_code == 400

    # Correct passphrase succeeds
    c.put(
        f"/api/terminal/profiles/{kid}/credentials",
        headers=h1,
        json={"private_key": real_ssh_env["key_enc"], "passphrase": "KeyPass!21"},
    )
    assert c.post(f"/api/terminal/profiles/{kid}/test", headers=h1).status_code == 200
    assert "KeyPass!21" not in c.get("/api/terminal/profiles", headers=h1).text

    c.delete(f"/api/terminal/profiles/{kid}", headers=h1)
    c.delete(f"/api/terminal/profiles/{pid}", headers=h1)


def test_ssh_host_key_mismatch_rejection_and_rotation(real_ssh_env):
    c = real_ssh_env["client"]
    h1 = real_ssh_env["admin1_headers"]
    hid = real_ssh_env["linux_host_id"]
    port = real_ssh_env["ssh_port"]

    # Unconfirmed approval rejected
    unconf = c.post(
        f"/api/terminal/hosts/{hid}/fingerprint/approve",
        headers=h1,
        json={"port": port, "expected_fingerprint": real_ssh_env["host_fp"], "confirmed": False},
    )
    assert unconf.status_code == 400

    # Pin a deliberately wrong fingerprint in DB
    db = SessionLocal()
    try:
        fp_row = db.query(SshHostFingerprint).filter(SshHostFingerprint.host_id == hid).first()
        fp_row.fingerprint_sha256 = real_ssh_env["wrong_fp"]
        db.commit()
    finally:
        db.close()

    # Overwriting without rotate=True rejected (409)
    no_rot = c.post(
        f"/api/terminal/hosts/{hid}/fingerprint/approve",
        headers=h1,
        json={
            "port": port,
            "expected_fingerprint": real_ssh_env["host_fp"],
            "confirmed": True,
            "rotate": False,
        },
    )
    assert no_rot.status_code == 409

    # Real SSH test MUST fail against mismatched fingerprint
    p_res = c.post(
        "/api/terminal/profiles",
        headers=h1,
        json={
            "name": "P21-FpCheck",
            "host_id": hid,
            "ssh_username": "p21user",
            "ssh_port": port,
            "auth_method": "password",
            "password": "StrongSshPass!42",
        },
    )
    pid = p_res.json()["id"]
    assert c.post(f"/api/terminal/profiles/{pid}/test", headers=h1).status_code == 502

    # Explicit rotation restores correct key -> SSH test passes
    rot = c.post(
        f"/api/terminal/hosts/{hid}/fingerprint/approve",
        headers=h1,
        json={
            "port": port,
            "expected_fingerprint": real_ssh_env["host_fp"],
            "confirmed": True,
            "rotate": True,
        },
    )
    assert rot.status_code == 200
    assert c.post(f"/api/terminal/profiles/{pid}/test", headers=h1).status_code == 200
    c.delete(f"/api/terminal/profiles/{pid}", headers=h1)


def test_real_ws_terminal_io_ticket_replay_and_origin(real_ssh_env):
    c = real_ssh_env["client"]
    h1 = real_ssh_env["admin1_headers"]
    hid = real_ssh_env["linux_host_id"]
    port = real_ssh_env["ssh_port"]

    p_res = c.post(
        "/api/terminal/profiles",
        headers=h1,
        json={
            "name": "P21-WsTerm",
            "host_id": hid,
            "ssh_username": "p21user",
            "ssh_port": port,
            "auth_method": "ssh_key",
            "private_key": real_ssh_env["key_plain"],
        },
    )
    assert p_res.status_code == 201
    pid = p_res.json()["id"]

    conn = c.post(f"/api/terminal/profiles/{pid}/connect", headers=h1)
    assert conn.status_code == 201
    sess_uuid = conn.json()["session_uuid"]
    ticket = conn.json()["ws_ticket"]

    # Unauthorized origin rejected
    with pytest.raises(Exception):
        with c.websocket_connect(
            f"/ws/terminal/{sess_uuid}?ticket={ticket}",
            headers={"origin": "https://evil.example"},
        ) as ws:
            ws.receive_text()

    # Valid origin connects to real disposable SSH PTY and echoes data (raw-text WS protocol)
    with c.websocket_connect(
        f"/ws/terminal/{sess_uuid}?ticket={ticket}",
        headers={"origin": "http://localhost:5173"},
    ) as ws:
        banner = ws.receive_text()
        assert "[NexusOps] Connected to p21-linux-disposable" in banner

        ws.send_text(json.dumps({"resize": {"cols": 100, "rows": 30}}))
        ws.send_text("P21_SHELL_OK\n")

        collected = ""
        for _ in range(10):
            chunk = ws.receive_text()
            collected += chunk
            if "ECHO:P21_SHELL_OK" in collected:
                break
        assert "ECHO:P21_SHELL_OK" in collected

    # Ticket replay rejected
    with pytest.raises(Exception):
        with c.websocket_connect(
            f"/ws/terminal/{sess_uuid}?ticket={ticket}",
            headers={"origin": "http://localhost:5173"},
        ) as ws:
            ws.receive_text()

    # Session history records closed session with hostname & duration
    sessions = c.get("/api/terminal/sessions", headers=h1)
    assert sessions.status_code == 200
    match = next(s for s in sessions.json() if s["session_uuid"] == sess_uuid)
    assert match["hostname"] == "p21-linux-disposable"
    assert match["status"] in {"closed", "timeout"}

    c.delete(f"/api/terminal/profiles/{pid}", headers=h1)


def test_real_sftp_full_lifecycle_and_path_traversal(real_ssh_env):
    c = real_ssh_env["client"]
    h1 = real_ssh_env["admin1_headers"]
    hid = real_ssh_env["linux_host_id"]
    port = real_ssh_env["ssh_port"]
    sftp_root: Path = real_ssh_env["sftp_root"]

    p_res = c.post(
        "/api/terminal/profiles",
        headers=h1,
        json={
            "name": "P21-Sftp",
            "host_id": hid,
            "ssh_username": "p21user",
            "ssh_port": port,
            "auth_method": "password",
            "password": "StrongSshPass!42",
        },
    )
    pid = p_res.json()["id"]

    # Path traversal & protected delete rejected
    assert c.get(f"/api/terminal/sftp/{hid}/list?path=/../etc&profile_id={pid}", headers=h1).status_code == 400
    assert c.get(f"/api/terminal/sftp/{hid}/list?path=relative&profile_id={pid}", headers=h1).status_code == 400
    assert c.post(
        f"/api/terminal/sftp/{hid}/delete",
        headers=h1,
        json={"path": "/", "confirmed": True, "profile_id": pid},
    ).status_code == 403
    assert c.post(
        f"/api/terminal/sftp/{hid}/delete",
        headers=h1,
        json={"path": "/foo.txt", "confirmed": False, "profile_id": pid},
    ).status_code == 400

    # Real mkdir -> upload -> list -> download -> rename -> chmod -> delete
    assert c.post(
        f"/api/terminal/sftp/{hid}/mkdir",
        headers=h1,
        json={"path": "/p21dir", "profile_id": pid},
    ).status_code == 200
    assert (sftp_root / "p21dir").is_dir()

    payload_bytes = b"NexusOps Phase 2.1 SFTP real transfer payload!\n"
    up = c.post(
        f"/api/terminal/sftp/{hid}/upload?remote_path=/p21dir/hello.txt&profile_id={pid}",
        headers=h1,
        files={"file": ("hello.txt", payload_bytes, "text/plain")},
    )
    assert up.status_code == 200
    assert up.json()["bytes"] == len(payload_bytes)
    assert (sftp_root / "p21dir" / "hello.txt").read_bytes() == payload_bytes

    ls = c.get(f"/api/terminal/sftp/{hid}/list?path=/p21dir&profile_id={pid}", headers=h1)
    assert ls.status_code == 200
    assert any(item["filename"] == "hello.txt" and item["mtime"] for item in ls.json()["items"])

    dl = c.get(f"/api/terminal/sftp/{hid}/download?path=/p21dir/hello.txt&profile_id={pid}", headers=h1)
    assert dl.status_code == 200
    assert dl.content == payload_bytes

    ren = c.post(
        f"/api/terminal/sftp/{hid}/rename",
        headers=h1,
        json={"old_path": "/p21dir/hello.txt", "new_path": "/p21dir/renamed.txt", "profile_id": pid},
    )
    assert ren.status_code == 200
    assert (sftp_root / "p21dir" / "renamed.txt").exists()

    ch = c.post(
        f"/api/terminal/sftp/{hid}/chmod",
        headers=h1,
        json={"path": "/p21dir/renamed.txt", "mode": 0o600, "profile_id": pid},
    )
    assert ch.status_code == 200
    assert (os.stat(sftp_root / "p21dir" / "renamed.txt").st_mode & 0o777) == 0o600

    # Transfer history recorded
    tx = c.get("/api/terminal/sftp/transfers", headers=h1)
    assert tx.status_code == 200
    ops = {row["operation"] for row in tx.json()}
    assert {"mkdir", "upload", "download", "rename", "chmod"}.issubset(ops)

    # Delete file and empty directory
    assert c.post(
        f"/api/terminal/sftp/{hid}/delete",
        headers=h1,
        json={"path": "/p21dir/renamed.txt", "confirmed": True, "profile_id": pid},
    ).status_code == 200
    assert c.post(
        f"/api/terminal/sftp/{hid}/delete",
        headers=h1,
        json={"path": "/p21dir", "confirmed": True, "profile_id": pid},
    ).status_code == 200
    assert not (sftp_root / "p21dir").exists()

    c.delete(f"/api/terminal/profiles/{pid}", headers=h1)


def test_real_ssh_tunnels_local_remote_dynamic_and_restrictions(real_ssh_env, monkeypatch):
    c = real_ssh_env["client"]
    h1 = real_ssh_env["admin1_headers"]
    hid = real_ssh_env["linux_host_id"]
    ssh_port = real_ssh_env["ssh_port"]
    echo_port = real_ssh_env["echo_port"]

    # Security validation checks
    assert c.post(
        "/api/terminal/tunnels/validate",
        headers=h1,
        json={
            "host_id": hid,
            "tunnel_type": "local",
            "bind_address": "0.0.0.0",
            "listen_port": 15000,
            "target_host": "127.0.0.1",
            "target_port": echo_port,
        },
    ).status_code == 403
    assert c.post(
        "/api/terminal/tunnels/validate",
        headers=h1,
        json={
            "host_id": hid,
            "tunnel_type": "local",
            "bind_address": "127.0.0.1",
            "listen_port": 80,
            "target_host": "127.0.0.1",
            "target_port": echo_port,
        },
    ).status_code == 422

    settings = get_settings()
    orig_allow = settings.SSH_TUNNEL_ALLOWED_TARGETS
    monkeypatch.setattr(settings, "SSH_TUNNEL_ALLOWED_TARGETS", "127.0.0.1:9999")
    assert c.post(
        "/api/terminal/tunnels/validate",
        headers=h1,
        json={
            "host_id": hid,
            "tunnel_type": "local",
            "bind_address": "127.0.0.1",
            "listen_port": 15001,
            "target_host": "127.0.0.1",
            "target_port": echo_port,
        },
    ).status_code == 403
    monkeypatch.setattr(settings, "SSH_TUNNEL_ALLOWED_TARGETS", orig_allow)

    p_res = c.post(
        "/api/terminal/profiles",
        headers=h1,
        json={
            "name": "P21-TunnelAuth",
            "host_id": hid,
            "ssh_username": "p21user",
            "ssh_port": ssh_port,
            "auth_method": "password",
            "password": "StrongSshPass!42",
        },
    )
    pid = p_res.json()["id"]

    # 1. Local forwarding (-L) -> real TCP echo through tunnel
    local_listen = _free_port()
    tp_local = c.post(
        "/api/terminal/tunnels/profiles",
        headers=h1,
        json={
            "name": "P21-LocalTunnel",
            "host_id": hid,
            "profile_id": pid,
            "ssh_username": "p21user",
            "ssh_port": ssh_port,
            "tunnel_type": "local",
            "bind_address": "127.0.0.1",
            "listen_port": local_listen,
            "target_host": "127.0.0.1",
            "target_port": echo_port,
        },
    )
    assert tp_local.status_code == 201
    tl_id = tp_local.json()["id"]
    start_l = c.post(f"/api/terminal/tunnels/profiles/{tl_id}/start", headers=h1)
    assert start_l.status_code == 200
    with socket.create_connection(("127.0.0.1", local_listen), timeout=3) as s:
        s.sendall(b"LOCAL_OK")
        assert s.recv(1024) == b"ECHO_TCP:LOCAL_OK"
    assert c.post(f"/api/terminal/tunnels/profiles/{tl_id}/stop", headers=h1).status_code == 200

    # 2. Remote forwarding (-R) -> real TCP echo through remote listener
    remote_listen = _free_port()
    tp_remote = c.post(
        "/api/terminal/tunnels/profiles",
        headers=h1,
        json={
            "name": "P21-RemoteTunnel",
            "host_id": hid,
            "profile_id": pid,
            "ssh_username": "p21user",
            "ssh_port": ssh_port,
            "tunnel_type": "remote",
            "bind_address": "127.0.0.1",
            "listen_port": remote_listen,
            "target_host": "127.0.0.1",
            "target_port": echo_port,
        },
    )
    assert tp_remote.status_code == 201
    tr_id = tp_remote.json()["id"]
    start_r = c.post(f"/api/terminal/tunnels/profiles/{tr_id}/start", headers=h1)
    assert start_r.status_code == 200
    with socket.create_connection(("127.0.0.1", remote_listen), timeout=3) as s:
        s.sendall(b"REMOTE_OK")
        assert s.recv(1024) == b"ECHO_TCP:REMOTE_OK"
    assert c.post(f"/api/terminal/tunnels/profiles/{tr_id}/stop", headers=h1).status_code == 200

    # 3. Dynamic SOCKS5 forwarding (-D) -> real SOCKS5 handshake + TCP echo
    socks_port = _free_port()
    tp_dyn = c.post(
        "/api/terminal/tunnels/profiles",
        headers=h1,
        json={
            "name": "P21-SocksTunnel",
            "host_id": hid,
            "profile_id": pid,
            "ssh_username": "p21user",
            "ssh_port": ssh_port,
            "tunnel_type": "dynamic",
            "bind_address": "127.0.0.1",
            "listen_port": socks_port,
        },
    )
    assert tp_dyn.status_code == 201
    td_id = tp_dyn.json()["id"]
    start_d = c.post(f"/api/terminal/tunnels/profiles/{td_id}/start", headers=h1)
    assert start_d.status_code == 200
    with socket.create_connection(("127.0.0.1", socks_port), timeout=3) as s:
        # SOCKS5 greeting (no auth)
        s.sendall(b"\x05\x01\x00")
        assert s.recv(2) == b"\x05\x00"
        # SOCKS5 CONNECT 127.0.0.1:echo_port
        req = b"\x05\x01\x00\x01" + socket.inet_aton("127.0.0.1") + struct.pack("!H", echo_port)
        s.sendall(req)
        rep = s.recv(10)
        assert rep[:2] == b"\x05\x00"
        s.sendall(b"SOCKS_OK")
        assert s.recv(1024) == b"ECHO_TCP:SOCKS_OK"
    assert c.post(f"/api/terminal/tunnels/profiles/{td_id}/stop", headers=h1).status_code == 200

    # Confirm all stopped and listener port closed
    time.sleep(0.05)
    assert c.get("/api/terminal/tunnels", headers=h1).json() == []
    with pytest.raises(OSError):
        socket.create_connection(("127.0.0.1", local_listen), timeout=0.3)

    c.delete(f"/api/terminal/tunnels/profiles/{tl_id}", headers=h1)
    c.delete(f"/api/terminal/tunnels/profiles/{tr_id}", headers=h1)
    c.delete(f"/api/terminal/tunnels/profiles/{td_id}", headers=h1)
    c.delete(f"/api/terminal/profiles/{pid}", headers=h1)


def test_guacamole_auth_json_crypto_and_rdp_lifecycle(real_ssh_env, monkeypatch):
    # 1. Verify official AES-128-CBC (zero IV) + HMAC-SHA256 + PKCS7 round-trip
    hex_key = "00112233445566778899aabbccddeeff"
    payload = {
        "username": "admin",
        "expires": 1900000000000,
        "connections": {"win1": {"protocol": "rdp", "parameters": {"hostname": "192.0.2.55"}}},
    }
    b64_ct = encrypt_guacamole_json(payload, hex_key)
    ct = base64.b64decode(b64_ct)
    key_bytes = bytes.fromhex(hex_key)
    decryptor = Cipher(algorithms.AES(key_bytes), modes.CBC(b"\x00" * 16)).decryptor()
    padded = decryptor.update(ct) + decryptor.finalize()
    unpadder = padding.PKCS7(128).unpadder()
    signed = unpadder.update(padded) + unpadder.finalize()
    sig, raw_json = signed[:32], signed[32:]
    expected_sig = hmac.new(key_bytes, raw_json, hashlib.sha256).digest()
    assert hmac.compare_digest(sig, expected_sig)
    assert json.loads(raw_json.decode("utf-8")) == payload

    with pytest.raises(GuacamoleError):
        encrypt_guacamole_json(payload, "too-short")

    # 2. RDP profile CRUD, ownership, OS detection, validation, and mocked Guacamole API exchange
    c = real_ssh_env["client"]
    h1 = real_ssh_env["admin1_headers"]
    h2 = real_ssh_env["admin2_headers"]
    win_id = real_ssh_env["win_host_id"]

    # Windows host detected via operating_system even though connection_type == "ssh"
    win_hosts = c.get("/api/rdp/hosts", headers=h1).json()
    assert any(h["id"] == win_id for h in win_hosts)

    # Validation checks
    assert c.post(
        "/api/rdp/profiles",
        headers=h1,
        json={"name": "BadRes", "host_id": win_id, "username": "Admin", "resolution": "bad"},
    ).status_code == 400
    assert c.post(
        "/api/rdp/profiles",
        headers=h1,
        json={"name": "BadDepth", "host_id": win_id, "username": "Admin", "color_depth": 12},
    ).status_code == 400

    create_res = c.post(
        "/api/rdp/profiles",
        headers=h1,
        json={
            "name": "P21-WinServer",
            "host_id": win_id,
            "rdp_port": 3389,
            "username": "AdminUser",
            "domain": "CORP",
            "password": "RdpSecret!99",
            "resolution": "1920x1080",
            "color_depth": 24,
            "nla_enabled": True,
        },
    )
    assert create_res.status_code == 201
    rid = create_res.json()["id"]
    assert "RdpSecret!99" not in create_res.text
    assert create_res.json()["has_password"] is True

    # Ownership isolation
    assert c.get(f"/api/rdp/profiles/{rid}", headers=h2).status_code == 403
    assert c.put(f"/api/rdp/profiles/{rid}", headers=h2, json={"resolution": "1280x720"}).status_code == 403
    assert c.delete(f"/api/rdp/profiles/{rid}", headers=h2).status_code == 403

    # Update metadata without overwriting password
    upd = c.put(f"/api/rdp/profiles/{rid}", headers=h1, json={"resolution": "1280x720", "clipboard_enabled": False})
    assert upd.status_code == 200
    assert upd.json()["resolution"] == "1280x720"
    assert upd.json()["has_password"] is True

    # Unconfigured Guacamole -> 503 (never placeholder URL)
    settings = get_settings()
    monkeypatch.setattr(settings, "GUACAMOLE_URL", "")
    monkeypatch.setattr(settings, "GUACAMOLE_JSON_SECRET_KEY", "")
    assert c.get("/api/rdp/status", headers=h1).json()["configured"] is False
    unconf = c.post(f"/api/rdp/profiles/{rid}/connect", headers=h1)
    assert unconf.status_code == 503

    # Unreachable Guacamole -> 502
    monkeypatch.setattr(settings, "GUACAMOLE_URL", "http://127.0.0.1:9/guacamole")
    monkeypatch.setattr(settings, "GUACAMOLE_PUBLIC_URL", "https://guac.lan/guacamole")
    monkeypatch.setattr(settings, "GUACAMOLE_JSON_SECRET_KEY", hex_key)

    mock_err_client = AsyncMock()
    mock_err_client.post.side_effect = httpx.ConnectError("refused")
    mock_cm_err = MagicMock()
    mock_cm_err.__aenter__ = AsyncMock(return_value=mock_err_client)
    mock_cm_err.__aexit__ = AsyncMock(return_value=False)
    with patch("app.services.guacamole_service.httpx.AsyncClient", return_value=mock_cm_err):
        bad = c.post(f"/api/rdp/profiles/{rid}/connect", headers=h1)
    assert bad.status_code == 502

    # Mocked healthy Guacamole /api/tokens -> returns real auth-json client_url + tracks RdpSession
    mock_resp = MagicMock()
    mock_resp.status_code = 200
    mock_resp.json.return_value = {"authToken": "guac-tok-xyz"}
    mock_ok_client = AsyncMock()
    mock_ok_client.post.return_value = mock_resp
    mock_cm_ok = MagicMock()
    mock_cm_ok.__aenter__ = AsyncMock(return_value=mock_ok_client)
    mock_cm_ok.__aexit__ = AsyncMock(return_value=False)
    with patch("app.services.guacamole_service.httpx.AsyncClient", return_value=mock_cm_ok):
        ok = c.post(f"/api/rdp/profiles/{rid}/connect", headers=h1)
    assert ok.status_code == 200
    data = ok.json()
    assert data["client_url"].startswith("https://guac.lan/guacamole/#/client/")
    assert "token=guac-tok-xyz" in data["client_url"]
    assert "RdpSecret!99" not in ok.text
    assert hex_key not in ok.text

    # Verify form-encoded encrypted payload sent to /api/tokens decrypts cleanly to expected RDP params
    call_kwargs = mock_ok_client.post.call_args
    assert call_kwargs.args[0] == "http://127.0.0.1:9/guacamole/api/tokens"
    sent_b64 = call_kwargs.kwargs["data"]["data"]
    sent_ct = base64.b64decode(sent_b64)
    dec = Cipher(algorithms.AES(key_bytes), modes.CBC(b"\x00" * 16)).decryptor()
    pad = dec.update(sent_ct) + dec.finalize()
    up = padding.PKCS7(128).unpadder()
    s_raw = up.update(pad) + up.finalize()
    sent_payload = json.loads(s_raw[32:].decode("utf-8"))
    conn_params = next(iter(sent_payload["connections"].values()))["parameters"]
    assert conn_params["hostname"] == "192.0.2.55"
    assert conn_params["domain"] == "CORP"
    assert conn_params["width"] == "1280"
    assert conn_params["height"] == "720"
    assert conn_params["security"] == "nla"
    assert conn_params["ignore-cert"] == "false"
    assert conn_params["disable-copy"] == "true"
    assert conn_params["password"] == "RdpSecret!99"

    # Session appears in history and closes cleanly (also verify token_revoked via mocked DELETE)
    sess_uuid = data["session_uuid"]
    sess_list = c.get("/api/rdp/sessions", headers=h1).json()["items"]
    assert any(s["session_uuid"] == sess_uuid and s["status"] == "active" for s in sess_list)
    assert c.post(f"/api/rdp/sessions/{sess_uuid}/close", headers=h2).status_code == 403

    mock_del_resp = MagicMock()
    mock_del_resp.status_code = 204
    mock_del_client = AsyncMock()
    mock_del_client.delete.return_value = mock_del_resp
    mock_cm_del = MagicMock()
    mock_cm_del.__aenter__ = AsyncMock(return_value=mock_del_client)
    mock_cm_del.__aexit__ = AsyncMock(return_value=False)
    with patch("app.services.guacamole_service.httpx.AsyncClient", return_value=mock_cm_del):
        close_res = c.post(f"/api/rdp/sessions/{sess_uuid}/close", headers=h1)
    assert close_res.status_code == 200
    assert close_res.json()["token_revoked"] is True
    assert mock_del_client.delete.call_args.args[0].endswith("/api/tokens/guac-tok-xyz")

    # TCP-only test explicitly distinguishes TCP reachability from RDP auth
    with patch("app.api.rdp.test_tcp_connectivity", return_value=(True, "TCP 3389 OK")):
        tcp_res = c.post(f"/api/rdp/profiles/{rid}/test", headers=h1)
    assert tcp_res.status_code == 200
    assert tcp_res.json()["tcp_reachable"] is True
    assert tcp_res.json()["rdp_auth_verified"] is False
    assert tcp_res.json()["check_level"] == "tcp_only"

    assert c.delete(f"/api/rdp/profiles/{rid}", headers=h1).status_code == 204


def test_resize_protocol_strict_startup_recovery_sftp_cleanup_tunnel_conflicts_and_gateway_health(
    real_ssh_env, monkeypatch
):
    from app.services.terminal_service import (
        parse_resize_message,
        recover_stale_remote_access_state,
        sanitize_sftp_filename,
    )

    # 1. Strict resize protocol parser
    assert parse_resize_message('{"resize":{"cols":120,"rows":32}}') == (120, 32)
    assert parse_resize_message('{"resize":{"cols":500,"rows":2}}') == (400, 5)
    assert parse_resize_message('{"resize":{"cols":120,"rows":32},"extra":1}') is None
    assert parse_resize_message('{"resize":{"cols":"120","rows":32}}') is None
    assert parse_resize_message('{"resize":{"cols":true,"rows":32}}') is None
    assert parse_resize_message('echo \'{"resize":{"cols":120,"rows":32}}\'') is None

    # Filename sanitization for Content-Disposition
    assert "\r" not in sanitize_sftp_filename('evil\r\n"name.txt')
    assert '"' not in sanitize_sftp_filename('evil\r\n"name.txt')

    c = real_ssh_env["client"]
    h1 = real_ssh_env["admin1_headers"]
    hid = real_ssh_env["linux_host_id"]
    win_id = real_ssh_env["win_host_id"]
    ssh_port = real_ssh_env["ssh_port"]
    echo_port = real_ssh_env["echo_port"]
    sftp_root: Path = real_ssh_env["sftp_root"]

    # 2. Remote access health endpoint returns real counts
    rh = c.get("/api/terminal/health", headers=h1)
    assert rh.status_code == 200
    assert rh.json()["total_linux_hosts"] >= 1
    assert rh.json()["verified_linux_hosts"] >= 1

    # 3. Initial cols/rows + literal JSON shell input echoed (not swallowed as resize)
    p_res = c.post(
        "/api/terminal/profiles",
        headers=h1,
        json={
            "name": "P21-StrictProto",
            "host_id": hid,
            "ssh_username": "p21user",
            "ssh_port": ssh_port,
            "auth_method": "password",
            "password": "StrongSshPass!42",
        },
    )
    assert p_res.status_code == 201
    pid = p_res.json()["id"]

    conn = c.post(f"/api/terminal/profiles/{pid}/connect", headers=h1)
    su, tk = conn.json()["session_uuid"], conn.json()["ws_ticket"]
    with c.websocket_connect(
        f"/ws/terminal/{su}?ticket={tk}&cols=95&rows=28",
        headers={"origin": "http://localhost:5173"},
    ) as ws:
        assert "Connected to" in ws.receive_text()
        literal = 'echo \'{"resize":{"cols":80,"rows":24}}\'\n'
        ws.send_text(literal)
        collected = ""
        for _ in range(10):
            collected += ws.receive_text()
            if 'ECHO:echo \'{"resize":{"cols":80,"rows":24}}\'' in collected:
                break
        assert 'ECHO:echo \'{"resize":{"cols":80,"rows":24}}\'' in collected

    # 4. SFTP upload exceeding limit returns 413 AND removes partial remote file
    settings = get_settings()
    orig_max = settings.SFTP_MAX_UPLOAD_BYTES
    monkeypatch.setattr(settings, "SFTP_MAX_UPLOAD_BYTES", 16)
    try:
        too_big = c.post(
            f"/api/terminal/sftp/{hid}/upload?remote_path=/oversized.bin&profile_id={pid}",
            headers=h1,
            files={"file": ("oversized.bin", b"X" * 64, "application/octet-stream")},
        )
        assert too_big.status_code == 413
        assert not (sftp_root / "oversized.bin").exists()
    finally:
        monkeypatch.setattr(settings, "SFTP_MAX_UPLOAD_BYTES", orig_max)

    # Streaming download includes Content-Length and nosniff headers
    ok_up = c.post(
        f"/api/terminal/sftp/{hid}/upload?remote_path=/stream_test.txt&profile_id={pid}",
        headers=h1,
        files={"file": ("stream_test.txt", b"streamed-bytes", "text/plain")},
    )
    assert ok_up.status_code == 200
    dl = c.get(f"/api/terminal/sftp/{hid}/download?path=/stream_test.txt&profile_id={pid}", headers=h1)
    assert dl.status_code == 200
    assert dl.content == b"streamed-bytes"
    assert dl.headers.get("content-length") == str(len(b"streamed-bytes"))
    assert dl.headers.get("x-content-type-options") == "nosniff"
    c.post(
        f"/api/terminal/sftp/{hid}/delete",
        headers=h1,
        json={"path": "/stream_test.txt", "confirmed": True, "profile_id": pid},
    )

    # 5. Tunnel port conflict (409) & edit rules (409 when active, 200 when stopped)
    shared_port = _free_port()
    tp1 = c.post(
        "/api/terminal/tunnels/profiles",
        headers=h1,
        json={
            "name": "P21-Conflict-1",
            "host_id": hid,
            "profile_id": pid,
            "ssh_username": "p21user",
            "ssh_port": ssh_port,
            "tunnel_type": "local",
            "bind_address": "127.0.0.1",
            "listen_port": shared_port,
            "target_host": "127.0.0.1",
            "target_port": echo_port,
        },
    )
    tp2 = c.post(
        "/api/terminal/tunnels/profiles",
        headers=h1,
        json={
            "name": "P21-Conflict-2",
            "host_id": hid,
            "profile_id": pid,
            "ssh_username": "p21user",
            "ssh_port": ssh_port,
            "tunnel_type": "local",
            "bind_address": "127.0.0.1",
            "listen_port": shared_port,
            "target_host": "127.0.0.1",
            "target_port": echo_port,
        },
    )
    t1_id, t2_id = tp1.json()["id"], tp2.json()["id"]
    assert c.post(f"/api/terminal/tunnels/profiles/{t1_id}/start", headers=h1).status_code == 200
    assert c.post(f"/api/terminal/tunnels/profiles/{t2_id}/start", headers=h1).status_code == 409
    assert (
        c.put(
            f"/api/terminal/tunnels/profiles/{t1_id}",
            headers=h1,
            json={
                "name": "P21-Conflict-1",
                "host_id": hid,
                "profile_id": pid,
                "ssh_username": "p21user",
                "ssh_port": ssh_port,
                "tunnel_type": "local",
                "bind_address": "127.0.0.1",
                "listen_port": shared_port,
                "target_host": "127.0.0.1",
                "target_port": echo_port,
            },
        ).status_code
        == 409
    )
    assert c.post(f"/api/terminal/tunnels/profiles/{t1_id}/stop", headers=h1).status_code == 200
    upd_tp = c.put(
        f"/api/terminal/tunnels/profiles/{t1_id}",
        headers=h1,
        json={
            "name": "P21-Conflict-1-Renamed",
            "host_id": hid,
            "profile_id": pid,
            "ssh_username": "p21user",
            "ssh_port": ssh_port,
            "tunnel_type": "local",
            "bind_address": "127.0.0.1",
            "listen_port": _free_port(),
            "target_host": "127.0.0.1",
            "target_port": echo_port,
        },
    )
    assert upd_tp.status_code == 200
    assert upd_tp.json()["name"] == "P21-Conflict-1-Renamed"

    # 6. Startup recovery cleans stale terminal, tunnel, and RDP records
    db = SessionLocal()
    try:
        stale_sess = RemoteTerminalSession(
            session_uuid="stale-term-p21",
            host_id=hid,
            user_id=real_ssh_env["admin1_id"],
            ssh_username="p21user",
            ssh_port=ssh_port,
            status="active",
        )
        stale_rdp = RdpSession(
            session_uuid="stale-rdp-p21",
            host_id=win_id,
            user_id=real_ssh_env["admin1_id"],
            guacamole_connection_id="stale-conn",
            status="active",
        )
        tp_row = db.query(SshTunnelProfile).filter(SshTunnelProfile.id == t1_id).first()
        tp_row.status = "active"
        tp_row.active_tunnel_id = "orphan-tid"
        db.add_all([stale_sess, stale_rdp])
        db.commit()

        rec = recover_stale_remote_access_state(db)
        assert rec["terminal_sessions"] >= 1
        assert rec["tunnel_profiles"] >= 1
        assert rec["rdp_sessions"] >= 1

        db.expire_all()
        assert db.query(RemoteTerminalSession).filter_by(session_uuid="stale-term-p21").first().status == "failed"
        assert db.query(RdpSession).filter_by(session_uuid="stale-rdp-p21").first().status == "closed"
        assert db.query(SshTunnelProfile).filter_by(id=t1_id).first().status == "stopped"
    finally:
        db.close()

    # 7. Guacamole gateway health probe (unconfigured, internal hostname warning, ready)
    monkeypatch.setattr(settings, "GUACAMOLE_URL", "")
    monkeypatch.setattr(settings, "GUACAMOLE_PUBLIC_URL", "")
    monkeypatch.setattr(settings, "GUACAMOLE_JSON_SECRET_KEY", "")
    unconf = c.get("/api/rdp/gateway/health", headers=h1)
    assert unconf.status_code == 200
    assert unconf.json()["api_tokens_status"] == "unconfigured"

    hex_key = "00112233445566778899aabbccddeeff"
    monkeypatch.setattr(settings, "GUACAMOLE_URL", "http://127.0.0.1:8088/guacamole")
    monkeypatch.setattr(settings, "GUACAMOLE_PUBLIC_URL", "http://guacamole:8080/guacamole")
    monkeypatch.setattr(settings, "GUACAMOLE_JSON_SECRET_KEY", hex_key)

    mock_get_resp = MagicMock(status_code=200)
    mock_tok_resp = MagicMock(status_code=403)
    mock_hc = AsyncMock()
    mock_hc.get.return_value = mock_get_resp
    mock_hc.post.return_value = mock_tok_resp
    mock_cm = MagicMock()
    mock_cm.__aenter__ = AsyncMock(return_value=mock_hc)
    mock_cm.__aexit__ = AsyncMock(return_value=False)
    with patch("app.services.guacamole_service.httpx.AsyncClient", return_value=mock_cm):
        gh_internal = c.get("/api/rdp/gateway/health", headers=h1).json()
    assert gh_internal["reachable"] is True
    assert gh_internal["api_tokens_status"] == "ready"
    assert gh_internal["public_url_browser_safe"] is False

    monkeypatch.setattr(settings, "GUACAMOLE_PUBLIC_URL", "https://nexusops.lan/guacamole")
    with patch("app.services.guacamole_service.httpx.AsyncClient", return_value=mock_cm):
        gh_ok = c.get("/api/rdp/gateway/health", headers=h1).json()
    assert gh_ok["public_url_browser_safe"] is True
    assert gh_ok["error"] is None

    c.delete(f"/api/terminal/tunnels/profiles/{t1_id}", headers=h1)
    c.delete(f"/api/terminal/tunnels/profiles/{t2_id}", headers=h1)
    c.delete(f"/api/terminal/profiles/{pid}", headers=h1)
