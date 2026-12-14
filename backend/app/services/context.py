from typing import Any


def estimate_tokens(text: str) -> int:
    return max(1, len(text) // 4)


def build_context(
    system: str,
    history: list[str],
    memory_blocks: list[str],
    skill_blocks: list[str],
    tool_schema_chars: int,
    window: int,
    ratio: float = 0.25,
) -> dict[str, Any]:
    """Drop order on overflow: skill → memory → history. system/tool kept."""
    budget = int(window * ratio) - estimate_tokens(system) - tool_schema_chars // 4
    budget = max(budget, 0)

    kept_history = list(history)
    kept_memory = list(memory_blocks)
    kept_skills = list(skill_blocks)
    dropped: list[str] = []

    def total() -> int:
        return (
            sum(estimate_tokens(item) for item in kept_history)
            + sum(estimate_tokens(item) for item in kept_memory)
            + sum(estimate_tokens(item) for item in kept_skills)
        )

    while total() > budget and kept_skills:
        kept_skills.pop()
        dropped.append("skill")
    while total() > budget and kept_memory:
        kept_memory.pop()
        dropped.append("memory")
    while total() > budget and kept_history:
        kept_history.pop(0)
        dropped.append("history")

    return {
        "system": system,
        "history": kept_history,
        "memory": kept_memory,
        "skills": kept_skills,
        "dropped": dropped,
        "budget": budget,
    }
