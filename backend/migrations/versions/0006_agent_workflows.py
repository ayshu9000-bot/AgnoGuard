"""agent workflow orchestration + langgraph checkpoint tables

Revision ID: 0006
Revises: 0005
Create Date: 2026-11-25

PostgreSQL only (SQLite builds its schema from the models). The checkpoint tables use the
exact final shape langgraph-checkpoint-postgres 3.2.1 expects (see
langgraph/checkpoint/postgres/base.py MIGRATIONS, through index 9: task_path included,
checkpoint_blobs.blob nullable). checkpoint_migrations is seeded at v=9 so a later
PostgresSaver.setup() call is a no-op.
"""

from alembic import op
import sqlalchemy as sa

revision = '0006'
down_revision = '0005'
branch_labels = None
depends_on = None


def upgrade() -> None:
    # 1. assessments.workflow_engine — per-assessment opt-in; legacy stays the default.
    op.add_column('assessments', sa.Column('workflow_engine', sa.String(length=10), server_default='legacy', nullable=False))

    # 2. agent_workflow_runs — control-plane record; the checkpointer's thread_id is `id`.
    op.create_table(
        'agent_workflow_runs',
        sa.Column('id', sa.String(length=32), nullable=False),
        sa.Column('assessment_id', sa.String(length=32), nullable=False),
        sa.Column('product_id', sa.String(length=32), nullable=False),
        sa.Column('mode', sa.String(length=10), nullable=False, server_default='shadow'),
        sa.Column('status', sa.String(length=20), nullable=False, server_default='queued'),
        sa.Column('awaiting', sa.String(length=20), nullable=True),
        sa.Column('awaiting_ref', sa.String(length=32), nullable=True),
        sa.Column('iterations', sa.Integer(), nullable=False, server_default='0'),
        sa.Column('state_summary', sa.JSON(), nullable=True),
        sa.Column('job_id', sa.String(length=32), nullable=True),
        sa.Column('owner_id', sa.String(length=64), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('finished_at', sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(['assessment_id'], ['assessments.id'], ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['job_id'], ['jobs.id'], ondelete='SET NULL'),
        sa.ForeignKeyConstraint(['product_id'], ['products.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id'),
    )
    op.create_index(op.f('ix_agent_workflow_runs_assessment_id'), 'agent_workflow_runs', ['assessment_id'], unique=False)
    op.create_index(op.f('ix_agent_workflow_runs_created_at'), 'agent_workflow_runs', ['created_at'], unique=False)
    op.create_index(op.f('ix_agent_workflow_runs_job_id'), 'agent_workflow_runs', ['job_id'], unique=False)
    op.create_index(op.f('ix_agent_workflow_runs_product_id'), 'agent_workflow_runs', ['product_id'], unique=False)
    op.create_index(op.f('ix_agent_workflow_runs_status'), 'agent_workflow_runs', ['status'], unique=False)

    # 3. workflow_approvals — one exact sensitive action, bound by params_hash, expiring, single use.
    op.create_table(
        'workflow_approvals',
        sa.Column('id', sa.String(length=32), nullable=False),
        sa.Column('workflow_run_id', sa.String(length=32), nullable=False),
        sa.Column('assessment_id', sa.String(length=32), nullable=False),
        sa.Column('action', sa.String(length=50), nullable=False),
        sa.Column('subject', sa.JSON(), nullable=False),
        sa.Column('params_hash', sa.String(length=64), nullable=False),
        sa.Column('decision', sa.String(length=10), nullable=False, server_default='pending'),
        sa.Column('decided_by', sa.String(length=64), nullable=True),
        sa.Column('decided_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('expires_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(['assessment_id'], ['assessments.id'], ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['workflow_run_id'], ['agent_workflow_runs.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('workflow_run_id', 'action', 'params_hash', name='uq_workflow_approval_request'),
    )
    op.create_index(op.f('ix_workflow_approvals_assessment_id'), 'workflow_approvals', ['assessment_id'], unique=False)
    op.create_index(op.f('ix_workflow_approvals_decision'), 'workflow_approvals', ['decision'], unique=False)
    op.create_index(op.f('ix_workflow_approvals_params_hash'), 'workflow_approvals', ['params_hash'], unique=False)
    op.create_index(op.f('ix_workflow_approvals_workflow_run_id'), 'workflow_approvals', ['workflow_run_id'], unique=False)

    # 4. workflow_approval_events — append-only audit; rows are never updated or deleted.
    op.create_table(
        'workflow_approval_events',
        sa.Column('id', sa.String(length=32), nullable=False),
        sa.Column('approval_id', sa.String(length=32), nullable=False),
        sa.Column('workflow_run_id', sa.String(length=32), nullable=False),
        sa.Column('event', sa.String(length=10), nullable=False),
        sa.Column('actor_id', sa.String(length=64), nullable=True),
        sa.Column('detail', sa.JSON(), nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(['approval_id'], ['workflow_approvals.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id'),
    )
    op.create_index(op.f('ix_workflow_approval_events_approval_id'), 'workflow_approval_events', ['approval_id'], unique=False)
    op.create_index(op.f('ix_workflow_approval_events_created_at'), 'workflow_approval_events', ['created_at'], unique=False)
    op.create_index(op.f('ix_workflow_approval_events_workflow_run_id'), 'workflow_approval_events', ['workflow_run_id'], unique=False)

    # 5. LangGraph checkpoint tables — final schema of langgraph-checkpoint-postgres 3.2.1.
    op.execute("CREATE TABLE IF NOT EXISTS checkpoint_migrations (v INTEGER PRIMARY KEY);")
    op.execute("""CREATE TABLE IF NOT EXISTS checkpoints (
        thread_id TEXT NOT NULL,
        checkpoint_ns TEXT NOT NULL DEFAULT '',
        checkpoint_id TEXT NOT NULL,
        parent_checkpoint_id TEXT,
        type TEXT,
        checkpoint JSONB NOT NULL,
        metadata JSONB NOT NULL DEFAULT '{}',
        PRIMARY KEY (thread_id, checkpoint_ns, checkpoint_id)
    );""")
    op.execute("""CREATE TABLE IF NOT EXISTS checkpoint_blobs (
        thread_id TEXT NOT NULL,
        checkpoint_ns TEXT NOT NULL DEFAULT '',
        channel TEXT NOT NULL,
        version TEXT NOT NULL,
        type TEXT NOT NULL,
        blob BYTEA,
        PRIMARY KEY (thread_id, checkpoint_ns, channel, version)
    );""")
    op.execute("""CREATE TABLE IF NOT EXISTS checkpoint_writes (
        thread_id TEXT NOT NULL,
        checkpoint_ns TEXT NOT NULL DEFAULT '',
        checkpoint_id TEXT NOT NULL,
        task_id TEXT NOT NULL,
        idx INTEGER NOT NULL,
        channel TEXT NOT NULL,
        type TEXT,
        blob BYTEA NOT NULL,
        task_path TEXT NOT NULL DEFAULT '',
        PRIMARY KEY (thread_id, checkpoint_ns, checkpoint_id, task_id, idx)
    );""")
    op.execute("CREATE INDEX IF NOT EXISTS checkpoints_thread_id_idx ON checkpoints(thread_id);")
    op.execute("CREATE INDEX IF NOT EXISTS checkpoint_blobs_thread_id_idx ON checkpoint_blobs(thread_id);")
    op.execute("CREATE INDEX IF NOT EXISTS checkpoint_writes_thread_id_idx ON checkpoint_writes(thread_id);")
    # Seed the migration ledger at the newest version so PostgresSaver.setup() is a no-op.
    op.execute("INSERT INTO checkpoint_migrations (v) VALUES (9) ON CONFLICT DO NOTHING;")


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS checkpoint_writes;")
    op.execute("DROP TABLE IF EXISTS checkpoint_blobs;")
    op.execute("DROP TABLE IF EXISTS checkpoints;")
    op.execute("DROP TABLE IF EXISTS checkpoint_migrations;")
    op.drop_table('workflow_approval_events')
    op.drop_table('workflow_approvals')
    op.drop_table('agent_workflow_runs')
    op.drop_column('assessments', 'workflow_engine')
