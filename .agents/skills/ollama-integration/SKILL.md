---
name: ollama-integration
description: Local Ollama AI integration for playbook generation and troubleshooting in NexusOps. Use when working on AI Assistant features. Never send data to external cloud AI APIs.
---
# NexusOps Local Ollama Integration
- **Service & API:** `backend/app/services/ollama_service.py` and `backend/app/api/onboarding_ai.py`.
- **Security:** Redact secrets with `redact_secrets()` before sending prompts to Ollama, validate generated YAML with `validate_generated_playbook_yaml()`, and never auto-execute AI-generated playbooks.
