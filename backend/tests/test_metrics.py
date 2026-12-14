from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

import app.models  # noqa: F401
from app.api.health import metrics
from app.db import Base


def make_session():
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    return sessionmaker(bind=engine, expire_on_commit=False)()


def test_metrics_text_exposition():
    db = make_session()
    response = metrics(db)
    body = response.body.decode("utf-8")
    assert "agent_executions_total" in body
    assert "agent_outbox_unpublished" in body
    assert "agent_devices_online" in body
