import uuid
from datetime import datetime, timezone
from unittest.mock import AsyncMock, patch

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
        return {"Authorization": f"Bearer {create_access_token(subject=username, role='administrator')}"}, user.id
    finally:
        db.close()


def test_startup_recovery_cleans_queued_and_running_jobs_and_deployments():
    suffix = uuid.uuid4().hex[:6]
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

        cj_q = ConnectivityJob(host_id=h.id, status="queued")
        cj_r = ConnectivityJob(host_id=h.id, status="running", started_at=datetime.now(timezone.utc))
        pj_q = Job(job_name=f"stab-pb-q-{suffix}", status="queued")
        pj_r = Job(job_name=f"stab-pb-r-{suffix}", status="running", started_at=datetime.now(timezone.utc))
        dep_q = SoftwareDeployment(
            package_name="curl",
            package_version="8.0",
            target_os="linux",
            install_mode="install",
            target_hosts=f'["{h.hostname}"]',
            status="queued",
        )
        db.add_all([cj_q, cj_r, pj_q, pj_r, dep_q])
        db.flush()
        dep_res = SoftwareDeploymentResult(
            deployment_id=dep_q.id,
            hostname=h.hostname,
            status="queued",
            verification_status="pending",
        )
        db.add(dep_res)
        db.commit()

        ids = {
            "h": h.id,
            "cj": [cj_q.id, cj_r.id],
            "pj": [pj_q.id, pj_r.id],
            "dep": dep_q.id,
        }
    finally:
        db.close()

    db = SessionLocal()
    try:
        assert recover_stale_jobs(db, recover_all_inflight=True) >= 2
        assert recover_stale_playbook_jobs(db, recover_all_inflight=True) >= 2
        assert recover_stale_deployments(db) >= 1

        for cj_id in ids["cj"]:
            row = db.query(ConnectivityJob).filter(ConnectivityJob.id == cj_id).first()
            assert row.status == "failed"
            assert "restart" in (row.error_message or "").lower()

        for pj_id in ids["pj"]:
            row = db.query(Job).filter(Job.id == pj_id).first()
            assert row.status == "failed"
            assert row.locked_by is None

        dep_after = db.query(SoftwareDeployment).filter(SoftwareDeployment.id == ids["dep"]).first()
        assert dep_after.status == "failed"
        assert dep_after.results[0].status == "failed"
        assert dep_after.results[0].verification_status == "failed"
    finally:
        db.query(SoftwareDeployment).filter(SoftwareDeployment.id == ids["dep"]).delete()
        db.query(ConnectivityJob).filter(ConnectivityJob.id.in_(ids["cj"])).delete(synchronize_session=False)
        db.query(Job).filter(Job.id.in_(ids["pj"])).delete(synchronize_session=False)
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
        sess_uuid = f"stab-rdp-sess-{suffix}"
        sess = RdpSession(
            session_uuid=sess_uuid,
            profile_id=prof.id,
            host_id=win_active.id,
            user_id=admin_id,
            guacamole_connection_id="nexusops-stab",
            status="active",
        )
        db.add(sess)
        db.commit()
        p_id, p_inact_id, h_ids = prof.id, prof_inact.id, [win_active.id, win_inactive.id]
    finally:
        db.close()

    try:
        # Inactive Windows host cannot be tested/connected via RDP
        assert client.post(f"/api/rdp/profiles/{p_inact_id}/test", headers=headers).status_code == 409
        assert client.post(f"/api/rdp/profiles/{p_inact_id}/connect", headers=headers).status_code == 409

        # Deleting an RDP profile revokes active Guacamole token & closes session
        with patch("app.api.rdp.revoke_guacamole_token", new=AsyncMock(return_value=True)) as mock_rev:
            del_res = client.delete(f"/api/rdp/profiles/{p_id}", headers=headers)
            assert del_res.status_code == 204
            mock_rev.assert_awaited_once_with(sess_uuid)

        db = SessionLocal()
        try:
            closed = db.query(RdpSession).filter(RdpSession.session_uuid == sess_uuid).first()
            assert closed.status == "closed"
            assert closed.close_reason == "RDP profile deleted"
        finally:
            db.close()
    finally:
        db = SessionLocal()
        try:
            db.query(RdpSession).filter(RdpSession.session_uuid == sess_uuid).delete()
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
            patch("app.services.guacamole_service.revoke_guacamole_token", new=AsyncMock(return_value=True)) as mock_rev,
            patch("app.services.vnc_tunnel_service.close_vnc_ssh_tunnel", new=AsyncMock(return_value=True)) as mock_close_vt,
        ):
            del_ssh = client.delete(f"/api/terminal/profiles/{ssh_prof_id}", headers=headers)
            assert del_ssh.status_code == 204
            mock_stop_tun.assert_awaited_once_with(f"tid-{suffix}")
            assert mock_rev.await_count == 2
            assert mock_close_vt.await_count == 2

        db = SessionLocal()
        try:
            tp = db.query(SshTunnelProfile).filter(SshTunnelProfile.id == tun_id).first()
            assert tp.status == "stopped"
            assert tp.active_tunnel_id is None
            assert tp.profile_id is None

            # Re-activate one VNC session to verify delete_vnc_profile cleanup too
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
            patch("app.api.vnc.revoke_guacamole_token", new=AsyncMock(return_value=True)) as mock_vnc_rev,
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
            assert s1.close_reason == "VNC profile deleted"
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
