---
name: security-audit
description: Security review, Fernet secret encryption, RBAC, and audit logging for NexusOps. Use when reviewing auth, secrets, or sensitive endpoints. Do not skip backend RBAC checks.
---
# NexusOps Security Audit
- **Secrets:** Fernet encryption in `backend/app/services/enterprise_service.py` (`SECRET_KEY` derived). Never return decrypted secrets in API responses.
- **Passwords & Keys:** Argon2 hashing; SSH keys in `backend/data/ssh_keys/` (`0600`, gitignored).
- **Redaction:** Always sanitize logs/outputs with `redact_secrets()`.
