"""Track the model version used by each governed query."""

from sqlalchemy import Column
from sqlalchemy.dialects.postgresql import UUID

from alembic import op

revision = "0002_source_query_audit"
down_revision = "0001_initial_schema"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("provenance_ledger", Column("version_id", UUID(as_uuid=True), nullable=True))
    op.create_foreign_key(
        "fk_provenance_version",
        "provenance_ledger",
        "ontology_versions",
        ["version_id"],
        ["id"],
        ondelete="SET NULL",
    )
    op.create_index("ix_provenance_ledger_version_id", "provenance_ledger", ["version_id"])


def downgrade() -> None:
    op.drop_index("ix_provenance_ledger_version_id", table_name="provenance_ledger")
    op.drop_constraint("fk_provenance_version", "provenance_ledger", type_="foreignkey")
    op.drop_column("provenance_ledger", "version_id")
