from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

import app.models  # noqa: F401
from app.db import Base
from app.repositories import agent_profiles, executions as exec_repo
from app.repositories import skills as skills_repo
from app.schemas import ExecutionCreateRequest
from app.services import memory
from app.services.agent_context import assemble_agent_context
from app.services.skills import parse_skill_markdown

SKILL = """---
name: ctx-skill
description: context test
---
skill body
"""


def make_session():
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    return sessionmaker(bind=engine, expire_on_commit=False)()


def test_assemble_context_includes_profile_skill_memory():
    db = make_session()
    profile = agent_profiles.create_profile(
        db,
        "t1",
        "writer",
        system_prompt="PROFILE_PROMPT",
        model_config={"model": "m1", "temperature": 0.2},
    )
    skill = skills_repo.upsert(db, "t1", parse_skill_markdown(SKILL))
    memory.remember(db, "t1", "u1", "pref.format", "markdown")

    execution = exec_repo.create_execution(
        db,
        "t1",
        "u1",
        ExecutionCreateRequest(prompt="x", agent_profile_id=profile.id),
        "k-ctx",
    )
    ctx = assemble_agent_context(db, "t1", execution.id)

    assert ctx["system"] == "PROFILE_PROMPT"
    assert ctx["model_settings"]["model"] == "m1"
    joined = "\n".join(ctx["context_blocks"])
    assert "pref.format" in joined
    assert skill.id in ctx["skills_injected"]
