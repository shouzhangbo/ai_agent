from pathlib import Path

from scripts.check_determinism import scan


def test_workflows_have_no_non_deterministic_calls():
    workflows = Path(__file__).resolve().parents[1] / "runtime" / "workflows"
    assert scan(workflows) == []
