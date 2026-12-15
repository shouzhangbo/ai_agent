from typing import Any


def evaluate_results(
    results: dict[str, Any], acceptance: list[str] | None = None
) -> dict[str, Any]:
    gaps = [
        key
        for key, value in results.items()
        if not (isinstance(value, dict) and value.get("result"))
    ]
    checked = len(results)
    score = 0.0 if checked == 0 else round((checked - len(gaps)) / checked, 3)
    return {
        "ok": not gaps and checked > 0,
        "score": score,
        "checked": checked,
        "gaps": gaps,
        "acceptance": acceptance or [],
    }
