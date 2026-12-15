from fastapi import FastAPI
from fastapi.responses import JSONResponse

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
from app.config import settings
from app.observability import tracing
from app.observability.setup import configure_tracing
from app.security.rate_limit import check_rate_limit_async, rate_limit_key

# Device WebSocket/REST 由独立服务 device_gateway.app 提供（见 docker-compose）。
app = FastAPI(title="ai-agent-cloud", version="0.1.0")


@app.middleware("http")
async def rate_limit_middleware(request, call_next):
    if (
        settings.api_rate_limit_per_minute > 0
        and request.url.path.startswith("/v1/")
    ):
        allowed, retry_after = await check_rate_limit_async(
            rate_limit_key(request), settings.api_rate_limit_per_minute
        )
        if not allowed:
            return JSONResponse(
                status_code=429,
                content={"detail": "rate limit exceeded"},
                headers={"Retry-After": str(retry_after)},
            )
    with tracing.span(
        f"{request.method} {request.url.path}",
        {"http.method": request.method, "http.route": request.url.path},
    ):
        return await call_next(request)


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
configure_tracing(app)
