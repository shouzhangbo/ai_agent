from datetime import timedelta

from temporalio import workflow
from temporalio.common import RetryPolicy

with workflow.unsafe.imports_passed_through():
    from runtime.activities import core


@workflow.defn
class TaskWorkflow:
    def __init__(self) -> None:
        self._user_input = None

    @workflow.signal
    def user_input(self, value) -> None:
        self._user_input = value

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

    @workflow.run
    async def run(self, inp: dict) -> dict:
        tenant_id = inp["tenant_id"]
        execution_id = inp["execution_id"]
        task_key = inp["task_key"]
        prompt = inp.get("prompt", "")
        task_def = inp.get("task_def") or {}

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
        resp = await workflow.execute_activity(
            core.llm_call,
            {
                "tenant_id": tenant_id,
                "execution_id": execution_id,
                "logical_step_id": f"task:{task_key}.llm",
                "prompt": f"{prompt}\n子任务：{task_key}",
                "step": 0,
                "has_tool_result": False,
                "tool_result": None,
                "system": agent_context.get("system"),
                "context_blocks": agent_context.get("context_blocks"),
                "model_settings": agent_context.get("model_settings"),
            },
            retry_policy=RetryPolicy(maximum_attempts=2),
            start_to_close_timeout=timedelta(minutes=5),
        )

        token_used = int(resp.get("usage_tokens") or 0)
        if max_tokens and token_used > max_tokens:
            return await self._fail(
                tenant_id,
                execution_id,
                task_key,
                "BUDGET_EXCEEDED",
                f"tokens {token_used}>{max_tokens}",
            )

        tool_result = None
        tool = resp.get("tool_call")
        if tool:
            if max_tool_calls and max_tool_calls < 1:
                return await self._fail(
                    tenant_id, execution_id, task_key, "BUDGET_EXCEEDED", "tool calls"
                )
            decision = await workflow.execute_activity(
                core.check_tool_policy,
                {
                    "tenant_id": tenant_id,
                    "execution_id": execution_id,
                    "tool": tool.get("tool") or "unknown",
                },
                start_to_close_timeout=timedelta(seconds=30),
            )
            if decision.get("decision") == "deny":
                result = {
                    "task": task_key,
                    "error": "POLICY_DENIED",
                    "reason": decision.get("reason"),
                }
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
                    tenant_id,
                    execution_id,
                    "task_policy_blocked",
                    {"task": task_key, **result},
                )
                return result
            if decision.get("decision") == "approval":
                question = f"允许任务 {task_key} 执行工具 {tool.get('tool')}？"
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
                await workflow.wait_condition(
                    lambda: self._user_input is not None, timeout=timedelta(days=7)
                )
                status = await workflow.execute_activity(
                    core.consume_approval,
                    {
                        "tenant_id": tenant_id,
                        "execution_id": execution_id,
                        "approval_id": approval["approval_id"],
                    },
                    start_to_close_timeout=timedelta(seconds=30),
                )
                if status.get("status") != "APPROVED":
                    result = {
                        "task": task_key,
                        "error": "APPROVAL_REJECTED",
                        "reason": decision.get("reason"),
                    }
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
                        tenant_id,
                        execution_id,
                        "task_policy_blocked",
                        {"task": task_key, **result},
                    )
                    return result
            tool_result = await workflow.execute_activity(
                core.mcp_call,
                {
                    "tenant_id": tenant_id,
                    "execution_id": execution_id,
                    "logical_step_id": f"task:{task_key}.tool",
                    "tool": tool.get("tool"),
                    "args": tool.get("args"),
                },
                start_to_close_timeout=timedelta(seconds=60),
            )

        result = {"task": task_key, "result": tool_result or resp.get("text")}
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
