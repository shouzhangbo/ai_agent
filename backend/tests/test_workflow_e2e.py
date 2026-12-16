import asyncio
import os

import pytest

pytest.importorskip("temporalio")

if os.environ.get("RUN_WORKFLOW_E2E") != "1":
    pytest.skip(
        "set RUN_WORKFLOW_E2E=1 to run local Temporal workflow E2E",
        allow_module_level=True,
    )

from temporalio.testing import WorkflowEnvironment
from temporalio.worker import Worker

from app.db import Base, SessionLocal, engine
from app.repositories import executions as exec_repo
from app.repositories import tasks as tasks_repo
from app.schemas import ExecutionCreateRequest
from runtime.activities import core
from runtime.workflows.root import RootWorkflow
from runtime.workflows.task import TaskWorkflow


@pytest.fixture(autouse=True)
def setup_db():
    Base.metadata.create_all(engine)
    yield
    Base.metadata.drop_all(engine)


def test_root_workflow_dag_end_to_end():
    with SessionLocal() as db:
        execution = exec_repo.create_execution(
            db, "t1", "u1", ExecutionCreateRequest(prompt="e2e"), "e2e-1"
        )

    async def run() -> dict:
        env = await WorkflowEnvironment.start_time_skipping()
        try:
            worker = Worker(
                env.client,
                task_queue="test-queue",
                max_concurrent_activities=1,
                workflows=[RootWorkflow, TaskWorkflow],
                activities=[
                    core.set_status,
                    core.append_event,
                    core.understand,
                    core.plan,
                    core.build_agent_context,
                    core.persist_plan,
                    core.set_task_status,
                    core.llm_call,
                    core.mcp_call,
                    core.skill_script_call,
                    core.extract_memory,
                    core.create_approval,
                    core.consume_approval,
                    core.check_tool_policy,
                    core.evaluate,
                    core.aggregate,
                ],
            )
            async with worker:
                return await env.client.execute_workflow(
                    RootWorkflow.run,
                    {
                        "tenant_id": "t1",
                        "execution_id": execution.id,
                        "created_by": "u1",
                        "device_id": None,
                        "prompt": "e2e",
                        "input": {},
                    },
                    id=f"exec:t1:{execution.id}",
                    task_queue="test-queue",
                )
        finally:
            await env.shutdown()

    result = asyncio.run(run())
    assert result

    with SessionLocal() as db:
        refreshed = exec_repo.get_execution(db, "t1", execution.id)
        assert refreshed.status == "SUCCEEDED"
        tasks = tasks_repo.list_tasks(db, "t1", execution.id)
        assert len(tasks) == 3
        assert all(task.status == "SUCCEEDED" for task in tasks)
