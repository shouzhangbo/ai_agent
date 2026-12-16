import asyncio
from types import SimpleNamespace

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

import app.models  # noqa: F401
from app.db import Base, SessionLocal, engine
from app.models import Tenant
from app.repositories import devices as device_repo
from app.repositories import executions as exec_repo
from app.repositories import mcp as mcp_repo
from app.repositories import skills as skills_repo
from app.repositories import tasks as tasks_repo
from app.repositories import usage as usage_repo
from app.schemas import ExecutionCreateRequest
from app.services import evaluator, memory, projections, tool_catalog
from app.services.skills import parse_skill_markdown
from runtime.activities import core


@pytest.fixture(autouse=True)
def setup_db():
    Base.metadata.create_all(engine)
    yield
    Base.metadata.drop_all(engine)


def make_execution(db, key="tools-1", device_id=None):
    return exec_repo.create_execution(
        db,
        "t1",
        "u1",
        ExecutionCreateRequest(prompt="tools", device_id=device_id),
        key,
    )


def test_tool_catalog_includes_mcp_device_skill_and_allowlist():
    db = SessionLocal()
    execution = make_execution(db, device_id="dev1")
    server = mcp_repo.create_server(db, "t1", "srv", "https://mcp.example/mcp")
    mcp_repo.create_tool(
        db,
        server.id,
        "search",
        "srv.search",
        {"type": "object", "properties": {"q": {"type": "string"}}},
        risk_level="low",
    )
    device_repo.upsert_tools(
        db,
        "t1",
        "dev1",
        [{"name": "echo", "readOnly": True, "fingerprint": "f"}],
    )
    skill_text = """---
name: daily-report
description: report
permissions:
  - script-exec
scripts:
  - id: fetch path: scripts/fetch.mjs
---
body
"""
    skills_repo.upsert(db, "t1", parse_skill_markdown(skill_text))

    entries = tool_catalog.build_tool_catalog(db, "t1", execution)
    kinds = {entry["kind"] for entry in entries}
    assert kinds == {"mcp", "device", "skill_script"}
    specs = tool_catalog.tool_specs(entries)
    assert specs[0]["type"] == "function"
    by_kind = {entry["kind"]: entry for entry in entries}
    assert tool_catalog.resolve_tool_entry(
        entries, by_kind["mcp"]["name"]
    )["call_name"] == "srv.search"

    profile = SimpleNamespace(tool_allowlist=["device__*"])
    filtered = tool_catalog.build_tool_catalog(db, "t1", execution, profile)
    assert {entry["kind"] for entry in filtered} == {"device"}

    profile = SimpleNamespace(tool_allowlist=["srv.search"])
    filtered = tool_catalog.build_tool_catalog(db, "t1", execution, profile)
    assert {entry["call_name"] for entry in filtered} == {"srv.search"}
    db.close()


def test_build_agent_context_persists_snapshot_and_tools():
    db = SessionLocal()
    execution = make_execution(db, key="ctx-snap")
    db.add(Tenant(id="t1", name="T"))
    db.commit()
    db.close()

    context = asyncio.run(
        core.build_agent_context(
            {"tenant_id": "t1", "execution_id": execution.id}
        )
    )
    assert "tools" in context
    assert "tool_specs" in context
    with SessionLocal() as db:
        step = projections.get_step(
            db, "t1", execution.id, "context.snapshot:default"
        )
        assert step is not None
        assert step.status == "SUCCEEDED"
        assert "system" in step.output_summary


def test_mcp_call_caches_success_and_marks_result_unknown(monkeypatch):
    db = SessionLocal()
    execution = make_execution(db, key="mcp-cache")
    db.close()
    calls = {"n": 0}

    async def fake_call(tool, args, endpoint=None, transport="streamable_http"):
        calls["n"] += 1
        return {"ok": True, "content": [{"type": "text", "text": "ok"}]}

    monkeypatch.setattr("runtime.activities.mcp.call_tool", fake_call)
    req = {
        "tenant_id": "t1",
        "execution_id": execution.id,
        "logical_step_id": "root.tool.0",
        "tool": "echo",
        "args": {"q": 1},
    }
    first = asyncio.run(core.mcp_call(req))
    second = asyncio.run(core.mcp_call(req))
    assert first["ok"] is True
    assert second == first
    assert calls["n"] == 1

    with SessionLocal() as db:
        projections.start_step(
            db,
            "t1",
            execution.id,
            "root.tool.1",
            "tool",
            {"tool": "echo"},
        )
    unknown = asyncio.run(core.mcp_call({**req, "logical_step_id": "root.tool.1"}))
    assert unknown["ok"] is False
    assert unknown["status"] == "RESULT_UNKNOWN"
    assert calls["n"] == 1


def test_activity_budget_precheck_blocks_llm_and_tools():
    from app.services import budget

    db = SessionLocal()
    execution = make_execution(db, key="budget-pre")
    db.add(Tenant(id="t1", name="T", limits_json={"max_tokens": 0, "max_tool_calls": 0}))
    db.commit()
    db.close()

    with pytest.raises(budget.BudgetExceeded):
        asyncio.run(
            core.llm_call(
                {
                    "tenant_id": "t1",
                    "execution_id": execution.id,
                    "logical_step_id": "llm-budget",
                    "prompt": "hi",
                }
            )
        )
    with pytest.raises(budget.BudgetExceeded):
        asyncio.run(
            core.mcp_call(
                {
                    "tenant_id": "t1",
                    "execution_id": execution.id,
                    "logical_step_id": "tool-budget",
                    "tool": "echo",
                }
            )
        )


def test_memory_extract_and_limit_marks_oldest_deleted():
    engine_local = create_engine(
        "sqlite://",
        poolclass=StaticPool,
        connect_args={"check_same_thread": False},
    )
    Base.metadata.create_all(engine_local)
    db = sessionmaker(bind=engine_local, expire_on_commit=False)()
    memory.remember(db, "t2", "u2", "old", 1)
    memory.remember(db, "t2", "u2", "new", 2)
    removed = memory.enforce_limit(db, "t2", "u2", max_items=1)
    assert removed == 1
    active = memory.list_active(db, "t2", "u2")
    assert [item.key for item in active] == ["new"]
    item = memory.extract_and_store(
        db,
        "t2",
        "u2",
        execution_id="exec-1",
        prompt="hello",
        result={"answer": "world"},
    )
    assert item.key == "execution:exec-1"
    assert memory.get(db, "t2", "u2", "execution:exec-1")["prompt"] == "hello"


def test_evaluator_model_merge_and_fallback(monkeypatch):
    deterministic = evaluator.evaluate_results({"a": {"result": "ok"}})
    merged = evaluator.merge_model_evaluation(
        deterministic, {"ok": True, "score": 0.8, "gaps": [], "reasons": ["fine"]}
    )
    assert merged["ok"] is True
    assert merged["score"] == 0.8
    assert merged["model"]["reasons"] == ["fine"]

    blocked = evaluator.merge_model_evaluation(
        deterministic, {"ok": False, "score": 0.2, "gaps": ["a"]}
    )
    assert blocked["ok"] is False
    assert blocked["gaps"] == ["a"]

    monkeypatch.setattr(evaluator.settings, "llm_base_url", "")
    monkeypatch.setattr(evaluator.settings, "llm_api_key", "")
    fallback = asyncio.run(evaluator.evaluate_with_fallback({"a": {"result": "ok"}}))
    assert fallback["ok"] is True


def test_aggregate_uses_model_output_with_fallback():
    async def fake_aggregate(prompt, results):
        return "model summary"

    import runtime.activities.llm as llm_module

    original = llm_module.call_aggregate
    llm_module.call_aggregate = fake_aggregate
    try:
        result = asyncio.run(
            core.aggregate(
                {
                    "prompt": "p",
                    "results": {"a": {"result": "ok"}},
                    "logical_step_id": "agg-model",
                }
            )
        )
    finally:
        llm_module.call_aggregate = original
    assert result["answer"] == "model summary"

    result2 = asyncio.run(
        core.aggregate(
            {
                "prompt": "p",
                "final_text": "direct",
                "logical_step_id": "agg-direct",
            }
        )
    )
    assert result2["answer"] == "direct"
