---
name: sftp-management
description: AsyncSSH SFTP file operations and path traversal protection for NexusOps. Use when modifying SFTP list, mkdir, rename, chmod, upload, or download. Do not use for local software repo uploads.
---
# NexusOps SFTP Management
- **Endpoints:** `backend/app/api/terminal.py` (`/api/terminal/sftp/{host_id}/...`).
- **Security:** Validate all remote paths with `_validate_remote_path()` (reject `..`), block deletion of protected system directories, require `confirmed=True` on delete, and log to `AuditLog`.
