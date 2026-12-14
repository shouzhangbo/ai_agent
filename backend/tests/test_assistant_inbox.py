import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker

import app.models  # noqa: F401
from app.db import Base
from app.models import AssistantCommitment, AssistantReminder
from app.repositories import assistant


def make_session():
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    return sessionmaker(bind=engine)()


def test_ingest_dedupes_same_external_id():
    db = make_session()
    first, created_a = assistant.ingest_event(
        db, "t1", "feishu", "evt-1", "message", {"text": "hi"}
    )
    second, created_b = assistant.ingest_event(
        db, "t1", "feishu", "evt-1", "message", {"text": "hi"}
    )
    assert created_a is True
    assert created_b is False
    assert first.id == second.id


def test_same_external_id_different_tenant_not_deduped():
    db = make_session()
    assistant.ingest_event(db, "t1", "feishu", "evt-1", "message", {})
    _, created = assistant.ingest_event(db, "t2", "feishu", "evt-1", "message", {})
    assert created is True


def test_process_creates_commitment_and_reminder():
    db = make_session()
    row, _ = assistant.ingest_event(
        db,
        "t1",
        "feishu",
        "evt-2",
        "message",
        {
            "text": "明天交报告",
            "commitment": {
                "what": "交报告",
                "who": "me",
                "due_at": "2026-12-15T09:00:00",
            },
        },
    )
    result = assistant.process_inbox(db, "t1", row.id)
    assert result["created"] is True
    assert result["route"] == "commitment"
    commitment = db.get(AssistantCommitment, result["commitment_id"])
    assert commitment.what == "交报告"
    reminders = list(
        db.scalars(
            select(AssistantReminder).where(
                AssistantReminder.commitment_id == commitment.id
            )
        )
    )
    assert len(reminders) == 1
    db.refresh(row)
    assert row.status == "processed"


def test_process_is_idempotent():
    db = make_session()
    row, _ = assistant.ingest_event(
        db, "t1", "feishu", "evt-3", "message", {"text": "跟进一下"}
    )
    first = assistant.process_inbox(db, "t1", row.id)
    second = assistant.process_inbox(db, "t1", row.id)
    assert first["created"] is True
    assert second["created"] is False
    assert first["commitment_id"] == second["commitment_id"]


def test_process_unknown_inbox_raises():
    db = make_session()
    with pytest.raises(assistant.NotFound):
        assistant.process_inbox(db, "t1", "missing")
