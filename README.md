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

## Default Credentials

On first startup, NEXUSOPS seeds an initial administrator account:

- **Username:** `admin`
- **Password:** `admin`

> **Important:** Change the default password and `SECRET_KEY` in `backend/.env` before deploying to a production LAN.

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
