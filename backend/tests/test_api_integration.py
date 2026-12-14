import uuid

import pytest
from fastapi.testclient import TestClient

from app.db import Base, SessionLocal, engine
from app.main import app
from app.models import Artifact
from app.repositories import approvals as approval_repo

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
