from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field


class _Model(BaseModel):
    model_config = ConfigDict(extra="allow")


class Envelope(_Model):
    schemaVersion: int = 1
    protocolVersion: str
    type: str
    messageId: str
    requestId: str | None = None
    executionId: str | None = None
    deviceId: str | None = None
    epoch: int | None = None
    traceId: str
    ts: str
    payload: dict[str, Any]


class RegisterTool(_Model):
    name: str
    readOnly: bool
    requireApproval: bool
    fingerprint: str
    schemaHash: str | None = None


class RegisterPayload(_Model):
    deviceName: str
    os: str
    connectorVersion: str
    protocolVersion: str
    tools: list[RegisterTool]
    pendingRequestIds: list[str] = Field(default_factory=list)


class RegisterAckPayload(_Model):
    deviceId: str
    agreedProtocolVersion: str
    policy: dict[str, Any]
    serverTime: str
    resume: list[dict[str, Any]] = Field(default_factory=list)


class ToolCallPayload(_Model):
    tool: str
    toolFingerprint: str
    args: dict[str, Any]
    deadlineMs: int
    idempotencyKey: str


class ToolResultPayload(_Model):
    status: Literal["ok", "error", "denied", "timeout", "cancelled"]
    summary: dict[str, Any] = Field(default_factory=dict)
    truncated: bool = False
    artifactRef: str | None = None
    durationMs: int | None = None
    error: dict[str, Any] | None = None


class ApprovalRequestPayload(_Model):
    approvalId: str
    requestId: str
    tool: str
    toolFingerprint: str
    preview: dict[str, Any]
    expiresAt: str | None = None


class ApprovalResultPayload(_Model):
    approvalId: str
    requestId: str
    toolFingerprint: str
    decision: Literal["approve", "deny"]
    reason: str | None = None


class HandoffRequestPayload(_Model):
    fromHost: Literal["cloud", "local"]
    toHost: Literal["cloud", "local"]
    fromEpoch: int
    toEpoch: int
    packageRef: str
    packageSha256: str
    quiesced: bool
    inflight: list[str] = Field(default_factory=list)


class HandoffAckPayload(_Model):
    toEpoch: int
    status: Literal["accepted", "rejected"]
    reason: str | None = None


class Evidence(_Model):
    step: str
    ref: str
    refType: Literal["artifact", "local", "snapshot", "memory"]
    fetchable: bool | None = None


class Progress(_Model):
    completed: list[str] = Field(default_factory=list)
    current: str | None = None
    evidence: list[Evidence] = Field(default_factory=list)


class TaskPackage(_Model):
    schemaVersion: int = 1
    executionId: str
    traceId: str | None = None
    epoch: int
    createdAt: str | None = None
    producer: dict[str, Any] | None = None
    goal: str
    constraints: list[str] = Field(default_factory=list)
    acceptance: list[str] = Field(default_factory=list)
    plan: dict[str, Any]
    progress: Progress
    context: dict[str, Any] = Field(default_factory=dict)
    memoryRefs: list[str] = Field(default_factory=list)
    artifactRefs: list[str] = Field(default_factory=list)
    approvals: list[dict[str, Any]] = Field(default_factory=list)
