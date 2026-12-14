import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
GOLDEN = json.loads((ROOT / "eval/golden_tasks.json").read_text())


def test_golden_tasks_shape():
    assert GOLDEN["version"] == 1
    ids = {task["id"] for task in GOLDEN["tasks"]}
    assert {"tool-echo", "dag-basic", "assistant-commitment"} <= ids
    for task in GOLDEN["tasks"]:
        assert task["prompt"]
        assert task["expected_events"]


def test_golden_tasks_unique_ids():
    ids = [task["id"] for task in GOLDEN["tasks"]]
    assert len(ids) == len(set(ids))
