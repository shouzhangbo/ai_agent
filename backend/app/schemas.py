from typing import Any

from pydantic import BaseModel, Field


class ExecutionCreateRequest(BaseModel):
    workspace_id: str | None = None
    device_id: str | None = None
    prompt: str = Field(min_length=1, max_length=20000)
    agent_profile_id: str | None = None
    input: dict[str, Any] | None = None
    metadata: dict[str, Any] | None = None
    max_duration_seconds: int = 2592000


class ExecutionView(BaseModel):
    id: str
    status: str
    workflow_version: str
    created_at: str


class ExecutionDetail(BaseModel):
    id: str
    status: str
    workflow_id: str
    result: dict[str, Any] | None = None
    error: dict[str, Any] | None = None
    last_event_seq: int = 0


class CreateExecutionResponse(BaseModel):
    execution: ExecutionView


class InputRequest(BaseModel):
    approval_id: str | None = None
    message_id: str | None = None
    decision: str | None = None
    response: dict[str, Any] | None = None


class CancelRequest(BaseModel):
    reason: str | None = None
    cancel_children: bool = True


class ResumeRequest(BaseModel):
    reason: str | None = None


class RetryRequest(BaseModel):
    reason: str | None = None
    from_step: str | None = None
