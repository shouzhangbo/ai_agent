import uuid

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import McpServer, McpTool


def create_server(
    db: Session,
    tenant_id: str,
    name: str,
    endpoint: str,
    transport: str = "streamable_http",
    auth_secret_ref: str | None = None,
) -> McpServer:
    server = McpServer(
        id=str(uuid.uuid4()),
        tenant_id=tenant_id,
        name=name,
        endpoint=endpoint,
        transport=transport,
        auth_secret_ref=auth_secret_ref,
        health="unknown",
    )
    db.add(server)
    db.commit()
    db.refresh(server)
    return server


def get_server(
    db: Session, tenant_id: str, server_id: str
) -> McpServer | None:
    return db.scalar(
        select(McpServer).where(
            McpServer.tenant_id == tenant_id, McpServer.id == server_id
        )
    )


def list_servers(db: Session, tenant_id: str) -> list[McpServer]:
    return list(
        db.scalars(
            select(McpServer)
            .where(McpServer.tenant_id == tenant_id)
            .order_by(McpServer.created_at.desc())
        )
    )


def create_tool(
    db: Session,
    server_id: str,
    tool_name: str,
    namespaced_name: str,
    input_schema: dict | None = None,
    output_schema: dict | None = None,
    risk_level: str = "medium",
    fingerprint: str = "",
) -> McpTool:
    tool = McpTool(
        server_id=server_id,
        tool_name=tool_name,
        namespaced_name=namespaced_name,
        input_schema=input_schema,
        output_schema=output_schema,
        risk_level=risk_level,
        fingerprint=fingerprint,
        enabled=True,
    )
    db.add(tool)
    db.commit()
    db.refresh(tool)
    return tool


def get_tool_with_server(
    db: Session, tenant_id: str, namespaced_name: str
):
    return db.execute(
        select(McpTool, McpServer)
        .join(McpServer, McpServer.id == McpTool.server_id)
        .where(
            McpServer.tenant_id == tenant_id,
            McpTool.namespaced_name == namespaced_name,
        )
    ).first()


def resolve_tool(db: Session, tenant_id: str, tool_name: str):
    from sqlalchemy import or_

    return db.execute(
        select(McpTool, McpServer)
        .join(McpServer, McpServer.id == McpTool.server_id)
        .where(
            McpServer.tenant_id == tenant_id,
            McpTool.enabled.is_(True),
            or_(
                McpTool.tool_name == tool_name,
                McpTool.namespaced_name == tool_name,
            ),
        )
        .order_by(McpServer.created_at, McpServer.id)
    ).first()


def list_tools(
    db: Session, tenant_id: str, server_id: str | None = None
) -> list[McpTool]:
    stmt = (
        select(McpTool)
        .join(McpServer, McpServer.id == McpTool.server_id)
        .where(McpServer.tenant_id == tenant_id)
    )
    if server_id:
        stmt = stmt.where(McpTool.server_id == server_id)
    return list(db.scalars(stmt))
