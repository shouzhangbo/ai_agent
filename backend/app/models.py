from datetime import datetime, timezone

from sqlalchemy import (
    BigInteger,
    Boolean,
    Column,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    JSON,
    String,
    Text,
    UniqueConstraint,
)

from app.db import Base


def utcnow() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


class AgentProfile(Base):
    __tablename__ = "agent_profiles"
    __table_args__ = (UniqueConstraint("tenant_id", "name", name="uk_profile_name"),)
    id = Column(String(36), primary_key=True)
    tenant_id = Column(String(36), nullable=False, index=True)
    name = Column(String(200), nullable=False)
    description = Column(String(1000), nullable=True)
    system_prompt = Column(Text, nullable=True)
    model_config = Column(JSON, nullable=True)
    tool_allowlist = Column(JSON, nullable=True)
    budget_json = Column(JSON, nullable=True)
    status = Column(String(32), nullable=False, default="active")
    created_at = Column(DateTime, nullable=False, default=utcnow)
    updated_at = Column(DateTime, nullable=False, default=utcnow, onupdate=utcnow)


class Tenant(Base):
    __tablename__ = "tenants"
    id = Column(String(36), primary_key=True)
    name = Column(String(200), nullable=False)
    status = Column(String(32), nullable=False, default="active")
    limits_json = Column(JSON, nullable=True)
    created_at = Column(DateTime, nullable=False, default=utcnow)


class Principal(Base):
    __tablename__ = "principals"
    __table_args__ = (UniqueConstraint("tenant_id", "subject", name="uk_principal_subject"),)
    id = Column(String(36), primary_key=True)
    tenant_id = Column(String(36), nullable=False, index=True)
    subject = Column(String(255), nullable=False)
    roles = Column(JSON, nullable=False, default=list)
    status = Column(String(32), nullable=False, default="active")
    created_at = Column(DateTime, nullable=False, default=utcnow)


class Workspace(Base):
    __tablename__ = "workspaces"
    id = Column(String(36), primary_key=True)
    tenant_id = Column(String(36), nullable=False, index=True)
    name = Column(String(200), nullable=False)
    storage_uri = Column(String(512), nullable=True)
    quota_bytes = Column(BigInteger, nullable=True)
    created_at = Column(DateTime, nullable=False, default=utcnow)


class Execution(Base):
    __tablename__ = "executions"
    __table_args__ = (
        UniqueConstraint("tenant_id", "workflow_id", name="uk_exec_workflow"),
        Index("idx_exec_tenant_created", "tenant_id", "created_at"),
        Index("idx_exec_status_updated", "status", "updated_at"),
    )
    id = Column(String(36), primary_key=True)
    tenant_id = Column(String(36), nullable=False, index=True)
    created_by = Column(String(36), nullable=True)
    workspace_id = Column(String(36), nullable=True)
    schedule_run_id = Column(String(36), nullable=True)
    workflow_id = Column(String(255), nullable=False)
    workflow_version = Column(String(64), nullable=False)
    application_version = Column(String(64), nullable=False)
    host_type = Column(String(16), nullable=False, default="cloud")
    host_device_id = Column(String(64), nullable=True)
    host_epoch = Column(Integer, nullable=False, default=1)
    suspended_at = Column(DateTime, nullable=True)
    status = Column(String(32), nullable=False, default="PENDING")
    prompt = Column(Text, nullable=False)
    input_json = Column(JSON, nullable=True)
    agent_profile_id = Column(String(36), nullable=True)
    max_duration_seconds = Column(Integer, nullable=False, default=2592000)
    pause_requested_at = Column(DateTime, nullable=True)
    cancel_requested_at = Column(DateTime, nullable=True)
    started_at = Column(DateTime, nullable=True)
    finished_at = Column(DateTime, nullable=True)
    last_event_seq = Column(BigInteger, nullable=False, default=0)
    events_pruned_seq = Column(BigInteger, nullable=False, default=0)
    result_json = Column(JSON, nullable=True)
    error_json = Column(JSON, nullable=True)
    created_at = Column(DateTime, nullable=False, default=utcnow)
    updated_at = Column(DateTime, nullable=False, default=utcnow, onupdate=utcnow)


class ExecutionStep(Base):
    __tablename__ = "execution_steps"
    __table_args__ = (
        UniqueConstraint("execution_id", "logical_step_id", name="uk_step_logical"),
    )
    id = Column(String(36), primary_key=True)
    tenant_id = Column(String(36), nullable=False, index=True)
    execution_id = Column(String(36), nullable=False, index=True)
    task_id = Column(String(36), nullable=True)
    logical_step_id = Column(String(255), nullable=False)
    step_type = Column(String(32), nullable=False)
    status = Column(String(32), nullable=False, default="PENDING")
    attempt = Column(Integer, nullable=False, default=0)
    input_hash = Column(String(64), nullable=True)
    output_ref = Column(String(512), nullable=True)
    output_summary = Column(JSON, nullable=True)
    started_at = Column(DateTime, nullable=True)
    finished_at = Column(DateTime, nullable=True)
    duration_ms = Column(Integer, nullable=True)
    error_json = Column(JSON, nullable=True)
    created_at = Column(DateTime, nullable=False, default=utcnow)
    updated_at = Column(DateTime, nullable=False, default=utcnow, onupdate=utcnow)


class Event(Base):
    __tablename__ = "events"
    __table_args__ = (
        UniqueConstraint("execution_id", "seq", name="uk_event_seq"),
        Index("idx_event_exec_id", "execution_id", "id"),
        Index("idx_event_created", "created_at"),
    )
    id = Column(
        BigInteger().with_variant(Integer, "sqlite"),
        primary_key=True,
        autoincrement=True,
    )
    tenant_id = Column(String(36), nullable=False, index=True)
    execution_id = Column(String(36), nullable=False)
    seq = Column(BigInteger, nullable=False)
    type = Column(String(64), nullable=False)
    schema_version = Column(Integer, nullable=False, default=1)
    payload_json = Column(JSON, nullable=False)
    trace_id = Column(String(64), nullable=True)
    created_at = Column(DateTime, nullable=False, default=utcnow)


class Outbox(Base):
    __tablename__ = "outbox"
    __table_args__ = (Index("idx_outbox_unpublished", "published_at", "event_id"),)
    event_id = Column(BigInteger, ForeignKey("events.id"), primary_key=True)
    published_at = Column(DateTime, nullable=True)
    attempts = Column(Integer, nullable=False, default=0)
    last_error = Column(String(1024), nullable=True)


class WorkflowDispatch(Base):
    __tablename__ = "workflow_dispatches"
    __table_args__ = (
        UniqueConstraint("tenant_id", "kind", "aggregate_id", "workflow_id", name="uk_dispatch"),
        Index("idx_dispatch_claim", "status", "created_at"),
    )
    id = Column(String(36), primary_key=True)
    tenant_id = Column(String(36), nullable=False, index=True)
    kind = Column(String(32), nullable=False)
    aggregate_id = Column(String(36), nullable=False)
    workflow_id = Column(String(255), nullable=False)
    payload_json = Column(JSON, nullable=True)
    status = Column(String(32), nullable=False, default="pending")
    cancel_requested_at = Column(DateTime, nullable=True)
    claimed_at = Column(DateTime, nullable=True)
    submitted_at = Column(DateTime, nullable=True)
    attempts = Column(Integer, nullable=False, default=0)
    last_error = Column(String(1024), nullable=True)
    created_at = Column(DateTime, nullable=False, default=utcnow)


class IdempotencyRecord(Base):
    __tablename__ = "idempotency_records"
    __table_args__ = (
        UniqueConstraint("tenant_id", "operation", "idempotency_key", name="uk_idem"),
    )
    id = Column(String(36), primary_key=True)
    tenant_id = Column(String(36), nullable=False, index=True)
    execution_id = Column(String(36), nullable=True)
    operation = Column(String(64), nullable=False)
    idempotency_key = Column(String(255), nullable=False)
    request_hash = Column(String(64), nullable=False)
    status = Column(String(16), nullable=False, default="pending")
    response_ref = Column(String(512), nullable=True)
    provider_request_id = Column(String(255), nullable=True)
    expires_at = Column(DateTime, nullable=True)
    created_at = Column(DateTime, nullable=False, default=utcnow)


class Approval(Base):
    __tablename__ = "approvals"
    id = Column(String(36), primary_key=True)
    tenant_id = Column(String(36), nullable=False, index=True)
    execution_id = Column(String(36), nullable=False, index=True)
    step_id = Column(String(36), nullable=True)
    status = Column(String(32), nullable=False, default="WAITING")
    question = Column(Text, nullable=True)
    input_schema = Column(JSON, nullable=True)
    response_json = Column(JSON, nullable=True)
    expires_at = Column(DateTime, nullable=True)
    consumed_at = Column(DateTime, nullable=True)
    created_at = Column(DateTime, nullable=False, default=utcnow)


class Artifact(Base):
    __tablename__ = "artifacts"
    id = Column(String(36), primary_key=True)
    tenant_id = Column(String(36), nullable=False, index=True)
    execution_id = Column(String(36), nullable=False, index=True)
    workspace_id = Column(String(36), nullable=True)
    object_key = Column(String(512), nullable=False)
    file_name = Column(String(255), nullable=True)
    mime_type = Column(String(128), nullable=True)
    size_bytes = Column(BigInteger, nullable=True)
    sha256 = Column(String(64), nullable=True)
    metadata_json = Column(JSON, nullable=True)
    created_at = Column(DateTime, nullable=False, default=utcnow)


class McpServer(Base):
    __tablename__ = "mcp_servers"
    id = Column(String(36), primary_key=True)
    tenant_id = Column(String(36), nullable=False, index=True)
    name = Column(String(200), nullable=False)
    endpoint = Column(String(1024), nullable=False)
    transport = Column(String(32), nullable=False, default="streamable_http")
    auth_secret_ref = Column(String(255), nullable=True)
    health = Column(String(32), nullable=False, default="unknown")
    capabilities_json = Column(JSON, nullable=True)
    created_at = Column(DateTime, nullable=False, default=utcnow)


class McpTool(Base):
    __tablename__ = "mcp_tools"
    __table_args__ = (UniqueConstraint("server_id", "tool_name", name="uk_mcp_tool"),)
    server_id = Column(String(36), primary_key=True)
    tool_name = Column(String(128), primary_key=True)
    namespaced_name = Column(String(255), nullable=False, index=True)
    input_schema = Column(JSON, nullable=True)
    output_schema = Column(JSON, nullable=True)
    risk_level = Column(String(16), nullable=False, default="medium")
    fingerprint = Column(String(64), nullable=False)
    enabled = Column(Boolean, nullable=False, default=True)
    last_seen_at = Column(DateTime, nullable=True)


class ToolInvocation(Base):
    __tablename__ = "tool_invocations"
    id = Column(String(36), primary_key=True)
    tenant_id = Column(String(36), nullable=False, index=True)
    execution_id = Column(String(36), nullable=False, index=True)
    step_id = Column(String(36), nullable=True)
    server_id = Column(String(36), nullable=True)
    tool_name = Column(String(128), nullable=False)
    risk_level = Column(String(16), nullable=False, default="medium")
    status = Column(String(32), nullable=False, default="RUNNING")
    input_hash = Column(String(64), nullable=True)
    input_redacted = Column(JSON, nullable=True)
    output_summary = Column(JSON, nullable=True)
    duration_ms = Column(Integer, nullable=True)
    error_json = Column(JSON, nullable=True)
    created_at = Column(DateTime, nullable=False, default=utcnow)


class EventInbox(Base):
    __tablename__ = "event_inbox"
    __table_args__ = (
        UniqueConstraint("tenant_id", "source", "external_id", name="uk_inbox_external"),
        Index("idx_inbox_status_received", "status", "received_at"),
    )
    id = Column(String(36), primary_key=True)
    tenant_id = Column(String(36), nullable=False, index=True)
    source = Column(String(64), nullable=False)
    external_id = Column(String(255), nullable=False)
    event_type = Column(String(64), nullable=False)
    payload_json = Column(JSON, nullable=False)
    status = Column(String(32), nullable=False, default="received")
    attempts = Column(Integer, nullable=False, default=0)
    received_at = Column(DateTime, nullable=False, default=utcnow)


class AssistantGoal(Base):
    __tablename__ = "assistant_goals"
    id = Column(String(36), primary_key=True)
    tenant_id = Column(String(36), nullable=False, index=True)
    name = Column(String(200), nullable=False)
    description = Column(Text, nullable=True)
    trigger_json = Column(JSON, nullable=True)
    policy_json = Column(JSON, nullable=True)
    enabled = Column(Boolean, nullable=False, default=True)
    created_at = Column(DateTime, nullable=False, default=utcnow)


class AssistantCommitment(Base):
    __tablename__ = "assistant_commitments"
    id = Column(String(36), primary_key=True)
    tenant_id = Column(String(36), nullable=False, index=True)
    source_event_id = Column(String(36), nullable=True)
    who = Column(String(255), nullable=True)
    what = Column(Text, nullable=False)
    due_at = Column(DateTime, nullable=True)
    status = Column(String(32), nullable=False, default="open")
    confidence = Column(Integer, nullable=False, default=50)
    evidence_ref = Column(String(512), nullable=True)
    created_at = Column(DateTime, nullable=False, default=utcnow)


class AssistantReminder(Base):
    __tablename__ = "assistant_reminders"
    id = Column(String(36), primary_key=True)
    tenant_id = Column(String(36), nullable=False, index=True)
    commitment_id = Column(String(36), nullable=True)
    schedule = Column(String(255), nullable=True)
    channel = Column(String(64), nullable=False, default="im")
    status = Column(String(32), nullable=False, default="scheduled")
    sent_at = Column(DateTime, nullable=True)
    attempts = Column(Integer, nullable=False, default=0)
    last_error = Column(String(1024), nullable=True)
    created_at = Column(DateTime, nullable=False, default=utcnow)


class AssistantAction(Base):
    __tablename__ = "assistant_actions"
    id = Column(String(36), primary_key=True)
    tenant_id = Column(String(36), nullable=False, index=True)
    source_event_id = Column(String(36), nullable=True, index=True)
    execution_id = Column(String(36), nullable=True)
    action_type = Column(String(64), nullable=False)
    risk = Column(String(16), nullable=False, default="medium")
    approval_id = Column(String(36), nullable=True)
    status = Column(String(32), nullable=False, default="proposed")
    result_json = Column(JSON, nullable=True)
    created_at = Column(DateTime, nullable=False, default=utcnow)


class AssistantPreference(Base):
    __tablename__ = "assistant_preferences"
    tenant_id = Column(String(36), primary_key=True)
    principal_id = Column(String(36), primary_key=True)
    autonomy_level = Column(String(16), nullable=False, default="L1")
    channels_json = Column(JSON, nullable=True)
    channel_config_json = Column(JSON, nullable=True)
    quiet_hours_json = Column(JSON, nullable=True)
    daily_cap = Column(Integer, nullable=False, default=5)
    updated_at = Column(DateTime, nullable=False, default=utcnow, onupdate=utcnow)


class AssistantNotification(Base):
    __tablename__ = "assistant_notifications"
    __table_args__ = (
        Index("idx_assistant_notif_tenant_created", "tenant_id", "created_at"),
        Index("idx_assistant_notif_dedupe", "tenant_id", "dedupe_key", "channel"),
    )
    id = Column(String(36), primary_key=True)
    tenant_id = Column(String(36), nullable=False, index=True)
    principal_id = Column(String(64), nullable=True)
    source_kind = Column(String(64), nullable=True)
    source_id = Column(String(64), nullable=True)
    title = Column(String(200), nullable=False, default="")
    body = Column(Text, nullable=False, default="")
    priority = Column(String(16), nullable=False, default="normal")
    channel = Column(String(64), nullable=False)
    status = Column(String(16), nullable=False, default="pending")
    attempts = Column(Integer, nullable=False, default=0)
    last_error = Column(String(1024), nullable=True)
    dedupe_key = Column(String(255), nullable=True)
    payload_json = Column(JSON, nullable=True)
    delivered_at = Column(DateTime, nullable=True)
    read_at = Column(DateTime, nullable=True)
    created_at = Column(DateTime, nullable=False, default=utcnow)


class CapabilityConnection(Base):
    __tablename__ = "capability_connections"
    __table_args__ = (
        UniqueConstraint(
            "tenant_id",
            "principal_id",
            "kind",
            "provider",
            "name",
            name="uk_capability_connection",
        ),
    )
    id = Column(String(36), primary_key=True)
    tenant_id = Column(String(36), nullable=False, index=True)
    principal_id = Column(String(64), nullable=False, index=True)
    kind = Column(String(16), nullable=False)  # email | calendar | github
    provider = Column(String(64), nullable=False)
    name = Column(String(100), nullable=False, default="default")
    auth_type = Column(String(32), nullable=False, default="password")
    secret_ref = Column(String(255), nullable=True)
    config_json = Column(JSON, nullable=True)
    scopes_json = Column(JSON, nullable=True)
    enabled = Column(Boolean, nullable=False, default=False)
    status = Column(String(16), nullable=False, default="unconfigured")
    cursor = Column(String(255), nullable=True)
    last_sync_at = Column(DateTime, nullable=True)
    last_error = Column(String(1024), nullable=True)
    created_at = Column(DateTime, nullable=False, default=utcnow)
    updated_at = Column(DateTime, nullable=False, default=utcnow, onupdate=utcnow)


class Device(Base):
    __tablename__ = "devices"
    __table_args__ = (UniqueConstraint("tenant_id", "id", name="uk_device_tenant"),)
    id = Column(String(64), primary_key=True)
    tenant_id = Column(String(36), nullable=False, index=True)
    name = Column(String(200), nullable=True)
    os = Column(String(64), nullable=True)
    connector_version = Column(String(64), nullable=True)
    status = Column(String(32), nullable=False, default="online")
    capabilities_json = Column(JSON, nullable=True)
    last_seen_at = Column(DateTime, nullable=True)
    created_at = Column(DateTime, nullable=False, default=utcnow)


class DeviceTool(Base):
    __tablename__ = "device_tools"
    tenant_id = Column(String(36), primary_key=True)
    device_id = Column(String(64), primary_key=True)
    tool_name = Column(String(128), primary_key=True)
    read_only = Column(Boolean, nullable=False, default=True)
    require_approval = Column(Boolean, nullable=False, default=False)
    fingerprint = Column(String(128), nullable=False)
    schema_hash = Column(String(128), nullable=True)
    enabled = Column(Boolean, nullable=False, default=True)
    last_seen_at = Column(DateTime, nullable=True)


class Task(Base):
    __tablename__ = "tasks"
    __table_args__ = (
        UniqueConstraint("execution_id", "task_key", name="uk_task_key"),
    )
    id = Column(String(36), primary_key=True)
    tenant_id = Column(String(36), nullable=False, index=True)
    execution_id = Column(String(36), nullable=False, index=True)
    task_key = Column(String(128), nullable=False)
    title = Column(String(255), nullable=True)
    agent_profile_id = Column(String(36), nullable=True)
    status = Column(String(32), nullable=False, default="PENDING")
    input_json = Column(JSON, nullable=True)
    result_json = Column(JSON, nullable=True)
    retry_policy_json = Column(JSON, nullable=True)
    workflow_id = Column(String(255), nullable=True)
    created_at = Column(DateTime, nullable=False, default=utcnow)


class TaskDependency(Base):
    __tablename__ = "task_dependencies"
    tenant_id = Column(String(36), primary_key=True)
    execution_id = Column(String(36), primary_key=True)
    task_id = Column(String(36), primary_key=True)
    depends_on_task_id = Column(String(36), primary_key=True)


class AuditLog(Base):
    __tablename__ = "audit_logs"
    id = Column(String(36), primary_key=True)
    tenant_id = Column(String(36), nullable=False, index=True)
    principal_id = Column(String(36), nullable=True)
    action = Column(String(64), nullable=False)
    resource_type = Column(String(64), nullable=True)
    resource_id = Column(String(128), nullable=True)
    detail_json = Column(JSON, nullable=True)
    created_at = Column(DateTime, nullable=False, default=utcnow)


class MemoryItem(Base):
    __tablename__ = "memory_items"
    __table_args__ = (
        UniqueConstraint("tenant_id", "principal_id", "key", name="uk_memory_key"),
    )
    id = Column(String(36), primary_key=True)
    tenant_id = Column(String(36), nullable=False, index=True)
    principal_id = Column(String(36), nullable=False, index=True)
    key = Column(String(128), nullable=False)
    value_json = Column(JSON, nullable=True)
    deleted_at = Column(DateTime, nullable=True)
    created_at = Column(DateTime, nullable=False, default=utcnow)
    updated_at = Column(DateTime, nullable=False, default=utcnow, onupdate=utcnow)


class Schedule(Base):
    __tablename__ = "schedules"
    id = Column(String(36), primary_key=True)
    tenant_id = Column(String(36), nullable=False, index=True)
    workspace_id = Column(String(36), nullable=True)
    name = Column(String(200), nullable=False)
    cron = Column(String(128), nullable=False)
    timezone = Column(String(64), nullable=False, default="UTC")
    status = Column(String(32), nullable=False, default="active")
    input_template_json = Column(JSON, nullable=True)
    agent_profile_id = Column(String(36), nullable=True)
    next_run_at = Column(DateTime, nullable=True)
    created_at = Column(DateTime, nullable=False, default=utcnow)


class ScheduleRun(Base):
    __tablename__ = "schedule_runs"
    __table_args__ = (
        UniqueConstraint("schedule_id", "occurrence_key", name="uk_schedule_occurrence"),
    )
    id = Column(String(36), primary_key=True)
    tenant_id = Column(String(36), nullable=False, index=True)
    schedule_id = Column(String(36), nullable=False, index=True)
    scheduled_for = Column(DateTime, nullable=False)
    occurrence_key = Column(String(128), nullable=False)
    status = Column(String(32), nullable=False, default="CLAIMED")
    execution_id = Column(String(36), nullable=True)
    created_at = Column(DateTime, nullable=False, default=utcnow)


class Skill(Base):
    __tablename__ = "skills"
    __table_args__ = (UniqueConstraint("tenant_id", "name", name="uk_skill_name"),)
    id = Column(String(36), primary_key=True)
    tenant_id = Column(String(36), nullable=False, index=True)
    name = Column(String(60), nullable=False)
    description = Column(String(500), nullable=False)
    content_hash = Column(String(64), nullable=False)
    version = Column(Integer, nullable=False, default=1)
    body = Column(Text, nullable=False)
    permissions_json = Column(JSON, nullable=True)
    scripts_json = Column(JSON, nullable=True)
    files_json = Column(JSON, nullable=True)
    enabled = Column(Boolean, nullable=False, default=True)
    created_at = Column(DateTime, nullable=False, default=utcnow)
    updated_at = Column(DateTime, nullable=False, default=utcnow, onupdate=utcnow)


class UsageRecord(Base):
    __tablename__ = "usage_records"
    id = Column(String(36), primary_key=True)
    tenant_id = Column(String(36), nullable=False, index=True)
    execution_id = Column(String(36), nullable=True, index=True)
    step_id = Column(String(255), nullable=True)
    kind = Column(String(32), nullable=False)
    quantity = Column(BigInteger, nullable=False, default=0)
    cost_micros = Column(BigInteger, nullable=False, default=0)
    model_or_tool = Column(String(128), nullable=True)
    created_at = Column(DateTime, nullable=False, default=utcnow)


class Handoff(Base):
    __tablename__ = "handoffs"
    id = Column(String(36), primary_key=True)
    tenant_id = Column(String(36), nullable=False, index=True)
    execution_id = Column(String(36), nullable=False, index=True)
    from_host = Column(String(16), nullable=False)
    to_host = Column(String(16), nullable=False)
    from_device_id = Column(String(64), nullable=True)
    to_device_id = Column(String(64), nullable=True)
    from_epoch = Column(Integer, nullable=False)
    to_epoch = Column(Integer, nullable=False)
    package_ref = Column(String(512), nullable=True)
    package_sha256 = Column(String(64), nullable=True)
    package_json = Column(JSON, nullable=True)
    status = Column(String(32), nullable=False, default="requested")
    error_json = Column(JSON, nullable=True)
    created_at = Column(DateTime, nullable=False, default=utcnow)


class LocalInvocation(Base):
    __tablename__ = "local_invocations"
    __table_args__ = (UniqueConstraint("request_id", name="uk_local_request"),)
    id = Column(String(36), primary_key=True)
    tenant_id = Column(String(36), nullable=False, index=True)
    execution_id = Column(String(36), nullable=True, index=True)
    step_id = Column(String(255), nullable=True)
    device_id = Column(String(64), nullable=False, index=True)
    tool_name = Column(String(128), nullable=False)
    request_id = Column(String(64), nullable=False)
    status = Column(String(32), nullable=False, default="running")
    input_hash = Column(String(64), nullable=True)
    output_summary = Column(JSON, nullable=True)
    artifact_ref = Column(String(512), nullable=True)
    attempt = Column(Integer, nullable=False, default=0)
    deadline_at = Column(DateTime, nullable=True)
    error_json = Column(JSON, nullable=True)
    created_at = Column(DateTime, nullable=False, default=utcnow)
