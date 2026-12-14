import csv
import io
from datetime import datetime, timezone
from typing import Generator, List, Optional

from reportlab.lib import colors
from reportlab.lib.pagesizes import A4, landscape
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle
from sqlalchemy.orm import Session

from app.models.models import Job, JobResult, Playbook, User
from app.services.software_service import redact_secrets


def query_execution_jobs(
    db: Session,
    current_user: User,
    start_date: Optional[datetime] = None,
    end_date: Optional[datetime] = None,
    playbook_id: Optional[int] = None,
    status: Optional[str] = None,
    host: Optional[str] = None,
    initiated_by: Optional[int] = None,
):
    q = db.query(Job)
    if current_user.role == "operator":
        q = q.filter(Job.started_by == current_user.id)
    elif initiated_by is not None:
        q = q.filter(Job.started_by == initiated_by)

    if start_date:
        q = q.filter(Job.started_at >= start_date)
    if end_date:
        q = q.filter(Job.started_at <= end_date)
    if playbook_id is not None:
        q = q.filter(Job.playbook_id == playbook_id)
    if status:
        q = q.filter(Job.status == status)
    if host:
        q = q.filter(Job.target_hosts.ilike(f"%{host}%"))

    return q.order_by(Job.id.desc())


def stream_executions_csv(
    db: Session,
    current_user: User,
    start_date: Optional[datetime] = None,
    end_date: Optional[datetime] = None,
    playbook_id: Optional[int] = None,
    status: Optional[str] = None,
    host: Optional[str] = None,
    initiated_by: Optional[int] = None,
    failed_only: bool = False,
) -> Generator[bytes, None, None]:
    """Stream UTF-8 CSV rows without loading all execution records into memory."""
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(
        [
            "Execution ID",
            "Playbook Name",
            "Playbook Path",
            "Execution Status",
            "Initiated By",
            "Start Time",
            "End Time",
            "Duration (s)",
            "Target Host",
            "Host Execution Status",
            "Error Summary",
        ]
    )
    yield ("\ufeff" + buf.getvalue()).encode("utf-8")
    buf.seek(0)
    buf.truncate(0)

    q = query_execution_jobs(
        db,
        current_user,
        start_date=start_date,
        end_date=end_date,
        playbook_id=playbook_id,
        status=status,
        host=host,
        initiated_by=initiated_by,
    )

    for job in q.yield_per(100):
        pb = db.query(Playbook).filter(Playbook.id == job.playbook_id).first() if job.playbook_id else None
        initiator = db.query(User).filter(User.id == job.started_by).first() if job.started_by else None
        pb_name = pb.name if pb else job.job_name
        pb_path = pb.file_path if pb else ""
        username = initiator.username if initiator else "system"

        results_q = db.query(JobResult).filter(JobResult.job_id == job.id)
        if failed_only:
            results_q = results_q.filter(JobResult.status.in_(["failed", "unreachable"]))
        results = results_q.all()

        if not results and not failed_only:
            writer.writerow(
                [
                    job.id,
                    pb_name,
                    pb_path,
                    job.status,
                    username,
                    job.started_at.isoformat() if job.started_at else "",
                    job.completed_at.isoformat() if job.completed_at else "",
                    f"{job.execution_duration:.2f}" if job.execution_duration is not None else "",
                    job.target_hosts or "",
                    job.status,
                    "",
                ]
            )
        else:
            for r in results:
                writer.writerow(
                    [
                        job.id,
                        pb_name,
                        pb_path,
                        job.status,
                        username,
                        job.started_at.isoformat() if job.started_at else "",
                        job.completed_at.isoformat() if job.completed_at else "",
                        f"{job.execution_duration:.2f}" if job.execution_duration is not None else "",
                        r.hostname,
                        r.status,
                        redact_secrets(r.error_message or ""),
                    ]
                )

        yield buf.getvalue().encode("utf-8")
        buf.seek(0)
        buf.truncate(0)


def _draw_header_footer(canvas, doc, title: str):
    canvas.saveState()
    canvas.setFont("Helvetica-Bold", 9)
    canvas.setFillColor(colors.HexColor("#1e293b"))
    canvas.drawString(15 * mm, doc.pagesize[1] - 12 * mm, f"NEXUSOPS / INFRA CORE — {title}")
    canvas.setFont("Helvetica", 8)
    canvas.setFillColor(colors.HexColor("#64748b"))
    canvas.drawRightString(
        doc.pagesize[0] - 15 * mm,
        doc.pagesize[1] - 12 * mm,
        f"Generated: {datetime.now(timezone.utc).strftime('%Y-%m-%d %H:%M UTC')}",
    )
    canvas.drawString(15 * mm, 10 * mm, "Confidential — Internal Infrastructure Automation Report")
    canvas.drawRightString(doc.pagesize[0] - 15 * mm, 10 * mm, f"Page {doc.page}")
    canvas.restoreState()


def generate_execution_pdf(db: Session, job: Job) -> bytes:
    buf = io.BytesIO()
    doc = SimpleDocTemplate(
        buf,
        pagesize=A4,
        topMargin=20 * mm,
        bottomMargin=18 * mm,
        leftMargin=15 * mm,
        rightMargin=15 * mm,
    )
    styles = getSampleStyleSheet()
    elements = []

    pb = db.query(Playbook).filter(Playbook.id == job.playbook_id).first() if job.playbook_id else None
    initiator = db.query(User).filter(User.id == job.started_by).first() if job.started_by else None
    results = db.query(JobResult).filter(JobResult.job_id == job.id).all()

    total_hosts = len(results)
    ok_hosts = sum(1 for r in results if r.status in {"ok", "changed", "success"})
    failed_hosts = sum(1 for r in results if r.status == "failed")
    unreachable_hosts = sum(1 for r in results if r.status == "unreachable")
    skipped_hosts = sum(1 for r in results if r.status == "skipped")
    success_pct = f"{(ok_hosts / total_hosts * 100):.1f}%" if total_hosts else "0.0%"

    elements.append(Paragraph(f"Playbook Execution Report — #{job.id}", styles["Title"]))
    elements.append(Spacer(1, 4 * mm))

    summary_data = [
        ["Playbook", pb.name if pb else job.job_name, "Status", job.status.upper()],
        ["Initiated By", initiator.username if initiator else "system", "Duration", f"{job.execution_duration:.2f}s" if job.execution_duration else "—"],
        ["Started At", job.started_at.strftime("%Y-%m-%d %H:%M:%S UTC") if job.started_at else "—", "Completed At", job.completed_at.strftime("%Y-%m-%d %H:%M:%S UTC") if job.completed_at else "—"],
        ["Total Hosts", str(total_hosts), "Success Rate", success_pct],
        ["Successful", str(ok_hosts), "Failed / Unreachable", f"{failed_hosts} / {unreachable_hosts}"],
    ]
    summary_table = Table(summary_data, colWidths=[32 * mm, 60 * mm, 35 * mm, 53 * mm])
    summary_table.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (0, -1), colors.HexColor("#f1f5f9")),
                ("BACKGROUND", (2, 0), (2, -1), colors.HexColor("#f1f5f9")),
                ("FONTNAME", (0, 0), (-1, -1), "Helvetica"),
                ("FONTSIZE", (0, 0), (-1, -1), 8),
                ("GRID", (0, 0), (-1, -1), 0.5, colors.HexColor("#cbd5e1")),
                ("PADDING", (0, 0), (-1, -1), 4),
            ]
        )
    )
    elements.append(summary_table)
    elements.append(Spacer(1, 6 * mm))

    elements.append(Paragraph("Host-by-Host Results", styles["Heading2"]))
    host_rows = [["Hostname", "Status", "Error Summary"]]
    if not results:
        host_rows.append(["No host results recorded", "—", "—"])
    else:
        for r in results:
            err = redact_secrets(r.error_message or "")[:120]
            host_rows.append([r.hostname, r.status, err or "None"])

    host_table = Table(host_rows, colWidths=[50 * mm, 30 * mm, 100 * mm], repeatRows=1)
    host_table.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#0f172a")),
                ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
                ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
                ("FONTSIZE", (0, 0), (-1, -1), 8),
                ("GRID", (0, 0), (-1, -1), 0.5, colors.HexColor("#cbd5e1")),
                ("PADDING", (0, 0), (-1, -1), 4),
            ]
        )
    )
    elements.append(host_table)

    doc.build(
        elements,
        onFirstPage=lambda c, d: _draw_header_footer(c, d, f"Execution #{job.id}"),
        onLaterPages=lambda c, d: _draw_header_footer(c, d, f"Execution #{job.id}"),
    )
    return buf.getvalue()


def generate_summary_pdf(db: Session, jobs: List[Job]) -> bytes:
    buf = io.BytesIO()
    doc = SimpleDocTemplate(
        buf,
        pagesize=landscape(A4),
        topMargin=20 * mm,
        bottomMargin=18 * mm,
        leftMargin=15 * mm,
        rightMargin=15 * mm,
    )
    styles = getSampleStyleSheet()
    elements = [Paragraph("Playbook Execution Summary Report", styles["Title"]), Spacer(1, 4 * mm)]

    rows = [["ID", "Job / Playbook", "Target Hosts", "Status", "Duration (s)", "Started At"]]
    if not jobs:
        rows.append(["—", "No matching execution records", "—", "—", "—", "—"])
    else:
        for j in jobs:
            rows.append(
                [
                    str(j.id),
                    j.job_name[:40],
                    (j.target_hosts or "all")[:35],
                    j.status,
                    f"{j.execution_duration:.2f}" if j.execution_duration is not None else "—",
                    j.started_at.strftime("%Y-%m-%d %H:%M") if j.started_at else "—",
                ]
            )

    table = Table(rows, colWidths=[18 * mm, 75 * mm, 65 * mm, 28 * mm, 28 * mm, 45 * mm], repeatRows=1)
    table.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#0f172a")),
                ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
                ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
                ("FONTSIZE", (0, 0), (-1, -1), 8),
                ("GRID", (0, 0), (-1, -1), 0.5, colors.HexColor("#cbd5e1")),
                ("PADDING", (0, 0), (-1, -1), 4),
            ]
        )
    )
    elements.append(table)

    doc.build(
        elements,
        onFirstPage=lambda c, d: _draw_header_footer(c, d, "Execution Summary"),
        onLaterPages=lambda c, d: _draw_header_footer(c, d, "Execution Summary"),
    )
    return buf.getvalue()
