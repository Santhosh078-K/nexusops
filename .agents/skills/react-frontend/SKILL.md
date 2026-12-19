---
name: react-frontend
description: React 19 + TypeScript + Vite + Tailwind CSS conventions for NexusOps. Use when building or editing frontend pages, hooks, or API clients. Do not use for backend Python changes.
---
# NexusOps React Frontend
- **Entry:** `frontend/src/App.tsx` and `frontend/src/layouts/AppLayout.tsx`.
- **API Client:** `frontend/src/services/api.ts` (uses `getToken()` Bearer auth).
- **Components:** Reuse `frontend/src/components/ui.tsx` (`StatCard`, `OSIcon`, `HostStatusBadge`, `JobStatusBadge`, `LoadingState`, `EmptyState`, `ErrorState`).
- **Verification:** Always run `npx tsc --noEmit && npm run build`.
