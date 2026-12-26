import json
import time
import uuid
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from fastapi.testclient import TestClient

from app.core.database import SessionLocal
from app.core.init_db import init_db
from app.core.security import create_access_token, get_password_hash
from app.main import app
from app.models.models import (
    AIAgent,
    AIApproval,
    AIMessage,
    AIProvider,
    AISession,
    AISkill,
    AIToolCall,
    AuditLog,
    ConnectionProfile,
    InventoryHost,
    Playbook,
    User,
    VncConnectionProfile,
)
from app.services.ai.builtins import seed_ai_command_center
from app.services.ai.tools import execute_tool_with_timeout


@pytest.fixture(scope="module")
def client():
    db = SessionLocal()
    try:
        init_db(db)
        seed_ai_command_center(db)
    finally:
        db.close()
    with TestClient(app) as c:
        yield c


def _make_user_headers(role: str, suffix: str) -> tuple[dict, int, str]:
    uname = f"aicc_{role}_{suffix}"
    db = SessionLocal()
    try:
        u = db.query(User).filter(User.username == uname).first()
        if not u:
            u = User(
                username=uname,
                email=f"{uname}@nexusops.local",
                password_hash=get_password_hash("AiTest@123"),
                role=role,
                is_active=True,
            )
            db.add(u)
            db.commit()
            db.refresh(u)
        tok = create_access_token(subject=uname, role=role)
        return {"Authorization": f"Bearer {tok}"}, u.id, uname
    finally:
        db.close()


def test_builtin_agents_skills_and_default_ollama_seeded(client: TestClient):
    suffix = uuid.uuid4().hex[:6]
    headers, uid, _ = _make_user_headers("administrator", suffix)
    try:
        agents = client.get("/api/ai/command-center/agents", headers=headers).json()
        slugs = {a["slug"] for a in agents}
        assert len(agents) >= 9
        for expected in {"sysadmin", "linux", "windows", "ansible", "network", "zabbix", "remote-access", "architect", "developer"}:
            assert expected in slugs

        skills = client.get("/api/ai/command-center/skills", headers=headers).json()
        assert len(skills) >= 7

        providers = client.get("/api/ai/command-center/providers", headers=headers).json()
        assert any(p["provider_type"] == "ollama" and p["is_local"] is True for p in providers)
    finally:
        db = SessionLocal()
        try:
            db.query(User).filter(User.id == uid).delete()
            db.commit()
        finally:
            db.close()


def test_provider_crud_never_exposes_api_key_and_handles_failures(client: TestClient):
    suffix = uuid.uuid4().hex[:6]
    admin_h, admin_id, _ = _make_user_headers("administrator", suffix)
    viewer_h, viewer_id, _ = _make_user_headers("viewer", suffix)
    raw_secret = f"sk-super-secret-{uuid.uuid4().hex}"
    prov_id = None

    try:
        # Viewer cannot create provider
        assert client.post(
            "/api/ai/command-center/providers",
            headers=viewer_h,
            json={"name": f"Denied-{suffix}", "provider_type": "openai", "base_url": "https://api.openai.com"},
        ).status_code == 403

        create = client.post(
            "/api/ai/command-center/providers",
            headers=admin_h,
            json={
                "name": f"CustomProv-{suffix}",
                "provider_type": "openai_compatible",
                "base_url": "http://127.0.0.1:9999",
                "api_key": raw_secret,
            },
        )
        assert create.status_code == 201
        body = create.json()
        prov_id = body["id"]
        assert body["has_api_key"] is True
        assert raw_secret not in json.dumps(body)

        # Connection test failure handled cleanly without exposing secret
        with patch(
            "app.api.ai_command_center.test_provider_connection",
            new=AsyncMock(return_value={"ok": False, "health_status": "unreachable", "models": [], "model_count": 0, "error": "ConnectError: refused"}),
        ):
            t_res = client.post(f"/api/ai/command-center/providers/{prov_id}/test", headers=admin_h)
            assert t_res.status_code == 200
            assert t_res.json()["test"]["ok"] is False
            assert t_res.json()["provider"]["health_status"] == "unreachable"
            assert raw_secret not in t_res.text

        assert client.delete(f"/api/ai/command-center/providers/{prov_id}", headers=admin_h).status_code == 204
        prov_id = None
    finally:
        db = SessionLocal()
        try:
            if prov_id:
                db.query(AIProvider).filter(AIProvider.id == prov_id).delete()
            db.query(AuditLog).filter(AuditLog.target.like(f"%{suffix}%")).delete(synchronize_session=False)
            db.query(User).filter(User.id.in_([admin_id, viewer_id])).delete(synchronize_session=False)
            db.commit()
        finally:
            db.close()


def test_session_lifecycle_isolation_and_streaming_with_redaction(client: TestClient):
    suffix = uuid.uuid4().hex[:6]
    op_h, op_id, _ = _make_user_headers("operator", suffix)
    v_h, v_id, _ = _make_user_headers("viewer", suffix)
    sess_uuid = None

    async def _fake_stream(_prov, _model, _msgs, *, system_prompt=None, temperature=None):
        assert "SuperSecretPass99" not in (system_prompt or "")
        assert "SuperSecretPass99" not in json.dumps(_msgs)
        yield "Verified "
        yield "response."

    try:
        created = client.post("/api/ai/command-center/sessions", headers=op_h, json={"title": "New conversation"})
        assert created.status_code == 201
        sess_uuid = created.json()["session_uuid"]

        # Another non-admin user cannot read/modify/delete this session
        assert client.get(f"/api/ai/command-center/sessions/{sess_uuid}", headers=v_h).status_code == 403
        assert client.delete(f"/api/ai/command-center/sessions/{sess_uuid}", headers=v_h).status_code == 403

        # Streaming SSE with secret redaction
        with patch("app.api.ai_command_center.stream_provider_chat", side_effect=_fake_stream):
            res = client.post(
                f"/api/ai/command-center/sessions/{sess_uuid}/stream",
                headers=op_h,
                json={"message": "/explain-log password=SuperSecretPass99 connection failed"},
            )
            assert res.status_code == 200
            assert "event: plan" in res.text
            assert "event: token" in res.text
            assert "event: done" in res.text
            assert "Verified " in res.text

        # Confirm persisted message redacted the secret
        detail = client.get(f"/api/ai/command-center/sessions/{sess_uuid}", headers=op_h).json()
        assert all("SuperSecretPass99" not in m["content"] for m in detail["messages"])
        assert any("Verified response." in m["content"] for m in detail["messages"])

        # Rename, archive, export, delete
        assert client.patch(f"/api/ai/command-center/sessions/{sess_uuid}", headers=op_h, json={"title": f"Renamed-{suffix}", "is_archived": True}).status_code == 200
        exp = client.get(f"/api/ai/command-center/sessions/{sess_uuid}/export?fmt=markdown", headers=op_h)
        assert exp.status_code == 200 and f"Renamed-{suffix}" in exp.text
        assert client.delete(f"/api/ai/command-center/sessions/{sess_uuid}", headers=op_h).status_code == 204
        sess_uuid = None
    finally:
        db = SessionLocal()
        try:
            if sess_uuid:
                db.query(AISession).filter(AISession.session_uuid == sess_uuid).delete()
            db.query(User).filter(User.id.in_([op_id, v_id])).delete(synchronize_session=False)
            db.commit()
        finally:
            db.close()


def test_tool_permissions_approvals_rejection_and_remote_diagnostics(client: TestClient):
    suffix = uuid.uuid4().hex[:6]
    admin_h, admin_id, _ = _make_user_headers("administrator", suffix)
    op_h, op_id, _ = _make_user_headers("operator", suffix)
    viewer_h, viewer_id, _ = _make_user_headers("viewer", suffix)

    db = SessionLocal()
    try:
        inact_h = InventoryHost(hostname=f"ai-inact-{suffix}", ip_address="10.93.0.1", operating_system="Ubuntu 24.04", connection_type="ssh", is_active=False)
        act_h = InventoryHost(hostname=f"ai-act-{suffix}", ip_address="10.93.0.2", operating_system="Ubuntu 24.04", connection_type="ssh", is_active=True)
        pb = Playbook(name=f"ai_pb_{suffix}", file_path=f"audits/ai_pb_{suffix}.yml", category="audits", os_compatibility="linux", approved=True, validation_status="valid")
        db.add_all([inact_h, act_h, pb])
        db.flush()
        sp = ConnectionProfile(name=f"AiSsh-{suffix}", host_id=inact_h.id, ssh_username="kali", ssh_port=22, auth_method="password", created_by=admin_id)
        db.add(sp)
        db.flush()
        vp = VncConnectionProfile(name=f"AiVnc-{suffix}", host_id=act_h.id, host_source="inventory", target_host=act_h.ip_address, vnc_port=5901, display_number=1, server_type="tigervnc", auth_mode="none", encryption_mode="ssh_tunnel", ssh_profile_id=sp.id, remote_vnc_host="127.0.0.1", created_by=admin_id)
        db.add(vp)
        db.commit()
        h_ids, pb_id, sp_id, vp_id = [inact_h.id, act_h.id], pb.id, sp.id, vp.id
    finally:
        db.close()

    sess_uuid = None
    try:
        sess_uuid = client.post("/api/ai/command-center/sessions", headers=admin_h, json={"title": f"Appr-{suffix}"}).json()["session_uuid"]

        # Viewer denied executing tools
        assert client.post(
            f"/api/ai/command-center/sessions/{sess_uuid}/tools/execute",
            headers=viewer_h,
            json={"tool_name": "read_inventory_hosts", "arguments": {}},
        ).status_code == 403

        # diagnose_remote_access detects inactive SSH tunnel host without exposing secrets
        diag = client.post(
            f"/api/ai/command-center/sessions/{sess_uuid}/tools/execute",
            headers=admin_h,
            json={"tool_name": "diagnose_remote_access", "arguments": {}},
        )
        assert diag.status_code == 200
        assert any(f"ai-inact-{suffix}" in msg for msg in diag.json()["result"]["issues"])

        # run_approved_playbook MUST require approval and NOT auto-execute
        req = client.post(
            f"/api/ai/command-center/sessions/{sess_uuid}/tools/execute",
            headers=admin_h,
            json={"tool_name": "run_approved_playbook", "arguments": {"playbook_id": pb_id, "host_ids": [h_ids[1]], "check_mode": True}},
        )
        assert req.status_code == 200
        assert req.json()["status"] == "pending_approval"
        appr_id = req.json()["approval_id"]

        # Operator cannot approve
        assert client.post(f"/api/ai/command-center/approvals/{appr_id}/reject", headers=op_h, json={}).status_code == 403

        # Admin rejects -> tool marked rejected, never executed
        rej = client.post(f"/api/ai/command-center/approvals/{appr_id}/reject", headers=admin_h, json={"review_note": "Nope"})
        assert rej.status_code == 200 and rej.json()["status"] == "rejected"

        # Approve path invokes mocked enqueue_playbook_job
        req2 = client.post(
            f"/api/ai/command-center/sessions/{sess_uuid}/tools/execute",
            headers=admin_h,
            json={"tool_name": "run_approved_playbook", "arguments": {"playbook_id": pb_id, "host_ids": [h_ids[1]], "check_mode": True}},
        )
        appr2_id = req2.json()["approval_id"]
        fake_job = MagicMock(id=99999, status="queued")
        with patch("app.services.ai.tools.enqueue_playbook_job", return_value=fake_job) as mock_enq:
            app_res = client.post(f"/api/ai/command-center/approvals/{appr2_id}/approve", headers=admin_h, json={"review_note": "OK"})
            assert app_res.status_code == 200
            assert app_res.json()["tool_status"] == "completed"
            mock_enq.assert_called_once()
    finally:
        db = SessionLocal()
        try:
            if sess_uuid:
                db.query(AISession).filter(AISession.session_uuid == sess_uuid).delete()
            db.query(VncConnectionProfile).filter(VncConnectionProfile.id == vp_id).delete()
            db.query(ConnectionProfile).filter(ConnectionProfile.id == sp_id).delete()
            db.query(Playbook).filter(Playbook.id == pb_id).delete()
            db.query(InventoryHost).filter(InventoryHost.id.in_(h_ids)).delete(synchronize_session=False)
            db.query(AuditLog).filter(AuditLog.action.like("AI_%")).delete(synchronize_session=False)
            db.query(User).filter(User.id.in_([admin_id, op_id, viewer_id])).delete(synchronize_session=False)
            db.commit()
        finally:
            db.close()


@pytest.mark.anyio
async def test_tool_execution_timeout():
    suffix = uuid.uuid4().hex[:6]
    db = SessionLocal()
    try:
        u = User(username=f"to_admin_{suffix}", email=f"to_{suffix}@nexusops.local", password_hash=get_password_hash("ToPass@123"), role="administrator", is_active=True)
        db.add(u)
        db.commit()
        db.refresh(u)

        def _slow_handler(_db, _u, _a):
            time.sleep(0.4)
            return {}

        with (
            patch.dict("app.services.ai.tools._TOOL_HANDLERS", {"read_inventory_hosts": _slow_handler}),
            patch.object(
                __import__("app.services.ai.tools", fromlist=["TOOL_REGISTRY"]).TOOL_REGISTRY["read_inventory_hosts"],
                "timeout_seconds",
                0.05,
            ),
        ):
            status_str, res, err, _ = await execute_tool_with_timeout(db, u, "read_inventory_hosts", {})
            assert status_str == "timeout"
            assert res is None
            assert "timed out" in (err or "").lower()
    finally:
        db.query(AuditLog).filter(AuditLog.action == "AI_TOOL_TIMEOUT").delete(synchronize_session=False)
        db.query(User).filter(User.username == f"to_admin_{suffix}").delete()
        db.commit()
        db.close()
