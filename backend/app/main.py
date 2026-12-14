from fastapi import FastAPI

from app.api import (
    agent_profiles,
    assistant,
    audit,
    executions,
    handoff,
    health,
    mcp,
    schedules,
    skills,
    usage,
    webhooks,
    workspaces,
)

# Device WebSocket/REST 由独立服务 device_gateway.app 提供（见 docker-compose）。
app = FastAPI(title="ai-agent-cloud", version="0.1.0")
app.include_router(health.router)
app.include_router(executions.router)
app.include_router(assistant.router)
app.include_router(webhooks.router)
app.include_router(handoff.router)
app.include_router(skills.router)
app.include_router(usage.router)
app.include_router(schedules.router)
app.include_router(audit.router)
app.include_router(agent_profiles.router)
app.include_router(workspaces.router)
app.include_router(mcp.router)
