import re
from datetime import datetime, timedelta, timezone
from typing import Optional
from zoneinfo import ZoneInfo

from fastapi import HTTPException, status
from sqlalchemy.orm import Session

from app.models.models import Job, MaintenanceWindow, Notification, Schedule

CRON_PART_RE = re.compile(r"^[0-9*/,-]+$")


def validate_schedule_expression(schedule_type: str, expr: str, tz_name: str) -> None:
    try:
        ZoneInfo(tz_name)
    except Exception:
        raise HTTPException(status_code=400, detail=f"Invalid timezone: {tz_name}")

    cleaned = expr.strip()
    if any(ch in cleaned for ch in [";", "&", "|", "`", "$", "(", ")"]):
        raise HTTPException(status_code=400, detail="Invalid characters in schedule expression")

    if schedule_type == "cron":
        parts = cleaned.split()
        if len(parts) != 5 or not all(CRON_PART_RE.match(p) for p in parts):
            raise HTTPException(
                status_code=400,
                detail="Cron expression must have 5 valid fields (min hour dom month dow)",
            )


def compute_next_run_utc(
    schedule_type: str,
    expr: str,
    tz_name: str = "Asia/Kolkata",
    now_utc: Optional[datetime] = None,
) -> datetime:
    """Compute next run timestamp in UTC from Asia/Kolkata (or configured) timezone."""
    tz = ZoneInfo(tz_name)
    base_utc = now_utc or datetime.now(timezone.utc)
    local_now = base_utc.astimezone(tz)

    if schedule_type == "once":
        try:
            dt = datetime.fromisoformat(expr.strip())
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=tz)
            return dt.astimezone(timezone.utc)
        except ValueError:
            return (local_now + timedelta(minutes=5)).astimezone(timezone.utc)
    if schedule_type == "daily":
        return (local_now + timedelta(days=1)).astimezone(timezone.utc)
    if schedule_type == "weekly":
        return (local_now + timedelta(weeks=1)).astimezone(timezone.utc)
    if schedule_type == "monthly":
        return (local_now + timedelta(days=30)).astimezone(timezone.utc)
    # cron default: next hour boundary
    return (local_now + timedelta(hours=1)).replace(minute=0, second=0, microsecond=0).astimezone(timezone.utc)


def is_within_maintenance_window(
    db: Session, window_id: Optional[int], now_utc: Optional[datetime] = None
) -> bool:
    if window_id is None:
        return True
    win = db.query(MaintenanceWindow).filter(MaintenanceWindow.id == window_id, MaintenanceWindow.is_active.is_(True)).first()
    if not win:
        return True
    ts = now_utc or datetime.now(timezone.utc)
    allowed_days = {int(d.strip()) for d in win.days_of_week.split(",") if d.strip().isdigit()}
    if ts.weekday() not in allowed_days:
        return False
    if win.start_hour_utc <= win.end_hour_utc:
        return win.start_hour_utc <= ts.hour <= win.end_hour_utc
    return ts.hour >= win.start_hour_utc or ts.hour <= win.end_hour_utc


def acquire_job_lock(db: Session, job_id: int, worker_id: str) -> bool:
    job = db.query(Job).filter(Job.id == job_id).first()
    if not job or job.locked_by is not None:
        return False
    job.locked_by = worker_id
    job.locked_at = datetime.now(timezone.utc)
    db.commit()
    return True


def release_job_lock(db: Session, job_id: int) -> None:
    job = db.query(Job).filter(Job.id == job_id).first()
    if job:
        job.locked_by = None
        job.locked_at = None
        db.commit()


def create_notification(
    db: Session,
    event_type: str,
    title: str,
    message: str,
    user_id: Optional[int] = None,
    job_id: Optional[int] = None,
) -> Notification:
    notif = Notification(
        user_id=user_id,
        event_type=event_type,
        title=title,
        message=message,
        job_id=job_id,
        is_read=False,
    )
    db.add(notif)
    return notif
