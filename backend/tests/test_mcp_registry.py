import asyncio

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

import app.models  # noqa: F401
from app.db import Base
from app.models import McpTool
from app.repositories import mcp as mcp_repo
from app.services import mcp_registry


def make_session():
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    return sessionmaker(bind=engine, expire_on_commit=False)()


def tool(name="danger", schema=None):
    return {
        "name": name,
        "description": "d",
        "inputSchema": schema or {"type": "object"},
        "annotations": {"destructiveHint": True},
    }


def test_upsert_derives_risk_and_fingerprint():
    db = make_session()
    server = mcp_repo.create_server(db, "t1", "srv", "http://mcp")
    result = mcp_registry.upsert_discovered(db, "t1", server, [tool()])
    assert result == {"added": 1, "updated": 0, "drifted": 0}

    row = db.query(McpTool).first()
    assert row.risk_level == "high"
    assert row.namespaced_name == "srv.danger"
    assert len(row.fingerprint) == 64
    assert server.health == "healthy"


def test_upsert_detects_fingerprint_drift():
    db = make_session()
    server = mcp_repo.create_server(db, "t1", "srv", "http://mcp")
    mcp_registry.upsert_discovered(db, "t1", server, [tool()])
    result = mcp_registry.upsert_discovered(
        db, "t1", server, [tool(schema={"type": "object", "properties": {"x": {}}})]
    )
    assert result["updated"] == 1
    assert result["drifted"] == 1
    assert server.capabilities_json["drift"] == ["danger"]


def test_discovery_failure_marks_unhealthy(monkeypatch):
    db = make_session()
    server = mcp_repo.create_server(db, "t1", "srv", "http://mcp")

    async def boom(_server):
        raise RuntimeError("down")

    monkeypatch.setattr(mcp_registry, "discover_tools", boom)
    try:
        asyncio.run(mcp_registry.discover_and_upsert(db, "t1", server))
    except RuntimeError:
        pass
    assert server.health == "unhealthy"
    assert "down" in server.capabilities_json["lastError"]
