from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.auth import Principal, get_principal
from app.db import get_db
from app.services import audit
from app.services import handoff as handoff_service

router = APIRouter(prefix="/v1")


class HandoffRequest(BaseModel):
    to_host: Literal["cloud", "local"]
    device_id: str | None = None
    package: dict[str, Any] | None = None
    auto_accept: bool = True


class HandoffAckRequest(BaseModel):
    accepted: bool


@router.post("/executions/{execution_id}/handoff")
def create_handoff(
    execution_id: str,
    req: HandoffRequest,
    principal: Principal = Depends(get_principal),
    db: Session = Depends(get_db),
) -> dict:
    try:
        if req.to_host == "cloud" and req.package:
            execution = handoff_service.import_task_package(
                db, principal.tenant_id, req.package
            )
            return {
                "execution_id": execution.id,
                "host": execution.host_type,
                "epoch": execution.host_epoch,
            }
        handoff = handoff_service.start_handoff(
            db,
            principal.tenant_id,
            execution_id,
            req.to_host,
            to_device_id=req.device_id,
        )
        audit.record(
            db,
            principal.tenant_id,
            principal.principal_id,
            "execution.handoff",
            "handoff",
            handoff.id,
            {"to_host": req.to_host},
        )
        if req.auto_accept:
            handoff = handoff_service.complete_handoff(
                db, principal.tenant_id, handoff.id, True
            )
            return {
                "handoff_id": handoff.id,
                "status": handoff.status,
                "epoch": handoff.to_epoch,
                "package": handoff.package_json,
            }
        return {
            "handoff_id": handoff.id,
            "status": handoff.status,
            "package": handoff.package_json,
        }
    except handoff_service.HandoffError as exc:
        raise HTTPException(status_code=409, detail=str(exc))


@router.post("/handoffs/{handoff_id}/ack")
def ack_handoff(
    handoff_id: str,
    req: HandoffAckRequest,
    principal: Principal = Depends(get_principal),
    db: Session = Depends(get_db),
) -> dict:
    try:
        handoff = handoff_service.complete_handoff(
            db, principal.tenant_id, handoff_id, req.accepted
        )
    except handoff_service.HandoffError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    return {"handoff_id": handoff.id, "status": handoff.status}
