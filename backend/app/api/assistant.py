import uuid
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.auth import Principal, get_principal
from app.db import get_db
from app.models import AssistantAction, utcnow
from app.repositories import assistant
from app.services import notifier
from app.services.assistant_actions import (
    ActionError,
    ApprovalRequired,
    send_draft,
)
from app.services.assistant_brief import build_brief
from app.services.correlation import related_commitments
from app.services.assistant_scanner import scan_once

router = APIRouter(prefix="/v1/assistant")


class PreferencesRequest(BaseModel):
    autonomy_level: str = "L1"
    channels: list[str] = Field(default_factory=lambda: ["im"])
    quiet_hours: dict[str, Any] | None = None
    daily_cap: int = 5


class IngestEventRequest(BaseModel):
    source: str = Field(min_length=1, max_length=64)
    external_id: str = Field(min_length=1, max_length=255)
    type: str = Field(min_length=1, max_length=64)
    payload: dict[str, Any] = Field(default_factory=dict)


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


@router.post("/feedback")
def feedback(
    req: FeedbackRequest,
    principal: Principal = Depends(get_principal),
    db: Session = Depends(get_db),
) -> dict:
    action = AssistantAction(
        id=str(uuid.uuid4()),
        tenant_id=principal.tenant_id,
        action_type="feedback",
        risk="low",
        status="recorded",
        result_json=req.model_dump(),
        created_at=utcnow(),
    )
    db.add(action)
    db.commit()
    return {"id": action.id, "status": action.status}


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
        result["delivery"] = await notifier.send_text(result["text"])
    return result


@router.get("/preferences")
def get_preferences(
    principal: Principal = Depends(get_principal),
    db: Session = Depends(get_db),
) -> dict:
    pref = assistant.get_preferences(db, principal.tenant_id, principal.principal_id)
    if pref is None:
        return {
            "autonomy_level": "L1",
            "channels": ["im"],
            "quiet_hours": None,
            "daily_cap": 5,
        }
    return {
        "autonomy_level": pref.autonomy_level,
        "channels": pref.channels_json or ["im"],
        "quiet_hours": pref.quiet_hours_json,
        "daily_cap": pref.daily_cap,
    }


@router.put("/preferences")
def put_preferences(
    req: PreferencesRequest,
    principal: Principal = Depends(get_principal),
    db: Session = Depends(get_db),
) -> dict:
    pref = assistant.upsert_preferences(
        db,
        principal.tenant_id,
        principal.principal_id,
        req.autonomy_level,
        req.channels,
        req.quiet_hours,
        req.daily_cap,
    )
    return {
        "autonomy_level": pref.autonomy_level,
        "channels": pref.channels_json or ["im"],
        "quiet_hours": pref.quiet_hours_json,
        "daily_cap": pref.daily_cap,
    }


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
