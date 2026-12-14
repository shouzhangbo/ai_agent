import pytest
from fastapi import HTTPException

from app.auth import _from_dev_token


def test_dev_token_parses_tenant_and_principal():
    principal = _from_dev_token("dev:tenant-1:user-1")
    assert principal.tenant_id == "tenant-1"
    assert principal.principal_id == "user-1"


def test_dev_token_rejects_malformed():
    with pytest.raises(HTTPException):
        _from_dev_token("not-a-token")
