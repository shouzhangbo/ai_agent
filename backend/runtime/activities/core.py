import asyncio
import json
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
        context = assemble_agent_context(
            db,
            req["tenant_id"],
            req["execution_id"],
            req.get("agent_profile_id"),
        )
        logical = f"context.snapshot:{req.get('agent_profile_id') or 'default'}"
        projections.start_step(
            db,
            req["tenant_id"],
            req["execution_id"],
            logical,
            "context",
            {
                "agent_profile_id": req.get("agent_profile_id"),
                "tool_names": [entry.get("name") for entry in context.get("tools") or []],
            },
        )
        projections.finish_step(
            db,
            req["tenant_id"],
            req["execution_id"],
            logical,
            "SUCCEEDED",
            output_summary={
                "system": context.get("system"),
                "context_blocks": context.get("context_blocks"),
                "model_settings": context.get("model_settings"),
                "skills_injected": context.get("skills_injected"),
                "skills_skipped": context.get("skills_skipped"),
                "dropped": context.get("dropped"),
                "tool_names": [entry.get("name") for entry in context.get("tools") or []],
            },
        )
        return context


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
            budget.check_budget(db, tenant_id, "token", 1, execution_id)
            projections.start_step(
                db, tenant_id, execution_id, logical, "llm", {"prompt": req.get("prompt")}
            )
    try:
        result = await llm.call_llm(req)
        if tenant_id:
            text = str(result.get("text") or "")
            tokens = int(result.get("usage_tokens") or 0) or max(
                1, (len(req.get("prompt", "")) + len(text)) // 4
            )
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
            resolved = mcp_repo.resolve_tool(db, tenant_id, tool_name)
            if resolved is not None:
                tool_row, server_row = resolved
                call_name = tool_row.tool_name
                endpoint = server_row.endpoint
                transport = server_row.transport
                server_id = server_row.id
    if tenant_id and execution_id:
        with SessionLocal() as db:
            budget.check_budget(db, tenant_id, "tool", 1, execution_id)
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

    from app.models import DeviceTool, McpServer, McpTool

    with SessionLocal() as db:
        risk = req.get("risk")
        read_only = bool(req.get("read_only"))
        tool = req["tool"]
        if not risk:
            risk = db.scalar(
                select(McpTool.risk_level)
                .join(McpServer, McpTool.server_id == McpServer.id)
                .where(
                    McpServer.tenant_id == req["tenant_id"],
                    or_(
                        McpTool.tool_name == tool,
                        McpTool.namespaced_name == tool,
                    ),
                )
                .limit(1)
            )
        if not risk:
            device_name = tool
            for prefix in ("device__", "device."):
                if device_name.startswith(prefix):
                    device_name = device_name[len(prefix) :]
                    break
            device_tool = db.scalar(
                select(DeviceTool)
                .where(
                    DeviceTool.tenant_id == req["tenant_id"],
                    DeviceTool.tool_name == device_name,
                )
                .limit(1)
            )
            if device_tool is not None:
                if device_tool.require_approval:
                    risk = "high"
                elif device_tool.read_only:
                    risk = "low"
                    read_only = True
                else:
                    risk = "medium"
        if not risk:
            if tool.startswith("skill__") or ":" in tool:
                risk = "low"
                read_only = True
            else:
                risk = "low"
        return policy.decide_tool_call(
            db,
            req["tenant_id"],
            req["execution_id"],
            tool,
            risk,
            read_only,
        )


@activity.defn
async def skill_script_call(req: dict[str, Any]) -> dict[str, Any]:
    from app.repositories import skills as skills_repo
    from app.services import skill_scripts

    logical = _logical(req, "skill")
    tenant_id = req.get("tenant_id")
    execution_id = req.get("execution_id")
    skill_id = req.get("skill_id")
    script_id = req.get("script_id")
    tool_name = f"skill:{skill_id}:{script_id}"
    risk = req.get("risk") or "low"
    skill = None
    if tenant_id and skill_id:
        with SessionLocal() as db:
            skill = skills_repo.get_skill(db, tenant_id, skill_id)
    if skill is None:
        return {"ok": False, "status": "error", "error": "skill not found"}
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
            budget.check_budget(db, tenant_id, "tool", 1, execution_id)
            projections.start_step(
                db,
                tenant_id,
                execution_id,
                logical,
                "skill",
                {"skill_id": skill_id, "script_id": script_id, "args": req.get("args") or {}},
            )
    started = utcnow()
    try:
        stdin_text = req.get("input")
        if stdin_text is None:
            stdin_text = json.dumps(req.get("args") or {}, ensure_ascii=False)
        result = await asyncio.to_thread(
            skill_scripts.run_skill_script, skill, script_id, stdin_text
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
                )
        raise
    duration_ms = int((utcnow() - started).total_seconds() * 1000)
    ok = bool(result.get("ok")) if isinstance(result, dict) else False
    step_status = "SUCCEEDED" if ok else "FAILED"
    if tenant_id and execution_id:
        with SessionLocal() as db:
            projections.finish_step(
                db,
                tenant_id,
                execution_id,
                logical,
                step_status,
                output_summary=result if isinstance(result, dict) else {"result": str(result)[:500]},
                error=None if ok else {"message": (result or {}).get("error") or (result or {}).get("status")},
            )
            projections.record_tool_invocation(
                db,
                tenant_id,
                execution_id,
                tool_name,
                risk,
                step_status,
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
                model_or_tool=tool_name,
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
    result = await evaluator.evaluate_with_fallback(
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
    summary = (
        req.get("results")
        or req.get("tool_result")
        or {"text": req.get("final_text") or "no result"}
    )
    answer = req.get("final_text") or (
        summary.get("text") if isinstance(summary, dict) else None
    )
    if req.get("results"):
        try:
            from runtime.activities import llm

            generated = await llm.call_aggregate(req.get("prompt") or "", summary)
            if generated:
                answer = generated
        except Exception:  # noqa: BLE001
            pass
    result = {
        "summary": summary,
        "answer": answer,
        "prompt": req.get("prompt"),
    }
    if tenant_id and execution_id:
        with SessionLocal() as db:
            projections.finish_step(
                db, tenant_id, execution_id, logical, "SUCCEEDED", output_summary={"aggregated": True}
            )
    return result


@activity.defn
async def extract_memory(req: dict[str, Any]) -> dict[str, Any]:
    from app.services import memory

    with SessionLocal() as db:
        execution = repo.get_execution(db, req["tenant_id"], req["execution_id"])
        principal_id = execution.created_by or "assistant"
        item = memory.extract_and_store(
            db,
            req["tenant_id"],
            principal_id,
            execution_id=execution.id,
            prompt=req.get("prompt") or execution.prompt,
            result=req.get("result"),
        )
        return {"stored": bool(item), "key": item.key if item else None}
