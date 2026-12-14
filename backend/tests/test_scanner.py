import asyncio
from datetime import datetime, timedelta

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

import app.models  # noqa: F401
from app.db import Base
from app.models import AssistantCommitment, AssistantReminder
from app.repositories import assistant
from app.services.assistant_scanner import scan_once


def make_session():
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    return sessionmaker(bind=engine, expire_on_commit=False)()


def seed_due(db):
    now = datetime(2026, 12, 14, 12, 0, 0)
    commitment = AssistantCommitment(
        id="c1",
        tenant_id="t1",
        what="交报告",
        status="open",
        confidence=80,
        created_at=now,
    )
    reminder = AssistantReminder(
        id="r1",
        tenant_id="t1",
        commitment_id="c1",
        schedule=(now - timedelta(minutes=1)).isoformat(),
        channel="im",
        status="scheduled",
        attempts=0,
        created_at=now,
    )
    db.add_all([commitment, reminder])
    db.commit()
    return commitment, reminder, now


def test_scan_sends_due_reminder():
    db = make_session()
    _, reminder, now = seed_due(db)
    sent_texts: list[str] = []

    async def fake_send(text: str) -> str:
        sent_texts.append(text)
        return "sent"

    result = asyncio.run(scan_once(db, now=now, send=fake_send))
    assert result["sent"] == 1
    assert "交报告" in sent_texts[0]
    db.refresh(reminder)
    assert reminder.status == "sent"
    assert reminder.sent_at is not None


def test_scan_defers_in_quiet_hours():
    db = make_session()
    _, reminder, now = seed_due(db)
    assistant.upsert_preferences(
        db,
        "t1",
        "u1",
        quiet_hours={"start": "00:00", "end": "23:59", "timezone": "UTC"},
        daily_cap=5,
    )

    async def fake_send(text: str) -> str:
        return "sent"

    result = asyncio.run(scan_once(db, now=now, send=fake_send))
    assert result["deferred"] == 1
    db.refresh(reminder)
    assert reminder.status == "scheduled"
    assert reminder.last_error == "quiet_hours"


def test_scan_defers_when_daily_cap_reached():
    db = make_session()
    _, reminder, now = seed_due(db)
    assistant.upsert_preferences(db, "t1", "u1", quiet_hours=None, daily_cap=0)

    async def fake_send(text: str) -> str:
        return "sent"

    result = asyncio.run(scan_once(db, now=now, send=fake_send))
    assert result["deferred"] == 1
    db.refresh(reminder)
    assert reminder.last_error == "daily_cap"
