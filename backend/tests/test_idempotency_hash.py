from app.repositories.executions import _hash
from app.schemas import ExecutionCreateRequest


def test_hash_is_deterministic():
    req = ExecutionCreateRequest(prompt="same", input={"a": 1})
    assert _hash(req) == _hash(req)


def test_hash_changes_with_request():
    a = ExecutionCreateRequest(prompt="a")
    b = ExecutionCreateRequest(prompt="b")
    assert _hash(a) != _hash(b)
