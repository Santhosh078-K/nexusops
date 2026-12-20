import ipaddress
import os
import re
import socket
import subprocess
from pathlib import Path
from typing import Tuple

from fastapi import HTTPException, status
from sqlalchemy.orm import Session

from app.models.models import InventoryGroup, InventoryHost

HOSTNAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,253}$")
SSH_KEY_DIR = Path(__file__).resolve().parents[2] / "data" / "ssh_keys"
SSH_KEY_DIR.mkdir(parents=True, exist_ok=True)


def validate_host_input(hostname: str, ip_address: str) -> None:
    if not HOSTNAME_RE.match(hostname.strip()):
        raise HTTPException(status_code=400, detail="Invalid hostname format")
    try:
        ipaddress.ip_address(ip_address.strip())
    except ValueError:
        raise HTTPException(status_code=400, detail="Invalid IP address format")


def check_duplicate_host(db: Session, hostname: str, ip_address: str) -> None:
    dup_name = (
        db.query(InventoryHost)
        .filter(InventoryHost.hostname == hostname)
        .first()
    )
    if dup_name:
        state = " (inactive)" if not dup_name.is_active else ""
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Host '{dup_name.hostname}' ({dup_name.ip_address}){state} already exists in inventory",
        )
    dup_ip = (
        db.query(InventoryHost)
        .filter(InventoryHost.ip_address == ip_address, InventoryHost.is_active.is_(True))
        .first()
    )
    if dup_ip:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Active host '{dup_ip.hostname}' ({dup_ip.ip_address}) already exists in inventory",
        )


def test_tcp_connectivity(ip_address: str, port: int, timeout: float = 5.0) -> Tuple[bool, str]:
    try:
        with socket.create_connection((ip_address, port), timeout=timeout):
            return True, f"TCP connection to {ip_address}:{port} succeeded"
    except Exception as exc:
        return False, f"TCP connection to {ip_address}:{port} failed: {exc}"


def ensure_ed25519_keypair(key_name: str = "nexusops_ed25519") -> Path:
    """Ensure an ED25519 keypair exists on the control node with 0600 permissions."""
    priv_path = SSH_KEY_DIR / key_name
    pub_path = SSH_KEY_DIR / f"{key_name}.pub"
    if not priv_path.exists():
        subprocess.run(
            ["ssh-keygen", "-t", "ed25519", "-N", "", "-f", str(priv_path), "-C", "nexusops-control"],
            check=True,
            capture_output=True,
        )
        os.chmod(priv_path, 0o600)
        os.chmod(pub_path, 0o644)
    return pub_path


def register_host_in_inventory(
    db: Session,
    hostname: str,
    ip_address: str,
    os_type: str,
    os_version: str | None = None,
) -> InventoryHost:
    group_name = "Windows 11" if os_type == "windows" else "Linux Servers"
    group = db.query(InventoryGroup).filter(InventoryGroup.name == group_name).first()
    host = InventoryHost(
        hostname=hostname,
        ip_address=ip_address,
        operating_system="Windows" if os_type == "windows" else "Linux",
        os_version=os_version,
        connection_type="winrm" if os_type == "windows" else "ssh",
        status="online",
        inventory_group_id=group.id if group else None,
    )
    db.add(host)
    db.flush()
    return host


def verify_ssh_and_install_key(
    ip_address: str,
    port: int,
    username: str,
    password: str,
    key_name: str = "nexusops_ed25519",
) -> Tuple[bool, str]:
    """Authenticate via SSH password, append ED25519 public key to authorized_keys, and verify key auth."""
    pub_path = ensure_ed25519_keypair(key_name)
    priv_path = SSH_KEY_DIR / key_name
    pub_key = pub_path.read_text(encoding="utf-8").strip()

    # Use sshpass + ssh with StrictHostKeyChecking=accept-new (never silent bypass of changed keys)
    install_cmd = (
        "mkdir -p ~/.ssh && chmod 700 ~/.ssh && "
        f"grep -qxF '{pub_key}' ~/.ssh/authorized_keys 2>/dev/null || "
        f"echo '{pub_key}' >> ~/.ssh/authorized_keys && chmod 600 ~/.ssh/authorized_keys"
    )
    try:
        res = subprocess.run(
            [
                "sshpass",
                "-e",
                "ssh",
                "-o",
                "StrictHostKeyChecking=accept-new",
                "-o",
                "ConnectTimeout=8",
                "-p",
                str(port),
                f"{username}@{ip_address}",
                install_cmd,
            ],
            env={**os.environ, "SSHPASS": password},
            capture_output=True,
            text=True,
            timeout=15,
        )
        if res.returncode != 0:
            return False, f"SSH password authentication or key installation failed (rc={res.returncode})"

        # Verify key-based authentication works without password
        verify = subprocess.run(
            [
                "ssh",
                "-i",
                str(priv_path),
                "-o",
                "BatchMode=yes",
                "-o",
                "StrictHostKeyChecking=accept-new",
                "-o",
                "ConnectTimeout=8",
                "-p",
                str(port),
                f"{username}@{ip_address}",
                "echo nexusops_ssh_ok",
            ],
            capture_output=True,
            text=True,
            timeout=15,
        )
        if verify.returncode != 0 or "nexusops_ssh_ok" not in verify.stdout:
            return False, "SSH key-based authentication verification failed"
        return True, "SSH key installed and key-based authentication verified"
    except FileNotFoundError as exc:
        return False, f"Required SSH client tool missing on control node: {exc.filename}"
    except Exception as exc:
        return False, f"SSH onboarding error: {exc}"


def verify_winrm_auth(
    ip_address: str,
    port: int,
    username: str,
    password: str,
    transport: str = "ntlm",
    verify_tls: bool = True,
) -> Tuple[bool, str]:
    """Verify WinRM authentication using a temporary 0600 extra-vars file (never CLI args)."""
    import json
    import tempfile

    cert_mode = "validate" if verify_tls else "ignore"
    tmp_path: Path | None = None
    try:
        with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False) as tmp:
            os.chmod(tmp.name, 0o600)
            json.dump(
                {
                    "ansible_connection": "winrm",
                    "ansible_port": port,
                    "ansible_winrm_transport": transport,
                    "ansible_winrm_server_cert_validation": cert_mode,
                    "ansible_user": username,
                    "ansible_password": password,
                },
                tmp,
            )
            tmp_path = Path(tmp.name)

        res = subprocess.run(
            [
                "ansible",
                ip_address,
                "-i",
                f"{ip_address},",
                "-m",
                "ansible.windows.win_ping",
                "-e",
                f"@{tmp_path}",
            ],
            capture_output=True,
            text=True,
            timeout=20,
        )
        if res.returncode == 0:
            return True, "WinRM authentication and win_ping verified"
        return False, f"WinRM authentication failed (rc={res.returncode})"
    except FileNotFoundError:
        return False, "Ansible binary not found on control node"
    except Exception as exc:
        return False, f"WinRM verification error: {exc}"
    finally:
        if tmp_path and tmp_path.exists():
            tmp_path.unlink(missing_ok=True)


def rotate_ssh_keypair(key_name: str = "nexusops_ed25519") -> Path:
    """Rotate the control node ED25519 keypair safely with 0600 permissions."""
    priv_path = SSH_KEY_DIR / key_name
    pub_path = SSH_KEY_DIR / f"{key_name}.pub"
    if priv_path.exists():
        priv_path.unlink()
    if pub_path.exists():
        pub_path.unlink()
    return ensure_ed25519_keypair(key_name)
