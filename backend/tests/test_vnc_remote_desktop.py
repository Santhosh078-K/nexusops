import asyncio
import base64
import hashlib
import hmac
import json
import socket
import threading
from unittest.mock import AsyncMock, MagicMock, patch

import httpx
import pytest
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
    InventoryHost,
    User,
    VncConnectionProfile,
    VncSession,
)
from app.services.terminal_service import recover_stale_remote_access_state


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
                password_hash=get_password_hash("VncTestPass!123"),
                role=role,
                is_active=True,
            )
            db.add(user)
            db.commit()
            db.refresh(user)
        uid = user.id
    finally:
        db.close()
    return uid, {"Authorization": f"Bearer {create_access_token(subject=username, role=role)}"}


def _decrypt_guac_payload(b64_ct: str, hex_key: str) -> dict:
    key_bytes = bytes.fromhex(hex_key)
    ct = base64.b64decode(b64_ct)
    dec = Cipher(algorithms.AES(key_bytes), modes.CBC(b"\x00" * 16)).decryptor()
    padded = dec.update(ct) + dec.finalize()
    unpadder = padding.PKCS7(128).unpadder()
    signed = unpadder.update(padded) + unpadder.finalize()
    sig, raw_json = signed[:32], signed[32:]
    expected_sig = hmac.new(key_bytes, raw_json, hashlib.sha256).digest()
    assert hmac.compare_digest(sig, expected_sig)
    return json.loads(raw_json.decode("utf-8"))


@pytest.fixture(scope="module")
def vnc_env():
    """Disposable loopback RFB 3.8 banner server + non-RFB TCP listener + DB fixtures."""
    rfb_port = _free_port()
    non_rfb_port = _free_port()
    closed_port = _free_port()
    loop = asyncio.new_event_loop()
    ready = threading.Event()
    servers = []

    async def _rfb_handler(reader: asyncio.StreamReader, writer: asyncio.StreamWriter):
        try:
            writer.write(b"RFB 003.008\n")
            await writer.drain()
            await asyncio.sleep(0.05)
        finally:
            writer.close()

    async def _plain_handler(reader: asyncio.StreamReader, writer: asyncio.StreamWriter):
        try:
            writer.write(b"NOT_VNC_OK\n")
            await writer.drain()
            await asyncio.sleep(0.05)
        finally:
            writer.close()

    async def _run():
        s1 = await asyncio.start_server(_rfb_handler, "127.0.0.1", rfb_port)
        s2 = await asyncio.start_server(_plain_handler, "127.0.0.1", non_rfb_port)
        servers.extend([s1, s2])
        ready.set()
        await asyncio.gather(s1.wait_closed(), s2.wait_closed())

    t = threading.Thread(
        target=lambda: (asyncio.set_event_loop(loop), loop.run_until_complete(_run())),
        daemon=True,
    )
    t.start()
    assert ready.wait(timeout=5)

    db = SessionLocal()
    try:
        init_db(db)
        a1_id, a1_hdr = _make_user("vnc_admin_a", "administrator")
        a2_id, a2_hdr = _make_user("vnc_admin_b", "administrator")
        _, op_hdr = _make_user("vnc_operator", "operator")

        inv_host = InventoryHost(
            hostname="vnc-inv-linux",
            ip_address="127.0.0.1",
            operating_system="Ubuntu 24.04",
            connection_type="ssh",
            status="online",
        )
        db.add(inv_host)
        db.commit()
        db.refresh(inv_host)
        inv_host_id = inv_host.id
    finally:
        db.close()

    with TestClient(app) as client:
        yield {
            "client": client,
            "rfb_port": rfb_port,
            "non_rfb_port": non_rfb_port,
            "closed_port": closed_port,
            "inv_host_id": inv_host_id,
            "a1_id": a1_id,
            "a1_hdr": a1_hdr,
            "a2_id": a2_id,
            "a2_hdr": a2_hdr,
            "op_hdr": op_hdr,
        }

    # Cleanup database rows
    db = SessionLocal()
    try:
        db.query(VncSession).filter(VncSession.user_id.in_([a1_id, a2_id])).delete(synchronize_session=False)
        db.query(VncConnectionProfile).filter(
            VncConnectionProfile.created_by.in_([a1_id, a2_id])
        ).delete(synchronize_session=False)
        db.query(AuditLog).filter(AuditLog.user_id.in_([a1_id, a2_id])).delete(synchronize_session=False)
        db.query(InventoryHost).filter(InventoryHost.id == inv_host_id).delete()
        db.query(User).filter(User.username.in_(["vnc_admin_a", "vnc_admin_b", "vnc_operator"])).delete(
            synchronize_session=False
        )
        db.commit()
    finally:
        db.close()

    def _stop():
        for s in servers:
            s.close()

    loop.call_soon_threadsafe(_stop)
    t.join(timeout=3)


def test_vnc_crud_hosts_display_port_encryption_and_rbac(vnc_env):
    c = vnc_env["client"]
    h1 = vnc_env["a1_hdr"]
    h2 = vnc_env["a2_hdr"]
    op = vnc_env["op_hdr"]
    inv_id = vnc_env["inv_host_id"]

    # Operator blocked across VNC endpoints
    assert c.get("/api/vnc/hosts", headers=op).status_code == 403
    assert c.get("/api/vnc/profiles", headers=op).status_code == 403
    assert c.get("/api/vnc/sessions", headers=op).status_code == 403

    # Inventory candidate hosts never assume VNC is installed
    hosts = c.get("/api/vnc/hosts", headers=h1).json()
    match = next(h for h in hosts if h["id"] == inv_id)
    assert match["source"] == "inventory"
    assert match["vnc_detected"] is False

    # Create manual host profile with display_number=1 -> effective_port=5901
    p_manual = c.post(
        "/api/vnc/profiles",
        headers=h1,
        json={
            "name": "VNC-Manual-Lab",
            "host_source": "manual",
            "target_host": "192.168.50.25",
            "display_number": 1,
            "server_type": "tigervnc",
            "auth_mode": "vnc_password",
            "encryption_mode": "standard",
            "password": "VncSecretPassword!88",
            "color_depth": 16,
            "read_only": True,
            "clipboard_enabled": False,
        },
    )
    assert p_manual.status_code == 201
    mid = p_manual.json()["id"]
    assert p_manual.json()["host_source"] == "manual"
    assert p_manual.json()["effective_port"] == 5901
    assert p_manual.json()["has_password"] is True
    assert p_manual.json()["read_only"] is True
    assert "VncSecretPassword!88" not in p_manual.text

    # Stored ciphertext is encrypted, not plaintext
    db = SessionLocal()
    try:
        row = db.query(VncConnectionProfile).filter_by(id=mid).first()
        assert row.encrypted_password is not None
        assert "VncSecretPassword!88" not in row.encrypted_password
    finally:
        db.close()

    # Duplicate profile name rejected
    dup_name = c.post(
        "/api/vnc/profiles",
        headers=h1,
        json={"name": "VNC-Manual-Lab", "host_source": "manual", "target_host": "192.168.50.26"},
    )
    assert dup_name.status_code == 409

    # Mismatched port vs display_number rejected
    bad_disp = c.post(
        "/api/vnc/profiles",
        headers=h1,
        json={
            "name": "VNC-BadDisp",
            "host_source": "manual",
            "target_host": "192.168.50.26",
            "vnc_port": 5999,
            "display_number": 2,
        },
    )
    assert bad_disp.status_code == 400

    # Password never returned in list/get; update without password preserves existing password
    assert "VncSecretPassword!88" not in c.get("/api/vnc/profiles", headers=h1).text
    upd = c.put(f"/api/vnc/profiles/{mid}", headers=h1, json={"color_depth": 24, "compress_level": 7})
    assert upd.status_code == 200
    assert upd.json()["color_depth"] == 24
    assert upd.json()["has_password"] is True

    # Favourite, duplicate, credential rotation
    assert c.post(f"/api/vnc/profiles/{mid}/favorite", headers=h1).json()["is_favorite"] is True
    assert c.put(f"/api/vnc/profiles/{mid}/credentials", headers=h1, json={"password": "NewVncPassword!99"}).status_code == 200
    assert "NewVncPassword!99" not in c.get(f"/api/vnc/profiles/{mid}", headers=h1).text
    dup = c.post(f"/api/vnc/profiles/{mid}/duplicate", headers=h1)
    assert dup.status_code == 201
    did = dup.json()["id"]
    assert dup.json()["is_favorite"] is False

    # Multi-admin ownership isolation
    assert c.get(f"/api/vnc/profiles/{mid}", headers=h2).status_code == 403
    assert c.put(f"/api/vnc/profiles/{mid}", headers=h2, json={"read_only": False}).status_code == 403
    assert c.post(f"/api/vnc/profiles/{mid}/favorite", headers=h2).status_code == 403
    assert c.post(f"/api/vnc/profiles/{mid}/duplicate", headers=h2).status_code == 403
    assert c.post(f"/api/vnc/profiles/{mid}/test", headers=h2).status_code == 403
    assert c.post(f"/api/vnc/profiles/{mid}/connect", headers=h2).status_code == 403
    assert c.delete(f"/api/vnc/profiles/{mid}", headers=h2).status_code == 403

    assert c.delete(f"/api/vnc/profiles/{did}", headers=h1).status_code == 204
    assert c.delete(f"/api/vnc/profiles/{mid}", headers=h1).status_code == 204


def test_vnc_ssrf_validation_and_no_silent_encryption_downgrade(vnc_env, monkeypatch):
    c = vnc_env["client"]
    h1 = vnc_env["a1_hdr"]

    # SSRF / invalid destinations & ports rejected
    for bad_host in ["169.254.169.254", "0.0.0.0", "guacd", "http://192.168.1.5", "bad host/path"]:
        r = c.post(
            "/api/vnc/profiles",
            headers=h1,
            json={"name": f"Bad-{bad_host[:8]}", "host_source": "manual", "target_host": bad_host},
        )
        assert r.status_code in {400, 403}, f"Expected reject for {bad_host}, got {r.status_code}"

    # guacd internal port 4822 blocked
    assert (
        c.post(
            "/api/vnc/profiles",
            headers=h1,
            json={"name": "BadGuacdPort", "host_source": "manual", "target_host": "127.0.0.1", "vnc_port": 4822},
        ).status_code
        == 403
    )

    # ssh_tunnel encryption mode rejects non-loopback target
    assert (
        c.post(
            "/api/vnc/profiles",
            headers=h1,
            json={
                "name": "BadTunnelNonLoop",
                "host_source": "manual",
                "target_host": "192.168.10.20",
                "encryption_mode": "ssh_tunnel",
            },
        ).status_code
        == 400
    )

    # VNC_ALLOWED_TARGETS allowlist enforced
    settings = get_settings()
    monkeypatch.setattr(settings, "VNC_ALLOWED_TARGETS", "10.0.0.5:5900")
    assert (
        c.post(
            "/api/vnc/profiles",
            headers=h1,
            json={"name": "BlockedByAllowlist", "host_source": "manual", "target_host": "10.0.0.6"},
        ).status_code
        == 403
    )
    monkeypatch.setattr(settings, "VNC_ALLOWED_TARGETS", "")

    # tls_required fails closed when GUACAMOLE_VNC_TLS_SUPPORTED is false (never silent downgrade)
    monkeypatch.setattr(settings, "GUACAMOLE_VNC_TLS_SUPPORTED", False)
    tls_prof = c.post(
        "/api/vnc/profiles",
        headers=h1,
        json={
            "name": "VNC-TlsRequired",
            "host_source": "manual",
            "target_host": "192.168.10.30",
            "encryption_mode": "tls_required",
            "auth_mode": "vnc_password",
            "password": "Pass!",
        },
    )
    assert tls_prof.status_code == 201
    tid = tls_prof.json()["id"]
    tls_conn = c.post(f"/api/vnc/profiles/{tid}/connect", headers=h1)
    assert tls_conn.status_code == 400
    assert "downgrade" in tls_conn.json()["detail"].lower()
    c.delete(f"/api/vnc/profiles/{tid}", headers=h1)

    # Missing password fails closed
    nopw = c.post(
        "/api/vnc/profiles",
        headers=h1,
        json={
            "name": "VNC-MissingPass",
            "host_source": "manual",
            "target_host": "127.0.0.1",
            "auth_mode": "vnc_password",
        },
    )
    nid = nopw.json()["id"]
    assert c.post(f"/api/vnc/profiles/{nid}/connect", headers=h1).status_code == 400
    c.delete(f"/api/vnc/profiles/{nid}", headers=h1)


def test_vnc_rfb_banner_probe_honesty(vnc_env):
    c = vnc_env["client"]
    h1 = vnc_env["a1_hdr"]
    inv_id = vnc_env["inv_host_id"]

    # 1. Real disposable RFB 3.8 banner listener
    p_rfb = c.post(
        "/api/vnc/profiles",
        headers=h1,
        json={
            "name": "VNC-RfbProbe",
            "host_source": "inventory",
            "host_id": inv_id,
            "vnc_port": vnc_env["rfb_port"],
            "encryption_mode": "ssh_tunnel",
            "auth_mode": "none",
        },
    ).json()["id"]
    rfb_res = c.post(f"/api/vnc/profiles/{p_rfb}/test", headers=h1)
    assert rfb_res.status_code == 200
    assert rfb_res.json()["tcp_reachable"] is True
    assert rfb_res.json()["rfb_detected"] is True
    assert rfb_res.json()["rfb_version"] == "003.008"
    assert rfb_res.json()["vnc_auth_verified"] is False
    assert rfb_res.json()["check_level"] == "rfb_banner"

    # 2. Non-RFB TCP listener -> honestly reports tcp_only (rfb_detected=False)
    p_plain = c.post(
        "/api/vnc/profiles",
        headers=h1,
        json={
            "name": "VNC-PlainTcp",
            "host_source": "manual",
            "target_host": "127.0.0.1",
            "vnc_port": vnc_env["non_rfb_port"],
            "auth_mode": "none",
        },
    ).json()["id"]
    plain_res = c.post(f"/api/vnc/profiles/{p_plain}/test", headers=h1)
    assert plain_res.status_code == 200
    assert plain_res.json()["tcp_reachable"] is True
    assert plain_res.json()["rfb_detected"] is False
    assert plain_res.json()["vnc_auth_verified"] is False
    assert plain_res.json()["check_level"] == "tcp_only"

    # 3. Unreachable port -> 502
    p_closed = c.post(
        "/api/vnc/profiles",
        headers=h1,
        json={
            "name": "VNC-Closed",
            "host_source": "manual",
            "target_host": "127.0.0.1",
            "vnc_port": vnc_env["closed_port"],
            "auth_mode": "none",
        },
    ).json()["id"]
    assert c.post(f"/api/vnc/profiles/{p_closed}/test", headers=h1).status_code == 502

    for pid in (p_rfb, p_plain, p_closed):
        c.delete(f"/api/vnc/profiles/{pid}", headers=h1)


def test_vnc_guacamole_provisioning_multi_session_revocation_and_recovery(vnc_env, monkeypatch):
    c = vnc_env["client"]
    h1 = vnc_env["a1_hdr"]
    h2 = vnc_env["a2_hdr"]
    settings = get_settings()
    hex_key = "00112233445566778899aabbccddeeff"

    p1 = c.post(
        "/api/vnc/profiles",
        headers=h1,
        json={
            "name": "VNC-Multi-1",
            "host_source": "manual",
            "target_host": "127.0.0.1",
            "vnc_port": 5901,
            "server_type": "realvnc",
            "auth_mode": "username_password",
            "encryption_mode": "ssh_tunnel",
            "username": "desktopuser",
            "password": "RealVncSecret!1",
            "color_depth": 24,
            "read_only": True,
            "clipboard_enabled": False,
            "compress_level": 6,
            "cursor_mode": "remote",
        },
    ).json()["id"]

    p2 = c.post(
        "/api/vnc/profiles",
        headers=h1,
        json={
            "name": "VNC-Multi-2",
            "host_source": "manual",
            "target_host": "192.168.10.44",
            "vnc_port": 5900,
            "server_type": "tightvnc",
            "auth_mode": "vnc_password",
            "encryption_mode": "standard",
            "password": "TightSecret!2",
        },
    ).json()["id"]

    # Unconfigured Guacamole -> 503
    monkeypatch.setattr(settings, "GUACAMOLE_URL", "")
    monkeypatch.setattr(settings, "GUACAMOLE_JSON_SECRET_KEY", "")
    assert c.post(f"/api/vnc/profiles/{p1}/connect", headers=h1).status_code == 503

    # Gateway health includes vnc_tls_supported
    gh = c.get("/api/vnc/gateway/health", headers=h1)
    assert gh.status_code == 200
    assert "vnc_tls_supported" in gh.json()

    # Unreachable Guacamole -> 502
    monkeypatch.setattr(settings, "GUACAMOLE_URL", "http://127.0.0.1:8088/guacamole")
    monkeypatch.setattr(settings, "GUACAMOLE_PUBLIC_URL", "https://nexusops.lan/guacamole")
    monkeypatch.setattr(settings, "GUACAMOLE_JSON_SECRET_KEY", hex_key)

    mock_err_client = AsyncMock()
    mock_err_client.post.side_effect = httpx.ConnectError("refused")
    cm_err = MagicMock()
    cm_err.__aenter__ = AsyncMock(return_value=mock_err_client)
    cm_err.__aexit__ = AsyncMock(return_value=False)
    with patch("app.services.guacamole_service.httpx.AsyncClient", return_value=cm_err):
        assert c.post(f"/api/vnc/profiles/{p1}/connect", headers=h1).status_code == 502

    # Mocked healthy Guacamole -> 2 simultaneous independent sessions
    captured_payloads = []
    tokens = iter(["vnc-tok-1", "vnc-tok-2"])

    async def _fake_post(url, data=None):
        captured_payloads.append((url, _decrypt_guac_payload(data["data"], hex_key)))
        r = MagicMock(status_code=200)
        r.json.return_value = {"authToken": next(tokens)}
        return r

    mock_ok_client = AsyncMock()
    mock_ok_client.post.side_effect = _fake_post
    cm_ok = MagicMock()
    cm_ok.__aenter__ = AsyncMock(return_value=mock_ok_client)
    cm_ok.__aexit__ = AsyncMock(return_value=False)

    with patch("app.services.guacamole_service.httpx.AsyncClient", return_value=cm_ok):
        s1 = c.post(f"/api/vnc/profiles/{p1}/connect", headers=h1)
        s2 = c.post(f"/api/vnc/profiles/{p2}/connect", headers=h1)

    assert s1.status_code == 200 and s2.status_code == 200
    assert "RealVncSecret!1" not in s1.text and hex_key not in s1.text
    assert "TightSecret!2" not in s2.text and hex_key not in s2.text
    assert "token=vnc-tok-1" in s1.json()["client_url"]
    assert "token=vnc-tok-2" in s2.json()["client_url"]

    # Verify exact Guacamole VNC protocol parameters encrypted in both payloads
    _, pl1 = captured_payloads[0]
    conn1 = next(iter(pl1["connections"].values()))
    assert conn1["protocol"] == "vnc"
    assert conn1["parameters"]["hostname"] == "127.0.0.1"
    assert conn1["parameters"]["port"] == "5901"
    assert conn1["parameters"]["username"] == "desktopuser"
    assert conn1["parameters"]["password"] == "RealVncSecret!1"
    assert conn1["parameters"]["read-only"] == "true"
    assert conn1["parameters"]["disable-copy"] == "true"
    assert conn1["parameters"]["disable-paste"] == "true"
    assert conn1["parameters"]["compress-level"] == "6"
    assert conn1["parameters"]["cursor"] == "remote"

    _, pl2 = captured_payloads[1]
    conn2 = next(iter(pl2["connections"].values()))
    assert conn2["protocol"] == "vnc"
    assert "username" not in conn2["parameters"]
    assert conn2["parameters"]["password"] == "TightSecret!2"
    assert conn2["parameters"]["read-only"] == "false"

    # Admin B cannot close Admin A's session
    s1_uuid, s2_uuid = s1.json()["session_uuid"], s2.json()["session_uuid"]
    assert c.post(f"/api/vnc/sessions/{s1_uuid}/close", headers=h2).status_code == 403

    # Closing session 1 revokes token 1 while session 2 remains active
    del_resp = MagicMock(status_code=204)
    mock_del_client = AsyncMock()
    mock_del_client.delete.return_value = del_resp
    cm_del = MagicMock()
    cm_del.__aenter__ = AsyncMock(return_value=mock_del_client)
    cm_del.__aexit__ = AsyncMock(return_value=False)
    with patch("app.services.guacamole_service.httpx.AsyncClient", return_value=cm_del):
        cl1 = c.post(f"/api/vnc/sessions/{s1_uuid}/close", headers=h1)
    assert cl1.status_code == 200 and cl1.json()["token_revoked"] is True
    assert mock_del_client.delete.call_args.args[0].endswith("/api/tokens/vnc-tok-1")

    sess_items = c.get("/api/vnc/sessions", headers=h1).json()["items"]
    st_map = {it["session_uuid"]: it["status"] for it in sess_items}
    assert st_map[s1_uuid] == "closed"
    assert st_map[s2_uuid] == "active"

    # Startup recovery closes remaining orphaned active session 2
    db = SessionLocal()
    try:
        rec = recover_stale_remote_access_state(db)
        assert rec["vnc_sessions"] >= 1
        db.expire_all()
        assert db.query(VncSession).filter_by(session_uuid=s2_uuid).first().status == "closed"
    finally:
        db.close()

    c.delete(f"/api/vnc/profiles/{p1}", headers=h1)
    c.delete(f"/api/vnc/profiles/{p2}", headers=h1)


def test_vnc_managed_ssh_tunnel_real_asyncssh_duplicate_block_and_cleanup(vnc_env, monkeypatch):
    """Test real AsyncSSH local port forward -> disposable loopback RFB 3.8 server."""
    import asyncssh
    from app.models.models import ConnectionProfile, SshHostFingerprint
    from app.services.vnc_tunnel_service import _ACTIVE_VNC_TUNNELS

    c = vnc_env["client"]
    h1 = vnc_env["a1_hdr"]
    a1_id = vnc_env["a1_id"]
    rfb_port = vnc_env["rfb_port"]
    settings = get_settings()
    hex_key = "00112233445566778899aabbccddeeff"

    ssh_port = _free_port()
    host_key = asyncssh.generate_private_key("ssh-ed25519")
    host_fp = host_key.get_fingerprint("sha256")

    class _TestSshServer(asyncssh.SSHServer):
        def begin_auth(self, username):
            return True

        def password_auth_supported(self):
            return True

        def validate_password(self, username, password):
            return username == "vncssh" and password == "SshTunnelPass!1"

        def connection_requested(self, dest_host, dest_port, orig_host, orig_port):
            return dest_host in {"127.0.0.1", "localhost"} and dest_port == rfb_port

    loop = asyncio.new_event_loop()
    ready = threading.Event()
    holder = {}

    async def _run_ssh():
        srv = await asyncssh.create_server(
            _TestSshServer,
            "127.0.0.1",
            ssh_port,
            server_host_keys=[host_key],
        )
        holder["srv"] = srv
        ready.set()
        await srv.wait_closed()

    t = threading.Thread(
        target=lambda: (asyncio.set_event_loop(loop), loop.run_until_complete(_run_ssh())),
        daemon=True,
    )
    t.start()
    assert ready.wait(timeout=5)

    db = SessionLocal()
    try:
        from app.services.enterprise_service import encrypt_secret

        ssh_host = InventoryHost(
            hostname="vnc-ssh-bastion",
            ip_address="127.0.0.1",
            operating_system="Kali Linux",
            connection_type="ssh",
            status="online",
            is_active=True,
        )
        db.add(ssh_host)
        db.flush()
        ssh_prof = ConnectionProfile(
            name="VNC-Test-SSH-Prof",
            host_id=ssh_host.id,
            ssh_username="vncssh",
            ssh_port=ssh_port,
            auth_method="password",
            encrypted_password=encrypt_secret("SshTunnelPass!1"),
            created_by=a1_id,
        )
        db.add(ssh_prof)
        db.flush()
        db.commit()
        ssh_host_id, ssh_prof_id = ssh_host.id, ssh_prof.id
    finally:
        db.close()

    monkeypatch.setattr(settings, "GUACAMOLE_TUNNEL_BIND_HOST", "127.0.0.1")
    monkeypatch.setattr(settings, "GUACAMOLE_TUNNEL_TARGET_HOST", "127.0.0.1")
    monkeypatch.setattr(settings, "GUACAMOLE_URL", "http://127.0.0.1:8088/guacamole")
    monkeypatch.setattr(settings, "GUACAMOLE_PUBLIC_URL", "http://localhost:8088/guacamole")
    monkeypatch.setattr(settings, "GUACAMOLE_JSON_SECRET_KEY", hex_key)

    vnc_prof_id = None
    try:
        # Non-loopback target_host is accepted when ssh_profile_id is supplied
        created = c.post(
            "/api/vnc/profiles",
            headers=h1,
            json={
                "name": "VNC-Managed-SSH-Kali",
                "host_source": "manual",
                "target_host": "192.168.56.10",
                "display_number": 1,
                "vnc_port": rfb_port - 0,  # override below by clearing display
                "server_type": "tigervnc",
                "auth_mode": "vnc_password",
                "encryption_mode": "ssh_tunnel",
                "ssh_profile_id": ssh_prof_id,
                "remote_vnc_host": "127.0.0.1",
                "password": "VncSecretPassword!88",
            },
        )
        # Mismatched display_number vs rfb_port returns 400 -> create without display_number
        assert created.status_code == 400
        created = c.post(
            "/api/vnc/profiles",
            headers=h1,
            json={
                "name": "VNC-Managed-SSH-Kali",
                "host_source": "manual",
                "target_host": "192.168.56.10",
                "vnc_port": rfb_port,
                "server_type": "tigervnc",
                "auth_mode": "vnc_password",
                "encryption_mode": "ssh_tunnel",
                "ssh_profile_id": ssh_prof_id,
                "remote_vnc_host": "127.0.0.1",
                "password": "VncSecretPassword!88",
            },
        )
        assert created.status_code == 201
        vnc_prof_id = created.json()["id"]
        assert created.json()["ssh_profile_id"] == ssh_prof_id
        assert created.json()["ssh_fingerprint_verified"] is False

        # Unpinned SSH host fingerprint fails closed (403)
        assert c.post(f"/api/vnc/profiles/{vnc_prof_id}/test", headers=h1).status_code == 403
        assert c.post(f"/api/vnc/profiles/{vnc_prof_id}/connect", headers=h1).status_code == 403

        # Pin SSH host fingerprint
        db = SessionLocal()
        try:
            db.add(
                SshHostFingerprint(
                    host_id=ssh_host_id,
                    hostname="vnc-ssh-bastion",
                    ip_address="127.0.0.1",
                    port=ssh_port,
                    fingerprint_sha256=host_fp,
                    approved_by=a1_id,
                )
            )
            db.commit()
        finally:
            db.close()

        # Probe over SSH tunnel detects RFB 003.008
        probe = c.post(f"/api/vnc/profiles/{vnc_prof_id}/test", headers=h1)
        assert probe.status_code == 200
        assert probe.json()["check_level"] == "ssh_tunnel_rfb_banner"
        assert probe.json()["rfb_detected"] is True
        assert probe.json()["rfb_version"] == "003.008"
        assert probe.json()["ssh_connected"] is True

        # If Guacamole fails, SSH tunnel is immediately closed (no leaked listener)
        mock_err_client = AsyncMock()
        mock_err_client.post.side_effect = httpx.ConnectError("down")
        cm_err = MagicMock()
        cm_err.__aenter__ = AsyncMock(return_value=mock_err_client)
        cm_err.__aexit__ = AsyncMock(return_value=False)
        with patch("app.services.guacamole_service.httpx.AsyncClient", return_value=cm_err):
            fail_conn = c.post(f"/api/vnc/profiles/{vnc_prof_id}/connect", headers=h1)
        assert fail_conn.status_code == 502
        assert len(_ACTIVE_VNC_TUNNELS) == 0

        # Healthy Guacamole -> payload uses tunneled endpoint, NOT 192.168.56.10
        captured = []

        async def _fake_post(url, data=None):
            captured.append(_decrypt_guac_payload(data["data"], hex_key))
            r = MagicMock(status_code=200)
            r.json.return_value = {"authToken": "tun-tok-1"}
            return r

        mock_ok = AsyncMock()
        mock_ok.post.side_effect = _fake_post
        cm_ok = MagicMock()
        cm_ok.__aenter__ = AsyncMock(return_value=mock_ok)
        cm_ok.__aexit__ = AsyncMock(return_value=False)
        with patch("app.services.guacamole_service.httpx.AsyncClient", return_value=cm_ok):
            conn_res = c.post(f"/api/vnc/profiles/{vnc_prof_id}/connect", headers=h1)
        assert conn_res.status_code == 200
        body = conn_res.json()
        suuid = body["session_uuid"]
        assert body["ssh_tunneled"] is True
        assert body["tunnel_endpoint"].startswith("127.0.0.1:")
        t_port = int(body["tunnel_endpoint"].split(":")[1])

        guac_conn = next(iter(captured[0]["connections"].values()))
        assert guac_conn["protocol"] == "vnc"
        assert guac_conn["parameters"]["hostname"] == "127.0.0.1"
        assert guac_conn["parameters"]["port"] == str(t_port)

        # Duplicate active session on same profile is rejected (409)
        dup_sess = c.post(f"/api/vnc/profiles/{vnc_prof_id}/connect", headers=h1)
        assert dup_sess.status_code == 409

        # Close revokes Guacamole token AND closes SSH tunnel listener
        del_resp = MagicMock(status_code=204)
        mock_del = AsyncMock()
        mock_del.delete.return_value = del_resp
        cm_del = MagicMock()
        cm_del.__aenter__ = AsyncMock(return_value=mock_del)
        cm_del.__aexit__ = AsyncMock(return_value=False)
        with patch("app.services.guacamole_service.httpx.AsyncClient", return_value=cm_del):
            cl = c.post(f"/api/vnc/sessions/{suuid}/close", headers=h1)
        assert cl.status_code == 200
        assert cl.json()["token_revoked"] is True
        assert cl.json()["tunnel_closed"] is True
        assert suuid not in _ACTIVE_VNC_TUNNELS

        with pytest.raises(OSError):
            with socket.create_connection(("127.0.0.1", t_port), timeout=1):
                pass
    finally:
        if vnc_prof_id is not None:
            c.delete(f"/api/vnc/profiles/{vnc_prof_id}", headers=h1)
        db = SessionLocal()
        try:
            db.query(VncSession).filter(VncSession.user_id == a1_id).delete(synchronize_session=False)
            db.query(SshHostFingerprint).filter(SshHostFingerprint.host_id == ssh_host_id).delete()
            db.query(ConnectionProfile).filter(ConnectionProfile.id == ssh_prof_id).delete()
            db.query(InventoryHost).filter(InventoryHost.id == ssh_host_id).delete()
            db.commit()
        finally:
            db.close()
        loop.call_soon_threadsafe(holder["srv"].close)
        t.join(timeout=3)