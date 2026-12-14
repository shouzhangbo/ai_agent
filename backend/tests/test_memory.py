from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

import app.models  # noqa: F401
from app.db import Base
from app.services import memory


def make_session():
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    return sessionmaker(bind=engine, expire_on_commit=False)()


def test_remember_get_and_forget():
    db = make_session()
    memory.remember(db, "t1", "u1", "pref.format", {"value": "markdown"})
    assert memory.get(db, "t1", "u1", "pref.format") == {"value": "markdown"}

    assert memory.forget(db, "t1", "u1", "pref.format") is True
    assert memory.get(db, "t1", "u1", "pref.format") is None
    assert memory.list_active(db, "t1", "u1") == []


def test_remember_after_forget_reactivates():
    db = make_session()
    memory.remember(db, "t1", "u1", "k", 1)
    memory.forget(db, "t1", "u1", "k")
    memory.remember(db, "t1", "u1", "k", 2)
    assert memory.get(db, "t1", "u1", "k") == 2
