"""Add steward triage status column to answer_feedback."""

import sqlalchemy as sa

from alembic import op

revision = "0004_feedback_triage"
down_revision = "0003_answer_feedback"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "answer_feedback",
        sa.Column("status", sa.String(24), nullable=False, server_default="open"),
    )
    op.create_check_constraint(
        "ck_answer_feedback_status",
        "answer_feedback",
        "status IN ('open', 'resolved')",
    )


def downgrade() -> None:
    op.drop_constraint("ck_answer_feedback_status", "answer_feedback", type_="check")
    op.drop_column("answer_feedback", "status")
