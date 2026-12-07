"""Readiness checks for an ontology version: problems that make answers wrong or impossible.

Errors block publishing (a concept with no table gives SQL generation no columns; a snippet
that does not parse breaks every query that uses it). Warnings lower answer quality but are
not fatal.
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Literal
from uuid import UUID

import sqlglot
from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlglot.errors import ParseError, TokenError

from app.db.models import (
    BusinessRule,
    Concept,
    DataSource,
    GoldenQuery,
    OntologyVersion,
    Relationship,
    SqlAttribute,
)

__all__ = [
    "HealthIssue",
    "HealthItemType",
    "HealthSeverity",
    "OntologyHealthReport",
    "assess_ontology_health",
    "check_version_health",
]

type HealthSeverity = Literal["error", "warning"]
type HealthItemType = Literal["model", "concept", "metric", "rule", "relationship"]

_SQLGLOT_DIALECTS = {"postgres": "postgres", "clickhouse": "clickhouse"}


class HealthIssue(BaseModel):
    severity: HealthSeverity
    code: str
    item_type: HealthItemType
    item_id: str | None = None
    item_name: str | None = None
    message: str


class OntologyHealthReport(BaseModel):
    version_id: str
    status: Literal["ready", "needs_attention", "blocked"]
    error_count: int
    warning_count: int
    issues: list[HealthIssue]


def _parse_error(sql: str, *, dialect: str, as_condition: bool) -> str | None:
    """Return a short reason when a SQL snippet does not parse, else None."""
    if not sql.strip():
        return "is empty"
    wrapped = f"SELECT 1 WHERE {sql}" if as_condition else f"SELECT {sql}"
    try:
        sqlglot.parse_one(wrapped, read=_SQLGLOT_DIALECTS.get(dialect, "postgres"))
    except (ParseError, TokenError) as exc:
        first_line = str(exc).splitlines()[0] if str(exc) else type(exc).__name__
        return f"does not parse ({first_line[:160]})"
    return None


def _has_table(concept: Concept, by_id: dict[UUID, Concept]) -> bool:
    seen: set[UUID] = set()
    current: Concept | None = concept
    while current is not None and current.id not in seen:
        if current.primary_table_id is not None:
            return True
        seen.add(current.id)
        current = by_id.get(current.parent_concept_id) if current.parent_concept_id else None
    return False


def assess_ontology_health(
    *,
    version_id: UUID,
    dialect: str,
    concepts: Sequence[Concept],
    attributes: Sequence[SqlAttribute],
    rules: Sequence[BusinessRule],
    relationships: Sequence[Relationship],
    golden_query_count: int,
) -> OntologyHealthReport:
    issues: list[HealthIssue] = []
    by_id = {c.id: c for c in concepts}

    if not concepts:
        issues.append(
            HealthIssue(
                severity="error",
                code="no_concepts",
                item_type="model",
                message="The model has no concepts, so no question can be answered.",
            )
        )

    for concept in concepts:
        if not _has_table(concept, by_id):
            issues.append(
                HealthIssue(
                    severity="error",
                    code="concept_without_table",
                    item_type="concept",
                    item_id=str(concept.id),
                    item_name=concept.name,
                    message=f"“{concept.name}” is not linked to a table, so it has no columns to query.",
                )
            )
        if concept.subtype_filter_sql and (
            reason := _parse_error(concept.subtype_filter_sql, dialect=dialect, as_condition=True)
        ):
            issues.append(
                HealthIssue(
                    severity="error",
                    code="invalid_subtype_filter",
                    item_type="concept",
                    item_id=str(concept.id),
                    item_name=concept.name,
                    message=f"The filter for “{concept.name}” {reason}.",
                )
            )

    for attr in attributes:
        if reason := _parse_error(
            attr.sql_expression, dialect=attr.dialect or dialect, as_condition=False
        ):
            issues.append(
                HealthIssue(
                    severity="error",
                    code="invalid_metric_sql",
                    item_type="metric",
                    item_id=str(attr.id),
                    item_name=attr.name,
                    message=f"The formula for “{attr.name}” {reason}.",
                )
            )

    for rule in rules:
        if reason := _parse_error(rule.sql_predicate, dialect=dialect, as_condition=True):
            issues.append(
                HealthIssue(
                    severity="error",
                    code="invalid_rule_sql",
                    item_type="rule",
                    item_id=str(rule.id),
                    item_name=rule.name,
                    message=f"The condition for “{rule.name}” {reason}.",
                )
            )

    for rel in relationships:
        if reason := _parse_error(rel.join_sql, dialect=dialect, as_condition=True):
            issues.append(
                HealthIssue(
                    severity="error",
                    code="invalid_join_sql",
                    item_type="relationship",
                    item_id=str(rel.id),
                    item_name=rel.relation_name,
                    message=f"The join for “{rel.relation_name}” {reason}.",
                )
            )

    root_concepts = [c for c in concepts if c.parent_concept_id is None]
    if len(root_concepts) > 1 and not relationships:
        issues.append(
            HealthIssue(
                severity="warning",
                code="no_relationships",
                item_type="model",
                message="No relationships are defined, so questions that span tables cannot be joined.",
            )
        )
    if golden_query_count == 0:
        issues.append(
            HealthIssue(
                severity="warning",
                code="no_verified_examples",
                item_type="model",
                message="No verified example questions yet. Saving a few good answers makes similar questions more reliable.",
            )
        )

    errors = sum(1 for i in issues if i.severity == "error")
    warnings = len(issues) - errors
    return OntologyHealthReport(
        version_id=str(version_id),
        status="blocked" if errors else ("needs_attention" if warnings else "ready"),
        error_count=errors,
        warning_count=warnings,
        issues=issues,
    )


async def check_version_health(db: AsyncSession, version: OntologyVersion) -> OntologyHealthReport:
    source = await db.get(DataSource, version.data_source_id)
    dialect = source.dialect if source else "postgres"

    async def _items[M: (Concept, SqlAttribute, BusinessRule, Relationship)](
        model: type[M],
    ) -> list[M]:
        return list((await db.scalars(select(model).where(model.version_id == version.id))).all())

    golden_count = await db.scalar(
        select(func.count()).select_from(GoldenQuery).where(GoldenQuery.version_id == version.id)
    )
    return assess_ontology_health(
        version_id=version.id,
        dialect=dialect,
        concepts=await _items(Concept),
        attributes=await _items(SqlAttribute),
        rules=await _items(BusinessRule),
        relationships=await _items(Relationship),
        golden_query_count=int(golden_count or 0),
    )
