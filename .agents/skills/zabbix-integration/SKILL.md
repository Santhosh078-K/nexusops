---
name: zabbix-integration
description: Zabbix JSON-RPC monitoring and alert-to-automation workflow for NexusOps. Use when modifying Zabbix config, host sync, problems, or remediation. Do not auto-execute destructive playbooks.
---
# NexusOps Zabbix Integration
- **Service & API:** `backend/app/services/zabbix_service.py` and `backend/app/api/zabbix.py`.
- **Security:** Encrypt Zabbix API tokens with `encrypt_secret()`, require `confirmed=True` for remediation, and prevent duplicate remediation jobs per `event_id`.
