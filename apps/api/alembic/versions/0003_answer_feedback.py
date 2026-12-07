"""Store thumbs up/down feedback on chat answers."""

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision = "0003_answer_feedback"
down_revision = "0002_source_query_audit"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "answer_feedback",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "workspace_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("workspaces.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "version_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("ontology_versions.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("message_id", sa.String(128), nullable=False),
        sa.Column("execution_mode", sa.String(24), nullable=False),
        sa.Column("workos_user_id", sa.String(128), nullable=True),
        sa.Column("end_tenant_id", sa.String(160), nullable=True),
        sa.Column("end_user_id", sa.String(160), nullable=True),
        sa.Column("rating", sa.String(8), nullable=False),
        sa.Column("question", sa.Text(), nullable=False),
        sa.Column("sql", sa.Text(), nullable=True),
        sa.Column("comment", sa.Text(), nullable=True),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.UniqueConstraint("workspace_id", "message_id", name="uq_answer_feedback_message"),
        sa.CheckConstraint("rating IN ('up', 'down')", name="ck_answer_feedback_rating"),
    )
    op.create_index("ix_answer_feedback_version_id", "answer_feedback", ["version_id"])
    op.execute("ALTER TABLE answer_feedback ENABLE ROW LEVEL SECURITY")
    op.execute(
        """
        CREATE POLICY workspace_isolation_answer_feedback ON answer_feedback
        USING (
            NULLIF(current_setting('app.workspace_id', true), '') IS NULL
            OR workspace_id = NULLIF(current_setting('app.workspace_id', true), '')::uuid
        )
        """
    )


def downgrade() -> None:
    op.execute("DROP POLICY IF EXISTS workspace_isolation_answer_feedback ON answer_feedback")
    op.drop_index("ix_answer_feedback_version_id", table_name="answer_feedback")
    op.drop_table("answer_feedback")
