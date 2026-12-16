import asyncio
from typing import Any

from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel, Field

from app.api.devices import gateway, router
from app.config import settings

app = FastAPI(title="device-gateway", version="0.1.0")
app.include_router(router)


class NotifyPayload(BaseModel):
    id: str | None = None
    title: str = ""
    body: str = ""
    priority: str = "normal"
    sourceKind: str | None = None
    sourceId: str | None = None


class InternalNotifyRequest(BaseModel):
    tenant_id: str
    device_id: str
    notification: NotifyPayload
    timeout_seconds: float | None = None


class InternalCallRequest(BaseModel):
    tenant_id: str
    device_id: str
    tool: str
    args: dict[str, Any] = Field(default_factory=dict)
    execution_id: str | None = None
    step_id: str | None = None
    epoch: int | None = None
    timeout_seconds: float | None = None
    idempotency_key: str | None = None


@app.post("/internal/tools/call")
async def internal_call(
    req: InternalCallRequest,
    x_internal_token: str | None = Header(default=None),
) -> dict:
    if settings.internal_token and x_internal_token != settings.internal_token:
        raise HTTPException(status_code=401, detail="invalid internal token")
    try:
        return await gateway.call_tool(
            req.tenant_id,
            req.device_id,
            req.tool,
            req.args,
            execution_id=req.execution_id,
            step_id=req.step_id,
            timeout=req.timeout_seconds,
            epoch=req.epoch,
            idempotency_key=req.idempotency_key,
        )
    except asyncio.TimeoutError:
        raise HTTPException(status_code=504, detail="device tool timeout")
    except RuntimeError as exc:
        raise HTTPException(status_code=409, detail=str(exc))


@app.post("/internal/notify")
async def internal_notify(
    req: InternalNotifyRequest,
    x_internal_token: str | None = Header(default=None),
) -> dict:
    if settings.internal_token and x_internal_token != settings.internal_token:
        raise HTTPException(status_code=401, detail="invalid internal token")
    try:
        return await gateway.notify(
            req.tenant_id,
            req.device_id,
            req.notification.model_dump(exclude_none=True),
            timeout=req.timeout_seconds,
        )
    except RuntimeError as exc:
        detail = str(exc)
        if "timeout" in detail:
            raise HTTPException(status_code=504, detail=detail)
        raise HTTPException(status_code=409, detail=detail)
