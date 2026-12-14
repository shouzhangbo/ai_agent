from app.protocol.events import map_local_event
from app.protocol.version import compatible


def test_compatible_same_and_neighbor_minor():
    assert compatible("1.0", "1.0")
    assert compatible("1.1", "1.0")
    assert compatible("1.0", "1.1")


def test_incompatible_major_or_far_minor():
    assert not compatible("2.0", "1.0")
    assert not compatible("1.0", "1.2")


def test_map_local_event():
    assert map_local_event("tool-call") == "tool_call_start"
    assert map_local_event("done") == "agent_done"
    assert map_local_event("unknown") == "task_update"
