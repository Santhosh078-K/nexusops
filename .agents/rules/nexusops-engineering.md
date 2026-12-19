# NexusOps Engineering Rules

1. **Inspect before modifying:** Read existing models, routers, and components before making changes.
2. **Follow existing architecture:** FastAPI + SQLite/Alembic + React/TypeScript/Tailwind + Ansible Core.
3. **No fake metrics:** Never hardcode or fabricate production host/job statistics.
4. **No hardcoded credentials:** Never commit passwords, tokens, or SSH private keys.
5. **Preserve API contracts:** Do not break existing REST/WebSocket endpoints.
6. **Verify before completion:** Run `pytest` and `npx tsc --noEmit && npm run build` after changes.
7. **Keep Ansible as automation engine:** Never execute raw shell commands from browser input.
8. **No premature Rust migration:** Do not start Rust migration unless explicitly requested.
9. **Offline LAN compatibility:** Never assume managed hosts have internet access.
