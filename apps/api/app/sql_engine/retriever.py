"""Hybrid Ontology Retriever (tsvector + pgvector RRF + 1-2 hop graph expansion)."""

from __future__ import annotations

from collections import Counter
from uuid import UUID

from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import (
    BusinessRule,
    Concept,
    PhysicalColumn,
    PhysicalTable,
    Relationship,
    SqlAttribute,
    Term,
)
from app.llm.decisions import OntologyCandidate
from app.ontology.demo_airline import get_demo_candidates_and_details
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
    "RetrievedOntologyContext",
    "build_demo_retrieval_context",
    "retrieve_ontology_context_from_db",
]


class RetrievedOntologyContext(BaseModel):
    candidates: list[OntologyCandidate] = Field(default_factory=list)
    table_columns: dict[str, dict[str, str]] = Field(default_factory=dict)
    source_catalog: dict[str, tuple[str, str]] | None = None
    concepts_detail: list[ConceptDetail] = Field(default_factory=list)
    rules_detail: list[BusinessRuleDetail] = Field(default_factory=list)
    metrics_detail: list[MetricDetail] = Field(default_factory=list)
    relationships_detail: list[RelationshipDetail] = Field(default_factory=list)


def build_demo_retrieval_context(
    execution_mode: ExecutionMode,
    source_id: UUID | None = None,
) -> RetrievedOntologyContext:
    """In-memory whiteboard airline ontology context derived from canonical demo_airline fixtures."""
    candidates, concepts, rules, metrics, relationships = get_demo_candidates_and_details(
        execution_mode
    )
    return RetrievedOntologyContext(
        candidates=candidates,
        concepts_detail=concepts,
        rules_detail=rules,
        metrics_detail=metrics,
        relationships_detail=relationships,
    )


async def retrieve_ontology_context_from_db(
    db: AsyncSession,
    version_id: UUID,
    *,
    execution_mode: ExecutionMode,
    source_id: UUID | None = None,
) -> RetrievedOntologyContext:
    """Load audience-filtered ontology subgraph for a persisted OntologyVersion."""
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
            for table in tables if table.id in table_ids or (source_id is not None and not is_b2b2b)
        }
        if table_names:
            columns = (
                await db.scalars(
                    select(PhysicalColumn).where(PhysicalColumn.table_id.in_(table_names))
                )
            ).all()
            for column in columns:
                name = table_names[column.table_id]
                table_columns.setdefault(name, {})[column.column_name] = column.data_type

    concept_name_by_id = {c.id: c.name for c in concepts_rows}

    def _norm_audience(val: str) -> Audience:
        return "b2b2b_exposed" if val == "b2b2b_exposed" else "internal_only"

    def _norm_status(val: str) -> CertStatus:
        return "certified" if val == "certified" else "draft"

    def _norm_dialect(val: str) -> Dialect:
        return "clickhouse" if val == "clickhouse" else "postgres"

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
        }
        for r in rules_rows
    ]
    metrics_detail: list[MetricDetail] = [
        {
            "id": str(a.id),
            "name": a.name,
            "dialect": _norm_dialect(a.dialect),
            "status": _norm_status(a.status),
            "audience": _norm_audience(a.audience),
            "description": a.description,
            "sql_expression": a.sql_expression,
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
    )
