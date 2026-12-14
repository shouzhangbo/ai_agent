from runtime.workflows.dag import compute_ready_tasks

TASKS = [
    {"key": "a", "dependsOn": []},
    {"key": "b", "dependsOn": []},
    {"key": "c", "dependsOn": ["a", "b"]},
]


def test_ready_tasks_initially_roots():
    assert compute_ready_tasks(TASKS, set(), set()) == ["a", "b"]


def test_ready_tasks_respects_dependencies():
    assert compute_ready_tasks(TASKS, {"a"}, set()) == ["b"]
    assert compute_ready_tasks(TASKS, {"a", "b"}, set()) == ["c"]


def test_ready_tasks_excludes_running():
    assert compute_ready_tasks(TASKS, set(), {"a"}) == ["b"]
