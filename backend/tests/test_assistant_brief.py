from datetime import datetime, timedelta

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

import app.models  # noqa: F401
from app.db import Base
from app.models import AssistantCommitment
from app.services.assistant_brief import build_brief


def make_session():
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    return sessionmaker(bind=engine, expire_on_commit=False)()


def test_brief_counts_overdue_and_due_soon():
    db = make_session()
    now = datetime(2026, 12, 14, 10, 0, 0)
    db.add_all(
        [
            AssistantCommitment(
                id="c1", tenant_id="t1", what="逾期事项", status="open",
                confidence=80, due_at=now - timedelta(hours=1), created_at=now,
            ),
            AssistantCommitment(
                id="c2", tenant_id="t1", what="今日事项", status="open",
                confidence=80, due_at=now + timedelta(hours=2), created_at=now,
            ),
        ]
    )
    db.commit()
    result = build_brief(db, "t1", now=now)
    assert result["overdue"] == 1
    assert result["due_soon"] == 1
    assert "逾期事项" in result["text"]
    assert "今日事项" in result["text"]
