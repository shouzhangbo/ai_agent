import base64
import hashlib
import json
import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import and_, or_, select
from sqlalchemy.orm import Session

from app.config import settings
from app.models import (
    Event,
    Execution,
    ExecutionStep,
    IdempotencyRecord,
    Outbox,
    WorkflowDispatch,
    utcnow,
)
from app.schemas import ExecutionCreateRequest


class NotFound(Exception):
    pass


class IdempotencyConflict(Exception):
    pass


def _hash(req: ExecutionCreateRequest) -> str:
    payload = json.dumps(req.model_dump(), sort_keys=True, ensure_ascii=False, default=str)
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def create_execution(
    db: Session,
    tenant_id: str,
    principal_id: str,
    req: ExecutionCreateRequest,
    idempotency_key: str,
) -> Execution:
    request_hash = _hash(req)
    existing = db.scalar(
        select(IdempotencyRecord).where(
            IdempotencyRecord.tenant_id == tenant_id,
            IdempotencyRecord.operation == "create_execution",
            IdempotencyRecord.idempotency_key == idempotency_key,
        )
    )
    if existing is not None:
        if existing.request_hash != request_hash:
            raise IdempotencyConflict("idempotency key reused with different request")
        if existing.execution_id:
            execution = db.get(Execution, existing.execution_id)
            if execution is not None:
                return execution

    execution_id = str(uuid.uuid4())
    workflow_id = f"exec:{tenant_id}:{execution_id}"
    now = utcnow()

    execution = Execution(
        id=execution_id,
        tenant_id=tenant_id,
        created_by=principal_id,
        workspace_id=req.workspace_id,
        workflow_id=workflow_id,
        workflow_version=settings.workflow_version,
        application_version=settings.application_version,
        status="PENDING",
        prompt=req.prompt,
        input_json={"input": req.input, "metadata": req.metadata},
        agent_profile_id=req.agent_profile_id,
        host_type="local" if req.device_id else "cloud",
        host_device_id=req.device_id,
        host_epoch=1,
        max_duration_seconds=req.max_duration_seconds,
        last_event_seq=0,
        created_at=now,
        updated_at=now,
    )
    db.add(execution)

    db.add(
        IdempotencyRecord(
            id=str(uuid.uuid4()),
            tenant_id=tenant_id,
            execution_id=execution_id,
            operation="create_execution",
            idempotency_key=idempotency_key,
            request_hash=request_hash,
            status="succeeded",
            created_at=now,
        )
    )

    db.add(
        WorkflowDispatch(
            id=str(uuid.uuid4()),
            tenant_id=tenant_id,
            kind="execution_start",
            aggregate_id=execution_id,
            workflow_id=workflow_id,
            payload_json={
                "execution_id": execution_id,
                "tenant_id": tenant_id,
                "created_by": principal_id,
                "agent_profile_id": req.agent_profile_id,
                "device_id": req.device_id,
                "host_epoch": 1,
                "prompt": req.prompt,
                "input": req.input,
                "workflow_version": settings.workflow_version,
                "application_version": settings.application_version,
                "max_duration_seconds": req.max_duration_seconds,
            },
            status="pending",
            created_at=now,
        )
    )
    db.commit()
    return execution


def get_execution(db: Session, tenant_id: str, execution_id: str) -> Execution:
    execution = db.scalar(
        select(Execution).where(
            Execution.tenant_id == tenant_id, Execution.id == execution_id
        )
    )
    if execution is None:
        raise NotFound("execution not found")
    return execution


def get_execution_by_workflow(db: Session, tenant_id: str, workflow_id: str) -> Execution:
    execution = db.scalar(
        select(Execution).where(
            Execution.tenant_id == tenant_id, Execution.workflow_id == workflow_id
        )
    )
    if execution is None:
        raise NotFound("execution not found")
    return execution


def list_executions(
    db: Session,
    tenant_id: str,
    status: str | None = None,
    workspace_id: str | None = None,
    limit: int = 50,
) -> list[Execution]:
    stmt = select(Execution).where(Execution.tenant_id == tenant_id)
    if status:
        stmt = stmt.where(Execution.status == status)
    if workspace_id:
        stmt = stmt.where(Execution.workspace_id == workspace_id)
    stmt = stmt.order_by(Execution.created_at.desc()).limit(limit)
    return list(db.scalars(stmt))


def encode_cursor(created_at: datetime, execution_id: str) -> str:
    raw = json.dumps(
        {"created_at": created_at.isoformat(), "id": execution_id}, sort_keys=True
    )
    return base64.urlsafe_b64encode(raw.encode("utf-8")).decode("utf-8")


def decode_cursor(cursor: str) -> tuple[datetime, str] | None:
    try:
        data = json.loads(base64.urlsafe_b64decode(cursor.encode("utf-8")))
        return datetime.fromisoformat(data["created_at"]), str(data["id"])
    except Exception:  # noqa: BLE001
        return None


def list_executions_page(
    db: Session,
    tenant_id: str,
    status: str | None = None,
    workspace_id: str | None = None,
    limit: int = 50,
    cursor: str | None = None,
) -> tuple[list[Execution], str | None]:
    stmt = select(Execution).where(Execution.tenant_id == tenant_id)
    if status:
        stmt = stmt.where(Execution.status == status)
    if workspace_id:
        stmt = stmt.where(Execution.workspace_id == workspace_id)
    if cursor:
        decoded = decode_cursor(cursor)
        if decoded is not None:
            before_created_at, before_id = decoded
            stmt = stmt.where(
                or_(
                    Execution.created_at < before_created_at,
                    and_(
                        Execution.created_at == before_created_at,
                        Execution.id < before_id,
                    ),
                )
            )
    stmt = stmt.order_by(
        Execution.created_at.desc(), Execution.id.desc()
    ).limit(limit + 1)
    rows = list(db.scalars(stmt))
    next_cursor = None
    if len(rows) > limit:
        rows = rows[:limit]
        last = rows[-1]
        next_cursor = encode_cursor(last.created_at, last.id)
    return rows, next_cursor


def list_steps(db: Session, tenant_id: str, execution_id: str) -> list[ExecutionStep]:
    return list(
        db.scalars(
            select(ExecutionStep)
            .where(
                ExecutionStep.tenant_id == tenant_id,
                ExecutionStep.execution_id == execution_id,
            )
            .order_by(ExecutionStep.created_at)
        )
    )


def list_unsettled_executions(db: Session, limit: int = 200) -> list[Execution]:
    return list(
        db.scalars(
            select(Execution)
            .where(
                Execution.status.in_(
                    (
                        "RUNNING",
                        "RECOVERING",
                        "PAUSING",
                        "PAUSED",
                        "CANCELLING",
                        "NEEDS_ATTENTION",
                    )
                )
            )
            .order_by(Execution.updated_at)
            .limit(limit)
        )
    )


def mark_running_recovering(db: Session) -> int:
    rows = list(
        db.scalars(select(Execution).where(Execution.status == "RUNNING"))
    )
    for row in rows:
        row.status = "RECOVERING"
    if rows:
        db.commit()
    return len(rows)


def count_active_executions(db: Session, tenant_id: str) -> int:
    from sqlalchemy import func

    return int(
        db.scalar(
            select(func.count())
            .select_from(Execution)
            .where(
                Execution.tenant_id == tenant_id,
                Execution.status.in_(
                    ("PENDING", "QUEUED", "RUNNING", "RECOVERING", "PAUSED", "CANCELLING")
                ),
            )
        )
        or 0
    )


def list_events_after(
    db: Session, tenant_id: str, execution_id: str, after_seq: int, limit: int = 200
) -> list[Event]:
    return list(
        db.scalars(
            select(Event)
            .where(
                Event.tenant_id == tenant_id,
                Event.execution_id == execution_id,
                Event.seq > after_seq,
            )
            .order_by(Event.seq)
            .limit(limit)
        )
    )


def append_event(
    db: Session,
    tenant_id: str,
    execution_id: str,
    event_type: str,
    payload: dict[str, Any],
    trace_id: str | None = None,
) -> int:
    execution = db.scalar(
        select(Execution)
        .where(Execution.tenant_id == tenant_id, Execution.id == execution_id)
        .with_for_update()
    )
    if execution is None:
        raise NotFound("execution not found")
    seq = int(execution.last_event_seq or 0) + 1
    execution.last_event_seq = seq
    execution.updated_at = utcnow()

    event = Event(
        tenant_id=tenant_id,
        execution_id=execution_id,
        seq=seq,
        type=event_type,
        schema_version=1,
        payload_json=payload,
        trace_id=trace_id,
        created_at=utcnow(),
    )
    db.add(event)
    db.flush()
    db.add(Outbox(event_id=event.id, attempts=0))
    db.commit()
    return seq


def set_status(
    db: Session,
    tenant_id: str,
    execution_id: str,
    status: str,
    **patch: Any,
) -> Execution:
    execution = db.scalar(
        select(Execution)
        .where(Execution.tenant_id == tenant_id, Execution.id == execution_id)
        .with_for_update()
    )
    if execution is None:
        raise NotFound("execution not found")
    execution.status = status
    for key, value in patch.items():
        setattr(execution, key, value)
    execution.updated_at = utcnow()
    db.commit()
    return execution
