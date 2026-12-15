from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.auth import Principal, get_principal
from app.config import settings
from app.db import get_db
from app.repositories import mcp as mcp_repo
from app.security.urls import check_outbound_url
from app.services import audit
from app.services.mcp_invoke import invoke_tool as invoke_mcp_tool
from app.services.mcp_registry import discover_and_upsert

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


@router.get("/mcp-servers/{server_id}/health")
def server_health(
    server_id: str,
    principal: Principal = Depends(get_principal),
    db: Session = Depends(get_db),
) -> dict:
    server = mcp_repo.get_server(db, principal.tenant_id, server_id)
    if server is None:
        raise HTTPException(status_code=404, detail="server not found")
    return {"id": server.id, "health": server.health, "capabilities": server.capabilities_json}


@router.post("/mcp-servers/{server_id}/discover")
async def discover_server(
    server_id: str,
    principal: Principal = Depends(get_principal),
    db: Session = Depends(get_db),
) -> dict:
    if "operator" not in principal.roles and settings.app_env != "dev":
        raise HTTPException(status_code=403, detail="operator role required")
    server = mcp_repo.get_server(db, principal.tenant_id, server_id)
    if server is None:
        raise HTTPException(status_code=404, detail="server not found")
    try:
        result = await discover_and_upsert(db, principal.tenant_id, server)
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=502, detail=f"discovery failed: {exc}")
    audit.record(
        db,
        principal.tenant_id,
        principal.principal_id,
        "mcp.discover",
        "mcp_server",
        server_id,
        result,
    )
    return {"server_id": server_id, "health": server.health, **result}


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


class InvokeToolRequest(BaseModel):
    args: dict = Field(default_factory=dict)


@router.post("/tools/{namespaced_name}/invoke")
async def invoke_tool(
    namespaced_name: str,
    req: InvokeToolRequest,
    principal: Principal = Depends(get_principal),
    db: Session = Depends(get_db),
) -> dict:
    if "operator" not in principal.roles and settings.app_env != "dev":
        raise HTTPException(status_code=403, detail="operator role required")
    row = mcp_repo.get_tool_with_server(db, principal.tenant_id, namespaced_name)
    if row is None:
        raise HTTPException(status_code=404, detail="tool not found")
    tool, server = row
    try:
        result = await invoke_mcp_tool(server.endpoint, tool.tool_name, req.args)
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=502, detail=f"tool invocation failed: {exc}")
    audit.record(
        db,
        principal.tenant_id,
        principal.principal_id,
        "tool.invoke",
        "tool",
        namespaced_name,
        {"server_id": server.id},
    )
    return result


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
