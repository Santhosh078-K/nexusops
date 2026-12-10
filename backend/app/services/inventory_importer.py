import re
import shlex
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from app.core.config import get_settings

SENSITIVE_VAR_KEYS = {
    "ansible_password",
    "ansible_ssh_pass",
    "ansible_become_pass",
    "ansible_become_password",
    "ansible_winrm_password",
    "ansible_ssh_private_key_file",
    "ansible_private_key_file",
    "ansible_winrm_cert_pem",
    "ansible_winrm_cert_key_pem",
}


def sanitize_vars(raw_vars: Dict[str, Any]) -> Dict[str, Any]:
    """Strip sensitive credential keys before persisting or returning host/group vars."""
    return {
        k: v
        for k, v in raw_vars.items()
        if k.lower() not in SENSITIVE_VAR_KEYS and "password" not in k.lower() and "secret" not in k.lower()
    }


def _infer_os_and_conn(group_name: str, vars_dict: Dict[str, Any]) -> Tuple[str, str]:
    conn = str(vars_dict.get("ansible_connection", "")).lower()
    port = str(vars_dict.get("ansible_port", ""))
    grp = group_name.lower()

    if conn == "winrm" or port in {"5985", "5986"} or "win" in grp:
        return "Windows", "winrm"
    return "Linux", "ssh"


@dataclass
class ParsedHost:
    hostname: str
    ip_address: str
    group_name: str
    operating_system: str
    connection_type: str
    ansible_port: Optional[int] = None
    ansible_user: Optional[str] = None
    host_vars: Dict[str, Any] = field(default_factory=dict)


@dataclass
class ParsedGroup:
    name: str
    operating_system: str
    group_vars: Dict[str, Any] = field(default_factory=dict)
    hosts: List[str] = field(default_factory=list)


@dataclass
class ParsedInventory:
    source: str
    groups: Dict[str, ParsedGroup] = field(default_factory=dict)
    hosts: Dict[str, ParsedHost] = field(default_factory=dict)
    warnings: List[str] = field(default_factory=list)


def load_ini_content(file_path: Optional[str], ini_content: Optional[str]) -> Tuple[str, str]:
    settings = get_settings()
    max_bytes = settings.MAX_INVENTORY_FILE_BYTES

    # Prefer pasted/uploaded inventory content over server-side paths
    if ini_content and ini_content.strip():
        if len(ini_content.encode("utf-8")) > max_bytes:
            raise ValueError(f"Inventory content exceeds maximum allowed size ({max_bytes} bytes).")
        return "pasted_ini", ini_content

    if file_path and file_path.strip():
        raw_path = file_path.strip()
        if ".." in Path(raw_path).parts:
            raise PermissionError("Access denied: invalid inventory path.")

        candidate = Path(raw_path).expanduser()
        try:
            resolved = candidate.resolve(strict=True)
        except OSError:
            raise FileNotFoundError("Inventory file not found or inaccessible.")

        if not resolved.is_file():
            raise ValueError("Inventory path must point to a regular file.")

        allowed_dirs = settings.allowed_inventory_dirs_list
        if not any(resolved.is_relative_to(d) for d in allowed_dirs):
            raise PermissionError("Access denied: inventory path is outside approved directories.")

        if resolved.stat().st_size > max_bytes:
            raise ValueError(f"Inventory file exceeds maximum allowed size ({max_bytes} bytes).")

        return resolved.name, resolved.read_text(encoding="utf-8")

    raise ValueError("Either file_path or ini_content must be provided.")


def parse_ansible_ini(source: str, content: str) -> ParsedInventory:
    result = ParsedInventory(source=source)
    current_section: Optional[str] = None
    section_mode = "hosts"  # "hosts", "vars", "children"
    group_vars_map: Dict[str, Dict[str, Any]] = {}

    for raw_line in content.splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or line.startswith(";"):
            continue

        section_match = re.match(r"^\[([^\]]+)\]$", line)
        if section_match:
            header = section_match.group(1).strip()
            if ":" in header:
                grp, suffix = header.split(":", 1)
                current_section = grp.strip()
                section_mode = suffix.strip().lower()
            else:
                current_section = header
                section_mode = "hosts"

            if current_section not in result.groups:
                os_name, _ = _infer_os_and_conn(current_section, {})
                result.groups[current_section] = ParsedGroup(name=current_section, operating_system=os_name)
                group_vars_map.setdefault(current_section, {})
            continue

        grp_name = current_section or "ungrouped"
        if grp_name not in result.groups:
            os_name, _ = _infer_os_and_conn(grp_name, {})
            result.groups[grp_name] = ParsedGroup(name=grp_name, operating_system=os_name)
            group_vars_map.setdefault(grp_name, {})

        if section_mode == "vars":
            if "=" in line:
                k, v = line.split("=", 1)
                group_vars_map[grp_name][k.strip()] = v.strip()
            continue

        if section_mode == "children":
            continue

        # Parse host line
        try:
            tokens = shlex.split(line)
        except ValueError:
            tokens = line.split()
        if not tokens:
            continue

        hostname = tokens[0]
        inline_vars: Dict[str, Any] = {}
        for tok in tokens[1:]:
            if "=" in tok:
                k, v = tok.split("=", 1)
                inline_vars[k.strip()] = v.strip()

        merged_vars = {**group_vars_map.get(grp_name, {}), **inline_vars}
        ip_address = str(merged_vars.get("ansible_host") or hostname)
        os_name, conn_type = _infer_os_and_conn(grp_name, merged_vars)

        port_val: Optional[int] = None
        if "ansible_port" in merged_vars:
            try:
                port_val = int(merged_vars["ansible_port"])
            except ValueError:
                result.warnings.append(f"Invalid ansible_port for host '{hostname}': {merged_vars['ansible_port']}")

        ansible_user = merged_vars.get("ansible_user")
        sanitized = sanitize_vars(merged_vars)

        if hostname in result.hosts:
            result.warnings.append(f"Host '{hostname}' appears in multiple groups; using '{grp_name}'.")

        result.hosts[hostname] = ParsedHost(
            hostname=hostname,
            ip_address=ip_address,
            group_name=grp_name,
            operating_system=os_name,
            connection_type=conn_type,
            ansible_port=port_val,
            ansible_user=str(ansible_user) if ansible_user else None,
            host_vars=sanitized,
        )
        if hostname not in result.groups[grp_name].hosts:
            result.groups[grp_name].hosts.append(hostname)

    # Apply group_vars after full pass (in case :vars appeared after hosts)
    for grp_name, g_vars in group_vars_map.items():
        if grp_name in result.groups:
            os_name, conn_type = _infer_os_and_conn(grp_name, g_vars)
            result.groups[grp_name].operating_system = os_name
            result.groups[grp_name].group_vars = sanitize_vars(g_vars)
            for h_name in result.groups[grp_name].hosts:
                host = result.hosts[h_name]
                if host.connection_type == "ssh" and conn_type == "winrm":
                    host.connection_type = "winrm"
                    host.operating_system = "Windows"
                if not host.ansible_user and g_vars.get("ansible_user"):
                    host.ansible_user = str(g_vars["ansible_user"])
                if host.ansible_port is None and g_vars.get("ansible_port"):
                    try:
                        host.ansible_port = int(g_vars["ansible_port"])
                    except ValueError:
                        pass

    return result
