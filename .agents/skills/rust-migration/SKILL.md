---
name: rust-migration
description: Rust (Axum + Tokio + SQLx + russh) migration-readiness reference for NexusOps. Use when reviewing API contracts or planning FastAPI-to-Rust porting. Do not start Rust migration unless explicitly requested.
---
# NexusOps Rust Migration Readiness
- **Reference:** `docs/RUST_MIGRATION_READINESS.md`.
- **Target Stack:** `axum` + `tokio` (HTTP/WS), `sqlx` (SQLite), `russh` + `russh-sftp` (SSH/SFTP), `jsonwebtoken` + `argon2`.
- **Rule:** Preserve existing REST/WebSocket contracts and SQLite schema.
