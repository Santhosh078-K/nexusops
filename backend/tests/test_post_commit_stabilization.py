import asyncio
import uuid
from datetime import datetime, timedelta, timezone
from unittest.mock import AsyncMock, MagicMock, patch

import httpx
import pytest
from cryptography.fernet import Fernet
from fastapi.testclient import TestClient

from app.core.database import SessionLocal
from app.core.init_db import init_db
from app.core.security import create_access_token, get_password_hash
from app.core.worker_id import LeaseHeartbeat
from app.main import app
from app.models.models import (
    AuditLog,
    ConnectionProfile,
    ConnectivityJob,
    InventoryHost,
    Job,
    Notification,
    PendingTokenRevocation,
    Playbook,
    RdpConnectionProfile,
    RdpSession,
    Schedule,
    SoftwareDeployment,
    SoftwareDeploymentResult,
    SshHostFingerprint,
    SshTunnelProfile,
    User,
    VncConnectionProfile,
    VncSession,
)
from app.services import guacamole_service
from app.services.enterprise_service import encrypt_secret
from app.services.playbook_service import discover_playbooks
from app.services.scheduler_service import acquire_job_lock, release_job_lock
from app.workers.connectivity_worker import recover_stale_jobs, run_connectivity_job
from app.workers.deployment_worker import recover_stale_deployments
from app.workers.playbook_worker import recover_stale_playbook_jobs


@pytest.fixture(scope="module")
def client():
    db = SessionLocal()
    try:
        init_db(db)
    finally:
        db.close()
    with TestClient(app) as c:
        yield c


def _headers(username: str = "stab_admin") -> tuple[dict, int]:
    db = SessionLocal()
    try:
        user = db.query(User).filter(User.username == username).first()
        if not user:
            user = User(
                username=username,
                email=f"{username}@nexusops.local",
                password_hash=get_password_hash("StabFix@123"),
                role="administrator",
                is_active=True,
            )
            db.add(user)
            db.commit()
            db.refresh(user)
        return {
            "Authorization": f"Bearer {create_access_token(subject=username, role='administrator')}"
        }, user.id
    finally:
        db.close()


def test_startup_recovery_respects_worker_ownership_and_leases():
    suffix = uuid.uuid4().hex[:6]
    our_worker = f"worker-a-{suffix}"
    other_worker = f"worker-b-{suffix}"
    now = datetime.now(timezone.utc)
    expired = now - timedelta(minutes=30)

    db = SessionLocal()
    try:
        h = InventoryHost(
            hostname=f"stab-rec-{suffix}",
            ip_address="10.92.0.1",
            operating_system="Ubuntu 24.04",
            connection_type="ssh",
            is_active=True,
        )
        db.add(h)
        db.flush()

        cj_ours = ConnectivityJob(
            host_id=h.id, status="running", started_at=now,
            locked_by=f"{our_worker}:connectivity:1", locked_at=now,
        )
        cj_other_live = ConnectivityJob(
            host_id=h.id, status="running", started_at=now,
            locked_by=f"{other_worker}:connectivity:2", locked_at=now,
        )
        cj_other_expired = ConnectivityJob(
            host_id=h.id, status="running", started_at=expired,
            locked_by=f"{other_worker}:connectivity:3", locked_at=expired,
        )

        pj_ours = Job(
            job_name=f"stab-pb-ours-{suffix}", status="running", started_at=now,
            locked_by=f"{our_worker}:playbook:1", locked_at=now,
        )
        pj_other_live = Job(
            job_name=f"stab-pb-live-{suffix}", status="running", started_at=now,
            locked_by=f"{other_worker}:playbook:2", locked_at=now,
        )
        pj_other_expired = Job(
            job_name=f"stab-pb-exp-{suffix}", status="running", started_at=expired,
            locked_by=f"{other_worker}:playbook:3", locked_at=expired,
        )

        dep_ours = SoftwareDeployment(
            package_name="curl", package_version="8.0", target_os="linux",
            install_mode="install", target_hosts=f'["{h.hostname}", "done-host"]',
            status="running", started_at=now,
            locked_by=f"{our_worker}:deployment:1", locked_at=now,
        )
        dep_other_live = SoftwareDeployment(
            package_name="vim", package_version="9.0", target_os="linux",
            install_mode="install", target_hosts=f'["{h.hostname}"]',
            status="running", started_at=now,
            locked_by=f"{other_worker}:deployment:2", locked_at=now,
        )
        dep_other_expired = SoftwareDeployment(
            package_name="htop", package_version="3.0", target_os="linux",
            install_mode="install", target_hosts=f'["{h.hostname}"]',
            status="running", started_at=expired,
            locked_by=f"{other_worker}:deployment:3", locked_at=expired,
        )
        db.add_all([
            cj_ours, cj_other_live, cj_other_expired,
            pj_ours, pj_other_live, pj_other_expired,
            dep_ours, dep_other_live, dep_other_expired,
        ])
        db.flush()
        db.add_all([
            SoftwareDeploymentResult(deployment_id=dep_ours.id, hostname=h.hostname, status="running", verification_status="pending"),
            SoftwareDeploymentResult(deployment_id=dep_ours.id, hostname="done-host", status="success", verification_status="verified"),
            SoftwareDeploymentResult(deployment_id=dep_other_live.id, hostname=h.hostname, status="running", verification_status="pending"),
            SoftwareDeploymentResult(deployment_id=dep_other_expired.id, hostname=h.hostname, status="running", verification_status="pending"),
        ])
        db.commit()

        ids = {
            "h": h.id,
            "cj_ours": cj_ours.id, "cj_live": cj_other_live.id, "cj_exp": cj_other_expired.id,
            "pj_ours": pj_ours.id, "pj_live": pj_other_live.id, "pj_exp": pj_other_expired.id,
            "dep_ours": dep_ours.id, "dep_live": dep_other_live.id, "dep_exp": dep_other_expired.id,
        }
    finally:
        db.close()

    db = SessionLocal()
    try:
        assert recover_stale_jobs(db, recover_all_inflight=True, worker_owner=our_worker) == 2
        assert recover_stale_playbook_jobs(db, recover_all_inflight=True, worker_owner=our_worker) == 2
        assert recover_stale_deployments(db, recover_all_inflight=True, worker_owner=our_worker) == 2

        assert db.get(ConnectivityJob, ids["cj_ours"]).status == "failed"
        assert db.get(ConnectivityJob, ids["cj_exp"]).status == "failed"
        assert db.get(ConnectivityJob, ids["cj_live"]).status == "running"

        assert db.get(Job, ids["pj_ours"]).status == "failed"
        assert db.get(Job, ids["pj_exp"]).status == "failed"
        assert db.get(Job, ids["pj_live"]).status == "running"

        d_ours = db.get(SoftwareDeployment, ids["dep_ours"])
        res_by_host = {r.hostname: r for r in d_ours.results}
        assert d_ours.status == "failed"
        assert res_by_host["done-host"].status == "success"
        assert res_by_host[f"stab-rec-{suffix}"].status == "failed"
        assert db.get(SoftwareDeployment, ids["dep_exp"]).status == "failed"
        assert db.get(SoftwareDeployment, ids["dep_live"]).status == "running"
    finally:
        db.query(SoftwareDeployment).filter(SoftwareDeployment.id.in_([ids["dep_ours"], ids["dep_live"], ids["dep_exp"]])).delete(synchronize_session=False)
        db.query(ConnectivityJob).filter(ConnectivityJob.id.in_([ids["cj_ours"], ids["cj_live"], ids["cj_exp"]])).delete(synchronize_session=False)
        db.query(Job).filter(Job.id.in_([ids["pj_ours"], ids["pj_live"], ids["pj_exp"]])).delete(synchronize_session=False)
        db.query(InventoryHost).filter(InventoryHost.id == ids["h"]).delete()
        db.commit()
        db.close()


def test_rdp_profile_rejects_inactive_host_and_delete_closes_active_session(client: TestClient):
    headers, admin_id = _headers()
    suffix = uuid.uuid4().hex[:6]
    db = SessionLocal()
    try:
        win_active = InventoryHost(hostname=f"stab-win-act-{suffix}", ip_address="10.92.1.1", operating_system="Windows 11", connection_type="winrm", is_active=True)
        win_inactive = InventoryHost(hostname=f"stab-win-inact-{suffix}", ip_address="10.92.1.2", operating_system="Windows 11", connection_type="winrm", is_active=False)
        db.add_all([win_active, win_inactive])
        db.flush()
        prof = RdpConnectionProfile(name=f"StabRdpDel-{suffix}", host_id=win_active.id, rdp_port=3389, username="Administrator", created_by=admin_id)
        prof_inact = RdpConnectionProfile(name=f"StabRdpInact-{suffix}", host_id=win_inactive.id, rdp_port=3389, username="Administrator", created_by=admin_id)
        db.add_all([prof, prof_inact])
        db.flush()
        active_uuid = f"stab-rdp-act-{suffix}"
        inactive_uuid = f"stab-rdp-closed-{suffix}"
        db.add_all([
            RdpSession(session_uuid=active_uuid, profile_id=prof.id, host_id=win_active.id, user_id=admin_id, guacamole_connection_id="nexusops-stab", status="active"),
            RdpSession(session_uuid=inactive_uuid, profile_id=prof.id, host_id=win_active.id, user_id=admin_id, guacamole_connection_id="nexusops-stab-old", status="closed", close_reason="User disconnected"),
        ])
        db.commit()
        p_id, p_inact_id, h_ids = prof.id, prof_inact.id, [win_active.id, win_inactive.id]
    finally:
        db.close()

    try:
        rdp_list = client.get("/api/rdp/profiles", headers=headers).json()
        assert next(x for x in rdp_list if x["id"] == p_inact_id)["host_active"] is False
        assert next(x for x in rdp_list if x["id"] == p_id)["host_active"] is True

        assert client.post(f"/api/rdp/profiles/{p_inact_id}/test", headers=headers).status_code == 409
        assert client.post(f"/api/rdp/profiles/{p_inact_id}/connect", headers=headers).status_code == 409

        with patch("app.api.rdp.revoke_guacamole_token", new=AsyncMock(return_value=True)) as mock_rev:
            assert client.delete(f"/api/rdp/profiles/{p_id}", headers=headers).status_code == 204
            mock_rev.assert_awaited_once_with(active_uuid)

        db = SessionLocal()
        try:
            closed = db.query(RdpSession).filter(RdpSession.session_uuid == active_uuid).first()
            assert closed.status == "closed" and closed.close_reason == "RDP profile deleted"
            old_sess = db.query(RdpSession).filter(RdpSession.session_uuid == inactive_uuid).first()
            assert old_sess.status == "closed" and old_sess.close_reason == "User disconnected"
            audit = db.query(AuditLog).filter(AuditLog.action == "RDP_PROFILE_DELETED", AuditLog.target == f"StabRdpDel-{suffix}").first()
            assert audit is not None and "revoked_tokens=1" in (audit.details or "")
        finally:
            db.close()
    finally:
        db = SessionLocal()
        try:
            db.query(RdpSession).filter(RdpSession.session_uuid.in_([active_uuid, inactive_uuid])).delete(synchronize_session=False)
            db.query(RdpConnectionProfile).filter(RdpConnectionProfile.id.in_([p_id, p_inact_id])).delete(synchronize_session=False)
            db.query(AuditLog).filter(AuditLog.target.like(f"StabRdp%-{suffix}")).delete(synchronize_session=False)
            db.query(InventoryHost).filter(InventoryHost.id.in_(h_ids)).delete(synchronize_session=False)
            db.commit()
        finally:
            db.close()


def test_vnc_and_ssh_profile_deletion_clean_up_active_tunnels_and_tokens(client: TestClient):
    headers, admin_id = _headers()
    suffix = uuid.uuid4().hex[:6]
    db = SessionLocal()
    try:
        ssh_host = InventoryHost(hostname=f"stab-ssh-{suffix}", ip_address="10.92.2.1", operating_system="Ubuntu 24.04", connection_type="ssh", is_active=True)
        db.add(ssh_host)
        db.flush()
        db.add(SshHostFingerprint(host_id=ssh_host.id, hostname=ssh_host.hostname, ip_address=ssh_host.ip_address, port=22, fingerprint_sha256="SHA256:stabtestfp"))
        ssh_prof = ConnectionProfile(name=f"StabSsh-{suffix}", host_id=ssh_host.id, ssh_username="ansible", ssh_port=22, auth_method="password", created_by=admin_id)
        db.add(ssh_prof)
        db.flush()
        tun_prof = SshTunnelProfile(name=f"StabTun-{suffix}", host_id=ssh_host.id, profile_id=ssh_prof.id, ssh_username="ansible", ssh_port=22, tunnel_type="dynamic", bind_address="127.0.0.1", listen_port=19123, status="active", active_tunnel_id=f"tid-{suffix}", created_by=admin_id)
        vnc_prof = VncConnectionProfile(name=f"StabVnc-{suffix}", host_id=ssh_host.id, host_source="inventory", target_host=ssh_host.ip_address, vnc_port=5901, display_number=1, server_type="tigervnc", auth_mode="none", encryption_mode="ssh_tunnel", ssh_profile_id=ssh_prof.id, remote_vnc_host="127.0.0.1", created_by=admin_id)
        db.add_all([tun_prof, vnc_prof])
        db.flush()
        vnc_sess_1 = f"stab-vnc-1-{suffix}"
        vnc_sess_2 = f"stab-vnc-2-{suffix}"
        db.add_all([
            VncSession(session_uuid=vnc_sess_1, profile_id=vnc_prof.id, host_id=ssh_host.id, target_host=ssh_host.ip_address, target_port=5901, user_id=admin_id, guacamole_connection_id="nexusops-vnc-1", tunnel_id=f"vt-1-{suffix}", status="active"),
            VncSession(session_uuid=vnc_sess_2, profile_id=vnc_prof.id, host_id=ssh_host.id, target_host=ssh_host.ip_address, target_port=5901, user_id=admin_id, guacamole_connection_id="nexusops-vnc-2", tunnel_id=f"vt-2-{suffix}", status="active"),
        ])
        db.commit()
        ssh_host_id, ssh_prof_id, tun_id, vnc_prof_id = ssh_host.id, ssh_prof.id, tun_prof.id, vnc_prof.id
    finally:
        db.close()

    try:
        with (
            patch("app.api.terminal.stop_active_tunnel_async", new=AsyncMock()) as mock_stop_tun,
            patch("app.services.guacamole_service.revoke_guacamole_token", new=AsyncMock(return_value=True)) as mock_rev,
            patch("app.services.vnc_tunnel_service.close_vnc_ssh_tunnel", new=AsyncMock(return_value=True)) as mock_close_vt,
        ):
            assert client.delete(f"/api/terminal/profiles/{ssh_prof_id}", headers=headers).status_code == 204
            mock_stop_tun.assert_awaited_once_with(f"tid-{suffix}")
            assert mock_rev.await_count == 2 and mock_close_vt.await_count == 2

        db = SessionLocal()
        try:
            tp = db.get(SshTunnelProfile, tun_id)
            assert tp.status == "stopped" and tp.active_tunnel_id is None and tp.profile_id is None
            s1 = db.query(VncSession).filter(VncSession.session_uuid == vnc_sess_1).first()
            s1.status = "active"
            s1.tunnel_id = f"vt-1b-{suffix}"
            db.commit()
        finally:
            db.close()

        with (
            patch("app.api.vnc.revoke_guacamole_token", new=AsyncMock(return_value=False)),
            patch("app.api.vnc.close_vnc_ssh_tunnel", new=AsyncMock(return_value=True)),
        ):
            assert client.delete(f"/api/vnc/profiles/{vnc_prof_id}", headers=headers).status_code == 204

        db = SessionLocal()
        try:
            s1 = db.query(VncSession).filter(VncSession.session_uuid == vnc_sess_1).first()
            assert s1.status == "closed" and "token revocation pending" in (s1.close_reason or "")
            audit = db.query(AuditLog).filter(AuditLog.action == "VNC_PROFILE_DELETED", AuditLog.target == f"StabVnc-{suffix}").first()
            assert audit is not None and "pending_revocations=1" in (audit.details or "")
        finally:
            db.close()
    finally:
        db = SessionLocal()
        try:
            db.query(VncSession).filter(VncSession.session_uuid.in_([vnc_sess_1, vnc_sess_2])).delete(synchronize_session=False)
            db.query(VncConnectionProfile).filter(VncConnectionProfile.id == vnc_prof_id).delete()
            db.query(SshTunnelProfile).filter(SshTunnelProfile.id == tun_id).delete()
            db.query(ConnectionProfile).filter(ConnectionProfile.id == ssh_prof_id).delete()
            db.query(SshHostFingerprint).filter(SshHostFingerprint.host_id == ssh_host_id).delete()
            db.query(AuditLog).filter(AuditLog.target.like(f"Stab%-{suffix}")).delete(synchronize_session=False)
            db.query(InventoryHost).filter(InventoryHost.id == ssh_host_id).delete()
            db.commit()
        finally:
            db.close()


def test_ssh_profile_deletion_handles_tunnel_stop_failure_and_db_commit_error(client: TestClient):
    headers, admin_id = _headers()
    suffix = uuid.uuid4().hex[:6]
    db = SessionLocal()
    try:
        host = InventoryHost(hostname=f"stab-fail-{suffix}", ip_address="10.92.3.1", operating_system="Ubuntu 24.04", connection_type="ssh", is_active=True)
        db.add(host)
        db.flush()
        prof = ConnectionProfile(name=f"StabSshFail-{suffix}", host_id=host.id, ssh_username="ansible", ssh_port=22, auth_method="password", created_by=admin_id)
        db.add(prof)
        db.flush()
        tun = SshTunnelProfile(name=f"StabTunFail-{suffix}", host_id=host.id, profile_id=prof.id, ssh_username="ansible", ssh_port=22, tunnel_type="dynamic", bind_address="127.0.0.1", listen_port=19223, status="active", active_tunnel_id=f"tid-fail-{suffix}", created_by=admin_id)
        db.add(tun)
        db.commit()
        host_id, prof_id, tun_id = host.id, prof.id, tun.id
    finally:
        db.close()

    try:
        with patch("app.api.terminal.stop_active_tunnel_async", new=AsyncMock(side_effect=RuntimeError("boom"))):
            assert client.delete(f"/api/terminal/profiles/{prof_id}", headers=headers).status_code == 204

        db = SessionLocal()
        try:
            tp = db.get(SshTunnelProfile, tun_id)
            assert tp.status == "failed" and tp.active_tunnel_id == f"tid-fail-{suffix}" and tp.profile_id is None
            assert "RuntimeError" in (tp.last_error or "")
        finally:
            db.close()

        db = SessionLocal()
        try:
            win = InventoryHost(hostname=f"stab-win-err-{suffix}", ip_address="10.92.3.2", operating_system="Windows 11", connection_type="winrm", is_active=True)
            db.add(win)
            db.flush()
            rdp_prof = RdpConnectionProfile(name=f"StabRdpCommitErr-{suffix}", host_id=win.id, rdp_port=3389, username="Administrator", created_by=admin_id)
            db.add(rdp_prof)
            db.commit()
            win_id, rdp_prof_id = win.id, rdp_prof.id
        finally:
            db.close()

        try:
            with patch("sqlalchemy.orm.Session.commit", side_effect=RuntimeError("db write failed")):
                assert client.delete(f"/api/rdp/profiles/{rdp_prof_id}", headers=headers).status_code == 500
            db = SessionLocal()
            try:
                assert db.get(RdpConnectionProfile, rdp_prof_id) is not None
            finally:
                db.close()
        finally:
            db = SessionLocal()
            try:
                db.query(RdpConnectionProfile).filter(RdpConnectionProfile.id == rdp_prof_id).delete()
                db.query(InventoryHost).filter(InventoryHost.id == win_id).delete()
                db.commit()
            finally:
                db.close()
    finally:
        db = SessionLocal()
        try:
            db.query(SshTunnelProfile).filter(SshTunnelProfile.id == tun_id).delete()
            db.query(ConnectionProfile).filter(ConnectionProfile.id == prof_id).delete()
            db.query(AuditLog).filter(AuditLog.target.like(f"Stab%-{suffix}")).delete(synchronize_session=False)
            db.query(InventoryHost).filter(InventoryHost.id == host_id).delete()
            db.commit()
        finally:
            db.close()


@pytest.mark.anyio
async def test_guacamole_token_revocation_retries_when_gateway_recovers():
    guacamole_service.clear_active_rdp_tokens()
    session_uuid = f"retry-sess-{uuid.uuid4().hex[:6]}"
    guacamole_service._ACTIVE_RDP_TOKENS[session_uuid] = "ephemeral-test-token"

    fake_settings = MagicMock()
    fake_settings.GUACAMOLE_URL = "http://guac.local/guacamole"
    fake_settings.GUACAMOLE_VERIFY_TLS = True
    fake_settings.GUACAMOLE_TIMEOUT_SECONDS = 5

    failing_client = MagicMock()
    failing_client.__aenter__ = AsyncMock(return_value=failing_client)
    failing_client.__aexit__ = AsyncMock(return_value=False)
    failing_client.delete = AsyncMock(side_effect=httpx.ConnectError("gateway down"))

    with (
        patch("app.services.guacamole_service.get_settings", return_value=fake_settings),
        patch("app.services.guacamole_service.httpx.AsyncClient", return_value=failing_client),
    ):
        assert await guacamole_service.revoke_guacamole_token(session_uuid) is False
        assert guacamole_service.is_token_revocation_pending(session_uuid) is True
        assert guacamole_service.get_pending_revocation_count() == 1

    ok_resp = MagicMock(status_code=204)
    ok_client = MagicMock()
    ok_client.__aenter__ = AsyncMock(return_value=ok_client)
    ok_client.__aexit__ = AsyncMock(return_value=False)
    ok_client.delete = AsyncMock(return_value=ok_resp)

    try:
        with (
            patch("app.services.guacamole_service.get_settings", return_value=fake_settings),
            patch("app.services.guacamole_service.httpx.AsyncClient", return_value=ok_client),
        ):
            summary = await guacamole_service.retry_pending_guacamole_revocations(force=True)
            assert summary == {
                "attempted": 1,
                "revoked": 1,
                "skipped_backoff": 0,
                "unreadable": 0,
                "remaining": 0,
            }
            assert guacamole_service.is_token_revocation_pending(session_uuid) is False
    finally:
        db = SessionLocal()
        try:
            db.query(PendingTokenRevocation).filter(
                PendingTokenRevocation.session_uuid == session_uuid
            ).delete(synchronize_session=False)
            db.commit()
        finally:
            db.close()


def test_lease_heartbeat_renews_only_owned_running_job():
    suffix = uuid.uuid4().hex[:6]
    owner = f"hb-worker-{suffix}:connectivity:1"
    old_ts = datetime.now(timezone.utc) - timedelta(minutes=8)

    db = SessionLocal()
    try:
        h = InventoryHost(hostname=f"hb-host-{suffix}", ip_address="10.92.4.1", operating_system="Ubuntu 24.04", connection_type="ssh", is_active=True)
        db.add(h)
        db.flush()
        job = ConnectivityJob(host_id=h.id, status="running", started_at=old_ts, locked_by=owner, locked_at=old_ts)
        db.add(job)
        db.commit()
        h_id, job_id = h.id, job.id
    finally:
        db.close()

    try:
        hb = LeaseHeartbeat(ConnectivityJob, job_id, owner, interval_seconds=10.0)
        assert hb.renew_once() is True
        wrong_hb = LeaseHeartbeat(ConnectivityJob, job_id, "other-worker:connectivity:99", interval_seconds=10.0)
        assert wrong_hb.renew_once() is False

        db = SessionLocal()
        try:
            refreshed = db.get(ConnectivityJob, job_id)
            ts = refreshed.locked_at.replace(tzinfo=timezone.utc) if refreshed.locked_at.tzinfo is None else refreshed.locked_at
            assert ts > old_ts
            refreshed.status = "cancelled"
            db.commit()
        finally:
            db.close()
        assert hb.renew_once() is False
    finally:
        db = SessionLocal()
        try:
            db.query(ConnectivityJob).filter(ConnectivityJob.id == job_id).delete()
            db.query(InventoryHost).filter(InventoryHost.id == h_id).delete()
            db.commit()
        finally:
            db.close()


def test_connectivity_worker_does_not_overwrite_cancelled_job():
    suffix = uuid.uuid4().hex[:6]
    db = SessionLocal()
    try:
        h = InventoryHost(hostname=f"cancel-host-{suffix}", ip_address="10.92.4.2", operating_system="Ubuntu 24.04", connection_type="ssh", is_active=True)
        db.add(h)
        db.flush()
        job = ConnectivityJob(host_id=h.id, status="queued")
        db.add(job)
        db.commit()
        h_id, job_id = h.id, job.id
    finally:
        db.close()

    def _fake_connectivity_cancel(_host):
        inner_db = SessionLocal()
        try:
            j = inner_db.get(ConnectivityJob, job_id)
            j.status = "cancelled"
            j.locked_by = None
            j.locked_at = None
            j.completed_at = datetime.now(timezone.utc)
            inner_db.commit()
        finally:
            inner_db.close()
        return {"status": "online", "checked_at": datetime.now(timezone.utc), "message": "ok", "latency_ms": 5}

    try:
        with patch("app.workers.connectivity_worker.test_host_connectivity", side_effect=_fake_connectivity_cancel):
            run_connectivity_job(job_id)
        db = SessionLocal()
        try:
            after = db.get(ConnectivityJob, job_id)
            assert after.status == "cancelled" and after.locked_by is None and after.locked_at is None
        finally:
            db.close()
    finally:
        db = SessionLocal()
        try:
            db.query(ConnectivityJob).filter(ConnectivityJob.id == job_id).delete()
            db.query(InventoryHost).filter(InventoryHost.id == h_id).delete()
            db.commit()
        finally:
            db.close()


def test_software_deployment_retry_clears_stale_lock_and_completed_at(client: TestClient):
    headers, admin_id = _headers()
    suffix = uuid.uuid4().hex[:6]
    db = SessionLocal()
    try:
        dep = SoftwareDeployment(
            package_name="curl", package_version="8.0", target_os="linux",
            install_mode="install", target_hosts=f'["retry-host-{suffix}"]',
            status="failed", started_by=admin_id,
            locked_by="stale-worker:deployment:1",
            locked_at=datetime.now(timezone.utc),
            completed_at=datetime.now(timezone.utc),
        )
        db.add(dep)
        db.flush()
        db.add(SoftwareDeploymentResult(deployment_id=dep.id, hostname=f"retry-host-{suffix}", status="failed", verification_status="failed", error_message="boom"))
        db.commit()
        dep_id = dep.id
    finally:
        db.close()

    try:
        with patch("app.api.software.launch_deployment_thread"):
            assert client.post(f"/api/software/deployments/{dep_id}/retry", headers=headers).status_code == 200
        db = SessionLocal()
        try:
            after = db.get(SoftwareDeployment, dep_id)
            assert after.status == "queued" and after.locked_by is None and after.locked_at is None and after.completed_at is None
        finally:
            db.close()
    finally:
        db = SessionLocal()
        try:
            db.query(SoftwareDeployment).filter(SoftwareDeployment.id == dep_id).delete()
            db.commit()
        finally:
            db.close()


@pytest.mark.anyio
async def test_durable_encrypted_guacamole_revocation_survives_restart_and_serializes():
    guacamole_service.clear_active_rdp_tokens()
    session_uuid = f"dur-sess-{uuid.uuid4().hex[:6]}"
    raw_token = f"secret-raw-guac-token-{uuid.uuid4().hex}"
    guacamole_service._ACTIVE_RDP_TOKENS[session_uuid] = raw_token
    guacamole_service._ACTIVE_TOKEN_PROTOCOLS[session_uuid] = "vnc"

    fernet_key = Fernet.generate_key().decode("ascii")
    fake_settings = MagicMock()
    fake_settings.GUACAMOLE_URL = "http://guac.local/guacamole"
    fake_settings.GUACAMOLE_VERIFY_TLS = True
    fake_settings.GUACAMOLE_TIMEOUT_SECONDS = 5

    failing_client = MagicMock()
    failing_client.__aenter__ = AsyncMock(return_value=failing_client)
    failing_client.__aexit__ = AsyncMock(return_value=False)
    failing_client.delete = AsyncMock(side_effect=httpx.ConnectError("gateway down"))

    try:
        with (
            patch.dict("os.environ", {"CREDENTIAL_ENCRYPTION_KEY": fernet_key}),
            patch("app.services.guacamole_service.get_settings", return_value=fake_settings),
            patch("app.services.guacamole_service.httpx.AsyncClient", return_value=failing_client),
        ):
            assert await guacamole_service.revoke_guacamole_token(session_uuid) is False

        db = SessionLocal()
        try:
            row = db.query(PendingTokenRevocation).filter(PendingTokenRevocation.session_uuid == session_uuid).first()
            assert row is not None and row.protocol == "vnc"
            assert raw_token not in row.encrypted_token and raw_token not in (row.last_error or "")
        finally:
            db.close()

        guacamole_service._ACTIVE_RDP_TOKENS.clear()
        guacamole_service._ACTIVE_TOKEN_PROTOCOLS.clear()
        guacamole_service._PENDING_REVOCATIONS.clear()
        assert guacamole_service.is_token_revocation_pending(session_uuid) is True

        ok_resp = MagicMock(status_code=204)
        ok_client = MagicMock()
        ok_client.__aenter__ = AsyncMock(return_value=ok_client)
        ok_client.__aexit__ = AsyncMock(return_value=False)
        ok_client.delete = AsyncMock(return_value=ok_resp)

        with (
            patch.dict("os.environ", {"CREDENTIAL_ENCRYPTION_KEY": fernet_key}),
            patch("app.services.guacamole_service.get_settings", return_value=fake_settings),
            patch("app.services.guacamole_service.httpx.AsyncClient", return_value=ok_client),
        ):
            r1, r2 = await asyncio.gather(
                guacamole_service.revoke_guacamole_token(session_uuid),
                guacamole_service.revoke_guacamole_token(session_uuid),
            )
            assert r1 is True and r2 is False
            assert ok_client.delete.await_count == 1
            assert guacamole_service.is_token_revocation_pending(session_uuid) is False
    finally:
        db = SessionLocal()
        try:
            db.query(PendingTokenRevocation).filter(PendingTokenRevocation.session_uuid == session_uuid).delete(synchronize_session=False)
            db.commit()
        finally:
            db.close()


def test_discover_playbooks_disambiguates_duplicate_filenames(tmp_path):
    (tmp_path / "audits").mkdir()
    (tmp_path / "linux").mkdir()
    (tmp_path / "audits" / "dup_check.yml").write_text("- hosts: all\n  tasks: []\n", encoding="utf-8")
    (tmp_path / "linux" / "dup_check.yml").write_text("- hosts: all\n  tasks: []\n", encoding="utf-8")

    db = SessionLocal()
    try:
        with patch("app.services.playbook_service.get_playbook_root", return_value=tmp_path.resolve()):
            rows = discover_playbooks(db)
            paths = {r.file_path for r in rows}
            assert "audits/dup_check.yml" in paths and "linux/dup_check.yml" in paths
            names = [r.name for r in rows if r.file_path in {"audits/dup_check.yml", "linux/dup_check.yml"}]
            assert len(set(names)) == 2
    finally:
        db.query(Playbook).filter(Playbook.file_path.in_(["audits/dup_check.yml", "linux/dup_check.yml"])).delete(synchronize_session=False)
        db.commit()
        db.close()


def test_vnc_inactive_ssh_tunnel_host_returns_409_and_exposes_host_active(client: TestClient):
    headers, admin_id = _headers()
    suffix = uuid.uuid4().hex[:6]
    db = SessionLocal()
    try:
        inactive_host = InventoryHost(hostname=f"inact-tun-{suffix}", ip_address="10.92.5.1", operating_system="Ubuntu 24.04", connection_type="ssh", is_active=False)
        active_host = InventoryHost(hostname=f"act-vnc-{suffix}", ip_address="10.92.5.1", operating_system="Ubuntu 24.04", connection_type="ssh", is_active=True)
        db.add_all([inactive_host, active_host])
        db.flush()
        ssh_prof = ConnectionProfile(name=f"InactSsh-{suffix}", host_id=inactive_host.id, ssh_username="kali", ssh_port=22, auth_method="password", created_by=admin_id)
        db.add(ssh_prof)
        db.flush()
        vnc_prof = VncConnectionProfile(name=f"InactTunVnc-{suffix}", host_id=active_host.id, host_source="inventory", target_host=active_host.ip_address, vnc_port=5901, display_number=1, server_type="tigervnc", auth_mode="none", encryption_mode="ssh_tunnel", ssh_profile_id=ssh_prof.id, remote_vnc_host="127.0.0.1", created_by=admin_id)
        db.add(vnc_prof)
        db.commit()
        h_ids, sp_id, vp_id = [inactive_host.id, active_host.id], ssh_prof.id, vnc_prof.id
    finally:
        db.close()

    try:
        assert next(it for it in client.get("/api/terminal/profiles", headers=headers).json() if it["id"] == sp_id)["host_active"] is False
        assert next(it for it in client.get("/api/vnc/ssh-profiles", headers=headers).json() if it["id"] == sp_id)["host_active"] is False

        res_test = client.post(f"/api/vnc/profiles/{vp_id}/test", headers=headers)
        assert res_test.status_code == 409 and f"inact-tun-{suffix}" in res_test.json()["detail"]

        res_conn = client.post(f"/api/vnc/profiles/{vp_id}/connect", headers=headers)
        assert res_conn.status_code == 409 and f"inact-tun-{suffix}" in res_conn.json()["detail"]
    finally:
        db = SessionLocal()
        try:
            db.query(VncConnectionProfile).filter(VncConnectionProfile.id == vp_id).delete()
            db.query(ConnectionProfile).filter(ConnectionProfile.id == sp_id).delete()
            db.query(AuditLog).filter(AuditLog.target == f"InactTunVnc-{suffix}").delete(synchronize_session=False)
            db.query(InventoryHost).filter(InventoryHost.id.in_(h_ids)).delete(synchronize_session=False)
            db.commit()
        finally:
            db.close()


def test_notification_mark_read_enforces_owner_authorization(client: TestClient):
    suffix = uuid.uuid4().hex[:6]
    db = SessionLocal()
    try:
        u1 = User(username=f"notif_u1_{suffix}", email=f"notif_u1_{suffix}@nexusops.local", password_hash=get_password_hash("NotifPass@123"), role="viewer", is_active=True)
        u2 = User(username=f"notif_u2_{suffix}", email=f"notif_u2_{suffix}@nexusops.local", password_hash=get_password_hash("NotifPass@123"), role="viewer", is_active=True)
        db.add_all([u1, u2])
        db.flush()
        notif = Notification(user_id=u1.id, event_type="info", title="Private", message="User 1 private notification", is_read=False)
        db.add(notif)
        db.commit()
        u1_name, u2_name, u1_id, u2_id, n_id = u1.username, u2.username, u1.id, u2.id, notif.id
    finally:
        db.close()

    try:
        u2_headers = {"Authorization": f"Bearer {create_access_token(subject=u2_name, role='viewer')}"}
        u1_headers = {"Authorization": f"Bearer {create_access_token(subject=u1_name, role='viewer')}"}
        assert client.post(f"/api/notifications/{n_id}/read", headers=u2_headers).status_code == 403
        assert client.post(f"/api/notifications/{n_id}/read", headers=u1_headers).status_code == 200
    finally:
        db = SessionLocal()
        try:
            db.query(Notification).filter(Notification.id == n_id).delete()
            db.query(User).filter(User.id.in_([u1_id, u2_id])).delete(synchronize_session=False)
            db.commit()
        finally:
            db.close()


def test_release_job_lock_checks_worker_ownership():
    suffix = uuid.uuid4().hex[:6]
    db = SessionLocal()
    try:
        job = Job(job_name=f"lock-test-{suffix}", status="queued")
        db.add(job)
        db.commit()
        job_id = job.id
        assert acquire_job_lock(db, job_id, "worker-owner") is True
        assert release_job_lock(db, job_id, worker_id="wrong-owner") is False
        assert db.get(Job, job_id).locked_by == "worker-owner"
        assert release_job_lock(db, job_id, worker_id="worker-owner") is True
        assert db.get(Job, job_id).locked_by is None
    finally:
        db.query(Job).filter(Job.id == job_id).delete()
        db.commit()
        db.close()


@pytest.mark.anyio
async def test_guacamole_retry_respects_backoff_unless_forced():
    guacamole_service.clear_active_rdp_tokens()
    session_uuid = f"backoff-sess-{uuid.uuid4().hex[:6]}"
    fernet_key = Fernet.generate_key().decode("ascii")
    future_ts = datetime.now(timezone.utc) + timedelta(seconds=120)

    db = SessionLocal()
    try:
        with patch.dict("os.environ", {"CREDENTIAL_ENCRYPTION_KEY": fernet_key}):
            db.add(
                PendingTokenRevocation(
                    session_uuid=session_uuid,
                    protocol="rdp",
                    encrypted_token=encrypt_secret("tok-backoff-test"),
                    attempts=2,
                    last_error="transient",
                    next_retry_at=future_ts,
                    created_at=datetime.now(timezone.utc),
                    updated_at=datetime.now(timezone.utc),
                )
            )
            db.commit()
    finally:
        db.close()

    fake_settings = MagicMock()
    fake_settings.GUACAMOLE_URL = "http://guac.local/guacamole"
    fake_settings.GUACAMOLE_VERIFY_TLS = True
    fake_settings.GUACAMOLE_TIMEOUT_SECONDS = 5

    ok_resp = MagicMock(status_code=204)
    ok_client = MagicMock()
    ok_client.__aenter__ = AsyncMock(return_value=ok_client)
    ok_client.__aexit__ = AsyncMock(return_value=False)
    ok_client.delete = AsyncMock(return_value=ok_resp)

    try:
        with (
            patch.dict("os.environ", {"CREDENTIAL_ENCRYPTION_KEY": fernet_key}),
            patch("app.services.guacamole_service.get_settings", return_value=fake_settings),
            patch("app.services.guacamole_service.httpx.AsyncClient", return_value=ok_client),
        ):
            skipped = await guacamole_service.retry_pending_guacamole_revocations(force=False)
            assert skipped["attempted"] == 0 and skipped["skipped_backoff"] >= 1
            assert ok_client.delete.await_count == 0

            forced = await guacamole_service.retry_pending_guacamole_revocations(force=True)
            assert forced["revoked"] >= 1 and ok_client.delete.await_count == 1
            assert guacamole_service.is_token_revocation_pending(session_uuid) is False
    finally:
        db = SessionLocal()
        try:
            db.query(PendingTokenRevocation).filter(PendingTokenRevocation.session_uuid == session_uuid).delete(synchronize_session=False)
            db.commit()
        finally:
            db.close()


def test_schedule_tick_does_not_duplicate_claimed_occurrence(client: TestClient):
    headers, admin_id = _headers()
    suffix = uuid.uuid4().hex[:6]
    db = SessionLocal()
    try:
        h = InventoryHost(hostname=f"sched-host-{suffix}", ip_address="10.92.6.1", operating_system="Ubuntu 24.04", connection_type="ssh", is_active=True)
        pb = Playbook(name=f"sched_pb_{suffix}", file_path=f"audits/sched_pb_{suffix}.yml", category="audits", os_compatibility="linux", approved=True, validation_status="valid")
        db.add_all([h, pb])
        db.flush()
        sched = Schedule(
            name=f"SchedDup-{suffix}",
            playbook_id=pb.id,
            target_hosts=h.hostname,
            schedule_type="daily",
            schedule_expression="09:00",
            timezone="Asia/Kolkata",
            enabled=True,
            next_run_at=datetime.now(timezone.utc) - timedelta(minutes=5),
            created_by=admin_id,
        )
        db.add(sched)
        db.commit()
        h_id, pb_id, s_id = h.id, pb.id, sched.id
    finally:
        db.close()

    try:
        with patch("app.api.jobs.dispatch_existing_playbook_job"):
            r1 = client.post("/api/schedules/tick", headers=headers)
            r2 = client.post("/api/schedules/tick", headers=headers)
            assert r1.status_code == 200 and r2.status_code == 200
            assert len([t for t in r1.json()["triggered"] if t["schedule_id"] == s_id]) == 1
            assert len([t for t in r2.json()["triggered"] if t["schedule_id"] == s_id]) == 0
        db = SessionLocal()
        try:
            assert db.query(Job).filter(Job.schedule_id == s_id).count() == 1
        finally:
            db.close()
    finally:
        db = SessionLocal()
        try:
            db.query(Job).filter(Job.schedule_id == s_id).delete(synchronize_session=False)
            db.query(Schedule).filter(Schedule.id == s_id).delete()
            db.query(Playbook).filter(Playbook.id == pb_id).delete()
            db.query(InventoryHost).filter(InventoryHost.id == h_id).delete()
            db.commit()
        finally:
            db.close()


@pytest.mark.anyio
async def test_periodic_revocation_retry_loop_executes_and_stops_cleanly():
    calls = 0

    async def _fake_retry(*, force: bool = False):
        nonlocal calls
        assert force is False
        calls += 1
        return {
            "attempted": 0,
            "revoked": 0,
            "skipped_backoff": 0,
            "unreadable": 0,
            "remaining": 0,
        }

    with patch(
        "app.services.guacamole_service.retry_pending_guacamole_revocations",
        side_effect=_fake_retry,
    ):
        task, stop_ev = guacamole_service.start_revocation_retry_loop(interval_seconds=0.05)
        await asyncio.sleep(0.18)
        await guacamole_service.stop_revocation_retry_loop(task, stop_ev)
        assert task.done()
        assert calls >= 1


@pytest.mark.anyio
async def test_unreadable_encrypted_token_backs_off_and_reports_unreadable():
    guacamole_service.clear_active_rdp_tokens()
    session_uuid = f"badkey-sess-{uuid.uuid4().hex[:6]}"
    settings_a = MagicMock(
        CREDENTIAL_ENCRYPTION_KEY=Fernet.generate_key().decode("ascii"),
        SECRET_KEY="secret-key-a-for-encryption-rotation-test-0000000001",
    )
    settings_b = MagicMock(
        CREDENTIAL_ENCRYPTION_KEY=Fernet.generate_key().decode("ascii"),
        SECRET_KEY="secret-key-b-for-encryption-rotation-test-0000000002",
    )
    now = datetime.now(timezone.utc)

    db = SessionLocal()
    try:
        with patch("app.services.enterprise_service.get_settings", return_value=settings_a):
            db.add(
                PendingTokenRevocation(
                    session_uuid=session_uuid,
                    protocol="rdp",
                    encrypted_token=encrypt_secret("secret-never-exposed"),
                    attempts=1,
                    last_error="transient",
                    next_retry_at=now - timedelta(seconds=5),
                    created_at=now,
                    updated_at=now,
                )
            )
            db.commit()
    finally:
        db.close()

    try:
        with patch("app.services.enterprise_service.get_settings", return_value=settings_b):
            summary = await guacamole_service.retry_pending_guacamole_revocations(force=True)
            assert summary["unreadable"] >= 1

        db = SessionLocal()
        try:
            row = (
                db.query(PendingTokenRevocation)
                .filter(PendingTokenRevocation.session_uuid == session_uuid)
                .first()
            )
            assert row is not None
            assert row.attempts == 2
            assert "decrypt" in (row.last_error or "").lower()
            assert "secret-never-exposed" not in (row.last_error or "")
            retry_ts = (
                row.next_retry_at
                if row.next_retry_at.tzinfo is not None
                else row.next_retry_at.replace(tzinfo=timezone.utc)
            )
            assert retry_ts > now
        finally:
            db.close()
    finally:
        db = SessionLocal()
        try:
            db.query(PendingTokenRevocation).filter(
                PendingTokenRevocation.session_uuid == session_uuid
            ).delete(synchronize_session=False)
            db.commit()
        finally:
            db.close()


def test_lease_heartbeat_context_manager_runs_and_stops_thread():
    import time

    suffix = uuid.uuid4().hex[:6]
    owner = f"hb-ctx-{suffix}:deployment:1"
    old_ts = datetime.now(timezone.utc) - timedelta(minutes=10)

    db = SessionLocal()
    try:
        dep = SoftwareDeployment(
            package_name="curl",
            package_version="8.0",
            target_os="linux",
            install_mode="install",
            target_hosts='["hb-ctx-host"]',
            status="running",
            started_at=old_ts,
            locked_by=owner,
            locked_at=old_ts,
        )
        db.add(dep)
        db.commit()
        dep_id = dep.id
    finally:
        db.close()

    try:
        with LeaseHeartbeat(SoftwareDeployment, dep_id, owner, interval_seconds=0.05) as hb:
            time.sleep(0.18)
            assert hb._thread is not None and hb._thread.is_alive()
        assert hb._thread is not None and not hb._thread.is_alive()

        db = SessionLocal()
        try:
            refreshed = db.get(SoftwareDeployment, dep_id)
            ts = (
                refreshed.locked_at
                if refreshed.locked_at.tzinfo is not None
                else refreshed.locked_at.replace(tzinfo=timezone.utc)
            )
            assert ts > old_ts
        finally:
            db.close()
    finally:
        db = SessionLocal()
        try:
            db.query(SoftwareDeployment).filter(SoftwareDeployment.id == dep_id).delete()
            db.commit()
        finally:
            db.close()


def test_execute_playbook_does_not_overwrite_concurrent_cancel(tmp_path):
    from app.services.playbook_service import execute_playbook

    suffix = uuid.uuid4().hex[:6]
    pb_file = tmp_path / f"cancel_race_{suffix}.yml"
    pb_file.write_text("- hosts: all\n  tasks: []\n", encoding="utf-8")

    db = SessionLocal()
    try:
        user = db.query(User).filter(User.username == "stab_admin").first()
        if not user:
            user = User(
                username="stab_admin",
                email="stab_admin@nexusops.local",
                password_hash=get_password_hash("StabFix@123"),
                role="administrator",
                is_active=True,
            )
            db.add(user)
            db.flush()
        host = InventoryHost(
            hostname=f"race-host-{suffix}",
            ip_address="10.92.7.1",
            operating_system="Ubuntu 24.04",
            connection_type="ssh",
            is_active=True,
        )
        pb = Playbook(
            name=f"cancel_race_{suffix}",
            file_path=pb_file.name,
            category="general",
            os_compatibility="linux",
            approved=True,
            validation_status="valid",
        )
        db.add_all([host, pb])
        db.flush()
        job = Job(job_name=f"race-job-{suffix}", playbook_id=pb.id, status="queued", started_by=user.id)
        db.add(job)
        db.commit()
        h_id, pb_id, job_id = host.id, pb.id, job.id
    finally:
        db.close()

    def _fake_runner(**_kwargs):
        # Simulate another worker cancelling the job while ansible_runner runs
        inner = SessionLocal()
        try:
            j = inner.get(Job, job_id)
            j.status = "cancelled"
            j.cancel_requested = True
            inner.commit()
        finally:
            inner.close()
        mock_r = MagicMock()
        mock_r.rc = 0
        mock_r.stdout = None
        mock_r.stderr = None
        mock_r.stats = {"ok": {f"race-host-{suffix}": 1}}
        mock_r.events = []
        return mock_r

    try:
        db = SessionLocal()
        try:
            job = db.get(Job, job_id)
            pb = db.get(Playbook, pb_id)
            host = db.get(InventoryHost, h_id)
            user = db.query(User).filter(User.username == "stab_admin").first()
            with (
                patch("app.services.playbook_service.get_playbook_root", return_value=tmp_path.resolve()),
                patch("app.services.playbook_service.ansible_runner.run", side_effect=_fake_runner),
            ):
                execute_playbook(db, pb, [host], user, check_mode=True, forks=1, extra_vars={}, existing_job=job)
            db.refresh(job)
            assert job.status == "cancelled"
        finally:
            db.close()
    finally:
        db = SessionLocal()
        try:
            db.query(Job).filter(Job.id == job_id).delete()
            db.query(Playbook).filter(Playbook.id == pb_id).delete()
            db.query(InventoryHost).filter(InventoryHost.id == h_id).delete()
            db.commit()
        finally:
            db.close()
