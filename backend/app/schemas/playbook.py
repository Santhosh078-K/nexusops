from datetime import datetime
from typing import Any, Dict, List, Optional

from pydantic import BaseModel, Field


class PlaybookOut(BaseModel):
    id: int
    name: str
    description: Optional[str] = None
    relative_path: str
    category: str
    os_compatibility: str
    approved: bool
    validation_status: str
    validation_message: Optional[str] = None
    validated_at: Optional[datetime] = None
    updated_at: Optional[datetime] = None
    created_at: datetime


class PlaybookDetailOut(PlaybookOut):
    content: str
    tasks_summary: List[str] = []
    variables_overview: List[str] = []


class PlaybookSummaryResponse(BaseModel):
    total_playbooks: int
    valid_playbooks: int
    invalid_playbooks: int
    not_validated: int


class PlaybookCreateRequest(BaseModel):
    name: str = Field(..., min_length=2, max_length=128)
    relative_path: str = Field(..., min_length=3, max_length=255)
    description: Optional[str] = None
    category: str = "linux"
    os_compatibility: str = "linux"
    content: str = Field(..., min_length=1)
    approved: bool = False


class PlaybookUpdateRequest(BaseModel):
    description: Optional[str] = None
    category: Optional[str] = None
    os_compatibility: Optional[str] = None
    content: Optional[str] = None
    approved: Optional[bool] = None


class PlaybookValidationResponse(BaseModel):
    playbook_id: int
    stage: str  # "yaml" or "syntax_check"
    validation_status: str  # "valid", "invalid", "validation_failed"
    valid: bool
    message: str
    stdout: Optional[str] = None
    stderr: Optional[str] = None
    validated_at: datetime


class PlaybookExecutionPreviewResponse(BaseModel):
    playbook: PlaybookOut
    available_hosts_count: int
    available_groups_count: int
    check_mode_note: str


class PlaybookExecuteRequest(BaseModel):
    host_ids: List[int] = []
    group_ids: List[int] = []
    check_mode: bool = False
    forks: int = Field(default=5, ge=1, le=50)
    extra_vars: Dict[str, Any] = {}
    confirm_execution: bool = False


class PlaybookExecutionResultOut(BaseModel):
    job_id: int
    playbook_id: int
    status: str
    check_mode: bool
    target_hosts: List[str]
    started_at: Optional[datetime] = None
    completed_at: Optional[datetime] = None
    stdout: str
    stderr: str
