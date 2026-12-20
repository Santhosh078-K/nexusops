from datetime import datetime
from typing import Any, Dict, List, Optional

from pydantic import BaseModel


class InventorySummaryResponse(BaseModel):
    total_hosts: int
    linux_hosts: int
    windows_hosts: int
    online_hosts: int
    offline_hosts: int
    unknown_hosts: int


class GroupOut(BaseModel):
    id: int
    name: str
    description: Optional[str] = None
    operating_system: Optional[str] = None
    host_count: int = 0


class HostOut(BaseModel):
    id: int
    hostname: str
    ip_address: str
    operating_system: Optional[str] = None
    os_version: Optional[str] = None
    connection_type: str
    status: str
    inventory_group_id: Optional[int] = None
    group_name: Optional[str] = None
    ansible_port: Optional[int] = None
    ansible_user: Optional[str] = None
    host_vars: Dict[str, Any] = {}
    source_inventory: Optional[str] = None
    last_seen: Optional[datetime] = None
    last_checked: Optional[datetime] = None
    is_active: bool = True
    created_at: datetime


class HostListResponse(BaseModel):
    items: List[HostOut]
    total: int
    page: int
    page_size: int
    total_pages: int


class ConnectivityCheckOut(BaseModel):
    id: int
    host_id: int
    connection_type: str
    status: str
    error_type: Optional[str] = None
    message: Optional[str] = None
    latency_ms: Optional[int] = None
    checked_at: datetime


class AutomationHistoryItem(BaseModel):
    job_id: int
    playbook_name: Optional[str] = None
    status: str
    changed: bool
    failed: bool
    started_at: Optional[datetime] = None
    finished_at: Optional[datetime] = None


class HostDetailResponse(HostOut):
    facts: Optional[Dict[str, Any]] = None
    connectivity_history: List[ConnectivityCheckOut] = []
    automation_history: List[AutomationHistoryItem] = []


class InventoryImportPreviewRequest(BaseModel):
    file_path: Optional[str] = None
    ini_content: Optional[str] = None


class ParsedGroupPreview(BaseModel):
    name: str
    operating_system: str
    host_count: int
    group_vars: Dict[str, Any] = {}


class ParsedHostPreview(BaseModel):
    hostname: str
    ip_address: str
    group_name: str
    operating_system: str
    connection_type: str
    ansible_port: Optional[int] = None
    ansible_user: Optional[str] = None
    host_vars: Dict[str, Any] = {}
    action: str  # "create", "update", "unchanged"


class InventoryImportPreviewResponse(BaseModel):
    source: str
    groups: List[ParsedGroupPreview]
    hosts: List[ParsedHostPreview]
    removal_candidates: List[str] = []
    warnings: List[str] = []


class InventoryImportCommitRequest(BaseModel):
    file_path: Optional[str] = None
    ini_content: Optional[str] = None
    overwrite_existing: bool = False
    deactivate_missing: bool = False


class InventoryImportCommitResponse(BaseModel):
    created_groups: int
    created_hosts: int
    updated_hosts: int
    skipped_hosts: int
    deactivated_hosts: int = 0
    warnings: List[str] = []


class ConnectivityJobOut(BaseModel):
    id: int
    host_id: int
    status: str
    error_message: Optional[str] = None
    check_id: Optional[int] = None
    created_at: datetime
    started_at: Optional[datetime] = None
    completed_at: Optional[datetime] = None


class HostCreateRequest(BaseModel):
    hostname: str
    ip_address: str
    operating_system: Optional[str] = "Linux"
    os_version: Optional[str] = None
    connection_type: str = "ssh"
    inventory_group_id: Optional[int] = None
    ansible_port: Optional[int] = None
    ansible_user: Optional[str] = None
    host_vars: Dict[str, Any] = {}


class HostUpdateRequest(BaseModel):
    hostname: Optional[str] = None
    ip_address: Optional[str] = None
    operating_system: Optional[str] = None
    os_version: Optional[str] = None
    connection_type: Optional[str] = None
    inventory_group_id: Optional[int] = None
    ansible_port: Optional[int] = None
    ansible_user: Optional[str] = None
    host_vars: Optional[Dict[str, Any]] = None
    is_active: Optional[bool] = None


class BulkDeleteHostsRequest(BaseModel):
    host_ids: List[int]
    confirm: bool = False


class GroupCreateRequest(BaseModel):
    name: str
    description: Optional[str] = None
    operating_system: Optional[str] = "Linux"


class GroupUpdateRequest(BaseModel):
    name: Optional[str] = None
    description: Optional[str] = None
    operating_system: Optional[str] = None


class ConnectivityTestResponse(BaseModel):
    host: HostOut
    check: ConnectivityCheckOut
