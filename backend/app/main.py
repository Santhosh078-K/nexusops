from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api import ai_command_center, auth, dashboard, enterprise, inventory, jobs, onboarding_ai, playbooks, rdp, reports, software, terminal, users, vnc, zabbix
from app.core.config import get_settings
from app.core.database import SessionLocal
from app.core.init_db import init_db

settings = get_settings()


@asynccontextmanager
async def lifespan(app: FastAPI):
    settings.validate_production_secret()
    db = SessionLocal()
    try:
        init_db(db)
        from app.core.worker_id import get_worker_instance_id
        from app.services.terminal_service import recover_stale_remote_access_state
        from app.workers.connectivity_worker import recover_stale_jobs
        from app.workers.deployment_worker import recover_stale_deployments
        from app.workers.playbook_worker import recover_stale_playbook_jobs

        worker_owner = get_worker_instance_id()
        recover_stale_jobs(db, recover_all_inflight=True, worker_owner=worker_owner)
        recover_stale_playbook_jobs(db, recover_all_inflight=True, worker_owner=worker_owner)
        recover_stale_deployments(db, recover_all_inflight=True, worker_owner=worker_owner)
        from app.services.ai.builtins import seed_ai_command_center
        seed_ai_command_center(db)
        recover_stale_remote_access_state(db)
    finally:
        db.close()
    retry_task = None
    retry_stop = None
    try:
        from app.services.guacamole_service import (
            retry_pending_guacamole_revocations,
            start_revocation_retry_loop,
        )

        await retry_pending_guacamole_revocations(force=True)
        retry_task, retry_stop = start_revocation_retry_loop(interval_seconds=30.0)
    except Exception:
        pass
    try:
        yield
    finally:
        from app.services.guacamole_service import (
            clear_active_rdp_tokens,
            stop_revocation_retry_loop,
        )
        from app.services.terminal_service import (
            close_all_active_connections,
            close_all_active_tunnels_async,
        )
        from app.services.vnc_tunnel_service import close_all_vnc_ssh_tunnels

        await stop_revocation_retry_loop(retry_task, retry_stop)
        await close_all_vnc_ssh_tunnels()
        await close_all_active_tunnels_async()
        close_all_active_connections()
        clear_active_rdp_tokens()


app = FastAPI(
    title="NEXUSOPS API",
    description="Centralized IT Infrastructure Automation Platform",
    version="0.1.0",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins_list,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.middleware("http")
async def add_security_headers(request, call_next):
    response = await call_next(request)
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
    response.headers["Permissions-Policy"] = "geolocation=(), microphone=(), camera=()"
    return response

app.include_router(auth.router)
app.include_router(users.router)
app.include_router(dashboard.router)
app.include_router(inventory.router)
app.include_router(playbooks.router)
app.include_router(software.router)
app.include_router(reports.router)
app.include_router(jobs.router)
app.include_router(enterprise.router)
app.include_router(zabbix.router)
app.include_router(onboarding_ai.router)
app.include_router(ai_command_center.router)
app.include_router(terminal.router)
app.include_router(rdp.router)
app.include_router(vnc.router)


@app.get("/api/health")
def health_check():
    return {"status": "ok", "app": settings.APP_NAME}
