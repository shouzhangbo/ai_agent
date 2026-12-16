from typing import Any

import httpx
from temporalio import activity

from app.config import settings
from app.db import SessionLocal
from app.models import utcnow
from app.repositories import usage as usage_repo
from app.services import projections


@activity.defn
async def local_tool_call(req: dict[str, Any]) -> dict[str, Any]:
    timeout = float(req.get("timeout_seconds") or settings.device_tool_timeout_seconds)
    tenant_id = req.get("tenant_id")
    execution_id = req.get("execution_id")
    logical = req.get("logical_step_id") or f"device:{req.get('tool')}"
    if tenant_id and execution_id:
        with SessionLocal() as db:
            existing = projections.get_step(
                db, tenant_id, execution_id, logical
            )
            if existing is not None:
                if existing.status == "SUCCEEDED" and isinstance(
                    existing.output_summary, dict
                ):
                    return existing.output_summary
                if existing.status in {"RUNNING", "RESULT_UNKNOWN"}:
                    projections.finish_step(
                        db,
                        tenant_id,
                        execution_id,
                        logical,
                        "RESULT_UNKNOWN",
                        error={"code": "RESULT_UNKNOWN"},
                    )
                    return {
                        "ok": False,
                        "status": "RESULT_UNKNOWN",
                        "error": {"code": "RESULT_UNKNOWN"},
                    }
            projections.start_step(
                db,
                tenant_id,
                execution_id,
                logical,
                "device_tool",
                {"device_id": req.get("device_id"), "tool": req.get("tool"), "args": req.get("args")},
            )
    idempotency_key = req.get("idempotency_key") or (
        f"{tenant_id}:{execution_id or 'adhoc'}:{logical}"
    )
    payload = {
        "tenant_id": req["tenant_id"],
        "device_id": req["device_id"],
        "tool": req["tool"],
        "args": req.get("args") or {},
        "execution_id": req.get("execution_id"),
        "step_id": req.get("step_id") or logical,
        "epoch": req.get("epoch"),
        "timeout_seconds": timeout,
        "idempotency_key": idempotency_key,
    }
    started = utcnow()
    try:
        async with httpx.AsyncClient(timeout=timeout + 5) as client:
            resp = await client.post(
                f"{settings.device_gateway_url.rstrip('/')}/internal/tools/call",
                json=payload,
                headers={"X-Internal-Token": settings.internal_token},
            )
            resp.raise_for_status()
            result = resp.json()
    except Exception as exc:  # noqa: BLE001
        if tenant_id and execution_id:
            with SessionLocal() as db:
                projections.finish_step(
                    db, tenant_id, execution_id, logical, "FAILED", error={"message": str(exc)}
                )
                projections.record_tool_invocation(
                    db,
                    tenant_id,
                    execution_id,
                    req.get("tool") or "unknown",
                    "medium",
                    "FAILED",
                    input_obj=req.get("args"),
                    error={"message": str(exc)},
                )
        raise
    duration_ms = int((utcnow() - started).total_seconds() * 1000)
    if tenant_id and execution_id:
        with SessionLocal() as db:
            projections.finish_step(
                db,
                tenant_id,
                execution_id,
                logical,
                "SUCCEEDED",
                output_summary=result if isinstance(result, dict) else {"result": str(result)[:500]},
            )
            projections.record_tool_invocation(
                db,
                tenant_id,
                execution_id,
                req.get("tool") or "unknown",
                "medium",
                "SUCCEEDED",
                input_obj=req.get("args"),
                output_summary=result if isinstance(result, dict) else {"result": str(result)[:500]},
                duration_ms=duration_ms,
            )
    if tenant_id:
        with SessionLocal() as db:
            usage_repo.record(
                db,
                tenant_id,
                "tool",
                1,
                execution_id=execution_id,
                model_or_tool=f"device:{req.get('tool')}",
            )
    return result
