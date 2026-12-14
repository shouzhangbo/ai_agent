"""tasks and task_dependencies

Revision ID: 0006_tasks
Revises: 0005_devices
Create Date: 2026-12-14
"""
from alembic import op

revision = "0006_tasks"
down_revision = "0005_devices"
branch_labels = None
depends_on = None

TABLES = ["task_dependencies", "tasks"]


def upgrade() -> None:
    import app.models  # noqa: F401
    from app.db import Base

    Base.metadata.create_all(bind=op.get_bind())


def downgrade() -> None:
    for table in TABLES:
        op.drop_table(table)
