from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

import app.models  # noqa: F401
from app.db import Base
from app.models import AssistantAction, Execution
from app.repositories import assistant


def make_session():
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    return sessionmaker(bind=engine, expire_on_commit=False)()


def test_execution_route_creates_execution_and_is_idempotent():
    db = make_session()
    row, _ = assistant.ingest_event(
        db,
        "t1",
        "feishu",
        "evt-exec",
        "task",
        {"require_execution": True, "prompt": "生成季度报告"},
    )
    assistant.upsert_preferences(db, "t1", "u1", autonomy_level="L2")
    first = assistant.process_inbox(db, "t1", row.id, "u1")
    assert first["route"] == "execution"
    assert first["execution_id"]
    assert db.get(Execution, first["execution_id"]) is not None

    second = assistant.process_inbox(db, "t1", row.id, "u1")
    assert second["created"] is False
    assert second["execution_id"] == first["execution_id"]


def test_l1_proposes_without_execution():
    db = make_session()
    row, _ = assistant.ingest_event(
        db,
        "t1",
        "feishu",
        "evt-exec-l1",
        "task",
        {"require_execution": True, "prompt": "生成报告"},
    )
    result = assistant.process_inbox(db, "t1", row.id, "u1")
    assert result["route"] == "execution"
    assert result["execution_id"] is None
    assert result["action_id"]
    action = db.get(AssistantAction, result["action_id"])
    assert action.status == "proposed"


def test_draft_route_proposes_action():
    db = make_session()
    row, _ = assistant.ingest_event(
        db,
        "t1",
        "feishu",
        "evt-draft",
        "message",
        {"needs_reply": True, "draft": "收到，我来处理。", "text": "帮我处理一下"},
    )
    result = assistant.process_inbox(db, "t1", row.id)
    assert result["route"] == "draft"
    assert result["action_id"]
    action = db.get(AssistantAction, result["action_id"])
    assert action.action_type == "draft"
    assert action.status == "proposed"
    assert action.result_json["draft"] == "收到，我来处理。"
