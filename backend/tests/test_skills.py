import pytest

from app.services.skills import (
    SkillParseError,
    parse_skill_markdown,
    select_skill_blocks,
)

VALID = """---
name: daily-report
description: 生成每日报告
permissions:
  - script-exec
scripts:
  - id: fetch path: scripts/fetch.mjs argv: --date
---
先收集数据，再生成报告。
"""


def test_parse_valid_skill():
    manifest = parse_skill_markdown(VALID)
    assert manifest["name"] == "daily-report"
    assert manifest["scripts"][0]["id"] == "fetch"
    assert manifest["permissions"] == ["script-exec"]
    assert len(manifest["content_hash"]) == 64


def test_parse_rejects_unknown_permission():
    bad = VALID.replace("script-exec", "root-access")
    with pytest.raises(SkillParseError):
        parse_skill_markdown(bad)


def test_parse_rejects_scripts_without_permission():
    bad = VALID.replace("  - script-exec\n", "")
    with pytest.raises(SkillParseError):
        parse_skill_markdown(bad)


def test_select_skill_blocks_skips_over_budget():
    manifest = parse_skill_markdown(VALID)
    skill = {**manifest, "id": "s1", "enabled": True}
    blocks, injected, skipped = select_skill_blocks([skill], budget_chars=10)
    assert blocks == []
    assert injected == []
    assert skipped == ["s1"]
