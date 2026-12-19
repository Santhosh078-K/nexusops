---
name: windows-winrm
description: Windows WinRM onboarding, software deployment, and PowerShell execution for NexusOps. Use when working on Windows hosts. Do not mix with Linux SSH workflows.
---
# NexusOps Windows WinRM
- **Auth & Execution:** `verify_winrm_auth()` in `onboarding_service.py` and `execute_winrm_powershell()` in `terminal.py`.
- **Security:** Never pass `ansible_password` in CLI process arguments; use a temporary `0600` JSON extra-vars file cleaned up in `finally:`. Default `verify_tls=True`.
