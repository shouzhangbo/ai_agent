import hashlib
import json
import uuid
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import Artifact, ExecutionStep, ToolInvocation, utcnow


def _hash(value: Any) -> str:
    return hashlib.sha256(
        json.dumps(value, sort_keys=True, default=str).encode("utf-8")
    ).hexdigest()


def get_step(
    db: Session,
    tenant_id: str,
    execution_id: str,
    logical_step_id: str,
) -> ExecutionStep | None:
    return db.scalar(
        select(ExecutionStep).where(
            ExecutionStep.tenant_id == tenant_id,
            ExecutionStep.execution_id == execution_id,
            ExecutionStep.logical_step_id == logical_step_id,
        )
    )


def start_step(
    db: Session,
    tenant_id: str,
    execution_id: str,
    logical_step_id: str,
    step_type: str,
    input_obj: Any | None = None,
) -> ExecutionStep:
    step = db.scalar(
        select(ExecutionStep).where(
            ExecutionStep.execution_id == execution_id,
            ExecutionStep.logical_step_id == logical_step_id,
        )
    )
    if step is None:
        step = ExecutionStep(
            id=str(uuid.uuid4()),
            tenant_id=tenant_id,
            execution_id=execution_id,
            logical_step_id=logical_step_id,
            step_type=step_type,
            status="RUNNING",
            attempt=1,
            input_hash=_hash(input_obj) if input_obj is not None else None,
            started_at=utcnow(),
        )
        db.add(step)
    else:
        step.status = "RUNNING"
        step.attempt = (step.attempt or 0) + 1
        step.started_at = utcnow()
        step.error_json = None
    db.commit()
    db.refresh(step)
    return step


def finish_step(
    db: Session,
    tenant_id: str,
    execution_id: str,
    logical_step_id: str,
    status: str,
    output_summary: dict | None = None,
    output_ref: str | None = None,
    error: dict | None = None,
) -> ExecutionStep | None:
    step = db.scalar(
        select(ExecutionStep).where(
            ExecutionStep.execution_id == execution_id,
            ExecutionStep.logical_step_id == logical_step_id,
        )
    )
    if step is None:
        return None
    step.status = status
    step.output_summary = output_summary
    step.output_ref = output_ref
    step.error_json = error
    step.finished_at = utcnow()
    if step.started_at is not None:
        step.duration_ms = int(
            (step.finished_at - step.started_at).total_seconds() * 1000
        )
    db.commit()
    return step


def record_tool_invocation(
    db: Session,
    tenant_id: str,
    execution_id: str,
    tool_name: str,
    risk_level: str,
    status: str,
    input_obj: Any | None = None,
    output_summary: dict | None = None,
    error: dict | None = None,
    server_id: str | None = None,
    step_id: str | None = None,
    duration_ms: int | None = None,
) -> ToolInvocation:
    row = ToolInvocation(
        id=str(uuid.uuid4()),
        tenant_id=tenant_id,
        execution_id=execution_id,
        step_id=step_id,
        server_id=server_id,
        tool_name=tool_name,
        risk_level=risk_level,
        status=status,
        input_hash=_hash(input_obj) if input_obj is not None else None,
        output_summary=output_summary,
        duration_ms=duration_ms,
        error_json=error,
    )
    db.add(row)
    db.commit()
    db.refresh(row)
    return row


def record_artifact(
    db: Session,
    tenant_id: str,
    execution_id: str,
    object_key: str,
    file_name: str | None = None,
    mime_type: str | None = None,
    size_bytes: int | None = None,
    sha256: str | None = None,
    metadata: dict | None = None,
) -> Artifact:
    row = Artifact(
        id=str(uuid.uuid4()),
        tenant_id=tenant_id,
        execution_id=execution_id,
        object_key=object_key,
        file_name=file_name,
        mime_type=mime_type,
        size_bytes=size_bytes,
        sha256=sha256,
        metadata_json=metadata,
    )
    db.add(row)
    db.commit()
    db.refresh(row)
    return row
