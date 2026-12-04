"""Add test_runs.pause: a run that stopped for a sign-in or code and waits for the owner.

Revision ID: 0010
Revises: 0009
Create Date: 2026-12-02
"""

from alembic import op
import sqlalchemy as sa

revision = "0010"
down_revision = "0009"
branch_labels = None
depends_on = None


def upgrade() -> None:
    columns = {c["name"] for c in sa.inspect(op.get_bind()).get_columns("test_runs")}
    if "pause" not in columns:
        op.add_column("test_runs", sa.Column("pause", sa.JSON(), nullable=True))


def downgrade() -> None:
    op.drop_column("test_runs", "pause")
