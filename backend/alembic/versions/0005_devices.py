"""devices, device_tools, local_invocations

Revision ID: 0005_devices
Revises: 0004_assistant_reminder_delivery
Create Date: 2026-12-14
"""
from alembic import op

revision = "0005_devices"
down_revision = "0004_assistant_reminder_delivery"
branch_labels = None
depends_on = None

TABLES = ["local_invocations", "device_tools", "devices"]


def upgrade() -> None:
    import app.models  # noqa: F401
    from app.db import Base

    Base.metadata.create_all(bind=op.get_bind())


def downgrade() -> None:
    for table in TABLES:
        op.drop_table(table)
