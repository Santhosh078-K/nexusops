# NEXUSOPS — Centralized IT Infrastructure Automation Platform

> **One Interface. Every Server. Complete Control.**

NEXUSOPS is a self-hosted web-based Ansible management platform built with **React + TypeScript + Tailwind CSS** on the frontend and **FastAPI + SQLAlchemy 2.0 + SQLite** on the backend, integrating with an existing Ubuntu Ansible control node.

---

## Tech Stack

- **Frontend:** React, TypeScript, Vite, Tailwind CSS, Lucide Icons, Recharts
- **Backend:** Python, FastAPI, Pydantic, SQLAlchemy 2.0, Alembic
- **Database:** SQLite (`backend/data/nexusops.db`, WAL mode + foreign keys enabled)
- **Automation:** Ansible Core, `ansible-runner`

---

## Prerequisites

- Ubuntu Linux control node with **Ansible Core** installed
- **Python 3.11+** (tested on Python 3.14.4)
- **Node.js 20+** and **npm**

---

## Quick Start (Local Development)

### 1. Backend Setup

```bash
cd nexusops/backend

# Create and activate virtual environment
python3 -m venv .venv
source .venv/bin/activate

# Install dependencies
pip install -r requirements.txt

# Copy environment configuration
cp .env.example .env

# Run database migrations
alembic upgrade head

# Start the FastAPI server
uvicorn app.main:app --reload --host 0.0.0.0 --port 8001
```

The backend API will be available at `http://localhost:8001` (API docs at `http://localhost:8001/docs`).

### 2. Frontend Setup

```bash
cd nexusops/frontend

# Install dependencies
npm install

# Start the Vite dev server
npm run dev
```

The web UI will be available at `http://localhost:5173`.

---

## Administrator Bootstrap

On first startup (when no users exist), NEXUSOPS creates the initial `admin` account using `NEXUSOPS_BOOTSTRAP_ADMIN_PASSWORD` from the environment, or generates a one-time random bootstrap password if unset. No static default password is used.

> **Important:** Set a strong `SECRET_KEY` (>= 32 random chars) and `APP_ENV=production` in `backend/.env` before deploying to a production LAN.

---

## Running Tests

### Backend Tests

```bash
cd nexusops/backend
.venv/bin/pytest -v
```

### Frontend Type-Check & Production Build

```bash
cd nexusops/frontend
npx tsc --noEmit && npm run build
```

---

## SQLite Backup & Restore

```bash
# Backup
sqlite3 nexusops/backend/data/nexusops.db ".backup 'nexusops_backup.db'"

# Restore
cp nexusops_backup.db nexusops/backend/data/nexusops.db
```

---

## Phase 2: Inventory Management

- **INI Import (Non-Destructive):** Use **Inventory → Import Inventory** in the web UI (or `POST /api/inventory/import/preview` and `POST /api/inventory/import/commit`) to parse Linux/Windows groups and host variables from an Ansible INI file or pasted INI content. Original inventory files on disk are never modified, and sensitive variables (`ansible_password`, `ansible_ssh_pass`, private key paths) are stripped before persistence.
- **Connectivity Testing:** Click **Test** on any host row or **Test SSH/WinRM Connectivity** on a host detail page (`POST /api/inventory/hosts/{id}/test-connectivity`). Runs `ansible-runner` (`ping` for SSH, `win_ping` for WinRM, plus `setup` fact gathering when online) and records status, error classification, and check history in SQLite.

---

## Phase 3: Playbook Management

- **Playbook Library & Discovery:** Discovers `.yml`/`.yaml` playbooks recursively under `ANSIBLE_PLAYBOOK_ROOT` (`GET /api/playbooks`). All paths are resolved server-side; path traversal (`..`) and symlink escapes are blocked.
- **YAML Editor & Two-Stage Validation:**
  - **Stage A (`POST /api/playbooks/{id}/validate`):** Safe YAML parsing (`yaml.safe_load`) and Ansible play structure verification.
  - **Stage B (`POST /api/playbooks/{id}/syntax-check`):** Runs `ansible-playbook --syntax-check` without `shell=True` and redacts secrets from output.
- **Execution Wizard (`POST /api/playbooks/{id}/execute`):** Operators and Administrators can execute approved playbooks against validated SQLite inventory hosts/groups with `check_mode`, `forks` (1–50), structured `extra_vars`, and explicit confirmation.
- **RBAC:** Administrators can create/edit/delete playbooks; Operators can view/validate/execute; Viewers are read-only.

---

## Phase 4: Software Deployment Management

### 1. Software Repository Setup
- Uploaded packages (`.msi`, `.exe`, `.deb`) are streamed in 1 MB chunks to `nexusops/backend/data/software_repo/<package_id>/` (outside any public frontend directory) with automatic SHA-256 checksum calculation.
- Configure `SOFTWARE_REPO_URL` in `backend/.env` to point to your internal Nginx repository (e.g., `http://repo.company.lan/repository`).

### 2. Windows Deployment Requirements
- Managed Windows hosts must be configured for **WinRM** (`winrm` connection type in Inventory).
- **MSI packages** use `ansible.windows.win_package` with `/qn /norestart` by default.
- **EXE packages** require an Administrator to define and explicitly approve (`args_approved=true`) package-specific silent installation arguments before deployment.

### 3. Linux Deployment Requirements
- Managed Linux hosts must be configured for **SSH** (`ssh` connection type in Inventory) with `sudo`/`become` privileges.
- **DEB packages** are installed using `ansible.builtin.apt` and verified via `dpkg-query`.

### 4. Offline Package Distribution
- Managed machines do not require internet access. Packages are downloaded from `SOFTWARE_REPO_URL` over the private LAN, verified against their stored **SHA-256** checksum before installation, and temporary installer files are cleaned up after execution.

### 5. Security & Troubleshooting
- Uploaded executables are never executed on the NexusOps control node.
- Path traversal, symlink escapes, and unapproved EXE silent arguments are blocked at the API layer.
- If a deployment fails on specific hosts, use **Retry Failed** in the **Deployment Job Centre** to re-run only the failed hosts.

---

## Phase 2.1: Unified Remote Access Client (SSH, SFTP, Tunnels & Windows RDP)

- **SSH Client Manager:** Saved SSH connection profiles linked to inventory hosts with `MultiFernet` encrypted credentials (`CREDENTIAL_ENCRYPTION_KEY`), fail-closed authentication (never silently falling back to the global control-node key), out-of-band SHA-256 host-key verification and explicit rotation, ownership enforcement, favourites, and recents.
- **Multi-Tab SSH Terminal:** Independent `xterm.js` tabs over authenticated WebSockets (`Origin` allowlist + atomic single-use DB-backed tickets), live resize, themes, font size controls, copy/paste (`Ctrl+Shift+C`/`Ctrl+Shift+V`), reconnect, fullscreen, duration tracking, and session history.
- **Dual-Pane SFTP File Manager:** Local staging/drag-drop upload queue (`XMLHttpRequest` progress, cancel, retry), remote directory browsing, download, mkdir, rename, chmod, confirmed delete, strict POSIX path validation, and persisted `SftpTransferLog` history.
- **SSH Port Forwarding:** Saved `SshTunnelProfile` CRUD for real AsyncSSH local (`-L`), remote (`-R`), and dynamic SOCKS5 (`-D`) tunnels bound strictly to loopback (`127.0.0.1`/`localhost`) with optional `SSH_TUNNEL_ALLOWED_TARGETS` allowlist and clean shutdown teardown.
- **Windows Remote Desktop (RDP):** Official Apache Guacamole `guacamole-auth-json` integration (`AES-128-CBC` + `HMAC-SHA256`), profile CRUD, NLA & strict cert defaults, multi-session HTML5 iframe viewer tabs, and `RdpSession` auditing. Fails cleanly with HTTP `503`/`502` when Guacamole is unconfigured or unreachable.
- **Offline Deployment Guide:** See [docs/OFFLINE_RDP_GUACAMOLE.md](docs/OFFLINE_RDP_GUACAMOLE.md) for offline Docker image transfer, Nginx TLS reverse proxy setup, `GUACAMOLE_JSON_SECRET_KEY`, and `CREDENTIAL_ENCRYPTION_KEY` rotation/recovery.
