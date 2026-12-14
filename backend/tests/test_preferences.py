from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

import app.models  # noqa: F401
from app.db import Base
from app.repositories import assistant


def make_session():
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    return sessionmaker(bind=engine, expire_on_commit=False)()


def test_upsert_and_get_preferences():
    db = make_session()
    pref = assistant.upsert_preferences(
        db,
        "t1",
        "u1",
        autonomy_level="L1",
        channels=["im"],
        quiet_hours={"start": "22:00", "end": "08:00", "timezone": "Asia/Shanghai"},
        daily_cap=3,
    )
    assert pref.daily_cap == 3
    fetched = assistant.get_preferences(db, "t1", "u1")
    assert fetched.quiet_hours_json["timezone"] == "Asia/Shanghai"
    assert fetched.daily_cap == 3


def test_get_preferences_defaults_none():
    db = make_session()
    assert assistant.get_preferences(db, "t1", "missing") is None
