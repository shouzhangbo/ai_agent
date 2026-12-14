from fastapi import APIRouter, Depends
from fastapi.responses import PlainTextResponse
from sqlalchemy import func, select, text
from sqlalchemy.orm import Session

from app.db import get_db
from app.models import Device, Execution, Outbox

router = APIRouter()


@router.get("/healthz")
def healthz(db: Session = Depends(get_db)) -> dict:
    db.execute(text("SELECT 1"))
    return {"status": "ok"}


@router.get("/readyz")
def readyz(db: Session = Depends(get_db)) -> dict:
    db.execute(text("SELECT 1"))
    return {"status": "ready"}


@router.get("/metrics")
def metrics(db: Session = Depends(get_db)) -> PlainTextResponse:
    executions = int(
        db.scalar(select(func.count()).select_from(Execution)) or 0
    )
    outbox = int(
        db.scalar(
            select(func.count())
            .select_from(Outbox)
            .where(Outbox.published_at.is_(None))
        )
        or 0
    )
    devices = int(
        db.scalar(
            select(func.count())
            .select_from(Device)
            .where(Device.status == "online")
        )
        or 0
    )
    body = (
        "# HELP agent_executions_total Total executions\n"
        "# TYPE agent_executions_total gauge\n"
        f"agent_executions_total {executions}\n"
        "# HELP agent_outbox_unpublished Unpublished outbox rows\n"
        "# TYPE agent_outbox_unpublished gauge\n"
        f"agent_outbox_unpublished {outbox}\n"
        "# HELP agent_devices_online Online devices\n"
        "# TYPE agent_devices_online gauge\n"
        f"agent_devices_online {devices}\n"
    )
    return PlainTextResponse(body)
