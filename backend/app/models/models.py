from datetime import datetime, timezone
from typing import List, Optional

from sqlalchemy import (
    Boolean,
    DateTime,
    Float,
    ForeignKey,
    Integer,
    String,
    Text,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.database import Base


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


class User(Base):
    __tablename__ = "users"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    username: Mapped[str] = mapped_column(String(64), unique=True, nullable=False, index=True)
    email: Mapped[str] = mapped_column(String(255), unique=True, nullable=False, index=True)
    password_hash: Mapped[str] = mapped_column(String(255), nullable=False)
    role: Mapped[str] = mapped_column(String(32), nullable=False, default="viewer")  # administrator, operator, viewer
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

    jobs: Mapped[List["Job"]] = relationship("Job", back_populates="started_by_user")
    audit_logs: Mapped[List["AuditLog"]] = relationship("AuditLog", back_populates="user")


class InventoryGroup(Base):
    __tablename__ = "inventory_groups"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    name: Mapped[str] = mapped_column(String(128), unique=True, nullable=False, index=True)
    description: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    operating_system: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)

    hosts: Mapped[List["InventoryHost"]] = relationship(
        "InventoryHost", back_populates="group", cascade="all, delete-orphan"
    )


class InventoryHost(Base):
    __tablename__ = "inventory_hosts"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    hostname: Mapped[str] = mapped_column(String(255), unique=True, nullable=False, index=True)
    ip_address: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    operating_system: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    os_version: Mapped[Optional[str]] = mapped_column(String(128), nullable=True)
    connection_type: Mapped[str] = mapped_column(String(32), nullable=False, default="ssh")  # ssh or winrm
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="unknown")  # online, offline, unknown
    inventory_group_id: Mapped[Optional[int]] = mapped_column(
        Integer, ForeignKey("inventory_groups.id", ondelete="SET NULL"), nullable=True, index=True
    )
    last_seen: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    last_checked: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    ansible_port: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    ansible_user: Mapped[Optional[str]] = mapped_column(String(128), nullable=True)
    host_vars: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    source_inventory: Mapped[Optional[str]] = mapped_column(String(512), nullable=True)
    facts_json: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    deactivated_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

    group: Mapped[Optional["InventoryGroup"]] = relationship("InventoryGroup", back_populates="hosts")
    connectivity_checks: Mapped[List["ConnectivityCheck"]] = relationship(
        "ConnectivityCheck", back_populates="host", cascade="all, delete-orphan"
    )


class ConnectivityCheck(Base):
    __tablename__ = "connectivity_checks"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    host_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("inventory_hosts.id", ondelete="CASCADE"), nullable=False, index=True
    )
    checked_by_id: Mapped[Optional[int]] = mapped_column(
        Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    connection_type: Mapped[str] = mapped_column(String(32), nullable=False)
    status: Mapped[str] = mapped_column(String(32), nullable=False)
    error_type: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    message: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    latency_ms: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    checked_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, index=True)

    host: Mapped["InventoryHost"] = relationship("InventoryHost", back_populates="connectivity_checks")


class ConnectivityJob(Base):
    __tablename__ = "connectivity_jobs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    host_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("inventory_hosts.id", ondelete="CASCADE"), nullable=False, index=True
    )
    requested_by_id: Mapped[Optional[int]] = mapped_column(
        Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="queued", index=True)
    error_message: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    check_id: Mapped[Optional[int]] = mapped_column(
        Integer, ForeignKey("connectivity_checks.id", ondelete="SET NULL"), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    started_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    completed_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    locked_by: Mapped[Optional[str]] = mapped_column(String(128), nullable=True)
    locked_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)


class InventoryChangeLog(Base):
    __tablename__ = "inventory_change_logs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    host_id: Mapped[Optional[int]] = mapped_column(
        Integer, ForeignKey("inventory_hosts.id", ondelete="SET NULL"), nullable=True, index=True
    )
    hostname: Mapped[str] = mapped_column(String(255), nullable=False)
    action: Mapped[str] = mapped_column(String(32), nullable=False)  # create, update, deactivate, reactivate
    changed_by_id: Mapped[Optional[int]] = mapped_column(
        Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    details: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, index=True)


class Playbook(Base):
    __tablename__ = "playbooks"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    name: Mapped[str] = mapped_column(String(128), unique=True, nullable=False, index=True)
    description: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    file_path: Mapped[str] = mapped_column(String(512), nullable=False)
    category: Mapped[str] = mapped_column(String(64), nullable=False, default="linux")
    os_compatibility: Mapped[str] = mapped_column(String(64), nullable=False, default="linux")
    approved: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    is_favorite: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    tags: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    validation_status: Mapped[str] = mapped_column(String(32), nullable=False, default="not_validated")
    validated_content_hash: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    validation_message: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    validated_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    validated_by_id: Mapped[Optional[int]] = mapped_column(
        Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    updated_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    updated_by_id: Mapped[Optional[int]] = mapped_column(
        Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

    jobs: Mapped[List["Job"]] = relationship("Job", back_populates="playbook")
    schedules: Mapped[List["Schedule"]] = relationship("Schedule", back_populates="playbook", cascade="all, delete-orphan")
    versions: Mapped[List["PlaybookVersion"]] = relationship("PlaybookVersion", back_populates="playbook", cascade="all, delete-orphan")


class PlaybookVersion(Base):
    __tablename__ = "playbook_versions"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    playbook_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("playbooks.id", ondelete="CASCADE"), nullable=False, index=True
    )
    version_number: Mapped[int] = mapped_column(Integer, nullable=False)
    content: Mapped[str] = mapped_column(Text, nullable=False)
    created_by_id: Mapped[Optional[int]] = mapped_column(
        Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    change_note: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

    playbook: Mapped["Playbook"] = relationship("Playbook", back_populates="versions")


class LoginAttempt(Base):
    __tablename__ = "login_attempts"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    rate_key: Mapped[str] = mapped_column(String(255), nullable=False, index=True)
    attempted_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, index=True)


class Job(Base):
    __tablename__ = "jobs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    job_name: Mapped[str] = mapped_column(String(255), nullable=False)
    playbook_id: Mapped[Optional[int]] = mapped_column(
        Integer, ForeignKey("playbooks.id", ondelete="SET NULL"), nullable=True, index=True
    )
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="queued", index=True)  # queued, running, completed, failed, cancelled
    target_hosts: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    check_mode: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    forks: Mapped[int] = mapped_column(Integer, nullable=False, default=5, server_default="5")
    extra_vars: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    started_by: Mapped[Optional[int]] = mapped_column(
        Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True, index=True
    )
    started_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    completed_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    execution_duration: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    priority: Mapped[int] = mapped_column(Integer, nullable=False, default=5, server_default="5")
    locked_by: Mapped[Optional[str]] = mapped_column(String(128), nullable=True)
    locked_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    cancel_requested: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default="0")
    parent_job_id: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    schedule_id: Mapped[Optional[int]] = mapped_column(Integer, nullable=True, index=True)

    playbook: Mapped[Optional["Playbook"]] = relationship("Playbook", back_populates="jobs")
    started_by_user: Mapped[Optional["User"]] = relationship("User", back_populates="jobs")
    results: Mapped[List["JobResult"]] = relationship(
        "JobResult", back_populates="job", cascade="all, delete-orphan"
    )


class JobResult(Base):
    __tablename__ = "job_results"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    job_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("jobs.id", ondelete="CASCADE"), nullable=False, index=True
    )
    hostname: Mapped[str] = mapped_column(String(255), nullable=False, index=True)
    status: Mapped[str] = mapped_column(String(32), nullable=False)  # ok, changed, failed, unreachable, skipped
    output: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    error_message: Mapped[Optional[str]] = mapped_column(Text, nullable=True)

    job: Mapped["Job"] = relationship("Job", back_populates="results")


class AuditLog(Base):
    __tablename__ = "audit_logs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    user_id: Mapped[Optional[int]] = mapped_column(
        Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True, index=True
    )
    action: Mapped[str] = mapped_column(String(128), nullable=False, index=True)
    target: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    timestamp: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, index=True)
    details: Mapped[Optional[str]] = mapped_column(Text, nullable=True)

    user: Mapped[Optional["User"]] = relationship("User", back_populates="audit_logs")


class Schedule(Base):
    __tablename__ = "schedules"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    name: Mapped[str] = mapped_column(String(128), nullable=False, default="Scheduled Job", server_default="Scheduled Job")
    playbook_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("playbooks.id", ondelete="CASCADE"), nullable=False, index=True
    )
    schedule_type: Mapped[str] = mapped_column(String(32), nullable=False, default="cron", server_default="cron")  # once, daily, weekly, monthly, cron
    schedule_expression: Mapped[str] = mapped_column(String(128), nullable=False)
    timezone: Mapped[str] = mapped_column(String(64), nullable=False, default="Asia/Kolkata", server_default="Asia/Kolkata")
    target_group: Mapped[Optional[str]] = mapped_column(String(128), nullable=True)
    target_hosts: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    extra_vars: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    start_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    end_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    next_run_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True, index=True)
    last_run_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    maintenance_window_id: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    created_by: Mapped[Optional[int]] = mapped_column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

    playbook: Mapped["Playbook"] = relationship("Playbook", back_populates="schedules")


class MaintenanceWindow(Base):
    __tablename__ = "maintenance_windows"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    name: Mapped[str] = mapped_column(String(128), unique=True, nullable=False)
    description: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    start_hour_utc: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    end_hour_utc: Mapped[int] = mapped_column(Integer, nullable=False, default=23)
    days_of_week: Mapped[str] = mapped_column(String(64), nullable=False, default="0,1,2,3,4,5,6")
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    created_by: Mapped[Optional[int]] = mapped_column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class Notification(Base):
    __tablename__ = "notifications"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    user_id: Mapped[Optional[int]] = mapped_column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=True, index=True)
    event_type: Mapped[str] = mapped_column(String(64), nullable=False)  # job_started, job_completed, job_failed, job_cancelled, schedule_missed
    title: Mapped[str] = mapped_column(String(255), nullable=False)
    message: Mapped[str] = mapped_column(Text, nullable=False)
    job_id: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    is_read: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class SoftwareSource(Base):
    __tablename__ = "software_sources"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    name: Mapped[str] = mapped_column(String(128), unique=True, nullable=False, index=True)
    base_url: Mapped[str] = mapped_column(String(512), nullable=False)
    domain: Mapped[str] = mapped_column(String(255), nullable=False, index=True)
    operating_system: Mapped[str] = mapped_column(String(32), nullable=False, default="mixed")  # windows, linux, mixed
    approved: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    verify_tls: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    created_by: Mapped[Optional[int]] = mapped_column(
        Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class InstalledApplication(Base):
    __tablename__ = "installed_applications"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    host_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("inventory_hosts.id", ondelete="CASCADE"), nullable=False, index=True
    )
    hostname: Mapped[str] = mapped_column(String(255), nullable=False, index=True)
    app_name: Mapped[str] = mapped_column(String(128), nullable=False, index=True)
    installed_version: Mapped[str] = mapped_column(String(64), nullable=False)
    latest_version: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    update_available: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    operating_system: Mapped[str] = mapped_column(String(32), nullable=False)
    update_source: Mapped[str] = mapped_column(String(64), nullable=False, default="internal_repo")
    update_status: Mapped[str] = mapped_column(String(32), nullable=False, default="up_to_date")  # up_to_date, available, updating, updated, failed
    last_checked: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class SoftwarePackage(Base):
    __tablename__ = "software_packages"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    name: Mapped[str] = mapped_column(String(128), nullable=False, index=True)
    display_name: Mapped[str] = mapped_column(String(255), nullable=False, default="")
    version: Mapped[str] = mapped_column(String(64), nullable=False)
    operating_system: Mapped[str] = mapped_column(String(32), nullable=False, index=True)  # windows, linux
    architecture: Mapped[str] = mapped_column(String(32), nullable=False, default="x86_64")  # x86_64, x86, arm64, any
    package_type: Mapped[str] = mapped_column(String(32), nullable=False)  # msi, exe, deb
    repository_path: Mapped[str] = mapped_column(String(512), nullable=False, default="")
    file_size: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    sha256_checksum: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    description: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    silent_args: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    args_approved: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    source_mode: Mapped[str] = mapped_column(String(32), nullable=False, default="offline")  # online, offline, hybrid
    source_origin: Mapped[str] = mapped_column(String(32), nullable=False, default="manual_upload")  # internet, internal_repo, manual_upload
    source_url: Mapped[Optional[str]] = mapped_column(String(512), nullable=True)
    source_id: Mapped[Optional[int]] = mapped_column(
        Integer, ForeignKey("software_sources.id", ondelete="SET NULL"), nullable=True
    )
    requires_reboot: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    cached_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    uploaded_by: Mapped[Optional[int]] = mapped_column(
        Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)



# ---------------------------------------------------------------------------
# AI Command Center Models
# ---------------------------------------------------------------------------

class AIProvider(Base):
    __tablename__ = "ai_providers"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    name: Mapped[str] = mapped_column(String(128), unique=True, nullable=False, index=True)
    provider_type: Mapped[str] = mapped_column(String(32), nullable=False, default="ollama")  # ollama, openai_compatible, openai, anthropic
    base_url: Mapped[str] = mapped_column(String(512), nullable=False)
    encrypted_api_key: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    is_local: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True, server_default="1")
    is_enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True, server_default="1")
    is_default: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default="0")
    timeout_seconds: Mapped[int] = mapped_column(Integer, nullable=False, default=60, server_default="60")
    temperature: Mapped[float] = mapped_column(Float, nullable=False, default=0.2, server_default="0.2")
    context_limit: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    health_status: Mapped[str] = mapped_column(String(32), nullable=False, default="unknown", server_default="unknown")
    last_error: Mapped[Optional[str]] = mapped_column(String(512), nullable=True)
    last_checked_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    created_by: Mapped[Optional[int]] = mapped_column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)

    models: Mapped[List["AIModel"]] = relationship("AIModel", back_populates="provider", cascade="all, delete-orphan")


class AIModel(Base):
    __tablename__ = "ai_models"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    provider_id: Mapped[int] = mapped_column(Integer, ForeignKey("ai_providers.id", ondelete="CASCADE"), nullable=False, index=True)
    model_name: Mapped[str] = mapped_column(String(255), nullable=False, index=True)
    display_name: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    is_default: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default="0")
    context_limit: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    supports_tools: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True, server_default="1")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

    provider: Mapped["AIProvider"] = relationship("AIProvider", back_populates="models")


class AISkill(Base):
    __tablename__ = "ai_skills"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    slug: Mapped[str] = mapped_column(String(128), unique=True, nullable=False, index=True)
    name: Mapped[str] = mapped_column(String(128), nullable=False)
    description: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    instructions_md: Mapped[str] = mapped_column(Text, nullable=False)
    allowed_roles_json: Mapped[str] = mapped_column(Text, nullable=False, default='["administrator","operator","viewer"]')
    is_builtin: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True, server_default="1")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)


class AIAgent(Base):
    __tablename__ = "ai_agents"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    slug: Mapped[str] = mapped_column(String(128), unique=True, nullable=False, index=True)
    name: Mapped[str] = mapped_column(String(128), nullable=False)
    description: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    system_instructions: Mapped[str] = mapped_column(Text, nullable=False)
    provider_id: Mapped[Optional[int]] = mapped_column(Integer, ForeignKey("ai_providers.id", ondelete="SET NULL"), nullable=True, index=True)
    model_name: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    enabled_tools_json: Mapped[str] = mapped_column(Text, nullable=False, default="[]")
    permission_profile: Mapped[str] = mapped_column(String(32), nullable=False, default="read_only", server_default="read_only")
    skill_slugs_json: Mapped[str] = mapped_column(Text, nullable=False, default="[]")
    is_builtin: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default="0")
    is_enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True, server_default="1")
    created_by: Mapped[Optional[int]] = mapped_column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)


class AIPermission(Base):
    __tablename__ = "ai_permissions"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    role: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    tool_name: Mapped[str] = mapped_column(String(128), nullable=False, index=True)
    risk_level: Mapped[str] = mapped_column(String(32), nullable=False, default="read_only")
    allowed: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True, server_default="1")
    requires_approval: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default="0")
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)


class AISession(Base):
    __tablename__ = "ai_sessions"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    session_uuid: Mapped[str] = mapped_column(String(64), unique=True, nullable=False, index=True)
    title: Mapped[str] = mapped_column(String(255), nullable=False, default="New conversation")
    user_id: Mapped[int] = mapped_column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    agent_id: Mapped[Optional[int]] = mapped_column(Integer, ForeignKey("ai_agents.id", ondelete="SET NULL"), nullable=True, index=True)
    provider_id: Mapped[Optional[int]] = mapped_column(Integer, ForeignKey("ai_providers.id", ondelete="SET NULL"), nullable=True, index=True)
    model_name: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    host_id: Mapped[Optional[int]] = mapped_column(Integer, ForeignKey("inventory_hosts.id", ondelete="SET NULL"), nullable=True, index=True)
    is_archived: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default="0", index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow, index=True)

    messages: Mapped[List["AIMessage"]] = relationship("AIMessage", back_populates="session", cascade="all, delete-orphan", order_by="AIMessage.id.asc()")
    tool_calls: Mapped[List["AIToolCall"]] = relationship("AIToolCall", back_populates="session", cascade="all, delete-orphan", order_by="AIToolCall.id.asc()")


class AIMessage(Base):
    __tablename__ = "ai_messages"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    session_id: Mapped[int] = mapped_column(Integer, ForeignKey("ai_sessions.id", ondelete="CASCADE"), nullable=False, index=True)
    role: Mapped[str] = mapped_column(String(24), nullable=False)  # user, assistant, system, tool
    content: Mapped[str] = mapped_column(Text, nullable=False, default="")
    plan_summary: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    slash_command: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="completed", server_default="completed")
    model_name: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

    session: Mapped["AISession"] = relationship("AISession", back_populates="messages")


class AIToolCall(Base):
    __tablename__ = "ai_tool_calls"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    session_id: Mapped[int] = mapped_column(Integer, ForeignKey("ai_sessions.id", ondelete="CASCADE"), nullable=False, index=True)
    message_id: Mapped[Optional[int]] = mapped_column(Integer, ForeignKey("ai_messages.id", ondelete="SET NULL"), nullable=True, index=True)
    tool_name: Mapped[str] = mapped_column(String(128), nullable=False, index=True)
    risk_level: Mapped[str] = mapped_column(String(32), nullable=False, default="read_only")
    arguments_json: Mapped[str] = mapped_column(Text, nullable=False, default="{}")
    result_json: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="pending_approval", index=True)
    error_message: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    duration_ms: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    completed_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)

    session: Mapped["AISession"] = relationship("AISession", back_populates="tool_calls")


class AIApproval(Base):
    __tablename__ = "ai_approvals"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    tool_call_id: Mapped[int] = mapped_column(Integer, ForeignKey("ai_tool_calls.id", ondelete="CASCADE"), unique=True, nullable=False, index=True)
    session_id: Mapped[int] = mapped_column(Integer, ForeignKey("ai_sessions.id", ondelete="CASCADE"), nullable=False, index=True)
    requested_by_id: Mapped[Optional[int]] = mapped_column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True, index=True)
    reviewed_by_id: Mapped[Optional[int]] = mapped_column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    risk_level: Mapped[str] = mapped_column(String(32), nullable=False, default="requires_approval")
    summary: Mapped[str] = mapped_column(String(512), nullable=False)
    target_hosts: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="pending", index=True)  # pending, approved, rejected, expired
    review_note: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    reviewed_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)


class AIUsageLog(Base):
    __tablename__ = "ai_usage_logs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    session_id: Mapped[Optional[int]] = mapped_column(Integer, ForeignKey("ai_sessions.id", ondelete="SET NULL"), nullable=True, index=True)
    user_id: Mapped[Optional[int]] = mapped_column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True, index=True)
    provider_id: Mapped[Optional[int]] = mapped_column(Integer, ForeignKey("ai_providers.id", ondelete="SET NULL"), nullable=True, index=True)
    model_name: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    agent_slug: Mapped[Optional[str]] = mapped_column(String(128), nullable=True)
    prompt_chars: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    completion_chars: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    duration_ms: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="completed")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, index=True)

    deployments: Mapped[List["SoftwareDeployment"]] = relationship(
        "SoftwareDeployment", back_populates="package"
    )


class SoftwareDeployment(Base):
    __tablename__ = "software_deployments"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    package_id: Mapped[Optional[int]] = mapped_column(
        Integer, ForeignKey("software_packages.id", ondelete="SET NULL"), nullable=True, index=True
    )
    package_name: Mapped[str] = mapped_column(String(128), nullable=False)
    package_version: Mapped[str] = mapped_column(String(64), nullable=False)
    target_os: Mapped[str] = mapped_column(String(32), nullable=False)
    install_mode: Mapped[str] = mapped_column(String(32), nullable=False, default="install")  # install, upgrade, reinstall
    target_hosts: Mapped[str] = mapped_column(Text, nullable=False)  # JSON list of hostnames
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="queued", index=True)  # queued, running, success, failed, cancelled
    started_by: Mapped[Optional[int]] = mapped_column(
        Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True, index=True
    )
    started_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    completed_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    locked_by: Mapped[Optional[str]] = mapped_column(String(128), nullable=True)
    locked_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

    package: Mapped[Optional["SoftwarePackage"]] = relationship("SoftwarePackage", back_populates="deployments")
    results: Mapped[List["SoftwareDeploymentResult"]] = relationship(
        "SoftwareDeploymentResult", back_populates="deployment", cascade="all, delete-orphan"
    )


class SoftwareDeploymentResult(Base):
    __tablename__ = "software_deployment_results"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    deployment_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("software_deployments.id", ondelete="CASCADE"), nullable=False, index=True
    )
    hostname: Mapped[str] = mapped_column(String(255), nullable=False, index=True)
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="queued")  # queued, running, success, failed, cancelled
    verification_status: Mapped[str] = mapped_column(String(32), nullable=False, default="pending")  # pending, verified, failed
    output: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    error_message: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)

    deployment: Mapped["SoftwareDeployment"] = relationship("SoftwareDeployment", back_populates="results")


class ApplicationSetting(Base):
    __tablename__ = "application_settings"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    setting_key: Mapped[str] = mapped_column(String(128), unique=True, nullable=False, index=True)
    setting_value: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)


class RoleDefinition(Base):
    __tablename__ = "role_definitions"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    name: Mapped[str] = mapped_column(String(64), unique=True, nullable=False, index=True)
    description: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    permissions: Mapped[str] = mapped_column(Text, nullable=False, default="[]")  # JSON list
    is_builtin: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class UserSession(Base):
    __tablename__ = "user_sessions"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    user_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    jti: Mapped[str] = mapped_column(String(128), unique=True, nullable=False, index=True)
    is_revoked: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class ApprovalRequest(Base):
    __tablename__ = "approval_requests"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    request_type: Mapped[str] = mapped_column(String(64), nullable=False)  # software_deploy, destructive_playbook, schedule
    target_id: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    target_name: Mapped[str] = mapped_column(String(255), nullable=False)
    requested_by: Mapped[int] = mapped_column(
        Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    approved_by: Mapped[Optional[int]] = mapped_column(
        Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="pending", index=True)  # pending, approved, rejected
    reason: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    decided_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)


class EncryptedSecret(Base):
    __tablename__ = "encrypted_secrets"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    name: Mapped[str] = mapped_column(String(128), unique=True, nullable=False, index=True)
    secret_type: Mapped[str] = mapped_column(String(64), nullable=False, default="api_token")
    encrypted_value: Mapped[str] = mapped_column(Text, nullable=False)
    created_by: Mapped[Optional[int]] = mapped_column(
        Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    last_rotated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)


class BackupRecord(Base):
    __tablename__ = "backup_records"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    filename: Mapped[str] = mapped_column(String(255), nullable=False)
    file_path: Mapped[str] = mapped_column(String(512), nullable=False)
    size_bytes: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    sha256_checksum: Mapped[str] = mapped_column(String(64), nullable=False)
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="verified")
    created_by: Mapped[Optional[int]] = mapped_column(
        Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class ZabbixConfig(Base):
    __tablename__ = "zabbix_configs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    server_url: Mapped[str] = mapped_column(String(512), nullable=False)
    encrypted_token: Mapped[str] = mapped_column(Text, nullable=False)
    api_version: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    is_connected: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    verify_tls: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    timeout_seconds: Mapped[int] = mapped_column(Integer, nullable=False, default=15)
    last_checked_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)


class ZabbixHostMapping(Base):
    __tablename__ = "zabbix_host_mappings"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    zabbix_host_id: Mapped[str] = mapped_column(String(64), unique=True, nullable=False, index=True)
    zabbix_host_name: Mapped[str] = mapped_column(String(255), nullable=False)
    technical_name: Mapped[str] = mapped_column(String(255), nullable=False)
    availability: Mapped[str] = mapped_column(String(32), nullable=False, default="unknown")  # available, unavailable, unknown
    inventory_host_id: Mapped[Optional[int]] = mapped_column(
        Integer, ForeignKey("inventory_hosts.id", ondelete="SET NULL"), unique=True, nullable=True, index=True
    )
    last_synced_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class ZabbixProblem(Base):
    __tablename__ = "zabbix_problems"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    event_id: Mapped[str] = mapped_column(String(64), unique=True, nullable=False, index=True)
    zabbix_host_id: Mapped[Optional[str]] = mapped_column(String(64), nullable=True, index=True)
    hostname: Mapped[str] = mapped_column(String(255), nullable=False)
    problem_name: Mapped[str] = mapped_column(String(512), nullable=False)
    severity: Mapped[str] = mapped_column(String(32), nullable=False, default="warning")  # disaster, high, average, warning, info
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="problem")  # problem, resolved
    acknowledged: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    tags: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    occurred_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    remediation_job_id: Mapped[Optional[int]] = mapped_column(
        Integer, ForeignKey("jobs.id", ondelete="SET NULL"), nullable=True
    )


class HostEnrollment(Base):
    __tablename__ = "host_enrollments"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    hostname: Mapped[str] = mapped_column(String(255), nullable=False, index=True)
    ip_address: Mapped[str] = mapped_column(String(64), nullable=False)
    os_type: Mapped[str] = mapped_column(String(32), nullable=False)  # windows, linux
    username: Mapped[str] = mapped_column(String(128), nullable=False)
    port: Mapped[int] = mapped_column(Integer, nullable=False)
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="validating", index=True)
    step_detail: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    error_message: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    inventory_host_id: Mapped[Optional[int]] = mapped_column(
        Integer, ForeignKey("inventory_hosts.id", ondelete="SET NULL"), nullable=True
    )
    created_by: Mapped[Optional[int]] = mapped_column(
        Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)



# ---------------------------------------------------------------------------
# AI Command Center Models
# ---------------------------------------------------------------------------

class AIProvider(Base):
    __tablename__ = "ai_providers"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    name: Mapped[str] = mapped_column(String(128), unique=True, nullable=False, index=True)
    provider_type: Mapped[str] = mapped_column(String(32), nullable=False, default="ollama")  # ollama, openai_compatible, openai, anthropic
    base_url: Mapped[str] = mapped_column(String(512), nullable=False)
    encrypted_api_key: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    is_local: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True, server_default="1")
    is_enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True, server_default="1")
    is_default: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default="0")
    timeout_seconds: Mapped[int] = mapped_column(Integer, nullable=False, default=60, server_default="60")
    temperature: Mapped[float] = mapped_column(Float, nullable=False, default=0.2, server_default="0.2")
    context_limit: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    health_status: Mapped[str] = mapped_column(String(32), nullable=False, default="unknown", server_default="unknown")
    last_error: Mapped[Optional[str]] = mapped_column(String(512), nullable=True)
    last_checked_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    created_by: Mapped[Optional[int]] = mapped_column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)

    models: Mapped[List["AIModel"]] = relationship("AIModel", back_populates="provider", cascade="all, delete-orphan")


class AIModel(Base):
    __tablename__ = "ai_models"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    provider_id: Mapped[int] = mapped_column(Integer, ForeignKey("ai_providers.id", ondelete="CASCADE"), nullable=False, index=True)
    model_name: Mapped[str] = mapped_column(String(255), nullable=False, index=True)
    display_name: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    is_default: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default="0")
    context_limit: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    supports_tools: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True, server_default="1")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

    provider: Mapped["AIProvider"] = relationship("AIProvider", back_populates="models")


class AISkill(Base):
    __tablename__ = "ai_skills"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    slug: Mapped[str] = mapped_column(String(128), unique=True, nullable=False, index=True)
    name: Mapped[str] = mapped_column(String(128), nullable=False)
    description: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    instructions_md: Mapped[str] = mapped_column(Text, nullable=False)
    allowed_roles_json: Mapped[str] = mapped_column(Text, nullable=False, default='["administrator","operator","viewer"]')
    is_builtin: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True, server_default="1")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)


class AIAgent(Base):
    __tablename__ = "ai_agents"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    slug: Mapped[str] = mapped_column(String(128), unique=True, nullable=False, index=True)
    name: Mapped[str] = mapped_column(String(128), nullable=False)
    description: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    system_instructions: Mapped[str] = mapped_column(Text, nullable=False)
    provider_id: Mapped[Optional[int]] = mapped_column(Integer, ForeignKey("ai_providers.id", ondelete="SET NULL"), nullable=True, index=True)
    model_name: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    enabled_tools_json: Mapped[str] = mapped_column(Text, nullable=False, default="[]")
    permission_profile: Mapped[str] = mapped_column(String(32), nullable=False, default="read_only", server_default="read_only")
    skill_slugs_json: Mapped[str] = mapped_column(Text, nullable=False, default="[]")
    is_builtin: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default="0")
    is_enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True, server_default="1")
    created_by: Mapped[Optional[int]] = mapped_column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)


class AIPermission(Base):
    __tablename__ = "ai_permissions"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    role: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    tool_name: Mapped[str] = mapped_column(String(128), nullable=False, index=True)
    risk_level: Mapped[str] = mapped_column(String(32), nullable=False, default="read_only")
    allowed: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True, server_default="1")
    requires_approval: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default="0")
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)


class AISession(Base):
    __tablename__ = "ai_sessions"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    session_uuid: Mapped[str] = mapped_column(String(64), unique=True, nullable=False, index=True)
    title: Mapped[str] = mapped_column(String(255), nullable=False, default="New conversation")
    user_id: Mapped[int] = mapped_column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    agent_id: Mapped[Optional[int]] = mapped_column(Integer, ForeignKey("ai_agents.id", ondelete="SET NULL"), nullable=True, index=True)
    provider_id: Mapped[Optional[int]] = mapped_column(Integer, ForeignKey("ai_providers.id", ondelete="SET NULL"), nullable=True, index=True)
    model_name: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    host_id: Mapped[Optional[int]] = mapped_column(Integer, ForeignKey("inventory_hosts.id", ondelete="SET NULL"), nullable=True, index=True)
    is_archived: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default="0", index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow, index=True)

    messages: Mapped[List["AIMessage"]] = relationship("AIMessage", back_populates="session", cascade="all, delete-orphan", order_by="AIMessage.id.asc()")
    tool_calls: Mapped[List["AIToolCall"]] = relationship("AIToolCall", back_populates="session", cascade="all, delete-orphan", order_by="AIToolCall.id.asc()")


class AIMessage(Base):
    __tablename__ = "ai_messages"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    session_id: Mapped[int] = mapped_column(Integer, ForeignKey("ai_sessions.id", ondelete="CASCADE"), nullable=False, index=True)
    role: Mapped[str] = mapped_column(String(24), nullable=False)  # user, assistant, system, tool
    content: Mapped[str] = mapped_column(Text, nullable=False, default="")
    plan_summary: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    slash_command: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="completed", server_default="completed")
    model_name: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

    session: Mapped["AISession"] = relationship("AISession", back_populates="messages")


class AIToolCall(Base):
    __tablename__ = "ai_tool_calls"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    session_id: Mapped[int] = mapped_column(Integer, ForeignKey("ai_sessions.id", ondelete="CASCADE"), nullable=False, index=True)
    message_id: Mapped[Optional[int]] = mapped_column(Integer, ForeignKey("ai_messages.id", ondelete="SET NULL"), nullable=True, index=True)
    tool_name: Mapped[str] = mapped_column(String(128), nullable=False, index=True)
    risk_level: Mapped[str] = mapped_column(String(32), nullable=False, default="read_only")
    arguments_json: Mapped[str] = mapped_column(Text, nullable=False, default="{}")
    result_json: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="pending_approval", index=True)
    error_message: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    duration_ms: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    completed_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)

    session: Mapped["AISession"] = relationship("AISession", back_populates="tool_calls")


class AIApproval(Base):
    __tablename__ = "ai_approvals"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    tool_call_id: Mapped[int] = mapped_column(Integer, ForeignKey("ai_tool_calls.id", ondelete="CASCADE"), unique=True, nullable=False, index=True)
    session_id: Mapped[int] = mapped_column(Integer, ForeignKey("ai_sessions.id", ondelete="CASCADE"), nullable=False, index=True)
    requested_by_id: Mapped[Optional[int]] = mapped_column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True, index=True)
    reviewed_by_id: Mapped[Optional[int]] = mapped_column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    risk_level: Mapped[str] = mapped_column(String(32), nullable=False, default="requires_approval")
    summary: Mapped[str] = mapped_column(String(512), nullable=False)
    target_hosts: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="pending", index=True)  # pending, approved, rejected, expired
    review_note: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    reviewed_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)


class AIUsageLog(Base):
    __tablename__ = "ai_usage_logs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    session_id: Mapped[Optional[int]] = mapped_column(Integer, ForeignKey("ai_sessions.id", ondelete="SET NULL"), nullable=True, index=True)
    user_id: Mapped[Optional[int]] = mapped_column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True, index=True)
    provider_id: Mapped[Optional[int]] = mapped_column(Integer, ForeignKey("ai_providers.id", ondelete="SET NULL"), nullable=True, index=True)
    model_name: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    agent_slug: Mapped[Optional[str]] = mapped_column(String(128), nullable=True)
    prompt_chars: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    completion_chars: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    duration_ms: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="completed")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, index=True)


class OllamaConfig(Base):
    __tablename__ = "ollama_configs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    endpoint_url: Mapped[str] = mapped_column(String(512), nullable=False, default="http://localhost:11434")
    selected_model: Mapped[Optional[str]] = mapped_column(String(128), nullable=True)
    timeout_seconds: Mapped[int] = mapped_column(Integer, nullable=False, default=60)
    is_connected: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    last_checked_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)


class SshHostFingerprint(Base):
    __tablename__ = "ssh_host_fingerprints"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    host_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("inventory_hosts.id", ondelete="CASCADE"), unique=True, nullable=False, index=True
    )
    hostname: Mapped[str] = mapped_column(String(255), nullable=False)
    ip_address: Mapped[str] = mapped_column(String(64), nullable=False)
    port: Mapped[int] = mapped_column(Integer, nullable=False, default=22)
    fingerprint_sha256: Mapped[str] = mapped_column(String(128), nullable=False)
    approved_by: Mapped[Optional[int]] = mapped_column(
        Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    approved_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class RemoteTerminalSession(Base):
    __tablename__ = "remote_terminal_sessions"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    session_uuid: Mapped[str] = mapped_column(String(64), unique=True, nullable=False, index=True)
    host_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("inventory_hosts.id", ondelete="CASCADE"), nullable=False, index=True
    )
    user_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    profile_id: Mapped[Optional[int]] = mapped_column(
        Integer, ForeignKey("connection_profiles.id", ondelete="SET NULL"), nullable=True, index=True
    )
    ssh_username: Mapped[str] = mapped_column(String(128), nullable=False)
    ssh_port: Mapped[int] = mapped_column(Integer, nullable=False, default=22)
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="pending", index=True)  # pending, active, closed, timeout, failed
    ws_ticket_hash: Mapped[Optional[str]] = mapped_column(String(64), nullable=True, index=True)
    ws_ticket_expires_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    ended_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    close_reason: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)


class ConnectionProfile(Base):
    __tablename__ = "connection_profiles"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    name: Mapped[str] = mapped_column(String(128), unique=True, nullable=False, index=True)
    host_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("inventory_hosts.id", ondelete="CASCADE"), nullable=False, index=True
    )
    ssh_username: Mapped[str] = mapped_column(String(128), nullable=False)
    ssh_port: Mapped[int] = mapped_column(Integer, nullable=False, default=22)
    auth_method: Mapped[str] = mapped_column(String(32), nullable=False, default="ssh_key")
    font_size: Mapped[int] = mapped_column(Integer, nullable=False, default=13)
    is_favorite: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default="0")
    description: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    tags: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    encrypted_password: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    encrypted_private_key: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    encrypted_passphrase: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    last_connected_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    created_by: Mapped[Optional[int]] = mapped_column(
        Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class RdpConnectionProfile(Base):
    __tablename__ = "rdp_connection_profiles"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    name: Mapped[str] = mapped_column(String(128), unique=True, nullable=False, index=True)
    host_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("inventory_hosts.id", ondelete="CASCADE"), nullable=False, index=True
    )
    rdp_port: Mapped[int] = mapped_column(Integer, nullable=False, default=3389)
    username: Mapped[str] = mapped_column(String(128), nullable=False)
    encrypted_password: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    domain: Mapped[Optional[str]] = mapped_column(String(128), nullable=True)
    resolution: Mapped[str] = mapped_column(String(32), nullable=False, default="1920x1080")
    color_depth: Mapped[int] = mapped_column(Integer, nullable=False, default=24)
    clipboard_enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    file_transfer_enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    nla_enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    is_favorite: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    last_connected_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    created_by: Mapped[Optional[int]] = mapped_column(
        Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class SshTunnelProfile(Base):
    __tablename__ = "ssh_tunnel_profiles"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    name: Mapped[str] = mapped_column(String(128), unique=True, nullable=False, index=True)
    host_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("inventory_hosts.id", ondelete="CASCADE"), nullable=False, index=True
    )
    profile_id: Mapped[Optional[int]] = mapped_column(
        Integer, ForeignKey("connection_profiles.id", ondelete="SET NULL"), nullable=True, index=True
    )
    ssh_username: Mapped[str] = mapped_column(String(128), nullable=False)
    ssh_port: Mapped[int] = mapped_column(Integer, nullable=False, default=22)
    tunnel_type: Mapped[str] = mapped_column(String(16), nullable=False)  # local, remote, dynamic
    bind_address: Mapped[str] = mapped_column(String(64), nullable=False, default="127.0.0.1")
    listen_port: Mapped[int] = mapped_column(Integer, nullable=False)
    target_host: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    target_port: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="stopped")  # stopped, active, failed
    active_tunnel_id: Mapped[Optional[str]] = mapped_column(String(64), nullable=True, index=True)
    last_started_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    last_error: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    created_by: Mapped[Optional[int]] = mapped_column(
        Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True, index=True
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class SftpTransferLog(Base):
    __tablename__ = "sftp_transfer_logs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    host_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("inventory_hosts.id", ondelete="CASCADE"), nullable=False, index=True
    )
    user_id: Mapped[Optional[int]] = mapped_column(
        Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True, index=True
    )
    profile_id: Mapped[Optional[int]] = mapped_column(
        Integer, ForeignKey("connection_profiles.id", ondelete="SET NULL"), nullable=True
    )
    operation: Mapped[str] = mapped_column(String(32), nullable=False)  # upload, download, mkdir, rename, chmod, delete
    remote_path: Mapped[str] = mapped_column(String(512), nullable=False)
    size_bytes: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="success")  # success, failed, cancelled
    error_message: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class RdpSession(Base):
    __tablename__ = "rdp_sessions"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    session_uuid: Mapped[str] = mapped_column(String(64), unique=True, nullable=False, index=True)
    profile_id: Mapped[Optional[int]] = mapped_column(
        Integer, ForeignKey("rdp_connection_profiles.id", ondelete="SET NULL"), nullable=True, index=True
    )
    host_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("inventory_hosts.id", ondelete="CASCADE"), nullable=False, index=True
    )
    user_id: Mapped[Optional[int]] = mapped_column(
        Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True, index=True
    )
    guacamole_connection_id: Mapped[str] = mapped_column(String(255), nullable=False)
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="active", index=True)  # active, closed, failed
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    ended_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    close_reason: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)


class VncConnectionProfile(Base):
    __tablename__ = "vnc_connection_profiles"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    name: Mapped[str] = mapped_column(String(128), unique=True, nullable=False, index=True)
    host_id: Mapped[Optional[int]] = mapped_column(
        Integer, ForeignKey("inventory_hosts.id", ondelete="SET NULL"), nullable=True, index=True
    )
    host_source: Mapped[str] = mapped_column(String(16), nullable=False, default="inventory")  # inventory, manual
    target_host: Mapped[str] = mapped_column(String(255), nullable=False)
    vnc_port: Mapped[int] = mapped_column(Integer, nullable=False, default=5900)
    display_number: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    server_type: Mapped[str] = mapped_column(String(32), nullable=False, default="tigervnc")
    auth_mode: Mapped[str] = mapped_column(String(32), nullable=False, default="vnc_password")
    encryption_mode: Mapped[str] = mapped_column(String(32), nullable=False, default="standard")
    ssh_profile_id: Mapped[Optional[int]] = mapped_column(
        Integer, ForeignKey("connection_profiles.id", ondelete="SET NULL"), nullable=True, index=True
    )
    remote_vnc_host: Mapped[str] = mapped_column(
        String(255), nullable=False, default="127.0.0.1", server_default="127.0.0.1"
    )
    username: Mapped[Optional[str]] = mapped_column(String(128), nullable=True)
    encrypted_password: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    color_depth: Mapped[int] = mapped_column(Integer, nullable=False, default=24)
    clipboard_enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    read_only: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    compress_level: Mapped[int] = mapped_column(Integer, nullable=False, default=5)
    cursor_mode: Mapped[str] = mapped_column(String(16), nullable=False, default="local")
    timeout_seconds: Mapped[int] = mapped_column(Integer, nullable=False, default=15)
    is_favorite: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default="0")
    notes: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    last_connected_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    created_by: Mapped[Optional[int]] = mapped_column(
        Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True, index=True
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class VncSession(Base):
    __tablename__ = "vnc_sessions"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    session_uuid: Mapped[str] = mapped_column(String(64), unique=True, nullable=False, index=True)
    profile_id: Mapped[Optional[int]] = mapped_column(
        Integer, ForeignKey("vnc_connection_profiles.id", ondelete="SET NULL"), nullable=True, index=True
    )
    host_id: Mapped[Optional[int]] = mapped_column(
        Integer, ForeignKey("inventory_hosts.id", ondelete="SET NULL"), nullable=True, index=True
    )
    target_host: Mapped[str] = mapped_column(String(255), nullable=False)
    target_port: Mapped[int] = mapped_column(Integer, nullable=False)
    user_id: Mapped[Optional[int]] = mapped_column(
        Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True, index=True
    )
    guacamole_connection_id: Mapped[str] = mapped_column(String(255), nullable=False)
    tunnel_id: Mapped[Optional[str]] = mapped_column(String(64), nullable=True, index=True)
    tunnel_bind_host: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    tunnel_local_port: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="active", index=True)
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    ended_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    close_reason: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)


class PendingTokenRevocation(Base):
    """Durable, Fernet-encrypted queue for retrying failed Guacamole token revocations."""

    __tablename__ = "pending_token_revocations"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    session_uuid: Mapped[str] = mapped_column(String(64), unique=True, nullable=False, index=True)
    protocol: Mapped[str] = mapped_column(String(16), nullable=False, default="rdp", server_default="rdp")
    encrypted_token: Mapped[str] = mapped_column(Text, nullable=False)
    attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    last_error: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    next_retry_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)


# ---------------------------------------------------------------------------
# AI Command Center Models
# ---------------------------------------------------------------------------

class AIProvider(Base):
    __tablename__ = "ai_providers"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    name: Mapped[str] = mapped_column(String(128), unique=True, nullable=False, index=True)
    provider_type: Mapped[str] = mapped_column(String(32), nullable=False, default="ollama")  # ollama, openai_compatible, openai, anthropic
    base_url: Mapped[str] = mapped_column(String(512), nullable=False)
    encrypted_api_key: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    is_local: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True, server_default="1")
    is_enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True, server_default="1")
    is_default: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default="0")
    timeout_seconds: Mapped[int] = mapped_column(Integer, nullable=False, default=60, server_default="60")
    temperature: Mapped[float] = mapped_column(Float, nullable=False, default=0.2, server_default="0.2")
    context_limit: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    health_status: Mapped[str] = mapped_column(String(32), nullable=False, default="unknown", server_default="unknown")
    last_error: Mapped[Optional[str]] = mapped_column(String(512), nullable=True)
    last_checked_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    created_by: Mapped[Optional[int]] = mapped_column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)

    models: Mapped[List["AIModel"]] = relationship("AIModel", back_populates="provider", cascade="all, delete-orphan")


class AIModel(Base):
    __tablename__ = "ai_models"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    provider_id: Mapped[int] = mapped_column(Integer, ForeignKey("ai_providers.id", ondelete="CASCADE"), nullable=False, index=True)
    model_name: Mapped[str] = mapped_column(String(255), nullable=False, index=True)
    display_name: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    is_default: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default="0")
    context_limit: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    supports_tools: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True, server_default="1")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

    provider: Mapped["AIProvider"] = relationship("AIProvider", back_populates="models")


class AISkill(Base):
    __tablename__ = "ai_skills"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    slug: Mapped[str] = mapped_column(String(128), unique=True, nullable=False, index=True)
    name: Mapped[str] = mapped_column(String(128), nullable=False)
    description: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    instructions_md: Mapped[str] = mapped_column(Text, nullable=False)
    allowed_roles_json: Mapped[str] = mapped_column(Text, nullable=False, default='["administrator","operator","viewer"]')
    is_builtin: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True, server_default="1")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)


class AIAgent(Base):
    __tablename__ = "ai_agents"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    slug: Mapped[str] = mapped_column(String(128), unique=True, nullable=False, index=True)
    name: Mapped[str] = mapped_column(String(128), nullable=False)
    description: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    system_instructions: Mapped[str] = mapped_column(Text, nullable=False)
    provider_id: Mapped[Optional[int]] = mapped_column(Integer, ForeignKey("ai_providers.id", ondelete="SET NULL"), nullable=True, index=True)
    model_name: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    enabled_tools_json: Mapped[str] = mapped_column(Text, nullable=False, default="[]")
    permission_profile: Mapped[str] = mapped_column(String(32), nullable=False, default="read_only", server_default="read_only")
    skill_slugs_json: Mapped[str] = mapped_column(Text, nullable=False, default="[]")
    is_builtin: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default="0")
    is_enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True, server_default="1")
    created_by: Mapped[Optional[int]] = mapped_column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)


class AIPermission(Base):
    __tablename__ = "ai_permissions"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    role: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    tool_name: Mapped[str] = mapped_column(String(128), nullable=False, index=True)
    risk_level: Mapped[str] = mapped_column(String(32), nullable=False, default="read_only")
    allowed: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True, server_default="1")
    requires_approval: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default="0")
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)


class AISession(Base):
    __tablename__ = "ai_sessions"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    session_uuid: Mapped[str] = mapped_column(String(64), unique=True, nullable=False, index=True)
    title: Mapped[str] = mapped_column(String(255), nullable=False, default="New conversation")
    user_id: Mapped[int] = mapped_column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    agent_id: Mapped[Optional[int]] = mapped_column(Integer, ForeignKey("ai_agents.id", ondelete="SET NULL"), nullable=True, index=True)
    provider_id: Mapped[Optional[int]] = mapped_column(Integer, ForeignKey("ai_providers.id", ondelete="SET NULL"), nullable=True, index=True)
    model_name: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    host_id: Mapped[Optional[int]] = mapped_column(Integer, ForeignKey("inventory_hosts.id", ondelete="SET NULL"), nullable=True, index=True)
    is_archived: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default="0", index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow, index=True)

    messages: Mapped[List["AIMessage"]] = relationship("AIMessage", back_populates="session", cascade="all, delete-orphan", order_by="AIMessage.id.asc()")
    tool_calls: Mapped[List["AIToolCall"]] = relationship("AIToolCall", back_populates="session", cascade="all, delete-orphan", order_by="AIToolCall.id.asc()")


class AIMessage(Base):
    __tablename__ = "ai_messages"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    session_id: Mapped[int] = mapped_column(Integer, ForeignKey("ai_sessions.id", ondelete="CASCADE"), nullable=False, index=True)
    role: Mapped[str] = mapped_column(String(24), nullable=False)  # user, assistant, system, tool
    content: Mapped[str] = mapped_column(Text, nullable=False, default="")
    plan_summary: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    slash_command: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="completed", server_default="completed")
    model_name: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

    session: Mapped["AISession"] = relationship("AISession", back_populates="messages")


class AIToolCall(Base):
    __tablename__ = "ai_tool_calls"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    session_id: Mapped[int] = mapped_column(Integer, ForeignKey("ai_sessions.id", ondelete="CASCADE"), nullable=False, index=True)
    message_id: Mapped[Optional[int]] = mapped_column(Integer, ForeignKey("ai_messages.id", ondelete="SET NULL"), nullable=True, index=True)
    tool_name: Mapped[str] = mapped_column(String(128), nullable=False, index=True)
    risk_level: Mapped[str] = mapped_column(String(32), nullable=False, default="read_only")
    arguments_json: Mapped[str] = mapped_column(Text, nullable=False, default="{}")
    result_json: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="pending_approval", index=True)
    error_message: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    duration_ms: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    completed_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)

    session: Mapped["AISession"] = relationship("AISession", back_populates="tool_calls")


class AIApproval(Base):
    __tablename__ = "ai_approvals"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    tool_call_id: Mapped[int] = mapped_column(Integer, ForeignKey("ai_tool_calls.id", ondelete="CASCADE"), unique=True, nullable=False, index=True)
    session_id: Mapped[int] = mapped_column(Integer, ForeignKey("ai_sessions.id", ondelete="CASCADE"), nullable=False, index=True)
    requested_by_id: Mapped[Optional[int]] = mapped_column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True, index=True)
    reviewed_by_id: Mapped[Optional[int]] = mapped_column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    risk_level: Mapped[str] = mapped_column(String(32), nullable=False, default="requires_approval")
    summary: Mapped[str] = mapped_column(String(512), nullable=False)
    target_hosts: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="pending", index=True)  # pending, approved, rejected, expired
    review_note: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    reviewed_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)


class AIUsageLog(Base):
    __tablename__ = "ai_usage_logs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    session_id: Mapped[Optional[int]] = mapped_column(Integer, ForeignKey("ai_sessions.id", ondelete="SET NULL"), nullable=True, index=True)
    user_id: Mapped[Optional[int]] = mapped_column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True, index=True)
    provider_id: Mapped[Optional[int]] = mapped_column(Integer, ForeignKey("ai_providers.id", ondelete="SET NULL"), nullable=True, index=True)
    model_name: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    agent_slug: Mapped[Optional[str]] = mapped_column(String(128), nullable=True)
    prompt_chars: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    completion_chars: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    duration_ms: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="completed")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, index=True)
