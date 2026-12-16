from datetime import datetime, timedelta

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker

import app.models  # noqa: F401
from app.db import Base
from app.models import EventInbox
from app.services import connections, email_source
from app.services.email_source import parse_email_message


def make_session():
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    return sessionmaker(bind=engine, expire_on_commit=False)()


def make_email_connection(db, *, tenant="t1", enabled=True):
    row = connections.create_connection(
        db,
        tenant,
        "u1",
        kind="email",
        provider="imap",
        name="work",
        secret_ref="env:TEST_MAIL_PASSWORD",
        config={"host": "imap.example.com", "username": "me@example.com"},
    )
    if enabled:
        row = connections.enable_connection(db, tenant, row.id)
    return row


def test_connection_requires_config_before_enable_and_sync():
    db = make_session()
    row = connections.create_connection(
        db, "t1", "u1", kind="email", provider="imap", name="work"
    )
    assert row.status == "unconfigured"
    assert row.enabled is False
    assert connections.is_configured(row) is False

    with pytest.raises(connections.InvalidConnection):
        connections.enable_connection(db, "t1", row.id)
    with pytest.raises(connections.InvalidConnection):
        connections.sync_connection(db, "t1", row.id)


def test_connection_lifecycle_and_incremental_sync_dedupe():
    db = make_session()
    row = make_email_connection(db, enabled=False)
    assert row.status == "connected"
    assert row.enabled is False
    with pytest.raises(connections.InvalidConnection):
        connections.sync_connection(db, "t1", row.id)

    row = connections.enable_connection(db, "t1", row.id)
    assert row.enabled is True
    calls = []

    def fake_fetch(conn, limit):
        calls.append(conn.cursor)
        if conn.cursor is None:
            return (
                [
                    {"external_id": "m1", "event_type": "email", "payload": {"text": "a"}},
                    {"external_id": "m2", "event_type": "email", "payload": {"text": "b"}},
                ],
                "2",
            )
        if conn.cursor == "2":
            return (
                [
                    {"external_id": "m2", "event_type": "email", "payload": {"text": "b"}},
                    {"external_id": "m3", "event_type": "email", "payload": {"text": "c"}},
                ],
                "3",
            )
        return [], "3"

    first = connections.sync_connection(
        db, "t1", row.id, fetcher=fake_fetch, now=datetime(2026, 12, 16, 8, 0)
    )
    assert first["fetched"] == 2
    assert first["ingested"] == 2
    assert first["cursor"] == "2"
    second = connections.sync_connection(db, "t1", row.id, fetcher=fake_fetch)
    assert second["ingested"] == 1
    assert second["cursor"] == "3"
    assert calls == [None, "2"]

    inbox = list(
        db.scalars(
            select(EventInbox).where(
                EventInbox.tenant_id == "t1",
                EventInbox.source == f"email:{row.id}",
            )
        )
    )
    assert {item.external_id for item in inbox} == {"m1", "m2", "m3"}

    hidden = connections.create_connection(
        db,
        "t2",
        "u1",
        kind="email",
        provider="imap",
        secret_ref="env:X",
        config={"host": "h", "username": "u"},
    )
    with pytest.raises(connections.NotFound):
        connections.get_connection(db, "t1", hidden.id)


def test_sync_failure_marks_error_and_disable_blocks_sync():
    db = make_session()
    row = make_email_connection(db)

    def boom(conn, limit):
        raise RuntimeError("imap down")

    with pytest.raises(connections.SyncFailed):
        connections.sync_connection(db, "t1", row.id, fetcher=boom)
    failed = connections.get_connection(db, "t1", row.id)
    assert failed.status == "error"
    assert "imap down" in failed.last_error

    disabled = connections.disable_connection(db, "t1", row.id)
    assert disabled.enabled is False
    assert disabled.status == "disabled"
    with pytest.raises(connections.InvalidConnection):
        connections.sync_connection(db, "t1", row.id, fetcher=boom)


def test_update_incomplete_config_disables_connection():
    db = make_session()
    row = make_email_connection(db)
    updated = connections.update_connection(
        db, "t1", row.id, config={"host": "imap.example.com"}
    )
    assert updated.status == "unconfigured"
    assert updated.enabled is False


def test_unsupported_provider_sync_rejected():
    db = make_session()
    row = connections.create_connection(
        db,
        "t1",
        "u1",
        kind="calendar",
        provider="caldav",
        secret_ref="env:CAL_SECRET",
        config={"url": "https://cal.example.com"},
    )
    connections.enable_connection(db, "t1", row.id)
    with pytest.raises(connections.InvalidConnection):
        connections.sync_connection(db, "t1", row.id)


def test_sync_due_connections_respects_interval_and_enabled():
    db = make_session()
    enabled = make_email_connection(db)
    disabled_row = connections.create_connection(
        db,
        "t1",
        "u1",
        kind="email",
        provider="imap",
        name="disabled",
        secret_ref="env:TEST_MAIL_PASSWORD",
        config={"host": "imap.example.com", "username": "me@example.com"},
    )
    assert disabled_row.enabled is False

    def fake_fetch(conn, limit):
        return [{"external_id": "m1", "event_type": "email", "payload": {"text": "a"}}], "1"

    now = datetime(2026, 12, 16, 12, 0, 0)
    result = connections.sync_due_connections(db, now=now, fetcher=fake_fetch)
    assert result["synced"] == 1
    assert result["ingested"] == 1
    again = connections.sync_due_connections(db, now=now, fetcher=fake_fetch)
    assert again["synced"] == 0
    later = connections.sync_due_connections(
        db,
        now=now + timedelta(seconds=connections.settings.connection_sync_interval_seconds + 1),
        fetcher=fake_fetch,
    )
    assert later["synced"] == 1
    assert connections.get_connection(db, "t1", enabled.id).last_sync_at is not None


def test_parse_email_message_decodes_subject_and_body():
    raw = (
        b"From: Alice <alice@example.com>\r\n"
        b"To: Bob <bob@example.com>\r\n"
        b"Subject: =?utf-8?b?5rWL6K+V?=\r\n"
        b"Message-ID: <m1@example.com>\r\n"
        b"Date: Wed, 16 Dec 2026 08:00:00 +0000\r\n"
        b"MIME-Version: 1.0\r\n"
        b"Content-Type: text/plain; charset=utf-8\r\n"
        b"Content-Transfer-Encoding: base64\r\n\r\n"
        b"5L2g5aW9\r\n"
    )
    item = parse_email_message(raw, uid=7)
    assert item["external_id"] == "<m1@example.com>"
    assert item["event_type"] == "email"
    assert item["payload"]["subject"] == "测试"
    assert item["payload"]["text"] == "你好"
    assert item["payload"]["from"].startswith("Alice")
    assert item["payload"]["uid"] == 7


def test_imap_fetcher_reads_messages_and_advances_cursor(monkeypatch):
    raw1 = (
        b"From: Alice <alice@example.com>\r\n"
        b"Subject: one\r\n"
        b"Message-ID: <m1@example.com>\r\n"
        b"Content-Type: text/plain; charset=utf-8\r\n\r\n"
        b"hello one\r\n"
    )
    raw2 = (
        b"From: Carol <carol@example.com>\r\n"
        b"Subject: two\r\n"
        b"Message-ID: <m2@example.com>\r\n"
        b"Content-Type: text/plain; charset=utf-8\r\n\r\n"
        b"hello two\r\n"
    )
    instances = []

    class FakeIMAP:
        def __init__(self, host, port):
            self.host = host
            self.port = port
            self.logged_in = None
            self.selected = None
            self.logged_out = False
            instances.append(self)

        def login(self, username, password):
            self.logged_in = (username, password)

        def authenticate(self, mechanism, callback):
            self.authenticated = (mechanism, callback)

        def select(self, mailbox):
            self.selected = mailbox

        def uid(self, command, *args):
            if command == "search":
                return "OK", [b"1 2"]
            if command == "fetch":
                uid = int(args[0])
                raw = raw1 if uid == 1 else raw2
                return "OK", [(b"1 (BODY[])", raw)]
            return "NO", []

        def logout(self):
            self.logged_out = True

    monkeypatch.setenv("TEST_MAIL_PASSWORD", "pw")
    monkeypatch.setattr(email_source.imaplib, "IMAP4_SSL", FakeIMAP)
    db = make_session()
    row = make_email_connection(db)
    result = connections.sync_connection(
        db, "t1", row.id, now=datetime(2026, 12, 16, 9, 0)
    )
    assert result["fetched"] == 2
    assert result["ingested"] == 2
    assert result["cursor"] == "2"
    fake = instances[0]
    assert fake.host == "imap.example.com"
    assert fake.port == 993
    assert fake.logged_in == ("me@example.com", "pw")
    assert fake.selected == "INBOX"
    assert fake.logged_out is True

    result2 = connections.sync_connection(db, "t1", row.id)
    assert result2["fetched"] == 0
    assert result2["cursor"] == "2"

    inbox = list(
        db.scalars(select(EventInbox).where(EventInbox.tenant_id == "t1"))
    )
    assert {item.external_id for item in inbox} == {"<m1@example.com>", "<m2@example.com>"}
