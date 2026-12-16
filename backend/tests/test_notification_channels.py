import asyncio
import json
from datetime import datetime, timedelta

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

import app.models  # noqa: F401
from app.db import Base
from app.models import AssistantCommitment, AssistantNotification, AssistantReminder
from app.repositories import assistant
from app.services import notification_channels
from app.services.assistant_scanner import scan_once
from app.services.secrets import mask_config, merge_masked_config


def make_session():
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    return sessionmaker(bind=engine, expire_on_commit=False)()


def test_dispatch_defaults_to_web_and_records():
    db = make_session()
    outcome = asyncio.run(
        notification_channels.dispatch_notification(
            db, "t1", "hello web", title="测试"
        )
    )
    assert outcome["status"] == "sent"
    assert outcome["channels"] == ["web"]
    row = outcome["rows"][0]
    assert row.channel == "web"
    assert row.status == "sent"
    assert row.title == "测试"
    assert row.delivered_at is not None
    assert db.query(AssistantNotification).count() == 1


def test_dispatch_dedupe_by_channel():
    db = make_session()

    async def scenario():
        first = await notification_channels.dispatch_notification(
            db, "t1", "x", dedupe_key="d1"
        )
        second = await notification_channels.dispatch_notification(
            db, "t1", "x", dedupe_key="d1"
        )
        return first, second

    first, second = asyncio.run(scenario())
    assert first["status"] == "sent"
    assert second["rows"][0].id == first["rows"][0].id
    assert db.query(AssistantNotification).count() == 1


def test_multi_channel_partial_failure_isolated():
    db = make_session()
    seen_configs = {}

    async def fail(ctx):
        return "failed", "boom"

    async def skip(ctx):
        seen_configs[ctx.channel] = ctx.config
        return "skipped", "channel_disabled"

    async def ok(ctx):
        seen_configs[ctx.channel] = ctx.config
        return "sent", None

    outcome = asyncio.run(
        notification_channels.dispatch_notification(
            db,
            "t1",
            "多通道",
            channels=["web", "plugin:feishu", "hzb_qoder", "plugin:custom"],
            channel_config={
                "plugin:feishu": {"webhook": "https://example.com/hook"},
                "hzb_qoder": {"device_id": "dev1"},
                "plugin:custom": {"foo": "bar"},
            },
            adapters={
                "plugin:feishu": fail,
                "hzb_qoder": skip,
                "plugin:custom": ok,
            },
        )
    )
    statuses = {row.channel: (row.status, row.last_error) for row in outcome["rows"]}
    assert outcome["status"] == "sent"
    assert statuses["web"] == ("sent", None)
    assert statuses["plugin:feishu"] == ("failed", "boom")
    assert statuses["hzb_qoder"] == ("skipped", "channel_disabled")
    assert statuses["plugin:custom"] == ("sent", None)
    assert seen_configs["hzb_qoder"] == {"device_id": "dev1"}
    assert seen_configs["plugin:custom"] == {"foo": "bar"}
    assert all(row.attempts == 1 for row in outcome["rows"])


def test_empty_channels_is_skipped():
    db = make_session()
    outcome = asyncio.run(
        notification_channels.dispatch_notification(
            db, "t1", "none", channels=[]
        )
    )
    assert outcome["status"] == "skipped"
    assert outcome["rows"] == []


def test_retry_failed_notification():
    db = make_session()

    async def fail(ctx):
        return "failed", "temporary"

    async def ok(ctx):
        return "sent", None

    outcome = asyncio.run(
        notification_channels.dispatch_notification(
            db,
            "t1",
            "retry me",
            channels=["plugin:feishu"],
            adapters={"plugin:feishu": fail},
        )
    )
    row_id = outcome["rows"][0].id
    assert outcome["rows"][0].status == "failed"
    retried = asyncio.run(
        notification_channels.retry_notification(
            db, "t1", row_id, adapters={"plugin:feishu": ok}
        )
    )
    assert retried.status == "sent"
    assert retried.attempts == 2
    assert retried.last_error is None


def test_plugin_feishu_adapter_uses_channel_config(monkeypatch):
    db = make_session()
    captured = {}

    class FakeResponse:
        status_code = 200
        text = ""

        def raise_for_status(self):
            return None

    class FakeClient:
        def __init__(self, *args, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return False

        async def post(self, url, json=None, headers=None):
            captured["url"] = url
            captured["json"] = json
            return FakeResponse()

    monkeypatch.setattr(notification_channels.httpx, "AsyncClient", FakeClient)
    outcome = asyncio.run(
        notification_channels.dispatch_notification(
            db,
            "t1",
            "feishu text",
            channels=["im"],
            channel_config={
                "plugin:feishu": {
                    "webhook": "https://open.feishu.cn/hook/abc",
                    "secret": "s3cr3t",
                }
            },
        )
    )
    row = outcome["rows"][0]
    assert row.channel == "plugin:feishu"
    assert row.status == "sent"
    assert captured["url"] == "https://open.feishu.cn/hook/abc"
    assert captured["json"]["msg_type"] == "text"
    assert captured["json"]["content"]["text"] == "feishu text"
    assert "sign" in captured["json"]


def test_hzb_qoder_adapter_posts_to_gateway(monkeypatch):
    db = make_session()
    captured = {}

    class FakeResponse:
        status_code = 200
        text = ""
        content = b"{}"

        def json(self):
            return {"status": "accepted"}

    class FakeClient:
        def __init__(self, *args, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return False

        async def post(self, url, json=None, headers=None):
            captured.update(url=url, json=json, headers=headers)
            return FakeResponse()

    monkeypatch.setattr(notification_channels.httpx, "AsyncClient", FakeClient)
    outcome = asyncio.run(
        notification_channels.dispatch_notification(
            db,
            "t1",
            "desktop ping",
            title="通知",
            channels=["hzb_qoder"],
            channel_config={"hzb_qoder": {"device_id": "dev9"}},
        )
    )
    assert outcome["status"] == "sent"
    assert captured["url"].endswith("/internal/notify")
    assert captured["headers"]["X-Internal-Token"] == "dev-internal"
    assert captured["json"]["device_id"] == "dev9"
    assert captured["json"]["notification"]["body"] == "desktop ping"


def test_secret_mask_and_merge():
    cfg = {
        "plugin:feishu": {
            "webhook": "https://open.feishu.cn/hook/abc",
            "secret": "s3cr3t",
            "webhook_ref": "env:FEISHU_HOOK",
            "enabled": True,
        },
        "hzb_qoder": {"device_id": "dev1"},
    }
    masked = mask_config(cfg)
    assert masked["plugin:feishu"]["webhook"] == "***"
    assert masked["plugin:feishu"]["secret"] == "***"
    assert masked["plugin:feishu"]["webhook_ref"] == "env:FEISHU_HOOK"
    assert masked["hzb_qoder"]["device_id"] == "dev1"
    merged = merge_masked_config(cfg, masked)
    assert merged == cfg


def test_scanner_routes_due_reminder_to_web_notification():
    db = make_session()
    now = datetime(2026, 12, 14, 12, 0, 0)
    db.add_all(
        [
            AssistantCommitment(
                id="c1", tenant_id="t1", what="交报告", status="open", confidence=80,
                created_at=now,
            ),
            AssistantReminder(
                id="r1", tenant_id="t1", commitment_id="c1",
                schedule=(now - timedelta(minutes=1)).isoformat(),
                channel="web", status="scheduled", attempts=0, created_at=now,
            ),
        ]
    )
    db.commit()
    result = asyncio.run(scan_once(db, now=now))
    assert result["sent"] == 1
    reminder = db.get(AssistantReminder, "r1")
    assert reminder.status == "sent"
    rows = assistant.list_notifications(db, "t1")
    assert len(rows) == 1
    assert rows[0].channel == "web"
    assert "交报告" in rows[0].body
    assert rows[0].dedupe_key == "reminder:r1"


def test_scanner_multi_channel_uses_registered_adapter():
    db = make_session()
    now = datetime(2026, 12, 14, 12, 0, 0)
    calls = []

    async def adapter(ctx):
        calls.append(ctx.body)
        return "failed", "down"

    notification_channels.register_adapter("plugin:testscan", adapter)
    assistant.upsert_preferences(
        db, "t1", "u1", channels=["web", "plugin:testscan"]
    )
    db.add_all(
        [
            AssistantCommitment(
                id="c2", tenant_id="t1", what="事项", status="open", confidence=80,
                created_at=now,
            ),
            AssistantReminder(
                id="r2", tenant_id="t1", commitment_id="c2",
                schedule=(now - timedelta(minutes=1)).isoformat(),
                channel="web", status="scheduled", attempts=0, created_at=now,
            ),
        ]
    )
    db.commit()
    result = asyncio.run(scan_once(db, now=now))
    assert result["sent"] == 1
    assert calls and "事项" in calls[0]
    rows = assistant.list_notifications(db, "t1")
    assert {row.channel: row.status for row in rows} == {
        "web": "sent",
        "plugin:testscan": "failed",
    }
