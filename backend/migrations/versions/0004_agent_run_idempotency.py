"""one idempotency key, one run per person and agent

Revision ID: 0004
Revises: 0003
Create Date: 2026-11-24
"""

from alembic import op

revision = "0004"
down_revision = "0003"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("agent_runs") as batch:
        batch.create_unique_constraint("uq_agent_run_idempotency", ["owner_id", "agent_id", "idempotency_key"])


def downgrade() -> None:
    with op.batch_alter_table("agent_runs") as batch:
        batch.drop_constraint("uq_agent_run_idempotency", type_="unique")
