"""assistant_actions.source_event_id

Revision ID: 0003_assistant_action_source
Revises: 0002_assistant
Create Date: 2026-12-14
"""
import sqlalchemy as sa
from alembic import op
from sqlalchemy import inspect

revision = "0003_assistant_action_source"
down_revision = "0002_assistant"
branch_labels = None
depends_on = None


def _columns() -> set[str]:
    return {c["name"] for c in inspect(op.get_bind()).get_columns("assistant_actions")}


def upgrade() -> None:
    if "source_event_id" in _columns():
        return
    op.add_column(
        "assistant_actions",
        sa.Column("source_event_id", sa.String(36), nullable=True),
    )
    op.create_index(
        "ix_assistant_actions_source_event_id",
        "assistant_actions",
        ["source_event_id"],
    )


def downgrade() -> None:
    cols = _columns()
    if "source_event_id" not in cols:
        return
    op.drop_index("ix_assistant_actions_source_event_id", table_name="assistant_actions")
    op.drop_column("assistant_actions", "source_event_id")
