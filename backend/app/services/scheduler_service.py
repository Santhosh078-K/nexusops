import calendar
import re
from datetime import datetime, timedelta, timezone
from typing import Optional, Set, Tuple
from zoneinfo import ZoneInfo

from fastapi import HTTPException
from sqlalchemy.orm import Session

from app.models.models import Job, MaintenanceWindow, Notification

SUPPORTED_SCHEDULE_TYPES = {"once", "daily", "weekly", "monthly", "cron"}
CRON_PART_RE = re.compile(r"^[0-9*/,-]+$")
TIME_HM_RE = re.compile(r"^([01]?\d|2[0-3]):([0-5]\d)$")
WEEKLY_RE = re.compile(r"^(MON|TUE|WED|THU|FRI|SAT|SUN)\s+([01]?\d|2[0-3]):([0-5]\d)$", re.IGNORECASE)
MONTHLY_RE = re.compile(r"^([1-9]|[12]\d|3[01])\s+([01]?\d|2[0-3]):([0-5]\d)$")
_DOW_MAP = {"MON": 0, "TUE": 1, "WED": 2, "THU": 3, "FRI": 4, "SAT": 5, "SUN": 6}


def _parse_cron_field(field: str, min_val: int, max_val: int, is_dow: bool = False) -> Set[int]:
    """Parse a single 5-field cron token into its set of valid integer values."""
    if not field or not CRON_PART_RE.match(field):
        raise ValueError(f"Invalid cron field: '{field}'")

    values: Set[int] = set()
    for part in field.split(","):
        if not part:
            raise ValueError(f"Empty element in cron field: '{field}'")

        step = 1
        if "/" in part:
            pieces = part.split("/")
            if len(pieces) != 2 or not pieces[1].isdigit():
                raise ValueError(f"Invalid step in cron field: '{part}'")
            part, step_str = pieces
            step = int(step_str)
            if step <= 0:
                raise ValueError(f"Cron step must be positive: '{field}'")

        if part == "*":
            start, end = min_val, max_val
        elif "-" in part:
            bounds = part.split("-")
            if len(bounds) != 2 or not bounds[0].isdigit() or not bounds[1].isdigit():
                raise ValueError(f"Invalid range in cron field: '{part}'")
            start, end = int(bounds[0]), int(bounds[1])
            if start < min_val or end > max_val or start > end:
                raise ValueError(
                    f"Cron range {start}-{end} out of bounds ({min_val}-{max_val})"
                )
        else:
            if not part.isdigit():
                raise ValueError(f"Invalid value in cron field: '{part}'")
            num = int(part)
            if num < min_val or num > max_val:
                raise ValueError(f"Cron value {num} out of bounds ({min_val}-{max_val})")
            start, end = num, max_val if "/" in part else num

        for v in range(start, end + 1, step):
            values.add(0 if (is_dow and v == 7) else v)

    if not values:
        raise ValueError(f"Cron field '{field}' matches no values")
    return values


def _parse_cron_expression(
    expr: str,
) -> Tuple[Set[int], Set[int], Set[int], Set[int], Set[int], bool, bool]:
    parts = expr.strip().split()
    if len(parts) != 5:
        raise ValueError("Cron expression must have exactly 5 fields (min hour dom month dow)")
    minutes = _parse_cron_field(parts[0], 0, 59)
    hours = _parse_cron_field(parts[1], 0, 23)
    doms = _parse_cron_field(parts[2], 1, 31)
    months = _parse_cron_field(parts[3], 1, 12)
    dows = _parse_cron_field(parts[4], 0, 7, is_dow=True)
    dom_restricted = parts[2] != "*"
    dow_restricted = parts[4] != "*"
    return minutes, hours, doms, months, dows, dom_restricted, dow_restricted


def _parse_once_datetime(expr: str, tz: ZoneInfo) -> datetime:
    cleaned = expr.strip()
    if not cleaned:
        raise ValueError("One-time schedule requires an ISO-8601 datetime.")
    if cleaned.endswith("Z"):
        cleaned = cleaned[:-1] + "+00:00"
    try:
        dt = datetime.fromisoformat(cleaned)
    except ValueError as exc:
        raise ValueError(
            f"Invalid one-time schedule datetime '{expr}'. Use ISO-8601 format (e.g. 2026-12-25T14:30:00)."
        ) from exc
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=tz)
    return dt.astimezone(timezone.utc)


def _next_cron_run_utc(expr: str, tz: ZoneInfo, base_utc: datetime) -> datetime:
    """Pure-Python, DST-aware 5-field cron evaluator (offline LAN friendly)."""
    minutes, hours, doms, months, dows, dom_restricted, dow_restricted = _parse_cron_expression(
        expr
    )
    local_now = base_utc.astimezone(tz)
    # Start searching strictly after the current minute
    candidate = local_now.replace(second=0, microsecond=0) + timedelta(minutes=1)
    limit = local_now + timedelta(days=366 * 5)

    while candidate <= limit:
        if candidate.month not in months:
            # Advance to 1st of next month 00:00
            if candidate.month == 12:
                candidate = candidate.replace(
                    year=candidate.year + 1, month=1, day=1, hour=0, minute=0
                )
            else:
                candidate = candidate.replace(month=candidate.month + 1, day=1, hour=0, minute=0)
            continue

        # Convert Python weekday (Mon=0..Sun=6) to cron weekday (Sun=0, Mon=1..Sat=6)
        cron_dow = (candidate.weekday() + 1) % 7
        dom_match = candidate.day in doms
        dow_match = cron_dow in dows
        if dom_restricted and dow_restricted:
            day_ok = dom_match or dow_match
        else:
            day_ok = dom_match and dow_match

        if not day_ok:
            candidate = (candidate + timedelta(days=1)).replace(hour=0, minute=0)
            continue

        if candidate.hour not in hours:
            candidate = (candidate + timedelta(hours=1)).replace(minute=0)
            continue

        if candidate.minute not in minutes:
            candidate = candidate + timedelta(minutes=1)
            continue

        return candidate.astimezone(timezone.utc)

    raise ValueError(f"Cron expression '{expr}' has no valid run time within the next 5 years.")


def validate_schedule_expression(schedule_type: str, expr: str, tz_name: str) -> None:
    if schedule_type not in SUPPORTED_SCHEDULE_TYPES:
        raise HTTPException(
            status_code=400,
            detail=f"Unsupported schedule_type '{schedule_type}'. Allowed: {sorted(SUPPORTED_SCHEDULE_TYPES)}",
        )

    try:
        tz = ZoneInfo(tz_name)
    except Exception:
        raise HTTPException(status_code=400, detail=f"Invalid timezone: {tz_name}")

    cleaned = (expr or "").strip()
    if not cleaned:
        raise HTTPException(status_code=400, detail="Schedule expression cannot be empty")
    if any(ch in cleaned for ch in [";", "&", "|", "`", "$", "(", ")"]):
        raise HTTPException(status_code=400, detail="Invalid characters in schedule expression")

    try:
        if schedule_type == "once":
            _parse_once_datetime(cleaned, tz)
        elif schedule_type == "cron":
            _parse_cron_expression(cleaned)
        elif schedule_type == "daily":
            if len(cleaned.split()) == 5:
                _parse_cron_expression(cleaned)
            elif not TIME_HM_RE.match(cleaned):
                raise ValueError("Daily schedule expression must be 'HH:MM' or a 5-field cron expression.")
        elif schedule_type == "weekly":
            if len(cleaned.split()) == 5:
                _parse_cron_expression(cleaned)
            elif not (WEEKLY_RE.match(cleaned) or TIME_HM_RE.match(cleaned)):
                raise ValueError(
                    "Weekly schedule expression must be 'DAY HH:MM' (e.g. 'MON 09:00'), 'HH:MM', or a 5-field cron expression."
                )
        elif schedule_type == "monthly":
            if len(cleaned.split()) == 5:
                _parse_cron_expression(cleaned)
            elif not (MONTHLY_RE.match(cleaned) or TIME_HM_RE.match(cleaned)):
                raise ValueError(
                    "Monthly schedule expression must be 'DD HH:MM' (e.g. '15 02:00'), 'HH:MM', or a 5-field cron expression."
                )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


def compute_next_run_utc(
    schedule_type: str,
    expr: str,
    tz_name: str = "Asia/Kolkata",
    now_utc: Optional[datetime] = None,
) -> datetime:
    """Compute next run timestamp in UTC from Asia/Kolkata (or configured) timezone."""
    if schedule_type not in SUPPORTED_SCHEDULE_TYPES:
        raise ValueError(f"Unsupported schedule_type: {schedule_type}")

    tz = ZoneInfo(tz_name)
    base_utc = now_utc or datetime.now(timezone.utc)
    if base_utc.tzinfo is None:
        base_utc = base_utc.replace(tzinfo=timezone.utc)
    local_now = base_utc.astimezone(tz)
    cleaned = (expr or "").strip()

    if schedule_type == "once":
        return _parse_once_datetime(cleaned, tz)

    if schedule_type == "cron":
        return _next_cron_run_utc(cleaned, tz, base_utc)

    # Support 5-field cron expressions for daily/weekly/monthly (backwards compatible)
    if len(cleaned.split()) == 5:
        return _next_cron_run_utc(cleaned, tz, base_utc)

    if schedule_type == "daily":
        match = TIME_HM_RE.match(cleaned)
        if not match:
            raise ValueError(f"Invalid daily schedule expression: '{expr}'")
        hour, minute = int(match.group(1)), int(match.group(2))
        candidate = local_now.replace(hour=hour, minute=minute, second=0, microsecond=0)
        if candidate <= local_now:
            candidate += timedelta(days=1)
        return candidate.astimezone(timezone.utc)

    if schedule_type == "weekly":
        w_match = WEEKLY_RE.match(cleaned)
        if w_match:
            target_dow = _DOW_MAP[w_match.group(1).upper()]
            hour, minute = int(w_match.group(2)), int(w_match.group(3))
            days_ahead = (target_dow - local_now.weekday()) % 7
            candidate = (local_now + timedelta(days=days_ahead)).replace(
                hour=hour, minute=minute, second=0, microsecond=0
            )
            if candidate <= local_now:
                candidate += timedelta(weeks=1)
            return candidate.astimezone(timezone.utc)
        t_match = TIME_HM_RE.match(cleaned)
        if not t_match:
            raise ValueError(f"Invalid weekly schedule expression: '{expr}'")
        hour, minute = int(t_match.group(1)), int(t_match.group(2))
        candidate = (local_now + timedelta(weeks=1)).replace(
            hour=hour, minute=minute, second=0, microsecond=0
        )
        return candidate.astimezone(timezone.utc)

    if schedule_type == "monthly":
        m_match = MONTHLY_RE.match(cleaned)
        if m_match:
            target_day, hour, minute = (
                int(m_match.group(1)),
                int(m_match.group(2)),
                int(m_match.group(3)),
            )
        else:
            t_match = TIME_HM_RE.match(cleaned)
            if not t_match:
                raise ValueError(f"Invalid monthly schedule expression: '{expr}'")
            target_day = local_now.day
            hour, minute = int(t_match.group(1)), int(t_match.group(2))

        max_day = calendar.monthrange(local_now.year, local_now.month)[1]
        candidate = local_now.replace(
            day=min(target_day, max_day), hour=hour, minute=minute, second=0, microsecond=0
        )
        if candidate <= local_now:
            if local_now.month == 12:
                next_year, next_month = local_now.year + 1, 1
            else:
                next_year, next_month = local_now.year, local_now.month + 1
            next_max_day = calendar.monthrange(next_year, next_month)[1]
            candidate = candidate.replace(
                year=next_year, month=next_month, day=min(target_day, next_max_day)
            )
        return candidate.astimezone(timezone.utc)

    raise ValueError(f"Unsupported schedule_type: {schedule_type}")


def is_within_maintenance_window(
    db: Session, window_id: Optional[int], now_utc: Optional[datetime] = None
) -> bool:
    if window_id is None:
        return True
    win = (
        db.query(MaintenanceWindow)
        .filter(MaintenanceWindow.id == window_id, MaintenanceWindow.is_active.is_(True))
        .first()
    )
    if not win:
        return False
    ts = now_utc or datetime.now(timezone.utc)
    if ts.tzinfo is None:
        ts = ts.replace(tzinfo=timezone.utc)
    allowed_days = {int(d.strip()) for d in win.days_of_week.split(",") if d.strip().isdigit()}
    if ts.weekday() not in allowed_days:
        return False
    if win.start_hour_utc <= win.end_hour_utc:
        return win.start_hour_utc <= ts.hour <= win.end_hour_utc
    return ts.hour >= win.start_hour_utc or ts.hour <= win.end_hour_utc


def acquire_job_lock(db: Session, job_id: int, worker_id: str) -> bool:
    """Atomically acquire a job lock via conditional SQL UPDATE."""
    now = datetime.now(timezone.utc)
    updated = (
        db.query(Job)
        .filter(Job.id == job_id, Job.locked_by.is_(None))
        .update({"locked_by": worker_id, "locked_at": now}, synchronize_session=False)
    )
    db.commit()
    return updated == 1


def release_job_lock(db: Session, job_id: int, worker_id: Optional[str] = None) -> bool:
    query = db.query(Job).filter(Job.id == job_id)
    if worker_id is not None:
        query = query.filter(Job.locked_by == worker_id)
    updated = query.update(
        {"locked_by": None, "locked_at": None}, synchronize_session=False
    )
    db.commit()
    return updated == 1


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
