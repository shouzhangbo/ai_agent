from datetime import datetime, timezone
from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.auth import Principal, get_principal
from app.db import get_db
from app.models import utcnow
from app.repositories import schedules as schedule_repo
from app.services.scheduler import backfill_schedule, next_run, trigger_now

router = APIRouter(prefix="/v1/schedules")


class ScheduleCreateRequest(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    cron: str = Field(min_length=1, max_length=128)
    timezone: str = "UTC"
    input_template: dict[str, Any] | None = None
    agent_profile_id: str | None = None
    workspace_id: str | None = None


def _view(schedule) -> dict:
    return {
        "id": schedule.id,
        "name": schedule.name,
        "cron": schedule.cron,
        "timezone": schedule.timezone,
        "status": schedule.status,
        "next_run_at": schedule.next_run_at.isoformat() if schedule.next_run_at else None,
    }


@router.post("", status_code=201)
def create_schedule(
    req: ScheduleCreateRequest,
    principal: Principal = Depends(get_principal),
    db: Session = Depends(get_db),
) -> dict:
    try:
        nxt = next_run(req.cron, utcnow(), req.timezone)
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=422, detail=f"invalid cron: {exc}")
    schedule = schedule_repo.create_schedule(
        db,
        principal.tenant_id,
        req.name,
        req.cron,
        req.timezone,
        req.input_template,
        req.agent_profile_id,
        req.workspace_id,
        nxt,
    )
    return _view(schedule)


@router.get("")
def list_schedules(
    principal: Principal = Depends(get_principal),
    db: Session = Depends(get_db),
) -> list[dict]:
    return [_view(s) for s in schedule_repo.list_schedules(db, principal.tenant_id)]


class ScheduleUpdateRequest(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=200)
    cron: str | None = Field(default=None, min_length=1, max_length=128)
    timezone: str | None = None
    status: str | None = None


@router.patch("/{schedule_id}")
def update_schedule(
    schedule_id: str,
    req: ScheduleUpdateRequest,
    principal: Principal = Depends(get_principal),
    db: Session = Depends(get_db),
) -> dict:
    next_run_at = None
    current = schedule_repo.get_schedule(db, principal.tenant_id, schedule_id)
    if current is None:
        raise HTTPException(status_code=404, detail="schedule not found")
    if req.cron:
        try:
            next_run_at = next_run(
                req.cron, utcnow(), req.timezone or current.timezone
            )
        except Exception as exc:  # noqa: BLE001
            raise HTTPException(status_code=422, detail=f"invalid cron: {exc}")
    schedule = schedule_repo.update_schedule(
        db,
        principal.tenant_id,
        schedule_id,
        name=req.name,
        cron=req.cron,
        timezone=req.timezone,
        status=req.status,
        next_run_at=next_run_at,
    )
    if schedule is None:
        raise HTTPException(status_code=404, detail="schedule not found")
    return _view(schedule)


@router.get("/{schedule_id}/runs")
def list_runs(
    schedule_id: str,
    limit: int = 50,
    principal: Principal = Depends(get_principal),
    db: Session = Depends(get_db),
) -> list[dict]:
    rows = schedule_repo.list_runs(db, principal.tenant_id, schedule_id, limit)
    return [
        {
            "id": row.id,
            "scheduled_for": row.scheduled_for.isoformat(),
            "status": row.status,
            "execution_id": row.execution_id,
        }
        for row in rows
    ]


@router.post("/{schedule_id}/pause")
def pause_schedule(
    schedule_id: str,
    principal: Principal = Depends(get_principal),
    db: Session = Depends(get_db),
) -> dict:
    schedule = schedule_repo.set_status(
        db, principal.tenant_id, schedule_id, "paused"
    )
    if schedule is None:
        raise HTTPException(status_code=404, detail="schedule not found")
    return _view(schedule)


@router.post("/{schedule_id}/resume")
def resume_schedule(
    schedule_id: str,
    principal: Principal = Depends(get_principal),
    db: Session = Depends(get_db),
) -> dict:
    schedule = schedule_repo.set_status(
        db, principal.tenant_id, schedule_id, "active"
    )
    if schedule is None:
        raise HTTPException(status_code=404, detail="schedule not found")
    return _view(schedule)


@router.post("/{schedule_id}/trigger")
def trigger_schedule(
    schedule_id: str,
    principal: Principal = Depends(get_principal),
    db: Session = Depends(get_db),
) -> dict:
    try:
        return trigger_now(db, principal.tenant_id, schedule_id)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc))


class BackfillRequest(BaseModel):
    start: datetime
    end: datetime
    limit: int = Field(default=100, ge=1, le=500)


def _utc_naive(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value
    return value.astimezone(timezone.utc).replace(tzinfo=None)


@router.post("/{schedule_id}/backfill")
def backfill(
    schedule_id: str,
    req: BackfillRequest,
    principal: Principal = Depends(get_principal),
    db: Session = Depends(get_db),
) -> dict:
    try:
        return backfill_schedule(
            db,
            principal.tenant_id,
            schedule_id,
            _utc_naive(req.start),
            _utc_naive(req.end),
            req.limit,
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc))
