"""Persist workflow executions, node results, events and artifacts.

Revision ID: 20261224_0003
Revises: 20261224_0002
"""

import sqlalchemy as sa

from alembic import op

revision = "20261224_0003"
down_revision = "20261224_0002"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "workflow_executions",
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True, nullable=False),
        sa.Column(
            "workspace_id",
            sa.Uuid(as_uuid=True),
            sa.ForeignKey("workspaces.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "workflow_id",
            sa.Uuid(as_uuid=True),
            sa.ForeignKey("workflows.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "workflow_version_id",
            sa.Uuid(as_uuid=True),
            sa.ForeignKey("workflow_versions.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "requested_by_id",
            sa.Uuid(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
        ),
        sa.Column(
            "cancelled_by_id",
            sa.Uuid(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
        ),
        sa.Column("idempotency_key", sa.String(length=128), nullable=False),
        sa.Column("request_fingerprint", sa.String(length=64), nullable=False),
        sa.Column("trigger_type", sa.String(length=32), server_default="manual", nullable=False),
        sa.Column("status", sa.String(length=16), server_default="pending", nullable=False),
        sa.Column("input_json", sa.JSON(), nullable=False),
        sa.Column("output_json", sa.JSON()),
        sa.Column("error_category", sa.String(length=64)),
        sa.Column("error_message", sa.String(length=2000)),
        sa.Column("cancel_requested_at", sa.DateTime(timezone=True)),
        sa.Column("started_at", sa.DateTime(timezone=True)),
        sa.Column("completed_at", sa.DateTime(timezone=True)),
        sa.Column("duration_ms", sa.Integer()),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.CheckConstraint(
            "status IN ('pending', 'running', 'paused', 'succeeded', 'failed', 'cancelled')",
            name="ck_workflow_executions_status",
        ),
        sa.UniqueConstraint(
            "workspace_id",
            "requested_by_id",
            "idempotency_key",
            name="uq_execution_idempotency_actor",
        ),
    )
    op.create_index(
        "ix_workflow_executions_workspace_status_created",
        "workflow_executions",
        ["workspace_id", "status", "created_at"],
    )
    op.create_index(
        "ix_workflow_executions_workflow_created",
        "workflow_executions",
        ["workflow_id", "created_at"],
    )
    op.create_index(
        "ix_workflow_executions_version", "workflow_executions", ["workflow_version_id"]
    )

    op.create_table(
        "node_executions",
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True, nullable=False),
        sa.Column(
            "execution_id",
            sa.Uuid(as_uuid=True),
            sa.ForeignKey("workflow_executions.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "workflow_version_id",
            sa.Uuid(as_uuid=True),
            sa.ForeignKey("workflow_versions.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("node_key", sa.String(length=100), nullable=False),
        sa.Column("node_type", sa.String(length=50), nullable=False),
        sa.Column("status", sa.String(length=16), server_default="pending", nullable=False),
        sa.Column("attempt_number", sa.Integer(), server_default="1", nullable=False),
        sa.Column("input_json", sa.JSON()),
        sa.Column("output_json", sa.JSON()),
        sa.Column("error_category", sa.String(length=64)),
        sa.Column("error_message", sa.String(length=2000)),
        sa.Column("started_at", sa.DateTime(timezone=True)),
        sa.Column("completed_at", sa.DateTime(timezone=True)),
        sa.Column("duration_ms", sa.Integer()),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.CheckConstraint(
            "status IN ('pending', 'ready', 'running', 'succeeded', 'failed', 'skipped', 'cancelled')",
            name="ck_node_executions_status",
        ),
        sa.CheckConstraint("attempt_number >= 1", name="ck_node_executions_attempt"),
        sa.UniqueConstraint(
            "execution_id",
            "node_key",
            "attempt_number",
            name="uq_node_execution_attempt",
        ),
    )
    op.create_index(
        "ix_node_executions_execution_status", "node_executions", ["execution_id", "status"]
    )

    op.create_table(
        "execution_events",
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True, nullable=False),
        sa.Column(
            "execution_id",
            sa.Uuid(as_uuid=True),
            sa.ForeignKey("workflow_executions.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "workspace_id",
            sa.Uuid(as_uuid=True),
            sa.ForeignKey("workspaces.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "node_execution_id",
            sa.Uuid(as_uuid=True),
            sa.ForeignKey("node_executions.id", ondelete="SET NULL"),
        ),
        sa.Column("node_key", sa.String(length=100)),
        sa.Column("event_type", sa.String(length=64), nullable=False),
        sa.Column("status", sa.String(length=16)),
        sa.Column("message", sa.String(length=1000), nullable=False),
        sa.Column("metadata_json", sa.JSON(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    )
    op.create_index(
        "ix_execution_events_execution_created", "execution_events", ["execution_id", "created_at"]
    )
    op.create_index(
        "ix_execution_events_workspace_created", "execution_events", ["workspace_id", "created_at"]
    )

    op.create_table(
        "execution_artifacts",
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True, nullable=False),
        sa.Column(
            "execution_id",
            sa.Uuid(as_uuid=True),
            sa.ForeignKey("workflow_executions.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "workspace_id",
            sa.Uuid(as_uuid=True),
            sa.ForeignKey("workspaces.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "node_execution_id",
            sa.Uuid(as_uuid=True),
            sa.ForeignKey("node_executions.id", ondelete="SET NULL"),
        ),
        sa.Column("name", sa.String(length=160), nullable=False),
        sa.Column("content_type", sa.String(length=120), nullable=False),
        sa.Column("data_json", sa.JSON(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.UniqueConstraint("execution_id", "name", name="uq_execution_artifact_name"),
    )
    op.create_index(
        "ix_execution_artifacts_workspace_created",
        "execution_artifacts",
        ["workspace_id", "created_at"],
    )


def downgrade() -> None:
    op.drop_index("ix_execution_artifacts_workspace_created", table_name="execution_artifacts")
    op.drop_table("execution_artifacts")
    op.drop_index("ix_execution_events_workspace_created", table_name="execution_events")
    op.drop_index("ix_execution_events_execution_created", table_name="execution_events")
    op.drop_table("execution_events")
    op.drop_index("ix_node_executions_execution_status", table_name="node_executions")
    op.drop_table("node_executions")
    op.drop_index("ix_workflow_executions_version", table_name="workflow_executions")
    op.drop_index("ix_workflow_executions_workflow_created", table_name="workflow_executions")
    op.drop_index(
        "ix_workflow_executions_workspace_status_created",
        table_name="workflow_executions",
    )
    op.drop_table("workflow_executions")
