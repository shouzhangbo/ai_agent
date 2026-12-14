from typing import Any


def parse_feishu_event(body: dict[str, Any]) -> dict[str, Any]:
    """Normalize Feishu event-subscription payloads (v1 challenge + v2 events)."""
    if body.get("type") == "url_verification":
        return {
            "kind": "challenge",
            "challenge": body.get("challenge", ""),
            "token": body.get("token", ""),
        }

    header = body.get("header") or {}
    event = body.get("event") or {}
    return {
        "kind": "event",
        "event_type": header.get("event_type") or body.get("type") or "unknown",
        "event_id": header.get("event_id") or body.get("uuid") or body.get("event_id"),
        "token": header.get("token") or body.get("token") or "",
        "event": event,
    }
