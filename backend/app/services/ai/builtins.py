import json
from typing import Any, Dict, List

from sqlalchemy.orm import Session

from app.models.models import AIAgent, AIPermission, AIProvider, AISkill, OllamaConfig

BUILTIN_SKILLS: List[Dict[str, Any]] = [
    {
        "slug": "linux-troubleshooting",
        "name": "Linux Troubleshooting",
        "description": "Structured systemd, journalctl, disk, memory, and networking diagnosis for Ubuntu/Debian/Kali.",
        "instructions_md": (
            "# Linux Troubleshooting\n"
            "- Prefer read-only checks first (`systemctl status`, `journalctl`, `df -h`, `free -m`, `ss -tulpn`).\n"
            "- Never suggest destructive `rm -rf`, `mkfs`, or disabling firewalls without explicit approval.\n"
            "- Cite exact host evidence from tool outputs before recommending remediation.\n"
        ),
        "allowed_roles": ["administrator", "operator", "viewer"],
    },
    {
        "slug": "windows-troubleshooting",
        "name": "Windows Troubleshooting",
        "description": "WinRM, PowerShell, services, Event Log, and patch verification workflow.",
        "instructions_md": (
            "# Windows Troubleshooting\n"
            "- Verify WinRM connectivity and service health with read-only PowerShell cmdlets first.\n"
            "- Check `Get-Service`, `Get-WinEvent`, disk free space, and pending reboot flags.\n"
            "- Require human approval before restarting services or installing MSI/EXE packages.\n"
        ),
        "allowed_roles": ["administrator", "operator", "viewer"],
    },
    {
        "slug": "ansible-best-practices",
        "name": "Ansible Best Practices",
        "description": "Idempotent, safe YAML playbook authoring and validation guidelines.",
        "instructions_md": (
            "# Ansible Best Practices\n"
            "- Use FQCN module names (`ansible.builtin.*`, `ansible.windows.*`).\n"
            "- Ensure tasks are idempotent, use `check_mode` safely, and never embed plaintext passwords.\n"
            "- Validate generated playbooks with YAML and syntax checks before proposing execution.\n"
        ),
        "allowed_roles": ["administrator", "operator", "viewer"],
    },
    {
        "slug": "zabbix-diagnostics",
        "name": "Zabbix Diagnostics",
        "description": "Alert triage, trigger correlation, and severity analysis for Zabbix monitoring.",
        "instructions_md": (
            "# Zabbix Diagnostics\n"
            "- Inspect active problems ordered by severity and correlate across affected hosts.\n"
            "- Map alerts to approved read-only diagnostic playbooks first; never auto-remediate.\n"
        ),
        "allowed_roles": ["administrator", "operator", "viewer"],
    },
    {
        "slug": "application-deployment",
        "name": "Application Deployment",
        "description": "Offline/online/hybrid MSI, EXE, and DEB deployment verification workflow.",
        "instructions_md": (
            "# Application Deployment\n"
            "- Verify package checksum, target OS compatibility, and active host status before deploying.\n"
            "- Never report installation success without real verification (`dpkg-query` / Windows verify task).\n"
        ),
        "allowed_roles": ["administrator", "operator"],
    },
    {
        "slug": "network-diagnostics",
        "name": "Network Diagnostics",
        "description": "DNS, DHCP, routing, TCP port reachability, and latency analysis.",
        "instructions_md": (
            "# Network Diagnostics\n"
            "- Separate L3 reachability, TCP port availability, TLS validation, and auth failures.\n"
            "- Never suggest opening `0.0.0.0` firewalls or disabling TLS verification in production.\n"
        ),
        "allowed_roles": ["administrator", "operator", "viewer"],
    },
    {
        "slug": "security-auditing",
        "name": "Security Auditing",
        "description": "Least-privilege RBAC, secret redaction, host-key pinning, and audit trail review.",
        "instructions_md": (
            "# Security Auditing\n"
            "- Redact secrets, tokens, passwords, and private keys from every recommendation and log.\n"
            "- Require human approval for all state-changing or privileged actions.\n"
        ),
        "allowed_roles": ["administrator", "operator"],
    },
]

BUILTIN_AGENTS: List[Dict[str, Any]] = [
    {
        "slug": "sysadmin",
        "name": "SysAdmin Agent",
        "description": "General server administration, incident triage, and operational guidance.",
        "system_instructions": "You are the NexusOps SysAdmin Agent. Use verified tool outputs as evidence, separate facts from hypotheses, redact secrets, and never assume destructive actions are approved.",
        "enabled_tools": ["read_inventory_hosts", "get_host_detail", "check_host_connectivity", "read_job_status", "read_deployment_history", "read_zabbix_alerts", "generate_draft_report"],
        "permission_profile": "low_risk",
        "skill_slugs": ["linux-troubleshooting", "windows-troubleshooting", "security-auditing"],
    },
    {
        "slug": "linux",
        "name": "Linux Agent",
        "description": "Ubuntu, Debian, Kali, systemd, SSH, and Linux host diagnostics.",
        "system_instructions": "You are the NexusOps Linux Agent specializing in Ubuntu, Debian, and Kali Linux. Provide safe read-only diagnostic steps first and cite actual host status.",
        "enabled_tools": ["read_inventory_hosts", "get_host_detail", "check_host_connectivity", "read_job_status", "list_playbooks", "read_playbook_content", "validate_playbook_yaml"],
        "permission_profile": "low_risk",
        "skill_slugs": ["linux-troubleshooting", "ansible-best-practices"],
    },
    {
        "slug": "windows",
        "name": "Windows Agent",
        "description": "Windows Server/10/11 administration, PowerShell, services, and WinRM.",
        "system_instructions": "You are the NexusOps Windows Agent. Focus on WinRM, PowerShell read-only diagnostics, Windows services, and MSI/EXE deployment verification.",
        "enabled_tools": ["read_inventory_hosts", "get_host_detail", "check_host_connectivity", "read_job_status", "read_deployment_history", "list_playbooks"],
        "permission_profile": "low_risk",
        "skill_slugs": ["windows-troubleshooting", "application-deployment"],
    },
    {
        "slug": "ansible",
        "name": "Ansible Agent",
        "description": "Playbook generation, YAML validation, syntax checks, and controlled job runs.",
        "system_instructions": "You are the NexusOps Ansible Agent. Write clean, idempotent YAML playbooks using FQCNs. Validate before proposing execution. Never auto-execute playbooks without explicit human approval.",
        "enabled_tools": ["read_inventory_hosts", "list_playbooks", "read_playbook_content", "validate_playbook_yaml", "read_job_status", "run_approved_playbook"],
        "permission_profile": "operator",
        "skill_slugs": ["ansible-best-practices", "security-auditing"],
    },
    {
        "slug": "network",
        "name": "Network Agent",
        "description": "DNS, DHCP, routing, ports, SSH tunnels, and connectivity troubleshooting.",
        "system_instructions": "You are the NexusOps Network Agent. Diagnose reachability, TCP port status, DNS, routing, and tunnel issues methodically using evidence.",
        "enabled_tools": ["read_inventory_hosts", "get_host_detail", "check_host_connectivity", "diagnose_remote_access", "read_zabbix_alerts"],
        "permission_profile": "read_only",
        "skill_slugs": ["network-diagnostics"],
    },
    {
        "slug": "zabbix",
        "name": "Zabbix Agent",
        "description": "Monitoring metrics, triggers, hosts, and active alert correlation.",
        "system_instructions": "You are the NexusOps Zabbix Agent. Analyze active alerts and triggers from Zabbix monitoring data, correlate affected hosts, and suggest approved diagnostic playbooks.",
        "enabled_tools": ["read_zabbix_alerts", "read_inventory_hosts", "get_host_detail", "list_playbooks", "generate_draft_report"],
        "permission_profile": "low_risk",
        "skill_slugs": ["zabbix-diagnostics"],
    },
    {
        "slug": "remote-access",
        "name": "Remote Access Agent",
        "description": "SSH, SFTP, VNC, RDP, host-key pinning, and Apache Guacamole troubleshooting.",
        "system_instructions": "You are the NexusOps Remote Access Agent. Inspect session metadata, pinned host-key status, active host state, and Guacamole gateway health without ever revealing credentials or tokens.",
        "enabled_tools": ["diagnose_remote_access", "read_inventory_hosts", "get_host_detail", "check_host_connectivity"],
        "permission_profile": "read_only",
        "skill_slugs": ["network-diagnostics", "security-auditing"],
    },
    {
        "slug": "architect",
        "name": "Infrastructure Architect",
        "description": "Architecture reviews, capacity, reliability, and modernization proposals.",
        "system_instructions": "You are the NexusOps Infrastructure Architect Agent. Evaluate topology, redundancy, security boundaries, and operational workflows grounded in real platform data.",
        "enabled_tools": ["read_inventory_hosts", "read_job_status", "read_deployment_history", "read_zabbix_alerts", "list_playbooks", "generate_draft_report"],
        "permission_profile": "low_risk",
        "skill_slugs": ["security-auditing", "ansible-best-practices", "application-deployment"],
    },
    {
        "slug": "developer",
        "name": "NexusOps Developer Agent",
        "description": "NexusOps FastAPI, SQLite, React/TypeScript, API contract, and debugging assistant.",
        "system_instructions": "You are the NexusOps Developer Agent. Assist engineers with FastAPI routers, SQLAlchemy/Alembic migrations, React/TypeScript components, theme tokens, and debugging without proposing unsafe shortcuts.",
        "enabled_tools": ["list_playbooks", "read_playbook_content", "validate_playbook_yaml", "read_job_status", "diagnose_remote_access"],
        "permission_profile": "low_risk",
        "skill_slugs": ["ansible-best-practices", "security-auditing"],
    },
]

TOOL_RISK_MATRIX: List[Dict[str, Any]] = [
    {"tool_name": "read_inventory_hosts", "risk_level": "read_only", "roles": {"administrator": (True, False), "operator": (True, False), "viewer": (True, False)}},
    {"tool_name": "get_host_detail", "risk_level": "read_only", "roles": {"administrator": (True, False), "operator": (True, False), "viewer": (True, False)}},
    {"tool_name": "check_host_connectivity", "risk_level": "read_only", "roles": {"administrator": (True, False), "operator": (True, False), "viewer": (False, False)}},
    {"tool_name": "read_zabbix_alerts", "risk_level": "read_only", "roles": {"administrator": (True, False), "operator": (True, False), "viewer": (True, False)}},
    {"tool_name": "read_job_status", "risk_level": "read_only", "roles": {"administrator": (True, False), "operator": (True, False), "viewer": (True, False)}},
    {"tool_name": "read_deployment_history", "risk_level": "read_only", "roles": {"administrator": (True, False), "operator": (True, False), "viewer": (True, False)}},
    {"tool_name": "list_playbooks", "risk_level": "read_only", "roles": {"administrator": (True, False), "operator": (True, False), "viewer": (True, False)}},
    {"tool_name": "read_playbook_content", "risk_level": "read_only", "roles": {"administrator": (True, False), "operator": (True, False), "viewer": (True, False)}},
    {"tool_name": "diagnose_remote_access", "risk_level": "read_only", "roles": {"administrator": (True, False), "operator": (False, False), "viewer": (False, False)}},
    {"tool_name": "validate_playbook_yaml", "risk_level": "low_risk", "roles": {"administrator": (True, False), "operator": (True, False), "viewer": (True, False)}},
    {"tool_name": "generate_draft_report", "risk_level": "low_risk", "roles": {"administrator": (True, False), "operator": (True, False), "viewer": (True, False)}},
    {"tool_name": "run_approved_playbook", "risk_level": "requires_approval", "roles": {"administrator": (True, True), "operator": (True, True), "viewer": (False, False)}},
]


def seed_ai_command_center(db: Session) -> None:
    """Idempotently seed built-in skills, 9 specialist agents, permissions, and default Ollama provider."""
    changed = False

    # Seed default local Ollama provider if no providers exist yet
    if db.query(AIProvider).count() == 0:
        legacy = db.query(OllamaConfig).first()
        base_url = legacy.endpoint_url if legacy else "http://localhost:11434"
        timeout = legacy.timeout_seconds if legacy else 60
        db.add(
            AIProvider(
                name="Local Ollama",
                provider_type="ollama",
                base_url=base_url,
                is_local=True,
                is_enabled=True,
                is_default=True,
                timeout_seconds=timeout,
                temperature=0.2,
                health_status="unknown",
            )
        )
        changed = True

    existing_skills = {s.slug for s in db.query(AISkill.slug).all()}
    for sk in BUILTIN_SKILLS:
        if sk["slug"] not in existing_skills:
            db.add(
                AISkill(
                    slug=sk["slug"],
                    name=sk["name"],
                    description=sk["description"],
                    instructions_md=sk["instructions_md"],
                    allowed_roles_json=json.dumps(sk["allowed_roles"]),
                    is_builtin=True,
                )
            )
            changed = True

    existing_agents = {a.slug for a in db.query(AIAgent.slug).all()}
    for ag in BUILTIN_AGENTS:
        if ag["slug"] not in existing_agents:
            db.add(
                AIAgent(
                    slug=ag["slug"],
                    name=ag["name"],
                    description=ag["description"],
                    system_instructions=ag["system_instructions"],
                    enabled_tools_json=json.dumps(ag["enabled_tools"]),
                    permission_profile=ag["permission_profile"],
                    skill_slugs_json=json.dumps(ag["skill_slugs"]),
                    is_builtin=True,
                    is_enabled=True,
                )
            )
            changed = True

    existing_perms = {(p.role, p.tool_name) for p in db.query(AIPermission.role, AIPermission.tool_name).all()}
    for entry in TOOL_RISK_MATRIX:
        for role, (allowed, req_approval) in entry["roles"].items():
            if (role, entry["tool_name"]) not in existing_perms:
                db.add(
                    AIPermission(
                        role=role,
                        tool_name=entry["tool_name"],
                        risk_level=entry["risk_level"],
                        allowed=allowed,
                        requires_approval=req_approval,
                    )
                )
                changed = True

    if changed:
        db.commit()
