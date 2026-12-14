"""agent profiles

Revision ID: 0013_agent_profiles
Revises: 0012_audit_logs
Create Date: 2026-12-14
"""
from alembic import op

revision = "0013_agent_profiles"
down_revision = "0012_audit_logs"
branch_labels = None
depends_on = None


def upgrade() -> None:
    import app.models  # noqa: F401
    from app.db import Base

    Base.metadata.create_all(bind=op.get_bind())


def downgrade() -> None:
    op.drop_table("agent_profiles")
