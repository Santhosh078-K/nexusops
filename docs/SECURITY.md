# NEXUSOPS Security Architecture & Remediation Report (Phase 2.1)

## Identified Vulnerabilities & Implemented Fixes

| ID | Vulnerability | Root Cause | Fix Implemented | Status |
|---|---|---|---|---|
| A | Arbitrary File Read / Path Traversal | `load_ini_content` accepted arbitrary server paths without canonicalization or directory allowlisting. | Canonicalized paths with `Path.resolve(strict=True)`, blocked `..` and symlink escapes, restricted to `ALLOWED_INVENTORY_DIRS`, enforced `MAX_INVENTORY_FILE_BYTES` (1 MB), and returned generic errors. | FIXED AND TESTED |
| B | Ansible Inventory Injection | `_build_runner_inventory` used raw string interpolation for hostnames and variables. | Added strict regex/IP/port/connection-type validation, allowlisted `APPROVED_HOST_VARS`, and switched to structured JSON inventory (`hosts.json`). | FIXED AND TESTED |
| C | Disabled SSH Host Key Verification | `ANSIBLE_HOST_KEY_CHECKING=False` was hardcoded. | Enabled `ANSIBLE_HOST_KEY_CHECKING=True` by default, configured managed `ANSIBLE_KNOWN_HOSTS_FILE` with `StrictHostKeyChecking=yes`, and added `host_key_error` classification. | FIXED AND TESTED |
| D | Credential & Secret Exposure | Potential leakage of `ansible_password`, `ansible_ssh_pass`, or key paths in DB/API/temp files. | Stripped sensitive keys in `sanitize_vars()`, enforced `0o700`/`0o600` permissions on temp runner dirs/files, and excluded secret files in `.gitignore`. | FIXED AND TESTED |
| E | SQLite & Repo Exposure | WAL/SHM files were tracked in Git; DB permissions were default. | Untracked `nexusops.db-wal` and `nexusops.db-shm`, expanded `.gitignore` for `*.db*`, `.env*`, and keys, and set `chmod 600` on `nexusops.db`. | FIXED AND TESTED |
| F | Synchronous Ansible Execution | Connectivity tests blocked FastAPI request threads. | Added `ConnectivityJob` table, background worker (`connectivity_worker.py`), duplicate-job guard, and async endpoints (`/test-connectivity-async`, `/connectivity-jobs/{id}`). | FIXED AND TESTED |
| G | Unsafe Inventory Synchronization | No visibility into missing hosts or change history. | Added `removal_candidates` in import preview, `is_active` soft-deletion (admin-only `deactivate_missing`), and `InventoryChangeLog` audit records. | FIXED AND TESTED |

## Security Configuration
- `ALLOWED_INVENTORY_DIRS`: Comma-separated approved directories for server-side INI imports.
- `ANSIBLE_HOST_KEY_CHECKING`: `True` (default).
- `ANSIBLE_KNOWN_HOSTS_FILE`: `./data/ssh_known_hosts` (managed `known_hosts` file).
- `MAX_INVENTORY_FILE_BYTES`: `1048576` (1 MB).
