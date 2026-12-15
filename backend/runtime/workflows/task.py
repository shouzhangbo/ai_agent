from datetime import timedelta

from temporalio import workflow
from temporalio.common import RetryPolicy

with workflow.unsafe.imports_passed_through():
    from runtime.activities import core


@workflow.defn
class TaskWorkflow:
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

    @workflow.run
    async def run(self, inp: dict) -> dict:
        tenant_id = inp["tenant_id"]
        execution_id = inp["execution_id"]
        task_key = inp["task_key"]
        prompt = inp.get("prompt", "")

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
            {"tenant_id": tenant_id, "execution_id": execution_id},
            start_to_close_timeout=timedelta(seconds=30),
        )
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

        tool_result = None
        tool = resp.get("tool_call")
        if tool:
            decision = await workflow.execute_activity(
                core.check_tool_policy,
                {
                    "tenant_id": tenant_id,
                    "execution_id": execution_id,
                    "tool": tool.get("tool") or "unknown",
                },
                start_to_close_timeout=timedelta(seconds=30),
            )
            if decision.get("decision") != "allow":
                result = {
                    "task": task_key,
                    "error": "POLICY_DENIED" if decision.get("decision") == "deny" else "APPROVAL_REQUIRED",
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
