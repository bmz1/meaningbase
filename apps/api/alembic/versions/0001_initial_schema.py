"""Initial multi-tenant ontology schema with pgvector (1024), RLS, and pg_notify trigger.

Revision ID: 0001_initial_schema
Revises:
Create Date: 2026-12-07
"""

from alembic import op
import sqlalchemy as sa
from pgvector.sqlalchemy import Vector
from sqlalchemy.dialects import postgresql

revision = "0001_initial_schema"
down_revision = None
branch_labels = None
depends_on = None

WORKSPACE_SCOPED_TABLES = [
    "workspace_api_keys",
    "data_sources",
    "tenant_isolation_policies",
    "physical_tables",
    "physical_columns",
    "ontology_versions",
    "ontology_overlays",
    "concepts",
    "terms",
    "sql_attributes",
    "business_rules",
    "relationships",
    "golden_queries",
    "provenance_ledger",
]


def upgrade() -> None:
    op.execute("CREATE EXTENSION IF NOT EXISTS vector")
    op.execute("CREATE EXTENSION IF NOT EXISTS pgcrypto")

    op.create_table(
        "workspaces",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("workos_org_id", sa.String(128), unique=True, nullable=True),
        sa.Column("name", sa.String(200), nullable=False),
        sa.Column("slug", sa.String(120), unique=True, nullable=False),
        sa.Column("plan", sa.String(40), nullable=False, server_default="starter"),
        sa.Column("llm_config_json", postgresql.JSONB(), nullable=False, server_default="{}"),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    )

    op.create_table(
        "workspace_api_keys",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("workspace_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False),
        sa.Column("name", sa.String(120), nullable=False),
        sa.Column("key_prefix", sa.String(24), nullable=False),
        sa.Column("key_hash", sa.String(128), unique=True, nullable=False),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default="true"),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    )

    op.create_table(
        "data_sources",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("workspace_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False),
        sa.Column("name", sa.String(160), nullable=False),
        sa.Column("dialect", sa.String(32), nullable=False),
        sa.Column("encrypted_dsn", sa.Text(), nullable=False),
        sa.Column("connection_opts_json", postgresql.JSONB(), nullable=False, server_default="{}"),
        sa.Column("schema_hash", sa.String(64), nullable=True),
        sa.Column("last_profiled_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    )

    op.create_table(
        "tenant_isolation_policies",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("workspace_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False),
        sa.Column("data_source_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("data_sources.id", ondelete="CASCADE"), nullable=False, unique=True),
        sa.Column("b2b2b_enabled", sa.Boolean(), nullable=False, server_default="false"),
        sa.Column("strategy", sa.String(32), nullable=False, server_default="row_column"),
        sa.Column("required_claims", postgresql.ARRAY(sa.String()), nullable=False, server_default="{}"),
        sa.Column("optional_claims", postgresql.ARRAY(sa.String()), nullable=False, server_default="{}"),
        sa.Column("table_rules_json", postgresql.JSONB(), nullable=False, server_default="{}"),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    )

    op.create_table(
        "physical_tables",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("workspace_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False),
        sa.Column("data_source_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("data_sources.id", ondelete="CASCADE"), nullable=False),
        sa.Column("schema_name", sa.String(128), nullable=False, server_default="public"),
        sa.Column("table_name", sa.String(200), nullable=False),
        sa.Column("audience", sa.String(32), nullable=False, server_default="internal_only"),
        sa.Column("row_count_estimate", sa.Integer(), nullable=True),
        sa.Column("engine_metadata_json", postgresql.JSONB(), nullable=False, server_default="{}"),
    )

    op.create_table(
        "physical_columns",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("workspace_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False),
        sa.Column("table_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("physical_tables.id", ondelete="CASCADE"), nullable=False),
        sa.Column("column_name", sa.String(200), nullable=False),
        sa.Column("data_type", sa.String(128), nullable=False),
        sa.Column("is_nullable", sa.Boolean(), nullable=False, server_default="true"),
        sa.Column("is_primary_key", sa.Boolean(), nullable=False, server_default="false"),
        sa.Column("is_candidate_tenant_field", sa.Boolean(), nullable=False, server_default="false"),
        sa.Column("sample_values_json", postgresql.JSONB(), nullable=False, server_default="[]"),
    )

    op.create_table(
        "ontology_versions",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("workspace_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False),
        sa.Column("data_source_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("data_sources.id", ondelete="CASCADE"), nullable=False),
        sa.Column("version_num", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("status", sa.String(24), nullable=False, server_default="draft"),
        sa.Column("embedding_model", sa.String(128), nullable=False, server_default="google/gemini-embedding-2"),
        sa.Column("embedding_dim", sa.Integer(), nullable=False, server_default="1024"),
        sa.Column("ossie_yaml_snapshot", sa.Text(), nullable=True),
        sa.Column("published_by", sa.String(128), nullable=True),
        sa.Column("published_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    )

    op.create_table(
        "ontology_overlays",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("workspace_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False),
        sa.Column("end_tenant_id", sa.String(160), nullable=False),
        sa.Column("base_version_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("ontology_versions.id", ondelete="CASCADE"), nullable=False),
        sa.Column("custom_terms_json", postgresql.JSONB(), nullable=False, server_default="[]"),
        sa.Column("custom_rules_json", postgresql.JSONB(), nullable=False, server_default="[]"),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    )

    op.create_table(
        "concepts",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("workspace_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False),
        sa.Column("version_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("ontology_versions.id", ondelete="CASCADE"), nullable=False),
        sa.Column("name", sa.String(160), nullable=False),
        sa.Column("description", sa.Text(), nullable=False),
        sa.Column("parent_concept_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("concepts.id", ondelete="SET NULL"), nullable=True),
        sa.Column("subtype_filter_sql", sa.Text(), nullable=True),
        sa.Column("primary_table_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("physical_tables.id", ondelete="SET NULL"), nullable=True),
        sa.Column("audience", sa.String(32), nullable=False, server_default="internal_only"),
        sa.Column("status", sa.String(24), nullable=False, server_default="draft"),
        sa.Column("search_tsv", postgresql.TSVECTOR(), nullable=True),
        sa.Column("embedding", Vector(1024), nullable=True),
    )

    op.create_table(
        "terms",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("workspace_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False),
        sa.Column("version_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("ontology_versions.id", ondelete="CASCADE"), nullable=False),
        sa.Column("term", sa.String(160), nullable=False),
        sa.Column("synonyms", postgresql.ARRAY(sa.String()), nullable=False, server_default="{}"),
        sa.Column("target_type", sa.String(32), nullable=False),
        sa.Column("target_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("audience", sa.String(32), nullable=False, server_default="internal_only"),
        sa.Column("status", sa.String(24), nullable=False, server_default="draft"),
        sa.Column("search_tsv", postgresql.TSVECTOR(), nullable=True),
        sa.Column("embedding", Vector(1024), nullable=True),
    )

    op.create_table(
        "sql_attributes",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("workspace_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False),
        sa.Column("version_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("ontology_versions.id", ondelete="CASCADE"), nullable=False),
        sa.Column("concept_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("concepts.id", ondelete="SET NULL"), nullable=True),
        sa.Column("name", sa.String(160), nullable=False),
        sa.Column("description", sa.Text(), nullable=False),
        sa.Column("sql_expression", sa.Text(), nullable=False),
        sa.Column("aggregation_type", sa.String(32), nullable=False, server_default="measure"),
        sa.Column("dialect", sa.String(32), nullable=False, server_default="postgres"),
        sa.Column("audience", sa.String(32), nullable=False, server_default="internal_only"),
        sa.Column("status", sa.String(24), nullable=False, server_default="draft"),
        sa.Column("search_tsv", postgresql.TSVECTOR(), nullable=True),
        sa.Column("embedding", Vector(1024), nullable=True),
    )

    op.create_table(
        "business_rules",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("workspace_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False),
        sa.Column("version_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("ontology_versions.id", ondelete="CASCADE"), nullable=False),
        sa.Column("name", sa.String(160), nullable=False),
        sa.Column("description", sa.Text(), nullable=False),
        sa.Column("sql_predicate", sa.Text(), nullable=False),
        sa.Column("applies_to_concept_ids", postgresql.ARRAY(postgresql.UUID(as_uuid=True)), nullable=False, server_default="{}"),
        sa.Column("audience", sa.String(32), nullable=False, server_default="internal_only"),
        sa.Column("status", sa.String(24), nullable=False, server_default="draft"),
        sa.Column("search_tsv", postgresql.TSVECTOR(), nullable=True),
        sa.Column("embedding", Vector(1024), nullable=True),
    )

    op.create_table(
        "relationships",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("workspace_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False),
        sa.Column("version_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("ontology_versions.id", ondelete="CASCADE"), nullable=False),
        sa.Column("from_concept_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("concepts.id", ondelete="CASCADE"), nullable=False),
        sa.Column("to_concept_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("concepts.id", ondelete="CASCADE"), nullable=False),
        sa.Column("relation_name", sa.String(120), nullable=False),
        sa.Column("join_sql", sa.Text(), nullable=False),
        sa.Column("cardinality", sa.String(16), nullable=False, server_default="1:N"),
        sa.Column("audience", sa.String(32), nullable=False, server_default="internal_only"),
        sa.Column("status", sa.String(24), nullable=False, server_default="draft"),
    )

    op.create_table(
        "golden_queries",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("workspace_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False),
        sa.Column("version_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("ontology_versions.id", ondelete="CASCADE"), nullable=False),
        sa.Column("execution_mode", sa.String(24), nullable=False, server_default="internal"),
        sa.Column("question", sa.Text(), nullable=False),
        sa.Column("certified_sql", sa.Text(), nullable=False),
        sa.Column("dialect", sa.String(32), nullable=False, server_default="postgres"),
        sa.Column("expected_concepts", postgresql.ARRAY(postgresql.UUID(as_uuid=True)), nullable=False, server_default="{}"),
        sa.Column("embedding", Vector(1024), nullable=True),
    )

    op.create_table(
        "provenance_ledger",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("workspace_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False),
        sa.Column("execution_mode", sa.String(24), nullable=False),
        sa.Column("workos_user_id", sa.String(128), nullable=True),
        sa.Column("end_tenant_id", sa.String(160), nullable=True),
        sa.Column("end_user_id", sa.String(160), nullable=True),
        sa.Column("channel", sa.String(32), nullable=False, server_default="studio"),
        sa.Column("question", sa.Text(), nullable=False),
        sa.Column("cache_tier", sa.String(16), nullable=False, server_default="miss"),
        sa.Column("decision_model", sa.String(128), nullable=True),
        sa.Column("decision_scores_json", postgresql.JSONB(), nullable=False, server_default="{}"),
        sa.Column("concepts_considered", postgresql.ARRAY(postgresql.UUID(as_uuid=True)), nullable=False, server_default="{}"),
        sa.Column("rules_applied", postgresql.ARRAY(postgresql.UUID(as_uuid=True)), nullable=False, server_default="{}"),
        sa.Column("generated_sql", sa.Text(), nullable=True),
        sa.Column("scoped_sql_hash", sa.String(64), nullable=True),
        sa.Column("rls_claims_json", postgresql.JSONB(), nullable=False, server_default="{}"),
        sa.Column("execution_ms", sa.Integer(), nullable=True),
        sa.Column("token_usage_json", postgresql.JSONB(), nullable=False, server_default="{}"),
        sa.Column("status", sa.String(32), nullable=False, server_default="success"),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    )

    # HNSW vector indexes (1024 dims) + GIN full-text search indexes
    for tbl in ("concepts", "terms", "sql_attributes", "business_rules"):
        op.execute(f"CREATE INDEX idx_{tbl}_embedding_hnsw ON {tbl} USING hnsw (embedding vector_cosine_ops)")
        op.execute(f"CREATE INDEX idx_{tbl}_tsv_gin ON {tbl} USING gin (search_tsv)")
    op.execute("CREATE INDEX idx_golden_queries_embedding_hnsw ON golden_queries USING hnsw (embedding vector_cosine_ops)")

    # Enable workspace-level Row-Level Security (RLS) on all tenant-scoped tables
    for tbl in WORKSPACE_SCOPED_TABLES:
        op.execute(f"ALTER TABLE {tbl} ENABLE ROW LEVEL SECURITY")
        op.execute(
            f"""
            CREATE POLICY workspace_isolation_{tbl} ON {tbl}
            USING (
                NULLIF(current_setting('app.workspace_id', true), '') IS NULL
                OR workspace_id = NULLIF(current_setting('app.workspace_id', true), '')::uuid
            )
            """
        )

    # pg_notify trigger on ontology publish for Valkey semantic cache invalidation
    op.execute(
        """
        CREATE OR REPLACE FUNCTION notify_ontology_published() RETURNS trigger AS $$
        BEGIN
            IF NEW.status = 'published' AND (OLD.status IS DISTINCT FROM 'published') THEN
                PERFORM pg_notify(
                    'ontology_published',
                    json_build_object(
                        'workspace_id', NEW.workspace_id,
                        'data_source_id', NEW.data_source_id,
                        'version_id', NEW.id,
                        'version_num', NEW.version_num
                    )::text
                );
            END IF;
            RETURN NEW;
        END;
        $$ LANGUAGE plpgsql;

        CREATE TRIGGER trg_ontology_published
        AFTER INSERT OR UPDATE ON ontology_versions
        FOR EACH ROW EXECUTE FUNCTION notify_ontology_published();
        """
    )


def downgrade() -> None:
    op.execute("DROP TRIGGER IF EXISTS trg_ontology_published ON ontology_versions")
    op.execute("DROP FUNCTION IF EXISTS notify_ontology_published()")
    for tbl in reversed(WORKSPACE_SCOPED_TABLES):
        op.drop_table(tbl)
    op.drop_table("workspaces")
