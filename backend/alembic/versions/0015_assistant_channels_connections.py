"""assistant notification channels, connections, channel config

Revision ID: 0015_assistant_channels_connections
Revises: 0014_execution_created_by
Create Date: 2026-12-16
"""
import sqlalchemy as sa
from alembic import op
from sqlalchemy import inspect

revision = "0015_assistant_channels_connections"
down_revision = "0014_execution_created_by"
branch_labels = None
depends_on = None


def upgrade() -> None:
    bind = op.get_bind()
    inspector = inspect(bind)

    pref_cols = {c["name"] for c in inspector.get_columns("assistant_preferences")}
    if "channel_config_json" not in pref_cols:
        op.add_column(
            "assistant_preferences",
            sa.Column("channel_config_json", sa.JSON(), nullable=True),
        )

    if not inspector.has_table("assistant_notifications"):
        op.create_table(
            "assistant_notifications",
            sa.Column("id", sa.String(36), primary_key=True),
            sa.Column("tenant_id", sa.String(36), nullable=False),
            sa.Column("principal_id", sa.String(64), nullable=True),
            sa.Column("source_kind", sa.String(64), nullable=True),
            sa.Column("source_id", sa.String(64), nullable=True),
            sa.Column("title", sa.String(200), nullable=False),
            sa.Column("body", sa.Text(), nullable=False),
            sa.Column("priority", sa.String(16), nullable=False),
            sa.Column("channel", sa.String(64), nullable=False),
            sa.Column("status", sa.String(16), nullable=False),
            sa.Column("attempts", sa.Integer(), nullable=False),
            sa.Column("last_error", sa.String(1024), nullable=True),
            sa.Column("dedupe_key", sa.String(255), nullable=True),
            sa.Column("payload_json", sa.JSON(), nullable=True),
            sa.Column("delivered_at", sa.DateTime(), nullable=True),
            sa.Column("read_at", sa.DateTime(), nullable=True),
            sa.Column("created_at", sa.DateTime(), nullable=False),
        )
        op.create_index(
            "ix_assistant_notifications_tenant_id",
            "assistant_notifications",
            ["tenant_id"],
        )
        op.create_index(
            "idx_assistant_notif_tenant_created",
            "assistant_notifications",
            ["tenant_id", "created_at"],
        )
        op.create_index(
            "idx_assistant_notif_dedupe",
            "assistant_notifications",
            ["tenant_id", "dedupe_key", "channel"],
        )

    if not inspector.has_table("capability_connections"):
        op.create_table(
            "capability_connections",
            sa.Column("id", sa.String(36), primary_key=True),
            sa.Column("tenant_id", sa.String(36), nullable=False),
            sa.Column("principal_id", sa.String(64), nullable=False),
            sa.Column("kind", sa.String(16), nullable=False),
            sa.Column("provider", sa.String(64), nullable=False),
            sa.Column("name", sa.String(100), nullable=False),
            sa.Column("auth_type", sa.String(32), nullable=False),
            sa.Column("secret_ref", sa.String(255), nullable=True),
            sa.Column("config_json", sa.JSON(), nullable=True),
            sa.Column("scopes_json", sa.JSON(), nullable=True),
            sa.Column("enabled", sa.Boolean(), nullable=False),
            sa.Column("status", sa.String(16), nullable=False),
            sa.Column("cursor", sa.String(255), nullable=True),
            sa.Column("last_sync_at", sa.DateTime(), nullable=True),
            sa.Column("last_error", sa.String(1024), nullable=True),
            sa.Column("created_at", sa.DateTime(), nullable=False),
            sa.Column("updated_at", sa.DateTime(), nullable=False),
            sa.UniqueConstraint(
                "tenant_id",
                "principal_id",
                "kind",
                "provider",
                "name",
                name="uk_capability_connection",
            ),
        )
        op.create_index(
            "ix_capability_connections_tenant_id",
            "capability_connections",
            ["tenant_id"],
        )
        op.create_index(
            "ix_capability_connections_principal_id",
            "capability_connections",
            ["principal_id"],
        )


def downgrade() -> None:
    bind = op.get_bind()
    inspector = inspect(bind)
    if inspector.has_table("capability_connections"):
        op.drop_table("capability_connections")
    if inspector.has_table("assistant_notifications"):
        op.drop_table("assistant_notifications")
    pref_cols = {c["name"] for c in inspector.get_columns("assistant_preferences")}
    if "channel_config_json" in pref_cols:
        op.drop_column("assistant_preferences", "channel_config_json")
