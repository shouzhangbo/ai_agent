from dataclasses import dataclass, field

import jwt
from fastapi import Header, HTTPException, status

from app.config import settings


@dataclass
class Principal:
    tenant_id: str
    principal_id: str
    roles: list[str] = field(default_factory=list)


def _from_dev_token(token: str) -> Principal:
    # dev:<tenant_id>:<principal_id>
    parts = token.split(":")
    if len(parts) != 3 or parts[0] != "dev":
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="invalid dev token")
    return Principal(tenant_id=parts[1], principal_id=parts[2], roles=["member"])


def _from_jwt(token: str) -> Principal:
    if not settings.jwt_secret:
        # Skeleton: decode without verification; production must verify JWKS.
        claims = jwt.decode(token, options={"verify_signature": False})
    else:
        claims = jwt.decode(
            token, settings.jwt_secret, algorithms=[settings.jwt_algorithm]
        )
    tenant_id = claims.get("tenant_id") or claims.get("tenant")
    subject = claims.get("sub")
    if not tenant_id or not subject:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="missing claims")
    return Principal(
        tenant_id=str(tenant_id),
        principal_id=str(subject),
        roles=list(claims.get("roles") or []),
    )


def get_principal(authorization: str | None = Header(default=None)) -> Principal:
    if not authorization or not authorization.lower().startswith("bearer "):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="missing bearer token")
    token = authorization[7:].strip()
    if settings.auth_mode == "dev":
        return _from_dev_token(token)
    return _from_jwt(token)
