import uuid
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import AgentProfile


def create_profile(
    db: Session,
    tenant_id: str,
    name: str,
    description: str | None = None,
    system_prompt: str | None = None,
    model_config: dict[str, Any] | None = None,
    tool_allowlist: list[str] | None = None,
    budget: dict[str, Any] | None = None,
) -> AgentProfile:
    profile = AgentProfile(
        id=str(uuid.uuid4()),
        tenant_id=tenant_id,
        name=name,
        description=description,
        system_prompt=system_prompt,
        model_config=model_config,
        tool_allowlist=tool_allowlist,
        budget_json=budget,
    )
    db.add(profile)
    db.commit()
    db.refresh(profile)
    return profile


def list_profiles(db: Session, tenant_id: str) -> list[AgentProfile]:
    return list(
        db.scalars(
            select(AgentProfile)
            .where(AgentProfile.tenant_id == tenant_id)
            .order_by(AgentProfile.name)
        )
    )


def get_profile(
    db: Session, tenant_id: str, profile_id: str
) -> AgentProfile | None:
    return db.scalar(
        select(AgentProfile).where(
            AgentProfile.tenant_id == tenant_id, AgentProfile.id == profile_id
        )
    )


def update_profile(
    db: Session, tenant_id: str, profile_id: str, **fields
) -> AgentProfile | None:
    profile = get_profile(db, tenant_id, profile_id)
    if profile is None:
        return None
    mapping = {
        "name": "name",
        "description": "description",
        "system_prompt": "system_prompt",
        "model_settings": "model_config",
        "tool_allowlist": "tool_allowlist",
        "budget": "budget_json",
    }
    for key, column in mapping.items():
        value = fields.get(key)
        if value is not None:
            setattr(profile, column, value)
    db.commit()
    db.refresh(profile)
    return profile
