import hashlib
import os
import re
from pathlib import Path
from typing import List, Tuple

from fastapi import HTTPException, UploadFile, status

from app.models.models import InventoryHost, SoftwarePackage

# Store uploaded packages outside any public frontend directory
SOFTWARE_STORAGE_ROOT = Path(__file__).resolve().parents[2] / "data" / "software_repo"
SOFTWARE_STORAGE_ROOT.mkdir(parents=True, exist_ok=True)

ALLOWED_EXTENSIONS = {
    "windows": {".msi", ".exe"},
    "linux": {".deb"},
}
MAX_PACKAGE_BYTES = 2 * 1024 * 1024 * 1024  # 2 GB
CHUNK_SIZE = 1024 * 1024  # 1 MB streaming chunks

SECRET_PATTERNS = [
    re.compile(r"(password|passwd|secret|token|api_key)\s*[:=]\s*\S+", re.IGNORECASE),
    re.compile(r"Bearer\s+[A-Za-z0-9\-._~+/]+=*", re.IGNORECASE),
]


def redact_secrets(text: str) -> str:
    if not text:
        return text
    redacted = text
    for pattern in SECRET_PATTERNS:
        redacted = pattern.sub(r"[REDACTED]", redacted)
    return redacted


def sanitize_filename(filename: str) -> str:
    base = os.path.basename(filename or "").strip()
    if not base or base in {".", ".."}:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid package filename",
        )
    cleaned = re.sub(r"[^A-Za-z0-9._-]", "_", base)
    if ".." in cleaned:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Path traversal detected in filename",
        )
    return cleaned


def validate_storage_path(target_path: Path) -> Path:
    resolved_root = SOFTWARE_STORAGE_ROOT.resolve()
    resolved_target = target_path.resolve()
    if resolved_target.is_symlink():
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Symlinks are not permitted in software repository",
        )
    try:
        resolved_target.relative_to(resolved_root)
    except ValueError:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Path traversal outside software repository is forbidden",
        )
    return resolved_target


async def stream_save_package(
    file: UploadFile, package: SoftwarePackage
) -> Tuple[str, int, str]:
    """Stream uploaded package to disk in 1MB chunks, computing SHA-256 without loading into RAM."""
    safe_name = sanitize_filename(file.filename or "")
    ext = Path(safe_name).suffix.lower()
    allowed = ALLOWED_EXTENSIONS.get(package.operating_system, set())
    if ext not in allowed:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Invalid file extension '{ext}' for {package.operating_system}. Allowed: {sorted(allowed)}",
        )
    if ext.lstrip(".") != package.package_type.lower():
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Uploaded file extension '{ext}' does not match package_type '{package.package_type}'",
        )

    pkg_dir = validate_storage_path(SOFTWARE_STORAGE_ROOT / str(package.id))
    pkg_dir.mkdir(parents=True, exist_ok=True)
    dest_path = validate_storage_path(pkg_dir / safe_name)

    sha256 = hashlib.sha256()
    total_bytes = 0

    try:
        with open(dest_path, "wb") as out_file:
            while True:
                chunk = await file.read(CHUNK_SIZE)
                if not chunk:
                    break
                total_bytes += len(chunk)
                if total_bytes > MAX_PACKAGE_BYTES:
                    raise HTTPException(
                        status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
                        detail="Package exceeds maximum allowed size (2 GB)",
                    )
                sha256.update(chunk)
                out_file.write(chunk)
    except Exception:
        if dest_path.exists():
            dest_path.unlink(missing_ok=True)
        raise

    if total_bytes == 0:
        dest_path.unlink(missing_ok=True)
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Uploaded package file is empty",
        )

    rel_path = str(dest_path.relative_to(SOFTWARE_STORAGE_ROOT.resolve()))
    return rel_path, total_bytes, sha256.hexdigest()


def check_host_compatibility(
    package: SoftwarePackage, hosts: List[InventoryHost]
) -> Tuple[List[InventoryHost], List[Tuple[InventoryHost, str]]]:
    compatible: List[InventoryHost] = []
    excluded: List[Tuple[InventoryHost, str]] = []

    for host in hosts:
        expected_conn = "winrm" if package.operating_system == "windows" else "ssh"
        if host.connection_type != expected_conn:
            excluded.append(
                (host, f"Incompatible connection type '{host.connection_type}' for {package.operating_system}")
            )
            continue
        if host.operating_system:
            os_lower = host.operating_system.lower()
            if package.operating_system == "windows" and "win" not in os_lower:
                excluded.append((host, f"Host OS '{host.operating_system}' is not Windows"))
                continue
            if package.operating_system == "linux" and "win" in os_lower:
                excluded.append((host, f"Host OS '{host.operating_system}' is not Linux"))
                continue
        compatible.append(host)

    return compatible, excluded


def extract_domain(url: str) -> str:
    from urllib.parse import urlparse

    parsed = urlparse(url.strip())
    if parsed.scheme not in {"https", "http"} or not parsed.netloc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid source URL: must be http:// or https:// with a valid domain",
        )
    return parsed.netloc.lower()


async def download_and_cache_package(
    package: SoftwarePackage,
    source_url: str,
    verify_tls: bool = True,
    expected_sha256: str | None = None,
) -> Tuple[str, int, str]:
    """Stream-download a package from an approved external/internal URL into the local cache."""
    import httpx

    safe_name = sanitize_filename(Path(source_url.split("?")[0]).name or f"{package.name}.{package.package_type}")
    pkg_dir = validate_storage_path(SOFTWARE_STORAGE_ROOT / str(package.id))
    pkg_dir.mkdir(parents=True, exist_ok=True)
    dest_path = validate_storage_path(pkg_dir / safe_name)

    sha256 = hashlib.sha256()
    total_bytes = 0

    try:
        async with httpx.AsyncClient(verify=verify_tls, follow_redirects=True, timeout=120.0) as client:
            async with client.stream("GET", source_url) as resp:
                resp.raise_for_status()
                with open(dest_path, "wb") as out_file:
                    async for chunk in resp.aiter_bytes(CHUNK_SIZE):
                        total_bytes += len(chunk)
                        if total_bytes > MAX_PACKAGE_BYTES:
                            raise HTTPException(
                                status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
                                detail="Downloaded package exceeds 2 GB limit",
                            )
                        sha256.update(chunk)
                        out_file.write(chunk)
    except HTTPException:
        dest_path.unlink(missing_ok=True)
        raise
    except Exception as exc:
        dest_path.unlink(missing_ok=True)
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=f"Failed to download package from approved source: {redact_secrets(str(exc))}",
        )

    digest = sha256.hexdigest()
    if expected_sha256 and digest.lower() != expected_sha256.lower():
        dest_path.unlink(missing_ok=True)
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="SHA-256 checksum mismatch on downloaded package",
        )

    rel_path = str(dest_path.relative_to(SOFTWARE_STORAGE_ROOT.resolve()))
    return rel_path, total_bytes, digest
