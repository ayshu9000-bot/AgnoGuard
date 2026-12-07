"""one global configuration per agent

Revision ID: 0005
Revises: 0004
Create Date: 2026-11-24
"""

import sqlalchemy as sa
from alembic import op

revision = "0005"
down_revision = "0004"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Two global rows for one agent could only come from two saves at the same moment, and the runtime
    # could only ever use one of them. Keep the newest (the one a person last saved) of each such pair.
    op.execute(
        """
        DELETE FROM agent_configs
        WHERE product_id IS NULL AND id NOT IN (
            SELECT DISTINCT ON (agent_id) id FROM agent_configs WHERE product_id IS NULL ORDER BY agent_id, updated_at DESC, id DESC
        )
        """
        if op.get_bind().dialect.name == "postgresql"
        else """
        DELETE FROM agent_configs
        WHERE product_id IS NULL AND id NOT IN (
            SELECT id FROM (SELECT id, ROW_NUMBER() OVER (PARTITION BY agent_id ORDER BY updated_at DESC, id DESC) AS n
                            FROM agent_configs WHERE product_id IS NULL) WHERE n = 1
        )
        """
    )
    op.create_index(
        "uq_agent_config_global", "agent_configs", ["agent_id"], unique=True,
        postgresql_where=sa.text("product_id IS NULL"), sqlite_where=sa.text("product_id IS NULL"),
    )  # fmt: skip


def downgrade() -> None:
    op.drop_index("uq_agent_config_global", table_name="agent_configs")
