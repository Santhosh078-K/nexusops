import base64
import hashlib
import hmac
import json
from datetime import datetime, timedelta, timezone
from typing import Dict
from urllib.parse import quote

import httpx
from cryptography.hazmat.primitives import padding
from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes

from app.core.config import get_settings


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


async def create_guacamole_rdp_session(
    *,
    username: str,
    connection_name: str,
    parameters: Dict[str, str],
) -> dict:
    """Exchange an encrypted auth-json payload with Apache Guacamole for an HTML5 RDP URL."""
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
                "protocol": "rdp",
                "parameters": parameters,
            }
        },
    }
    encrypted_data = encrypt_guacamole_json(payload, secret_key)

    token_endpoint = f"{guac_url}/api/tokens"
    try:
        async with httpx.AsyncClient(
            verify=settings.GUACAMOLE_VERIFY_TLS,
            timeout=settings.GUACAMOLE_TIMEOUT_SECONDS,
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
            "Verify guacamole-auth-json and GUACAMOLE_JSON_SECRET_KEY.",
            status_code=502,
        )

    try:
        data = resp.json()
    except ValueError:
        raise GuacamoleError("Apache Guacamole returned an invalid JSON response.", status_code=502)

    auth_token = data.get("authToken")
    if not auth_token or not isinstance(auth_token, str):
        raise GuacamoleError("Apache Guacamole response did not include authToken.", status_code=502)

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
