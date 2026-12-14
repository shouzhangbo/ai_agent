"""executions.created_by

Revision ID: 0014_execution_created_by
Revises: 0013_agent_profiles
Create Date: 2026-12-14
"""
import sqlalchemy as sa
from alembic import op
from sqlalchemy import inspect

revision = "0014_execution_created_by"
down_revision = "0013_agent_profiles"
branch_labels = None
depends_on = None


def upgrade() -> None:
    cols = {c["name"] for c in inspect(op.get_bind()).get_columns("executions")}
    if "created_by" not in cols:
        op.add_column(
            "executions", sa.Column("created_by", sa.String(36), nullable=True)
        )


def downgrade() -> None:
    cols = {c["name"] for c in inspect(op.get_bind()).get_columns("executions")}
    if "created_by" in cols:
        op.drop_column("executions", "created_by")
