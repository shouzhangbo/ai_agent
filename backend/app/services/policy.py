import fnmatch

from sqlalchemy.orm import Session

from app.repositories import agent_profiles as profile_repo
from app.repositories import executions as exec_repo

HIGH_RISK = {"high", "critical"}


def decide_tool_call(
    db: Session,
    tenant_id: str,
    execution_id: str,
    tool_name: str,
    risk: str = "medium",
    read_only: bool = False,
) -> dict:
    execution = exec_repo.get_execution(db, tenant_id, execution_id)
    allowlist = None
    if execution.agent_profile_id:
        profile = profile_repo.get_profile(
            db, tenant_id, execution.agent_profile_id
        )
        if profile is not None:
            allowlist = profile.tool_allowlist

    if allowlist and not any(
        tool_name == pattern or fnmatch.fnmatch(tool_name, pattern)
        for pattern in allowlist
    ):
        return {"decision": "deny", "reason": "tool_not_allowlisted"}
    if risk in HIGH_RISK:
        return {"decision": "approval", "reason": "high_risk"}
    if risk == "medium" and not read_only:
        return {"decision": "approval", "reason": "write_operation"}
    return {"decision": "allow", "reason": "low_risk"}
