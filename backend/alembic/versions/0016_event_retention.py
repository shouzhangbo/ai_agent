"""execution pruned event sequence

Revision ID: 0016_event_retention
Revises: 0015_assistant_channels_connections
Create Date: 2026-12-16
"""
import sqlalchemy as sa
from alembic import op
from sqlalchemy import inspect

revision = "0016_event_retention"
down_revision = "0015_assistant_channels_connections"
branch_labels = None
depends_on = None


def upgrade() -> None:
    cols = {c["name"] for c in inspect(op.get_bind()).get_columns("executions")}
    if "events_pruned_seq" not in cols:
        op.add_column(
            "executions",
            sa.Column(
                "events_pruned_seq", sa.BigInteger(), nullable=False, server_default="0"
            ),
        )


def downgrade() -> None:
    cols = {c["name"] for c in inspect(op.get_bind()).get_columns("executions")}
    if "events_pruned_seq" in cols:
        op.drop_column("executions", "events_pruned_seq")
