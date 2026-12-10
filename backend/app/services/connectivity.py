import json
import tempfile
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, Optional, Tuple

import ansible_runner

from app.core.config import get_settings
from app.models.models import InventoryHost


def _classify_error(connection_type: str, raw_msg: str) -> Tuple[str, str]:
    lower = raw_msg.lower()
    if any(k in lower for k in ["permission denied", "authentication failed", "401", "unauthorized", "credentials"]):
        return "auth_error", f"Authentication failed ({connection_type.upper()}): check Ansible user/key/credentials."
    if any(k in lower for k in ["timed out", "timeout", "operation timed out"]):
        return "timeout", f"Connection timed out ({connection_type.upper()}): host did not respond in time."
    if connection_type == "winrm" and any(k in lower for k in ["winrm", "ssl", "http", "5985", "5986"]):
        return "winrm_error", f"WinRM connection error: {raw_msg.strip()[:300]}"
    if any(k in lower for k in ["unreachable", "connection refused", "no route to host", "could not resolve"]):
        return "unreachable", f"Host unreachable ({connection_type.upper()}): {raw_msg.strip()[:300]}"
    return "unknown", raw_msg.strip()[:300] or "Connectivity check failed."


def _build_runner_inventory(host: InventoryHost) -> str:
    vars_list = [f"ansible_host={host.ip_address}"]
    if host.ansible_user:
        vars_list.append(f"ansible_user={host.ansible_user}")
    if host.ansible_port:
        vars_list.append(f"ansible_port={host.ansible_port}")
    if host.connection_type == "winrm":
        vars_list.append("ansible_connection=winrm")
    else:
        vars_list.append("ansible_connection=ssh")

    if host.host_vars:
        try:
            extra = json.loads(host.host_vars)
            for k, v in extra.items():
                if k not in {"ansible_host", "ansible_user", "ansible_port", "ansible_connection"}:
                    vars_list.append(f"{k}={v}")
        except json.JSONDecodeError:
            pass

    return f"[target]\n{host.hostname} {' '.join(vars_list)}\n"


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
    """Run Ansible ping (or win_ping) and gather facts on success."""
    settings = get_settings()
    module = "win_ping" if host.connection_type == "winrm" else "ping"
    inventory_str = _build_runner_inventory(host)

    start = time.monotonic()
    with tempfile.TemporaryDirectory(prefix="nexusops_conn_") as tmpdir:
        inv_path = Path(tmpdir) / "hosts"
        inv_path.write_text(inventory_str, encoding="utf-8")

        runner = ansible_runner.run(
            private_data_dir=tmpdir,
            inventory=str(inv_path),
            host_pattern=host.hostname,
            module=module,
            quiet=True,
            timeout=15,
            envvars={
                "ANSIBLE_HOST_KEY_CHECKING": "False",
                "ANSIBLE_TIMEOUT": "10",
            },
        )

        latency_ms = int((time.monotonic() - start) * 1000)
        now = datetime.now(timezone.utc)

        if runner.rc == 0:
            # Gather actual facts when online
            facts_runner = ansible_runner.run(
                private_data_dir=tmpdir,
                inventory=str(inv_path),
                host_pattern=host.hostname,
                module="setup",
                quiet=True,
                timeout=20,
                envvars={"ANSIBLE_HOST_KEY_CHECKING": "False", "ANSIBLE_TIMEOUT": "10"},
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

        # Extract error message from runner events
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
