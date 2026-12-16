from typing import Any, Dict, List, Optional

import httpx
from fastapi import HTTPException, status
from sqlalchemy.orm import Session

from app.models.models import Playbook
from app.services.software_service import redact_secrets


async def zabbix_rpc_call(
    server_url: str,
    token: Optional[str],
    method: str,
    params: Optional[Dict[str, Any]] = None,
    verify_tls: bool = True,
    timeout_seconds: int = 15,
) -> Any:
    url = server_url.rstrip("/")
    if not url.endswith("api_jsonrpc.php"):
        url = f"{url}/api_jsonrpc.php"

    payload: Dict[str, Any] = {
        "jsonrpc": "2.0",
        "method": method,
        "params": params or {},
        "id": 1,
    }
    headers = {"Content-Type": "application/json-rpc"}
    if token and method != "apiinfo.version":
        headers["Authorization"] = f"Bearer {token}"

    try:
        async with httpx.AsyncClient(verify=verify_tls, timeout=float(timeout_seconds)) as client:
            resp = await client.post(url, json=payload, headers=headers)
            resp.raise_for_status()
            data = resp.json()
    except httpx.TimeoutException:
        raise HTTPException(
            status_code=status.HTTP_504_GATEWAY_TIMEOUT,
            detail="Zabbix API request timed out",
        )
    except Exception as exc:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=f"Zabbix API connection failed: {redact_secrets(str(exc))}",
        )

    if "error" in data:
        err = data["error"]
        msg = err.get("data") or err.get("message") or "Unknown Zabbix API error"
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=f"Zabbix API error: {redact_secrets(str(msg))}",
        )
    return data.get("result")


def recommend_playbooks_for_problem(problem_name: str, db: Session) -> List[Dict[str, Any]]:
    """Map Zabbix problem keywords to approved diagnostic/remediation playbooks."""
    name_lower = problem_name.lower()
    keywords: List[str] = []
    if "disk" in name_lower or "space" in name_lower or "storage" in name_lower:
        keywords = ["disk", "storage", "cleanup"]
    elif "cpu" in name_lower or "load" in name_lower:
        keywords = ["cpu", "process", "system_info"]
    elif "memory" in name_lower or "ram" in name_lower or "swap" in name_lower:
        keywords = ["memory", "system_info"]
    elif "unavailable" in name_lower or "unreachable" in name_lower or "ping" in name_lower:
        keywords = ["ping", "connectivity", "system_info"]
    elif "service" in name_lower or "systemd" in name_lower or "down" in name_lower:
        keywords = ["service", "status"]

    approved_pbs = db.query(Playbook).filter(Playbook.approved.is_(True)).all()
    matched = []
    for pb in approved_pbs:
        pb_text = f"{pb.name} {pb.file_path} {pb.description or ''}".lower()
        if any(kw in pb_text for kw in keywords):
            matched.append(
                {
                    "id": pb.id,
                    "name": pb.name,
                    "file_path": pb.file_path,
                    "category": pb.category,
                    "os_compatibility": pb.os_compatibility,
                    "reason": f"Matched diagnostic keywords: {', '.join(keywords)}",
                }
            )
    return matched
