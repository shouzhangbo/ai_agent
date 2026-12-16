import asyncio
import json
from datetime import timedelta

from temporalio import workflow
from temporalio.common import RetryPolicy

with workflow.unsafe.imports_passed_through():
    from app.config import settings
    from runtime.activities import core, device
    from runtime.workflows.dag import compute_ready_tasks
    from runtime.workflows.task import TaskWorkflow

DEVICE_TOOL_TIMEOUT_SECONDS = 40
WAIT_TIMEOUT_DAYS = 7


def _resolve_tool_entry(tools: list[dict], name: str | None) -> dict | None:
    if not name:
        return None
    for entry in tools:
        if entry.get("name") == name or entry.get("call_name") == name:
            return entry
    return None


class _WorkflowCancelled(Exception):
    pass


class _WorkflowAbort(Exception):
    def __init__(self, status: str, error: dict) -> None:
        super().__init__(error.get("code", status))
        self.status = status
        self.error = error


@workflow.defn
class RootWorkflow:
    def __init__(self) -> None:
        self._resumed = True
        self._attention_resolved = False
        self._user_input = None
        self._cancelled = False
        self._child_ids: dict[str, str] = {}
        self._task_keys: list[str] = []
        self._started_at = None
        self._max_duration = 0
        self._execution_id: str | None = None
        self._result: dict | None = None
        self._error: dict | None = None
        self._waiting_input = False

    @workflow.query
    def state(self) -> dict:
        return {
            "execution_id": self._execution_id,
            "paused": not self._resumed,
            "cancelled": self._cancelled,
            "attention_resolved": self._attention_resolved,
            "waiting_for_input": self._waiting_input,
            "children": dict(self._child_ids),
            "tasks": list(self._task_keys),
            "result": self._result,
            "error": self._error,
        }

    @workflow.signal
    async def pause(self) -> None:
        self._resumed = False
        for key in sorted(self._child_ids):
            try:
                await workflow.get_external_workflow_handle(
                    self._child_ids[key]
                ).signal("pause")
            except Exception:  # noqa: BLE001
                continue

    @workflow.signal
    async def resume(self) -> None:
        self._resumed = True
        self._attention_resolved = True
        for key in sorted(self._child_ids):
            try:
                await workflow.get_external_workflow_handle(
                    self._child_ids[key]
                ).signal("resume")
            except Exception:  # noqa: BLE001
                continue

    @workflow.signal
    async def cancel(self) -> None:
        self._cancelled = True
        for key in sorted(self._child_ids):
            try:
                await workflow.get_external_workflow_handle(
                    self._child_ids[key]
                ).signal("cancel")
            except Exception:  # noqa: BLE001
                continue

    @workflow.signal
    async def user_input(self, value) -> None:
        self._user_input = value
        self._attention_resolved = True
        for key in sorted(self._child_ids):
            try:
                await workflow.get_external_workflow_handle(
                    self._child_ids[key]
                ).signal("user_input", value)
            except Exception:  # noqa: BLE001
                continue

    async def _checkpoint(self, tenant_id: str, execution_id: str) -> None:
        if self._cancelled:
            raise _WorkflowCancelled()
        if (
            self._max_duration > 0
            and self._started_at is not None
            and (workflow.now() - self._started_at).total_seconds() >= self._max_duration
        ):
            raise _WorkflowAbort("FAILED", {"code": "MAX_DURATION_EXCEEDED"})
        if not self._resumed:
            await workflow.execute_activity(
                core.set_status,
                {
                    "tenant_id": tenant_id,
                    "execution_id": execution_id,
                    "status": "PAUSED",
                },
                start_to_close_timeout=timedelta(seconds=30),
            )
            try:
                await workflow.wait_condition(
                    lambda: self._resumed or self._cancelled,
                    timeout=timedelta(days=WAIT_TIMEOUT_DAYS),
                )
            except asyncio.TimeoutError:
                raise _WorkflowAbort("FAILED", {"code": "PAUSE_TIMEOUT"})
            if self._cancelled:
                raise _WorkflowCancelled()
            await workflow.execute_activity(
                core.set_status,
                {
                    "tenant_id": tenant_id,
                    "execution_id": execution_id,
                    "status": "RUNNING",
                },
                start_to_close_timeout=timedelta(seconds=30),
            )

    async def _wait_user_input(self) -> bool:
        self._waiting_input = True
        try:
            await workflow.wait_condition(
                lambda: self._user_input is not None or self._cancelled,
                timeout=timedelta(days=WAIT_TIMEOUT_DAYS),
            )
        except asyncio.TimeoutError:
            self._waiting_input = False
            return False
        self._waiting_input = False
        if self._cancelled:
            raise _WorkflowCancelled()
        return self._user_input is not None

    async def _event(self, tenant_id: str, execution_id: str, type_: str, payload: dict) -> None:
        await workflow.execute_activity(
            core.append_event,
            {"tenant_id": tenant_id, "execution_id": execution_id, "type": type_, "payload": payload},
            start_to_close_timeout=timedelta(seconds=30),
        )

    async def _authorize_tool(
        self,
        tenant_id: str,
        execution_id: str,
        tool_name: str,
        risk: str | None = None,
        read_only: bool = False,
    ) -> bool:
        decision = await workflow.execute_activity(
            core.check_tool_policy,
            {
                "tenant_id": tenant_id,
                "execution_id": execution_id,
                "tool": tool_name,
                "risk": risk,
                "read_only": read_only,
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
        got_input = await self._wait_user_input()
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
            await self._event(
                tenant_id,
                execution_id,
                "tool_policy_denied",
                {
                    "tool": tool_name,
                    "reason": "approval_rejected"
                    if got_input
                    else "approval_timeout",
                },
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
        self._task_keys = list(definitions)

        try:
            return await self._run_dag_loop(
                tenant_id,
                execution_id,
                tasks,
                inp,
                max_parallel,
                completed,
                running,
                retried,
                attention_retried,
                definitions,
            )
        except _WorkflowCancelled:
            for child in list(running.values()):
                try:
                    child.cancel()
                except Exception:  # noqa: BLE001
                    pass
            raise

    async def _run_dag_loop(
        self,
        tenant_id: str,
        execution_id: str,
        tasks: list[dict],
        inp: dict,
        max_parallel: int,
        completed: dict[str, dict],
        running: dict[str, object],
        retried: set[str],
        attention_retried: set[str],
        definitions: dict[str, dict],
    ) -> dict:
        while len(completed) < len(definitions):
            await self._checkpoint(tenant_id, execution_id)
            ready = compute_ready_tasks(tasks, set(completed), set(running))
            slots = max(0, max_parallel - len(running))
            for key in ready[:slots]:
                child_input = {
                    "tenant_id": tenant_id,
                    "execution_id": execution_id,
                    "task_key": key,
                    "task_def": definitions[key],
                    "prompt": inp.get("prompt", ""),
                    "device_id": inp.get("device_id"),
                    "host_epoch": inp.get("host_epoch"),
                    "workspace_id": inp.get("workspace_id"),
                    "max_duration_seconds": inp.get("max_duration_seconds"),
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
                        self._waiting_input = True
                        try:
                            await workflow.wait_condition(
                                lambda: self._attention_resolved
                                or self._user_input is not None
                                or self._cancelled,
                                timeout=timedelta(days=WAIT_TIMEOUT_DAYS),
                            )
                        except asyncio.TimeoutError:
                            raise _WorkflowAbort(
                                "FAILED", {"code": "APPROVAL_TIMEOUT", "task": key}
                            )
                        finally:
                            self._waiting_input = False
                        if self._cancelled:
                            raise _WorkflowCancelled()
                        self._user_input = None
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
            self._waiting_input = True
            try:
                await workflow.wait_condition(
                    lambda: self._attention_resolved
                    or self._user_input is not None
                    or self._cancelled,
                    timeout=timedelta(days=WAIT_TIMEOUT_DAYS),
                )
            except asyncio.TimeoutError:
                raise _WorkflowAbort("FAILED", {"code": "EVALUATION_TIMEOUT"})
            finally:
                self._waiting_input = False
            if self._cancelled:
                raise _WorkflowCancelled()
            self._user_input = None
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
        result["tasks"] = completed
        await workflow.execute_activity(
            core.extract_memory,
            {
                "tenant_id": tenant_id,
                "execution_id": execution_id,
                "prompt": inp.get("prompt"),
                "result": {"answer": result.get("answer"), "tasks": completed},
            },
            start_to_close_timeout=timedelta(seconds=30),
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

    async def _cleanup_cancel(self, tenant_id: str, execution_id: str) -> None:
        for child_id in list(self._child_ids.values()):
            try:
                await workflow.get_external_workflow_handle(child_id).signal(
                    "cancel"
                )
            except Exception:  # noqa: BLE001
                continue
        for key in self._task_keys:
            try:
                await workflow.execute_activity(
                    core.set_task_status,
                    {
                        "tenant_id": tenant_id,
                        "execution_id": execution_id,
                        "task_key": key,
                        "status": "CANCELLED",
                        "result": {"task": key, "status": "CANCELLED"},
                    },
                    start_to_close_timeout=timedelta(seconds=30),
                )
            except Exception:  # noqa: BLE001
                continue
        await self._event(
            tenant_id, execution_id, "agent_done", {"status": "CANCELLED"}
        )
        await workflow.execute_activity(
            core.set_status,
            {
                "tenant_id": tenant_id,
                "execution_id": execution_id,
                "status": "CANCELLED",
                "error": {"code": "CANCELLED"},
            },
            start_to_close_timeout=timedelta(seconds=30),
        )

    async def _abort_execution(
        self, tenant_id: str, execution_id: str, abort: _WorkflowAbort
    ) -> None:
        await self._event(
            tenant_id,
            execution_id,
            "agent_done",
            {"status": abort.status, "error": abort.error},
        )
        await workflow.execute_activity(
            core.set_status,
            {
                "tenant_id": tenant_id,
                "execution_id": execution_id,
                "status": abort.status,
                "error": abort.error,
            },
            start_to_close_timeout=timedelta(seconds=30),
        )

    @workflow.run
    async def run(self, inp: dict) -> dict:
        tenant_id = inp["tenant_id"]
        execution_id = inp["execution_id"]
        self._execution_id = execution_id
        try:
            result = await self._run(inp)
            self._result = result
            return result
        except _WorkflowCancelled:
            await self._cleanup_cancel(tenant_id, execution_id)
            self._result = {"status": "CANCELLED"}
            return self._result
        except _WorkflowAbort as abort:
            await self._abort_execution(tenant_id, execution_id, abort)
            self._error = abort.error
            self._result = {"status": abort.status, "error": abort.error}
            return self._result

    async def _execute_catalog_tool(
        self,
        tenant_id: str,
        execution_id: str,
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
        logical_step_id = f"root.tool.{step}"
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

    async def _run(self, inp: dict) -> dict:
        tenant_id = inp["tenant_id"]
        execution_id = inp["execution_id"]
        prompt = inp.get("prompt", "")
        self._started_at = workflow.now()
        self._max_duration = int(inp.get("max_duration_seconds") or 0)

        await workflow.execute_activity(
            core.set_status,
            {"tenant_id": tenant_id, "execution_id": execution_id, "status": "RUNNING"},
            start_to_close_timeout=timedelta(seconds=30),
        )

        await self._checkpoint(tenant_id, execution_id)
        await self._event(tenant_id, execution_id, "phase_update", {"phase": "understanding"})
        await workflow.execute_activity(
            core.understand,
            {**inp, "logical_step_id": "root.understand"},
            start_to_close_timeout=timedelta(minutes=2),
        )

        await self._checkpoint(tenant_id, execution_id)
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
            got_input = await self._wait_user_input()
            self._user_input = None
            decision = await workflow.execute_activity(
                core.consume_approval,
                {
                    "tenant_id": tenant_id,
                    "execution_id": execution_id,
                    "approval_id": approval["approval_id"],
                },
                start_to_close_timeout=timedelta(seconds=30),
            )
            if not got_input:
                raise _WorkflowAbort("FAILED", {"code": "APPROVAL_TIMEOUT"})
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

        tools = agent_context.get("tools") or []
        tool_specs = agent_context.get("tool_specs") or []
        budget = agent_context.get("budget") or {}
        max_tokens = int(budget.get("max_tokens") or 0)
        max_tool_calls = int(budget.get("max_tool_calls") or 0)
        max_steps = max(1, int(settings.agent_max_steps))
        history: list[dict] = [{"role": "user", "content": prompt}]
        tool_result = None
        has_tool_result = False
        tokens_used = 0
        tool_calls_used = 0
        final_text: str | None = None
        finished = False

        for step in range(max_steps):
            await self._checkpoint(tenant_id, execution_id)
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
                raise _WorkflowAbort(
                    "FAILED",
                    {
                        "code": "BUDGET_EXCEEDED",
                        "message": f"tokens {tokens_used}>{max_tokens}",
                    },
                )

            if resp.get("need_user_input"):
                self._user_input = None
                await self._event(
                    tenant_id,
                    execution_id,
                    "need_user_input",
                    {"question": resp.get("question")},
                )
                got_input = await self._wait_user_input()
                self._user_input = None
                if not got_input:
                    raise _WorkflowAbort("FAILED", {"code": "USER_INPUT_TIMEOUT"})

            tool = resp.get("tool_call")
            if tool:
                raw_name = tool.get("tool")
                entry = _resolve_tool_entry(tools, raw_name)
                call_name = (entry or {}).get("call_name") or raw_name or "unknown"
                policy_name = (entry or {}).get("key") or call_name
                if max_tool_calls and tool_calls_used >= max_tool_calls:
                    raise _WorkflowAbort(
                        "FAILED",
                        {
                            "code": "BUDGET_EXCEEDED",
                            "message": f"tool calls >= {max_tool_calls}",
                        },
                    )
                await self._event(
                    tenant_id,
                    execution_id,
                    "tool_call_start",
                    {"tool": call_name, "step": step},
                )
                history.append(
                    {
                        "role": "assistant",
                        "content": resp.get("text")
                        or f"Calling tool {call_name}",
                    }
                )
                allowed = await self._authorize_tool(
                    tenant_id,
                    execution_id,
                    policy_name,
                    (entry or {}).get("risk_level"),
                    bool((entry or {}).get("read_only")),
                )
                if not allowed:
                    tool_result = {"error": "POLICY_DENIED", "tool": call_name}
                else:
                    tool_result = await self._execute_catalog_tool(
                        tenant_id,
                        execution_id,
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
                        raise _WorkflowAbort(
                            "FAILED",
                            {"code": "RESULT_UNKNOWN", "tool": call_name},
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
                await self._event(
                    tenant_id,
                    execution_id,
                    "tool_call_end",
                    {"tool": call_name, "step": step},
                )
                continue

            final_text = resp.get("text")
            if final_text:
                history.append({"role": "assistant", "content": final_text})
            finished = True
            break

        if not finished:
            raise _WorkflowAbort(
                "FAILED", {"code": "MAX_STEPS_EXCEEDED", "steps": max_steps}
            )

        result = await workflow.execute_activity(
            core.aggregate,
            {
                "tenant_id": tenant_id,
                "execution_id": execution_id,
                "logical_step_id": "root.aggregate",
                "prompt": prompt,
                "tool_result": tool_result,
                "final_text": final_text,
            },
            start_to_close_timeout=timedelta(minutes=2),
        )
        await workflow.execute_activity(
            core.extract_memory,
            {
                "tenant_id": tenant_id,
                "execution_id": execution_id,
                "prompt": prompt,
                "result": result,
            },
            start_to_close_timeout=timedelta(seconds=30),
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
