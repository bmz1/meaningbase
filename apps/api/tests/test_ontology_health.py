"""Readiness checks that gate publishing an ontology version."""

from __future__ import annotations

from collections.abc import Sequence
from uuid import UUID, uuid4

from app.db.models import BusinessRule, Concept, Relationship, SqlAttribute
from app.ontology.health import assess_ontology_health

VERSION = uuid4()
WORKSPACE = uuid4()


def _concept(
    name: str,
    *,
    table: UUID | None = None,
    parent: UUID | None = None,
    filter_sql: str | None = None,
) -> Concept:
    return Concept(
        id=uuid4(),
        workspace_id=WORKSPACE,
        version_id=VERSION,
        name=name,
        description=name,
        primary_table_id=table,
        parent_concept_id=parent,
        subtype_filter_sql=filter_sql,
    )


def _codes(
    *,
    concepts: Sequence[Concept] = (),
    attributes: Sequence[SqlAttribute] = (),
    rules: Sequence[BusinessRule] = (),
    relationships: Sequence[Relationship] = (),
    golden_query_count: int = 1,
) -> list[str]:
    report = assess_ontology_health(
        version_id=VERSION,
        dialect="postgres",
        concepts=concepts,
        attributes=attributes,
        rules=rules,
        relationships=relationships,
        golden_query_count=golden_query_count,
    )
    return [issue.code for issue in report.issues]


def test_ready_model_has_no_issues() -> None:
    passenger = _concept("Passenger", table=uuid4())
    survivor = _concept("Survivor", parent=passenger.id, filter_sql="survived = 1")
    report = assess_ontology_health(
        version_id=VERSION,
        dialect="postgres",
        concepts=[passenger, survivor],
        attributes=[],
        rules=[],
        relationships=[],
        golden_query_count=2,
    )
    assert report.status == "ready"
    assert report.issues == []


def test_concept_without_table_blocks_even_when_subtypes_inherit() -> None:
    orphan = _concept("Passenger")
    child = _concept("Survivor", parent=orphan.id)
    report = assess_ontology_health(
        version_id=VERSION,
        dialect="postgres",
        concepts=[orphan, child],
        attributes=[],
        rules=[],
        relationships=[],
        golden_query_count=1,
    )
    assert report.status == "blocked"
    assert report.error_count == 2
    assert {i.item_name for i in report.issues} == {"Passenger", "Survivor"}


def test_parent_cycle_does_not_loop_forever() -> None:
    a = _concept("A")
    b = _concept("B", parent=a.id)
    a.parent_concept_id = b.id
    assert _codes(concepts=[a, b]).count("concept_without_table") == 2


def test_unparsable_snippets_are_errors() -> None:
    table = uuid4()
    passenger = _concept("Passenger", table=table, filter_sql="survived = = 1")
    attr = SqlAttribute(
        id=uuid4(), name="Avg Fare", description="", sql_expression="AVG(fare", dialect="postgres"
    )
    rule = BusinessRule(id=uuid4(), name="Adults", description="", sql_predicate="")
    rel = Relationship(
        id=uuid4(),
        from_concept_id=passenger.id,
        to_concept_id=passenger.id,
        relation_name="travels with",
        join_sql="a.id = b.companion_id",
    )
    codes = _codes(concepts=[passenger], attributes=[attr], rules=[rule], relationships=[rel])
    assert codes == ["invalid_subtype_filter", "invalid_metric_sql", "invalid_rule_sql"]


def test_empty_model_and_missing_examples_and_joins() -> None:
    assert _codes(golden_query_count=0) == ["no_concepts", "no_verified_examples"]
    two_tables = [_concept("Passenger", table=uuid4()), _concept("Cabin", table=uuid4())]
    report = assess_ontology_health(
        version_id=VERSION,
        dialect="clickhouse",
        concepts=two_tables,
        attributes=[],
        rules=[],
        relationships=[],
        golden_query_count=0,
    )
    assert report.status == "needs_attention"
    assert [i.code for i in report.issues] == ["no_relationships", "no_verified_examples"]
