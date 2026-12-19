---
name: fastapi-backend
description: FastAPI, Pydantic v2, and RBAC conventions for NexusOps backend. Use when creating or updating REST/WebSocket endpoints. Do not use for frontend React components.
---
# NexusOps FastAPI Backend
- **Routers:** `backend/app/api/` registered in `backend/app/main.py`.
- **Auth & RBAC:** Use `require_admin`, `require_operator`, `require_viewer` from `app/core/deps.py`.
- **Security:** Validate inputs with Pydantic, redact secrets via `redact_secrets()`, and log actions to `AuditLog`.
