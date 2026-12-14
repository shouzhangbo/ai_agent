"""assistant_reminders delivery columns

Revision ID: 0004_assistant_reminder_delivery
Revises: 0003_assistant_action_source
Create Date: 2026-12-14
"""
import sqlalchemy as sa
from alembic import op
from sqlalchemy import inspect

revision = "0004_assistant_reminder_delivery"
down_revision = "0003_assistant_action_source"
branch_labels = None
depends_on = None

COLUMNS = {
    "sent_at": sa.DateTime(),
    "attempts": sa.Integer(),
    "last_error": sa.String(1024),
}


def _columns() -> set[str]:
    return {c["name"] for c in inspect(op.get_bind()).get_columns("assistant_reminders")}


def upgrade() -> None:
    cols = _columns()
    for name, type_ in COLUMNS.items():
        if name not in cols:
            op.add_column(
                "assistant_reminders",
                sa.Column(name, type_, nullable=name != "attempts"),
            )
    if "attempts" not in cols:
        op.execute("UPDATE assistant_reminders SET attempts = 0 WHERE attempts IS NULL")


def downgrade() -> None:
    cols = _columns()
    for name in COLUMNS:
        if name in cols:
            op.drop_column("assistant_reminders", name)
