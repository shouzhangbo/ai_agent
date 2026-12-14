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

FILES = {"scripts/fetch.mjs": "console.log('ok')"}


def make_session():
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    return sessionmaker(bind=engine, expire_on_commit=False)()


def test_requires_script_exec_permission():
    db = make_session()
    skill = skills_repo.upsert(db, "t1", parse_skill_markdown(NO_PERMISSION))
    with pytest.raises(SkillScriptError):
        run_skill_script(skill, "fetch")


def test_missing_script_file_rejected():
    db = make_session()
    skill = skills_repo.upsert(db, "t1", parse_skill_markdown(VALID))
    with pytest.raises(SkillScriptError):
        run_skill_script(skill, "fetch")


def test_returns_sandbox_unavailable_without_image():
    db = make_session()
    skill = skills_repo.upsert(db, "t1", parse_skill_markdown(VALID), files=FILES)
    result = run_skill_script(skill, "fetch")
    assert result["ok"] is False
    assert result["status"] == "sandbox_unavailable"


class _DummyProc:
    returncode = 0
    stdout = "ok"
    stderr = ""


def test_runs_in_docker_sandbox(monkeypatch):
    db = make_session()
    skill = skills_repo.upsert(db, "t1", parse_skill_markdown(VALID), files=FILES)
    monkeypatch.setattr(
        "app.services.skill_scripts.settings.skill_sandbox_image", "sandbox:latest"
    )
    captured = {}

    def fake_run(command, **kwargs):
        captured["command"] = command
        captured["kwargs"] = kwargs
        return _DummyProc()

    monkeypatch.setattr("app.services.skill_scripts.subprocess.run", fake_run)
    result = run_skill_script(skill, "fetch", stdin_text="input")
    assert result["ok"] is True
    assert "--network=none" in captured["command"]
    assert "sandbox:latest" in captured["command"]
    assert captured["kwargs"]["input"] == "input"


def test_unknown_script_rejected():
    db = make_session()
    skill = skills_repo.upsert(db, "t1", parse_skill_markdown(VALID), files=FILES)
    with pytest.raises(SkillScriptError):
        run_skill_script(skill, "missing")
