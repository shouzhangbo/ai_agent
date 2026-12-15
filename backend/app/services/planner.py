import json
from typing import Any


class PlannerError(ValueError):
    pass


ON_FAILURE = {"fail_fast", "continue", "retry", "needs_approval"}


def fallback_plan(prompt: str) -> dict[str, Any]:
    return {
        "version": 1,
        "tasks": [
            {
                "key": "collect_a",
                "title": "收集 A",
                "dependsOn": [],
                "onFailure": "fail_fast",
            },
            {
                "key": "collect_b",
                "title": "收集 B",
                "dependsOn": [],
                "onFailure": "fail_fast",
            },
            {
                "key": "write",
                "title": "汇总",
                "dependsOn": ["collect_a", "collect_b"],
                "onFailure": "fail_fast",
            },
        ],
        "maxParallelTasks": 2,
    }


def _has_cycle(tasks: list[dict]) -> bool:
    graph = {task["key"]: list(task.get("dependsOn") or []) for task in tasks}
    visiting: set[str] = set()
    visited: set[str] = set()

    def visit(node: str) -> bool:
        if node in visiting:
            return True
        if node in visited:
            return False
        visiting.add(node)
        for dep in graph.get(node, []):
            if visit(dep):
                return True
        visiting.discard(node)
        visited.add(node)
        return False

    return any(visit(node) for node in graph)


def validate_plan(data: dict[str, Any]) -> dict[str, Any]:
    if not isinstance(data, dict):
        raise PlannerError("plan must be an object")
    tasks = data.get("tasks")
    if not isinstance(tasks, list) or not tasks:
        raise PlannerError("plan requires a non-empty tasks list")
    if len(tasks) > 50:
        raise PlannerError("too many tasks")

    keys: set[str] = set()
    normalized: list[dict[str, Any]] = []
    for task in tasks:
        if not isinstance(task, dict):
            raise PlannerError("task must be an object")
        key = task.get("key")
        if not isinstance(key, str) or not key:
            raise PlannerError("task key required")
        if key in keys:
            raise PlannerError(f"duplicate task key: {key}")
        keys.add(key)
        deps = task.get("dependsOn") or []
        if not isinstance(deps, list) or not all(isinstance(d, str) for d in deps):
            raise PlannerError(f"invalid dependsOn for {key}")
        normalized.append(
            {
                "key": key,
                "title": str(task.get("title") or key),
                "dependsOn": deps,
                "agentProfile": task.get("agentProfile"),
                "input": task.get("input"),
                "onFailure": task.get("onFailure")
                if task.get("onFailure") in ON_FAILURE
                else "fail_fast",
            }
        )

    for task in normalized:
        for dep in task["dependsOn"]:
            if dep not in keys:
                raise PlannerError(f"unknown dependency: {dep}")
    if _has_cycle(normalized):
        raise PlannerError("plan has a cycle")

    max_parallel = data.get("maxParallelTasks") or 4
    if not isinstance(max_parallel, int) or max_parallel < 1:
        max_parallel = 4
    return {"version": 1, "tasks": normalized, "maxParallelTasks": max_parallel}


def parse_plan_text(text: str) -> dict[str, Any]:
    stripped = (text or "").strip()
    start, end = stripped.find("{"), stripped.rfind("}")
    if start < 0 or end <= start:
        raise PlannerError("no json object in plan")
    try:
        data = json.loads(stripped[start : end + 1])
    except json.JSONDecodeError as exc:
        raise PlannerError(f"invalid plan json: {exc}") from exc
    return validate_plan(data)


async def build_plan(prompt: str, acceptance: list[str] | None = None) -> dict[str, Any]:
    from app.config import settings

    if not (settings.llm_base_url and settings.llm_api_key):
        return fallback_plan(prompt)
    from runtime.activities import llm

    try:
        data = await llm.call_plan(prompt, acceptance)
        return validate_plan(data)
    except Exception:  # noqa: BLE001
        return fallback_plan(prompt)
