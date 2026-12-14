"""memory items

Revision ID: 0010_memory_items
Revises: 0009_schedules
Create Date: 2026-12-14
"""
from alembic import op

revision = "0010_memory_items"
down_revision = "0009_schedules"
branch_labels = None
depends_on = None


def upgrade() -> None:
    import app.models  # noqa: F401
    from app.db import Base

    Base.metadata.create_all(bind=op.get_bind())


def downgrade() -> None:
    op.drop_table("memory_items")
