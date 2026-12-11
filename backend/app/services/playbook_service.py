import hashlib
import json
import os
import re
import subprocess
import tempfile
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import ansible_runner
import yaml
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.models.models import AuditLog, InventoryHost, Job, JobResult, Playbook, User
from app.services.connectivity import _build_structured_inventory

ALLOWED_EXTENSIONS = {".yml", ".yaml"}
SECRET_PATTERNS = [
    re.compile(r"(password|passwd|secret|token|api_key)\s*[:=]\s*\S+", re.IGNORECASE),
    re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----.*?-----END [A-Z ]*PRIVATE KEY-----", re.DOTALL),
]


def compute_content_hash(content: str) -> str:
    return hashlib.sha256(content.encode("utf-8")).hexdigest()


def redact_secrets(text: str) -> str:
    if not text:
        return ""
    redacted = text
    for pat in SECRET_PATTERNS:
        redacted = pat.sub("[REDACTED]", redacted)
    return redacted


def get_playbook_root() -> Path:
    settings = get_settings()
    root = Path(settings.ANSIBLE_PLAYBOOK_ROOT).expanduser().resolve()
    root.mkdir(parents=True, exist_ok=True)
    return root


def resolve_playbook_path(relative_path: str, must_exist: bool = True) -> Path:
    """Resolve a relative playbook path strictly inside ANSIBLE_PLAYBOOK_ROOT."""
    if not relative_path or relative_path.startswith("/") or "\\" in relative_path:
        raise ValueError("Invalid playbook path: must be a relative path.")

    rel = Path(relative_path)
    if ".." in rel.parts:
        raise PermissionError("Access denied: path traversal is not allowed.")

    if rel.suffix.lower() not in ALLOWED_EXTENSIONS:
        raise ValueError("Unsupported file extension: only .yml and .yaml are allowed.")

    root = get_playbook_root()
    candidate = root / rel

    if must_exist:
        try:
            resolved = candidate.resolve(strict=True)
        except OSError:
            raise FileNotFoundError("Playbook file not found.")
        if not resolved.is_file():
            raise ValueError("Playbook path must point to a regular file.")
    else:
        resolved = candidate.resolve(strict=False)

    if not resolved.is_relative_to(root):
        raise PermissionError("Access denied: playbook path escapes approved directory.")

    return resolved


def discover_playbooks(db: Session) -> List[Playbook]:
    """Discover .yml/.yaml playbooks under ANSIBLE_PLAYBOOK_ROOT and sync metadata."""
    root = get_playbook_root()
    existing_by_path = {p.file_path: p for p in db.query(Playbook).all()}
    created = 0

    for dirpath, _, filenames in os.walk(root):
        for fname in sorted(filenames):
            fpath = Path(dirpath) / fname
            if fpath.suffix.lower() not in ALLOWED_EXTENSIONS:
                continue
            try:
                resolved = fpath.resolve(strict=True)
            except OSError:
                continue
            if not resolved.is_relative_to(root) or not resolved.is_file():
                continue

            rel_str = str(resolved.relative_to(root))
            if rel_str not in existing_by_path:
                parts = Path(rel_str).parts
                category = parts[0] if len(parts) > 1 else "general"
                os_compat = "windows" if "win" in category.lower() or "win" in fname.lower() else "linux"
                pb = Playbook(
                    name=Path(fname).stem,
                    description=f"Discovered playbook ({rel_str})",
                    file_path=rel_str,
                    category=category,
                    os_compatibility=os_compat,
                    approved=False,
                    validation_status="not_validated",
                )
                db.add(pb)
                existing_by_path[rel_str] = pb
                created += 1

    if created:
        db.commit()
    return db.query(Playbook).order_by(Playbook.name.asc()).all()


def extract_playbook_summary(content: str) -> Tuple[List[str], List[str]]:
    tasks_summary: List[str] = []
    vars_overview: List[str] = []
    try:
        data = yaml.safe_load(content)
        if isinstance(data, list):
            for play in data:
                if not isinstance(play, dict):
                    continue
                if isinstance(play.get("vars"), dict):
                    vars_overview.extend(list(play["vars"].keys()))
                for section in ("tasks", "pre_tasks", "post_tasks"):
                    if isinstance(play.get(section), list):
                        for t in play[section]:
                            if isinstance(t, dict) and t.get("name"):
                                tasks_summary.append(str(t["name"]))
    except yaml.YAMLError:
        pass
    return tasks_summary, sorted(set(vars_overview))


def validate_yaml_content(content: str) -> Tuple[bool, str]:
    """Stage A: Safe YAML parsing and Ansible playbook structure check."""
    try:
        data = yaml.safe_load(content)
    except yaml.YAMLError as exc:
        return False, f"YAML syntax error: {exc}"

    if not isinstance(data, list) or len(data) == 0:
        return False, "Invalid playbook structure: root must be a non-empty YAML list of plays."

    for idx, play in enumerate(data, start=1):
        if not isinstance(play, dict):
            return False, f"Play #{idx} must be a YAML mapping."
        if "import_playbook" in play:
            continue
        if "hosts" not in play:
            return False, f"Play #{idx} is missing required 'hosts' key."
        if not any(k in play for k in ("tasks", "roles", "pre_tasks", "post_tasks")):
            return False, f"Play #{idx} must define 'tasks', 'roles', 'pre_tasks', or 'post_tasks'."

    return True, "YAML structure is valid."


def run_ansible_syntax_check(resolved_path: Path) -> Tuple[bool, str, str, str]:
    """Stage B: Run `ansible-playbook --syntax-check` without shell=True."""
    cmd = [
        "ansible-playbook",
        "--syntax-check",
        "-i",
        "localhost,",
        str(resolved_path),
    ]
    try:
        proc = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            timeout=30,
            shell=False,
        )
        stdout = redact_secrets(proc.stdout or "")
        stderr = redact_secrets(proc.stderr or "")
        if proc.returncode == 0:
            return True, "Ansible syntax-check passed.", stdout, stderr
        return False, "Ansible syntax-check failed.", stdout, stderr
    except subprocess.TimeoutExpired:
        return False, "Ansible syntax-check timed out.", "", "Execution timed out after 30s."
    except FileNotFoundError:
        return False, "ansible-playbook binary not found on control node.", "", ""


def execute_playbook(
    db: Session,
    playbook: Playbook,
    hosts: List[InventoryHost],
    user: User,
    check_mode: bool,
    forks: int,
    extra_vars: Dict[str, Any],
    existing_job: Optional[Job] = None,
    cancel_event: Optional[threading.Event] = None,
) -> Tuple[Job, str, str]:
    """Execute an approved playbook against validated inventory hosts using ansible-runner."""
    resolved_pb = resolve_playbook_path(playbook.file_path, must_exist=True)
    settings = get_settings()

    # Build combined structured inventory
    inv_hosts: Dict[str, Any] = {}
    for h in hosts:
        single = _build_structured_inventory(h)
        inv_hosts.update(single["target"]["hosts"])

    inventory_data = {"all": {"hosts": inv_hosts}}

    # Sanitize extra_vars (no newlines/control chars in keys)
    clean_extra_vars: Dict[str, Any] = {}
    for k, v in extra_vars.items():
        if not re.match(r"^[A-Za-z_][A-Za-z0-9_]*$", str(k)):
            raise ValueError(f"Invalid extra_var name: {k}")
        clean_extra_vars[str(k)] = v

    known_hosts = Path(settings.ANSIBLE_KNOWN_HOSTS_FILE).expanduser().resolve()
    known_hosts.parent.mkdir(parents=True, exist_ok=True)
    if not known_hosts.exists():
        known_hosts.touch(mode=0o600)

    ssh_args = f"-o UserKnownHostsFile={known_hosts}"
    if settings.ANSIBLE_HOST_KEY_CHECKING:
        ssh_args += " -o StrictHostKeyChecking=yes"

    envvars = {
        "ANSIBLE_HOST_KEY_CHECKING": "True" if settings.ANSIBLE_HOST_KEY_CHECKING else "False",
        "ANSIBLE_SSH_ARGS": ssh_args,
        "ANSIBLE_TIMEOUT": "15",
    }

    started_at = datetime.now(timezone.utc)
    if existing_job is not None:
        job = existing_job
        job.status = "running"
        job.started_at = started_at
    else:
        job = Job(
            job_name=f"Playbook: {playbook.name}",
            playbook_id=playbook.id,
            status="running",
            target_hosts=", ".join(h.hostname for h in hosts),
            check_mode=check_mode,
            started_by=user.id,
            started_at=started_at,
        )
        db.add(job)
    db.flush()

    stdout_text = ""
    stderr_text = ""

    with tempfile.TemporaryDirectory(prefix="nexusops_pb_") as tmpdir:
        os.chmod(tmpdir, 0o700)
        inv_path = Path(tmpdir) / "hosts.json"
        inv_path.write_text(json.dumps(inventory_data), encoding="utf-8")
        os.chmod(inv_path, 0o600)

        cmdline_parts = ["--forks", str(forks)]
        if check_mode:
            cmdline_parts.append("--check")

        runner = ansible_runner.run(
            private_data_dir=tmpdir,
            inventory=str(inv_path),
            playbook=str(resolved_pb),
            extravars=clean_extra_vars if clean_extra_vars else None,
            cmdline=" ".join(cmdline_parts),
            quiet=True,
            timeout=120,
            envvars=envvars,
            cancel_callback=cancel_event.is_set if cancel_event else None,
        )

        if runner.stdout:
            stdout_text = redact_secrets(runner.stdout.read())
        if runner.stderr:
            stderr_text = redact_secrets(runner.stderr.read())

        db.refresh(job)
        if job.status != "cancelled":
            job.status = "completed" if runner.rc == 0 else "failed"
            job.completed_at = datetime.now(timezone.utc)

        for h in hosts:
            res_status = "cancelled" if job.status == "cancelled" else ("ok" if runner.rc == 0 else "failed")
            db.add(
                JobResult(
                    job_id=job.id,
                    hostname=h.hostname,
                    status=res_status,
                    output=stdout_text[:4000] if stdout_text else None,
                    error_message=stderr_text[:2000] if runner.rc != 0 and stderr_text else None,
                )
            )

    db.add(
        AuditLog(
            user_id=user.id,
            action="PLAYBOOK_EXECUTE",
            target=playbook.name,
            details=f"Executed on {len(hosts)} host(s) (check_mode={check_mode}, status={job.status})",
        )
    )
    db.commit()
    db.refresh(job)
    return job, stdout_text, stderr_text
