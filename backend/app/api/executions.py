import asyncio
import base64
import hashlib
import json
import re
import time
import uuid

from typing import Any

from fastapi import APIRouter, Depends, Header, HTTPException, Query, Response, status
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.auth import Principal, get_principal
from app.config import settings
from app.db import SessionLocal, get_db
from app.models import Artifact, utcnow
from app.repositories import approvals as approval_repo
from app.repositories import dispatches as dispatch_repo
from app.repositories import executions as repo
from app.repositories import tasks as tasks_repo
from app.services import audit
from app.services import execution_input
from app.services import projections
from app.services.artifacts import StorageUnavailable, upload_bytes
from app.schemas import (
    CancelRequest,
    CreateExecutionResponse,
    ExecutionCreateRequest,
    ExecutionDetail,
    InputRequest,
    ResumeRequest,
    RetryRequest,
)
from app.temporal import get_client

router = APIRouter(prefix="/v1")

TERMINAL = {"SUCCEEDED", "FAILED", "CANCELLED"}


@router.post("/executions", status_code=status.HTTP_202_ACCEPTED)
def create_execution(
    req: ExecutionCreateRequest,
    principal: Principal = Depends(get_principal),
    db: Session = Depends(get_db),
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
) -> dict:
    key = idempotency_key or f"auto-{uuid.uuid4()}"
    if (
        settings.max_active_executions_per_tenant > 0
        and repo.count_active_executions(db, principal.tenant_id)
        >= settings.max_active_executions_per_tenant
    ):
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="tenant active execution quota exceeded",
        )
    try:
        execution = repo.create_execution(
            db, principal.tenant_id, principal.principal_id, req, key
        )
    except repo.IdempotencyConflict:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="idempotency key reused with different request",
        )
    audit.record(
        db,
        principal.tenant_id,
        principal.principal_id,
        "execution.create",
        "execution",
        execution.id,
        {"prompt_len": len(req.prompt)},
    )
    view = {
        "id": execution.id,
        "status": execution.status,
        "workflow_version": execution.workflow_version,
        "created_at": execution.created_at.isoformat(),
    }
    return CreateExecutionResponse(execution=view).model_dump()


@router.get("/executions")
def list_executions(
    status_filter: str | None = Query(default=None, alias="status"),
    workspace_id: str | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=200),
    cursor: str | None = Query(default=None),
    response: Response = None,
    principal: Principal = Depends(get_principal),
    db: Session = Depends(get_db),
) -> list[dict]:
    if cursor and repo.decode_cursor(cursor) is None:
        raise HTTPException(status_code=422, detail="invalid cursor")
    rows, next_cursor = repo.list_executions_page(
        db, principal.tenant_id, status_filter, workspace_id, limit, cursor
    )
    if next_cursor and response is not None:
        response.headers["X-Next-Cursor"] = next_cursor
    return [
        {
            "id": row.id,
            "status": row.status,
            "workflow_version": row.workflow_version,
            "workspace_id": row.workspace_id,
            "created_at": row.created_at.isoformat(),
        }
        for row in rows
    ]


@router.get("/executions/{execution_id}")
def get_execution(
    execution_id: str,
    principal: Principal = Depends(get_principal),
    db: Session = Depends(get_db),
) -> dict:
    try:
        execution = repo.get_execution(db, principal.tenant_id, execution_id)
    except repo.NotFound:
        raise HTTPException(status_code=404, detail="execution not found")
    return ExecutionDetail(
        id=execution.id,
        status=execution.status,
        workflow_id=execution.workflow_id,
        result=execution.result_json,
        error=execution.error_json,
        last_event_seq=int(execution.last_event_seq or 0),
    ).model_dump()


@router.get("/executions/{execution_id}/steps")
def get_steps(
    execution_id: str,
    principal: Principal = Depends(get_principal),
    db: Session = Depends(get_db),
) -> list[dict]:
    try:
        repo.get_execution(db, principal.tenant_id, execution_id)
    except repo.NotFound:
        raise HTTPException(status_code=404, detail="execution not found")
    steps = repo.list_steps(db, principal.tenant_id, execution_id)
    return [
        {
            "logical_step_id": s.logical_step_id,
            "step_type": s.step_type,
            "status": s.status,
            "attempt": s.attempt,
            "duration_ms": s.duration_ms,
        }
        for s in steps
    ]


@router.get("/artifacts/{artifact_id}/download")
def download_artifact(
    artifact_id: str,
    principal: Principal = Depends(get_principal),
    db: Session = Depends(get_db),
) -> dict:
    from app.services.artifacts import presigned_download_url

    row = db.scalar(
        select(Artifact).where(
            Artifact.tenant_id == principal.tenant_id, Artifact.id == artifact_id
        )
    )
    if row is None:
        raise HTTPException(status_code=404, detail="artifact not found")
    url = presigned_download_url(row.object_key)
    if url is None:
        raise HTTPException(status_code=503, detail="object storage unavailable")
    return {"url": url, "expires_in": 3600}


@router.get("/artifacts/{artifact_id}/preview")
def preview_artifact(
    artifact_id: str,
    principal: Principal = Depends(get_principal),
    db: Session = Depends(get_db),
) -> dict:
    return download_artifact(artifact_id, principal, db)


@router.get("/executions/{execution_id}/approvals")
def list_approvals(
    execution_id: str,
    principal: Principal = Depends(get_principal),
    db: Session = Depends(get_db),
) -> list[dict]:
    try:
        repo.get_execution(db, principal.tenant_id, execution_id)
    except repo.NotFound:
        raise HTTPException(status_code=404, detail="execution not found")
    rows = approval_repo.list_for_execution(db, principal.tenant_id, execution_id)
    return [
        {
            "id": row.id,
            "status": row.status,
            "question": row.question,
            "response": row.response_json,
            "expires_at": row.expires_at.isoformat() if row.expires_at else None,
        }
        for row in rows
    ]


@router.get("/artifacts/{artifact_id}")
def get_artifact(
    artifact_id: str,
    principal: Principal = Depends(get_principal),
    db: Session = Depends(get_db),
) -> dict:
    row = db.scalar(
        select(Artifact).where(
            Artifact.tenant_id == principal.tenant_id, Artifact.id == artifact_id
        )
    )
    if row is None:
        raise HTTPException(status_code=404, detail="artifact not found")
    return {
        "id": row.id,
        "execution_id": row.execution_id,
        "file_name": row.file_name,
        "mime_type": row.mime_type,
        "size_bytes": row.size_bytes,
        "sha256": row.sha256,
        "created_at": row.created_at.isoformat(),
    }


@router.get("/executions/{execution_id}/tasks")
def get_tasks(
    execution_id: str,
    principal: Principal = Depends(get_principal),
    db: Session = Depends(get_db),
) -> list[dict]:
    try:
        repo.get_execution(db, principal.tenant_id, execution_id)
    except repo.NotFound:
        raise HTTPException(status_code=404, detail="execution not found")
    rows = tasks_repo.list_tasks(db, principal.tenant_id, execution_id)
    return [
        {
            "task_key": task.task_key,
            "title": task.title,
            "status": task.status,
            "workflow_id": task.workflow_id,
            "result": task.result_json,
        }
        for task in rows
    ]


class ArtifactUploadRequest(BaseModel):
    file_name: str = Field(min_length=1, max_length=255)
    mime_type: str | None = None
    content_base64: str = Field(min_length=1)
    metadata: dict[str, Any] | None = None


@router.post("/executions/{execution_id}/artifacts", status_code=201)
def upload_artifact(
    execution_id: str,
    req: ArtifactUploadRequest,
    principal: Principal = Depends(get_principal),
    db: Session = Depends(get_db),
) -> dict:
    try:
        repo.get_execution(db, principal.tenant_id, execution_id)
    except repo.NotFound:
        raise HTTPException(status_code=404, detail="execution not found")
    try:
        data = base64.b64decode(req.content_base64, validate=True)
    except Exception:  # noqa: BLE001
        raise HTTPException(status_code=422, detail="invalid base64 content")
    if len(data) > settings.artifact_max_bytes:
        raise HTTPException(status_code=413, detail="artifact too large")
    safe_name = re.sub(r"[^A-Za-z0-9._-]", "_", req.file_name)[:100]
    object_key = (
        f"{principal.tenant_id}/executions/{execution_id}/artifacts/"
        f"{uuid.uuid4().hex}-{safe_name}"
    )
    try:
        upload_bytes(object_key, data, req.mime_type)
    except StorageUnavailable as exc:
        raise HTTPException(status_code=503, detail=str(exc))
    artifact = projections.record_artifact(
        db,
        principal.tenant_id,
        execution_id,
        object_key,
        file_name=req.file_name,
        mime_type=req.mime_type,
        size_bytes=len(data),
        sha256=hashlib.sha256(data).hexdigest(),
        metadata=req.metadata,
    )
    step_id = f"artifact:{artifact.id}"
    projections.start_step(
        db,
        principal.tenant_id,
        execution_id,
        step_id,
        "file",
        {"file_name": req.file_name},
    )
    projections.finish_step(
        db,
        principal.tenant_id,
        execution_id,
        step_id,
        "SUCCEEDED",
        output_summary={"file_name": req.file_name, "size_bytes": len(data)},
        output_ref=object_key,
    )
    audit.record(
        db,
        principal.tenant_id,
        principal.principal_id,
        "artifact.upload",
        "artifact",
        artifact.id,
        {"execution_id": execution_id, "size_bytes": len(data)},
    )
    return {
        "id": artifact.id,
        "file_name": artifact.file_name,
        "mime_type": artifact.mime_type,
        "size_bytes": artifact.size_bytes,
        "sha256": artifact.sha256,
        "object_key": artifact.object_key,
    }


@router.get("/executions/{execution_id}/artifacts")
def get_artifacts(
    execution_id: str,
    principal: Principal = Depends(get_principal),
    db: Session = Depends(get_db),
) -> list[dict]:
    try:
        repo.get_execution(db, principal.tenant_id, execution_id)
    except repo.NotFound:
        raise HTTPException(status_code=404, detail="execution not found")
    rows = db.scalars(
        select(Artifact).where(
            Artifact.tenant_id == principal.tenant_id,
            Artifact.execution_id == execution_id,
        )
    )
    return [
        {
            "id": row.id,
            "file_name": row.file_name,
            "mime_type": row.mime_type,
            "size_bytes": row.size_bytes,
            "sha256": row.sha256,
            "created_at": row.created_at.isoformat(),
        }
        for row in rows
    ]


@router.get("/executions/{execution_id}/events/history")
def get_event_history(
    execution_id: str,
    after_seq: int = Query(default=0, ge=0),
    limit: int = Query(default=200, ge=1, le=1000),
    principal: Principal = Depends(get_principal),
    db: Session = Depends(get_db),
) -> list[dict]:
    try:
        execution = repo.get_execution(db, principal.tenant_id, execution_id)
    except repo.NotFound:
        raise HTTPException(status_code=404, detail="execution not found")
    if after_seq < int(execution.events_pruned_seq or 0):
        raise HTTPException(status_code=410, detail="events expired")
    events = repo.list_events_after(
        db, principal.tenant_id, execution_id, after_seq, limit
    )
    return [
        {
            "seq": event.seq,
            "type": event.type,
            "schemaVersion": event.schema_version,
            "payload": event.payload_json,
            "ts": event.created_at.isoformat(),
        }
        for event in events
    ]


async def _signal(workflow_id: str, name: str, arg: dict | None = None) -> None:
    client = await get_client()
    handle = client.get_workflow_handle(workflow_id)
    if arg is None:
        await handle.signal(name)
    else:
        await handle.signal(name, arg)


@router.post("/executions/{execution_id}/pause", status_code=202)
async def pause(
    execution_id: str,
    principal: Principal = Depends(get_principal),
    db: Session = Depends(get_db),
) -> dict:
    try:
        execution = repo.get_execution(db, principal.tenant_id, execution_id)
    except repo.NotFound:
        raise HTTPException(status_code=404, detail="execution not found")
    if execution.status in TERMINAL or execution.status == "CANCELLING":
        raise HTTPException(status_code=409, detail="execution already finished")
    try:
        await _signal(execution.workflow_id, "pause")
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=503, detail=f"temporal unavailable: {exc}")
    repo.set_status(
        db, principal.tenant_id, execution_id, "PAUSING", pause_requested_at=utcnow()
    )
    audit.record(
        db, principal.tenant_id, principal.principal_id, "execution.pause", "execution", execution_id
    )
    return {"status": "PAUSING"}


@router.post("/executions/{execution_id}/resume", status_code=202)
async def resume(
    execution_id: str,
    req: ResumeRequest | None = None,
    principal: Principal = Depends(get_principal),
    db: Session = Depends(get_db),
) -> dict:
    try:
        execution = repo.get_execution(db, principal.tenant_id, execution_id)
    except repo.NotFound:
        raise HTTPException(status_code=404, detail="execution not found")
    if execution.status in TERMINAL or execution.status == "CANCELLING":
        raise HTTPException(status_code=409, detail="execution already finished")
    try:
        await _signal(execution.workflow_id, "resume")
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=503, detail=f"temporal unavailable: {exc}")
    repo.set_status(db, principal.tenant_id, execution_id, "RUNNING")
    audit.record(
        db, principal.tenant_id, principal.principal_id, "execution.resume", "execution", execution_id
    )
    return {"status": "RUNNING"}


@router.post("/executions/{execution_id}/cancel", status_code=202)
async def cancel(
    execution_id: str,
    req: CancelRequest | None = None,
    principal: Principal = Depends(get_principal),
    db: Session = Depends(get_db),
) -> dict:
    try:
        execution = repo.get_execution(db, principal.tenant_id, execution_id)
    except repo.NotFound:
        raise HTTPException(status_code=404, detail="execution not found")
    if execution.status in TERMINAL:
        raise HTTPException(status_code=409, detail="execution already finished")
    if execution.status in {"PENDING", "QUEUED"}:
        dispatch_repo.mark_cancelled_for_execution(db, execution_id)
        repo.set_status(
            db,
            principal.tenant_id,
            execution_id,
            "CANCELLED",
            cancel_requested_at=utcnow(),
        )
        audit.record(
            db,
            principal.tenant_id,
            principal.principal_id,
            "execution.cancel",
            "execution",
            execution_id,
            {"before_dispatch": True},
        )
        return {"status": "CANCELLED"}
    repo.set_status(
        db, principal.tenant_id, execution_id, "CANCELLING", cancel_requested_at=utcnow()
    )
    audit.record(
        db, principal.tenant_id, principal.principal_id, "execution.cancel", "execution", execution_id
    )
    try:
        await _signal(execution.workflow_id, "cancel")
    except Exception as exc:  # noqa: BLE001
        try:
            client = await get_client()
            await client.get_workflow_handle(execution.workflow_id).cancel()
        except Exception as cancel_exc:  # noqa: BLE001
            raise HTTPException(
                status_code=503,
                detail=f"temporal unavailable: {cancel_exc}",
            )
    return {"status": "CANCELLING"}


@router.post("/executions/{execution_id}/retry", status_code=202)
def retry_execution(
    execution_id: str,
    req: RetryRequest | None = None,
    principal: Principal = Depends(get_principal),
    db: Session = Depends(get_db),
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
) -> dict:
    try:
        original = repo.get_execution(db, principal.tenant_id, execution_id)
    except repo.NotFound:
        raise HTTPException(status_code=404, detail="execution not found")

    payload = original.input_json or {}
    new_req = ExecutionCreateRequest(
        workspace_id=original.workspace_id,
        device_id=original.host_device_id or payload.get("device_id"),
        prompt=original.prompt,
        agent_profile_id=original.agent_profile_id,
        input=payload.get("input"),
        metadata={
            "retried_from": execution_id,
            "reason": req.reason if req else None,
            "from_step": req.from_step if req else None,
        },
        max_duration_seconds=original.max_duration_seconds,
    )
    key = idempotency_key or f"retry:{execution_id}:{uuid.uuid4()}"
    new_execution = repo.create_execution(
        db, principal.tenant_id, principal.principal_id, new_req, key
    )
    audit.record(
        db,
        principal.tenant_id,
        principal.principal_id,
        "execution.retry",
        "execution",
        new_execution.id,
        {"retried_from": execution_id},
    )
    return {
        "execution": {
            "id": new_execution.id,
            "status": new_execution.status,
            "retried_from": execution_id,
        }
    }


@router.post("/executions/{execution_id}/input", status_code=202)
async def submit_input(
    execution_id: str,
    req: InputRequest,
    principal: Principal = Depends(get_principal),
    db: Session = Depends(get_db),
) -> dict:
    try:
        repo.get_execution(db, principal.tenant_id, execution_id)
    except repo.NotFound:
        raise HTTPException(status_code=404, detail="execution not found")
    try:
        execution, created = execution_input.apply_input(
            db,
            principal.tenant_id,
            execution_id,
            req.message_id,
            approval_id=req.approval_id,
            decision=req.decision,
            response=req.response,
            check_hash=True,
        )
    except execution_input.InputConflict:
        raise HTTPException(
            status_code=409, detail="message_id reused with different input"
        )
    except execution_input.ApprovalNotFound:
        raise HTTPException(status_code=404, detail="approval not found")
    except execution_input.ApprovalMismatch:
        raise HTTPException(
            status_code=409, detail="approval does not belong to execution"
        )
    except execution_input.ExecutionFinished as exc:
        raise HTTPException(status_code=409, detail=str(exc))
    if req.approval_id and created:
        audit.record(
            db,
            principal.tenant_id,
            principal.principal_id,
            "approval.decide",
            "approval",
            req.approval_id,
            {"execution_id": execution_id, "decision": req.decision},
        )
    payload = req.model_dump()
    try:
        await _signal(execution.workflow_id, "user_input", payload)
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=503, detail=f"temporal unavailable: {exc}")
    if not created:
        return {"status": "duplicate"}
    return {"status": "accepted"}


@router.get("/executions/{execution_id}/events")
def stream_events(
    execution_id: str,
    after_seq: int | None = Query(default=None, ge=0),
    principal: Principal = Depends(get_principal),
    db: Session = Depends(get_db),
    last_event_id: str | None = Header(default=None, alias="Last-Event-ID"),
) -> Any:
    try:
        execution = repo.get_execution(db, principal.tenant_id, execution_id)
    except repo.NotFound:
        raise HTTPException(status_code=404, detail="execution not found")
    if after_seq is not None and after_seq < int(execution.events_pruned_seq or 0):
        raise HTTPException(status_code=410, detail="events expired")

    if after_seq is not None:
        events = repo.list_events_after(
            db, principal.tenant_id, execution_id, after_seq, 200
        )
        return [
            {
                "seq": event.seq,
                "type": event.type,
                "schemaVersion": event.schema_version,
                "payload": event.payload_json,
                "ts": event.created_at.isoformat(),
            }
            for event in events
        ]

    after = int(last_event_id or 0)
    if after < int(execution.events_pruned_seq or 0):
        raise HTTPException(status_code=410, detail="events expired")

    async def gen():
        nonlocal after
        redis_client = None
        last_stream_id = "$"
        last_heartbeat = time.monotonic()
        try:
            # Lazy import: keeps unit tests free of a redis dependency.
            import redis.asyncio as redis

            redis_client = redis.from_url(settings.redis_url)
        except Exception:  # noqa: BLE001
            redis_client = None

        while True:
            with SessionLocal() as poll_db:
                events = repo.list_events_after(
                    poll_db, principal.tenant_id, execution_id, after, 200
                )
                frames = []
                for event in events:
                    after = int(event.seq)
                    data = json.dumps(
                        {
                            "schemaVersion": event.schema_version,
                            "executionId": event.execution_id,
                            "seq": event.seq,
                            "type": event.type,
                            "payload": event.payload_json,
                        },
                        ensure_ascii=False,
                    )
                    frames.append(
                        f"event: {event.type}\nid: {event.seq}\ndata: {data}\n\n"
                    )
                terminal = False
                if not events:
                    current = repo.get_execution(
                        poll_db, principal.tenant_id, execution_id
                    )
                    terminal = current.status in TERMINAL
            for frame in frames:
                yield frame
            if frames:
                last_heartbeat = time.monotonic()
                continue
            if terminal:
                break

            woke = False
            if redis_client is not None:
                try:
                    entries = await redis_client.xread(
                        {"events": last_stream_id}, block=1000, count=50
                    )
                    if entries:
                        woke = True
                        for _stream, items in entries:
                            for item_id, _fields in items:
                                last_stream_id = item_id
                except Exception:  # noqa: BLE001
                    redis_client = None

            if not woke:
                if redis_client is None:
                    await asyncio.sleep(1)
                if time.monotonic() - last_heartbeat >= 15:
                    yield ": keepalive\n\n"
                    last_heartbeat = time.monotonic()

    return StreamingResponse(gen(), media_type="text/event-stream")
