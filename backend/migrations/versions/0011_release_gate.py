"""Release gate: digests, approvals, risk exceptions, pentest engagements, CI tokens.

Revision ID: 0011
Revises: 0010
Create Date: 2026-12-08
"""

from alembic import op
import sqlalchemy as sa

revision = "0011"
down_revision = "0010"
branch_labels = None
depends_on = None

_COLUMNS = (("products", "source_digest"), ("sandboxes", "image_digest"), ("test_runs", "source_digest"), ("test_runs", "artifact_digest"))
_TABLES = ("api_tokens", "release_approvals", "risk_exceptions", "pentest_engagements")


def upgrade() -> None:
    inspector = sa.inspect(op.get_bind())
    for table, column in _COLUMNS:
        if column not in {c["name"] for c in inspector.get_columns(table)}:
            op.add_column(table, sa.Column(column, sa.String(64), nullable=True))
    existing = set(inspector.get_table_names())
    time = sa.DateTime(timezone=True)
    if "api_tokens" not in existing:
        op.create_table(
            "api_tokens",
            sa.Column("id", sa.String(32), primary_key=True),
            sa.Column("user_id", sa.String(32), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True),
            sa.Column("name", sa.String(80), nullable=False),
            sa.Column("token_hash", sa.String(64), nullable=False, unique=True),
            sa.Column("expires_at", time, nullable=False),
            sa.Column("revoked_at", time, nullable=True),
            sa.Column("created_at", time, nullable=False),
        )
    if "release_approvals" not in existing:
        op.create_table(
            "release_approvals",
            sa.Column("id", sa.String(32), primary_key=True),
            sa.Column("assessment_id", sa.String(32), sa.ForeignKey("assessments.id", ondelete="CASCADE"), nullable=False, index=True),
            sa.Column("approver_id", sa.String(64), nullable=False),
            sa.Column("decision", sa.String(10), nullable=False),
            sa.Column("comment", sa.Text(), nullable=False),
            sa.Column("binding_hash", sa.String(64), nullable=False),
            sa.Column("created_at", time, nullable=False),
        )
    if "risk_exceptions" not in existing:
        op.create_table(
            "risk_exceptions",
            sa.Column("id", sa.String(32), primary_key=True),
            sa.Column("product_id", sa.String(32), sa.ForeignKey("products.id", ondelete="CASCADE"), nullable=False, index=True),
            sa.Column("fingerprint", sa.String(64), nullable=False),
            sa.Column("rationale", sa.Text(), nullable=False),
            sa.Column("compensating_control", sa.Text(), nullable=False),
            sa.Column("status", sa.String(10), nullable=False),
            sa.Column("requested_by", sa.String(64), nullable=False),
            sa.Column("approved_by", sa.String(64), nullable=True),
            sa.Column("expires_at", time, nullable=False),
            sa.Column("created_at", time, nullable=False),
        )
    if "pentest_engagements" not in existing:
        op.create_table(
            "pentest_engagements",
            sa.Column("id", sa.String(32), primary_key=True),
            sa.Column("product_id", sa.String(32), sa.ForeignKey("products.id", ondelete="CASCADE"), nullable=False, index=True),
            sa.Column("target_url", sa.String(500), nullable=False),
            sa.Column("starts_at", time, nullable=False),
            sa.Column("ends_at", time, nullable=False),
            sa.Column("status", sa.String(10), nullable=False),
            sa.Column("requested_by", sa.String(64), nullable=False),
            sa.Column("approved_by", sa.String(64), nullable=True),
            sa.Column("created_at", time, nullable=False),
        )


def downgrade() -> None:
    for table in _TABLES:
        op.drop_table(table)
    for table, column in _COLUMNS:
        op.drop_column(table, column)
