import io
import json
from datetime import datetime, timedelta, timezone
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from fastapi.testclient import TestClient

from app.core.database import SessionLocal
from app.core.init_db import init_db
from app.core.security import create_access_token, get_password_hash
from app.main import app
from app.models.models import (
    InstalledApplication,
    InventoryGroup,
    InventoryHost,
    Job,
    JobResult,
    MaintenanceWindow,
    Playbook,
    RdpConnectionProfile,
    RdpSession,
    Schedule,
    SoftwareDeployment,
    SoftwareDeploymentResult,
    SoftwarePackage,
    User,
)
from app.services import guacamole_service
from app.services.playbook_service import execute_playbook, parse_runner_host_results
from app.services.scheduler_service import (
    compute_next_run_utc,
    is_within_maintenance_window,
    validate_schedule_expression,
)
from app.workers.deployment_worker import run_deployment_job


@pytest.fixture(scope="module")
def client():
    db = SessionLocal()
    try:
        init_db(db)
    finally:
        db.close()
    with TestClient(app) as c:
        yield c


def _headers(role: str = "administrator", username: str = "audit_admin") -> dict:
    db = SessionLocal()
    try:
        user = db.query(User).filter(User.username == username).first()
        if not user:
            user = User(
                username=username,
                email=f"{username}@nexusops.local",
                password_hash=get_password_hash("AuditFix@123"),
                role=role,
                is_active=True,
            )
            db.add(user)
            db.commit()
    finally:
        db.close()
    return {"Authorization": f"Bearer {create_access_token(subject=username, role=role)}"}


def test_cron_calculation_month_rollover_and_invalid_dates():
    base = datetime(2026, 1, 31, 10, 0, tzinfo=timezone.utc)  # 15:30 IST
    # 5-field cron: 0 2 * * * in Asia/Kolkata => 2026-02-01 02:00 IST => 2026-01-31 20:30 UTC
    nxt = compute_next_run_utc("cron", "0 2 * * *", "Asia/Kolkata", now_utc=base)
    assert nxt == datetime(2026, 1, 31, 20, 30, tzinfo=timezone.utc)

    # Every 15 minutes
    nxt15 = compute_next_run_utc("cron", "*/15 * * * *", "UTC", now_utc=base)
    assert nxt15 == datetime(2026, 1, 31, 10, 15, tzinfo=timezone.utc)

    # Weekday 0/7 normalization (2026-01-31 is Saturday; Sunday is 2026-02-01)
    nxt_sun = compute_next_run_utc("cron", "30 9 * * 7", "UTC", now_utc=base)
    assert nxt_sun == datetime(2026, 2, 1, 9, 30, tzinfo=timezone.utc)

    # Monthly Jan 31 -> Feb 28 (non-leap year 2026)
    nxt_mon = compute_next_run_utc("monthly", "31 08:00", "UTC", now_utc=base)
    assert nxt_mon == datetime(2026, 2, 28, 8, 0, tzinfo=timezone.utc)

    # Invalid cron bounds rejected
    for bad in ["99 * * * *", "0 25 * * *", "0 0 32 * *", "0 0 * 13 *", "0 0 * * 9", "*/0 * * * *"]:
        with pytest.raises(Exception):
            validate_schedule_expression("cron", bad, "UTC")

    # Unsupported schedule_type rejected
    with pytest.raises(Exception):
        validate_schedule_expression("hourly", "0 * * * *", "UTC")

    # Invalid one-time date rejected (never substituted with now+5m)
    with pytest.raises(ValueError):
        compute_next_run_utc("once", "not-a-real-date", "Asia/Kolkata", now_utc=base)


def test_schedule_api_validation_update_and_dispatch(client: TestClient):
    headers = _headers("administrator", "audit_admin")
    db = SessionLocal()
    try:
        db.query(Schedule).filter(Schedule.name.like("AuditFix%")).delete()
        pb = db.query(Playbook).filter(Playbook.approved.is_(True)).first()
        if not pb:
            pb = Playbook(
                name="audit_fix_pb",
                file_path="audits/linux_system_info_audit.yml",
                category="audits",
                os_compatibility="linux",
                approved=True,
                validation_status="valid",
            )
            db.add(pb)
            db.flush()
        grp = db.query(InventoryGroup).filter(InventoryGroup.name == "audit-fix-grp").first()
        if not grp:
            grp = InventoryGroup(name="audit-fix-grp", operating_system="linux")
            db.add(grp)
            db.flush()
        h = db.query(InventoryHost).filter(InventoryHost.hostname == "audit-lin-1").first()
        if not h:
            h = InventoryHost(
                hostname="audit-lin-1",
                ip_address="10.88.0.1",
                operating_system="Ubuntu 24.04",
                connection_type="ssh",
                status="online",
                inventory_group_id=grp.id,
                is_active=True,
            )
            db.add(h)
        else:
            h.is_active = True
            h.inventory_group_id = grp.id
        db.query(Job).filter(Job.job_name.like("%AuditFix%")).delete()
        db.commit()
        pb_id, host_id, grp_id = pb.id, h.id, grp.id
    finally:
        db.close()

    # Invalid one-time date rejected with HTTP 400
    bad_once = client.post(
        "/api/schedules",
        headers=headers,
        json={
            "name": "AuditFix Bad Once",
            "playbook_id": pb_id,
            "schedule_type": "once",
            "schedule_expression": "2026-99-99T25:99:00",
        },
    )
    assert bad_once.status_code == 400

    # Invalid cron range rejected with HTTP 400
    bad_cron = client.post(
        "/api/schedules",
        headers=headers,
        json={
            "name": "AuditFix Bad Cron",
            "playbook_id": pb_id,
            "schedule_type": "cron",
            "schedule_expression": "99 25 * * *",
        },
    )
    assert bad_cron.status_code == 400

    # Create valid due schedule with extra_vars and dispatch via tick
    due_time = (datetime.now(timezone.utc) - timedelta(minutes=2)).isoformat()
    created = client.post(
        "/api/schedules",
        headers=headers,
        json={
            "name": "AuditFix Once Dispatch",
            "playbook_id": pb_id,
            "schedule_type": "once",
            "schedule_expression": due_time,
            "timezone": "UTC",
            "target_group": "audit-fix-grp",
            "extra_vars": json.dumps({"env": "staging"}),
        },
    )
    assert created.status_code == 201
    sched_id = created.json()["id"]

    # Update schedule via PUT /api/schedules/{id}
    upd = client.put(
        f"/api/schedules/{sched_id}",
        headers=headers,
        json={"name": "AuditFix Once Dispatch Renamed"},
    )
    assert upd.status_code == 200
    assert upd.json()["name"] == "AuditFix Once Dispatch Renamed"

    captured_dispatches = []

    def _capture_dispatch(**kwargs):
        captured_dispatches.append(
            {
                "job_id": kwargs["job"].id,
                "schedule_id": kwargs["job"].schedule_id,
                "hostnames": [h.hostname for h in kwargs["hosts"]],
                "extra_vars": kwargs["extra_vars"],
            }
        )
        return kwargs["job"]

    try:
        with patch("app.api.jobs.dispatch_existing_playbook_job", side_effect=_capture_dispatch):
            tick = client.post("/api/schedules/tick", headers=headers)
            assert tick.status_code == 200
            body = tick.json()
            trig_entry = next(t for t in body["triggered"] if t["schedule_id"] == sched_id)
            created_job_id = trig_entry["job_id"]
            matched_call = next(c for c in captured_dispatches if c["job_id"] == created_job_id)
            assert matched_call["schedule_id"] == sched_id
            assert matched_call["extra_vars"] == {"env": "staging"}
            assert matched_call["hostnames"] == ["audit-lin-1"]

        # One-time schedule should now be disabled; re-enabling expired once should return 400
        tog = client.post(f"/api/schedules/{sched_id}/toggle", headers=headers)
        assert tog.status_code == 400

        # Deleted / inactive maintenance window blocks execution
        db = SessionLocal()
        try:
            assert is_within_maintenance_window(db, 999999) is False
            win = MaintenanceWindow(name="AuditFix Inactive Win", is_active=False)
            db.add(win)
            db.commit()
            db.refresh(win)
            assert is_within_maintenance_window(db, win.id) is False
            db.delete(win)
            db.commit()
        finally:
            db.close()
    finally:
        db = SessionLocal()
        try:
            db.query(Job).filter(Job.job_name.like("%AuditFix%")).delete()
            db.query(Schedule).filter(Schedule.id == sched_id).delete()
            db.query(InventoryHost).filter(InventoryHost.id == host_id).delete()
            db.query(InventoryGroup).filter(InventoryGroup.id == grp_id).delete()
            db.commit()
        finally:
            db.close()


def test_job_retry_restores_settings_and_failed_hosts(client: TestClient):
    headers = _headers("administrator", "audit_admin")
    op_headers = _headers("operator", "audit_op")
    db = SessionLocal()
    try:
        pb = db.query(Playbook).filter(Playbook.approved.is_(True)).first()
        admin = db.query(User).filter(User.username == "audit_admin").first()
        h1 = InventoryHost(
            hostname="retry-ok-1", ip_address="10.88.1.1", connection_type="ssh", is_active=True
        )
        h2 = InventoryHost(
            hostname="retry-fail-2", ip_address="10.88.1.2", connection_type="ssh", is_active=True
        )
        h3 = InventoryHost(
            hostname="retry-unreach-3", ip_address="10.88.1.3", connection_type="ssh", is_active=True
        )
        db.add_all([h1, h2, h3])
        db.flush()
        orig = Job(
            job_name="Audit Retry Orig",
            playbook_id=pb.id,
            status="failed",
            target_hosts="retry-ok-1,retry-fail-2,retry-unreach-3",
            check_mode=True,
            forks=3,
            extra_vars=json.dumps({"region": "in"}),
            priority=2,
            started_by=admin.id,
        )
        db.add(orig)
        db.flush()
        db.add_all(
            [
                JobResult(job_id=orig.id, hostname="retry-ok-1", status="ok"),
                JobResult(job_id=orig.id, hostname="retry-fail-2", status="failed"),
                JobResult(job_id=orig.id, hostname="retry-unreach-3", status="unreachable"),
            ]
        )
        db.commit()
        orig_id, h_ids = orig.id, [h1.id, h2.id, h3.id]
    finally:
        db.close()

    # Other operator cannot retry admin's job
    forbidden = client.post(
        f"/api/jobs/{orig_id}/retry", headers=op_headers, json={"failed_hosts_only": True}
    )
    assert forbidden.status_code == 403

    with patch("app.api.jobs.dispatch_existing_playbook_job") as mock_dispatch:
        res = client.post(
            f"/api/jobs/{orig_id}/retry",
            headers=headers,
            json={"failed_hosts_only": True},
        )
        assert res.status_code == 201
        retry_id = res.json()["id"]
        assert set(res.json()["target_hosts"].split(",")) == {"retry-fail-2", "retry-unreach-3"}
        mock_dispatch.assert_called_once()
        kw = mock_dispatch.call_args.kwargs
        assert kw["check_mode"] is True
        assert kw["forks"] == 3
        assert kw["extra_vars"] == {"region": "in"}
        assert kw["job"].priority == 2
        assert kw["job"].locked_by is None

    db = SessionLocal()
    try:
        db.query(Job).filter(Job.id.in_([orig_id, retry_id])).delete(synchronize_session=False)
        db.query(InventoryHost).filter(InventoryHost.id.in_(h_ids)).delete(synchronize_session=False)
        db.commit()
    finally:
        db.close()


def test_inactive_hosts_excluded_from_inventory_dashboard_and_compliance(client: TestClient):
    headers = _headers("administrator", "audit_admin")
    grp = client.post(
        "/api/inventory/groups",
        headers=headers,
        json={"name": "audit-active-grp", "operating_system": "Linux"},
    ).json()
    h_act = client.post(
        "/api/inventory/hosts",
        headers=headers,
        json={
            "hostname": "audit-act-h",
            "ip_address": "10.88.2.1",
            "connection_type": "ssh",
            "inventory_group_id": grp["id"],
        },
    ).json()
    h_inact = client.post(
        "/api/inventory/hosts",
        headers=headers,
        json={
            "hostname": "audit-inact-h",
            "ip_address": "10.88.2.2",
            "connection_type": "ssh",
            "inventory_group_id": grp["id"],
        },
    ).json()

    base_sum = client.get("/api/inventory/summary", headers=headers).json()["total_hosts"]
    base_dash = client.get("/api/dashboard/stats", headers=headers).json()["total_hosts"]

    client.put(f"/api/inventory/hosts/{h_inact['id']}", headers=headers, json={"is_active": False})

    after_sum = client.get("/api/inventory/summary", headers=headers).json()["total_hosts"]
    after_dash = client.get("/api/dashboard/stats", headers=headers).json()["total_hosts"]
    assert after_sum == base_sum - 1
    assert after_dash == base_dash - 1

    groups = client.get("/api/inventory/groups", headers=headers).json()
    g_entry = next(g for g in groups if g["id"] == grp["id"])
    assert g_entry["host_count"] == 1

    # Default list excludes inactive; include_inactive=true includes it
    lst_default = client.get("/api/inventory/hosts?search=audit-inact-h", headers=headers).json()
    assert lst_default["total"] == 0
    lst_all = client.get(
        "/api/inventory/hosts?search=audit-inact-h&include_inactive=true", headers=headers
    ).json()
    assert lst_all["total"] == 1
    assert lst_all["items"][0]["is_active"] is False

    # Sync connectivity test rejects inactive host
    assert (
        client.post(f"/api/inventory/hosts/{h_inact['id']}/test-connectivity", headers=headers).status_code
        == 404
    )

    # Software updates check with nonexistent host filter returns [] (not all apps!)
    upd = client.post(
        "/api/software/updates/check", headers=headers, json={"host_ids": [999999]}
    )
    assert upd.status_code == 200
    assert upd.json() == []

    # Cleanup
    client.post(
        "/api/inventory/hosts/bulk-delete",
        headers=headers,
        json={"host_ids": [h_act["id"], h_inact["id"]], "confirm": True},
    )
    client.delete(f"/api/inventory/groups/{grp['id']}?confirm=true", headers=headers)


def test_deployment_worker_running_state_and_per_host_verification():
    db = SessionLocal()
    try:
        h1 = InventoryHost(
            hostname="dep-ok-1", ip_address="10.88.3.1", operating_system="Ubuntu", connection_type="ssh", is_active=True
        )
        h2 = InventoryHost(
            hostname="dep-fail-2", ip_address="10.88.3.2", operating_system="Ubuntu", connection_type="ssh", is_active=True
        )
        h3 = InventoryHost(
            hostname="dep-dark-3", ip_address="10.88.3.3", operating_system="Ubuntu", connection_type="ssh", is_active=True
        )
        pkg = SoftwarePackage(
            name="curl",
            display_name="curl",
            version="8.0",
            operating_system="linux",
            package_type="deb",
            repository_path="1/curl.deb",
            sha256_checksum="a" * 64,
            is_active=True,
        )
        db.add_all([h1, h2, h3, pkg])
        db.flush()
        dep = SoftwareDeployment(
            package_id=pkg.id,
            package_name="curl",
            package_version="8.0",
            target_os="linux",
            install_mode="install",
            target_hosts=json.dumps(["dep-ok-1", "dep-fail-2", "dep-dark-3"]),
            status="queued",
        )
        db.add(dep)
        db.flush()
        for hn in ["dep-ok-1", "dep-fail-2", "dep-dark-3"]:
            db.add(
                SoftwareDeploymentResult(
                    deployment_id=dep.id, hostname=hn, status="queued", verification_status="pending"
                )
            )
        db.commit()
        dep_id, pkg_id, h_ids = dep.id, pkg.id, [h1.id, h2.id, h3.id]
    finally:
        db.close()

    observed_statuses = {}

    def fake_runner_run(**kwargs):
        check_db = SessionLocal()
        try:
            for r in (
                check_db.query(SoftwareDeploymentResult)
                .filter(SoftwareDeploymentResult.deployment_id == dep_id)
                .all()
            ):
                observed_statuses[r.hostname] = r.status
        finally:
            check_db.close()

        mock_r = MagicMock()
        # Simulate rc == 0 while per-host stats show one verified ok, one bad dpkg-query, one unreachable!
        mock_r.rc = 0
        mock_r.stdout = io.StringIO("ok")
        mock_r.stats = {
            "ok": {"dep-ok-1": 2, "dep-fail-2": 2},
            "changed": {"dep-ok-1": 1},
            "failures": {},
            "dark": {"dep-dark-3": 1},
            "skipped": {},
        }
        mock_r.events = [
            {
                "event": "runner_on_ok",
                "event_data": {
                    "host": "dep-ok-1",
                    "task": "Verify package installation via dpkg-query",
                    "res": {"stdout": "install ok installed 8.0"},
                },
            },
            {
                "event": "runner_on_ok",
                "event_data": {
                    "host": "dep-fail-2",
                    "task": "Verify package installation via dpkg-query",
                    "res": {"stdout": "deinstall ok config-files 7.0"},
                },
            },
            {
                "event": "runner_on_unreachable",
                "event_data": {
                    "host": "dep-dark-3",
                    "task": "Gathering Facts",
                    "res": {"msg": "SSH unreachable"},
                },
            },
        ]
        return mock_r

    with patch("app.workers.deployment_worker.ansible_runner.run", side_effect=fake_runner_run):
        run_deployment_job(dep_id)

    # All active hosts transitioned to 'running' during execution
    assert observed_statuses == {
        "dep-ok-1": "running",
        "dep-fail-2": "running",
        "dep-dark-3": "running",
    }

    db = SessionLocal()
    try:
        dep_after = db.query(SoftwareDeployment).filter(SoftwareDeployment.id == dep_id).first()
        res_map = {r.hostname: r for r in dep_after.results}
        assert res_map["dep-ok-1"].status == "success"
        assert res_map["dep-ok-1"].verification_status == "verified"
        assert res_map["dep-fail-2"].status == "failed"
        assert res_map["dep-fail-2"].verification_status == "failed"
        assert res_map["dep-dark-3"].status == "unreachable"
        assert res_map["dep-dark-3"].verification_status == "failed"
        # Overall deployment must NOT be marked success when any host failed/unreachable
        assert dep_after.status == "failed"

        db.query(SoftwareDeployment).filter(SoftwareDeployment.id == dep_id).delete()
        db.query(SoftwarePackage).filter(SoftwarePackage.id == pkg_id).delete()
        db.query(InventoryHost).filter(InventoryHost.id.in_(h_ids)).delete(synchronize_session=False)
        db.commit()
    finally:
        db.close()


def test_guacamole_token_revocation_on_rdp_close(client: TestClient):
    headers = _headers("administrator", "audit_admin")
    db = SessionLocal()
    try:
        h = InventoryHost(
            hostname="guac-rev-win",
            ip_address="10.88.4.1",
            operating_system="Windows 11",
            connection_type="winrm",
            is_active=True,
        )
        db.add(h)
        db.flush()
        prof = RdpConnectionProfile(
            name="GuacRevTest",
            host_id=h.id,
            rdp_port=3389,
            username="Administrator",
        )
        db.add(prof)
        db.flush()
        sess = RdpSession(
            session_uuid="audit-rdp-uuid-1",
            profile_id=prof.id,
            host_id=h.id,
            user_id=db.query(User).filter(User.username == "audit_admin").first().id,
            guacamole_connection_id="nexusops-test",
            status="active",
        )
        db.add(sess)
        db.commit()
        h_id, p_id = h.id, prof.id
    finally:
        db.close()

    guacamole_service._ACTIVE_RDP_TOKENS["audit-rdp-uuid-1"] = "fake-tok-xyz"
    fake_resp = MagicMock(status_code=204)
    fake_client = AsyncMock()
    fake_client.__aenter__.return_value = fake_client
    fake_client.delete.return_value = fake_resp

    with patch("app.services.guacamole_service.httpx.AsyncClient", return_value=fake_client):
        res = client.post("/api/rdp/sessions/audit-rdp-uuid-1/close", headers=headers)
        assert res.status_code == 200
        assert res.json()["status"] == "closed"
        assert res.json()["token_revoked"] is True
        fake_client.delete.assert_called_once()
        assert "fake-tok-xyz" in fake_client.delete.call_args.args[0]

    db = SessionLocal()
    try:
        db.query(RdpSession).filter(RdpSession.session_uuid == "audit-rdp-uuid-1").delete()
        db.query(RdpConnectionProfile).filter(RdpConnectionProfile.id == p_id).delete()
        db.query(InventoryHost).filter(InventoryHost.id == h_id).delete()
        db.commit()
    finally:
        db.close()


def test_parse_runner_host_results_and_duration():
    mock_r = MagicMock()
    mock_r.rc = 0
    mock_r.stats = {
        "ok": {"h1": 1, "h2": 1},
        "changed": {"h2": 1},
        "failures": {"h3": 1},
        "dark": {"h4": 1},
        "skipped": {"h5": 1},
    }
    mock_r.events = [
        {"event": "runner_on_failed", "event_data": {"host": "h3", "task": "Run", "res": {"msg": "boom"}}},
        {"event": "runner_on_unreachable", "event_data": {"host": "h4", "task": "Facts", "res": {"msg": "down"}}},
    ]
    parsed = parse_runner_host_results(mock_r, ["h1", "h2", "h3", "h4", "h5", "h6"])
    assert parsed["h1"]["status"] == "ok"
    assert parsed["h2"]["status"] == "changed"
    assert parsed["h3"]["status"] == "failed"
    assert parsed["h3"]["error_message"] == "boom"
    assert parsed["h4"]["status"] == "unreachable"
    assert parsed["h5"]["status"] == "skipped"
    assert parsed["h6"]["status"] == "skipped"


def test_onboarding_duplicate_check_allows_inactive_ip():
    from fastapi import HTTPException
    from app.services.onboarding_service import check_duplicate_host

    db = SessionLocal()
    h_inact = InventoryHost(
        hostname="audit-onboard-inact",
        ip_address="10.88.5.1",
        connection_type="ssh",
        is_active=False,
    )
    h_act = InventoryHost(
        hostname="audit-onboard-act",
        ip_address="10.88.5.2",
        connection_type="ssh",
        is_active=True,
    )
    db.add_all([h_inact, h_act])
    db.commit()
    ids = [h_inact.id, h_act.id]
    try:
        # Reusing IP of an inactive host with a new hostname is allowed
        check_duplicate_host(db, "audit-onboard-new", "10.88.5.1")

        # Reusing hostname of an inactive host still conflicts (DB unique constraint)
        with pytest.raises(HTTPException) as exc_name:
            check_duplicate_host(db, "audit-onboard-inact", "10.88.5.99")
        assert exc_name.value.status_code == 409

        # Reusing IP of an active host conflicts
        with pytest.raises(HTTPException) as exc_ip:
            check_duplicate_host(db, "audit-onboard-new2", "10.88.5.2")
        assert exc_ip.value.status_code == 409
    finally:
        db.query(InventoryHost).filter(InventoryHost.id.in_(ids)).delete(synchronize_session=False)
        db.commit()
        db.close()


def test_create_dynamic_tunnel_clears_target_fields(client: TestClient):
    headers = _headers("administrator", "audit_admin")
    db = SessionLocal()
    h = InventoryHost(
        hostname="audit-dyn-tun-host",
        ip_address="10.88.6.1",
        operating_system="Ubuntu",
        connection_type="ssh",
        is_active=True,
    )
    db.add(h)
    db.commit()
    db.refresh(h)
    host_id = h.id
    db.close()

    prof_id = None
    try:
        res = client.post(
            "/api/terminal/tunnels/profiles",
            headers=headers,
            json={
                "name": "AuditDynSocks",
                "host_id": host_id,
                "ssh_username": "ansible",
                "ssh_port": 22,
                "tunnel_type": "dynamic",
                "bind_address": "127.0.0.1",
                "listen_port": 19080,
                "target_host": "127.0.0.1",
                "target_port": 8080,
            },
        )
        assert res.status_code == 201
        data = res.json()
        prof_id = data["id"]
        assert data["target_host"] is None
        assert data["target_port"] is None
    finally:
        if prof_id is not None:
            client.delete(f"/api/terminal/tunnels/profiles/{prof_id}", headers=headers)
        db = SessionLocal()
        db.query(InventoryHost).filter(InventoryHost.id == host_id).delete(synchronize_session=False)
        db.commit()
        db.close()
