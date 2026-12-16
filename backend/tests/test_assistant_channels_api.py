import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from app.db import Base, SessionLocal, engine
from app.main import app
from app.models import AssistantNotification, AuditLog
from app.repositories import assistant as assistant_repo
from app.services import connections, notification_channels

AUTH = {"Authorization": "Bearer dev:t1:u1"}
AUTH2 = {"Authorization": "Bearer dev:t2:u2"}


@pytest.fixture(autouse=True)
def setup_db():
    Base.metadata.create_all(engine)
    yield
    Base.metadata.drop_all(engine)


client = TestClient(app)


def test_preferences_channel_config_masked_and_preserved():
    initial = client.get("/v1/assistant/preferences", headers=AUTH)
    assert initial.status_code == 200
    assert initial.json()["channels"] == ["web"]
    assert initial.json()["channel_config"] == {}

    saved = client.put(
        "/v1/assistant/preferences",
        headers=AUTH,
        json={
            "autonomy_level": "L1",
            "channels": ["web", "hzb_qoder", "plugin:feishu"],
            "channel_config": {
                "plugin:feishu": {
                    "webhook": "https://open.feishu.cn/hook/1",
                    "secret": "old-secret",
                },
                "hzb_qoder": {"device_id": "dev1"},
            },
            "quiet_hours": None,
            "daily_cap": 5,
        },
    )
    assert saved.status_code == 200
    body = saved.json()
    assert body["channels"] == ["web", "hzb_qoder", "plugin:feishu"]
    assert body["channel_config"]["plugin:feishu"]["webhook"] == "***"
    assert body["channel_config"]["plugin:feishu"]["secret"] == "***"
    assert body["channel_config"]["hzb_qoder"]["device_id"] == "dev1"

    updated = client.put(
        "/v1/assistant/preferences",
        headers=AUTH,
        json={
            "autonomy_level": "L1",
            "channels": ["web", "hzb_qoder", "plugin:feishu"],
            "channel_config": {
                "plugin:feishu": {"webhook": "***", "secret": "***"},
                "hzb_qoder": {"device_id": "dev2"},
            },
            "quiet_hours": None,
            "daily_cap": 5,
        },
    )
    assert updated.status_code == 200
    assert updated.json()["channel_config"]["hzb_qoder"]["device_id"] == "dev2"
    with SessionLocal() as db:
        pref = assistant_repo.get_preferences(db, "t1", "u1")
        assert pref.channel_config_json["plugin:feishu"] == {
            "webhook": "https://open.feishu.cn/hook/1",
            "secret": "old-secret",
        }


def test_brief_send_and_web_notification_center():
    client.put(
        "/v1/assistant/preferences",
        headers=AUTH,
        json={"channels": ["web"]},
    )
    brief = client.post("/v1/assistant/brief?send=true", headers=AUTH)
    assert brief.status_code == 200
    assert brief.json()["delivery"] == "sent"
    assert brief.json()["notifications"][0]["channel"] == "web"

    listed = client.get("/v1/assistant/notifications", headers=AUTH)
    assert listed.status_code == 200
    rows = listed.json()
    assert len(rows) == 1
    assert rows[0]["title"] == "助理简报"
    assert rows[0]["channel"] == "web"
    assert rows[0]["status"] == "sent"
    assert rows[0]["read_at"] is None
    notification_id = rows[0]["id"]

    assert client.get(
        "/v1/assistant/notifications/unread-count", headers=AUTH
    ).json() == {"unread": 1}
    marked = client.post(
        f"/v1/assistant/notifications/{notification_id}/read", headers=AUTH
    )
    assert marked.status_code == 200
    assert marked.json()["read_at"] is not None
    assert client.get(
        "/v1/assistant/notifications/unread-count", headers=AUTH
    ).json() == {"unread": 0}

    client.post("/v1/assistant/brief?send=true", headers=AUTH)
    read_all = client.post("/v1/assistant/notifications/read-all", headers=AUTH)
    assert read_all.status_code == 200
    assert read_all.json()["updated"] == 1
    assert client.get(
        "/v1/assistant/notifications/unread-count", headers=AUTH
    ).json() == {"unread": 0}
    assert client.get("/v1/assistant/notifications", headers=AUTH2).json() == []
    assert client.post(
        "/v1/assistant/notifications/missing/read", headers=AUTH
    ).status_code == 404


def test_notification_retry_api(monkeypatch):
    with SessionLocal() as db:
        db.add(
            AssistantNotification(
                id="n-fail",
                tenant_id="t1",
                principal_id="u1",
                title="提醒",
                body="正文",
                channel="plugin:testapi",
                status="failed",
                attempts=1,
                last_error="down",
            )
        )
        db.commit()

    async def ok(ctx):
        return "sent", None

    monkeypatch.setitem(notification_channels._ADAPTERS, "plugin:testapi", ok)
    resp = client.post("/v1/assistant/notifications/n-fail/retry", headers=AUTH)
    assert resp.status_code == 200
    body = resp.json()
    assert body["status"] == "sent"
    assert body["attempts"] == 2
    assert body["last_error"] is None
    assert client.post(
        "/v1/assistant/notifications/n-fail/retry", headers=AUTH2
    ).status_code == 404


def test_connection_api_crud_enable_sync_and_audit(monkeypatch):
    created = client.post(
        "/v1/assistant/connections",
        headers=AUTH,
        json={"kind": "email", "provider": "imap", "name": "work"},
    )
    assert created.status_code == 201
    conn = created.json()
    conn_id = conn["id"]
    assert conn["status"] == "unconfigured"
    assert conn["configured"] is False
    assert conn["enabled"] is False

    blocked = client.post(
        f"/v1/assistant/connections/{conn_id}/enable", headers=AUTH
    )
    assert blocked.status_code == 400
    invalid_kind = client.post(
        "/v1/assistant/connections",
        headers=AUTH,
        json={"kind": "ftp", "provider": "x"},
    )
    assert invalid_kind.status_code == 400

    patched = client.patch(
        f"/v1/assistant/connections/{conn_id}",
        headers=AUTH,
        json={
            "secret_ref": "env:MAIL_PASSWORD",
            "config": {"host": "imap.example.com", "username": "me@example.com"},
        },
    )
    assert patched.status_code == 200
    assert patched.json()["status"] == "connected"
    assert patched.json()["configured"] is True
    assert patched.json()["enabled"] is False

    enabled = client.post(
        f"/v1/assistant/connections/{conn_id}/enable", headers=AUTH
    )
    assert enabled.status_code == 200
    assert enabled.json()["enabled"] is True

    def fake_fetch(conn, limit):
        return (
            [
                {
                    "external_id": "<msg1@example.com>",
                    "event_type": "email",
                    "payload": {"subject": "你好", "text": "正文"},
                }
            ],
            "5",
        )

    monkeypatch.setitem(connections._PROVIDERS, ("email", "imap"), fake_fetch)
    synced = client.post(
        f"/v1/assistant/connections/{conn_id}/sync", headers=AUTH
    )
    assert synced.status_code == 200
    assert synced.json()["fetched"] == 1
    assert synced.json()["ingested"] == 1
    assert synced.json()["cursor"] == "5"
    again = client.post(
        f"/v1/assistant/connections/{conn_id}/sync", headers=AUTH
    )
    assert again.json()["ingested"] == 0

    inbox = client.get("/v1/assistant/inbox", headers=AUTH).json()
    assert any(
        item["source"] == f"email:{conn_id}" and item["external_id"] == "<msg1@example.com>"
        for item in inbox
    )
    assert client.get(
        f"/v1/assistant/connections/{conn_id}", headers=AUTH2
    ).status_code == 404
    assert client.post(
        f"/v1/assistant/connections/{conn_id}/sync", headers=AUTH2
    ).status_code == 404

    with SessionLocal() as db:
        actions = set(
            db.scalars(
                select(AuditLog.action).where(AuditLog.tenant_id == "t1")
            )
        )
    assert {"connection.create", "connection.update", "connection.enable", "connection.sync"} <= actions

    disabled = client.post(
        f"/v1/assistant/connections/{conn_id}/disable", headers=AUTH
    )
    assert disabled.status_code == 200
    assert disabled.json()["status"] == "disabled"
    assert disabled.json()["enabled"] is False
    conflict = client.post(
        f"/v1/assistant/connections/{conn_id}/sync", headers=AUTH
    )
    assert conflict.status_code == 409

    incomplete = client.patch(
        f"/v1/assistant/connections/{conn_id}", headers=AUTH, json={"config": {}}
    )
    assert incomplete.status_code == 200
    assert incomplete.json()["status"] == "unconfigured"
    assert incomplete.json()["enabled"] is False

    deleted = client.delete(f"/v1/assistant/connections/{conn_id}", headers=AUTH)
    assert deleted.status_code == 200
    assert client.get(
        f"/v1/assistant/connections/{conn_id}", headers=AUTH
    ).status_code == 404


def test_feedback_evaluation_loop_api():
    event = client.post(
        "/v1/assistant/events",
        headers=AUTH,
        json={
            "source": "feishu",
            "external_id": "fb-e1",
            "type": "message",
            "payload": {
                "commitment": {"what": "提交周报", "due_at": "2026-12-20T10:00:00"},
                "text": "周五前交周报",
            },
        },
    )
    inbox_id = event.json()["id"]
    processed = client.post(
        f"/v1/assistant/inbox/{inbox_id}/process", headers=AUTH
    )
    commitment_id = processed.json()["commitment_id"]

    fb = client.post(
        "/v1/assistant/feedback",
        headers=AUTH,
        json={
            "kind": "extraction",
            "target_id": commitment_id,
            "rating": 2,
            "note": "时间抽取错误",
            "tags": ["due"],
        },
    )
    assert fb.status_code == 200
    fb_body = fb.json()
    assert fb_body["target_type"] == "commitment"
    assert fb_body["source_event_id"] == inbox_id

    client.post(
        "/v1/assistant/feedback",
        headers=AUTH,
        json={"kind": "extraction", "rating": 1},
    )
    for _ in range(2):
        client.post(
            "/v1/assistant/feedback",
            headers=AUTH,
            json={"kind": "reminder", "rating": 2},
        )
        client.post(
            "/v1/assistant/feedback",
            headers=AUTH,
            json={"kind": "draft", "rating": 1},
        )

    listed = client.get("/v1/assistant/feedback?kind=reminder", headers=AUTH)
    assert listed.status_code == 200
    assert len(listed.json()) == 2
    summary = client.get("/v1/assistant/feedback/summary", headers=AUTH)
    assert summary.status_code == 200
    assert summary.json()["total"] == 6
    assert summary.json()["negative"] == 6
    assert summary.json()["by_kind"]["reminder"]["count"] == 2

    client.put(
        "/v1/assistant/preferences",
        headers=AUTH,
        json={
            "autonomy_level": "L3",
            "channels": ["web", "auto_send"],
            "daily_cap": 5,
        },
    )
    report = client.get("/v1/assistant/evaluation", headers=AUTH)
    assert report.status_code == 200
    rec_types = {item["type"] for item in report.json()["recommendations"]}
    assert {"review_extraction", "reduce_interruptions", "tighten_automation"} <= rec_types
    assert report.json()["commitments"]["total"] == 1

    applied = client.post("/v1/assistant/evaluation/apply", headers=AUTH)
    assert applied.status_code == 200
    applied_types = {item["type"] for item in applied.json()["applied"]}
    assert "reduce_interruptions" in applied_types
    assert "downgrade_autonomy" in applied_types
    prefs = client.get("/v1/assistant/preferences", headers=AUTH).json()
    assert prefs["autonomy_level"] == "L1"
    assert prefs["channels"] == ["web"]
    assert prefs["daily_cap"] == 4

    with SessionLocal() as db:
        actions = list(
            db.scalars(
                select(AuditLog.action).where(
                    AuditLog.tenant_id == "t1",
                    AuditLog.action == "assistant.evaluation.apply",
                )
            )
        )
    assert len(actions) == 1
    assert client.get(
        "/v1/assistant/feedback/summary", headers=AUTH2
    ).json()["total"] == 0
