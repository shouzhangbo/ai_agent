import pytest
from fastapi.testclient import TestClient

from app.db import Base, engine
from app.main import app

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
