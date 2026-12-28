"""Add workflow drafts, graph data and immutable version records.

Revision ID: 20261224_0002
Revises: 20261224_0001
"""

import sqlalchemy as sa

from alembic import op

revision = "20261224_0002"
down_revision = "20261224_0001"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "workflows",
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True, nullable=False),
        sa.Column(
            "workspace_id",
            sa.Uuid(as_uuid=True),
            sa.ForeignKey("workspaces.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("created_by_id", sa.Uuid(as_uuid=True), sa.ForeignKey("users.id", ondelete="SET NULL")),
        sa.Column("name", sa.String(length=160), nullable=False),
        sa.Column("description", sa.String(length=2000), server_default="", nullable=False),
        sa.Column("status", sa.String(length=16), server_default="draft", nullable=False),
        sa.Column("revision", sa.Integer(), server_default="1", nullable=False),
        sa.Column("archived_at", sa.DateTime(timezone=True)),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.CheckConstraint(
            "status IN ('draft', 'published', 'archived')",
            name="ck_workflows_status",
        ),
    )
    op.create_index(
        "ix_workflows_workspace_status_updated",
        "workflows",
        ["workspace_id", "status", "updated_at"],
    )

    op.create_table(
        "workflow_versions",
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True, nullable=False),
        sa.Column(
            "workflow_id",
            sa.Uuid(as_uuid=True),
            sa.ForeignKey("workflows.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("version_number", sa.Integer(), nullable=False),
        sa.Column("status", sa.String(length=16), server_default="draft", nullable=False),
        sa.Column("revision", sa.Integer(), server_default="1", nullable=False),
        sa.Column("created_by_id", sa.Uuid(as_uuid=True), sa.ForeignKey("users.id", ondelete="SET NULL")),
        sa.Column("published_by_id", sa.Uuid(as_uuid=True), sa.ForeignKey("users.id", ondelete="SET NULL")),
        sa.Column("published_at", sa.DateTime(timezone=True)),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.UniqueConstraint("workflow_id", "version_number", name="uq_workflow_version_number"),
        sa.CheckConstraint(
            "status IN ('draft', 'published')",
            name="ck_workflow_versions_status",
        ),
        sa.CheckConstraint("version_number > 0", name="ck_workflow_versions_number"),
    )
    op.create_index(
        "ix_workflow_versions_workflow_status",
        "workflow_versions",
        ["workflow_id", "status"],
    )
    op.create_index(
        "uq_workflow_versions_one_draft",
        "workflow_versions",
        ["workflow_id"],
        unique=True,
        postgresql_where=sa.text("status = 'draft'"),
        sqlite_where=sa.text("status = 'draft'"),
    )

    op.create_table(
        "workflow_nodes",
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True, nullable=False),
        sa.Column(
            "version_id",
            sa.Uuid(as_uuid=True),
            sa.ForeignKey("workflow_versions.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("node_key", sa.String(length=100), nullable=False),
        sa.Column("node_type", sa.String(length=50), nullable=False),
        sa.Column("label", sa.String(length=120)),
        sa.Column("config", sa.JSON(), nullable=False),
        sa.Column("position_x", sa.Float(), server_default="0", nullable=False),
        sa.Column("position_y", sa.Float(), server_default="0", nullable=False),
    )
    op.create_index("ix_workflow_nodes_version_key", "workflow_nodes", ["version_id", "node_key"])
    op.create_index("ix_workflow_nodes_version_type", "workflow_nodes", ["version_id", "node_type"])

    op.create_table(
        "workflow_edges",
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True, nullable=False),
        sa.Column(
            "version_id",
            sa.Uuid(as_uuid=True),
            sa.ForeignKey("workflow_versions.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("edge_key", sa.String(length=100), nullable=False),
        sa.Column("source_node_key", sa.String(length=100), nullable=False),
        sa.Column("target_node_key", sa.String(length=100), nullable=False),
        sa.Column("source_handle", sa.String(length=100)),
        sa.Column("target_handle", sa.String(length=100)),
        sa.Column("label", sa.String(length=120)),
    )
    op.create_index(
        "ix_workflow_edges_version_source",
        "workflow_edges",
        ["version_id", "source_node_key"],
    )
    op.create_index(
        "ix_workflow_edges_version_target",
        "workflow_edges",
        ["version_id", "target_node_key"],
    )

    op.create_table(
        "workflow_variables",
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True, nullable=False),
        sa.Column(
            "version_id",
            sa.Uuid(as_uuid=True),
            sa.ForeignKey("workflow_versions.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("variable_key", sa.String(length=100), nullable=False),
        sa.Column("value_type", sa.String(length=16), nullable=False),
        sa.Column("value_json", sa.JSON()),
        sa.UniqueConstraint("version_id", "variable_key", name="uq_workflow_variable_key"),
    )
    op.create_index("ix_workflow_variables_version", "workflow_variables", ["version_id"])


def downgrade() -> None:
    op.drop_table("workflow_variables")
    op.drop_table("workflow_edges")
    op.drop_table("workflow_nodes")
    op.drop_index("uq_workflow_versions_one_draft", table_name="workflow_versions")
    op.drop_index("ix_workflow_versions_workflow_status", table_name="workflow_versions")
    op.drop_table("workflow_versions")
    op.drop_index("ix_workflows_workspace_status_updated", table_name="workflows")
    op.drop_table("workflows")
