import asyncio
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

# Ephemeral in-memory map (session_uuid -> authToken) solely for immediate revocation on close.
# Raw Guacamole auth tokens are NEVER persisted in plaintext SQLite or written to logs.
_ACTIVE_RDP_TOKENS: Dict[str, str] = {}
_ACTIVE_TOKEN_PROTOCOLS: Dict[str, str] = {}
# Fallback in-memory retry queue used only when Fernet encryption key is unavailable.
_PENDING_REVOCATIONS: Dict[str, str] = {}
# Per-session asyncio locks to serialize concurrent/duplicate revocation attempts.
_REVOCATION_LOCKS: Dict[str, asyncio.Lock] = {}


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


def _get_revocation_lock(session_uuid: str) -> asyncio.Lock:
    lock = _REVOCATION_LOCKS.get(session_uuid)
    if lock is None:
        lock = asyncio.Lock()
        _REVOCATION_LOCKS[session_uuid] = lock
    return lock


def _persist_pending_revocation(
    session_uuid: str, token: str, protocol: str, error_summary: str
) -> bool:
    """Persist a failed Guacamole token revocation encrypted with Fernet.

    Returns True if durably stored in SQLite, False if caller should keep in memory.
    Never stores raw tokens in plaintext or logs.
    """
    from app.core.database import SessionLocal
    from app.models.models import PendingTokenRevocation
    from app.services.enterprise_service import CredentialEncryptionError, encrypt_secret

    try:
        encrypted = encrypt_secret(token)
    except CredentialEncryptionError:
        return False

    now = datetime.now(timezone.utc)
    db = SessionLocal()
    try:
        row = (
            db.query(PendingTokenRevocation)
            .filter(PendingTokenRevocation.session_uuid == session_uuid)
            .first()
        )
        if row:
            row.attempts = (row.attempts or 0) + 1
            row.encrypted_token = encrypted
            row.last_error = (error_summary or "Revocation failed")[:240]
            backoff = min(300, 10 * (2 ** min(row.attempts - 1, 5)))
            row.next_retry_at = now + timedelta(seconds=backoff)
            row.updated_at = now
        else:
            db.add(
                PendingTokenRevocation(
                    session_uuid=session_uuid,
                    protocol=protocol if protocol in {"rdp", "vnc"} else "rdp",
                    encrypted_token=encrypted,
                    attempts=1,
                    last_error=(error_summary or "Revocation failed")[:240],
                    next_retry_at=now + timedelta(seconds=10),
                    created_at=now,
                    updated_at=now,
                )
            )
        db.commit()
        return True
    except Exception:
        db.rollback()
        return False
    finally:
        db.close()


def _delete_pending_revocation(session_uuid: str) -> None:
    from app.core.database import SessionLocal
    from app.models.models import PendingTokenRevocation

    db = SessionLocal()
    try:
        db.query(PendingTokenRevocation).filter(
            PendingTokenRevocation.session_uuid == session_uuid
        ).delete(synchronize_session=False)
        db.commit()
    except Exception:
        db.rollback()
    finally:
        db.close()


def _load_persisted_token(session_uuid: str) -> tuple[Optional[str], str, Optional[str]]:
    from app.core.database import SessionLocal
    from app.models.models import PendingTokenRevocation
    from app.services.enterprise_service import CredentialEncryptionError, decrypt_secret

    db = SessionLocal()
    try:
        row = (
            db.query(PendingTokenRevocation)
            .filter(PendingTokenRevocation.session_uuid == session_uuid)
            .first()
        )
        if not row:
            return None, "rdp", None
        try:
            return decrypt_secret(row.encrypted_token), row.protocol, None
        except CredentialEncryptionError:
            return (
                None,
                row.protocol,
                "Unable to decrypt stored token (encryption key missing or rotated)",
            )
    except Exception:
        return None, "rdp", "Database error reading pending revocation"
    finally:
        db.close()


def _mark_persisted_revocation_unreadable(session_uuid: str, error_summary: str) -> None:
    from app.core.database import SessionLocal
    from app.models.models import PendingTokenRevocation

    now = datetime.now(timezone.utc)
    db = SessionLocal()
    try:
        row = (
            db.query(PendingTokenRevocation)
            .filter(PendingTokenRevocation.session_uuid == session_uuid)
            .first()
        )
        if not row:
            return
        row.attempts = (row.attempts or 0) + 1
        row.last_error = (error_summary or "Unable to decrypt stored token")[:240]
        backoff = min(300, 10 * (2 ** min(row.attempts - 1, 5)))
        row.next_retry_at = now + timedelta(seconds=backoff)
        row.updated_at = now
        db.commit()
    except Exception:
        db.rollback()
    finally:
        db.close()


def clear_active_rdp_tokens() -> None:
    _ACTIVE_RDP_TOKENS.clear()
    _ACTIVE_TOKEN_PROTOCOLS.clear()
    _PENDING_REVOCATIONS.clear()


def is_token_revocation_pending(session_uuid: str) -> bool:
    if session_uuid in _PENDING_REVOCATIONS:
        return True
    from app.core.database import SessionLocal
    from app.models.models import PendingTokenRevocation

    db = SessionLocal()
    try:
        return (
            db.query(PendingTokenRevocation.id)
            .filter(PendingTokenRevocation.session_uuid == session_uuid)
            .first()
            is not None
        )
    except Exception:
        return False
    finally:
        db.close()


def get_pending_revocation_count() -> int:
    from app.core.database import SessionLocal
    from app.models.models import PendingTokenRevocation

    db = SessionLocal()
    try:
        persisted = db.query(PendingTokenRevocation).count()
    except Exception:
        persisted = 0
    finally:
        db.close()
    return len(_PENDING_REVOCATIONS) + persisted


async def revoke_guacamole_token(session_uuid: str) -> bool:
    """Revoke an active Guacamole auth token via DELETE /api/tokens/{token}.

    Serialized per session_uuid so concurrent callers do not race.
    Failed revocations are durably persisted encrypted with Fernet in SQLite
    (falling back to memory only when CREDENTIAL_ENCRYPTION_KEY is unavailable)
    so cleanup survives process restarts without storing plaintext tokens.
    """
    lock = _get_revocation_lock(session_uuid)
    async with lock:
        token = _ACTIVE_RDP_TOKENS.pop(session_uuid, None) or _PENDING_REVOCATIONS.pop(
            session_uuid, None
        )
        protocol = _ACTIVE_TOKEN_PROTOCOLS.pop(session_uuid, "rdp")
        if not token:
            token, protocol, load_err = _load_persisted_token(session_uuid)
            if load_err:
                _mark_persisted_revocation_unreadable(session_uuid, load_err)
        if not token:
            return False

        settings = get_settings()
        guac_url = settings.GUACAMOLE_URL.strip().rstrip("/")
        if not guac_url:
            if not _persist_pending_revocation(
                session_uuid, token, protocol, "GUACAMOLE_URL is not configured"
            ):
                _PENDING_REVOCATIONS[session_uuid] = token
                _ACTIVE_TOKEN_PROTOCOLS[session_uuid] = protocol
            return False

        try:
            async with httpx.AsyncClient(
                verify=settings.GUACAMOLE_VERIFY_TLS,
                timeout=min(5, int(settings.GUACAMOLE_TIMEOUT_SECONDS)),
            ) as client:
                resp = await client.delete(f"{guac_url}/api/tokens/{quote(token, safe='')}")
                # 200/204 = revoked now; 404 = already expired or invalidated on Guacamole.
                if resp.status_code in {200, 204, 404}:
                    _delete_pending_revocation(session_uuid)
                    return True
                err_msg = f"Guacamole returned HTTP {resp.status_code}"
        except httpx.HTTPError as exc:
            err_msg = f"HTTP error during revocation ({type(exc).__name__})"

        if not _persist_pending_revocation(session_uuid, token, protocol, err_msg):
            _PENDING_REVOCATIONS[session_uuid] = token
            _ACTIVE_TOKEN_PROTOCOLS[session_uuid] = protocol
        return False


async def retry_pending_guacamole_revocations(force: bool = False) -> dict:
    """Retry pending Guacamole token revocations from durable DB storage and memory fallback.

    When force=False (default), persisted rows respect their exponential backoff `next_retry_at`.
    When force=True (e.g. startup recovery), all pending rows are attempted immediately.
    """
    from app.core.database import SessionLocal
    from app.models.models import PendingTokenRevocation

    now = datetime.now(timezone.utc)
    pending_ids = set(_PENDING_REVOCATIONS.keys())
    skipped_backoff = 0
    unreadable = 0
    db = SessionLocal()
    try:
        rows = db.query(
            PendingTokenRevocation.session_uuid,
            PendingTokenRevocation.next_retry_at,
        ).all()
        for suuid, next_retry_at in rows:
            if not force and next_retry_at is not None:
                retry_ts = (
                    next_retry_at
                    if next_retry_at.tzinfo is not None
                    else next_retry_at.replace(tzinfo=timezone.utc)
                )
                if retry_ts > now:
                    skipped_backoff += 1
                    continue
            pending_ids.add(suuid)
    except Exception:
        pass
    finally:
        db.close()

    ordered_ids = sorted(pending_ids)
    revoked = 0
    for session_uuid in ordered_ids:
        if await revoke_guacamole_token(session_uuid):
            revoked += 1
        elif session_uuid not in _PENDING_REVOCATIONS:
            token_check, _, load_err = _load_persisted_token(session_uuid)
            if token_check is None and (load_err or is_token_revocation_pending(session_uuid)):
                unreadable += 1
    return {
        "attempted": len(ordered_ids),
        "revoked": revoked,
        "skipped_backoff": skipped_backoff,
        "unreadable": unreadable,
        "remaining": get_pending_revocation_count(),
    }


async def _revocation_retry_worker(interval_seconds: float, stop_event: asyncio.Event) -> None:
    """Periodic background loop retrying due Guacamole token revocations."""
    interval = max(0.05, float(interval_seconds))
    while not stop_event.is_set():
        try:
            await asyncio.wait_for(stop_event.wait(), timeout=interval)
            break
        except asyncio.TimeoutError:
            pass
        try:
            await retry_pending_guacamole_revocations(force=False)
        except asyncio.CancelledError:
            break
        except Exception:
            # Never allow a transient failure to permanently kill the retry loop.
            continue


def start_revocation_retry_loop(
    interval_seconds: float = 30.0,
) -> tuple[asyncio.Task, asyncio.Event]:
    """Start the periodic Guacamole revocation retry background task."""
    stop_event = asyncio.Event()
    task = asyncio.create_task(_revocation_retry_worker(interval_seconds, stop_event))
    return task, stop_event


async def stop_revocation_retry_loop(
    task: Optional[asyncio.Task], stop_event: Optional[asyncio.Event]
) -> None:
    """Gracefully stop the periodic Guacamole revocation retry background task."""
    if stop_event is not None:
        stop_event.set()
    if task is not None and not task.done():
        task.cancel()
        try:
            await task
        except (asyncio.CancelledError, Exception):
            pass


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
        _ACTIVE_TOKEN_PROTOCOLS[session_uuid] = protocol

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
