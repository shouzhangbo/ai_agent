import asyncio
import json
from datetime import timedelta

from temporalio import workflow
from temporalio.common import RetryPolicy

with workflow.unsafe.imports_passed_through():
    from app.config import settings
    from runtime.activities import core, device

WAIT_TIMEOUT_DAYS = 7
DEVICE_TOOL_TIMEOUT_SECONDS = 40


def _resolve_tool_entry(tools: list[dict], name: str | None) -> dict | None:
    if not name:
        return None
    for entry in tools:
        if entry.get("name") == name or entry.get("call_name") == name:
            return entry
    return None


class _TaskCancelled(Exception):
    pass


class _TaskAbort(Exception):
    def __init__(self, error: str, reason: str | None = None) -> None:
        super().__init__(error)
        self.error = error
        self.reason = reason


@workflow.defn
class TaskWorkflow:
    def __init__(self) -> None:
        self._user_input = None
        self._paused = False
        self._cancelled = False
        self._started_at = None
        self._max_duration = 0

    @workflow.signal
    def user_input(self, value) -> None:
        self._user_input = value

    @workflow.signal
    def pause(self) -> None:
        self._paused = True

    @workflow.signal
    def resume(self) -> None:
        self._paused = False

    @workflow.signal
    def cancel(self) -> None:
        self._cancelled = True

    async def _checkpoint(
        self, tenant_id: str, execution_id: str, task_key: str
    ) -> None:
        if self._cancelled:
            raise _TaskCancelled()
        if (
            self._max_duration > 0
            and self._started_at is not None
            and (workflow.now() - self._started_at).total_seconds() >= self._max_duration
        ):
            raise _TaskAbort("MAX_DURATION_EXCEEDED")
        if self._paused:
            await workflow.execute_activity(
                core.set_task_status,
                {
                    "tenant_id": tenant_id,
                    "execution_id": execution_id,
                    "task_key": task_key,
                    "status": "PAUSED",
                },
                start_to_close_timeout=timedelta(seconds=30),
            )
            try:
                await workflow.wait_condition(
                    lambda: not self._paused or self._cancelled,
                    timeout=timedelta(days=WAIT_TIMEOUT_DAYS),
                )
            except asyncio.TimeoutError:
                raise _TaskAbort("PAUSE_TIMEOUT")
            if self._cancelled:
                raise _TaskCancelled()
            await workflow.execute_activity(
                core.set_task_status,
                {
                    "tenant_id": tenant_id,
                    "execution_id": execution_id,
                    "task_key": task_key,
                    "status": "RUNNING",
                },
                start_to_close_timeout=timedelta(seconds=30),
            )
        if self._cancelled:
            raise _TaskCancelled()

    async def _event(self, tenant_id: str, execution_id: str, type_: str, payload: dict) -> None:
        await workflow.execute_activity(
            core.append_event,
            {
                "tenant_id": tenant_id,
                "execution_id": execution_id,
                "type": type_,
                "payload": payload,
            },
            start_to_close_timeout=timedelta(seconds=30),
        )

    async def _fail(
        self,
        tenant_id: str,
        execution_id: str,
        task_key: str,
        error: str,
        reason: str | None = None,
    ) -> dict:
        result = {"task": task_key, "error": error}
        if reason:
            result["reason"] = reason
        await workflow.execute_activity(
            core.set_task_status,
            {
                "tenant_id": tenant_id,
                "execution_id": execution_id,
                "task_key": task_key,
                "status": "FAILED",
                "result": result,
            },
            start_to_close_timeout=timedelta(seconds=30),
        )
        await self._event(
            tenant_id, execution_id, "task_failed", {"task": task_key, **result}
        )
        return result

    async def _execute_tool(
        self,
        tenant_id: str,
        execution_id: str,
        task_key: str,
        step: int,
        tool_name: str | None,
        args: dict,
        entry: dict | None,
        inp: dict,
    ) -> dict:
        call_name = (entry or {}).get("call_name") or tool_name or "unknown"
        kind = (entry or {}).get("kind")
        if not kind:
            kind = "device" if inp.get("device_id") else "mcp"
        logical_step_id = f"task:{task_key}.tool.{step}"
        if kind == "device":
            device_id = (entry or {}).get("device_id") or inp.get("device_id")
            return await workflow.execute_activity(
                device.local_tool_call,
                {
                    "tenant_id": tenant_id,
                    "execution_id": execution_id,
                    "logical_step_id": logical_step_id,
                    "device_id": device_id,
                    "epoch": inp.get("host_epoch"),
                    "tool": call_name,
                    "args": args,
                },
                start_to_close_timeout=timedelta(seconds=DEVICE_TOOL_TIMEOUT_SECONDS),
            )
        if kind == "skill_script":
            return await workflow.execute_activity(
                core.skill_script_call,
                {
                    "tenant_id": tenant_id,
                    "execution_id": execution_id,
                    "logical_step_id": logical_step_id,
                    "skill_id": (entry or {}).get("skill_id"),
                    "script_id": (entry or {}).get("script_id"),
                    "args": args,
                    "input": args.get("input") if isinstance(args, dict) else None,
                    "risk": (entry or {}).get("risk_level") or "low",
                },
                start_to_close_timeout=timedelta(seconds=60),
            )
        return await workflow.execute_activity(
            core.mcp_call,
            {
                "tenant_id": tenant_id,
                "execution_id": execution_id,
                "logical_step_id": logical_step_id,
                "tool": call_name,
                "args": args,
            },
            start_to_close_timeout=timedelta(seconds=60),
        )

    async def _policy_decision(
        self,
        tenant_id: str,
        execution_id: str,
        task_key: str,
        step: int,
        call_name: str,
        policy_name: str,
        entry: dict | None,
    ) -> dict | None:
        decision = await workflow.execute_activity(
            core.check_tool_policy,
            {
                "tenant_id": tenant_id,
                "execution_id": execution_id,
                "tool": policy_name,
                "risk": (entry or {}).get("risk_level"),
                "read_only": bool((entry or {}).get("read_only")),
            },
            start_to_close_timeout=timedelta(seconds=30),
        )
        if decision.get("decision") == "deny":
            result = await self._fail(
                tenant_id,
                execution_id,
                task_key,
                "POLICY_DENIED",
                decision.get("reason"),
            )
            return {"denied": result}
        if decision.get("decision") != "approval":
            return None
        question = f"允许任务 {task_key} 执行工具 {call_name}？"
        approval = await workflow.execute_activity(
            core.create_approval,
            {
                "tenant_id": tenant_id,
                "execution_id": execution_id,
                "question": question,
                "input_schema": {"type": "object"},
            },
            start_to_close_timeout=timedelta(seconds=30),
        )
        self._user_input = None
        await self._event(
            tenant_id,
            execution_id,
            "need_user_input",
            {"approval_id": approval["approval_id"], "question": question},
        )
        try:
            await workflow.wait_condition(
                lambda: self._user_input is not None or self._cancelled,
                timeout=timedelta(days=WAIT_TIMEOUT_DAYS),
            )
        except asyncio.TimeoutError:
            await workflow.execute_activity(
                core.consume_approval,
                {
                    "tenant_id": tenant_id,
                    "execution_id": execution_id,
                    "approval_id": approval["approval_id"],
                },
                start_to_close_timeout=timedelta(seconds=30),
            )
            result = await self._fail(
                tenant_id,
                execution_id,
                task_key,
                "APPROVAL_TIMEOUT",
                decision.get("reason"),
            )
            return {"denied": result}
        if self._cancelled:
            raise _TaskCancelled()
        got_input = self._user_input is not None
        self._user_input = None
        status = await workflow.execute_activity(
            core.consume_approval,
            {
                "tenant_id": tenant_id,
                "execution_id": execution_id,
                "approval_id": approval["approval_id"],
            },
            start_to_close_timeout=timedelta(seconds=30),
        )
        if not got_input or status.get("status") != "APPROVED":
            result = await self._fail(
                tenant_id,
                execution_id,
                task_key,
                "APPROVAL_REJECTED",
                decision.get("reason"),
            )
            return {"denied": result}
        return None

    @workflow.run
    async def run(self, inp: dict) -> dict:
        tenant_id = inp["tenant_id"]
        execution_id = inp["execution_id"]
        task_key = inp["task_key"]
        try:
            return await self._run(inp)
        except _TaskCancelled:
            result = {"task": task_key, "status": "CANCELLED"}
            await workflow.execute_activity(
                core.set_task_status,
                {
                    "tenant_id": tenant_id,
                    "execution_id": execution_id,
                    "task_key": task_key,
                    "status": "CANCELLED",
                    "result": result,
                },
                start_to_close_timeout=timedelta(seconds=30),
            )
            return result
        except _TaskAbort as abort:
            return await self._fail(
                tenant_id, execution_id, task_key, abort.error, abort.reason
            )

    async def _run(self, inp: dict) -> dict:
        tenant_id = inp["tenant_id"]
        execution_id = inp["execution_id"]
        task_key = inp["task_key"]
        prompt = inp.get("prompt", "")
        task_def = inp.get("task_def") or {}
        self._started_at = workflow.now()
        self._max_duration = int(inp.get("max_duration_seconds") or 0)

        await self._checkpoint(tenant_id, execution_id, task_key)
        await workflow.execute_activity(
            core.set_task_status,
            {
                "tenant_id": tenant_id,
                "execution_id": execution_id,
                "task_key": task_key,
                "status": "RUNNING",
            },
            start_to_close_timeout=timedelta(seconds=30),
        )
        await self._event(tenant_id, execution_id, "task_start", {"task": task_key})

        agent_context = await workflow.execute_activity(
            core.build_agent_context,
            {
                "tenant_id": tenant_id,
                "execution_id": execution_id,
                "agent_profile_id": task_def.get("agentProfile"),
            },
            start_to_close_timeout=timedelta(seconds=30),
        )
        budget = agent_context.get("budget") or {}
        max_tokens = int(budget.get("max_tokens") or 0)
        max_tool_calls = int(budget.get("max_tool_calls") or 0)
        tools = agent_context.get("tools") or []
        tool_specs = agent_context.get("tool_specs") or []
        max_steps = max(1, int(settings.agent_max_steps))
        history: list[dict] = [
            {"role": "user", "content": f"{prompt}\n子任务：{task_key}"}
        ]
        tool_result = None
        has_tool_result = False
        tokens_used = 0
        tool_calls_used = 0
        final_text: str | None = None
        finished = False

        for step in range(max_steps):
            await self._checkpoint(tenant_id, execution_id, task_key)
            resp = await workflow.execute_activity(
                core.llm_call,
                {
                    "tenant_id": tenant_id,
                    "execution_id": execution_id,
                    "logical_step_id": f"task:{task_key}.llm.{step}",
                    "prompt": history[0]["content"],
                    "step": step,
                    "has_tool_result": has_tool_result,
                    "tool_result": tool_result,
                    "history": history,
                    "tools": tool_specs,
                    "system": agent_context.get("system"),
                    "context_blocks": agent_context.get("context_blocks"),
                    "model_settings": agent_context.get("model_settings"),
                },
                retry_policy=RetryPolicy(maximum_attempts=2),
                start_to_close_timeout=timedelta(minutes=5),
            )
            tokens_used += int(resp.get("usage_tokens") or 0)
            if max_tokens and tokens_used > max_tokens:
                return await self._fail(
                    tenant_id,
                    execution_id,
                    task_key,
                    "BUDGET_EXCEEDED",
                    f"tokens {tokens_used}>{max_tokens}",
                )

            tool = resp.get("tool_call")
            if tool:
                raw_name = tool.get("tool")
                entry = _resolve_tool_entry(tools, raw_name)
                call_name = (entry or {}).get("call_name") or raw_name or "unknown"
                policy_name = (entry or {}).get("key") or call_name
                if max_tool_calls and tool_calls_used >= max_tool_calls:
                    return await self._fail(
                        tenant_id, execution_id, task_key, "BUDGET_EXCEEDED", "tool calls"
                    )
                history.append(
                    {
                        "role": "assistant",
                        "content": resp.get("text") or f"Calling tool {call_name}",
                    }
                )
                blocked = await self._policy_decision(
                    tenant_id,
                    execution_id,
                    task_key,
                    step,
                    call_name,
                    policy_name,
                    entry,
                )
                if blocked is not None:
                    return blocked["denied"]
                await self._checkpoint(tenant_id, execution_id, task_key)
                tool_result = await self._execute_tool(
                    tenant_id,
                    execution_id,
                    task_key,
                    step,
                    raw_name,
                    tool.get("args") or {},
                    entry,
                    inp,
                )
                if (
                    isinstance(tool_result, dict)
                    and (
                        tool_result.get("status") == "RESULT_UNKNOWN"
                        or (tool_result.get("error") or {}).get("code")
                        == "RESULT_UNKNOWN"
                    )
                ):
                    return await self._fail(
                        tenant_id,
                        execution_id,
                        task_key,
                        "RESULT_UNKNOWN",
                        call_name,
                    )
                tool_calls_used += 1
                has_tool_result = True
                history.append(
                    {
                        "role": "user",
                        "content": "Tool result: "
                        + json.dumps(tool_result, ensure_ascii=False)[
                            : settings.tool_result_max_chars
                        ],
                    }
                )
                continue

            final_text = resp.get("text")
            if final_text:
                history.append({"role": "assistant", "content": final_text})
            finished = True
            break

        if not finished:
            return await self._fail(
                tenant_id,
                execution_id,
                task_key,
                "MAX_STEPS_EXCEEDED",
                f"steps={max_steps}",
            )

        result = {"task": task_key, "result": final_text or tool_result}
        await workflow.execute_activity(
            core.set_task_status,
            {
                "tenant_id": tenant_id,
                "execution_id": execution_id,
                "task_key": task_key,
                "status": "SUCCEEDED",
                "result": result,
            },
            start_to_close_timeout=timedelta(seconds=30),
        )
        await self._event(
            tenant_id, execution_id, "task_end", {"task": task_key}
        )
        return result
