from datetime import datetime
from typing import List, Optional

from pydantic import BaseModel, Field


class TokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"


class UserBase(BaseModel):
    username: str = Field(..., min_length=3, max_length=64)
    email: str = Field(..., min_length=3, max_length=255)
    role: str = Field(default="viewer", pattern="^(administrator|operator|viewer)$")
    is_active: bool = True


class UserCreate(UserBase):
    password: str = Field(..., min_length=8, max_length=128)


class UserOut(UserBase):
    id: int
    created_at: datetime

    model_config = {"from_attributes": True}


class InventoryGroupOut(BaseModel):
    id: int
    name: str
    description: Optional[str] = None
    operating_system: Optional[str] = None

    model_config = {"from_attributes": True}


class HostCreate(BaseModel):
    hostname: str = Field(..., min_length=1, max_length=255)
    ip_address: str = Field(..., min_length=1, max_length=64)
    operating_system: Optional[str] = None
    os_version: Optional[str] = None
    connection_type: str = Field(default="ssh", pattern="^(ssh|winrm)$")
    inventory_group_id: Optional[int] = None


class HostOut(BaseModel):
    id: int
    hostname: str
    ip_address: str
    operating_system: Optional[str] = None
    os_version: Optional[str] = None
    connection_type: str
    status: str
    inventory_group_id: Optional[int] = None
    last_seen: Optional[datetime] = None
    created_at: datetime

    model_config = {"from_attributes": True}


class PlaybookOut(BaseModel):
    id: int
    name: str
    description: Optional[str] = None
    file_path: str
    category: str
    os_compatibility: str
    approved: bool
    created_at: datetime

    model_config = {"from_attributes": True}


class JobCreate(BaseModel):
    playbook_id: int
    target_hosts: str = Field(default="all")
    check_mode: bool = False


class JobOut(BaseModel):
    id: int
    job_name: str
    playbook_id: Optional[int] = None
    status: str
    target_hosts: Optional[str] = None
    check_mode: bool
    started_by: Optional[int] = None
    started_at: Optional[datetime] = None
    completed_at: Optional[datetime] = None
    execution_duration: Optional[float] = None

    model_config = {"from_attributes": True}


class DashboardStats(BaseModel):
    total_hosts: int
    online_hosts: int
    offline_hosts: int
    unknown_hosts: int
    windows_hosts: int
    linux_hosts: int
    active_jobs: int
    successful_jobs: int
    failed_jobs: int
    total_playbooks: int
    recent_jobs: List[JobOut]
