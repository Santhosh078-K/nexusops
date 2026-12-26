import json
from typing import Any, AsyncGenerator, Dict, List, Optional
from urllib.parse import urlparse

import httpx

from app.models.models import AIProvider
from app.services.enterprise_service import CredentialEncryptionError, decrypt_secret
from app.services.software_service import redact_secrets

SUPPORTED_PROVIDER_TYPES = {"ollama", "openai_compatible", "openai", "anthropic"}


def is_local_url(url: str) -> bool:
    try:
        host = (urlparse(url).hostname or "").lower()
    except ValueError:
        return False
    return host in {"localhost", "127.0.0.1", "::1", "ollama", "host.docker.internal"} or host.startswith(
        ("10.", "192.168.", "172.")
    )


def get_provider_api_key(provider: AIProvider) -> Optional[str]:
    if not provider.encrypted_api_key:
        return None
    try:
        return decrypt_secret(provider.encrypted_api_key)
    except CredentialEncryptionError:
        return None


def _sanitize_messages(messages: List[Dict[str, str]]) -> List[Dict[str, str]]:
    """Redact secrets from every message before leaving NexusOps."""
    sanitized: List[Dict[str, str]] = []
    for msg in messages:
        sanitized.append(
            {
                "role": str(msg.get("role") or "user"),
                "content": redact_secrets(str(msg.get("content") or "")),
            }
        )
    return sanitized


async def discover_provider_models(provider: AIProvider) -> List[str]:
    """Query a provider endpoint for available models where supported."""
    base = provider.base_url.rstrip("/")
    timeout = float(max(5, min(60, provider.timeout_seconds or 15)))
    api_key = get_provider_api_key(provider)
    ptype = provider.provider_type

    async with httpx.AsyncClient(timeout=timeout) as client:
        if ptype == "ollama":
            resp = await client.get(f"{base}/api/tags")
            resp.raise_for_status()
            data = resp.json()
            return [m["name"] for m in data.get("models", []) if isinstance(m, dict) and m.get("name")]

        if ptype in {"openai", "openai_compatible"}:
            headers: Dict[str, str] = {}
            if api_key:
                headers["Authorization"] = f"Bearer {api_key}"
            models_url = f"{base}/models" if base.endswith("/v1") else f"{base}/v1/models"
            resp = await client.get(models_url, headers=headers)
            resp.raise_for_status()
            data = resp.json()
            return [m["id"] for m in data.get("data", []) if isinstance(m, dict) and m.get("id")]

        if ptype == "anthropic":
            if not api_key:
                raise ValueError("Anthropic provider requires an API key.")
            headers = {
                "x-api-key": api_key,
                "anthropic-version": "2023-06-01",
            }
            models_url = f"{base}/models" if base.endswith("/v1") else f"{base}/v1/models"
            resp = await client.get(models_url, headers=headers)
            resp.raise_for_status()
            data = resp.json()
            return [m["id"] for m in data.get("data", []) if isinstance(m, dict) and m.get("id")]

    raise ValueError(f"Unsupported provider type: {ptype}")


async def test_provider_connection(provider: AIProvider) -> Dict[str, Any]:
    """Verify connectivity and model discovery for an AI provider without exposing secrets."""
    try:
        models = await discover_provider_models(provider)
        return {
            "ok": True,
            "health_status": "healthy",
            "models": models,
            "model_count": len(models),
            "error": None,
        }
    except Exception as exc:
        return {
            "ok": False,
            "health_status": "unreachable",
            "models": [],
            "model_count": 0,
            "error": redact_secrets(f"{type(exc).__name__}: {str(exc)}")[:300],
        }


async def stream_provider_chat(
    provider: AIProvider,
    model_name: str,
    messages: List[Dict[str, str]],
    *,
    system_prompt: Optional[str] = None,
    temperature: Optional[float] = None,
) -> AsyncGenerator[str, None]:
    """Yield text token chunks from any supported AI provider with secret redaction."""
    base = provider.base_url.rstrip("/")
    timeout = float(max(5, min(300, provider.timeout_seconds or 60)))
    temp = provider.temperature if temperature is None else float(temperature)
    safe_messages = _sanitize_messages(messages)
    safe_system = redact_secrets(system_prompt) if system_prompt else None
    api_key = get_provider_api_key(provider)
    ptype = provider.provider_type

    async with httpx.AsyncClient(timeout=timeout) as client:
        if ptype == "ollama":
            payload_msgs = ([{"role": "system", "content": safe_system}] if safe_system else []) + safe_messages
            body: Dict[str, Any] = {
                "model": model_name,
                "messages": payload_msgs,
                "stream": True,
                "options": {"temperature": temp},
            }
            if provider.context_limit:
                body["options"]["num_ctx"] = int(provider.context_limit)
            async with client.stream("POST", f"{base}/api/chat", json=body) as resp:
                resp.raise_for_status()
                async for line in resp.aiter_lines():
                    if not line:
                        continue
                    try:
                        chunk = json.loads(line)
                    except ValueError:
                        continue
                    text = (chunk.get("message") or {}).get("content") or chunk.get("response") or ""
                    if text:
                        yield text
                    if chunk.get("done"):
                        break
            return

        if ptype in {"openai", "openai_compatible"}:
            headers = {"Content-Type": "application/json"}
            if api_key:
                headers["Authorization"] = f"Bearer {api_key}"
            chat_url = f"{base}/chat/completions" if base.endswith("/v1") else f"{base}/v1/chat/completions"
            payload_msgs = ([{"role": "system", "content": safe_system}] if safe_system else []) + safe_messages
            body = {
                "model": model_name,
                "messages": payload_msgs,
                "stream": True,
                "temperature": temp,
            }
            async with client.stream("POST", chat_url, headers=headers, json=body) as resp:
                resp.raise_for_status()
                async for line in resp.aiter_lines():
                    if not line or not line.startswith("data:"):
                        continue
                    raw = line[5:].strip()
                    if raw == "[DONE]":
                        break
                    try:
                        chunk = json.loads(raw)
                    except ValueError:
                        continue
                    choices = chunk.get("choices") or []
                    if choices:
                        delta = (choices[0].get("delta") or {}).get("content") or ""
                        if delta:
                            yield delta
            return

        if ptype == "anthropic":
            if not api_key:
                raise ValueError("Anthropic provider requires an API key.")
            headers = {
                "Content-Type": "application/json",
                "x-api-key": api_key,
                "anthropic-version": "2023-06-01",
            }
            chat_url = f"{base}/messages" if base.endswith("/v1") else f"{base}/v1/messages"
            body = {
                "model": model_name,
                "max_tokens": min(4096, int(provider.context_limit or 2048)),
                "messages": [m for m in safe_messages if m["role"] in {"user", "assistant"}],
                "stream": True,
                "temperature": temp,
            }
            if safe_system:
                body["system"] = safe_system
            async with client.stream("POST", chat_url, headers=headers, json=body) as resp:
                resp.raise_for_status()
                async for line in resp.aiter_lines():
                    if not line or not line.startswith("data:"):
                        continue
                    raw = line[5:].strip()
                    try:
                        chunk = json.loads(raw)
                    except ValueError:
                        continue
                    if chunk.get("type") == "content_block_delta":
                        delta = (chunk.get("delta") or {}).get("text") or ""
                        if delta:
                            yield delta
            return

    raise ValueError(f"Unsupported provider type: {ptype}")
