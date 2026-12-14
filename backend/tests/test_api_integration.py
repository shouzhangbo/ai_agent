import uuid

import pytest
from fastapi.testclient import TestClient

from app.db import Base, SessionLocal, engine
from app.main import app
from app.models import Artifact
from app.repositories import approvals as approval_repo
from app.repositories import executions as exec_repo
from app.repositories import mcp as mcp_repo

AUTH = {"Authorization": "Bearer dev:t1:u1"}


@pytest.fixture(autouse=True)
def setup_db():
    Base.metadata.create_all(engine)
    yield
    Base.metadata.drop_all(engine)


client = TestClient(app)


def test_create_get_and_list_execution():
    resp = client.post(
        "/v1/executions",
        headers={**AUTH, "Idempotency-Key": "it-k1"},
        json={"prompt": "x"},
    )
    assert resp.status_code == 202
    execution_id = resp.json()["execution"]["id"]

    detail = client.get(f"/v1/executions/{execution_id}", headers=AUTH)
    assert detail.status_code == 200
    assert detail.json()["id"] == execution_id

    listing = client.get("/v1/executions", headers=AUTH)
    assert listing.status_code == 200
    assert any(item["id"] == execution_id for item in listing.json())


def test_assistant_ingest_and_process():
    resp = client.post(
        "/v1/assistant/events",
        headers=AUTH,
        json={
            "source": "feishu",
            "external_id": "it-e1",
            "type": "message",
            "payload": {"text": "跟进项目"},
        },
    )
    assert resp.status_code == 202
    inbox_id = resp.json()["id"]

    processed = client.post(f"/v1/assistant/inbox/{inbox_id}/process", headers=AUTH)
    assert processed.status_code == 200
    assert processed.json()["route"] == "commitment"


def test_skills_create_and_list():
    content = "---\nname: it-skill\ndescription: test\n---\nbody"
    resp = client.post("/v1/skills", headers=AUTH, json={"content": content})
    assert resp.status_code == 201
    listing = client.get("/v1/skills", headers=AUTH)
    assert listing.status_code == 200
    assert any(item["name"] == "it-skill" for item in listing.json())


def test_agent_profiles_and_workspaces():
    profile = client.post(
        "/v1/agent-profiles",
        headers=AUTH,
        json={"name": "writer", "system_prompt": "you are a writer"},
    )
    assert profile.status_code == 201
    assert client.get("/v1/agent-profiles", headers=AUTH).status_code == 200

    workspace = client.post(
        "/v1/workspaces", headers=AUTH, json={"name": "ws-1"}
    )
    assert workspace.status_code == 201
    assert client.get("/v1/workspaces", headers=AUTH).status_code == 200


def test_profile_patch_and_mcp_detail():
    profile = client.post(
        "/v1/agent-profiles", headers=AUTH, json={"name": "before"}
    )
    profile_id = profile.json()["id"]
    patched = client.patch(
        f"/v1/agent-profiles/{profile_id}", headers=AUTH, json={"name": "after"}
    )
    assert patched.status_code == 200
    assert patched.json()["name"] == "after"

    server = client.post(
        "/v1/mcp-servers",
        headers=AUTH,
        json={"name": "detail", "endpoint": "https://example.com/mcp"},
    )
    server_id = server.json()["id"]
    detail = client.get(f"/v1/mcp-servers/{server_id}", headers=AUTH)
    assert detail.status_code == 200
    assert detail.json()["name"] == "detail"


def test_mcp_server_register_and_ssrf():
    ok = client.post(
        "/v1/mcp-servers",
        headers=AUTH,
        json={"name": "m1", "endpoint": "https://example.com/mcp"},
    )
    assert ok.status_code == 201
    assert client.get("/v1/mcp-servers", headers=AUTH).status_code == 200
    assert client.get("/v1/tools", headers=AUTH).status_code == 200

    bad = client.post(
        "/v1/mcp-servers",
        headers=AUTH,
        json={"name": "m2", "endpoint": "http://localhost:9000"},
    )
    assert bad.status_code == 422


def test_workspace_get_by_id():
    workspace = client.post("/v1/workspaces", headers=AUTH, json={"name": "ws-get"})
    workspace_id = workspace.json()["id"]
    detail = client.get(f"/v1/workspaces/{workspace_id}", headers=AUTH)
    assert detail.status_code == 200
    assert detail.json()["id"] == workspace_id


def test_approvals_and_artifact_metadata():
    resp = client.post(
        "/v1/executions",
        headers={**AUTH, "Idempotency-Key": "it-k2"},
        json={"prompt": "artifact"},
    )
    execution_id = resp.json()["execution"]["id"]

    with SessionLocal() as db:
        approval_repo.create_approval(db, "t1", execution_id, None, "ok?", {})
        db.add(
            Artifact(
                id=str(uuid.uuid4()),
                tenant_id="t1",
                execution_id=execution_id,
                object_key="artifacts/a.txt",
                file_name="a.txt",
                mime_type="text/plain",
                size_bytes=3,
            )
        )
        db.commit()

    approvals = client.get(
        f"/v1/executions/{execution_id}/approvals", headers=AUTH
    )
    assert approvals.status_code == 200
    assert len(approvals.json()) == 1

    with SessionLocal() as db:
        artifact = db.query(Artifact).first()
    detail = client.get(f"/v1/artifacts/{artifact.id}", headers=AUTH)
    assert detail.status_code == 200
    assert detail.json()["file_name"] == "a.txt"


def test_webhook_execution_input_is_idempotent():
    resp = client.post(
        "/v1/executions",
        headers={**AUTH, "Idempotency-Key": "wh-1"},
        json={"prompt": "webhook"},
    )
    execution_id = resp.json()["execution"]["id"]

    first = client.post(
        f"/v1/webhooks/executions/{execution_id}",
        json={"message_id": "w-1"},
    )
    assert first.status_code == 200
    assert first.json()["signaled"] is False

    second = client.post(
        f"/v1/webhooks/executions/{execution_id}",
        json={"message_id": "w-1"},
    )
    assert second.status_code == 200
    assert second.json()["deduped"] is True


def test_execution_list_cursor_pagination():
    ids = []
    for index in range(3):
        resp = client.post(
            "/v1/executions",
            headers={**AUTH, "Idempotency-Key": f"page-{index}"},
            json={"prompt": f"p{index}"},
        )
        ids.append(resp.json()["execution"]["id"])

    first = client.get("/v1/executions?limit=2", headers=AUTH)
    assert first.status_code == 200
    assert len(first.json()) == 2
    cursor = first.headers.get("X-Next-Cursor")
    assert cursor

    second = client.get(
        f"/v1/executions?limit=2&cursor={cursor}", headers=AUTH
    )
    assert second.status_code == 200
    assert len(second.json()) == 1
    assert client.get("/v1/executions?cursor=bad", headers=AUTH).status_code == 422


def test_events_after_seq_json_query():
    resp = client.post(
        "/v1/executions",
        headers={**AUTH, "Idempotency-Key": "evq-1"},
        json={"prompt": "events"},
    )
    execution_id = resp.json()["execution"]["id"]
    with SessionLocal() as db:
        exec_repo.append_event(db, "t1", execution_id, "phase_update", {"n": 1})
        exec_repo.append_event(db, "t1", execution_id, "phase_update", {"n": 2})

    events = client.get(
        f"/v1/executions/{execution_id}/events?after_seq=0", headers=AUTH
    )
    assert events.status_code == 200
    assert len(events.json()) == 2
    assert events.json()[0]["seq"] == 1


def test_retry_execution_creates_new_execution():
    resp = client.post(
        "/v1/executions",
        headers={**AUTH, "Idempotency-Key": "retry-1"},
        json={"prompt": "retry me"},
    )
    execution_id = resp.json()["execution"]["id"]
    retried = client.post(
        f"/v1/executions/{execution_id}/retry",
        headers=AUTH,
        json={"reason": "test"},
    )
    assert retried.status_code == 202
    new_id = retried.json()["execution"]["id"]
    assert new_id != execution_id
    assert client.get(f"/v1/executions/{new_id}", headers=AUTH).status_code == 200


def test_tool_invoke_endpoint(monkeypatch):
    with SessionLocal() as db:
        server = mcp_repo.create_server(
            db, "t1", "invoke", "https://mcp.example/mcp"
        )
        mcp_repo.create_tool(db, server.id, "echo", "mcp:invoke:echo")

    class _Resp:
        def raise_for_status(self) -> None:
            return None

        def json(self) -> dict:
            return {"result": {"content": [{"type": "text", "text": "ok"}]}}

    class _Client:
        def __init__(self, *args, **kwargs) -> None:
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return False

        async def post(self, *args, **kwargs):
            return _Resp()

    monkeypatch.setattr("app.services.mcp_invoke.httpx.AsyncClient", _Client)
    result = client.post(
        "/v1/tools/mcp:invoke:echo/invoke", headers=AUTH, json={"args": {}}
    )
    assert result.status_code == 200
    assert result.json()["ok"] is True


def test_schedule_pause_resume():
    resp = client.post(
        "/v1/schedules",
        headers=AUTH,
        json={"name": "pause-me", "cron": "*/5 * * * *"},
    )
    schedule_id = resp.json()["id"]

    paused = client.post(f"/v1/schedules/{schedule_id}/pause", headers=AUTH)
    assert paused.status_code == 200
    assert paused.json()["status"] == "paused"

    resumed = client.post(f"/v1/schedules/{schedule_id}/resume", headers=AUTH)
    assert resumed.status_code == 200
    assert resumed.json()["status"] == "active"


def test_schedule_patch():
    resp = client.post(
        "/v1/schedules",
        headers=AUTH,
        json={"name": "patch-me", "cron": "*/5 * * * *"},
    )
    schedule_id = resp.json()["id"]
    patched = client.patch(
        f"/v1/schedules/{schedule_id}",
        headers=AUTH,
        json={"name": "patched", "cron": "*/10 * * * *"},
    )
    assert patched.status_code == 200
    assert patched.json()["name"] == "patched"
    assert patched.json()["cron"] == "*/10 * * * *"


def test_schedule_trigger_and_runs():
    resp = client.post(
        "/v1/schedules",
        headers=AUTH,
        json={"name": "it-schedule", "cron": "*/5 * * * *"},
    )
    assert resp.status_code == 201
    schedule_id = resp.json()["id"]

    trigger = client.post(f"/v1/schedules/{schedule_id}/trigger", headers=AUTH)
    assert trigger.status_code == 200
    assert trigger.json()["status"] == "triggered"

    runs = client.get(f"/v1/schedules/{schedule_id}/runs", headers=AUTH)
    assert runs.status_code == 200
    assert len(runs.json()) == 1
