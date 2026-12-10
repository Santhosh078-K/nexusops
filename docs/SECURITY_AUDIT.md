# NEXUSOPS — Complete Security Audit (`docs/SECURITY_AUDIT.md`)

## Audit Scope
Full-stack review of `backend/app/` (FastAPI, SQLAlchemy 2.0, SQLite, `ansible-runner`), `frontend/src/` (React + TypeScript + Vite), `.gitignore`, and deployment configuration.

## Findings

| ID | Vulnerability Description | Severity | Affected File & Function | Exploitation Scenario | Recommended Remediation | Status |
|---|---|---|---|---|---|---|
| AUD-01 | Role name mismatch (`"admin"` vs `"administrator"`) | High | `backend/app/api/inventory.py` (`commit_inventory_import`) | An `administrator` attempting `deactivate_missing=True` is blocked with 403, while a hypothetical `"admin"` role would bypass. | Compare against `"administrator"` and use centralized `require_admin` / role constants. | Fixed |
| AUD-02 | Missing login rate limiting & account lockout | High | `backend/app/api/auth.py` (`login`) | Attacker can brute-force user passwords without throttling or temporary lockout. | Add per-username/IP failed-attempt tracking with temporary lockout (429 Too Many Requests). | Fixed |
| AUD-03 | Hardcoded `SECRET_KEY` fallback in production | High | `backend/app/core/config.py` (`Settings`) | If `APP_ENV=production` is deployed without setting `SECRET_KEY`, JWTs are signed with a known public default. | Fail startup in `production` if `SECRET_KEY` is default or `< 32` chars; validate `iss` claim in JWTs. | Fixed |
| AUD-04 | Connectivity job IDOR & missing cancellation/recovery | Medium | `backend/app/api/inventory.py`, `backend/app/workers/connectivity_worker.py` | Any viewer could query another user's job; crashed worker jobs remain `running` forever. | Enforce job ownership/administrator check, add `POST /connectivity-jobs/{id}/cancel`, atomic claiming, and stale-job recovery. | Fixed |
| AUD-05 | Frontend uses synchronous connectivity endpoint | Medium | `frontend/src/inventory/InventoryPage.tsx`, `HostDetailView.tsx` | Long-running Ansible checks block HTTP requests until timeout. | Switch frontend to `test-connectivity-async` + polling `connectivity-jobs/{id}`. | Fixed |
| AUD-06 | Arbitrary File Read / Path Traversal | Critical | `backend/app/services/inventory_importer.py` (`load_ini_content`) | Server-side path traversal or symlink escape. | Canonicalize paths, restrict to `ALLOWED_INVENTORY_DIRS`, enforce size limit. | Fixed (Phase 2.1) |
| AUD-07 | Ansible Inventory Injection | Critical | `backend/app/services/connectivity.py` (`_build_structured_inventory`) | Newlines/vars in hostname or IP inject Ansible config. | Strict regex/IP/port validation + structured JSON inventory. | Fixed (Phase 2.1) |
| AUD-08 | Disabled SSH Host Key Verification | High | `backend/app/services/connectivity.py` (`test_host_connectivity`) | MITM on SSH connections. | `ANSIBLE_HOST_KEY_CHECKING=True` by default + managed `known_hosts`. | Fixed (Phase 2.1) |
| AUD-09 | SQLite WAL/SHM tracked in Git | Medium | `.gitignore`, `backend/data/` | Runtime DB state committed to repo. | Untracked WAL/SHM, updated `.gitignore`, `chmod 600` on DB. | Fixed (Phase 2.1) |
| AUD-10 | WebSocket authentication | N/A | `backend/app/websocket/` | No WebSocket endpoints exist yet. | Enforce JWT + role/ownership auth when WebSockets are added in Phase 3. | Accepted Risk (N/A) |
