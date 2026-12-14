import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

import app.models  # noqa: F401
from app.db import Base
from app.repositories import skills as skills_repo
from app.services.skill_scripts import SkillScriptError, run_skill_script
from app.services.skills import parse_skill_markdown

VALID = """---
name: daily-report
description: 生成每日报告
permissions:
  - script-exec
scripts:
  - id: fetch path: scripts/fetch.mjs
---
正文
"""

NO_PERMISSION = """---
name: read-only
description: 无脚本权限
---
正文
"""


def make_session():
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    return sessionmaker(bind=engine, expire_on_commit=False)()


def test_requires_script_exec_permission():
    db = make_session()
    skill = skills_repo.upsert(db, "t1", parse_skill_markdown(NO_PERMISSION))
    with pytest.raises(SkillScriptError):
        run_skill_script(skill, "fetch")


def test_returns_sandbox_unavailable_by_default():
    db = make_session()
    skill = skills_repo.upsert(db, "t1", parse_skill_markdown(VALID))
    result = run_skill_script(skill, "fetch")
    assert result["ok"] is False
    assert result["status"] == "sandbox_unavailable"


def test_unknown_script_rejected():
    db = make_session()
    skill = skills_repo.upsert(db, "t1", parse_skill_markdown(VALID))
    with pytest.raises(SkillScriptError):
        run_skill_script(skill, "missing")
