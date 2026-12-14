from app.services.context import build_context, estimate_tokens


def test_estimate_tokens():
    assert estimate_tokens("abcd") == 1
    assert estimate_tokens("a" * 400) == 100


def test_drop_order_skill_then_memory_then_history():
    result = build_context(
        system="s",
        history=["h" * 800],
        memory_blocks=["m" * 800],
        skill_blocks=["k" * 800],
        tool_schema_chars=0,
        window=1000,
        ratio=0.25,
    )
    assert result["dropped"][0] == "skill"
    assert "memory" in result["dropped"]
    assert result["history"] == ["h" * 800]
    assert result["skills"] == []


def test_no_drop_when_within_budget():
    result = build_context(
        system="s",
        history=["h"],
        memory_blocks=["m"],
        skill_blocks=["k"],
        tool_schema_chars=0,
        window=1000,
        ratio=0.25,
    )
    assert result["dropped"] == []
