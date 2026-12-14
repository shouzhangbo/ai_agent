import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

import app.models  # noqa: F401
from app.db import Base
from app.repositories import executions as exec_repo
from app.schemas import ExecutionCreateRequest


def make_session():
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    return sessionmaker(bind=engine, expire_on_commit=False)()


def test_cross_tenant_execution_is_not_found():
    db = make_session()
    execution = exec_repo.create_execution(
        db, "t1", "u1", ExecutionCreateRequest(prompt="x"), "k1"
    )
    with pytest.raises(exec_repo.NotFound):
        exec_repo.get_execution(db, "t2", execution.id)
