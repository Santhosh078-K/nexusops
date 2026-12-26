import json
import threading
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Dict, List, Optional

import ansible_runner

from app.core.config import get_settings
from app.core.database import SessionLocal
from app.core.worker_id import (
    LeaseHeartbeat,
    build_job_lock_owner,
    is_owned_by_worker,
)
from app.models.models import (
    InventoryHost,
    SoftwareDeployment,
    SoftwareDeploymentResult,
    SoftwarePackage,
)
from app.services.playbook_service import parse_runner_host_results
from app.services.software_service import redact_secrets

settings = get_settings()

# Track cancellation flags per deployment ID
_CANCEL_FLAGS: Dict[int, threading.Event] = {}
_CANCEL_LOCK = threading.Lock()
_PLAYBOOK_DIR = Path(__file__).resolve().parents[3] / "ansible" / "playbooks" / "software"

_LINUX_VERIFY_TASK = "Verify package installation via dpkg-query"
_WINDOWS_VERIFY_TASK = "Verify installation completed"


def _as_utc(dt: Optional[datetime]) -> Optional[datetime]:
    if dt is None:
        return None
    return dt if dt.tzinfo is not None else dt.replace(tzinfo=timezone.utc)


def recover_stale_deployments(
    db,
    max_age_minutes: Optional[int] = None,
    recover_all_inflight: bool = False,
    worker_owner: Optional[str] = None,
) -> int:
    """Recover abandoned software deployments using worker ownership and lease expiration.

    Never marks another worker's actively leased deployment as failed while its lease is fresh.
    """
    now = datetime.now(timezone.utc)
    if max_age_minutes is None:
        max_age_minutes = settings.JOB_STALE_TIMEOUT_MINUTES
    cutoff = now - timedelta(minutes=max_age_minutes)
    candidates = (
        db.query(SoftwareDeployment)
        .filter(SoftwareDeployment.status.in_(["queued", "running"]))
        .all()
    )
    recovered = 0
    for dep in candidates:
        lease_ts = _as_utc(dep.locked_at) or _as_utc(dep.started_at) or _as_utc(dep.created_at)
        owned_by_us = is_owned_by_worker(dep.locked_by, worker_owner)
        unowned = dep.locked_by is None
        lease_expired = lease_ts is not None and lease_ts < cutoff

        should_recover = False
        reason = "Recovered orphaned deployment after worker lease expiration."
        if recover_all_inflight:
            if owned_by_us:
                should_recover = True
                reason = f"Recovered orphaned deployment owned by restarted worker ({worker_owner})."
            elif lease_expired:
                should_recover = True
                reason = "Recovered expired deployment after worker restart."
            elif unowned and dep.status == "queued" and (_as_utc(dep.created_at) or now) < cutoff:
                should_recover = True
                reason = "Recovered orphaned queued deployment after worker restart."
        else:
            if dep.status == "running" and lease_expired:
                should_recover = True
                reason = "Recovered stale deployment after worker lease timeout."

        if should_recover:
            dep.status = "failed"
            dep.completed_at = now
            dep.locked_by = None
            dep.locked_at = None
            for r in dep.results:
                if r.status in ("queued", "running"):
                    r.status = "failed"
                    r.verification_status = "failed"
                    r.error_message = reason
            recovered += 1
    if recovered:
        db.commit()
    return recovered


def request_deployment_cancel(deployment_id: int) -> None:
    with _CANCEL_LOCK:
        flag = _CANCEL_FLAGS.get(deployment_id)
        if flag:
            flag.set()


def _build_ephemeral_inventory(hosts: List[InventoryHost]) -> dict:
    host_vars = {}
    for h in hosts:
        if h.connection_type == "winrm":
            host_vars[h.hostname] = {
                "ansible_host": h.ip_address,
                "ansible_connection": "winrm",
                "ansible_winrm_transport": "ntlm",
                "ansible_winrm_server_cert_validation": "ignore",
            }
        else:
            host_vars[h.hostname] = {
                "ansible_host": h.ip_address,
                "ansible_connection": "ssh",
            }
    return {"all": {"hosts": host_vars}}


def _evaluate_host_deployment_outcome(
    target_os: str,
    host_info: dict,
    runner_rc: Optional[int],
) -> tuple[str, str, Optional[str]]:
    """Return (status, verification_status, error_message) from real per-host runner stats/events."""
    raw_status = host_info["status"]
    err_msg = host_info.get("error_message")

    if raw_status == "unreachable":
        return "unreachable", "failed", err_msg or "Host was unreachable"
    if raw_status == "failed":
        return "failed", "failed", err_msg or f"Ansible task failed (rc={runner_rc})"
    if raw_status == "skipped":
        return "skipped", "unverified", err_msg or "Host was skipped; installation did not run"

    # Host reported ok/changed — check genuine verification task result when events are available.
    task_ok: dict = host_info.get("task_ok") or {}
    task_failed: dict = host_info.get("task_failed") or {}
    task_skipped: set = host_info.get("task_skipped") or set()
    has_real_stats = bool(host_info.get("has_real_stats"))

    if target_os == "linux":
        if _LINUX_VERIFY_TASK in task_failed:
            return "failed", "failed", err_msg or "Package verification (dpkg-query) failed"
        if _LINUX_VERIFY_TASK in task_ok:
            stdout = str(task_ok[_LINUX_VERIFY_TASK].get("stdout") or "")
            if "install ok installed" in stdout:
                return "success", "verified", None
            return (
                "failed",
                "failed",
                f"Package not confirmed installed (dpkg-query: {stdout.strip()[:160]})",
            )
        if _LINUX_VERIFY_TASK in task_skipped:
            return "failed", "unverified", "Package verification task was skipped"
        if has_real_stats:
            return "success", "unverified", "Installation completed, but dpkg-query verification event was missing"
    else:
        if _WINDOWS_VERIFY_TASK in task_failed:
            return "failed", "failed", err_msg or "Windows installation verification failed"
        if _WINDOWS_VERIFY_TASK in task_ok:
            return "success", "verified", None
        if _WINDOWS_VERIFY_TASK in task_skipped:
            return "failed", "unverified", "Windows installation verification task was skipped"
        if has_real_stats:
            return "success", "unverified", "Installation completed, but verification task event was missing"

    if runner_rc == 0:
        return "success", "unverified", "No per-host verification events reported by runner"
    return "failed", "failed", err_msg or f"Ansible runner exited with code {runner_rc}"


def run_deployment_job(deployment_id: int, target_hostnames: Optional[List[str]] = None) -> None:
    cancel_event = threading.Event()
    registered_cancel = False
    worker_id = build_job_lock_owner("deployment")

    db = SessionLocal()
    try:
        now = datetime.now(timezone.utc)
        claimed = (
            db.query(SoftwareDeployment)
            .filter(
                SoftwareDeployment.id == deployment_id,
                SoftwareDeployment.status == "queued",
                SoftwareDeployment.locked_by.is_(None),
            )
            .update(
                {
                    "status": "running",
                    "started_at": now,
                    "locked_by": worker_id,
                    "locked_at": now,
                },
                synchronize_session=False,
            )
        )
        db.commit()
        if claimed == 0:
            return

        with _CANCEL_LOCK:
            _CANCEL_FLAGS[deployment_id] = cancel_event
            registered_cancel = True

        deployment = db.query(SoftwareDeployment).filter(SoftwareDeployment.id == deployment_id).first()
        if not deployment or deployment.status == "cancelled" or deployment.locked_by != worker_id:
            return

        package = db.query(SoftwarePackage).filter(SoftwarePackage.id == deployment.package_id).first()
        if not package:
            deployment.status = "failed"
            deployment.completed_at = datetime.now(timezone.utc)
            for r in deployment.results:
                if r.status in ("queued", "running"):
                    r.status = "failed"
                    r.verification_status = "failed"
                    r.error_message = "Software package no longer exists"
            db.commit()
            return

        hostnames = target_hostnames or json.loads(deployment.target_hosts)
        hosts = (
            db.query(InventoryHost)
            .filter(InventoryHost.hostname.in_(hostnames), InventoryHost.is_active.is_(True))
            .all()
        )
        active_names = {h.hostname for h in hosts}
        if not hosts:
            deployment.status = "failed"
            deployment.completed_at = datetime.now(timezone.utc)
            for r in deployment.results:
                if r.hostname in hostnames:
                    r.status = "failed"
                    r.verification_status = "failed"
                    r.error_message = "No active inventory hosts found for target"
            db.commit()
            return

        # Transition deployment and active target host rows to 'running' before execution.
        now = datetime.now(timezone.utc)
        deployment.status = "running"
        deployment.started_at = now
        for r in deployment.results:
            if r.hostname in active_names:
                r.status = "running"
                r.verification_status = "pending"
                r.error_message = None
            elif r.hostname in hostnames:
                r.status = "failed"
                r.verification_status = "failed"
                r.error_message = "Host is inactive or removed from inventory"
        db.commit()

        playbook_file = (
            _PLAYBOOK_DIR / "windows_deploy.yml"
            if deployment.target_os == "windows"
            else _PLAYBOOK_DIR / "linux_deploy.yml"
        )

        pkg_filename = (
            Path(package.repository_path).name
            if package.repository_path
            else f"{package.name}.{package.package_type}"
        )
        repo_base = settings.SOFTWARE_REPO_URL.rstrip("/")
        package_url = f"{repo_base}/{package.id}/{pkg_filename}" if package.repository_path else ""

        extravars = {
            "target_hosts": ",".join(sorted(active_names)),
            "package_name": package.name,
            "package_version": package.version,
            "package_type": package.package_type,
            "package_filename": pkg_filename,
            "package_url": package_url,
            "expected_sha256": package.sha256_checksum or "",
            "silent_args": package.silent_args or "",
            "install_mode": deployment.install_mode,
        }

        artifacts_dir = Path(settings.ANSIBLE_ARTIFACTS_DIR) / f"deployment_{deployment_id}"
        artifacts_dir.mkdir(parents=True, exist_ok=True)

        with LeaseHeartbeat(SoftwareDeployment, deployment_id, worker_id, interval_seconds=30.0):
            runner = ansible_runner.run(
                private_data_dir=str(artifacts_dir),
                playbook=str(playbook_file),
                inventory=_build_ephemeral_inventory(hosts),
                extravars=extravars,
                quiet=True,
                cancel_callback=lambda: cancel_event.is_set(),
            )

        db.expire_all()
        deployment = db.query(SoftwareDeployment).filter(SoftwareDeployment.id == deployment_id).first()
        if not deployment or deployment.locked_by != worker_id:
            return

        if cancel_event.is_set() or deployment.status == "cancelled":
            deployment.status = "cancelled"
            for r in deployment.results:
                if r.hostname in hostnames and r.status in ("queued", "running"):
                    r.status = "cancelled"
                    r.verification_status = "failed"
            deployment.completed_at = datetime.now(timezone.utc)
            deployment.locked_by = None
            deployment.locked_at = None
            db.commit()
            return

        stdout_text = redact_secrets(runner.stdout.read() if runner.stdout else "")
        per_host = parse_runner_host_results(runner, sorted(active_names))

        for r in deployment.results:
            if r.hostname not in active_names:
                continue
            status, ver_status, err_msg = _evaluate_host_deployment_outcome(
                deployment.target_os, per_host[r.hostname], runner.rc
            )
            r.status = status
            r.verification_status = ver_status
            r.output = stdout_text
            r.error_message = err_msg

        all_results = (
            db.query(SoftwareDeploymentResult)
            .filter(SoftwareDeploymentResult.deployment_id == deployment_id)
            .all()
        )
        if all_results and all(
            res.status == "success" and res.verification_status == "verified"
            for res in all_results
        ):
            deployment.status = "success"
        else:
            deployment.status = "failed"

        deployment.completed_at = datetime.now(timezone.utc)
        db.commit()
    except Exception as exc:
        db.rollback()
        deployment = (
            db.query(SoftwareDeployment)
            .filter(
                SoftwareDeployment.id == deployment_id,
                SoftwareDeployment.locked_by == worker_id,
                SoftwareDeployment.status != "cancelled",
            )
            .first()
        )
        if deployment:
            deployment.status = "failed"
            deployment.completed_at = datetime.now(timezone.utc)
            deployment.locked_by = None
            deployment.locked_at = None
            for r in deployment.results:
                if r.status in ("queued", "running"):
                    r.status = "failed"
                    r.verification_status = "failed"
                    r.error_message = redact_secrets(str(exc))
            db.commit()
    finally:
        try:
            db.query(SoftwareDeployment).filter(
                SoftwareDeployment.id == deployment_id,
                SoftwareDeployment.locked_by == worker_id,
            ).update({"locked_by": None, "locked_at": None}, synchronize_session=False)
            db.commit()
        except Exception:
            db.rollback()
        if registered_cancel:
            with _CANCEL_LOCK:
                if _CANCEL_FLAGS.get(deployment_id) is cancel_event:
                    _CANCEL_FLAGS.pop(deployment_id, None)
        db.close()


def launch_deployment_thread(deployment_id: int, target_hostnames: Optional[List[str]] = None) -> None:
    t = threading.Thread(
        target=run_deployment_job,
        args=(deployment_id, target_hostnames),
        daemon=True,
    )
    t.start()
