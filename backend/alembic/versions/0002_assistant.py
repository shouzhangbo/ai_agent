"""assistant A0 tables

Revision ID: 0002_assistant
Revises: 0001_initial
Create Date: 2026-12-14
"""
from alembic import op

revision = "0002_assistant"
down_revision = "0001_initial"
branch_labels = None
depends_on = None

TABLES = [
    "assistant_preferences",
    "assistant_actions",
    "assistant_reminders",
    "assistant_commitments",
    "assistant_goals",
    "event_inbox",
]


def upgrade() -> None:
    # create_all is idempotent: creates only missing tables (A0 tables).
    import app.models  # noqa: F401
    from app.db import Base

    Base.metadata.create_all(bind=op.get_bind())


def downgrade() -> None:
    for table in TABLES:
        op.drop_table(table)
