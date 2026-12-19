---
name: feature-implementation
description: End-to-end feature implementation workflow for NexusOps. Use when adding new modules or extending existing APIs and React pages. Do not use for pure documentation edits.
---
# NexusOps Feature Implementation
1. Inspect `backend/app/models/models.py` and `backend/app/api/`.
2. Add SQLAlchemy 2.0 models + Alembic migration (`alembic revision --autogenerate` + `alembic upgrade head`).
3. Implement service layer + FastAPI router with `require_admin`/`require_operator`/`require_viewer` and `AuditLog`.
4. Wire React UI in `frontend/src/` and verify with `pytest` + `npx tsc --noEmit && npm run build`.
