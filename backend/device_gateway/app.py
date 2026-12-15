from typing import Any

from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel, Field

from app.api.devices import gateway, router
from app.config import settings

app = FastAPI(title="device-gateway", version="0.1.0")
app.include_router(router)


class InternalCallRequest(BaseModel):
    tenant_id: str
    device_id: str
    tool: str
    args: dict[str, Any] = Field(default_factory=dict)
    execution_id: str | None = None
    step_id: str | None = None
    epoch: int | None = None
    timeout_seconds: float | None = None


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
        )
    except RuntimeError as exc:
        raise HTTPException(status_code=409, detail=str(exc))
