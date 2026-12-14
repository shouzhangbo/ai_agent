from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

import app.models  # noqa: F401
from app.db import Base
from app.models import AssistantCommitment
from app.services.correlation import related_commitments, similarity


def make_session():
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    return sessionmaker(bind=engine, expire_on_commit=False)()


def test_similarity_detects_shared_topic():
    assert similarity("提交季度报告", "整理季度报告数据") > 0
    assert similarity("提交季度报告", "安排周五会议") < 0.2


def test_related_commitments_excludes_self():
    db = make_session()
    db.add_all(
        [
            AssistantCommitment(
                id="c1", tenant_id="t1", what="提交季度报告", status="open", confidence=80
            ),
            AssistantCommitment(
                id="c2", tenant_id="t1", what="整理季度报告数据", status="open", confidence=80
            ),
        ]
    )
    db.commit()
    rows = related_commitments(db, "t1", "季度报告", exclude_id="c1")
    assert rows and rows[0]["id"] == "c2"
