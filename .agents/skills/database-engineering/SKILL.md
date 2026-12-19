---
name: database-engineering
description: SQLite + SQLAlchemy 2.0 + Alembic migration conventions for NexusOps. Use when adding tables, columns, or indexes. Do not use PostgreSQL or MySQL.
---
# NexusOps Database Engineering
- **DB:** `backend/data/nexusops.db` with `PRAGMA foreign_keys=ON` and WAL mode.
- **Migrations:** Always name foreign-key constraints in SQLite batch mode (`op.batch_alter_table`) and provide `server_default` for new `NOT NULL` columns.
- **Verify:** Run `.venv/bin/alembic upgrade head`.
