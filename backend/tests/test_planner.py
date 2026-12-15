import asyncio

import pytest

from app.config import settings
from app.services import planner


def test_fallback_plan_shape():
    plan = planner.fallback_plan("do it")
    keys = [task["key"] for task in plan["tasks"]]
    assert keys == ["collect_a", "collect_b", "write"]
    assert plan["maxParallelTasks"] == 2


def test_validate_plan_normalizes_and_defaults():
    plan = planner.validate_plan(
        {
            "tasks": [
                {"key": "a"},
                {"key": "b", "dependsOn": ["a"], "onFailure": "continue"},
            ]
        }
    )
    assert plan["tasks"][0]["title"] == "a"
    assert plan["tasks"][1]["onFailure"] == "continue"
    assert plan["maxParallelTasks"] == 4


def test_unknown_failure_policy_defaults_to_fail_fast():
    plan = planner.validate_plan(
        {"tasks": [{"key": "a", "onFailure": "explode"}]}
    )
    assert plan["tasks"][0]["onFailure"] == "fail_fast"


def test_validate_plan_rejects_cycle_and_unknown_dep():
    with pytest.raises(planner.PlannerError):
        planner.validate_plan(
            {
                "tasks": [
                    {"key": "a", "dependsOn": ["b"]},
                    {"key": "b", "dependsOn": ["a"]},
                ]
            }
        )
    with pytest.raises(planner.PlannerError):
        planner.validate_plan({"tasks": [{"key": "a", "dependsOn": ["missing"]}]})


def test_parse_plan_text_extracts_json():
    plan = planner.parse_plan_text(
        'prefix {"tasks":[{"key":"a","title":"A"}],"maxParallelTasks":1} suffix'
    )
    assert plan["tasks"][0]["key"] == "a"


def test_build_plan_falls_back_without_llm(monkeypatch):
    monkeypatch.setattr(settings, "llm_base_url", "")
    monkeypatch.setattr(settings, "llm_api_key", "")
    plan = asyncio.run(planner.build_plan("goal"))
    assert [task["key"] for task in plan["tasks"]] == ["collect_a", "collect_b", "write"]
