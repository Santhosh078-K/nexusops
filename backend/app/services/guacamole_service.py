import base64
import hashlib
import hmac
import json
from datetime import datetime, timedelta, timezone
from typing import Dict, Optional
from urllib.parse import quote, urlparse

import httpx
from cryptography.hazmat.primitives import padding
from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes

from app.core.config import get_settings

# Ephemeral in-memory map (session_uuid -> authToken) solely for best-effort revocation on close.
# Raw Guacamole auth tokens are NEVER persisted in SQLite or written to logs.
_ACTIVE_RDP_TOKENS: Dict[str, str] = {}
# Tokens whose revocation failed (e.g., Guacamole temporarily unavailable) and should be retried.
_PENDING_REVOCATIONS: Dict[str, str] = {}


class GuacamoleError(Exception):
    """Sanitized error raised when Apache Guacamole is unconfigured or fails."""

    def __init__(self, message: str, status_code: int = 502):
        super().__init__(message)
        self.status_code = status_code


def _parse_json_secret_key(hex_key: str) -> bytes:
    cleaned = (hex_key or "").strip()
    if len(cleaned) != 32:
        raise GuacamoleError(
            "GUACAMOLE_JSON_SECRET_KEY must be a 32-character hex string (16 bytes for AES-128).",
            status_code=500,
        )
    try:
        return bytes.fromhex(cleaned)
    except ValueError:
        raise GuacamoleError(
            "GUACAMOLE_JSON_SECRET_KEY contains invalid hexadecimal characters.",
            status_code=500,
        )


def is_guacamole_configured() -> bool:
    settings = get_settings()
    return bool(settings.GUACAMOLE_URL.strip() and settings.GUACAMOLE_JSON_SECRET_KEY.strip())


def _is_internal_docker_url(url: str) -> bool:
    try:
        host = (urlparse(url).hostname or "").lower()
    except ValueError:
        return False
    return host in {"guacamole", "guacd", "host.docker.internal"}


def clear_active_rdp_tokens() -> None:
    _ACTIVE_RDP_TOKENS.clear()
    _PENDING_REVOCATIONS.clear()


def is_token_revocation_pending(session_uuid: str) -> bool:
    return session_uuid in _PENDING_REVOCATIONS


def get_pending_revocation_count() -> int:
    return len(_PENDING_REVOCATIONS)


async def revoke_guacamole_token(session_uuid: str) -> bool:
    """Revoke an active Guacamole auth token via DELETE /api/tokens/{token}.

    If Guacamole is unavailable or returns an unexpected error status, the token
    is retained in an in-memory retry queue so cleanup can be retried later.
    Raw tokens are never persisted to SQLite or written to logs.
    """
    token = _ACTIVE_RDP_TOKENS.pop(session_uuid, None) or _PENDING_REVOCATIONS.pop(session_uuid, None)
    if not token:
        return False
    settings = get_settings()
    guac_url = settings.GUACAMOLE_URL.strip().rstrip("/")
    if not guac_url:
        _PENDING_REVOCATIONS[session_uuid] = token
        return False
    try:
        async with httpx.AsyncClient(
            verify=settings.GUACAMOLE_VERIFY_TLS,
            timeout=min(5, int(settings.GUACAMOLE_TIMEOUT_SECONDS)),
        ) as client:
            resp = await client.delete(f"{guac_url}/api/tokens/{quote(token, safe='')}")
            # 200/204 = revoked now; 404 = already expired or invalidated on Guacamole.
            if resp.status_code in {200, 204, 404}:
                return True
            _PENDING_REVOCATIONS[session_uuid] = token
            return False
    except httpx.HTTPError:
        _PENDING_REVOCATIONS[session_uuid] = token
        return False


async def retry_pending_guacamole_revocations() -> dict:
    """Retry any Guacamole token revocations that previously failed."""
    pending_ids = list(_PENDING_REVOCATIONS.keys())
    revoked = 0
    for session_uuid in pending_ids:
        if await revoke_guacamole_token(session_uuid):
            revoked += 1
    return {
        "attempted": len(pending_ids),
        "revoked": revoked,
        "remaining": len(_PENDING_REVOCATIONS),
    }


def encrypt_guacamole_json(payload: dict, hex_key: str) -> str:
    """Encrypt a Guacamole auth-json payload per Apache Guacamole 1.5.5 specification.

    1. Serialize JSON payload to UTF-8 bytes.
    2. Compute binary HMAC-SHA256 signature over the JSON bytes and prepend it.
    3. PKCS7-pad (128-bit block) and encrypt using AES-128-CBC with an all-zero 16-byte IV.
    4. Return Base64-encoded ciphertext.
    """
    key_bytes = _parse_json_secret_key(hex_key)
    json_bytes = json.dumps(payload, separators=(",", ":")).encode("utf-8")
    signature = hmac.new(key_bytes, json_bytes, hashlib.sha256).digest()
    signed_bytes = signature + json_bytes

    padder = padding.PKCS7(128).padder()
    padded = padder.update(signed_bytes) + padder.finalize()

    cipher = Cipher(algorithms.AES(key_bytes), modes.CBC(b"\x00" * 16))
    encryptor = cipher.encryptor()
    ciphertext = encryptor.update(padded) + encryptor.finalize()
    return base64.b64encode(ciphertext).decode("ascii")


def build_client_identifier(connection_name: str) -> str:
    raw = f"{connection_name}\x00c\x00json".encode("utf-8")
    return base64.b64encode(raw).decode("ascii")


async def check_guacamole_health() -> dict:
    """Actively probe Apache Guacamole web gateway and token endpoint without exposing secrets."""
    settings = get_settings()
    guac_url = settings.GUACAMOLE_URL.strip().rstrip("/")
    public_url = (settings.GUACAMOLE_PUBLIC_URL.strip() or guac_url).rstrip("/")
    secret_key = settings.GUACAMOLE_JSON_SECRET_KEY.strip()
    checked_at = datetime.now(timezone.utc).isoformat()

    base = {
        "configured": bool(guac_url and secret_key),
        "secret_key_valid": False,
        "public_url_configured": bool(settings.GUACAMOLE_PUBLIC_URL.strip()),
        "public_url_browser_safe": bool(public_url) and not _is_internal_docker_url(public_url),
        "tls_verification_enabled": settings.GUACAMOLE_VERIFY_TLS,
        "token_ttl_seconds": settings.GUACAMOLE_TOKEN_TTL_SECONDS,
        "reachable": False,
        "api_tokens_status": "unconfigured",
        "http_status": None,
        "error": None,
        "checked_at": checked_at,
    }

    if secret_key:
        try:
            _parse_json_secret_key(secret_key)
            base["secret_key_valid"] = True
        except GuacamoleError as exc:
            base["error"] = str(exc)

    if not guac_url:
        base["error"] = base["error"] or "GUACAMOLE_URL is not configured."
        return base
    if not (guac_url.startswith("http://") or guac_url.startswith("https://")):
        base["error"] = "GUACAMOLE_URL must start with http:// or https://."
        return base

    try:
        async with httpx.AsyncClient(
            verify=settings.GUACAMOLE_VERIFY_TLS,
            timeout=min(10, int(settings.GUACAMOLE_TIMEOUT_SECONDS)),
        ) as client:
            web_resp = await client.get(f"{guac_url}/")
            base["http_status"] = web_resp.status_code
            base["reachable"] = web_resp.status_code < 500
            if not base["reachable"]:
                base["api_tokens_status"] = "gateway_error"
                base["error"] = f"Guacamole web endpoint returned HTTP {web_resp.status_code}."
                return base

            # Send an empty form-encoded `data` field: guacamole-auth-json 1.5.5 returns 500
            # when the request body is completely empty, vs 403 INVALID_CREDENTIALS when parsed.
            tok_resp = await client.post(f"{guac_url}/api/tokens", data={"data": ""})
            # Without credentials, a working Guacamole server returns 403/400/401 JSON.
            if tok_resp.status_code in {400, 401, 403}:
                base["api_tokens_status"] = "ready"
            elif tok_resp.status_code == 404:
                base["api_tokens_status"] = "missing"
                base["error"] = "Guacamole /api/tokens endpoint returned 404. Verify GUACAMOLE_URL includes /guacamole."
            else:
                base["api_tokens_status"] = "unexpected"
                base["error"] = f"Guacamole /api/tokens returned HTTP {tok_resp.status_code}."
    except httpx.TimeoutException:
        base["api_tokens_status"] = "unreachable"
        base["error"] = "Guacamole gateway health check timed out."
    except httpx.HTTPError:
        base["api_tokens_status"] = "unreachable"
        base["error"] = "Unable to reach Apache Guacamole gateway."

    if not base["error"] and not base["public_url_browser_safe"]:
        base["error"] = (
            "GUACAMOLE_PUBLIC_URL points to an internal container hostname; set a browser-reachable HTTPS URL."
        )
    return base


async def create_guacamole_session(
    *,
    protocol: str,
    username: str,
    connection_name: str,
    parameters: Dict[str, str],
    session_uuid: Optional[str] = None,
    timeout_seconds: Optional[int] = None,
) -> dict:
    """Exchange an encrypted auth-json payload with Apache Guacamole for an HTML5 desktop URL."""
    if protocol not in {"rdp", "vnc"}:
        raise GuacamoleError(f"Unsupported Guacamole protocol: {protocol}", status_code=400)

    settings = get_settings()
    guac_url = settings.GUACAMOLE_URL.strip().rstrip("/")
    public_url = (settings.GUACAMOLE_PUBLIC_URL.strip() or guac_url).rstrip("/")
    secret_key = settings.GUACAMOLE_JSON_SECRET_KEY.strip()

    if not guac_url or not secret_key:
        raise GuacamoleError(
            "Apache Guacamole is not configured. Set GUACAMOLE_URL and GUACAMOLE_JSON_SECRET_KEY.",
            status_code=503,
        )

    if not (guac_url.startswith("http://") or guac_url.startswith("https://")):
        raise GuacamoleError("GUACAMOLE_URL must start with http:// or https://.", status_code=500)
    if not (public_url.startswith("http://") or public_url.startswith("https://")):
        raise GuacamoleError(
            "GUACAMOLE_PUBLIC_URL must start with http:// or https://.", status_code=500
        )

    ttl = max(60, int(settings.GUACAMOLE_TOKEN_TTL_SECONDS))
    expires_dt = datetime.now(timezone.utc) + timedelta(seconds=ttl)
    payload = {
        "username": username,
        "expires": int(expires_dt.timestamp() * 1000),
        "connections": {
            connection_name: {
                "protocol": protocol,
                "parameters": parameters,
            }
        },
    }
    encrypted_data = encrypt_guacamole_json(payload, secret_key)

    req_timeout = (
        max(3, min(60, int(timeout_seconds)))
        if timeout_seconds is not None
        else settings.GUACAMOLE_TIMEOUT_SECONDS
    )
    token_endpoint = f"{guac_url}/api/tokens"
    try:
        async with httpx.AsyncClient(
            verify=settings.GUACAMOLE_VERIFY_TLS,
            timeout=req_timeout,
        ) as client:
            resp = await client.post(token_endpoint, data={"data": encrypted_data})
    except httpx.TimeoutException:
        raise GuacamoleError("Apache Guacamole gateway timed out.", status_code=502)
    except httpx.HTTPError:
        raise GuacamoleError(
            "Unable to reach Apache Guacamole gateway. Verify the Guacamole service is running.",
            status_code=502,
        )

    if resp.status_code != 200:
        raise GuacamoleError(
            f"Apache Guacamole rejected token exchange (HTTP {resp.status_code}). "
            "Verify guacamole-auth-json extension is installed and GUACAMOLE_JSON_SECRET_KEY matches.",
            status_code=502,
        )

    try:
        data = resp.json()
    except ValueError:
        raise GuacamoleError("Apache Guacamole returned an invalid JSON response.", status_code=502)

    auth_token = data.get("authToken")
    if not auth_token or not isinstance(auth_token, str):
        raise GuacamoleError("Apache Guacamole response did not include authToken.", status_code=502)

    if session_uuid:
        _ACTIVE_RDP_TOKENS[session_uuid] = auth_token

    client_id = build_client_identifier(connection_name)
    client_url = (
        f"{public_url}/#/client/{quote(client_id, safe='')}?token={quote(auth_token, safe='')}"
    )

    return {
        "connection_id": connection_name,
        "client_identifier": client_id,
        "client_url": client_url,
        "expires_at": expires_dt.isoformat(),
    }


async def create_guacamole_rdp_session(
    *,
    username: str,
    connection_name: str,
    parameters: Dict[str, str],
    session_uuid: Optional[str] = None,
) -> dict:
    """Provision a Guacamole HTML5 RDP session."""
    return await create_guacamole_session(
        protocol="rdp",
        username=username,
        connection_name=connection_name,
        parameters=parameters,
        session_uuid=session_uuid,
    )


async def create_guacamole_vnc_session(
    *,
    username: str,
    connection_name: str,
    parameters: Dict[str, str],
    session_uuid: Optional[str] = None,
    timeout_seconds: Optional[int] = None,
) -> dict:
    """Provision a Guacamole HTML5 VNC session."""
    return await create_guacamole_session(
        protocol="vnc",
        username=username,
        connection_name=connection_name,
        parameters=parameters,
        session_uuid=session_uuid,
        timeout_seconds=timeout_seconds,
    )
