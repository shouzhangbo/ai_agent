import asyncio
from datetime import timedelta

from temporalio import workflow
from temporalio.common import RetryPolicy

with workflow.unsafe.imports_passed_through():
    from app.config import settings
    from runtime.activities import core, device
    from runtime.workflows.dag import compute_ready_tasks
    from runtime.workflows.task import TaskWorkflow

DEVICE_TOOL_TIMEOUT_SECONDS = 40


@workflow.defn
class RootWorkflow:
    def __init__(self) -> None:
        self._resumed = True
        self._attention_resolved = False
        self._user_input = None
        self._child_ids: dict[str, str] = {}

    @workflow.signal
    def pause(self) -> None:
        self._resumed = False

    @workflow.signal
    def resume(self) -> None:
        self._resumed = True
        self._attention_resolved = True

    @workflow.signal
    async def user_input(self, value) -> None:
        self._user_input = value
        self._attention_resolved = True
        for child_id in list(self._child_ids.values()):
            try:
                await workflow.get_external_workflow_handle(child_id).signal(
                    "user_input", value
                )
            except Exception:  # noqa: BLE001
                continue

    async def _checkpoint(self) -> None:
        await workflow.wait_condition(lambda: self._resumed)

    async def _event(self, tenant_id: str, execution_id: str, type_: str, payload: dict) -> None:
        await workflow.execute_activity(
            core.append_event,
            {"tenant_id": tenant_id, "execution_id": execution_id, "type": type_, "payload": payload},
            start_to_close_timeout=timedelta(seconds=30),
        )

    async def _authorize_tool(
        self, tenant_id: str, execution_id: str, tool_name: str, risk: str | None = None
    ) -> bool:
        decision = await workflow.execute_activity(
            core.check_tool_policy,
            {
                "tenant_id": tenant_id,
                "execution_id": execution_id,
                "tool": tool_name,
                "risk": risk,
            },
            start_to_close_timeout=timedelta(seconds=30),
        )
        if decision.get("decision") == "deny":
            await self._event(
                tenant_id, execution_id, "tool_policy_denied", {"tool": tool_name, "reason": decision.get("reason")}
            )
            return False
        if decision.get("decision") != "approval":
            return True

        approval = await workflow.execute_activity(
            core.create_approval,
            {
                "tenant_id": tenant_id,
                "execution_id": execution_id,
                "question": f"允许执行工具 {tool_name}？",
                "input_schema": {"type": "object"},
            },
            start_to_close_timeout=timedelta(seconds=30),
        )
        self._user_input = None
        await self._event(
            tenant_id,
            execution_id,
            "need_user_input",
            {"approval_id": approval["approval_id"], "question": f"允许执行工具 {tool_name}？"},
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
            await self._event(
                tenant_id, execution_id, "tool_policy_denied", {"tool": tool_name, "reason": "approval_rejected"}
            )
            return False
        return True

    async def _run_dag(
        self,
        tenant_id: str,
        execution_id: str,
        tasks: list[dict],
        inp: dict,
        max_parallel: int = 4,
    ) -> dict:
        completed: dict[str, dict] = {}
        running: dict[str, object] = {}
        retried: set[str] = set()
        attention_retried: set[str] = set()
        definitions = {task["key"]: task for task in tasks if task.get("key")}

        while len(completed) < len(definitions):
            await self._checkpoint()
            ready = compute_ready_tasks(tasks, set(completed), set(running))
            slots = max(0, max_parallel - len(running))
            for key in ready[:slots]:
                child_input = {
                    "tenant_id": tenant_id,
                    "execution_id": execution_id,
                    "task_key": key,
                    "task_def": definitions[key],
                    "prompt": inp.get("prompt", ""),
                }
                child_id = f"task:{tenant_id}:{execution_id}:{key}"
                self._child_ids[key] = child_id
                running[key] = asyncio.create_task(
                    workflow.execute_child_workflow(
                        TaskWorkflow.run,
                        child_input,
                        id=child_id,
                    )
                )
            if not running:
                break
            done, _ = await asyncio.wait(
                list(running.values()), return_when=asyncio.FIRST_COMPLETED
            )
            for key, child in list(running.items()):
                if child not in done:
                    continue
                del running[key]
                self._child_ids.pop(key, None)
                try:
                    completed[key] = child.result()
                except Exception as exc:  # noqa: BLE001
                    policy = definitions[key].get("onFailure") or "fail_fast"
                    await self._event(
                        tenant_id,
                        execution_id,
                        "task_failed",
                        {"task": key, "policy": policy, "error": str(exc)},
                    )
                    if policy == "retry" and key not in retried:
                        retried.add(key)
                        await self._event(
                            tenant_id, execution_id, "task_retry", {"task": key}
                        )
                        continue
                    if policy == "needs_approval" and key not in attention_retried:
                        attention_retried.add(key)
                        self._attention_resolved = False
                        self._user_input = None
                        await self._event(
                            tenant_id,
                            execution_id,
                            "task_needs_approval",
                            {"task": key, "error": str(exc)},
                        )
                        await workflow.execute_activity(
                            core.set_status,
                            {
                                "tenant_id": tenant_id,
                                "execution_id": execution_id,
                                "status": "NEEDS_ATTENTION",
                                "error": {
                                    "code": "TASK_NEEDS_APPROVAL",
                                    "task": key,
                                    "message": str(exc),
                                },
                            },
                            start_to_close_timeout=timedelta(seconds=30),
                        )
                        await workflow.wait_condition(
                            lambda: self._attention_resolved
                            or self._user_input is not None,
                            timeout=timedelta(days=7),
                        )
                        await workflow.execute_activity(
                            core.set_status,
                            {
                                "tenant_id": tenant_id,
                                "execution_id": execution_id,
                                "status": "RUNNING",
                            },
                            start_to_close_timeout=timedelta(seconds=30),
                        )
                        await self._event(
                            tenant_id,
                            execution_id,
                            "task_retry",
                            {"task": key, "after": "approval"},
                        )
                        continue
                    if policy == "continue":
                        completed[key] = {"task": key, "error": str(exc)}
                        continue
                    await workflow.execute_activity(
                        core.set_status,
                        {
                            "tenant_id": tenant_id,
                            "execution_id": execution_id,
                            "status": "FAILED",
                            "error": {"code": "TASK_FAILED", "task": key, "message": str(exc)},
                        },
                        start_to_close_timeout=timedelta(seconds=30),
                    )
                    return {"status": "FAILED", "task": key, "error": str(exc)}

        evaluation = await workflow.execute_activity(
            core.evaluate,
            {
                "tenant_id": tenant_id,
                "execution_id": execution_id,
                "logical_step_id": "root.evaluate",
                "results": completed,
                "acceptance": (inp.get("input") or {}).get("acceptance"),
            },
            start_to_close_timeout=timedelta(seconds=30),
        )
        if not evaluation.get("ok"):
            await self._event(
                tenant_id, execution_id, "evaluation_gaps", evaluation
            )
            await workflow.execute_activity(
                core.set_status,
                {
                    "tenant_id": tenant_id,
                    "execution_id": execution_id,
                    "status": "NEEDS_ATTENTION",
                    "error": {"code": "EVALUATION_GAPS", "gaps": evaluation.get("gaps")},
                },
                start_to_close_timeout=timedelta(seconds=30),
            )
            self._attention_resolved = False
            self._user_input = None
            await self._event(
                tenant_id,
                execution_id,
                "need_user_input",
                {"reason": "evaluation_gaps", "gaps": evaluation.get("gaps")},
            )
            await workflow.wait_condition(
                lambda: self._attention_resolved or self._user_input is not None,
                timeout=timedelta(days=7),
            )
            await self._event(
                tenant_id, execution_id, "attention_resolved", {"resumed": True}
            )

        result = await workflow.execute_activity(
            core.aggregate,
            {
                "tenant_id": tenant_id,
                "execution_id": execution_id,
                "logical_step_id": "root.aggregate",
                "prompt": inp.get("prompt"),
                "results": completed,
            },
            start_to_close_timeout=timedelta(minutes=2),
        )
        result["evaluation"] = evaluation
        await self._event(tenant_id, execution_id, "agent_done", {"result": result})
        await workflow.execute_activity(
            core.set_status,
            {
                "tenant_id": tenant_id,
                "execution_id": execution_id,
                "status": "SUCCEEDED",
                "result": result,
            },
            start_to_close_timeout=timedelta(seconds=30),
        )
        return result

    @workflow.run
    async def run(self, inp: dict) -> dict:
        tenant_id = inp["tenant_id"]
        execution_id = inp["execution_id"]
        prompt = inp.get("prompt", "")

        await workflow.execute_activity(
            core.set_status,
            {"tenant_id": tenant_id, "execution_id": execution_id, "status": "RUNNING"},
            start_to_close_timeout=timedelta(seconds=30),
        )

        await self._checkpoint()
        await self._event(tenant_id, execution_id, "phase_update", {"phase": "understanding"})
        await workflow.execute_activity(
            core.understand,
            {**inp, "logical_step_id": "root.understand"},
            start_to_close_timeout=timedelta(minutes=2),
        )

        await self._checkpoint()
        await self._event(tenant_id, execution_id, "plan_start", {})
        plan = await workflow.execute_activity(
            core.plan,
            {**inp, "logical_step_id": "root.plan"},
            start_to_close_timeout=timedelta(minutes=2),
        )
        await self._event(tenant_id, execution_id, "plan_end", {"plan": plan})
        await workflow.execute_activity(
            core.persist_plan,
            {"tenant_id": tenant_id, "execution_id": execution_id, "plan": plan},
            start_to_close_timeout=timedelta(seconds=30),
        )

        require_approval = bool((inp.get("input") or {}).get("require_approval"))
        if require_approval:
            approval = await workflow.execute_activity(
                core.create_approval,
                {
                    "tenant_id": tenant_id,
                    "execution_id": execution_id,
                    "question": "允许执行该任务？",
                    "input_schema": {"type": "object"},
                },
                start_to_close_timeout=timedelta(seconds=30),
            )
            self._user_input = None
            await self._event(
                tenant_id,
                execution_id,
                "need_user_input",
                {
                    "approval_id": approval["approval_id"],
                    "question": "允许执行该任务？",
                },
            )
            await workflow.wait_condition(
                lambda: self._user_input is not None, timeout=timedelta(days=7)
            )
            decision = await workflow.execute_activity(
                core.consume_approval,
                {
                    "tenant_id": tenant_id,
                    "execution_id": execution_id,
                    "approval_id": approval["approval_id"],
                },
                start_to_close_timeout=timedelta(seconds=30),
            )
            if decision.get("status") != "APPROVED":
                await self._event(
                    tenant_id, execution_id, "agent_done", {"status": "REJECTED"}
                )
                await workflow.execute_activity(
                    core.set_status,
                    {
                        "tenant_id": tenant_id,
                        "execution_id": execution_id,
                        "status": "CANCELLED",
                        "error": {"code": "APPROVAL_REJECTED"},
                    },
                    start_to_close_timeout=timedelta(seconds=30),
                )
                return {"status": "REJECTED"}

        agent_context = await workflow.execute_activity(
            core.build_agent_context,
            {"tenant_id": tenant_id, "execution_id": execution_id},
            start_to_close_timeout=timedelta(seconds=30),
        )

        tasks = (plan or {}).get("tasks") or []
        if len(tasks) > 1:
            return await self._run_dag(
                tenant_id,
                execution_id,
                tasks,
                inp,
                min(
                    int((plan or {}).get("maxParallelTasks") or 4),
                    settings.max_parallel_tasks_per_execution,
                ),
            )

        tool_result = None
        has_tool_result = False
        for step in range(3):
            await self._checkpoint()
            resp = await workflow.execute_activity(
                core.llm_call,
                {
                    "tenant_id": tenant_id,
                    "execution_id": execution_id,
                    "logical_step_id": f"root.llm.{step}",
                    "prompt": prompt,
                    "step": step,
                    "has_tool_result": has_tool_result,
                    "tool_result": tool_result,
                    "system": agent_context.get("system"),
                    "context_blocks": agent_context.get("context_blocks"),
                    "model_settings": agent_context.get("model_settings"),
                },
                retry_policy=RetryPolicy(maximum_attempts=2),
                start_to_close_timeout=timedelta(minutes=5),
            )

            if resp.get("need_user_input"):
                self._user_input = None
                await self._event(
                    tenant_id, execution_id, "need_user_input", {"question": resp.get("question")}
                )
                await workflow.wait_condition(
                    lambda: self._user_input is not None, timeout=timedelta(days=7)
                )

            tool = resp.get("tool_call")
            if tool:
                tool_name = tool.get("tool")
                await self._event(
                    tenant_id, execution_id, "tool_call_start", {"tool": tool_name}
                )
                allowed = await self._authorize_tool(
                    tenant_id, execution_id, tool_name or "unknown"
                )
                if not allowed:
                    tool_result = {"error": "POLICY_DENIED", "tool": tool_name}
                    has_tool_result = True
                    continue
                device_id = inp.get("device_id")
                if device_id:
                    tool_result = await workflow.execute_activity(
                        device.local_tool_call,
                        {
                            "tenant_id": tenant_id,
                            "execution_id": execution_id,
                            "logical_step_id": f"root.tool.{step}",
                            "device_id": device_id,
                            "epoch": inp.get("host_epoch"),
                            "tool": tool_name,
                            "args": tool.get("args"),
                        },
                        start_to_close_timeout=timedelta(
                            seconds=DEVICE_TOOL_TIMEOUT_SECONDS
                        ),
                    )
                else:
                    tool_result = await workflow.execute_activity(
                        core.mcp_call,
                        {
                            "tenant_id": tenant_id,
                            "execution_id": execution_id,
                            "logical_step_id": f"root.tool.{step}",
                            "tool": tool_name,
                            "args": tool.get("args"),
                        },
                        start_to_close_timeout=timedelta(seconds=60),
                    )
                has_tool_result = True
                await self._event(
                    tenant_id, execution_id, "tool_call_end", {"tool": tool_name}
                )

            if resp.get("done"):
                break

        result = await workflow.execute_activity(
            core.aggregate,
            {
                "tenant_id": tenant_id,
                "execution_id": execution_id,
                "logical_step_id": "root.aggregate",
                "prompt": prompt,
                "tool_result": tool_result,
            },
            start_to_close_timeout=timedelta(minutes=2),
        )
        await self._event(tenant_id, execution_id, "agent_done", {"result": result})
        await workflow.execute_activity(
            core.set_status,
            {
                "tenant_id": tenant_id,
                "execution_id": execution_id,
                "status": "SUCCEEDED",
                "result": result,
            },
            start_to_close_timeout=timedelta(seconds=30),
        )
        return result
