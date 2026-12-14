"""schedules and schedule_runs

Revision ID: 0009_schedules
Revises: 0008_skills_usage
Create Date: 2026-12-14
"""
from alembic import op

revision = "0009_schedules"
down_revision = "0008_skills_usage"
branch_labels = None
depends_on = None

TABLES = ["schedule_runs", "schedules"]


def upgrade() -> None:
    import app.models  # noqa: F401
    from app.db import Base

    Base.metadata.create_all(bind=op.get_bind())


def downgrade() -> None:
    for table in TABLES:
        op.drop_table(table)
