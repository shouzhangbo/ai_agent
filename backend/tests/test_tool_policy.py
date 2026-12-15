import asyncio
import uuid

from app.db import Base, SessionLocal, engine
from app.models import AgentProfile, McpServer, McpTool
from app.repositories import executions as exec_repo
from app.schemas import ExecutionCreateRequest
from app.services import policy
from runtime.activities import core


def setup_function():
    Base.metadata.create_all(engine)


def teardown_function():
    Base.metadata.drop_all(engine)


def make_execution(key="policy-1", allowlist=None):
    with SessionLocal() as db:
        execution = exec_repo.create_execution(
            db, "t1", "u1", ExecutionCreateRequest(prompt="policy"), key
        )
        if allowlist is not None:
            profile = AgentProfile(
                id=str(uuid.uuid4()),
                tenant_id="t1",
                name=f"profile-{key}",
                tool_allowlist=allowlist,
            )
            db.add(profile)
            execution.agent_profile_id = profile.id
            db.commit()
        return execution


def test_low_risk_allowed():
    execution = make_execution()
    with SessionLocal() as db:
        decision = policy.decide_tool_call(
            db, "t1", execution.id, "echo", "low", read_only=False
        )
    assert decision == {"decision": "allow", "reason": "low_risk"}


def test_high_risk_requires_approval():
    execution = make_execution("policy-2")
    with SessionLocal() as db:
        decision = policy.decide_tool_call(db, "t1", execution.id, "shell", "high")
    assert decision["decision"] == "approval"
    assert decision["reason"] == "high_risk"


def test_medium_write_requires_approval_but_read_allowed():
    execution = make_execution("policy-3")
    with SessionLocal() as db:
        write = policy.decide_tool_call(db, "t1", execution.id, "send", "medium")
        read = policy.decide_tool_call(
            db, "t1", execution.id, "search", "medium", read_only=True
        )
    assert write["decision"] == "approval"
    assert read["decision"] == "allow"


def test_allowlist_denies_unknown_tool():
    execution = make_execution("policy-4", allowlist=["allowed_tool"])
    with SessionLocal() as db:
        blocked = policy.decide_tool_call(db, "t1", execution.id, "other", "low")
        allowed = policy.decide_tool_call(db, "t1", execution.id, "allowed_tool", "low")
    assert blocked == {"decision": "deny", "reason": "tool_not_allowlisted"}
    assert allowed["decision"] == "allow"


def test_activity_reads_risk_from_tool_registry():
    execution = make_execution("policy-5")
    with SessionLocal() as db:
        server = McpServer(
            id=str(uuid.uuid4()),
            tenant_id="t1",
            name="srv",
            endpoint="http://mcp",
        )
        db.add(server)
        db.add(
            McpTool(
                server_id=server.id,
                tool_name="danger",
                namespaced_name="srv.danger",
                risk_level="high",
                fingerprint="f" * 64,
            )
        )
        db.commit()
    decision = asyncio.run(
        core.check_tool_policy(
            {"tenant_id": "t1", "execution_id": execution.id, "tool": "danger"}
        )
    )
    assert decision["decision"] == "approval"
    assert decision["reason"] == "high_risk"
