"""enterprise multitenancy and controlled deployment operations

Revision ID: 0007
Revises: 0006
Create Date: 2026-11-26

Adds organizations, tenant foreign keys, and controlled deployments tables for PostgreSQL.
"""

from alembic import op
import sqlalchemy as sa

revision = '0007'
down_revision = '0006'
branch_labels = None
depends_on = None


def upgrade() -> None:
    # 1. Organizations table
    op.create_table(
        'organizations',
        sa.Column('id', sa.String(length=32), nullable=False),
        sa.Column('name', sa.String(length=120), nullable=False),
        sa.Column('slug', sa.String(length=60), nullable=False),
        sa.Column('plan_tier', sa.String(length=20), server_default='enterprise', nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint('id'),
    )
    op.create_index(op.f('ix_organizations_name'), 'organizations', ['name'], unique=True)
    op.create_index(op.f('ix_organizations_slug'), 'organizations', ['slug'], unique=True)

    # 2. Add tenant columns to users and products
    op.add_column('users', sa.Column('organization_id', sa.String(length=32), server_default='org_default', nullable=False))
    op.create_index(op.f('ix_users_organization_id'), 'users', ['organization_id'], unique=False)

    op.add_column('products', sa.Column('organization_id', sa.String(length=32), server_default='org_default', nullable=False))
    op.add_column('products', sa.Column('project_id', sa.String(length=32), nullable=True))
    op.create_index(op.f('ix_products_organization_id'), 'products', ['organization_id'], unique=False)
    op.create_index(op.f('ix_products_project_id'), 'products', ['project_id'], unique=False)

    # 3. Deployments table
    op.create_table(
        'deployments',
        sa.Column('id', sa.String(length=32), nullable=False),
        sa.Column('organization_id', sa.String(length=32), server_default='org_default', nullable=False),
        sa.Column('product_id', sa.String(length=32), nullable=False),
        sa.Column('assessment_id', sa.String(length=32), nullable=False),
        sa.Column('plan_id', sa.String(length=64), nullable=False),
        sa.Column('passport_id', sa.String(length=64), nullable=False),
        sa.Column('environment', sa.String(length=20), server_default='staging', nullable=False),
        sa.Column('strategy', sa.String(length=20), server_default='blue-green', nullable=False),
        sa.Column('status', sa.String(length=20), server_default='planning', nullable=False),
        sa.Column('version', sa.String(length=64), nullable=False),
        sa.Column('previous_version', sa.String(length=64), nullable=True),
        sa.Column('container_id', sa.String(length=64), nullable=True),
        sa.Column('port', sa.Integer(), nullable=True),
        sa.Column('started_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('completed_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('plan_json', sa.JSON(), nullable=True),
        sa.Column('approval_json', sa.JSON(), nullable=True),
        sa.Column('health_checks', sa.JSON(), nullable=True),
        sa.Column('rollback_json', sa.JSON(), nullable=True),
        sa.Column('evidence_manifest', sa.JSON(), nullable=True),
        sa.Column('logs', sa.JSON(), nullable=True),
        sa.Column('status_detail', sa.Text(), nullable=True),
        sa.ForeignKeyConstraint(['assessment_id'], ['assessments.id'], ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['product_id'], ['products.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id'),
    )
    op.create_index(op.f('ix_deployments_organization_id'), 'deployments', ['organization_id'], unique=False)
    op.create_index(op.f('ix_deployments_product_id'), 'deployments', ['product_id'], unique=False)
    op.create_index(op.f('ix_deployments_assessment_id'), 'deployments', ['assessment_id'], unique=False)
    op.create_index(op.f('ix_deployments_plan_id'), 'deployments', ['plan_id'], unique=False)
    op.create_index(op.f('ix_deployments_passport_id'), 'deployments', ['passport_id'], unique=False)
    op.create_index(op.f('ix_deployments_environment'), 'deployments', ['environment'], unique=False)
    op.create_index(op.f('ix_deployments_status'), 'deployments', ['status'], unique=False)


def downgrade() -> None:
    op.drop_table('deployments')
    op.drop_index(op.f('ix_products_project_id'), table_name='products')
    op.drop_index(op.f('ix_products_organization_id'), table_name='products')
    op.drop_column('products', 'project_id')
    op.drop_column('products', 'organization_id')
    op.drop_index(op.f('ix_users_organization_id'), table_name='users')
    op.drop_column('users', 'organization_id')
    op.drop_table('organizations')
