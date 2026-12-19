---
name: ansible-automation
description: Ansible Core 2.20 and ansible-runner integration for NexusOps. Use when creating playbooks, running jobs, or managing inventories. Do not use for raw shell execution outside approved playbooks.
---
# NexusOps Ansible Automation
- **Playbooks:** Stored in `ansible/playbooks/` (e.g., `audits/`, `software/`). Always use `hosts: "{{ target_hosts | default('all') }}"` so `--syntax-check` passes.
- **Execution:** `backend/app/workers/playbook_worker.py` and `deployment_worker.py` via `ansible_runner.run`.
- **Safety:** Never execute arbitrary shell commands from browser input; only approved playbooks.
