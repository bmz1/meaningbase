from datetime import datetime
from typing import Any
from uuid import UUID, uuid4

from pgvector.sqlalchemy import Vector
from sqlalchemy import (
    Boolean,
    DateTime,
    ForeignKey,
    Integer,
    String,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.dialects.postgresql import ARRAY, JSONB, TSVECTOR
from sqlalchemy.dialects.postgresql import UUID as PG_UUID
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


class Base(DeclarativeBase):
    pass


class Workspace(Base):
    """Synced 1:1 with a WorkOS Organization (your B2B SaaS customer)."""

    __tablename__ = "workspaces"

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    workos_org_id: Mapped[str | None] = mapped_column(String(128), unique=True, nullable=True)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    slug: Mapped[str] = mapped_column(String(120), unique=True, nullable=False)
    plan: Mapped[str] = mapped_column(String(40), nullable=False, default="starter")
    llm_config_json: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, default=dict)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


class WorkspaceApiKey(Base):
    """Server API keys used by B2B customers to mint scoped B2B2B end-tenant tokens."""

    __tablename__ = "workspace_api_keys"

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    workspace_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False
    )
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    key_prefix: Mapped[str] = mapped_column(String(24), nullable=False)
    key_hash: Mapped[str] = mapped_column(String(128), unique=True, nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


class DataSource(Base):
    """Connected PostgreSQL or ClickHouse target database."""

    __tablename__ = "data_sources"

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    workspace_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False
    )
    name: Mapped[str] = mapped_column(String(160), nullable=False)
    dialect: Mapped[str] = mapped_column(String(32), nullable=False)  # postgres | clickhouse
    encrypted_dsn: Mapped[str] = mapped_column(Text, nullable=False)
    connection_opts_json: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, default=dict)
    schema_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    last_profiled_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


class TenantIsolationPolicy(Base):
    """Fail-closed B2B2B tenant_field rules per connected data source."""

    __tablename__ = "tenant_isolation_policies"
    __table_args__ = (UniqueConstraint("data_source_id", name="uq_tenant_policy_source"),)

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    workspace_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False
    )
    data_source_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("data_sources.id", ondelete="CASCADE"), nullable=False
    )
    b2b2b_enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    strategy: Mapped[str] = mapped_column(
        String(32), nullable=False, default="row_column"
    )  # row_column | schema_per_tenant | database_per_tenant
    required_claims: Mapped[list[str]] = mapped_column(
        ARRAY(String), nullable=False, default=list
    )
    optional_claims: Mapped[list[str]] = mapped_column(
        ARRAY(String), nullable=False, default=list
    )
    table_rules_json: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, default=dict)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )


class PhysicalTable(Base):
    __tablename__ = "physical_tables"

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    workspace_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False
    )
    data_source_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("data_sources.id", ondelete="CASCADE"), nullable=False
    )
    schema_name: Mapped[str] = mapped_column(String(128), nullable=False, default="public")
    table_name: Mapped[str] = mapped_column(String(200), nullable=False)
    audience: Mapped[str] = mapped_column(
        String(32), nullable=False, default="internal_only"
    )  # internal_only | b2b2b_exposed
    row_count_estimate: Mapped[int | None] = mapped_column(Integer, nullable=True)
    engine_metadata_json: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, default=dict)


class PhysicalColumn(Base):
    __tablename__ = "physical_columns"

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    workspace_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False
    )
    table_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("physical_tables.id", ondelete="CASCADE"), nullable=False
    )
    column_name: Mapped[str] = mapped_column(String(200), nullable=False)
    data_type: Mapped[str] = mapped_column(String(128), nullable=False)
    is_nullable: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    is_primary_key: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    is_candidate_tenant_field: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    sample_values_json: Mapped[list[Any]] = mapped_column(JSONB, nullable=False, default=list)


class OntologyVersion(Base):
    __tablename__ = "ontology_versions"

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    workspace_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False
    )
    data_source_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("data_sources.id", ondelete="CASCADE"), nullable=False
    )
    version_num: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    status: Mapped[str] = mapped_column(
        String(24), nullable=False, default="draft"
    )  # draft | published | archived
    embedding_model: Mapped[str] = mapped_column(
        String(128), nullable=False, default="gemini-embedding-2"
    )
    embedding_dim: Mapped[int] = mapped_column(Integer, nullable=False, default=1024)
    ossie_yaml_snapshot: Mapped[str | None] = mapped_column(Text, nullable=True)
    published_by: Mapped[str | None] = mapped_column(String(128), nullable=True)
    published_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


class OntologyOverlay(Base):
    """Per-end-tenant B2B2B customization layer over a published ontology version."""

    __tablename__ = "ontology_overlays"

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    workspace_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False
    )
    end_tenant_id: Mapped[str] = mapped_column(String(160), nullable=False)
    base_version_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("ontology_versions.id", ondelete="CASCADE"),
        nullable=False,
    )
    custom_terms_json: Mapped[list[Any]] = mapped_column(JSONB, nullable=False, default=list)
    custom_rules_json: Mapped[list[Any]] = mapped_column(JSONB, nullable=False, default=list)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


class Concept(Base):
    """Business concept (supports subclass hierarchy, e.g., First Class Booking -> Booking)."""

    __tablename__ = "concepts"

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    workspace_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False
    )
    version_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("ontology_versions.id", ondelete="CASCADE"),
        nullable=False,
    )
    name: Mapped[str] = mapped_column(String(160), nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False)
    parent_concept_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("concepts.id", ondelete="SET NULL"), nullable=True
    )
    subtype_filter_sql: Mapped[str | None] = mapped_column(Text, nullable=True)
    primary_table_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("physical_tables.id", ondelete="SET NULL"), nullable=True
    )
    audience: Mapped[str] = mapped_column(String(32), nullable=False, default="internal_only")
    status: Mapped[str] = mapped_column(String(24), nullable=False, default="draft")
    search_tsv: Mapped[str | None] = mapped_column(TSVECTOR, nullable=True)
    embedding: Mapped[list[float] | None] = mapped_column(Vector(1024), nullable=True)


class Term(Base):
    __tablename__ = "terms"

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    workspace_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False
    )
    version_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("ontology_versions.id", ondelete="CASCADE"),
        nullable=False,
    )
    term: Mapped[str] = mapped_column(String(160), nullable=False)
    synonyms: Mapped[list[str]] = mapped_column(ARRAY(String), nullable=False, default=list)
    target_type: Mapped[str] = mapped_column(String(32), nullable=False)
    target_id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), nullable=False)
    audience: Mapped[str] = mapped_column(String(32), nullable=False, default="internal_only")
    status: Mapped[str] = mapped_column(String(24), nullable=False, default="draft")
    search_tsv: Mapped[str | None] = mapped_column(TSVECTOR, nullable=True)
    embedding: Mapped[list[float] | None] = mapped_column(Vector(1024), nullable=True)


class SqlAttribute(Base):
    """Certified reusable SQL metric/formula (NVIDIA Auto-Ontology primitive)."""

    __tablename__ = "sql_attributes"

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    workspace_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False
    )
    version_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("ontology_versions.id", ondelete="CASCADE"),
        nullable=False,
    )
    concept_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("concepts.id", ondelete="SET NULL"), nullable=True
    )
    name: Mapped[str] = mapped_column(String(160), nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False)
    sql_expression: Mapped[str] = mapped_column(Text, nullable=False)
    aggregation_type: Mapped[str] = mapped_column(String(32), nullable=False, default="measure")
    dialect: Mapped[str] = mapped_column(String(32), nullable=False, default="postgres")
    audience: Mapped[str] = mapped_column(String(32), nullable=False, default="internal_only")
    status: Mapped[str] = mapped_column(String(24), nullable=False, default="draft")
    search_tsv: Mapped[str | None] = mapped_column(TSVECTOR, nullable=True)
    embedding: Mapped[list[float] | None] = mapped_column(Vector(1024), nullable=True)


class BusinessRule(Base):
    """Domain rule/annotation (e.g., at-risk connection -> min_connection_minutes)."""

    __tablename__ = "business_rules"

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    workspace_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False
    )
    version_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("ontology_versions.id", ondelete="CASCADE"),
        nullable=False,
    )
    name: Mapped[str] = mapped_column(String(160), nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False)
    sql_predicate: Mapped[str] = mapped_column(Text, nullable=False)
    applies_to_concept_ids: Mapped[list[UUID]] = mapped_column(
        ARRAY(PG_UUID(as_uuid=True)), nullable=False, default=list
    )
    audience: Mapped[str] = mapped_column(String(32), nullable=False, default="internal_only")
    status: Mapped[str] = mapped_column(String(24), nullable=False, default="draft")
    search_tsv: Mapped[str | None] = mapped_column(TSVECTOR, nullable=True)
    embedding: Mapped[list[float] | None] = mapped_column(Vector(1024), nullable=True)


class Relationship(Base):
    """Verified join edge between two ontology concepts."""

    __tablename__ = "relationships"

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    workspace_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False
    )
    version_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("ontology_versions.id", ondelete="CASCADE"),
        nullable=False,
    )
    from_concept_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("concepts.id", ondelete="CASCADE"), nullable=False
    )
    to_concept_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("concepts.id", ondelete="CASCADE"), nullable=False
    )
    relation_name: Mapped[str] = mapped_column(String(120), nullable=False)
    join_sql: Mapped[str] = mapped_column(Text, nullable=False)
    cardinality: Mapped[str] = mapped_column(String(16), nullable=False, default="1:N")
    audience: Mapped[str] = mapped_column(String(32), nullable=False, default="internal_only")
    status: Mapped[str] = mapped_column(String(24), nullable=False, default="draft")


class GoldenQuery(Base):
    """Verified Q&A regression fixture (used for few-shot & CI evals)."""

    __tablename__ = "golden_queries"

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    workspace_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False
    )
    version_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("ontology_versions.id", ondelete="CASCADE"),
        nullable=False,
    )
    execution_mode: Mapped[str] = mapped_column(String(24), nullable=False, default="internal")
    question: Mapped[str] = mapped_column(Text, nullable=False)
    certified_sql: Mapped[str] = mapped_column(Text, nullable=False)
    dialect: Mapped[str] = mapped_column(String(32), nullable=False, default="postgres")
    expected_concepts: Mapped[list[UUID]] = mapped_column(
        ARRAY(PG_UUID(as_uuid=True)), nullable=False, default=list
    )
    embedding: Mapped[list[float] | None] = mapped_column(Vector(1024), nullable=True)


class ProvenanceLedger(Base):
    """Immutable audit log recording 'what was considered' for every query (Trust pillar)."""

    __tablename__ = "provenance_ledger"

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    workspace_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False
    )
    version_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("ontology_versions.id", ondelete="SET NULL"), nullable=True,
        index=True,
    )
    execution_mode: Mapped[str] = mapped_column(String(24), nullable=False)  # internal | b2b2b
    workos_user_id: Mapped[str | None] = mapped_column(String(128), nullable=True)
    end_tenant_id: Mapped[str | None] = mapped_column(String(160), nullable=True)
    end_user_id: Mapped[str | None] = mapped_column(String(160), nullable=True)
    channel: Mapped[str] = mapped_column(String(32), nullable=False, default="studio")
    question: Mapped[str] = mapped_column(Text, nullable=False)
    cache_tier: Mapped[str] = mapped_column(String(16), nullable=False, default="miss")
    decision_model: Mapped[str | None] = mapped_column(String(128), nullable=True)
    decision_scores_json: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, default=dict)
    concepts_considered: Mapped[list[UUID]] = mapped_column(
        ARRAY(PG_UUID(as_uuid=True)), nullable=False, default=list
    )
    rules_applied: Mapped[list[UUID]] = mapped_column(
        ARRAY(PG_UUID(as_uuid=True)), nullable=False, default=list
    )
    generated_sql: Mapped[str | None] = mapped_column(Text, nullable=True)
    scoped_sql_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    rls_claims_json: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, default=dict)
    execution_ms: Mapped[int | None] = mapped_column(Integer, nullable=True)
    token_usage_json: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, default=dict)
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="success")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


class AnswerFeedback(Base):
    """A user's thumbs up/down on one chat answer, used to find answers worth verifying or fixing."""

    __tablename__ = "answer_feedback"
    __table_args__ = (
        UniqueConstraint("workspace_id", "message_id", name="uq_answer_feedback_message"),
    )

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    workspace_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False
    )
    version_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("ontology_versions.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    message_id: Mapped[str] = mapped_column(String(128), nullable=False)
    execution_mode: Mapped[str] = mapped_column(String(24), nullable=False)
    workos_user_id: Mapped[str | None] = mapped_column(String(128), nullable=True)
    end_tenant_id: Mapped[str | None] = mapped_column(String(160), nullable=True)
    end_user_id: Mapped[str | None] = mapped_column(String(160), nullable=True)
    rating: Mapped[str] = mapped_column(String(8), nullable=False)  # up | down
    status: Mapped[str] = mapped_column(
        String(24), nullable=False, default="open", server_default="open"
    )  # open | resolved
    question: Mapped[str] = mapped_column(Text, nullable=False)
    sql: Mapped[str | None] = mapped_column(Text, nullable=True)
    comment: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )
