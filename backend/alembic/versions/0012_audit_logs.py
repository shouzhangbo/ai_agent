"""audit logs

Revision ID: 0012_audit_logs
Revises: 0011_skill_files
Create Date: 2026-12-14
"""
from alembic import op

revision = "0012_audit_logs"
down_revision = "0011_skill_files"
branch_labels = None
depends_on = None


def upgrade() -> None:
    import app.models  # noqa: F401
    from app.db import Base

    Base.metadata.create_all(bind=op.get_bind())


def downgrade() -> None:
    op.drop_table("audit_logs")
