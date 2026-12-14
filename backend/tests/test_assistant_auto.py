from app.repositories.assistant import should_auto_process


def test_auto_process_explicit_signals():
    assert should_auto_process({"commitment": {"what": "x"}})
    assert should_auto_process({"require_execution": True})
    assert should_auto_process({"draft": "hi"})
    assert should_auto_process({"needs_reply": True})


def test_auto_process_event_type():
    assert should_auto_process({}, "task")
    assert should_auto_process({}, "request")
    assert not should_auto_process({}, "im.message.receive_v1")
