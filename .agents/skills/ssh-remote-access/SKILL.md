---
name: ssh-remote-access
description: AsyncSSH browser terminal, host-key pinning, and WebSocket ticket security for NexusOps. Use when working on Remote Terminal, SSH profiles, or tunnels. Do not use for Windows WinRM.
---
# NexusOps SSH Remote Access
- **Service & API:** `backend/app/services/terminal_service.py` and `backend/app/api/terminal.py`.
- **Host-Key Pinning:** Always use `PinnedHostKeyClient(expected_fingerprint)` during `asyncssh.connect`; never use `known_hosts=None` without handshake pinning.
- **Tickets:** Use DB-backed atomic single-use `ws_ticket_hash` (`consume_ws_ticket_db`); never put JWTs in WebSocket URLs.
