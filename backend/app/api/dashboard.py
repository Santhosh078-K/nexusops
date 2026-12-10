from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.deps import require_viewer
from app.models.models import InventoryHost, Job, Playbook, User
from app.schemas.schemas import DashboardStats

router = APIRouter(prefix="/api/dashboard", tags=["Dashboard"])


@router.get("/stats", response_model=DashboardStats)
def get_dashboard_stats(
    db: Session = Depends(get_db),
    _: User = Depends(require_viewer),
):
    total_hosts = db.query(InventoryHost).count()
    online_hosts = db.query(InventoryHost).filter(InventoryHost.status == "online").count()
    offline_hosts = db.query(InventoryHost).filter(InventoryHost.status == "offline").count()
    unknown_hosts = db.query(InventoryHost).filter(InventoryHost.status == "unknown").count()

    windows_hosts = (
        db.query(InventoryHost)
        .filter(InventoryHost.connection_type == "winrm")
        .count()
    )
    linux_hosts = (
        db.query(InventoryHost)
        .filter(InventoryHost.connection_type == "ssh")
        .count()
    )

    active_jobs = db.query(Job).filter(Job.status.in_(["queued", "running"])).count()
    successful_jobs = db.query(Job).filter(Job.status == "completed").count()
    failed_jobs = db.query(Job).filter(Job.status == "failed").count()
    total_playbooks = db.query(Playbook).count()

    recent_jobs = db.query(Job).order_by(Job.id.desc()).limit(10).all()

    return DashboardStats(
        total_hosts=total_hosts,
        online_hosts=online_hosts,
        offline_hosts=offline_hosts,
        unknown_hosts=unknown_hosts,
        windows_hosts=windows_hosts,
        linux_hosts=linux_hosts,
        active_jobs=active_jobs,
        successful_jobs=successful_jobs,
        failed_jobs=failed_jobs,
        total_playbooks=total_playbooks,
        recent_jobs=recent_jobs,
    )
