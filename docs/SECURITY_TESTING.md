# NEXUSOPS Security Testing Guide

## Run All Backend Security & Functional Tests

```bash
cd nexusops/backend
.venv/bin/pytest -v
```

## Run Phase 2.1 Security Tests Only

```bash
cd nexusops/backend
.venv/bin/pytest tests/test_phase2_1_security.py -v
```

## Verify Database Migrations

```bash
cd nexusops/backend
.venv/bin/alembic upgrade head
```

## Verify Frontend TypeScript & Production Build

```bash
cd nexusops/frontend
npx tsc --noEmit && npm run build
```
