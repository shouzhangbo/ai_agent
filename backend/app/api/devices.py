import asyncio
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, WebSocket, WebSocketDisconnect
from pydantic import BaseModel, Field

from app.auth import Principal, get_principal
from app.device.gateway import DeviceGateway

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


class CallLocalToolRequest(BaseModel):
    args: dict[str, Any] = Field(default_factory=dict)
    execution_id: str | None = None
    step_id: str | None = None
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
        )
    except RuntimeError as exc:
        raise HTTPException(status_code=409, detail=str(exc))
    except asyncio.TimeoutError:
        raise HTTPException(status_code=504, detail="device tool timeout")
