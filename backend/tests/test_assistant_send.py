import asyncio

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

import app.models  # noqa: F401
from app.db import Base
from app.models import AssistantAction
from app.repositories import assistant
from app.repositories import executions as exec_repo
from app.schemas import ExecutionCreateRequest
from app.services.assistant_actions import ApprovalRequired, send_draft


def make_session():
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    return sessionmaker(bind=engine, expire_on_commit=False)()


def make_draft(db):
    row, _ = assistant.ingest_event(
        db,
        "t1",
        "feishu",
        "evt-send",
        "message",
        {"needs_reply": True, "draft": "收到", "text": "hi"},
    )
    result = assistant.process_inbox(db, "t1", row.id)
    return result["action_id"]


def test_send_requires_approval_by_default():
    db = make_session()
    action_id = make_draft(db)

    async def fake(text: str) -> str:
        return "sent"

    with pytest.raises(ApprovalRequired):
        asyncio.run(send_draft(db, "t1", action_id, approved=False, send=fake))


def test_send_with_approval_executes():
    db = make_session()
    action_id = make_draft(db)

    async def fake(text: str) -> str:
        assert text == "收到"
        return "sent"

    result = asyncio.run(
        send_draft(db, "t1", action_id, approved=True, send=fake)
    )
    assert result["status"] == "executed"
    action = db.get(AssistantAction, action_id)
    assert action.status == "executed"


def test_send_records_message_step_for_linked_execution():
    db = make_session()
    execution = exec_repo.create_execution(
        db, "t1", "u1", ExecutionCreateRequest(prompt="msg"), "msg-exec"
    )
    action_id = make_draft(db)
    action = db.get(AssistantAction, action_id)
    action.execution_id = execution.id
    db.commit()

    async def fake(text: str) -> str:
        return "sent"

    asyncio.run(send_draft(db, "t1", action_id, approved=True, send=fake))
    steps = exec_repo.list_steps(db, "t1", execution.id)
    assert any(step.step_type == "message" and step.status == "SUCCEEDED" for step in steps)


def test_l3_auto_send_without_approval():
    db = make_session()
    action_id = make_draft(db)
    assistant.upsert_preferences(
        db, "t1", "mystery", autonomy_level="L3", channels=["im", "auto_send"]
    )

    async def fake(text: str) -> str:
        return "sent"

    result = asyncio.run(
        send_draft(db, "t1", action_id, approved=False, send=fake)
    )
    assert result["status"] == "executed"
