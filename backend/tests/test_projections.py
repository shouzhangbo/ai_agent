import asyncio

from sqlalchemy import select

from app.db import Base, SessionLocal, engine
from app.models import Artifact, ToolInvocation
from app.repositories import executions as exec_repo
from app.repositories import mcp as mcp_repo
from app.schemas import ExecutionCreateRequest
from app.services import mcp_client, projections
from runtime.activities import core


def setup_function():
    Base.metadata.create_all(engine)


def teardown_function():
    Base.metadata.drop_all(engine)


def make_execution(key="proj-1"):
    with SessionLocal() as db:
        return exec_repo.create_execution(
            db, "t1", "u1", ExecutionCreateRequest(prompt="projection"), key
        )


def test_step_upsert_and_finish():
    execution = make_execution()
    with SessionLocal() as db:
        first = projections.start_step(
            db, "t1", execution.id, "s1", "llm", {"prompt": "x"}
        )
        assert first.attempt == 1
        second = projections.start_step(
            db, "t1", execution.id, "s1", "llm", {"prompt": "x"}
        )
        assert second.attempt == 2
        projections.finish_step(
            db, "t1", execution.id, "s1", "SUCCEEDED", output_summary={"ok": True}
        )
        steps = exec_repo.list_steps(db, "t1", execution.id)
        assert len(steps) == 1
        assert steps[0].status == "SUCCEEDED"
        assert steps[0].output_summary == {"ok": True}
        assert steps[0].duration_ms is not None


def test_tool_invocation_and_artifact():
    execution = make_execution("proj-2")
    with SessionLocal() as db:
        projections.record_tool_invocation(
            db, "t1", execution.id, "echo", "low", "SUCCEEDED", {"q": "x"}, {"ok": True}
        )
        projections.record_artifact(
            db, "t1", execution.id, "runs/1/report.txt", file_name="report.txt"
        )
        assert len(list(db.scalars(select(ToolInvocation)))) == 1
        artifacts = list(db.scalars(select(Artifact)))
        assert len(artifacts) == 1
        assert artifacts[0].object_key == "runs/1/report.txt"


def test_llm_activity_writes_step():
    execution = make_execution("proj-3")
    asyncio.run(
        core.llm_call(
            {
                "tenant_id": "t1",
                "execution_id": execution.id,
                "logical_step_id": "root.llm.0",
                "prompt": "hello",
            }
        )
    )
    with SessionLocal() as db:
        steps = exec_repo.list_steps(db, "t1", execution.id)
        assert [s.logical_step_id for s in steps] == ["root.llm.0"]
        assert steps[0].step_type == "llm"
        assert steps[0].status == "SUCCEEDED"


def test_mcp_call_routes_to_registered_server(monkeypatch):
    execution = make_execution("proj-route")
    with SessionLocal() as db:
        server = mcp_repo.create_server(
            db, "t1", "srv", "http://registered/mcp"
        )
        mcp_repo.create_tool(
            db, server.id, "echo", "srv.echo", fingerprint="f" * 64
        )

    captured = {}

    async def fake_post(endpoint, payload, timeout=30):
        captured["endpoint"] = endpoint
        captured["tool"] = payload["params"]["name"]
        return {"result": {"content": [{"type": "text", "text": "ok"}]}}

    monkeypatch.setattr(mcp_client, "post_json", fake_post)
    asyncio.run(
        core.mcp_call(
            {
                "tenant_id": "t1",
                "execution_id": execution.id,
                "logical_step_id": "root.tool.route",
                "tool": "echo",
                "args": {"query": "hi"},
            }
        )
    )
    assert captured == {"endpoint": "http://registered/mcp", "tool": "echo"}
    with SessionLocal() as db:
        invocation = db.scalars(select(ToolInvocation)).first()
        assert invocation.server_id == server.id


def test_mcp_activity_writes_step_and_invocation():
    execution = make_execution("proj-4")
    asyncio.run(
        core.mcp_call(
            {
                "tenant_id": "t1",
                "execution_id": execution.id,
                "logical_step_id": "root.tool.0",
                "tool": "echo",
                "args": {"query": "hi"},
            }
        )
    )
    with SessionLocal() as db:
        steps = exec_repo.list_steps(db, "t1", execution.id)
        assert steps[0].step_type == "tool"
        assert steps[0].status == "SUCCEEDED"
        invocations = list(db.scalars(select(ToolInvocation)))
        assert len(invocations) == 1
        assert invocations[0].tool_name == "echo"
        assert invocations[0].status == "SUCCEEDED"
