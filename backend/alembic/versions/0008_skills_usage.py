"""skills and usage_records

Revision ID: 0008_skills_usage
Revises: 0007_handoff
Create Date: 2026-12-14
"""
from alembic import op

revision = "0008_skills_usage"
down_revision = "0007_handoff"
branch_labels = None
depends_on = None

TABLES = ["usage_records", "skills"]


def upgrade() -> None:
    import app.models  # noqa: F401
    from app.db import Base

    Base.metadata.create_all(bind=op.get_bind())


def downgrade() -> None:
    for table in TABLES:
        op.drop_table(table)
