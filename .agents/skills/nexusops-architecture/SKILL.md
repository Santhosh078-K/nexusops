---
name: nexusops-architecture
description: System architecture guide for NexusOps (FastAPI + SQLite + React + Ansible + AsyncSSH). Use when designing cross-cutting changes or onboarding to the repo. Do not use for single-file CSS tweaks.
---
# NexusOps Architecture
- **Backend:** `backend/app/main.py`, `backend/app/api/`, `backend/app/services/`, `backend/app/models/models.py`, `backend/data/nexusops.db` (SQLite + Alembic).
- **Frontend:** `frontend/src/App.tsx`, `frontend/src/layouts/AppLayout.tsx`, `frontend/src/services/api.ts`.
- **Workflow:** Inspect existing routers/models first -> reuse `deps.py` RBAC and `AuditLog` -> run `pytest` and `npm run build`.
