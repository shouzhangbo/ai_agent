import json
from pathlib import Path

import pytest
from jsonschema import validate

from app.protocol.models import (
    ApprovalRequestPayload,
    Envelope,
    HandoffRequestPayload,
    RegisterPayload,
    TaskPackage,
    ToolCallPayload,
    ToolResultPayload,
)

ROOT = Path(__file__).resolve().parents[2] / "contracts"
ENVELOPE = json.loads((ROOT / "protocol/envelope.schema.json").read_text())
PAYLOADS = json.loads((ROOT / "protocol/payloads.v1.schema.json").read_text())
TASK_SCHEMA = json.loads((ROOT / "protocol/task-package.schema.json").read_text())

MODELS = {
    "register": RegisterPayload,
    "tool_call": ToolCallPayload,
    "tool_result": ToolResultPayload,
    "approval_request": ApprovalRequestPayload,
    "handoff_request": HandoffRequestPayload,
}


def load(name: str) -> dict:
    return json.loads((ROOT / f"fixtures/{name}.json").read_text())


@pytest.mark.parametrize("name,model", list(MODELS.items()))
def test_fixture_envelope_payload_and_model(name, model):
    fixture = load(name)
    validate(instance=fixture, schema=ENVELOPE)
    validate(instance=fixture["payload"], schema=PAYLOADS["$defs"][name])
    model.model_validate(fixture["payload"])
    Envelope.model_validate(fixture)


@pytest.mark.parametrize("name", ["register_ack", "error"])
def test_schema_only_fixtures(name):
    fixture = load(name)
    validate(instance=fixture, schema=ENVELOPE)
    validate(instance=fixture["payload"], schema=PAYLOADS["$defs"][name])
    Envelope.model_validate(fixture)


def test_task_package_fixture():
    fixture = load("task_package")
    validate(instance=fixture, schema=TASK_SCHEMA)
    TaskPackage.model_validate(fixture)


def test_envelope_rejects_missing_message_id():
    from jsonschema import ValidationError

    fixture = load("tool_call")
    fixture.pop("messageId")
    with pytest.raises(ValidationError):
        validate(instance=fixture, schema=ENVELOPE)


def test_unknown_optional_field_is_allowed():
    fixture = load("tool_call")
    fixture["futureField"] = {"x": 1}
    validate(instance=fixture, schema=ENVELOPE)
    Envelope.model_validate(fixture)
