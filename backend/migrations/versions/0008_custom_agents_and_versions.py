"""Add custom_agents and agent_versions tables for end-to-end agent management.

Revision ID: 0008
Revises: 0007
Create Date: 2026-11-26
"""

from alembic import op
import sqlalchemy as sa

revision = "0008"
down_revision = "0007"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "custom_agents",
        sa.Column("id", sa.String(length=64), nullable=False),
        sa.Column("name", sa.String(length=120), nullable=False),
        sa.Column("description", sa.Text(), nullable=False, server_default=""),
        sa.Column("organization", sa.String(length=32), nullable=False, server_default="qa"),
        sa.Column("role", sa.String(length=120), nullable=False, server_default=""),
        sa.Column("category", sa.String(length=32), nullable=False, server_default="testing"),
        sa.Column("provider", sa.String(length=50), nullable=True),
        sa.Column("model", sa.String(length=150), nullable=True),
        sa.Column("temperature", sa.Float(), nullable=False, server_default="0.2"),
        sa.Column("max_tokens", sa.Integer(), nullable=False, server_default="2048"),
        sa.Column("credential_ref", sa.String(length=120), nullable=True),
        sa.Column("purpose", sa.Text(), nullable=False, server_default=""),
        sa.Column("responsibilities", sa.JSON(), nullable=False),
        sa.Column("tasks", sa.JSON(), nullable=False),
        sa.Column("expected_outcomes", sa.JSON(), nullable=False),
        sa.Column("system_prompt", sa.Text(), nullable=False, server_default=""),
        sa.Column("assigned_tools", sa.JSON(), nullable=False),
        sa.Column("execution_scope", sa.String(length=32), nullable=False, server_default="read_only"),
        sa.Column("read_access", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("write_access", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("restrictions", sa.JSON(), nullable=False),
        sa.Column("requires_approval", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("input_schema_spec", sa.JSON(), nullable=False),
        sa.Column("output_schema_spec", sa.JSON(), nullable=False),
        sa.Column("timeout_s", sa.Float(), nullable=False, server_default="120.0"),
        sa.Column("max_retries", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("token_budget", sa.Integer(), nullable=False, server_default="8192"),
        sa.Column("max_concurrent_runs", sa.Integer(), nullable=False, server_default="2"),
        sa.Column("context_config", sa.JSON(), nullable=False),
        sa.Column("workflow_assignments", sa.JSON(), nullable=False),
        sa.Column("development_status", sa.String(length=32), nullable=False, server_default="In Development"),
        sa.Column("enabled", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("published", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("current_version", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("template_id", sa.String(length=64), nullable=True),
        sa.Column("created_by", sa.String(length=64), nullable=False),
        sa.Column("updated_by", sa.String(length=64), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(op.f("ix_custom_agents_organization"), "custom_agents", ["organization"], unique=False)

    op.create_table(
        "agent_versions",
        sa.Column("id", sa.String(length=32), nullable=False),
        sa.Column("agent_id", sa.String(length=64), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("snapshot", sa.JSON(), nullable=False),
        sa.Column("change_note", sa.String(length=300), nullable=False, server_default=""),
        sa.Column("created_by", sa.String(length=64), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("agent_id", "version", name="uq_agent_version"),
    )
    op.create_index(op.f("ix_agent_versions_agent_id"), "agent_versions", ["agent_id"], unique=False)
    op.create_index(op.f("ix_agent_versions_created_at"), "agent_versions", ["created_at"], unique=False)


def downgrade() -> None:
    op.drop_index(op.f("ix_agent_versions_created_at"), table_name="agent_versions")
    op.drop_index(op.f("ix_agent_versions_agent_id"), table_name="agent_versions")
    op.drop_table("agent_versions")
    op.drop_index(op.f("ix_custom_agents_organization"), table_name="custom_agents")
    op.drop_table("custom_agents")
