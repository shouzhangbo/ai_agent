import pytest
from pydantic import ValidationError

from app.schemas import ExecutionCreateRequest


def test_execution_request_minimal():
    req = ExecutionCreateRequest(prompt="hello")
    assert req.prompt == "hello"
    assert req.max_duration_seconds == 2592000


def test_execution_request_rejects_empty_prompt():
    with pytest.raises(ValidationError):
        ExecutionCreateRequest(prompt="")
