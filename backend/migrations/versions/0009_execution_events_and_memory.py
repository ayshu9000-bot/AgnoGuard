"""Add execution_events and project_memory_documents tables.

Revision ID: 0009
Revises: 0008
Create Date: 2026-11-30
"""

from alembic import op
import sqlalchemy as sa

revision = "0009"
down_revision = "0008"
branch_labels = None
depends_on = None


def upgrade() -> None:
    bind = op.get_bind()
    existing = set(sa.inspect(bind).get_table_names())

    if "execution_events" not in existing:
        op.create_table(
            "execution_events",
            sa.Column("id", sa.String(length=32), nullable=False),
            sa.Column("seq", sa.Integer(), nullable=False),
            sa.Column("assessment_id", sa.String(length=32), nullable=False),
            sa.Column("workflow_run_id", sa.String(length=32), nullable=True),
            sa.Column("task_id", sa.String(length=64), nullable=True),
            sa.Column("agent_id", sa.String(length=64), nullable=True),
            sa.Column("organization", sa.String(length=32), nullable=True),
            sa.Column("event_type", sa.String(length=64), nullable=False),
            sa.Column("status", sa.String(length=32), nullable=False, server_default="info"),
            sa.Column("severity", sa.String(length=16), nullable=False, server_default="info"),
            sa.Column("duration_ms", sa.Integer(), nullable=True),
            sa.Column("correlation_id", sa.String(length=64), nullable=True),
            sa.Column("evidence_ref", sa.String(length=128), nullable=True),
            sa.Column("details", sa.JSON(), nullable=False),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.ForeignKeyConstraint(["assessment_id"], ["assessments.id"], ondelete="CASCADE"),
            sa.PrimaryKeyConstraint("id"),
            sa.UniqueConstraint("assessment_id", "seq", name="uq_execution_event_seq"),
        )
        op.create_index("ix_execution_events_seq", "execution_events", ["seq"])
        op.create_index("ix_execution_events_assessment_id", "execution_events", ["assessment_id"])
        op.create_index("ix_execution_events_workflow_run_id", "execution_events", ["workflow_run_id"])
        op.create_index("ix_execution_events_event_type", "execution_events", ["event_type"])
        op.create_index("ix_execution_events_created_at", "execution_events", ["created_at"])

    if "project_memory_documents" not in existing:
        op.create_table(
            "project_memory_documents",
            sa.Column("id", sa.String(length=32), nullable=False),
            sa.Column("organization_id", sa.String(length=32), nullable=False),
            sa.Column("project_id", sa.String(length=32), nullable=False),
            sa.Column("doc_type", sa.String(length=40), nullable=False),
            sa.Column("title", sa.String(length=200), nullable=False),
            sa.Column("content", sa.Text(), nullable=False),
            sa.Column("content_hash", sa.String(length=64), nullable=False),
            sa.Column("source_ref", sa.String(length=255), nullable=True),
            sa.Column("embedding_vector", sa.JSON(), nullable=True),
            sa.Column("embedding_model", sa.String(length=80), nullable=False, server_default="text-embedding-3-small"),
            sa.Column("embedding_version", sa.String(length=20), nullable=False, server_default="1.0"),
            sa.Column("metadata_json", sa.JSON(), nullable=False),
            sa.Column("created_by", sa.String(length=64), nullable=False, server_default="system"),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
            sa.PrimaryKeyConstraint("id"),
        )
        op.create_index("ix_project_memory_documents_organization_id", "project_memory_documents", ["organization_id"])
        op.create_index("ix_project_memory_documents_project_id", "project_memory_documents", ["project_id"])
        op.create_index("ix_project_memory_documents_doc_type", "project_memory_documents", ["doc_type"])
        op.create_index("ix_project_memory_documents_content_hash", "project_memory_documents", ["content_hash"])
        op.create_index("ix_project_memory_documents_source_ref", "project_memory_documents", ["source_ref"])
        op.create_index("ix_project_memory_documents_created_at", "project_memory_documents", ["created_at"])
        op.create_index("ix_proj_mem_tenant_proj", "project_memory_documents", ["organization_id", "project_id"])
        op.create_index("ix_proj_mem_type_hash", "project_memory_documents", ["project_id", "doc_type", "content_hash"])


def downgrade() -> None:
    op.drop_table("project_memory_documents")
    op.drop_table("execution_events")
