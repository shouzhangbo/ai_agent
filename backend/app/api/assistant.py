from datetime import timedelta
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.auth import Principal, get_principal
from app.db import get_db
from app.models import utcnow
from app.repositories import assistant
from app.services import (
    assistant_feedback,
    audit,
    connections,
    notification_channels,
)
from app.services.assistant_actions import (
    ActionError,
    ApprovalRequired,
    send_draft,
)
from app.services.assistant_brief import build_brief
from app.services.assistant_scanner import scan_once
from app.services.correlation import related_commitments
from app.services.secrets import mask_config, merge_masked_config

router = APIRouter(prefix="/v1/assistant")


def _iso(value: Any) -> str | None:
    return value.isoformat() if value is not None else None


class PreferencesRequest(BaseModel):
    autonomy_level: str = "L1"
    channels: list[str] = Field(default_factory=lambda: ["web"])
    channel_config: dict[str, Any] | None = None
    quiet_hours: dict[str, Any] | None = None
    daily_cap: int = 5


class IngestEventRequest(BaseModel):
    source: str = Field(min_length=1, max_length=64)
    external_id: str = Field(min_length=1, max_length=255)
    type: str = Field(min_length=1, max_length=64)
    payload: dict[str, Any] = Field(default_factory=dict)


def _pref_dict(pref: Any) -> dict[str, Any]:
    if pref is None:
        return {
            "autonomy_level": "L1",
            "channels": ["web"],
            "channel_config": {},
            "quiet_hours": None,
            "daily_cap": 5,
        }
    channels = pref.channels_json if pref.channels_json is not None else ["web"]
    return {
        "autonomy_level": pref.autonomy_level,
        "channels": list(channels),
        "channel_config": mask_config(pref.channel_config_json or {}),
        "quiet_hours": pref.quiet_hours_json,
        "daily_cap": pref.daily_cap,
    }


def _notification_dict(row: Any) -> dict[str, Any]:
    return {
        "id": row.id,
        "channel": row.channel,
        "status": row.status,
        "title": row.title,
        "body": row.body,
        "priority": row.priority,
        "source_kind": row.source_kind,
        "source_id": row.source_id,
        "attempts": row.attempts,
        "last_error": row.last_error,
        "created_at": _iso(row.created_at),
        "delivered_at": _iso(row.delivered_at),
        "read_at": _iso(row.read_at),
    }


def _connection_dict(row: Any) -> dict[str, Any]:
    return {
        "id": row.id,
        "kind": row.kind,
        "provider": row.provider,
        "name": row.name,
        "auth_type": row.auth_type,
        "secret_ref": row.secret_ref,
        "config": row.config_json or {},
        "scopes": row.scopes_json or [],
        "enabled": row.enabled,
        "configured": connections.is_configured(row),
        "status": row.status,
        "cursor": row.cursor,
        "last_sync_at": _iso(row.last_sync_at),
        "last_error": row.last_error,
        "created_at": _iso(row.created_at),
        "updated_at": _iso(row.updated_at),
    }


@router.post("/events", status_code=202)
def ingest_event(
    req: IngestEventRequest,
    principal: Principal = Depends(get_principal),
    db: Session = Depends(get_db),
) -> dict:
    row, created = assistant.ingest_event(
        db, principal.tenant_id, req.source, req.external_id, req.type, req.payload
    )
    return {"id": row.id, "status": row.status, "deduped": not created}


@router.post("/inbox/{inbox_id}/process")
def process_inbox(
    inbox_id: str,
    principal: Principal = Depends(get_principal),
    db: Session = Depends(get_db),
) -> dict:
    try:
        return assistant.process_inbox(
            db, principal.tenant_id, inbox_id, principal.principal_id
        )
    except assistant.NotFound:
        raise HTTPException(status_code=404, detail="inbox event not found")


@router.get("/commitments")
def list_commitments(
    status: str | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=200),
    principal: Principal = Depends(get_principal),
    db: Session = Depends(get_db),
) -> list[dict]:
    rows = assistant.list_commitments(db, principal.tenant_id, status, limit)
    return [
        {
            "id": r.id,
            "who": r.who,
            "what": r.what,
            "due_at": r.due_at.isoformat() if r.due_at else None,
            "status": r.status,
            "confidence": r.confidence,
        }
        for r in rows
    ]


class FeedbackRequest(BaseModel):
    kind: str = Field(min_length=1, max_length=64)
    target_id: str | None = None
    rating: int | None = Field(default=None, ge=1, le=5)
    note: str | None = Field(default=None, max_length=2000)
    tags: list[str] = Field(default_factory=list)


@router.post("/feedback")
def feedback(
    req: FeedbackRequest,
    principal: Principal = Depends(get_principal),
    db: Session = Depends(get_db),
) -> dict:
    action = assistant_feedback.record_feedback(
        db,
        principal.tenant_id,
        principal.principal_id,
        kind=req.kind,
        target_id=req.target_id,
        rating=req.rating,
        note=req.note,
        tags=req.tags,
    )
    info = action.result_json or {}
    return {
        "id": action.id,
        "status": action.status,
        "target_type": info.get("target_type"),
        "source_event_id": action.source_event_id,
    }


@router.get("/feedback")
def list_feedback(
    kind: str | None = Query(default=None),
    target_id: str | None = Query(default=None),
    limit: int = Query(default=100, ge=1, le=200),
    principal: Principal = Depends(get_principal),
    db: Session = Depends(get_db),
) -> list[dict]:
    rows = assistant_feedback.list_feedback(
        db, principal.tenant_id, kind=kind, target_id=target_id, limit=limit
    )
    return [
        {**item, "created_at": _iso(item.get("created_at"))} for item in rows
    ]


@router.get("/feedback/summary")
def feedback_summary(
    days: int = Query(default=30, ge=1, le=365),
    principal: Principal = Depends(get_principal),
    db: Session = Depends(get_db),
) -> dict:
    since = utcnow() - timedelta(days=days)
    return assistant_feedback.feedback_summary(
        db, principal.tenant_id, since=since
    )


@router.get("/evaluation")
def evaluation(
    days: int = Query(default=30, ge=1, le=365),
    principal: Principal = Depends(get_principal),
    db: Session = Depends(get_db),
) -> dict:
    return assistant_feedback.evaluate_assistant(
        db, principal.tenant_id, days=days
    )


@router.post("/evaluation/apply")
def evaluation_apply(
    days: int = Query(default=30, ge=1, le=365),
    principal: Principal = Depends(get_principal),
    db: Session = Depends(get_db),
) -> dict:
    result = assistant_feedback.apply_recommendations(
        db, principal.tenant_id, principal.principal_id, days=days
    )
    audit.record(
        db,
        principal.tenant_id,
        principal.principal_id,
        "assistant.evaluation.apply",
        "assistant_preferences",
        principal.principal_id,
        {"applied": result["applied"]},
    )
    return result


class SendDraftRequest(BaseModel):
    approved: bool = False


@router.post("/actions/{action_id}/send")
async def send_action(
    action_id: str,
    req: SendDraftRequest,
    principal: Principal = Depends(get_principal),
    db: Session = Depends(get_db),
) -> dict:
    try:
        return await send_draft(
            db, principal.tenant_id, action_id, approved=req.approved
        )
    except ActionError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    except ApprovalRequired as exc:
        raise HTTPException(status_code=409, detail=str(exc))


@router.post("/brief")
async def brief(
    send: bool = Query(default=False),
    principal: Principal = Depends(get_principal),
    db: Session = Depends(get_db),
) -> dict:
    result = build_brief(db, principal.tenant_id)
    if send:
        dispatch = await notification_channels.dispatch_notification(
            db,
            principal.tenant_id,
            result["text"],
            title="助理简报",
            principal_id=principal.principal_id,
            source_kind="brief",
            priority="normal",
        )
        result["delivery"] = dispatch["status"]
        result["notifications"] = [
            {"id": row.id, "channel": row.channel, "status": row.status}
            for row in dispatch["rows"]
        ]
    return result


@router.get("/preferences")
def get_preferences(
    principal: Principal = Depends(get_principal),
    db: Session = Depends(get_db),
) -> dict:
    pref = assistant.get_preferences(db, principal.tenant_id, principal.principal_id)
    return _pref_dict(pref)


@router.put("/preferences")
def put_preferences(
    req: PreferencesRequest,
    principal: Principal = Depends(get_principal),
    db: Session = Depends(get_db),
) -> dict:
    existing = assistant.get_preferences(
        db, principal.tenant_id, principal.principal_id
    )
    channel_config = None
    if req.channel_config is not None:
        previous = (existing.channel_config_json if existing else None) or {}
        channel_config = merge_masked_config(previous, req.channel_config)
    pref = assistant.upsert_preferences(
        db,
        principal.tenant_id,
        principal.principal_id,
        req.autonomy_level,
        req.channels,
        req.quiet_hours,
        req.daily_cap,
        channel_config,
    )
    return _pref_dict(pref)


@router.get("/reminders")
def list_reminders(
    status: str | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=200),
    principal: Principal = Depends(get_principal),
    db: Session = Depends(get_db),
) -> list[dict]:
    rows = assistant.list_reminders(db, principal.tenant_id, status, limit)
    return [
        {
            "id": r.id,
            "commitment_id": r.commitment_id,
            "schedule": r.schedule,
            "channel": r.channel,
            "status": r.status,
            "attempts": r.attempts,
            "last_error": r.last_error,
            "sent_at": r.sent_at.isoformat() if r.sent_at else None,
        }
        for r in rows
    ]


@router.post("/scan")
async def scan(
    principal: Principal = Depends(get_principal),
    db: Session = Depends(get_db),
) -> dict:
    return await scan_once(db)


@router.get("/commitments/{commitment_id}/related")
def related(
    commitment_id: str,
    principal: Principal = Depends(get_principal),
    db: Session = Depends(get_db),
) -> list[dict]:
    commitment = next(
        (c for c in assistant.list_commitments(db, principal.tenant_id) if c.id == commitment_id),
        None,
    )
    if commitment is None:
        raise HTTPException(status_code=404, detail="commitment not found")
    return related_commitments(
        db, principal.tenant_id, commitment.what, exclude_id=commitment.id
    )


@router.get("/actions")
def list_actions(
    status: str | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=200),
    principal: Principal = Depends(get_principal),
    db: Session = Depends(get_db),
) -> list[dict]:
    rows = assistant.list_actions(db, principal.tenant_id, status, limit)
    return [
        {
            "id": r.id,
            "type": r.action_type,
            "status": r.status,
            "execution_id": r.execution_id,
            "source_event_id": r.source_event_id,
            "result": r.result_json,
        }
        for r in rows
    ]


@router.get("/inbox")
def list_inbox(
    status: str | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=200),
    principal: Principal = Depends(get_principal),
    db: Session = Depends(get_db),
) -> list[dict]:
    rows = assistant.list_inbox(db, principal.tenant_id, status, limit)
    return [
        {
            "id": r.id,
            "source": r.source,
            "external_id": r.external_id,
            "type": r.event_type,
            "status": r.status,
            "received_at": r.received_at.isoformat(),
        }
        for r in rows
    ]


@router.get("/notifications/unread-count")
def notifications_unread_count(
    principal: Principal = Depends(get_principal),
    db: Session = Depends(get_db),
) -> dict:
    return {"unread": assistant.unread_notification_count(db, principal.tenant_id)}


@router.get("/notifications")
def list_notifications(
    status: str | None = Query(default=None),
    channel: str | None = Query(default=None),
    unread: bool | None = Query(default=None),
    limit: int = Query(default=100, ge=1, le=200),
    principal: Principal = Depends(get_principal),
    db: Session = Depends(get_db),
) -> list[dict]:
    rows = assistant.list_notifications(
        db, principal.tenant_id, status=status, channel=channel, unread=unread, limit=limit
    )
    return [_notification_dict(row) for row in rows]


@router.post("/notifications/read-all")
def notifications_read_all(
    principal: Principal = Depends(get_principal),
    db: Session = Depends(get_db),
) -> dict:
    count = assistant.mark_all_notifications_read(db, principal.tenant_id)
    return {"updated": count}


@router.post("/notifications/{notification_id}/read")
def notification_read(
    notification_id: str,
    principal: Principal = Depends(get_principal),
    db: Session = Depends(get_db),
) -> dict:
    row = assistant.mark_notification_read(db, principal.tenant_id, notification_id)
    if row is None:
        raise HTTPException(status_code=404, detail="notification not found")
    return _notification_dict(row)


@router.post("/notifications/{notification_id}/retry")
async def notification_retry(
    notification_id: str,
    principal: Principal = Depends(get_principal),
    db: Session = Depends(get_db),
) -> dict:
    row = await notification_channels.retry_notification(
        db, principal.tenant_id, notification_id
    )
    if row is None:
        raise HTTPException(status_code=404, detail="notification not found")
    return _notification_dict(row)


class ConnectionCreateRequest(BaseModel):
    kind: str = Field(min_length=1, max_length=16)
    provider: str = Field(min_length=1, max_length=64)
    name: str = Field(default="default", max_length=100)
    auth_type: str | None = Field(default=None, max_length=32)
    secret_ref: str | None = Field(default=None, max_length=255)
    config: dict[str, Any] = Field(default_factory=dict)
    scopes: list[str] = Field(default_factory=list)
    enabled: bool = False


class ConnectionUpdateRequest(BaseModel):
    name: str | None = Field(default=None, max_length=100)
    auth_type: str | None = Field(default=None, max_length=32)
    secret_ref: str | None = Field(default=None, max_length=255)
    config: dict[str, Any] | None = None
    scopes: list[str] | None = None


@router.get("/connections")
def list_connections(
    kind: str | None = Query(default=None),
    principal: Principal = Depends(get_principal),
    db: Session = Depends(get_db),
) -> list[dict]:
    rows = connections.list_connections(
        db, principal.tenant_id, principal.principal_id, kind
    )
    return [_connection_dict(row) for row in rows]


@router.post("/connections", status_code=201)
def create_connection(
    req: ConnectionCreateRequest,
    principal: Principal = Depends(get_principal),
    db: Session = Depends(get_db),
) -> dict:
    try:
        row = connections.create_connection(
            db,
            principal.tenant_id,
            principal.principal_id,
            kind=req.kind,
            provider=req.provider,
            name=req.name,
            auth_type=req.auth_type,
            secret_ref=req.secret_ref,
            config=req.config,
            scopes=req.scopes,
            enabled=req.enabled,
        )
    except connections.InvalidConnection as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    audit.record(
        db,
        principal.tenant_id,
        principal.principal_id,
        "connection.create",
        "capability_connection",
        row.id,
        {"kind": row.kind, "provider": row.provider, "enabled": row.enabled},
    )
    return _connection_dict(row)


@router.get("/connections/{connection_id}")
def get_connection(
    connection_id: str,
    principal: Principal = Depends(get_principal),
    db: Session = Depends(get_db),
) -> dict:
    try:
        row = connections.get_connection(db, principal.tenant_id, connection_id)
    except connections.NotFound:
        raise HTTPException(status_code=404, detail="connection not found")
    return _connection_dict(row)


@router.patch("/connections/{connection_id}")
def update_connection(
    connection_id: str,
    req: ConnectionUpdateRequest,
    principal: Principal = Depends(get_principal),
    db: Session = Depends(get_db),
) -> dict:
    try:
        row = connections.update_connection(
            db,
            principal.tenant_id,
            connection_id,
            name=req.name,
            auth_type=req.auth_type,
            secret_ref=req.secret_ref,
            config=req.config,
            scopes=req.scopes,
        )
    except connections.NotFound:
        raise HTTPException(status_code=404, detail="connection not found")
    except connections.InvalidConnection as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    audit.record(
        db,
        principal.tenant_id,
        principal.principal_id,
        "connection.update",
        "capability_connection",
        row.id,
        {"kind": row.kind, "provider": row.provider, "status": row.status},
    )
    return _connection_dict(row)


@router.delete("/connections/{connection_id}")
def delete_connection(
    connection_id: str,
    principal: Principal = Depends(get_principal),
    db: Session = Depends(get_db),
) -> dict:
    try:
        connections.delete_connection(db, principal.tenant_id, connection_id)
    except connections.NotFound:
        raise HTTPException(status_code=404, detail="connection not found")
    audit.record(
        db,
        principal.tenant_id,
        principal.principal_id,
        "connection.delete",
        "capability_connection",
        connection_id,
        {},
    )
    return {"deleted": True}


@router.post("/connections/{connection_id}/enable")
def enable_connection(
    connection_id: str,
    principal: Principal = Depends(get_principal),
    db: Session = Depends(get_db),
) -> dict:
    try:
        row = connections.enable_connection(
            db, principal.tenant_id, connection_id
        )
    except connections.NotFound:
        raise HTTPException(status_code=404, detail="connection not found")
    except connections.InvalidConnection as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    audit.record(
        db,
        principal.tenant_id,
        principal.principal_id,
        "connection.enable",
        "capability_connection",
        row.id,
        {"kind": row.kind, "provider": row.provider},
    )
    return _connection_dict(row)


@router.post("/connections/{connection_id}/disable")
def disable_connection(
    connection_id: str,
    principal: Principal = Depends(get_principal),
    db: Session = Depends(get_db),
) -> dict:
    try:
        row = connections.disable_connection(
            db, principal.tenant_id, connection_id
        )
    except connections.NotFound:
        raise HTTPException(status_code=404, detail="connection not found")
    audit.record(
        db,
        principal.tenant_id,
        principal.principal_id,
        "connection.disable",
        "capability_connection",
        row.id,
        {"kind": row.kind, "provider": row.provider},
    )
    return _connection_dict(row)


@router.post("/connections/{connection_id}/sync")
def sync_connection(
    connection_id: str,
    principal: Principal = Depends(get_principal),
    db: Session = Depends(get_db),
) -> dict:
    try:
        result = connections.sync_connection(
            db, principal.tenant_id, connection_id
        )
    except connections.NotFound:
        raise HTTPException(status_code=404, detail="connection not found")
    except connections.InvalidConnection as exc:
        raise HTTPException(status_code=409, detail=str(exc))
    except connections.SyncFailed as exc:
        raise HTTPException(status_code=502, detail=str(exc))
    audit.record(
        db,
        principal.tenant_id,
        principal.principal_id,
        "connection.sync",
        "capability_connection",
        connection_id,
        {
            "fetched": result["fetched"],
            "ingested": result["ingested"],
            "cursor": result["cursor"],
        },
    )
    return result
