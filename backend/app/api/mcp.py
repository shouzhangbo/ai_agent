from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.auth import Principal, get_principal
from app.db import get_db
from app.repositories import mcp as mcp_repo
from app.security.urls import check_outbound_url

router = APIRouter(prefix="/v1")


class McpServerCreateRequest(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    endpoint: str = Field(min_length=1, max_length=1024)
    transport: str = "streamable_http"
    auth_secret_ref: str | None = None


@router.post("/mcp-servers", status_code=201)
def create_server(
    req: McpServerCreateRequest,
    principal: Principal = Depends(get_principal),
    db: Session = Depends(get_db),
) -> dict:
    ok, reason = check_outbound_url(req.endpoint)
    if not ok:
        raise HTTPException(status_code=422, detail=f"invalid endpoint: {reason}")
    server = mcp_repo.create_server(
        db,
        principal.tenant_id,
        req.name,
        req.endpoint,
        req.transport,
        req.auth_secret_ref,
    )
    return {
        "id": server.id,
        "name": server.name,
        "endpoint": server.endpoint,
        "transport": server.transport,
        "health": server.health,
    }


@router.get("/mcp-servers/{server_id}")
def get_server(
    server_id: str,
    principal: Principal = Depends(get_principal),
    db: Session = Depends(get_db),
) -> dict:
    server = mcp_repo.get_server(db, principal.tenant_id, server_id)
    if server is None:
        raise HTTPException(status_code=404, detail="server not found")
    return {
        "id": server.id,
        "name": server.name,
        "endpoint": server.endpoint,
        "transport": server.transport,
        "health": server.health,
        "capabilities": server.capabilities_json,
    }


@router.get("/mcp-servers")
def list_servers(
    principal: Principal = Depends(get_principal),
    db: Session = Depends(get_db),
) -> list[dict]:
    return [
        {
            "id": server.id,
            "name": server.name,
            "endpoint": server.endpoint,
            "transport": server.transport,
            "health": server.health,
        }
        for server in mcp_repo.list_servers(db, principal.tenant_id)
    ]


@router.get("/tools")
def list_tools(
    server_id: str | None = Query(default=None),
    principal: Principal = Depends(get_principal),
    db: Session = Depends(get_db),
) -> list[dict]:
    return [
        {
            "server_id": tool.server_id,
            "name": tool.tool_name,
            "namespaced_name": tool.namespaced_name,
            "risk_level": tool.risk_level,
            "enabled": tool.enabled,
        }
        for tool in mcp_repo.list_tools(db, principal.tenant_id, server_id)
    ]
