from typing import Any

from temporalio import activity

from app.config import settings
from app.db import SessionLocal
from app.repositories import approvals as approval_repo
from app.repositories import executions as repo
from app.repositories import tasks as tasks_repo
from app.repositories import usage as usage_repo
from app.services import budget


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
    return {"goal": inp.get("prompt", ""), "needs_input": False}


@activity.defn
async def plan(inp: dict[str, Any]) -> dict[str, Any]:
    return {
        "version": 1,
        "tasks": [
            {"key": "collect_a", "title": "收集 A", "dependsOn": []},
            {"key": "collect_b", "title": "收集 B", "dependsOn": []},
            {"key": "write", "title": "汇总", "dependsOn": ["collect_a", "collect_b"]},
        ],
        "maxParallelTasks": 2,
    }


@activity.defn
async def build_agent_context(req: dict[str, Any]) -> dict[str, Any]:
    from app.services.agent_context import assemble_agent_context

    with SessionLocal() as db:
        return assemble_agent_context(db, req["tenant_id"], req["execution_id"])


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

    result = await llm.call_llm(req)
    tenant_id = req.get("tenant_id")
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
    return result


@activity.defn
async def mcp_call(req: dict[str, Any]) -> dict[str, Any]:
    from runtime.activities import mcp

    result = await mcp.call_tool(req.get("tool"), req.get("args") or {})
    tenant_id = req.get("tenant_id")
    if tenant_id:
        with SessionLocal() as db:
            usage_repo.record(
                db,
                tenant_id,
                "tool",
                1,
                execution_id=req.get("execution_id"),
                model_or_tool=req.get("tool"),
            )
    return result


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
        return {"status": approval.status}


@activity.defn
async def aggregate(req: dict[str, Any]) -> dict[str, Any]:
    return {
        "summary": req.get("results") or req.get("tool_result") or {"text": "no result"},
        "prompt": req.get("prompt"),
    }
