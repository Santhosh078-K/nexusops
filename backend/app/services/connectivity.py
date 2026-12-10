import ipaddress
import json
import os
import re
import tempfile
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, Optional, Tuple

import ansible_runner

from app.core.config import get_settings
from app.models.models import InventoryHost

HOSTNAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,253}$")
USERNAME_RE = re.compile(r"^[A-Za-z0-9._@-]{1,128}$")
ALLOWED_CONNECTION_TYPES = {"ssh", "winrm"}
APPROVED_HOST_VARS = {
    "ansible_winrm_transport",
    "ansible_winrm_scheme",
    "ansible_winrm_server_cert_validation",
    "ansible_python_interpreter",
    "ansible_shell_type",
}


def validate_host_for_execution(host: InventoryHost) -> None:
    """Strictly validate host fields to prevent Ansible inventory injection."""
    if not host.hostname or not HOSTNAME_RE.match(host.hostname):
        raise ValueError("Invalid hostname format.")

    if not host.ip_address or any(c in host.ip_address for c in ("\n", "\r", " ", "\t", "[", "]")):
        raise ValueError("Invalid IP address or host target.")
    try:
        ipaddress.ip_address(host.ip_address)
    except ValueError:
        if not HOSTNAME_RE.match(host.ip_address):
            raise ValueError("Invalid IP address or DNS hostname.")

    if host.connection_type not in ALLOWED_CONNECTION_TYPES:
        raise ValueError(f"Unsupported connection type: {host.connection_type}")

    if host.ansible_port is not None:
        if not isinstance(host.ansible_port, int) or not (1 <= host.ansible_port <= 65535):
            raise ValueError("Invalid ansible_port: must be an integer between 1 and 65535.")

    if host.ansible_user is not None:
        if not USERNAME_RE.match(host.ansible_user):
            raise ValueError("Invalid ansible_user format.")


def _classify_error(connection_type: str, raw_msg: str) -> Tuple[str, str]:
    lower = raw_msg.lower()
    if any(
        k in lower
        for k in [
            "host key verification failed",
            "remote host identification has changed",
            "is not in the known_hosts",
            "are you sure you want to continue connecting",
        ]
    ):
        return (
            "host_key_error",
            "SSH host key verification failed: unknown or changed host key. Add/verify the host key in known_hosts.",
        )
    if any(k in lower for k in ["permission denied", "authentication failed", "401", "unauthorized", "credentials"]):
        return "auth_error", f"Authentication failed ({connection_type.upper()}): check Ansible user/key/credentials."
    if any(k in lower for k in ["timed out", "timeout", "operation timed out"]):
        return "timeout", f"Connection timed out ({connection_type.upper()}): host did not respond in time."
    if connection_type == "winrm" and any(k in lower for k in ["winrm", "ssl", "http", "5985", "5986"]):
        return "winrm_error", f"WinRM connection error: {raw_msg.strip()[:300]}"
    if any(k in lower for k in ["unreachable", "connection refused", "no route to host", "could not resolve"]):
        return "unreachable", f"Host unreachable ({connection_type.upper()}): {raw_msg.strip()[:300]}"
    return "unknown", raw_msg.strip()[:300] or "Connectivity check failed."


def _build_structured_inventory(host: InventoryHost) -> Dict[str, Any]:
    """Build a structured JSON inventory dict (never raw string interpolation)."""
    validate_host_for_execution(host)

    host_vars: Dict[str, Any] = {
        "ansible_host": host.ip_address,
        "ansible_connection": host.connection_type,
    }
    if host.ansible_user:
        host_vars["ansible_user"] = host.ansible_user
    if host.ansible_port is not None:
        host_vars["ansible_port"] = host.ansible_port

    if host.host_vars:
        try:
            extra = json.loads(host.host_vars)
        except json.JSONDecodeError as exc:
            raise ValueError("Malformed host_vars JSON.") from exc
        if not isinstance(extra, dict):
            raise ValueError("host_vars must be a JSON object.")
        for k, v in extra.items():
            if k in APPROVED_HOST_VARS:
                if not isinstance(v, (str, int, bool)) or (
                    isinstance(v, str) and any(c in v for c in ("\n", "\r", "\x00"))
                ):
                    raise ValueError(f"Invalid value for host variable '{k}'.")
                host_vars[k] = v

    return {
        "target": {
            "hosts": {
                host.hostname: host_vars
            }
        }
    }


def _extract_facts(facts_raw: Dict[str, Any], connection_type: str) -> Tuple[Optional[str], Optional[str], Dict[str, Any]]:
    if not facts_raw:
        return None, None, {}
    os_name = facts_raw.get("ansible_os_family") or facts_raw.get("ansible_system")
    dist = facts_raw.get("ansible_distribution")
    dist_ver = facts_raw.get("ansible_distribution_version")
    os_version = " ".join(p for p in [dist, dist_ver] if p) or facts_raw.get("ansible_os_name")

    curated: Dict[str, Any] = {}
    keys = [
        "ansible_fqdn",
        "ansible_hostname",
        "ansible_system",
        "ansible_os_family",
        "ansible_distribution",
        "ansible_distribution_version",
        "ansible_kernel",
        "ansible_architecture",
        "ansible_memtotal_mb",
        "ansible_processor_vcpus",
        "ansible_default_ipv4",
        "ansible_interfaces",
        "ansible_os_name",
    ]
    for k in keys:
        if k in facts_raw and facts_raw[k] is not None:
            curated[k] = facts_raw[k]

    if not os_name and connection_type == "winrm":
        os_name = "Windows"
    return os_name, os_version, curated


def test_host_connectivity(host: InventoryHost) -> Dict[str, Any]:
    """Run Ansible ping (or win_ping) and gather facts on success with SSH host key checking."""
    settings = get_settings()
    module = "win_ping" if host.connection_type == "winrm" else "ping"
    inventory_data = _build_structured_inventory(host)

    known_hosts = Path(settings.ANSIBLE_KNOWN_HOSTS_FILE).expanduser().resolve()
    known_hosts.parent.mkdir(parents=True, exist_ok=True)
    if not known_hosts.exists():
        known_hosts.touch(mode=0o600)

    host_key_checking = "True" if settings.ANSIBLE_HOST_KEY_CHECKING else "False"
    ssh_args = f"-o UserKnownHostsFile={known_hosts}"
    if settings.ANSIBLE_HOST_KEY_CHECKING:
        ssh_args += " -o StrictHostKeyChecking=yes"

    envvars = {
        "ANSIBLE_HOST_KEY_CHECKING": host_key_checking,
        "ANSIBLE_SSH_ARGS": ssh_args,
        "ANSIBLE_TIMEOUT": "10",
    }

    start = time.monotonic()
    with tempfile.TemporaryDirectory(prefix="nexusops_conn_") as tmpdir:
        os.chmod(tmpdir, 0o700)
        inv_path = Path(tmpdir) / "hosts.json"
        inv_path.write_text(json.dumps(inventory_data), encoding="utf-8")
        os.chmod(inv_path, 0o600)

        runner = ansible_runner.run(
            private_data_dir=tmpdir,
            inventory=str(inv_path),
            host_pattern=host.hostname,
            module=module,
            quiet=True,
            timeout=15,
            envvars=envvars,
        )

        latency_ms = int((time.monotonic() - start) * 1000)
        now = datetime.now(timezone.utc)

        if runner.rc == 0:
            facts_runner = ansible_runner.run(
                private_data_dir=tmpdir,
                inventory=str(inv_path),
                host_pattern=host.hostname,
                module="setup",
                quiet=True,
                timeout=20,
                envvars=envvars,
            )
            facts_raw: Dict[str, Any] = {}
            for ev in facts_runner.events:
                if ev.get("event") == "runner_on_ok":
                    res = ev.get("event_data", {}).get("res", {})
                    if isinstance(res.get("ansible_facts"), dict):
                        facts_raw = res["ansible_facts"]
                        break

            os_name, os_ver, curated_facts = _extract_facts(facts_raw, host.connection_type)
            return {
                "status": "online",
                "error_type": None,
                "message": f"{module} succeeded in {latency_ms} ms.",
                "latency_ms": latency_ms,
                "checked_at": now,
                "os_name": os_name,
                "os_version": os_ver,
                "facts": curated_facts if curated_facts else None,
            }

        err_msgs = []
        for ev in runner.events:
            if ev.get("event") in {"runner_on_unreachable", "runner_on_failed"}:
                res = ev.get("event_data", {}).get("res", {})
                msg = res.get("msg") or res.get("stderr") or res.get("module_stderr") or ""
                if msg:
                    err_msgs.append(str(msg))
        raw_err = " | ".join(err_msgs) or f"Ansible exited with code {runner.rc}"
        err_type, friendly_msg = _classify_error(host.connection_type, raw_err)

        return {
            "status": "offline",
            "error_type": err_type,
            "message": friendly_msg,
            "latency_ms": latency_ms,
            "checked_at": now,
            "os_name": None,
            "os_version": None,
            "facts": None,
        }
