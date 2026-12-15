import asyncio
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, WebSocket, WebSocketDisconnect
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.auth import Principal, get_principal
from app.db import get_db
from app.device.gateway import DeviceGateway
from app.repositories import devices as device_repo

router = APIRouter()
gateway = DeviceGateway()


class WebSocketTransport:
    def __init__(self, ws: WebSocket) -> None:
        self.ws = ws

    async def send(self, message: dict[str, Any]) -> None:
        await self.ws.send_json(message)


def parse_device_token(token: str) -> tuple[str, str] | None:
    # dev:<tenant_id>:<device_id>
    parts = token.split(":")
    if len(parts) == 3 and parts[0] == "dev":
        return parts[1], parts[2]
    return None


@router.websocket("/v1/devices/connect")
async def device_connect(ws: WebSocket) -> None:
    await ws.accept()
    parsed = parse_device_token(ws.query_params.get("token") or "")
    if parsed is None:
        await ws.close(code=4401)
        return

    tenant_id, device_id = parsed
    transport = WebSocketTransport(ws)
    gateway.attach(tenant_id, device_id, transport)
    try:
        while True:
            message = await ws.receive_json()
            await gateway.on_message(tenant_id, device_id, message)
    except WebSocketDisconnect:
        pass
    finally:
        gateway.detach(tenant_id, device_id)


@router.get("/v1/devices")
def list_devices(
    limit: int = Query(default=100, ge=1, le=500),
    principal: Principal = Depends(get_principal),
    db: Session = Depends(get_db),
) -> list[dict]:
    return [
        {
            "id": device.id,
            "name": device.name,
            "os": device.os,
            "status": device.status,
            "last_seen_at": device.last_seen_at.isoformat()
            if device.last_seen_at
            else None,
        }
        for device in device_repo.list_devices(db, principal.tenant_id, limit)
    ]


@router.get("/v1/devices/{device_id}")
def get_device(
    device_id: str,
    principal: Principal = Depends(get_principal),
    db: Session = Depends(get_db),
) -> dict:
    device = device_repo.get_device(db, principal.tenant_id, device_id)
    if device is None:
        raise HTTPException(status_code=404, detail="device not found")
    return {
        "id": device.id,
        "name": device.name,
        "os": device.os,
        "status": device.status,
        "connector_version": device.connector_version,
        "last_seen_at": device.last_seen_at.isoformat()
        if device.last_seen_at
        else None,
    }


@router.get("/v1/devices/{device_id}/invocations")
def list_invocations(
    device_id: str,
    limit: int = Query(default=100, ge=1, le=500),
    principal: Principal = Depends(get_principal),
    db: Session = Depends(get_db),
) -> list[dict]:
    return [
        {
            "request_id": row.request_id,
            "tool_name": row.tool_name,
            "status": row.status,
            "execution_id": row.execution_id,
            "created_at": row.created_at.isoformat(),
        }
        for row in device_repo.list_invocations(
            db, principal.tenant_id, device_id, limit
        )
    ]


@router.get("/v1/devices/{device_id}/tools")
def list_device_tools(
    device_id: str,
    principal: Principal = Depends(get_principal),
    db: Session = Depends(get_db),
) -> list[dict]:
    return [
        {
            "name": tool.tool_name,
            "read_only": tool.read_only,
            "require_approval": tool.require_approval,
            "fingerprint": tool.fingerprint,
            "enabled": tool.enabled,
        }
        for tool in device_repo.list_tools(db, principal.tenant_id, device_id)
    ]


class CallLocalToolRequest(BaseModel):
    args: dict[str, Any] = Field(default_factory=dict)
    execution_id: str | None = None
    step_id: str | None = None
    epoch: int | None = None
    timeout_seconds: float | None = None


@router.post("/v1/devices/{device_id}/tools/{tool}/call")
async def call_local_tool(
    device_id: str,
    tool: str,
    req: CallLocalToolRequest,
    principal: Principal = Depends(get_principal),
) -> dict:
    try:
        return await gateway.call_tool(
            principal.tenant_id,
            device_id,
            tool,
            req.args,
            execution_id=req.execution_id,
            step_id=req.step_id,
            timeout=req.timeout_seconds,
            epoch=req.epoch,
        )
    except RuntimeError as exc:
        raise HTTPException(status_code=409, detail=str(exc))
    except asyncio.TimeoutError:
        raise HTTPException(status_code=504, detail="device tool timeout")
