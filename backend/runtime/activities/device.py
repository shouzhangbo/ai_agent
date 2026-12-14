from typing import Any

import httpx
from temporalio import activity

from app.config import settings
from app.db import SessionLocal
from app.repositories import usage as usage_repo


@activity.defn
async def local_tool_call(req: dict[str, Any]) -> dict[str, Any]:
    timeout = float(req.get("timeout_seconds") or settings.device_tool_timeout_seconds)
    payload = {
        "tenant_id": req["tenant_id"],
        "device_id": req["device_id"],
        "tool": req["tool"],
        "args": req.get("args") or {},
        "execution_id": req.get("execution_id"),
        "step_id": req.get("step_id"),
        "timeout_seconds": timeout,
    }
    async with httpx.AsyncClient(timeout=timeout + 5) as client:
        resp = await client.post(
            f"{settings.device_gateway_url.rstrip('/')}/internal/tools/call",
            json=payload,
            headers={"X-Internal-Token": settings.internal_token},
        )
        resp.raise_for_status()
        result = resp.json()
    if req.get("tenant_id"):
        with SessionLocal() as db:
            usage_repo.record(
                db,
                req["tenant_id"],
                "tool",
                1,
                execution_id=req.get("execution_id"),
                model_or_tool=f"device:{req.get('tool')}",
            )
    return result
