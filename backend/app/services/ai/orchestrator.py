import json
from typing import Any, Dict, List, Optional, Tuple

from sqlalchemy.orm import Session

from app.models.models import AIAgent, AISession, AISkill, InventoryHost, User
from app.services.software_service import redact_secrets

SLASH_COMMANDS: Dict[str, Dict[str, Any]] = {
    "/diagnose": {
        "description": "Gather live host, connectivity, alert, and remote-access diagnostics before explaining root causes.",
        "tools": ["read_inventory_hosts", "read_zabbix_alerts", "diagnose_remote_access"],
    },
    "/playbook": {
        "description": "Inspect existing playbooks and generate a validated YAML Ansible playbook (never auto-executed).",
        "tools": ["list_playbooks"],
    },
    "/explain-log": {
        "description": "Explain pasted error/log output (secrets redacted) and propose safe troubleshooting steps.",
        "tools": ["read_job_status"],
    },
    "/check-host": {
        "description": "Inspect the selected host's details and run a live connectivity check.",
        "tools": ["get_host_detail", "check_host_connectivity"],
    },
    "/audit": {
        "description": "Audit inventory, remote-access configuration, and recent job failures.",
        "tools": ["read_inventory_hosts", "diagnose_remote_access", "read_job_status"],
    },
    "/report": {
        "description": "Generate an evidence-backed operational summary report.",
        "tools": ["generate_draft_report", "read_job_status", "read_deployment_history"],
    },
}


def parse_slash_command(message: str) -> Tuple[Optional[str], str]:
    stripped = (message or "").strip()
    if not stripped.startswith("/"):
        return None, stripped
    parts = stripped.split(None, 1)
    cmd = parts[0].lower()
    if cmd in SLASH_COMMANDS:
        return cmd, (parts[1] if len(parts) > 1 else "")
    return None, stripped


def select_plan_and_tools(
    *,
    prompt: str,
    slash_cmd: Optional[str],
    agent: Optional[AIAgent],
    host_id: Optional[int],
) -> Tuple[str, List[Tuple[str, Dict[str, Any]]]]:
    """Build a visible action plan and select read-only/low-risk tools based on intent."""
    allowed_agent_tools: set[str] = set()
    if agent and agent.enabled_tools_json:
        try:
            allowed_agent_tools = set(json.loads(agent.enabled_tools_json))
        except ValueError:
            allowed_agent_tools = set()

    lower = prompt.lower()
    proposed: List[Tuple[str, Dict[str, Any]]] = []

    if slash_cmd == "/check-host" and host_id:
        proposed = [("get_host_detail", {"host_id": host_id}), ("check_host_connectivity", {"host_id": host_id})]
    elif slash_cmd == "/diagnose":
        if host_id:
            proposed.append(("get_host_detail", {"host_id": host_id}))
            proposed.append(("diagnose_remote_access", {"host_id": host_id}))
        else:
            proposed.append(("read_inventory_hosts", {"limit": 20}))
            proposed.append(("diagnose_remote_access", {}))
        proposed.append(("read_zabbix_alerts", {"limit": 10}))
    elif slash_cmd == "/report":
        proposed = [("generate_draft_report", {"scope": "all"}), ("read_job_status", {"limit": 5}), ("read_deployment_history", {"limit": 5})]
    elif slash_cmd == "/audit":
        proposed = [("read_inventory_hosts", {"limit": 25}), ("diagnose_remote_access", {}), ("read_job_status", {"limit": 10})]
    elif slash_cmd == "/playbook":
        proposed = [("list_playbooks", {})]
    elif slash_cmd == "/explain-log":
        proposed = [("read_job_status", {"limit": 5})]
    else:
        if host_id and any(k in lower for k in ["host", "status", "connect", "offline", "ping", "ssh", "vnc", "rdp", "check"]):
            proposed.append(("get_host_detail", {"host_id": host_id}))
        if any(k in lower for k in ["vnc", "rdp", "ssh", "guacamole", "tunnel", "remote", "404", "409"]):
            proposed.append(("diagnose_remote_access", {"host_id": host_id} if host_id else {}))
        if any(k in lower for k in ["zabbix", "alert", "problem", "monitor", "trigger"]):
            proposed.append(("read_zabbix_alerts", {"limit": 10}))
        if any(k in lower for k in ["job", "ansible", "playbook", "failed"]):
            proposed.append(("read_job_status", {"limit": 8}))
        if any(k in lower for k in ["deploy", "software", "package", "install"]):
            proposed.append(("read_deployment_history", {"limit": 8}))
        if any(k in lower for k in ["inventory", "server", "host", "list"]) and not host_id:
            proposed.append(("read_inventory_hosts", {"limit": 20}))

    if allowed_agent_tools:
        proposed = [(t, a) for (t, a) in proposed if t in allowed_agent_tools]

    tool_names = [t for t, _ in proposed]
    steps = [
        f"1. Understand request ({slash_cmd or 'general query'}) as {agent.name if agent else 'SysAdmin Agent'}.",
        f"2. Gather live NexusOps evidence via: {', '.join(tool_names) if tool_names else 'no external tools required'}.",
        "3. Redact all sensitive values before calling the configured AI provider.",
        "4. Stream an evidence-backed response with safe recommendations (no auto-execution).",
    ]
    return "\n".join(steps), proposed


def build_system_prompt(
    db: Session,
    *,
    user: User,
    agent: Optional[AIAgent],
    session: AISession,
    tool_evidence: List[Dict[str, Any]],
) -> str:
    """Assemble role-filtered agent instructions, authorized skills, host context, and tool evidence."""
    parts: List[str] = [
        "You are operating inside the NexusOps AI Command Center.",
        "Always ground answers in the provided live tool evidence. Never invent host metrics, passwords, or execution results.",
        "Never claim a command or playbook has been executed unless a tool result explicitly confirms it.",
    ]
    if agent:
        parts.append(f"\n## Agent: {agent.name}\n{agent.system_instructions}")
        try:
            slugs = json.loads(agent.skill_slugs_json or "[]")
        except ValueError:
            slugs = []
        if slugs:
            skills = db.query(AISkill).filter(AISkill.slug.in_(slugs)).all()
            for sk in skills:
                try:
                    allowed_roles = json.loads(sk.allowed_roles_json or "[]")
                except ValueError:
                    allowed_roles = []
                if user.role in allowed_roles or user.role == "administrator":
                    parts.append(f"\n## Skill: {sk.name}\n{sk.instructions_md}")

    if session.host_id:
        host = db.query(InventoryHost).filter(InventoryHost.id == session.host_id).first()
        if host:
            parts.append(
                f"\n## Selected Host Context\n"
                f"Hostname: {host.hostname} | IP: {host.ip_address} | OS: {host.operating_system} | "
                f"Connection: {host.connection_type} | Status: {host.status} | Active: {host.is_active}"
            )

    if tool_evidence:
        parts.append("\n## Live Tool Evidence (Secrets Redacted)")
        for ev in tool_evidence:
            parts.append(f"### Tool `{ev['tool_name']}` ({ev['status']})\n```json\n{redact_secrets(json.dumps(ev.get('result') or ev.get('error'), indent=2))[:4000]}\n```")

    return redact_secrets("\n".join(parts))
