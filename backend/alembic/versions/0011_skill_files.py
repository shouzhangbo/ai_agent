"""skills.files_json

Revision ID: 0011_skill_files
Revises: 0010_memory_items
Create Date: 2026-12-14
"""
import sqlalchemy as sa
from alembic import op
from sqlalchemy import inspect

revision = "0011_skill_files"
down_revision = "0010_memory_items"
branch_labels = None
depends_on = None


def upgrade() -> None:
    cols = {c["name"] for c in inspect(op.get_bind()).get_columns("skills")}
    if "files_json" not in cols:
        op.add_column("skills", sa.Column("files_json", sa.JSON(), nullable=True))


def downgrade() -> None:
    cols = {c["name"] for c in inspect(op.get_bind()).get_columns("skills")}
    if "files_json" in cols:
        op.drop_column("skills", "files_json")
