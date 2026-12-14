from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

import app.models  # noqa: F401
from app.db import Base
from app.services import audit


def make_session():
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    return sessionmaker(bind=engine, expire_on_commit=False)()


def test_record_and_list_audit():
    db = make_session()
    audit.record(db, "t1", "u1", "execution.create", "execution", "e1", {"x": 1})
    audit.record(db, "t2", "u2", "execution.create", "execution", "e2")
    rows = audit.list_logs(db, "t1")
    assert len(rows) == 1
    assert rows[0].action == "execution.create"
    assert rows[0].detail_json == {"x": 1}
