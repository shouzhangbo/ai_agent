from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.auth import Principal, get_principal
from app.db import get_db
from app.models import utcnow
from app.repositories import schedules as schedule_repo
from app.services.scheduler import next_run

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
        nxt = next_run(req.cron, utcnow())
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
