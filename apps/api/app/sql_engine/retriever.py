"""Ontology retriever: audience-filtered version subgraph, pruned by hybrid search per question."""

from __future__ import annotations

import logging
from collections import Counter
from collections.abc import Sequence
from typing import Literal
from uuid import UUID

import httpx
import sqlglot
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlglot import exp
from sqlglot.errors import SqlglotError

from app.config import get_settings
from app.db.models import (
    BusinessRule,
    Concept,
    GoldenQuery,
    OntologyVersion,
    PhysicalColumn,
    PhysicalTable,
    Relationship,
    SqlAttribute,
    Term,
)
from app.llm.decisions import OntologyCandidate
from app.llm.embeddings import EmbeddingClient
from app.sql_engine.hybrid_search import rank_golden_queries, rank_ontology_items
from app.sql_engine.subgraph import select_subgraph_ids
from app.types import (
    Audience,
    BusinessRuleDetail,
    CertStatus,
    ConceptDetail,
    Dialect,
    ExecutionMode,
    MetricDetail,
    RelationshipDetail,
)

__all__ = [
    "GoldenExample",
    "RetrievedOntologyContext",
    "embed_question",
    "golden_examples_for_audience",
    "retrieve_ontology_context_from_db",
]

logger = logging.getLogger(__name__)


class GoldenExample(BaseModel):
    """A verified question and its certified SQL, used as a few-shot example."""

    id: str
    question: str
    certified_sql: str
    dialect: Dialect
    execution_mode: ExecutionMode = "internal"


class RetrievedOntologyContext(BaseModel):
    candidates: list[OntologyCandidate] = Field(default_factory=list)
    table_columns: dict[str, dict[str, str]] = Field(default_factory=dict)
    source_catalog: dict[str, tuple[str, str]] | None = None
    concepts_detail: list[ConceptDetail] = Field(default_factory=list)
    rules_detail: list[BusinessRuleDetail] = Field(default_factory=list)
    metrics_detail: list[MetricDetail] = Field(default_factory=list)
    relationships_detail: list[RelationshipDetail] = Field(default_factory=list)
    golden_examples: list[GoldenExample] = Field(default_factory=list)
    retrieval_mode: Literal["full", "pruned"] = "full"


def _as_dialect(value: str) -> Dialect:
    return "clickhouse" if value == "clickhouse" else "postgres"


async def embed_question(
    question: str, version: OntologyVersion, embedding_client: EmbeddingClient | None
) -> list[float] | None:
    """Embed `question` in the version's vector space, or `None` (lexical search only)."""
    if embedding_client is None or not embedding_client.is_configured:
        return None
    if (
        version.embedding_model != embedding_client.model
        or version.embedding_dim != embedding_client.dimensions
    ):
        logger.info(
            "Skipping vector search for version %s: indexed with %s/%s, client uses %s/%s",
            version.id,
            version.embedding_model,
            version.embedding_dim,
            embedding_client.model,
            embedding_client.dimensions,
        )
        return None
    try:
        vectors = await embedding_client.embed_texts([question])
    except (httpx.HTTPError, OSError, TimeoutError, ValueError) as exc:
        logger.warning(
            "Question embedding failed for version %s; using lexical search only (%s)",
            version.id,
            type(exc).__name__,
        )
        return None
    return vectors[0] if vectors else None


def _referenced_tables(sql: str, dialect: Dialect) -> list[exp.Table] | None:
    try:
        ast = sqlglot.parse_one(sql, read=dialect)
    except SqlglotError:
        return None
    cte_names = {cte.alias_or_name.lower() for cte in ast.find_all(exp.CTE)}
    return [t for t in ast.find_all(exp.Table) if t.name.lower() not in cte_names]


def golden_examples_for_audience(
    rows: Sequence[GoldenQuery],
    *,
    execution_mode: ExecutionMode,
    source_catalog: dict[str, tuple[str, str]] | None,
) -> list[GoldenExample]:
    """Keep only examples the caller may see.

    Customer (b2b2b) callers get examples certified for b2b2b whose every table is in the
    customer-exposed catalog; anything unparsable or unresolvable is dropped (fail-closed).
    """
    examples: list[GoldenExample] = []
    for row in rows:
        dialect = _as_dialect(row.dialect)
        if execution_mode == "b2b2b":
            if row.execution_mode != "b2b2b" or source_catalog is None:
                continue
            tables = _referenced_tables(row.certified_sql, dialect)
            if tables is None or not all(
                t.name.lower() in source_catalog
                and (not t.db or source_catalog[t.name.lower()][0].lower() == t.db.lower())
                for t in tables
            ):
                continue
        examples.append(
            GoldenExample(
                id=str(row.id),
                question=row.question,
                certified_sql=row.certified_sql,
                dialect=dialect,
                execution_mode="b2b2b" if row.execution_mode == "b2b2b" else "internal",
            )
        )
    return examples


async def _search_version(
    db: AsyncSession,
    version_id: UUID,
    question: str,
    *,
    execution_mode: ExecutionMode,
    embedding_client: EmbeddingClient | None,
) -> tuple[list[str], list[GoldenQuery]]:
    """Hybrid-rank ontology items and golden queries; on store errors return nothing (unpruned)."""
    settings = get_settings()
    version = await db.get(OntologyVersion, version_id)
    if version is None:
        return [], []
    query_embedding = await embed_question(question, version, embedding_client)
    modes = ["b2b2b"] if execution_mode == "b2b2b" else ["internal", "b2b2b"]
    try:
        async with db.begin_nested():
            ranked = await rank_ontology_items(
                db,
                version_id,
                question,
                query_embedding=query_embedding,
                limit=settings.retrieval_top_k,
            )
            golden = await rank_golden_queries(
                db,
                version_id,
                question,
                execution_modes=modes,
                query_embedding=query_embedding,
                limit=settings.golden_examples_k,
            )
    except SQLAlchemyError as exc:
        logger.warning(
            "Hybrid ontology search failed for version %s; sending the full model (%s)",
            version_id,
            type(exc).__name__,
        )
        return [], []
    return ranked, golden


async def retrieve_ontology_context_from_db(
    db: AsyncSession,
    version_id: UUID,
    *,
    execution_mode: ExecutionMode,
    source_id: UUID | None = None,
    question: str | None = None,
    embedding_client: EmbeddingClient | None = None,
) -> RetrievedOntologyContext:
    """Load the audience-filtered ontology subgraph for a persisted `OntologyVersion`.

    With a `question`, hybrid search seeds a subgraph that is expanded along joins and used
    instead of the whole model once the model exceeds `retrieval_prune_min_items`, and the
    most similar verified examples are attached for few-shot generation.
    """
    is_b2b2b = execution_mode == "b2b2b"

    concepts_rows = list(
        (await db.scalars(select(Concept).where(Concept.version_id == version_id))).all()
    )
    rules_rows = list(
        (await db.scalars(select(BusinessRule).where(BusinessRule.version_id == version_id))).all()
    )
    attrs_rows = list(
        (await db.scalars(select(SqlAttribute).where(SqlAttribute.version_id == version_id))).all()
    )
    rels_rows = list(
        (await db.scalars(select(Relationship).where(Relationship.version_id == version_id))).all()
    )
    terms_rows = list(
        (await db.scalars(select(Term).where(Term.version_id == version_id))).all()
    )

    if is_b2b2b:
        concepts_rows = [c for c in concepts_rows if c.audience == "b2b2b_exposed"]
        rules_rows = [r for r in rules_rows if r.audience == "b2b2b_exposed"]
        attrs_rows = [a for a in attrs_rows if a.audience == "b2b2b_exposed"]
        rels_rows = [r for r in rels_rows if r.audience == "b2b2b_exposed"]
        terms_rows = [t for t in terms_rows if t.audience == "b2b2b_exposed"]

    settings = get_settings()
    golden_rows: list[GoldenQuery] = []
    pruned = False
    if question:
        ranked_ids, golden_rows = await _search_version(
            db,
            version_id,
            question,
            execution_mode=execution_mode,
            embedding_client=embedding_client,
        )
        total_items = len(concepts_rows) + len(terms_rows) + len(attrs_rows) + len(rules_rows)
        if ranked_ids and total_items > settings.retrieval_prune_min_items:
            keep = select_subgraph_ids(
                ranked_ids,
                concepts=concepts_rows,
                terms=terms_rows,
                attributes=attrs_rows,
                rules=rules_rows,
                relationships=rels_rows,
                top_k=settings.retrieval_top_k,
            )
            if keep:
                pruned = True
                concepts_rows = [c for c in concepts_rows if c.id in keep]
                terms_rows = [t for t in terms_rows if t.id in keep]
                attrs_rows = [a for a in attrs_rows if a.id in keep]
                rules_rows = [r for r in rules_rows if r.id in keep]
                rels_rows = [r for r in rels_rows if r.id in keep]

    table_ids = {c.primary_table_id for c in concepts_rows if c.primary_table_id}
    table_names: dict[UUID, str] = {}
    table_columns: dict[str, dict[str, str]] = {}
    source_catalog: dict[str, tuple[str, str]] | None = None
    if table_ids or source_id is not None:
        table_query = select(PhysicalTable).where(
            PhysicalTable.data_source_id == source_id
            if source_id is not None
            else PhysicalTable.id.in_(table_ids)
        )
        tables = list((await db.scalars(table_query)).all())
        if source_id is not None:
            counts = Counter(table.table_name.lower() for table in tables)
            if is_b2b2b:
                tables = [table for table in tables if table.audience == "b2b2b_exposed"]
            source_catalog = {
                table.table_name.lower(): (table.schema_name, table.table_name)
                for table in tables
                if counts[table.table_name.lower()] == 1
            }
            if not is_b2b2b:
                source_catalog.update({
                    f"{table.schema_name}.{table.table_name}": (table.schema_name, table.table_name)
                    for table in tables
                })
        table_names = {
            table.id: f"{table.schema_name}.{table.table_name}"
            for table in tables
            if table.id in table_ids or (source_id is not None and not is_b2b2b and not pruned)
        }
        if table_names:
            columns = (
                await db.scalars(
                    select(PhysicalColumn).where(PhysicalColumn.table_id.in_(table_names))
                )
            ).all()
            for column in columns:
                name = table_names.get(column.table_id)
                if name is None:
                    continue
                table_columns.setdefault(name, {})[column.column_name] = column.data_type

    concept_name_by_id = {c.id: c.name for c in concepts_rows}

    def _norm_audience(val: str) -> Audience:
        return "b2b2b_exposed" if val == "b2b2b_exposed" else "internal_only"

    def _norm_status(val: str) -> CertStatus:
        return "certified" if val == "certified" else "draft"

    concepts_detail: list[ConceptDetail] = [
        {
            "id": str(c.id),
            "name": c.name,
            "table": table_names.get(c.primary_table_id, "") if c.primary_table_id else "",
            "parent": concept_name_by_id.get(c.parent_concept_id) if c.parent_concept_id else None,
            "subtype_filter": c.subtype_filter_sql,
            "status": _norm_status(c.status),
            "audience": _norm_audience(c.audience),
            "description": c.description,
        }
        for c in concepts_rows
    ]
    rules_detail: list[BusinessRuleDetail] = [
        {
            "id": str(r.id),
            "name": r.name,
            "status": _norm_status(r.status),
            "audience": _norm_audience(r.audience),
            "description": r.description,
            "sql_predicate": r.sql_predicate,
            "applies_to": [
                concept_name_by_id[c] for c in r.applies_to_concept_ids if c in concept_name_by_id
            ],
        }
        for r in rules_rows
    ]
    metrics_detail: list[MetricDetail] = [
        {
            "id": str(a.id),
            "name": a.name,
            "dialect": _as_dialect(a.dialect),
            "status": _norm_status(a.status),
            "audience": _norm_audience(a.audience),
            "description": a.description,
            "sql_expression": a.sql_expression,
            "concept": concept_name_by_id.get(a.concept_id) if a.concept_id else None,
        }
        for a in attrs_rows
    ]
    relationships_detail: list[RelationshipDetail] = [
        {
            "from": concept_name_by_id.get(rel.from_concept_id, ""),
            "to": concept_name_by_id.get(rel.to_concept_id, ""),
            "relation_name": rel.relation_name,
            "join_sql": rel.join_sql,
            "audience": _norm_audience(rel.audience),
        }
        for rel in rels_rows
    ]

    candidates: list[OntologyCandidate] = []
    for c in concepts_detail:
        candidates.append(
            OntologyCandidate(
                id=c["id"],
                kind="concept",
                name=c["name"],
                summary=f"{c['description']} (table={c['table']})",
                status="certified" if c["status"] == "certified" else "draft",
            )
        )
    for t in terms_rows:
        candidates.append(
            OntologyCandidate(
                id=str(t.id),
                kind="term",
                name=t.term,
                summary=f"Synonyms: {', '.join(t.synonyms)}",
                status="certified" if t.status == "certified" else "draft",
            )
        )
    for r in rules_detail:
        candidates.append(
            OntologyCandidate(
                id=r["id"],
                kind="business_rule",
                name=r["name"],
                summary=f"{r['description']} SQL: {r['sql_predicate']}",
                status="certified" if r["status"] == "certified" else "draft",
            )
        )
    for m in metrics_detail:
        candidates.append(
            OntologyCandidate(
                id=m["id"],
                kind="sql_attribute",
                name=m["name"],
                summary=f"{m['description']} SQL: {m['sql_expression']}",
                status="certified" if m["status"] == "certified" else "draft",
            )
        )

    return RetrievedOntologyContext(
        candidates=candidates,
        table_columns=table_columns,
        source_catalog=source_catalog,
        concepts_detail=concepts_detail,
        rules_detail=rules_detail,
        metrics_detail=metrics_detail,
        relationships_detail=relationships_detail,
        golden_examples=golden_examples_for_audience(
            golden_rows, execution_mode=execution_mode, source_catalog=source_catalog
        ),
        retrieval_mode="pruned" if pruned else "full",
    )
