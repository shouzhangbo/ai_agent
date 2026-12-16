from sqlalchemy.orm import Session

from app.repositories import agent_profiles as profile_repo
from app.repositories import executions as exec_repo
from app.repositories import skills as skills_repo
from app.services import context as context_service
from app.services import memory
from app.services import tool_catalog
from app.services.skills import select_skill_blocks

DEFAULT_SYSTEM = "你是云端 Agent，请根据目标自主使用工具完成任务。"
DEFAULT_WINDOW = 128000
SKILL_BUDGET_CHARS = 12000


def assemble_agent_context(
    db: Session,
    tenant_id: str,
    execution_id: str,
    agent_profile_id: str | None = None,
) -> dict:
    execution = exec_repo.get_execution(db, tenant_id, execution_id)

    profile = None
    profile_id = agent_profile_id or execution.agent_profile_id
    if profile_id:
        profile = profile_repo.get_profile(db, tenant_id, profile_id)
    system = (profile.system_prompt if profile else None) or DEFAULT_SYSTEM

    principal_id = execution.created_by or "assistant"
    memory_blocks = [
        f"{item.key}: {item.value_json}"
        for item in memory.list_active(db, tenant_id, principal_id)
    ]

    skill_dicts = [
        {
            "id": skill.id,
            "name": skill.name,
            "body": skill.body,
            "content_hash": skill.content_hash,
            "enabled": skill.enabled,
        }
        for skill in skills_repo.list_skills(db, tenant_id)
        if skill.enabled
    ]
    skill_blocks, injected, skipped = select_skill_blocks(
        skill_dicts, SKILL_BUDGET_CHARS
    )

    tools = tool_catalog.build_tool_catalog(db, tenant_id, execution, profile)
    specs = tool_catalog.tool_specs(tools)
    window = int(
        ((profile.model_config if profile else None) or {}).get("context_window")
        or DEFAULT_WINDOW
    )
    assembled = context_service.build_context(
        system=system,
        history=[],
        memory_blocks=memory_blocks,
        skill_blocks=skill_blocks,
        tool_schema_chars=tool_catalog.schema_chars(tools),
        window=window,
    )
    return {
        "system": assembled["system"],
        "context_blocks": assembled["memory"] + assembled["skills"],
        "model_settings": (profile.model_config if profile else None) or {},
        "budget": (profile.budget_json if profile else None) or {},
        "agent_profile_id": profile.id if profile else None,
        "skills_injected": injected,
        "skills_skipped": skipped,
        "dropped": assembled["dropped"],
        "tools": tools,
        "tool_specs": specs,
    }
