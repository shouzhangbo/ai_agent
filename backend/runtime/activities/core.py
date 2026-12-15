import uuid
from typing import Any

from temporalio import activity

from app.config import settings
from app.db import SessionLocal
from app.models import utcnow
from app.repositories import approvals as approval_repo
from app.repositories import executions as repo
from app.repositories import mcp as mcp_repo
from app.repositories import tasks as tasks_repo
from app.repositories import usage as usage_repo
from app.services import budget, evaluator, planner, policy, projections


def _logical(req: dict[str, Any], prefix: str) -> str:
    return req.get("logical_step_id") or f"{prefix}:{uuid.uuid4()}"


def _artifact_from_result(
    db, tenant_id: str, execution_id: str, result: dict[str, Any]
) -> None:
    ref = result.get("artifactRef")
    if not isinstance(ref, str) or not ref:
        nested = result.get("structuredContent")
        if isinstance(nested, dict):
            ref = nested.get("artifactRef")
    if isinstance(ref, str) and ref:
        projections.record_artifact(
            db,
            tenant_id,
            execution_id,
            ref,
            file_name=result.get("fileName") or result.get("name"),
            mime_type=result.get("mimeType"),
            size_bytes=result.get("sizeBytes"),
            sha256=result.get("sha256"),
        )


@activity.defn
async def set_status(req: dict[str, Any]) -> None:
    patch: dict[str, Any] = {}
    if "result" in req:
        patch["result_json"] = req["result"]
    if "error" in req:
        patch["error_json"] = req["error"]
    with SessionLocal() as db:
        repo.set_status(
            db, req["tenant_id"], req["execution_id"], req["status"], **patch
        )


@activity.defn
async def append_event(req: dict[str, Any]) -> int:
    with SessionLocal() as db:
        return repo.append_event(
            db,
            req["tenant_id"],
            req["execution_id"],
            req["type"],
            req.get("payload") or {},
            req.get("trace_id"),
        )


@activity.defn
async def understand(inp: dict[str, Any]) -> dict[str, Any]:
    logical = _logical(inp, "understand")
    tenant_id = inp.get("tenant_id")
    if not tenant_id:
        return {"goal": inp.get("prompt", ""), "needs_input": False}
    execution_id = inp["execution_id"]
    with SessionLocal() as db:
        projections.start_step(
            db, tenant_id, execution_id, logical, "understand", {"prompt": inp.get("prompt")}
        )
    try:
        result = {"goal": inp.get("prompt", ""), "needs_input": False}
    except Exception as exc:  # noqa: BLE001
        with SessionLocal() as db:
            projections.finish_step(
                db, tenant_id, execution_id, logical, "FAILED", error={"message": str(exc)}
            )
        raise
    with SessionLocal() as db:
        projections.finish_step(
            db, tenant_id, execution_id, logical, "SUCCEEDED", output_summary=result
        )
    return result


@activity.defn
async def plan(inp: dict[str, Any]) -> dict[str, Any]:
    logical = _logical(inp, "plan")
    tenant_id = inp.get("tenant_id")
    if not tenant_id:
        return await planner.build_plan(inp.get("prompt", ""))
    execution_id = inp["execution_id"]
    with SessionLocal() as db:
        projections.start_step(
            db, tenant_id, execution_id, logical, "plan", {"prompt": inp.get("prompt")}
        )
    try:
        result = await planner.build_plan(
            inp.get("prompt", ""), (inp.get("input") or {}).get("acceptance")
        )
    except Exception as exc:  # noqa: BLE001
        with SessionLocal() as db:
            projections.finish_step(
                db, tenant_id, execution_id, logical, "FAILED", error={"message": str(exc)}
            )
        raise
    with SessionLocal() as db:
        projections.finish_step(
            db,
            tenant_id,
            execution_id,
            logical,
            "SUCCEEDED",
            output_summary={"task_count": len(result.get("tasks") or [])},
        )
    return result


@activity.defn
async def build_agent_context(req: dict[str, Any]) -> dict[str, Any]:
    from app.services.agent_context import assemble_agent_context

    with SessionLocal() as db:
        return assemble_agent_context(
            db,
            req["tenant_id"],
            req["execution_id"],
            req.get("agent_profile_id"),
        )


@activity.defn
async def persist_plan(req: dict[str, Any]) -> None:
    with SessionLocal() as db:
        tasks_repo.create_plan(
            db, req["tenant_id"], req["execution_id"], req["plan"]
        )


@activity.defn
async def set_task_status(req: dict[str, Any]) -> None:
    with SessionLocal() as db:
        tasks_repo.set_status(
            db,
            req["tenant_id"],
            req["execution_id"],
            req["task_key"],
            req["status"],
            req.get("result"),
        )


@activity.defn
async def llm_call(req: dict[str, Any]) -> dict[str, Any]:
    from runtime.activities import llm

    logical = _logical(req, "llm")
    tenant_id = req.get("tenant_id")
    execution_id = req.get("execution_id")
    if tenant_id and execution_id:
        with SessionLocal() as db:
            projections.start_step(
                db, tenant_id, execution_id, logical, "llm", {"prompt": req.get("prompt")}
            )
    try:
        result = await llm.call_llm(req)
        if tenant_id:
            text = str(result.get("text") or "")
            tokens = max(1, (len(req.get("prompt", "")) + len(text)) // 4)
            with SessionLocal() as db:
                budget.check_budget(
                    db, tenant_id, "token", tokens, req.get("execution_id")
                )
                usage_repo.record(
                    db,
                    tenant_id,
                    "token",
                    tokens,
                    execution_id=req.get("execution_id"),
                    model_or_tool=settings.llm_model,
                )
            result = {**result, "usage_tokens": tokens}
    except Exception as exc:  # noqa: BLE001
        if tenant_id and execution_id:
            with SessionLocal() as db:
                projections.finish_step(
                    db,
                    tenant_id,
                    execution_id,
                    logical,
                    "FAILED",
                    error={"message": str(exc)},
                )
        raise
    if tenant_id and execution_id:
        with SessionLocal() as db:
            projections.finish_step(
                db,
                tenant_id,
                execution_id,
                logical,
                "SUCCEEDED",
                output_summary={"text": str(result.get("text") or "")[:500]},
            )
    return result


@activity.defn
async def mcp_call(req: dict[str, Any]) -> dict[str, Any]:
    from runtime.activities import mcp

    logical = _logical(req, "tool")
    tenant_id = req.get("tenant_id")
    execution_id = req.get("execution_id")
    tool_name = req.get("tool") or "unknown"
    risk = req.get("risk") or "medium"
    call_name = tool_name
    endpoint = req.get("endpoint")
    transport = req.get("transport") or "streamable_http"
    server_id = req.get("server_id")
    if tenant_id and execution_id:
        with SessionLocal() as db:
            resolved = mcp_repo.resolve_tool(db, tenant_id, tool_name)
            if resolved is not None:
                tool_row, server_row = resolved
                call_name = tool_row.tool_name
                endpoint = server_row.endpoint
                transport = server_row.transport
                server_id = server_row.id
    if tenant_id and execution_id:
        with SessionLocal() as db:
            projections.start_step(
                db,
                tenant_id,
                execution_id,
                logical,
                "tool",
                {"tool": tool_name, "args": req.get("args") or {}},
            )
    started = utcnow()
    try:
        result = await mcp.call_tool(
            call_name,
            req.get("args") or {},
            endpoint=endpoint,
            transport=transport,
        )
    except Exception as exc:  # noqa: BLE001
        if tenant_id and execution_id:
            with SessionLocal() as db:
                projections.finish_step(
                    db,
                    tenant_id,
                    execution_id,
                    logical,
                    "FAILED",
                    error={"message": str(exc)},
                )
                projections.record_tool_invocation(
                    db,
                    tenant_id,
                    execution_id,
                    tool_name,
                    risk,
                    "FAILED",
                    input_obj=req.get("args"),
                    error={"message": str(exc)},
                    server_id=server_id,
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
                tool_name,
                risk,
                "SUCCEEDED",
                input_obj=req.get("args"),
                output_summary=result if isinstance(result, dict) else {"result": str(result)[:500]},
                server_id=server_id,
                duration_ms=duration_ms,
            )
            if isinstance(result, dict):
                _artifact_from_result(db, tenant_id, execution_id, result)
    if tenant_id:
        with SessionLocal() as db:
            usage_repo.record(
                db,
                tenant_id,
                "tool",
                1,
                execution_id=execution_id,
                model_or_tool=tool_name,
            )
    return result


@activity.defn
async def check_tool_policy(req: dict[str, Any]) -> dict[str, Any]:
    from sqlalchemy import or_, select

    from app.models import McpServer, McpTool

    with SessionLocal() as db:
        risk = req.get("risk")
        if not risk:
            risk = db.scalar(
                select(McpTool.risk_level)
                .join(McpServer, McpTool.server_id == McpServer.id)
                .where(
                    McpServer.tenant_id == req["tenant_id"],
                    or_(
                        McpTool.tool_name == req["tool"],
                        McpTool.namespaced_name == req["tool"],
                    ),
                )
                .limit(1)
            ) or "low"
        return policy.decide_tool_call(
            db,
            req["tenant_id"],
            req["execution_id"],
            req["tool"],
            risk,
            bool(req.get("read_only")),
        )


@activity.defn
async def create_approval(req: dict[str, Any]) -> dict[str, Any]:
    with SessionLocal() as db:
        approval = approval_repo.create_approval(
            db,
            req["tenant_id"],
            req["execution_id"],
            req.get("step_id"),
            req.get("question"),
            req.get("input_schema"),
        )
        return {"approval_id": approval.id}


@activity.defn
async def consume_approval(req: dict[str, Any]) -> dict[str, Any]:
    with SessionLocal() as db:
        approval = approval_repo.get_approval(
            db, req["tenant_id"], req["approval_id"]
        )
        if approval is None:
            return {"status": "MISSING"}
        if (
            approval.status == "WAITING"
            and approval.expires_at is not None
            and approval.expires_at <= utcnow()
        ):
            approval.status = "EXPIRED"
            approval.consumed_at = utcnow()
            db.commit()
        return {"status": approval.status}


@activity.defn
async def evaluate(req: dict[str, Any]) -> dict[str, Any]:
    logical = _logical(req, "evaluate")
    tenant_id = req.get("tenant_id")
    execution_id = req.get("execution_id")
    if tenant_id and execution_id:
        with SessionLocal() as db:
            projections.start_step(
                db, tenant_id, execution_id, logical, "evaluate", {"keys": list((req.get("results") or {}).keys())}
            )
    result = evaluator.evaluate_results(
        req.get("results") or {}, req.get("acceptance")
    )
    if tenant_id and execution_id:
        with SessionLocal() as db:
            projections.finish_step(
                db,
                tenant_id,
                execution_id,
                logical,
                "SUCCEEDED",
                output_summary={"ok": result["ok"], "gaps": result["gaps"]},
            )
    return result


@activity.defn
async def aggregate(req: dict[str, Any]) -> dict[str, Any]:
    logical = _logical(req, "aggregate")
    tenant_id = req.get("tenant_id")
    execution_id = req.get("execution_id")
    if tenant_id and execution_id:
        with SessionLocal() as db:
            projections.start_step(db, tenant_id, execution_id, logical, "aggregate")
    result = {
        "summary": req.get("results") or req.get("tool_result") or {"text": "no result"},
        "prompt": req.get("prompt"),
    }
    if tenant_id and execution_id:
        with SessionLocal() as db:
            projections.finish_step(
                db, tenant_id, execution_id, logical, "SUCCEEDED", output_summary={"aggregated": True}
            )
    return result
