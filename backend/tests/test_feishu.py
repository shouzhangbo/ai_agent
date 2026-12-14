from app.services.feishu import parse_feishu_event


def test_parse_url_verification():
    parsed = parse_feishu_event(
        {"type": "url_verification", "challenge": "abc", "token": "tk"}
    )
    assert parsed["kind"] == "challenge"
    assert parsed["challenge"] == "abc"


def test_parse_v2_event():
    parsed = parse_feishu_event(
        {
            "schema": "2.0",
            "header": {
                "event_type": "im.message.receive_v1",
                "event_id": "evt-1",
                "token": "tk",
            },
            "event": {"message": {"content": "hi"}},
        }
    )
    assert parsed["kind"] == "event"
    assert parsed["event_type"] == "im.message.receive_v1"
    assert parsed["event_id"] == "evt-1"
    assert parsed["token"] == "tk"
