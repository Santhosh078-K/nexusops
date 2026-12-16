from typing import Any, Dict, List

import httpx
import yaml
from fastapi import HTTPException, status

from app.services.software_service import redact_secrets


async def ollama_get_models(endpoint_url: str, timeout_seconds: int = 15) -> List[str]:
    url = f"{endpoint_url.rstrip('/')}/api/tags"
    try:
        async with httpx.AsyncClient(timeout=float(timeout_seconds)) as client:
            resp = await client.get(url)
            resp.raise_for_status()
            data = resp.json()
            return [m["name"] for m in data.get("models", []) if "name" in m]
    except Exception as exc:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=f"Failed to connect to local Ollama at {endpoint_url}: {redact_secrets(str(exc))}",
        )


async def ollama_generate(
    endpoint_url: str, model: str, prompt: str, timeout_seconds: int = 60
) -> str:
    url = f"{endpoint_url.rstrip('/')}/api/generate"
    safe_prompt = redact_secrets(prompt)
    try:
        async with httpx.AsyncClient(timeout=float(timeout_seconds)) as client:
            resp = await client.post(
                url,
                json={"model": model, "prompt": safe_prompt, "stream": False},
            )
            resp.raise_for_status()
            return resp.json().get("response", "")
    except Exception as exc:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=f"Ollama generation failed: {redact_secrets(str(exc))}",
        )


def validate_generated_playbook_yaml(yaml_text: str) -> Dict[str, Any]:
    """Validate that AI-generated YAML is a valid Ansible playbook list."""
    cleaned = yaml_text.strip()
    if cleaned.startswith("```"):
        lines = cleaned.splitlines()
        cleaned = "\n".join(lines[1:-1] if lines[-1].strip().startswith("```") else lines[1:])

    try:
        parsed = yaml.safe_load(cleaned)
    except yaml.YAMLError as exc:
        raise HTTPException(status_code=400, detail=f"Invalid generated YAML: {exc}")

    if not isinstance(parsed, list) or len(parsed) == 0 or not isinstance(parsed[0], dict):
        raise HTTPException(status_code=400, detail="Generated YAML is not a valid Ansible playbook")

    return {"yaml": cleaned, "plays": len(parsed)}
