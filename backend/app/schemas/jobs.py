from datetime import datetime
from typing import List, Optional

from pydantic import BaseModel, Field


class JobSummaryStats(BaseModel):
    total_jobs: int
    queued_jobs: int
    running_jobs: int
    successful_jobs: int
    failed_jobs: int
    cancelled_jobs: int
    avg_execution_duration: float


class JobRetryRequest(BaseModel):
    failed_hosts_only: bool = False
    emergency_override: bool = False


class ScheduleCreate(BaseModel):
    name: str = Field(..., min_length=1, max_length=128)
    playbook_id: int
    schedule_type: str = Field(default="cron", pattern="^(once|daily|weekly|monthly|cron)$")
    schedule_expression: str = Field(..., min_length=1, max_length=128)
    timezone: str = Field(default="Asia/Kolkata", max_length=64)
    target_group: Optional[str] = None
    target_hosts: Optional[str] = None
    extra_vars: Optional[str] = None
    enabled: bool = True
    start_at: Optional[datetime] = None
    end_at: Optional[datetime] = None
    maintenance_window_id: Optional[int] = None


class ScheduleUpdate(BaseModel):
    name: Optional[str] = Field(default=None, min_length=1, max_length=128)
    schedule_type: Optional[str] = Field(default=None, pattern="^(once|daily|weekly|monthly|cron)$")
    schedule_expression: Optional[str] = Field(default=None, min_length=1, max_length=128)
    timezone: Optional[str] = None
    target_group: Optional[str] = None
    target_hosts: Optional[str] = None
    extra_vars: Optional[str] = None
    enabled: Optional[bool] = None
    start_at: Optional[datetime] = None
    end_at: Optional[datetime] = None
    maintenance_window_id: Optional[int] = None


class ScheduleOut(BaseModel):
    id: int
    name: str
    playbook_id: int
    schedule_type: str
    schedule_expression: str
    timezone: str
    target_group: Optional[str] = None
    target_hosts: Optional[str] = None
    extra_vars: Optional[str] = None
    enabled: bool
    start_at: Optional[datetime] = None
    end_at: Optional[datetime] = None
    next_run_at: Optional[datetime] = None
    last_run_at: Optional[datetime] = None
    maintenance_window_id: Optional[int] = None
    created_at: datetime

    model_config = {"from_attributes": True}


class MaintenanceWindowCreate(BaseModel):
    name: str = Field(..., min_length=1, max_length=128)
    description: Optional[str] = None
    start_hour_utc: int = Field(default=0, ge=0, le=23)
    end_hour_utc: int = Field(default=23, ge=0, le=23)
    days_of_week: str = Field(default="0,1,2,3,4,5,6")
    is_active: bool = True


class MaintenanceWindowOut(BaseModel):
    id: int
    name: str
    description: Optional[str] = None
    start_hour_utc: int
    end_hour_utc: int
    days_of_week: str
    is_active: bool
    created_at: datetime

    model_config = {"from_attributes": True}


class NotificationOut(BaseModel):
    id: int
    user_id: Optional[int] = None
    event_type: str
    title: str
    message: str
    job_id: Optional[int] = None
    is_read: bool
    created_at: datetime

    model_config = {"from_attributes": True}
