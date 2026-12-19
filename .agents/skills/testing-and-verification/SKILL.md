---
name: testing-and-verification
description: Pytest and TypeScript/Vite verification workflow for NexusOps. Use before declaring any task complete. Never run automated tests against real company hosts.
---
# NexusOps Testing & Verification
- **Backend:** `cd nexusops/backend && .venv/bin/pytest tests/test_<module>.py -v` (use mocked SSH/WinRM/Zabbix/Ollama).
- **Frontend:** `cd nexusops/frontend && npx tsc --noEmit && npm run build`.
- **Migrations:** `.venv/bin/alembic upgrade head`.
