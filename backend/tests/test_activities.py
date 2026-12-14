import asyncio

import pytest

from app.db import Base, SessionLocal, engine
from app.repositories import executions as exec_repo
from app.repositories import tasks as tasks_repo
from app.schemas import ExecutionCreateRequest
from runtime.activities import core


@pytest.fixture(autouse=True)
def setup_db():
    Base.metadata.create_all(engine)
    yield
    Base.metadata.drop_all(engine)


def make_execution(db, key="act-1"):
    return exec_repo.create_execution(
        db, "t1", "u1", ExecutionCreateRequest(prompt="activity"), key
    )


def test_set_status_and_append_event():
    with SessionLocal() as db:
        execution = make_execution(db)

    asyncio.run(
        core.set_status(
            {"tenant_id": "t1", "execution_id": execution.id, "status": "RUNNING"}
        )
    )
    first = asyncio.run(
        core.append_event(
            {
                "tenant_id": "t1",
                "execution_id": execution.id,
                "type": "phase_update",
                "payload": {"n": 1},
            }
        )
    )
    second = asyncio.run(
        core.append_event(
            {
                "tenant_id": "t1",
                "execution_id": execution.id,
                "type": "phase_update",
                "payload": {"n": 2},
            }
        )
    )
    assert (first, second) == (1, 2)

    with SessionLocal() as db:
        assert exec_repo.get_execution(db, "t1", execution.id).status == "RUNNING"
        assert len(exec_repo.list_events_after(db, "t1", execution.id, 0)) == 2


def test_persist_plan_and_task_status():
    with SessionLocal() as db:
        execution = make_execution(db, key="act-2")

    plan = {
        "version": 1,
        "tasks": [
            {"key": "a", "title": "A", "dependsOn": []},
            {"key": "b", "title": "B", "dependsOn": ["a"]},
        ],
    }
    asyncio.run(
        core.persist_plan(
            {"tenant_id": "t1", "execution_id": execution.id, "plan": plan}
        )
    )
    asyncio.run(
        core.set_task_status(
            {
                "tenant_id": "t1",
                "execution_id": execution.id,
                "task_key": "a",
                "status": "SUCCEEDED",
                "result": {"ok": True},
            }
        )
    )

    with SessionLocal() as db:
        tasks = tasks_repo.list_tasks(db, "t1", execution.id)
        assert {task.task_key for task in tasks} == {"a", "b"}
        task_a = next(task for task in tasks if task.task_key == "a")
        assert task_a.status == "SUCCEEDED"
        assert task_a.result_json == {"ok": True}


def test_build_agent_context_activity():
    with SessionLocal() as db:
        execution = make_execution(db, key="act-3")
    context = asyncio.run(
        core.build_agent_context(
            {"tenant_id": "t1", "execution_id": execution.id}
        )
    )
    assert context["system"]
    assert "context_blocks" in context
