"""Centralized domain type aliases and structured TypedDict contracts for meaningbase."""

from __future__ import annotations

from typing import Literal, NotRequired, TypedDict

__all__ = [
    "AggregationType",
    "AttackCategory",
    "Audience",
    "BusinessRuleDetail",
    "Cardinality",
    "CertStatus",
    "ConceptDetail",
    "DecisionAnswer",
    "DemoOntologyPayload",
    "DemoTableDetail",
    "Dialect",
    "ExecutionMode",
    "IsolationStrategy",
    "MetricDetail",
    "RelationshipDetail",
    "TableIsolationMode",
]

Dialect = Literal["postgres", "clickhouse"]
ExecutionMode = Literal["internal", "b2b2b"]
Audience = Literal["internal_only", "b2b2b_exposed"]
CertStatus = Literal["draft", "certified"]
TableIsolationMode = Literal["direct", "inherited", "shared_reference", "blocked"]
IsolationStrategy = Literal["row_column", "schema_per_tenant", "database_per_tenant"]
AggregationType = Literal["measure", "dimension", "ratio"]
Cardinality = Literal["1:1", "1:N", "N:1", "N:M"]

AttackCategory = Literal[
    "sql_tenant_bypass",
    "inherited_isolation",
    "internal_table_leak",
    "system_catalog_escape",
    "clickhouse_func_escape",
    "mutation_injection",
    "jwt_claim_pinning",
    "cache_isolation",
]


class DecisionAnswer(TypedDict, total=False):
    """Normalized answer object returned by a DecisionProvider for one question."""

    name: str
    noul: float
    probability: float
    score: float
    choice: str


class DemoTableDetail(TypedDict):
    name: str
    dialect: Dialect
    audience: Audience
    isolation_mode: TableIsolationMode
    tenant_field: str | None


class ConceptDetail(TypedDict):
    id: str
    name: str
    parent: str | None
    table: str
    subtype_filter: str | None
    status: CertStatus
    audience: Audience
    description: str


class BusinessRuleDetail(TypedDict, total=False):
    id: str
    name: str
    applies_to: list[str]
    status: CertStatus
    audience: Audience
    description: str
    sql_predicate: str


class MetricDetail(TypedDict):
    id: str
    name: str
    dialect: Dialect
    status: CertStatus
    audience: Audience
    description: str
    sql_expression: str
    concept: NotRequired[str | None]


RelationshipDetail = TypedDict(
    "RelationshipDetail",
    {
        "from": str,
        "to": str,
        "relation_name": str,
        "join_sql": str,
        "audience": Audience,
    },
)


class DemoOntologyPayload(TypedDict):
    execution_mode: ExecutionMode
    end_tenant_id: str | None
    tables: list[DemoTableDetail]
    concepts: list[ConceptDetail]
    business_rules: list[BusinessRuleDetail]
    sample_question: str
