from typing import Any


def compute_ready_tasks(
    tasks: list[dict[str, Any]], completed: set[str], running: set[str]
) -> list[str]:
    ready: list[str] = []
    for task in tasks:
        key = task.get("key")
        if not key or key in completed or key in running:
            continue
        deps = task.get("dependsOn") or []
        if all(dep in completed for dep in deps):
            ready.append(key)
    return ready
