"""Product access, live URL approval, company sign-in, tamper-evident audit log.

Revision ID: 0012
Revises: 0011
Create Date: 2026-12-08
"""

from alembic import op
import sqlalchemy as sa

revision = "0012"
down_revision = "0011"
branch_labels = None
depends_on = None


def _columns() -> list[tuple[str, sa.Column]]:
    return [
        ("products", sa.Column("target_requested_by", sa.String(64), nullable=True)),
        ("products", sa.Column("restricted", sa.Boolean(), nullable=False, server_default=sa.text("false"))),
        ("users", sa.Column("sso_subject", sa.String(300), nullable=True)),
        ("audit_log", sa.Column("seq", sa.Integer(), nullable=True)),
        ("audit_log", sa.Column("prev_hash", sa.String(64), nullable=True)),
        ("audit_log", sa.Column("entry_hash", sa.String(64), nullable=True)),
        ("audit_log", sa.Column("key_id", sa.String(64), nullable=True)),
    ]


def upgrade() -> None:
    inspector = sa.inspect(op.get_bind())
    for table, column in _columns():
        if column.name not in {c["name"] for c in inspector.get_columns(table)}:
            op.add_column(table, column)
    if "uq_users_sso_subject" not in {i["name"] for i in inspector.get_indexes("users")}:
        op.create_index("uq_users_sso_subject", "users", ["sso_subject"], unique=True)
    existing = set(inspector.get_table_names())
    if "product_members" not in existing:
        op.create_table(
            "product_members",
            sa.Column("product_id", sa.String(32), sa.ForeignKey("products.id", ondelete="CASCADE"), primary_key=True),
            sa.Column("user_id", sa.String(32), sa.ForeignKey("users.id", ondelete="CASCADE"), primary_key=True),
        )
    if "audit_head" not in existing:
        op.create_table(
            "audit_head",
            sa.Column("id", sa.Integer(), primary_key=True, autoincrement=False),
            sa.Column("seq", sa.Integer(), nullable=False),
            sa.Column("entry_hash", sa.String(64), nullable=False),
        )
    if op.get_bind().execute(sa.text("select count(*) from audit_head")).scalar() == 0:
        op.execute(sa.text("insert into audit_head (id, seq, entry_hash) values (1, 0, :start)").bindparams(start="0" * 64))


def downgrade() -> None:
    op.drop_table("audit_head")
    op.drop_table("product_members")
    op.drop_index("uq_users_sso_subject", table_name="users")
    for table, column in _columns():
        op.drop_column(table, column.name)
