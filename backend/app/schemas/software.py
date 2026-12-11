from datetime import datetime
from typing import List, Optional

from pydantic import BaseModel, Field


class SoftwarePackageBase(BaseModel):
    name: str = Field(..., min_length=1, max_length=128)
    display_name: str = Field(default="", max_length=255)
    version: str = Field(..., min_length=1, max_length=64)
    operating_system: str = Field(..., pattern="^(windows|linux)$")
    architecture: str = Field(default="x86_64", pattern="^(x86_64|x86|arm64|any)$")
    package_type: str = Field(..., pattern="^(msi|exe|deb)$")
    description: Optional[str] = None
    silent_args: Optional[str] = Field(default=None, max_length=255)
    args_approved: bool = False
    is_active: bool = True
    source_mode: str = Field(default="offline", pattern="^(online|offline|hybrid)$")
    source_origin: str = Field(default="manual_upload", pattern="^(internet|internal_repo|manual_upload)$")
    source_url: Optional[str] = Field(default=None, max_length=512)
    source_id: Optional[int] = None
    requires_reboot: bool = False


class SoftwarePackageCreate(SoftwarePackageBase):
    pass


class SoftwarePackageUpdate(BaseModel):
    display_name: Optional[str] = Field(default=None, max_length=255)
    version: Optional[str] = Field(default=None, min_length=1, max_length=64)
    architecture: Optional[str] = Field(default=None, pattern="^(x86_64|x86|arm64|any)$")
    description: Optional[str] = None
    silent_args: Optional[str] = Field(default=None, max_length=255)
    args_approved: Optional[bool] = None
    is_active: Optional[bool] = None
    source_mode: Optional[str] = Field(default=None, pattern="^(online|offline|hybrid)$")
    source_url: Optional[str] = Field(default=None, max_length=512)
    source_id: Optional[int] = None
    requires_reboot: Optional[bool] = None


class SoftwarePackageOut(SoftwarePackageBase):
    id: int
    repository_path: str
    file_size: int
    sha256_checksum: Optional[str] = None
    cached_at: Optional[datetime] = None
    uploaded_by: Optional[int] = None
    created_at: datetime
    updated_at: datetime

    model_config = {"from_attributes": True}


class DeploymentPreviewRequest(BaseModel):
    package_id: int
    target_os: str = Field(..., pattern="^(windows|linux)$")
    group_ids: List[int] = Field(default_factory=list)
    host_ids: List[int] = Field(default_factory=list)


class CompatibleHostInfo(BaseModel):
    id: int
    hostname: str
    ip_address: str
    operating_system: Optional[str] = None
    connection_type: str
    status: str


class ExcludedHostInfo(BaseModel):
    id: int
    hostname: str
    reason: str


class DeploymentPreviewResponse(BaseModel):
    package_id: int
    package_name: str
    package_version: str
    compatible_hosts: List[CompatibleHostInfo]
    excluded_hosts: List[ExcludedHostInfo]


class DeploymentCreateRequest(BaseModel):
    package_id: int
    target_os: str = Field(..., pattern="^(windows|linux)$")
    install_mode: str = Field(default="install", pattern="^(install|upgrade|reinstall)$")
    host_ids: List[int] = Field(..., min_length=1)
    confirmed: bool = False


class SoftwareDeploymentResultOut(BaseModel):
    id: int
    deployment_id: int
    hostname: str
    status: str
    verification_status: str
    output: Optional[str] = None
    error_message: Optional[str] = None
    updated_at: datetime

    model_config = {"from_attributes": True}


class SoftwareDeploymentOut(BaseModel):
    id: int
    package_id: Optional[int] = None
    package_name: str
    package_version: str
    target_os: str
    install_mode: str
    target_hosts: str
    status: str
    started_by: Optional[int] = None
    started_at: Optional[datetime] = None
    completed_at: Optional[datetime] = None
    created_at: datetime
    results: List[SoftwareDeploymentResultOut] = Field(default_factory=list)

    model_config = {"from_attributes": True}


class SoftwareSourceCreate(BaseModel):
    name: str = Field(..., min_length=1, max_length=128)
    base_url: str = Field(..., min_length=8, max_length=512)
    operating_system: str = Field(default="mixed", pattern="^(windows|linux|mixed)$")
    approved: bool = False
    verify_tls: bool = True


class SoftwareSourceUpdate(BaseModel):
    name: Optional[str] = Field(default=None, min_length=1, max_length=128)
    base_url: Optional[str] = Field(default=None, min_length=8, max_length=512)
    operating_system: Optional[str] = Field(default=None, pattern="^(windows|linux|mixed)$")
    approved: Optional[bool] = None
    verify_tls: Optional[bool] = None


class SoftwareSourceOut(BaseModel):
    id: int
    name: str
    base_url: str
    domain: str
    operating_system: str
    approved: bool
    verify_tls: bool
    created_by: Optional[int] = None
    created_at: datetime

    model_config = {"from_attributes": True}


class InstalledApplicationOut(BaseModel):
    id: int
    host_id: int
    hostname: str
    app_name: str
    installed_version: str
    latest_version: Optional[str] = None
    update_available: bool
    operating_system: str
    update_source: str
    update_status: str
    last_checked: datetime

    model_config = {"from_attributes": True}


class UpdateCheckRequest(BaseModel):
    host_ids: List[int] = Field(default_factory=list)
    group_ids: List[int] = Field(default_factory=list)


class UpgradeRequest(BaseModel):
    app_name: str
    package_id: int
    host_ids: List[int] = Field(default_factory=list)
    group_ids: List[int] = Field(default_factory=list)
    confirmed: bool = False
