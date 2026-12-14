"""execution host fields and handoffs

Revision ID: 0007_handoff
Revises: 0006_tasks
Create Date: 2026-12-14
"""
import sqlalchemy as sa
from alembic import op
from sqlalchemy import inspect

revision = "0007_handoff"
down_revision = "0006_tasks"
branch_labels = None
depends_on = None

EXEC_COLUMNS = {
    "host_type": sa.String(16),
    "host_device_id": sa.String(64),
    "host_epoch": sa.Integer(),
    "suspended_at": sa.DateTime(),
}


def _exec_columns() -> set[str]:
    return {c["name"] for c in inspect(op.get_bind()).get_columns("executions")}


def upgrade() -> None:
    cols = _exec_columns()
    for name, type_ in EXEC_COLUMNS.items():
        if name not in cols:
            op.add_column("executions", sa.Column(name, type_, nullable=True))
    if "host_epoch" not in cols:
        op.execute("UPDATE executions SET host_epoch = 1 WHERE host_epoch IS NULL")
    if "host_type" not in cols:
        op.execute("UPDATE executions SET host_type = 'cloud' WHERE host_type IS NULL")

    if not inspect(op.get_bind()).has_table("handoffs"):
        from app.models import Handoff

        Handoff.__table__.create(bind=op.get_bind(), checkfirst=True)


def downgrade() -> None:
    if inspect(op.get_bind()).has_table("handoffs"):
        op.drop_table("handoffs")
    cols = _exec_columns()
    for name in EXEC_COLUMNS:
        if name in cols:
            op.drop_column("executions", name)
