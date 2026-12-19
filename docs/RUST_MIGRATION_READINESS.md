# NexusOps — Rust Migration-Readiness Report

## 1. Current Python/FastAPI Remote Access Architecture
- **REST & WebSocket:** FastAPI (`app/api/terminal.py`)
- **SSH & SFTP Transport:** `asyncssh` (`PinnedHostKeyClient` with SHA-256 handshake pinning)
- **Database:** SQLite + SQLAlchemy 2.0 + Alembic (`ssh_host_fingerprints`, `remote_terminal_sessions`, `connection_profiles`)
- **Auth & RBAC:** JWT Bearer (`python-jose` + `argon2-cffi`) + DB-backed atomic single-use WebSocket tickets (`ws_ticket_hash`, `ws_ticket_expires_at`)

## 2. API & WebSocket Contracts to Preserve
- `GET /api/terminal/hosts`
- `GET /api/terminal/hosts/{host_id}/fingerprint/inspect?port=22`
- `POST /api/terminal/hosts/{host_id}/fingerprint/approve` (requires `expected_fingerprint`, `confirmed=True`, optional `rotate=True`)
- `POST /api/terminal/sessions` → returns `{ session_uuid, ws_ticket, host_id }`
- `WS /ws/terminal/{session_uuid}?ticket=...` (validates `Origin` header, consumes single-use ticket atomically)
- `GET/POST /api/terminal/profiles`
- `GET /api/terminal/sftp/{host_id}/list`, `POST /mkdir`, `POST /delete`
- `POST /api/terminal/tunnels/validate`

## 3. Rust Target Stack Mapping
| Python / FastAPI Component | Rust Equivalent |
| :--- | :--- |
| `fastapi` + `uvicorn` | `axum` + `tokio` |
| `sqlalchemy` + `alembic` | `sqlx` (SQLite) + `sqlx migrate` |
| `asyncssh` | `russh` + `russh-sftp` |
| `python-jose` + `argon2-cffi` | `jsonwebtoken` + `argon2` |
| `cryptography.fernet` | `aes-gcm` or `chacha20poly1305` |
| `pydantic` | `serde` + `validator` |

## 4. Phased FastAPI-to-Rust Migration Plan
1. **Phase R1:** Stand up `axum` + `sqlx` against the existing `nexusops.db` schema.
2. **Phase R2:** Port JWT auth, RBAC middleware, and atomic WS ticket consumption.
3. **Phase R3:** Port `PinnedHostKeyClient` and WebSocket terminal proxy using `russh`.
4. **Phase R4:** Port SFTP, Ansible runner/process spawning, and Zabbix/Ollama HTTP clients.
