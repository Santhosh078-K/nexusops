import json
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, List, Optional

import ansible_runner

from app.core.config import get_settings
from app.core.database import SessionLocal
from app.models.models import (
    InventoryHost,
    SoftwareDeployment,
    SoftwareDeploymentResult,
    SoftwarePackage,
)
from app.services.software_service import SOFTWARE_STORAGE_ROOT, redact_secrets

settings = get_settings()

# Track cancellation flags per deployment ID
_CANCEL_FLAGS: Dict[int, threading.Event] = {}
_PLAYBOOK_DIR = Path(__file__).resolve().parents[3] / "ansible" / "playbooks" / "software"


def request_deployment_cancel(deployment_id: int) -> None:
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


def run_deployment_job(deployment_id: int, target_hostnames: Optional[List[str]] = None) -> None:
    cancel_event = threading.Event()
    _CANCEL_FLAGS[deployment_id] = cancel_event

    db = SessionLocal()
    try:
        deployment = db.query(SoftwareDeployment).filter(SoftwareDeployment.id == deployment_id).first()
        if not deployment:
            return
        if deployment.status == "cancelled":
            return

        package = db.query(SoftwarePackage).filter(SoftwarePackage.id == deployment.package_id).first()
        if not package:
            deployment.status = "failed"
            deployment.completed_at = datetime.now(timezone.utc)
            db.commit()
            return

        deployment.status = "running"
        deployment.started_at = datetime.now(timezone.utc)
        db.commit()

        hostnames = target_hostnames or json.loads(deployment.target_hosts)
        hosts = db.query(InventoryHost).filter(InventoryHost.hostname.in_(hostnames)).all()

        playbook_file = (
            _PLAYBOOK_DIR / "windows_deploy.yml"
            if deployment.target_os == "windows"
            else _PLAYBOOK_DIR / "linux_deploy.yml"
        )

        pkg_filename = Path(package.repository_path).name if package.repository_path else f"{package.name}.{package.package_type}"
        repo_base = settings.SOFTWARE_REPO_URL.rstrip("/")
        package_url = f"{repo_base}/{package.id}/{pkg_filename}" if package.repository_path else ""

        extravars = {
            "target_hosts": ",".join(hostnames),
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

        runner = ansible_runner.run(
            private_data_dir=str(artifacts_dir),
            playbook=str(playbook_file),
            inventory=_build_ephemeral_inventory(hosts),
            extravars=extravars,
            quiet=True,
            cancel_callback=lambda: cancel_event.is_set(),
        )

        if cancel_event.is_set():
            deployment.status = "cancelled"
            for r in deployment.results:
                if r.hostname in hostnames and r.status in ("queued", "running"):
                    r.status = "cancelled"
                    r.verification_status = "failed"
            deployment.completed_at = datetime.now(timezone.utc)
            db.commit()
            return

        stdout_text = redact_secrets(runner.stdout.read() if runner.stdout else "")
        overall_ok = runner.rc == 0

        for r in deployment.results:
            if r.hostname not in hostnames:
                continue
            if overall_ok:
                r.status = "success"
                r.verification_status = "verified"
                r.output = stdout_text
                r.error_message = None
            else:
                r.status = "failed"
                r.verification_status = "failed"
                r.output = stdout_text
                r.error_message = f"Ansible runner exited with code {runner.rc}"

        all_results = db.query(SoftwareDeploymentResult).filter(
            SoftwareDeploymentResult.deployment_id == deployment_id
        ).all()
        if all(res.status == "success" and res.verification_status == "verified" for res in all_results):
            deployment.status = "success"
        else:
            deployment.status = "failed"

        deployment.completed_at = datetime.now(timezone.utc)
        db.commit()
    except Exception as exc:
        deployment = db.query(SoftwareDeployment).filter(SoftwareDeployment.id == deployment_id).first()
        if deployment:
            deployment.status = "failed"
            deployment.completed_at = datetime.now(timezone.utc)
            for r in deployment.results:
                if r.status in ("queued", "running"):
                    r.status = "failed"
                    r.verification_status = "failed"
                    r.error_message = redact_secrets(str(exc))
            db.commit()
    finally:
        _CANCEL_FLAGS.pop(deployment_id, None)
        db.close()


def launch_deployment_thread(deployment_id: int, target_hostnames: Optional[List[str]] = None) -> None:
    t = threading.Thread(
        target=run_deployment_job,
        args=(deployment_id, target_hostnames),
        daemon=True,
    )
    t.start()
