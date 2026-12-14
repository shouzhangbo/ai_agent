import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

import app.models  # noqa: F401
from app.db import Base
from app.models import Tenant
from app.repositories import usage
from app.services import budget


def make_session():
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    return sessionmaker(bind=engine, expire_on_commit=False)()


def test_budget_allows_within_limit():
    db = make_session()
    db.add(Tenant(id="t1", name="T", limits_json={"max_tokens": 10}))
    db.commit()
    usage.record(db, "t1", "token", 9)
    budget.check_budget(db, "t1", "token", 1)


def test_budget_rejects_over_limit():
    db = make_session()
    db.add(Tenant(id="t1", name="T", limits_json={"max_tokens": 10}))
    db.commit()
    usage.record(db, "t1", "token", 9)
    with pytest.raises(budget.BudgetExceeded):
        budget.check_budget(db, "t1", "token", 2)


def test_budget_no_limit_is_noop():
    db = make_session()
    db.add(Tenant(id="t1", name="T"))
    db.commit()
    budget.check_budget(db, "t1", "token", 1000000)
