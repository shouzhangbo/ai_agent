import base64

from fastapi.testclient import TestClient
from sqlalchemy import select

from app.config import settings
from app.db import Base, SessionLocal, engine
from app.main import app
from app.models import Artifact
from app.repositories import executions as exec_repo
from app.schemas import ExecutionCreateRequest
from app.security.rate_limit import reset_rate_limits

AUTH = {"Authorization": "Bearer dev:t1:u1"}
client = TestClient(app)


def setup_function():
    Base.metadata.create_all(engine)
    reset_rate_limits()


def teardown_function():
    Base.metadata.drop_all(engine)
    reset_rate_limits()


def make_execution():
    with SessionLocal() as db:
        return exec_repo.create_execution(
            db, "t1", "u1", ExecutionCreateRequest(prompt="artifact"), "art-1"
        )


def test_upload_artifact_stores_row_and_file_step(monkeypatch):
    execution = make_execution()
    monkeypatch.setattr(
        "app.api.executions.upload_bytes",
        lambda key, data, content_type=None: key,
    )
    payload = base64.b64encode(b"hello").decode()
    resp = client.post(
        f"/v1/executions/{execution.id}/artifacts",
        headers=AUTH,
        json={"file_name": "a.txt", "mime_type": "text/plain", "content_base64": payload},
    )
    assert resp.status_code == 201
    body = resp.json()
    assert body["size_bytes"] == 5
    assert body["file_name"] == "a.txt"

    with SessionLocal() as db:
        artifact = db.scalar(select(Artifact).where(Artifact.id == body["id"]))
        assert artifact is not None
        steps = exec_repo.list_steps(db, "t1", execution.id)
        assert any(step.step_type == "file" for step in steps)


def test_upload_rejects_oversize_and_bad_base64(monkeypatch):
    execution = make_execution()
    monkeypatch.setattr(settings, "artifact_max_bytes", 2)
    too_big = client.post(
        f"/v1/executions/{execution.id}/artifacts",
        headers=AUTH,
        json={"file_name": "a.txt", "content_base64": "aGVsbG8="},
    )
    assert too_big.status_code == 413

    bad = client.post(
        f"/v1/executions/{execution.id}/artifacts",
        headers=AUTH,
        json={"file_name": "a.txt", "content_base64": "!!!"},
    )
    assert bad.status_code == 422
