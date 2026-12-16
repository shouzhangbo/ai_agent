from datetime import datetime, timedelta

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

import app.models  # noqa: F401
from app.db import Base
from app.models import (
    AssistantAction,
    AssistantCommitment,
    AssistantNotification,
    utcnow,
)
from app.repositories import assistant
from app.services import assistant_feedback


def make_session():
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    return sessionmaker(bind=engine, expire_on_commit=False)()


def seed_action(db, tenant="t1"):
    row, _ = assistant.ingest_event(
        db, tenant, "feishu", "evt-f1", "message", {"needs_reply": True, "draft": "好"}
    )
    result = assistant.process_inbox(db, tenant, row.id)
    return row.id, result["action_id"]


def test_feedback_links_target_action_and_commitment():
    db = make_session()
    inbox_id, action_id = seed_action(db)
    action = db.get(AssistantAction, action_id)
    assert action.source_event_id == inbox_id

    fb = assistant_feedback.record_feedback(
        db,
        "t1",
        "u1",
        kind="draft",
        target_id=action_id,
        rating=5,
        note="good",
        tags=["tone"],
    )
    info = fb.result_json
    assert info["target_type"] == "action"
    assert info["target_meta"]["action_type"] == "draft"
    assert fb.source_event_id == inbox_id
    assert fb.status == "recorded"

    commitment = AssistantCommitment(
        id="c-fb", tenant_id="t1", what="提交报告", status="open", confidence=80
    )
    db.add(commitment)
    db.commit()
    fb2 = assistant_feedback.record_feedback(
        db, "t1", "u1", kind="extraction", target_id="c-fb", rating=2
    )
    assert fb2.result_json["target_type"] == "commitment"
    assert fb2.result_json["target_meta"]["what"] == "提交报告"
    fb3 = assistant_feedback.record_feedback(
        db, "t1", "u1", kind="notification", target_id="missing", rating=3
    )
    assert fb3.result_json["target_type"] is None

    rows = assistant_feedback.list_feedback(db, "t1", kind="draft")
    assert len(rows) == 1
    assert rows[0]["id"] == fb.id
    assert assistant_feedback.list_feedback(db, "t2") == []


def test_feedback_summary_and_evaluation_recommendations():
    db = make_session()
    now = datetime(2026, 12, 16, 12, 0, 0)
    seed_action(db)
    db.add_all(
        [
            AssistantCommitment(
                id="c1",
                tenant_id="t1",
                what="低置信",
                status="open",
                confidence=40,
                created_at=now,
            ),
            AssistantCommitment(
                id="c2",
                tenant_id="t1",
                what="另一低置信",
                status="open",
                confidence=50,
                created_at=now,
            ),
            AssistantNotification(
                id="n1",
                tenant_id="t1",
                title="t",
                body="b",
                channel="hzb_qoder",
                status="failed",
                attempts=1,
                created_at=now,
            ),
            AssistantNotification(
                id="n2",
                tenant_id="t1",
                title="t",
                body="b",
                channel="hzb_qoder",
                status="sent",
                attempts=1,
                created_at=now,
            ),
        ]
    )
    db.commit()
    assistant_feedback.record_feedback(db, "t1", "u1", kind="reminder", rating=2)
    assistant_feedback.record_feedback(db, "t1", "u1", kind="reminder", rating=1)
    assistant_feedback.record_feedback(db, "t1", "u1", kind="draft", rating=2)
    assistant_feedback.record_feedback(db, "t1", "u1", kind="draft", rating=2)
    assistant_feedback.record_feedback(db, "t1", "u1", kind="extraction", rating=1)
    assistant_feedback.record_feedback(db, "t1", "u1", kind="extraction", rating=2)

    summary = assistant_feedback.feedback_summary(db, "t1", since=now - timedelta(days=1))
    assert summary["total"] == 6
    assert summary["negative"] == 6
    assert summary["average_rating"] == 1.67
    assert summary["by_kind"]["reminder"]["count"] == 2

    report = assistant_feedback.evaluate_assistant(db, "t1", now=now + timedelta(hours=1), days=30)
    types = {item["type"] for item in report["recommendations"]}
    assert types == {"reduce_interruptions", "tighten_automation", "review_extraction", "review_low_confidence", "check_channels"}
    assert report["commitments"]["total"] == 2
    assert report["commitments"]["low_confidence"] == 2
    assert report["notifications"]["hzb_qoder"] == {
        "total": 2,
        "sent": 1,
        "skipped": 0,
        "failed": 1,
        "pending": 0,
    }


def test_apply_recommendations_tunes_preferences():
    db = make_session()
    assistant.upsert_preferences(
        db,
        "t1",
        "u1",
        autonomy_level="L3",
        channels=["web", "auto_send"],
        daily_cap=5,
    )
    for _ in range(2):
        assistant_feedback.record_feedback(db, "t1", "u1", kind="reminder", rating=2)
        assistant_feedback.record_feedback(db, "t1", "u1", kind="draft", rating=1)

    result = assistant_feedback.apply_recommendations(db, "t1", "u1")
    applied = {item["type"] for item in result["applied"]}
    assert "reduce_interruptions" in applied
    assert "downgrade_autonomy" in applied
    prefs = result["preferences"]
    assert prefs["daily_cap"] == 4
    assert prefs["autonomy_level"] == "L1"
    assert prefs["channels"] == ["web"]

    again = assistant_feedback.apply_recommendations(db, "t1", "u1")
    assert again["preferences"]["daily_cap"] == 3
    assert again["preferences"]["autonomy_level"] == "L1"
