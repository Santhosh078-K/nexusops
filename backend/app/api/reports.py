from datetime import datetime
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import Response, StreamingResponse
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.deps import require_viewer
from app.models.models import AuditLog, Job, Playbook, User
from app.services.report_service import (
    generate_execution_pdf,
    generate_summary_pdf,
    query_execution_jobs,
    stream_executions_csv,
)

router = APIRouter(prefix="/api/reports", tags=["Reports & Export"])


def _log_report_audit(db: Session, user_id: int, action: str, target: str, details: str) -> None:
    db.add(AuditLog(user_id=user_id, action=action, target=target, details=details))
    db.commit()


@router.get("/executions")
def list_execution_reports(
    start_date: Optional[datetime] = Query(default=None),
    end_date: Optional[datetime] = Query(default=None),
    playbook_id: Optional[int] = Query(default=None),
    status: Optional[str] = Query(default=None),
    host: Optional[str] = Query(default=None),
    initiated_by: Optional[int] = Query(default=None),
    db: Session = Depends(get_db),
    current_user: User = Depends(require_viewer),
):
    jobs = query_execution_jobs(
        db,
        current_user,
        start_date=start_date,
        end_date=end_date,
        playbook_id=playbook_id,
        status=status,
        host=host,
        initiated_by=initiated_by,
    ).limit(200).all()

    total_runs = len(jobs)
    successful_runs = sum(1 for j in jobs if j.status in {"completed", "success"})
    failed_runs = sum(1 for j in jobs if j.status == "failed")
    durations = [j.execution_duration for j in jobs if j.execution_duration is not None]
    avg_duration = round(sum(durations) / len(durations), 2) if durations else 0.0
    success_rate = round((successful_runs / total_runs) * 100, 1) if total_runs else 0.0

    items = []
    for j in jobs:
        pb = db.query(Playbook).filter(Playbook.id == j.playbook_id).first() if j.playbook_id else None
        initiator = db.query(User).filter(User.id == j.started_by).first() if j.started_by else None
        items.append(
            {
                "id": j.id,
                "job_name": j.job_name,
                "playbook_id": j.playbook_id,
                "playbook_name": pb.name if pb else j.job_name,
                "status": j.status,
                "target_hosts": j.target_hosts or "all",
                "initiated_by": initiator.username if initiator else "system",
                "started_at": j.started_at.isoformat() if j.started_at else None,
                "completed_at": j.completed_at.isoformat() if j.completed_at else None,
                "execution_duration": j.execution_duration,
            }
        )

    return {
        "summary": {
            "total_runs": total_runs,
            "successful_runs": successful_runs,
            "failed_runs": failed_runs,
            "avg_duration": avg_duration,
            "success_rate": success_rate,
        },
        "items": items,
    }


@router.get("/executions/export/csv")
def export_executions_csv(
    start_date: Optional[datetime] = Query(default=None),
    end_date: Optional[datetime] = Query(default=None),
    playbook_id: Optional[int] = Query(default=None),
    status: Optional[str] = Query(default=None),
    host: Optional[str] = Query(default=None),
    initiated_by: Optional[int] = Query(default=None),
    failed_only: bool = Query(default=False),
    db: Session = Depends(get_db),
    current_user: User = Depends(require_viewer),
):
    _log_report_audit(
        db,
        current_user.id,
        "REPORT_EXPORTED_CSV",
        "executions",
        f"status={status or 'all'}, failed_only={failed_only}",
    )
    gen = stream_executions_csv(
        db,
        current_user,
        start_date=start_date,
        end_date=end_date,
        playbook_id=playbook_id,
        status=status,
        host=host,
        initiated_by=initiated_by,
        failed_only=failed_only,
    )
    return StreamingResponse(
        gen,
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": 'attachment; filename="nexusops_executions.csv"'},
    )


@router.get("/executions/export/pdf")
def export_summary_pdf(
    start_date: Optional[datetime] = Query(default=None),
    end_date: Optional[datetime] = Query(default=None),
    playbook_id: Optional[int] = Query(default=None),
    status: Optional[str] = Query(default=None),
    host: Optional[str] = Query(default=None),
    initiated_by: Optional[int] = Query(default=None),
    db: Session = Depends(get_db),
    current_user: User = Depends(require_viewer),
):
    jobs = query_execution_jobs(
        db,
        current_user,
        start_date=start_date,
        end_date=end_date,
        playbook_id=playbook_id,
        status=status,
        host=host,
        initiated_by=initiated_by,
    ).limit(500).all()

    pdf_bytes = generate_summary_pdf(db, jobs)
    _log_report_audit(
        db,
        current_user.id,
        "REPORT_EXPORTED_SUMMARY_PDF",
        "executions",
        f"count={len(jobs)}, status={status or 'all'}",
    )
    return Response(
        content=pdf_bytes,
        media_type="application/pdf",
        headers={"Content-Disposition": 'attachment; filename="nexusops_executions_summary.pdf"'},
    )


@router.get("/executions/{execution_id}/pdf")
def export_single_execution_pdf(
    execution_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_viewer),
):
    job = db.query(Job).filter(Job.id == execution_id).first()
    if not job:
        raise HTTPException(status_code=404, detail="Execution record not found")
    if current_user.role == "operator" and job.started_by != current_user.id:
        raise HTTPException(status_code=403, detail="Not authorized to export this execution report")

    pdf_bytes = generate_execution_pdf(db, job)
    _log_report_audit(db, current_user.id, "REPORT_EXPORTED_PDF", f"execution:{execution_id}", "Single execution PDF")
    return Response(
        content=pdf_bytes,
        media_type="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="nexusops_execution_{execution_id}.pdf"'},
    )
