import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

import app.models  # noqa: F401
from app.db import Base
from app.repositories import approvals


def make_session():
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    return sessionmaker(bind=engine)()


def test_create_and_approve():
    db = make_session()
    approval = approvals.create_approval(db, "t1", "e1", None, "ok?", {})
    assert approval.status == "WAITING"
    decided = approvals.decide(db, "t1", approval.id, "approve", {"note": "fine"})
    assert decided.status == "APPROVED"
    assert decided.response_json == {"note": "fine"}


def test_decision_is_idempotent():
    db = make_session()
    approval = approvals.create_approval(db, "t1", "e1", None, "ok?", {})
    approvals.decide(db, "t1", approval.id, "approve")
    second = approvals.decide(db, "t1", approval.id, "reject")
    assert second.status == "APPROVED"


def test_unknown_approval_raises():
    db = make_session()
    with pytest.raises(approvals.NotFound):
        approvals.decide(db, "t1", "missing", "approve")
