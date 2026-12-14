from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

import app.models  # noqa: F401
from app.db import Base
from app.repositories import usage


def make_session():
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    return sessionmaker(bind=engine, expire_on_commit=False)()


def test_record_and_totals():
    db = make_session()
    usage.record(db, "t1", "token", 100, cost_micros=10, execution_id="e1")
    usage.record(db, "t1", "tool", 1, cost_micros=5, execution_id="e1")
    totals = usage.totals(db, "t1", "e1")
    assert totals["token"] == 100
    assert totals["tool"] == 1
    assert totals["cost_micros"] == 15


def test_totals_scoped_by_execution():
    db = make_session()
    usage.record(db, "t1", "token", 100, execution_id="e1")
    usage.record(db, "t1", "token", 50, execution_id="e2")
    assert usage.totals(db, "t1", "e1")["token"] == 100
    assert usage.totals(db, "t1")["token"] == 150
