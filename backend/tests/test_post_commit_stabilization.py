import uuid
from datetime import datetime, timedelta, timezone
from unittest.mock import AsyncMock, MagicMock, patch

import httpx
import pytest
from fastapi.testclient import TestClient

from app.core.database import SessionLocal
from app.core.init_db import init_db
from app.core.security import create_access_token, get_password_hash
from app.main import app
from app.models.models import (
    AuditLog,
    ConnectionProfile,
    ConnectivityJob,
    InventoryHost,
    Job,
    RdpConnectionProfile,
    RdpSession,
    SoftwareDeployment,
    SoftwareDeploymentResult,
    SshHostFingerprint,
    SshTunnelProfile,
    User,
    VncConnectionProfile,
    VncSession,
)
from app.services import guacamole_service
from app.workers.connectivity_worker import recover_stale_jobs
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

        # Connectivity jobs: ours, other-live (fresh lease), other-expired (stale lease)
        cj_ours = ConnectivityJob(
            host_id=h.id,
            status="running",
            started_at=now,
            locked_by=f"{our_worker}:connectivity:1",
            locked_at=now,
        )
        cj_other_live = ConnectivityJob(
            host_id=h.id,
            status="running",
            started_at=now,
            locked_by=f"{other_worker}:connectivity:2",
            locked_at=now,
        )
        cj_other_expired = ConnectivityJob(
            host_id=h.id,
            status="running",
            started_at=expired,
            locked_by=f"{other_worker}:connectivity:3",
            locked_at=expired,
        )

        # Playbook jobs: ours, other-live, other-expired
        pj_ours = Job(
            job_name=f"stab-pb-ours-{suffix}",
            status="running",
            started_at=now,
            locked_by=f"{our_worker}:playbook:1",
            locked_at=now,
        )
        pj_other_live = Job(
            job_name=f"stab-pb-live-{suffix}",
            status="running",
            started_at=now,
            locked_by=f"{other_worker}:playbook:2",
            locked_at=now,
        )
        pj_other_expired = Job(
            job_name=f"stab-pb-exp-{suffix}",
            status="running",
            started_at=expired,
            locked_by=f"{other_worker}:playbook:3",
            locked_at=expired,
        )

        # Deployments: ours (with one completed + one running host result), other-live, other-expired
        dep_ours = SoftwareDeployment(
            package_name="curl",
            package_version="8.0",
            target_os="linux",
            install_mode="install",
            target_hosts=f'["{h.hostname}", "done-host"]',
            status="running",
            started_at=now,
            locked_by=f"{our_worker}:deployment:1",
            locked_at=now,
        )
        dep_other_live = SoftwareDeployment(
            package_name="vim",
            package_version="9.0",
            target_os="linux",
            install_mode="install",
            target_hosts=f'["{h.hostname}"]',
            status="running",
            started_at=now,
            locked_by=f"{other_worker}:deployment:2",
            locked_at=now,
        )
        dep_other_expired = SoftwareDeployment(
            package_name="htop",
            package_version="3.0",
            target_os="linux",
            install_mode="install",
            target_hosts=f'["{h.hostname}"]',
            status="running",
            started_at=expired,
            locked_by=f"{other_worker}:deployment:3",
            locked_at=expired,
        )
        db.add_all(
            [
                cj_ours,
                cj_other_live,
                cj_other_expired,
                pj_ours,
                pj_other_live,
                pj_other_expired,
                dep_ours,
                dep_other_live,
                dep_other_expired,
            ]
        )
        db.flush()
        db.add_all(
            [
                SoftwareDeploymentResult(
                    deployment_id=dep_ours.id,
                    hostname=h.hostname,
                    status="running",
                    verification_status="pending",
                ),
                SoftwareDeploymentResult(
                    deployment_id=dep_ours.id,
                    hostname="done-host",
                    status="success",
                    verification_status="verified",
                ),
                SoftwareDeploymentResult(
                    deployment_id=dep_other_live.id,
                    hostname=h.hostname,
                    status="running",
                    verification_status="pending",
                ),
                SoftwareDeploymentResult(
                    deployment_id=dep_other_expired.id,
                    hostname=h.hostname,
                    status="running",
                    verification_status="pending",
                ),
            ]
        )
        db.commit()

        ids = {
            "h": h.id,
            "cj_ours": cj_ours.id,
            "cj_live": cj_other_live.id,
            "cj_exp": cj_other_expired.id,
            "pj_ours": pj_ours.id,
            "pj_live": pj_other_live.id,
            "pj_exp": pj_other_expired.id,
            "dep_ours": dep_ours.id,
            "dep_live": dep_other_live.id,
            "dep_exp": dep_other_expired.id,
        }
    finally:
        db.close()

    db = SessionLocal()
    try:
        assert recover_stale_jobs(db, recover_all_inflight=True, worker_owner=our_worker) == 2
        assert recover_stale_playbook_jobs(db, recover_all_inflight=True, worker_owner=our_worker) == 2
        assert recover_stale_deployments(db, recover_all_inflight=True, worker_owner=our_worker) == 2

        # Connectivity: ours + expired recovered; other worker's live job untouched
        row_ours = db.get(ConnectivityJob, ids["cj_ours"])
        row_live = db.get(ConnectivityJob, ids["cj_live"])
        row_exp = db.get(ConnectivityJob, ids["cj_exp"])
        assert row_ours.status == "failed" and row_ours.locked_by is None
        assert our_worker in (row_ours.error_message or "")
        assert row_exp.status == "failed" and row_exp.locked_by is None
        assert "expired" in (row_exp.error_message or "").lower()
        assert row_live.status == "running" and row_live.locked_by == f"{other_worker}:connectivity:2"

        # Playbook: ours + expired recovered with history reason; other live untouched
        pb_ours = db.get(Job, ids["pj_ours"])
        pb_live = db.get(Job, ids["pj_live"])
        pb_exp = db.get(Job, ids["pj_exp"])
        assert pb_ours.status == "failed" and pb_ours.locked_by is None
        assert any(our_worker in (r.error_message or "") for r in pb_ours.results)
        assert pb_exp.status == "failed" and pb_exp.locked_by is None
        assert any("expired" in (r.error_message or "").lower() for r in pb_exp.results)
        assert pb_live.status == "running" and pb_live.locked_by == f"{other_worker}:playbook:2"

        # Deployments: ours + expired recovered; completed host result preserved; other live untouched
        d_ours = db.get(SoftwareDeployment, ids["dep_ours"])
        d_live = db.get(SoftwareDeployment, ids["dep_live"])
        d_exp = db.get(SoftwareDeployment, ids["dep_exp"])
        assert d_ours.status == "failed" and d_ours.locked_by is None
        res_by_host = {r.hostname: r for r in d_ours.results}
        assert res_by_host["done-host"].status == "success"
        assert res_by_host["done-host"].verification_status == "verified"
        assert res_by_host[f"stab-rec-{suffix}"].status == "failed"
        assert d_exp.status == "failed" and d_exp.locked_by is None
        assert d_live.status == "running" and d_live.locked_by == f"{other_worker}:deployment:2"
    finally:
        db.query(SoftwareDeployment).filter(
            SoftwareDeployment.id.in_([ids["dep_ours"], ids["dep_live"], ids["dep_exp"]])
        ).delete(synchronize_session=False)
        db.query(ConnectivityJob).filter(
            ConnectivityJob.id.in_([ids["cj_ours"], ids["cj_live"], ids["cj_exp"]])
        ).delete(synchronize_session=False)
        db.query(Job).filter(
            Job.id.in_([ids["pj_ours"], ids["pj_live"], ids["pj_exp"]])
        ).delete(synchronize_session=False)
        db.query(InventoryHost).filter(InventoryHost.id == ids["h"]).delete()
        db.commit()
        db.close()


def test_rdp_profile_rejects_inactive_host_and_delete_closes_active_session(client: TestClient):
    headers, admin_id = _headers()
    suffix = uuid.uuid4().hex[:6]
    db = SessionLocal()
    try:
        win_active = InventoryHost(
            hostname=f"stab-win-act-{suffix}",
            ip_address="10.92.1.1",
            operating_system="Windows 11",
            connection_type="winrm",
            is_active=True,
        )
        win_inactive = InventoryHost(
            hostname=f"stab-win-inact-{suffix}",
            ip_address="10.92.1.2",
            operating_system="Windows 11",
            connection_type="winrm",
            is_active=False,
        )
        db.add_all([win_active, win_inactive])
        db.flush()
        prof = RdpConnectionProfile(
            name=f"StabRdpDel-{suffix}",
            host_id=win_active.id,
            rdp_port=3389,
            username="Administrator",
            created_by=admin_id,
        )
        prof_inact = RdpConnectionProfile(
            name=f"StabRdpInact-{suffix}",
            host_id=win_inactive.id,
            rdp_port=3389,
            username="Administrator",
            created_by=admin_id,
        )
        db.add_all([prof, prof_inact])
        db.flush()
        active_uuid = f"stab-rdp-act-{suffix}"
        inactive_uuid = f"stab-rdp-closed-{suffix}"
        db.add_all(
            [
                RdpSession(
                    session_uuid=active_uuid,
                    profile_id=prof.id,
                    host_id=win_active.id,
                    user_id=admin_id,
                    guacamole_connection_id="nexusops-stab",
                    status="active",
                ),
                RdpSession(
                    session_uuid=inactive_uuid,
                    profile_id=prof.id,
                    host_id=win_active.id,
                    user_id=admin_id,
                    guacamole_connection_id="nexusops-stab-old",
                    status="closed",
                    close_reason="User disconnected",
                ),
            ]
        )
        db.commit()
        p_id, p_inact_id, h_ids = prof.id, prof_inact.id, [win_active.id, win_inactive.id]
    finally:
        db.close()

    try:
        # Inactive Windows host cannot be tested/connected via RDP
        assert client.post(f"/api/rdp/profiles/{p_inact_id}/test", headers=headers).status_code == 409
        assert client.post(f"/api/rdp/profiles/{p_inact_id}/connect", headers=headers).status_code == 409

        # Deleting an RDP profile revokes active Guacamole token & leaves inactive session history intact
        with patch("app.api.rdp.revoke_guacamole_token", new=AsyncMock(return_value=True)) as mock_rev:
            del_res = client.delete(f"/api/rdp/profiles/{p_id}", headers=headers)
            assert del_res.status_code == 204
            mock_rev.assert_awaited_once_with(active_uuid)

        db = SessionLocal()
        try:
            closed = db.query(RdpSession).filter(RdpSession.session_uuid == active_uuid).first()
            assert closed.status == "closed"
            assert closed.close_reason == "RDP profile deleted"
            old_sess = db.query(RdpSession).filter(RdpSession.session_uuid == inactive_uuid).first()
            assert old_sess.status == "closed"
            assert old_sess.close_reason == "User disconnected"
            audit = (
                db.query(AuditLog)
                .filter(AuditLog.action == "RDP_PROFILE_DELETED", AuditLog.target == f"StabRdpDel-{suffix}")
                .first()
            )
            assert audit is not None
            assert "revoked_tokens=1" in (audit.details or "")
            assert "pending_revocations=0" in (audit.details or "")
        finally:
            db.close()
    finally:
        db = SessionLocal()
        try:
            db.query(RdpSession).filter(
                RdpSession.session_uuid.in_([active_uuid, inactive_uuid])
            ).delete(synchronize_session=False)
            db.query(RdpConnectionProfile).filter(
                RdpConnectionProfile.id.in_([p_id, p_inact_id])
            ).delete(synchronize_session=False)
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
        ssh_host = InventoryHost(
            hostname=f"stab-ssh-{suffix}",
            ip_address="10.92.2.1",
            operating_system="Ubuntu 24.04",
            connection_type="ssh",
            is_active=True,
        )
        db.add(ssh_host)
        db.flush()
        db.add(
            SshHostFingerprint(
                host_id=ssh_host.id,
                hostname=ssh_host.hostname,
                ip_address=ssh_host.ip_address,
                port=22,
                fingerprint_sha256="SHA256:stabtestfp",
            )
        )
        ssh_prof = ConnectionProfile(
            name=f"StabSsh-{suffix}",
            host_id=ssh_host.id,
            ssh_username="ansible",
            ssh_port=22,
            auth_method="password",
            created_by=admin_id,
        )
        db.add(ssh_prof)
        db.flush()
        tun_prof = SshTunnelProfile(
            name=f"StabTun-{suffix}",
            host_id=ssh_host.id,
            profile_id=ssh_prof.id,
            ssh_username="ansible",
            ssh_port=22,
            tunnel_type="dynamic",
            bind_address="127.0.0.1",
            listen_port=19123,
            status="active",
            active_tunnel_id=f"tid-{suffix}",
            created_by=admin_id,
        )
        vnc_prof = VncConnectionProfile(
            name=f"StabVnc-{suffix}",
            host_id=ssh_host.id,
            host_source="inventory",
            target_host=ssh_host.ip_address,
            vnc_port=5901,
            display_number=1,
            server_type="tigervnc",
            auth_mode="none",
            encryption_mode="ssh_tunnel",
            ssh_profile_id=ssh_prof.id,
            remote_vnc_host="127.0.0.1",
            created_by=admin_id,
        )
        db.add_all([tun_prof, vnc_prof])
        db.flush()
        vnc_sess_1 = f"stab-vnc-1-{suffix}"
        vnc_sess_2 = f"stab-vnc-2-{suffix}"
        db.add_all(
            [
                VncSession(
                    session_uuid=vnc_sess_1,
                    profile_id=vnc_prof.id,
                    host_id=ssh_host.id,
                    target_host=ssh_host.ip_address,
                    target_port=5901,
                    user_id=admin_id,
                    guacamole_connection_id="nexusops-vnc-1",
                    tunnel_id=f"vt-1-{suffix}",
                    status="active",
                ),
                VncSession(
                    session_uuid=vnc_sess_2,
                    profile_id=vnc_prof.id,
                    host_id=ssh_host.id,
                    target_host=ssh_host.ip_address,
                    target_port=5901,
                    user_id=admin_id,
                    guacamole_connection_id="nexusops-vnc-2",
                    tunnel_id=f"vt-2-{suffix}",
                    status="active",
                ),
            ]
        )
        db.commit()
        ssh_host_id, ssh_prof_id, tun_id, vnc_prof_id = (
            ssh_host.id,
            ssh_prof.id,
            tun_prof.id,
            vnc_prof.id,
        )
    finally:
        db.close()

    try:
        # Delete SSH profile: stops referencing SSH tunnel profile + tears down VNC tunnels/tokens
        with (
            patch("app.api.terminal.stop_active_tunnel_async", new=AsyncMock()) as mock_stop_tun,
            patch(
                "app.services.guacamole_service.revoke_guacamole_token",
                new=AsyncMock(return_value=True),
            ) as mock_rev,
            patch(
                "app.services.vnc_tunnel_service.close_vnc_ssh_tunnel",
                new=AsyncMock(return_value=True),
            ) as mock_close_vt,
        ):
            del_ssh = client.delete(f"/api/terminal/profiles/{ssh_prof_id}", headers=headers)
            assert del_ssh.status_code == 204
            mock_stop_tun.assert_awaited_once_with(f"tid-{suffix}")
            assert mock_rev.await_count == 2
            assert mock_close_vt.await_count == 2

        db = SessionLocal()
        try:
            tp = db.get(SshTunnelProfile, tun_id)
            assert tp.status == "stopped"
            assert tp.active_tunnel_id is None
            assert tp.profile_id is None

            # Re-activate one VNC session to verify delete_vnc_profile handles unavailable Guacamole
            s1 = db.query(VncSession).filter(VncSession.session_uuid == vnc_sess_1).first()
            s2 = db.query(VncSession).filter(VncSession.session_uuid == vnc_sess_2).first()
            assert s1.status == "closed" and s2.status == "closed"
            assert s1.close_reason == "Referenced SSH profile deleted"
            s1.status = "active"
            s1.tunnel_id = f"vt-1b-{suffix}"
            db.commit()
        finally:
            db.close()

        with (
            patch("app.api.vnc.revoke_guacamole_token", new=AsyncMock(return_value=False)) as mock_vnc_rev,
            patch("app.api.vnc.close_vnc_ssh_tunnel", new=AsyncMock(return_value=True)) as mock_vnc_close,
        ):
            del_vnc = client.delete(f"/api/vnc/profiles/{vnc_prof_id}", headers=headers)
            assert del_vnc.status_code == 204
            mock_vnc_rev.assert_awaited_once_with(vnc_sess_1)
            mock_vnc_close.assert_awaited_once_with(vnc_sess_1)

        db = SessionLocal()
        try:
            s1 = db.query(VncSession).filter(VncSession.session_uuid == vnc_sess_1).first()
            assert s1.status == "closed"
            assert "token revocation pending" in (s1.close_reason or "")
            audit = (
                db.query(AuditLog)
                .filter(AuditLog.action == "VNC_PROFILE_DELETED", AuditLog.target == f"StabVnc-{suffix}")
                .first()
            )
            assert audit is not None
            assert "pending_revocations=1" in (audit.details or "")
        finally:
            db.close()
    finally:
        db = SessionLocal()
        try:
            db.query(VncSession).filter(
                VncSession.session_uuid.in_([vnc_sess_1, vnc_sess_2])
            ).delete(synchronize_session=False)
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
        host = InventoryHost(
            hostname=f"stab-fail-{suffix}",
            ip_address="10.92.3.1",
            operating_system="Ubuntu 24.04",
            connection_type="ssh",
            is_active=True,
        )
        db.add(host)
        db.flush()
        prof = ConnectionProfile(
            name=f"StabSshFail-{suffix}",
            host_id=host.id,
            ssh_username="ansible",
            ssh_port=22,
            auth_method="password",
            created_by=admin_id,
        )
        db.add(prof)
        db.flush()
        tun = SshTunnelProfile(
            name=f"StabTunFail-{suffix}",
            host_id=host.id,
            profile_id=prof.id,
            ssh_username="ansible",
            ssh_port=22,
            tunnel_type="dynamic",
            bind_address="127.0.0.1",
            listen_port=19223,
            status="active",
            active_tunnel_id=f"tid-fail-{suffix}",
            created_by=admin_id,
        )
        db.add(tun)
        db.commit()
        host_id, prof_id, tun_id = host.id, prof.id, tun.id
    finally:
        db.close()

    try:
        # Tunnel stop failure keeps active_tunnel_id for retry & marks status='failed'
        with patch(
            "app.api.terminal.stop_active_tunnel_async",
            new=AsyncMock(side_effect=RuntimeError("boom")),
        ):
            res = client.delete(f"/api/terminal/profiles/{prof_id}", headers=headers)
            assert res.status_code == 204

        db = SessionLocal()
        try:
            tp = db.get(SshTunnelProfile, tun_id)
            assert tp.status == "failed"
            assert tp.active_tunnel_id == f"tid-fail-{suffix}"
            assert tp.profile_id is None
            assert "RuntimeError" in (tp.last_error or "")
            audit = (
                db.query(AuditLog)
                .filter(AuditLog.action == "SSH_PROFILE_DELETED", AuditLog.target == f"StabSshFail-{suffix}")
                .first()
            )
            assert audit is not None and "tunnel_failures=1" in (audit.details or "")
        finally:
            db.close()

        # DB commit error during RDP profile deletion rolls back cleanly and returns 500
        db = SessionLocal()
        try:
            win = InventoryHost(
                hostname=f"stab-win-err-{suffix}",
                ip_address="10.92.3.2",
                operating_system="Windows 11",
                connection_type="winrm",
                is_active=True,
            )
            db.add(win)
            db.flush()
            rdp_prof = RdpConnectionProfile(
                name=f"StabRdpCommitErr-{suffix}",
                host_id=win.id,
                rdp_port=3389,
                username="Administrator",
                created_by=admin_id,
            )
            db.add(rdp_prof)
            db.commit()
            win_id, rdp_prof_id = win.id, rdp_prof.id
        finally:
            db.close()

        try:
            with patch("sqlalchemy.orm.Session.commit", side_effect=RuntimeError("db write failed")):
                err_res = client.delete(f"/api/rdp/profiles/{rdp_prof_id}", headers=headers)
                assert err_res.status_code == 500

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

    # First attempt fails (connection error) -> retained in pending retry queue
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

    # Second attempt succeeds (204) -> cleared from retry queue
    ok_resp = MagicMock(status_code=204)
    ok_client = MagicMock()
    ok_client.__aenter__ = AsyncMock(return_value=ok_client)
    ok_client.__aexit__ = AsyncMock(return_value=False)
    ok_client.delete = AsyncMock(return_value=ok_resp)

    with (
        patch("app.services.guacamole_service.get_settings", return_value=fake_settings),
        patch("app.services.guacamole_service.httpx.AsyncClient", return_value=ok_client),
    ):
        summary = await guacamole_service.retry_pending_guacamole_revocations()
        assert summary == {"attempted": 1, "revoked": 1, "remaining": 0}
        assert guacamole_service.is_token_revocation_pending(session_uuid) is False


def test_lease_heartbeat_renews_only_owned_running_job():
    from app.core.worker_id import LeaseHeartbeat

    suffix = uuid.uuid4().hex[:6]
    owner = f"hb-worker-{suffix}:connectivity:1"
    old_ts = datetime.now(timezone.utc) - timedelta(minutes=8)

    db = SessionLocal()
    try:
        h = InventoryHost(
            hostname=f"hb-host-{suffix}",
            ip_address="10.92.4.1",
            operating_system="Ubuntu 24.04",
            connection_type="ssh",
            is_active=True,
        )
        db.add(h)
        db.flush()
        job = ConnectivityJob(
            host_id=h.id,
            status="running",
            started_at=old_ts,
            locked_by=owner,
            locked_at=old_ts,
        )
        db.add(job)
        db.commit()
        h_id, job_id = h.id, job.id
    finally:
        db.close()

    try:
        hb = LeaseHeartbeat(ConnectivityJob, job_id, owner, interval_seconds=10.0)
        assert hb.renew_once() is True

        db = SessionLocal()
        try:
            refreshed = db.get(ConnectivityJob, job_id)
            refreshed_ts = refreshed.locked_at
            if refreshed_ts.tzinfo is None:
                refreshed_ts = refreshed_ts.replace(tzinfo=timezone.utc)
            assert refreshed_ts > old_ts
        finally:
            db.close()

        # Wrong owner must NOT be able to renew the lease
        wrong_hb = LeaseHeartbeat(ConnectivityJob, job_id, "other-worker:connectivity:99", interval_seconds=10.0)
        assert wrong_hb.renew_once() is False

        # Cancelled job must NOT be renewed
        db = SessionLocal()
        try:
            j = db.get(ConnectivityJob, job_id)
            j.status = "cancelled"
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
    from app.workers.connectivity_worker import run_connectivity_job

    suffix = uuid.uuid4().hex[:6]
    db = SessionLocal()
    try:
        h = InventoryHost(
            hostname=f"cancel-host-{suffix}",
            ip_address="10.92.4.2",
            operating_system="Ubuntu 24.04",
            connection_type="ssh",
            is_active=True,
        )
        db.add(h)
        db.flush()
        job = ConnectivityJob(host_id=h.id, status="queued")
        db.add(job)
        db.commit()
        h_id, job_id = h.id, job.id
    finally:
        db.close()

    def _fake_connectivity_cancel(_host):
        # Simulate user cancelling the job while connectivity check is in flight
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
        return {
            "status": "online",
            "checked_at": datetime.now(timezone.utc),
            "message": "ok",
            "latency_ms": 5,
        }

    try:
        with patch("app.workers.connectivity_worker.test_host_connectivity", side_effect=_fake_connectivity_cancel):
            run_connectivity_job(job_id)

        db = SessionLocal()
        try:
            after = db.get(ConnectivityJob, job_id)
            assert after.status == "cancelled"
            assert after.locked_by is None
            assert after.locked_at is None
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
            package_name="curl",
            package_version="8.0",
            target_os="linux",
            install_mode="install",
            target_hosts=f'["retry-host-{suffix}"]',
            status="failed",
            started_by=admin_id,
            locked_by="stale-worker:deployment:1",
            locked_at=datetime.now(timezone.utc),
            completed_at=datetime.now(timezone.utc),
        )
        db.add(dep)
        db.flush()
        db.add(
            SoftwareDeploymentResult(
                deployment_id=dep.id,
                hostname=f"retry-host-{suffix}",
                status="failed",
                verification_status="failed",
                error_message="boom",
            )
        )
        db.commit()
        dep_id = dep.id
    finally:
        db.close()

    try:
        with patch("app.api.software.launch_deployment_thread"):
            res = client.post(f"/api/software/deployments/{dep_id}/retry", headers=headers)
            assert res.status_code == 200

        db = SessionLocal()
        try:
            after = db.get(SoftwareDeployment, dep_id)
            assert after.status == "queued"
            assert after.locked_by is None
            assert after.locked_at is None
            assert after.completed_at is None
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
    import asyncio
    from cryptography.fernet import Fernet
    from app.models.models import PendingTokenRevocation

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

        # Verify encrypted persistence without plaintext token in DB
        db = SessionLocal()
        try:
            row = (
                db.query(PendingTokenRevocation)
                .filter(PendingTokenRevocation.session_uuid == session_uuid)
                .first()
            )
            assert row is not None
            assert row.protocol == "vnc"
            assert raw_token not in row.encrypted_token
            assert raw_token not in (row.last_error or "")
        finally:
            db.close()

        # Simulate process restart: wipe all in-memory token dicts
        guacamole_service._ACTIVE_RDP_TOKENS.clear()
        guacamole_service._ACTIVE_TOKEN_PROTOCOLS.clear()
        guacamole_service._PENDING_REVOCATIONS.clear()
        assert guacamole_service.is_token_revocation_pending(session_uuid) is True

        # Concurrent revocation attempts when gateway recovers must send only ONE DELETE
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
            assert r1 is True
            assert r2 is False
            assert ok_client.delete.await_count == 1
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
