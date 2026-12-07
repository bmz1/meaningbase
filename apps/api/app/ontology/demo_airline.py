"""Single source of truth for the whiteboard Airline demo ontology & B2B2B tenant policies.

Kept in the ontology domain layer so API routes, SQL engine, retriever, and security evals
all depend downward on one canonical definition without upward `api` imports or drift.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from app.llm.decisions import OntologyCandidate
from app.sql_engine.guard import (
    ColumnFilterRule,
    Dialect,
    TableIsolationRule,
    TenantPolicySpec,
)
from app.types import (
    BusinessRuleDetail,
    ConceptDetail,
    DemoOntologyPayload,
    DemoTableDetail,
    ExecutionMode,
    MetricDetail,
    RelationshipDetail,
)

__all__ = [
    "DEMO_BUSINESS_RULES",
    "DEMO_CONCEPTS",
    "DEMO_METRICS",
    "DEMO_RELATIONSHIPS",
    "DEMO_TABLES",
    "get_demo_airline_ontology",
    "get_demo_airline_policy",
    "get_demo_candidates_and_details",
]

DEMO_TABLES: tuple[DemoTableDetail, ...] = (
    {
        "name": "tbl_booking",
        "dialect": "postgres",
        "audience": "b2b2b_exposed",
        "isolation_mode": "direct",
        "tenant_field": "airline_org_id",
    },
    {
        "name": "tbl_flight",
        "dialect": "postgres",
        "audience": "b2b2b_exposed",
        "isolation_mode": "direct",
        "tenant_field": "airline_org_id",
    },
    {
        "name": "tbl_booking_segments",
        "dialect": "postgres",
        "audience": "b2b2b_exposed",
        "isolation_mode": "inherited",
        "tenant_field": "via tbl_booking.id",
    },
    {
        "name": "tbl_passenger",
        "dialect": "postgres",
        "audience": "b2b2b_exposed",
        "isolation_mode": "direct",
        "tenant_field": "airline_org_id",
    },
    {
        "name": "ref_airports",
        "dialect": "postgres",
        "audience": "b2b2b_exposed",
        "isolation_mode": "shared_reference",
        "tenant_field": None,
    },
    {
        "name": "internal_billing",
        "dialect": "postgres",
        "audience": "internal_only",
        "isolation_mode": "blocked",
        "tenant_field": None,
    },
    {
        "name": "flight_delay_events",
        "dialect": "clickhouse",
        "audience": "b2b2b_exposed",
        "isolation_mode": "direct",
        "tenant_field": "airline_org_id",
    },
    {
        "name": "internal_platform_usage_events",
        "dialect": "clickhouse",
        "audience": "internal_only",
        "isolation_mode": "blocked",
        "tenant_field": None,
    },
)

DEMO_CONCEPTS: tuple[ConceptDetail, ...] = (
    {
        "id": "c_booking",
        "name": "Booking",
        "parent": None,
        "table": "tbl_booking",
        "subtype_filter": None,
        "status": "certified",
        "audience": "b2b2b_exposed",
        "description": "A customer reservation across one or more flight segments (tbl_booking).",
    },
    {
        "id": "c_first_class",
        "name": "First Class Booking",
        "parent": "Booking",
        "table": "tbl_booking",
        "subtype_filter": "tbl_booking.cabin_class = 'FIRST'",
        "status": "certified",
        "audience": "b2b2b_exposed",
        "description": "Subclass of Booking restricted to First Class cabin inventory (cabin_class = 'FIRST').",
    },
    {
        "id": "c_flight",
        "name": "Flight",
        "parent": None,
        "table": "tbl_flight",
        "subtype_filter": None,
        "status": "certified",
        "audience": "b2b2b_exposed",
        "description": "Scheduled or delayed flight leg with departure_time, arrival_time, origin_airport, dest_airport.",
    },
    {
        "id": "c_person",
        "name": "Person",
        "parent": None,
        "table": "tbl_passenger",
        "subtype_filter": None,
        "status": "certified",
        "audience": "b2b2b_exposed",
        "description": "Superclass covering passengers and airline staff.",
    },
    {
        "id": "c_passenger",
        "name": "Passenger",
        "parent": "Person",
        "table": "tbl_passenger",
        "subtype_filter": "tbl_passenger.person_type = 'passenger'",
        "status": "certified",
        "audience": "b2b2b_exposed",
        "description": "External paying traveler linked to bookings.",
    },
    {
        "id": "c_employee",
        "name": "Employee",
        "parent": "Person",
        "table": "tbl_passenger",
        "subtype_filter": "tbl_passenger.person_type = 'employee'",
        "status": "certified",
        "audience": "b2b2b_exposed",
        "description": "Internal airline staff member.",
    },
    {
        "id": "c_delay_event",
        "name": "Flight Delay Event",
        "parent": None,
        "table": "flight_delay_events",
        "subtype_filter": None,
        "status": "certified",
        "audience": "b2b2b_exposed",
        "description": "ClickHouse OLAP telemetry stream of flight delay_minutes and delay_reason by cabin_impacted.",
    },
    {
        "id": "c_platform_mrr",
        "name": "Platform MRR & Margin",
        "parent": None,
        "table": "internal_billing",
        "subtype_filter": None,
        "status": "certified",
        "audience": "internal_only",
        "description": "Internal SaaS subscription platform_mrr_usd and infra_cost_usd per airline customer.",
    },
)

DEMO_BUSINESS_RULES: tuple[BusinessRuleDetail, ...] = (
    {
        "id": "r_at_risk_connection",
        "name": "At-Risk Connection",
        "applies_to": ["Booking", "Flight"],
        "status": "certified",
        "audience": "b2b2b_exposed",
        "description": (
            "A multi-segment booking where the gap between segment N arrival_time and "
            "segment N+1 departure_time is less than the connecting airport's min_connection_minutes."
        ),
        "sql_predicate": (
            "EXTRACT(EPOCH FROM (f2.departure_time - f1.arrival_time)) / 60 "
            "< a.min_connection_minutes"
        ),
    },
)

DEMO_METRICS: tuple[MetricDetail, ...] = (
    {
        "id": "m_avg_delay",
        "name": "Average Flight Delay Minutes",
        "dialect": "clickhouse",
        "status": "certified",
        "audience": "b2b2b_exposed",
        "description": "Average delay_minutes across flight_delay_events.",
        "sql_expression": "round(avg(delay_minutes), 1)",
    },
    {
        "id": "m_gross_margin",
        "name": "Platform Gross Margin USD",
        "dialect": "postgres",
        "status": "certified",
        "audience": "internal_only",
        "description": "Internal MRR minus infrastructure cost from internal_billing.",
        "sql_expression": "SUM(internal_billing.platform_mrr_usd - internal_billing.infra_cost_usd)",
    },
)

DEMO_RELATIONSHIPS: tuple[RelationshipDetail, ...] = (
    {
        "from": "Booking",
        "to": "Flight",
        "relation_name": "has_flight_segments",
        "join_sql": (
            "tbl_booking_segments.booking_id = tbl_booking.id AND "
            "tbl_flight.id = tbl_booking_segments.flight_id"
        ),
        "audience": "b2b2b_exposed",
    },
    {
        "from": "Flight",
        "to": "Airport",
        "relation_name": "connects_at_airport",
        "join_sql": "ref_airports.airport_code = tbl_flight.dest_airport",
        "audience": "b2b2b_exposed",
    },
    {
        "from": "Booking",
        "to": "Passenger",
        "relation_name": "booked_by",
        "join_sql": "tbl_booking.passenger_id = tbl_passenger.id",
        "audience": "b2b2b_exposed",
    },
)


def get_demo_airline_policy(dialect: Dialect = "postgres") -> TenantPolicySpec:
    if dialect == "clickhouse":
        return TenantPolicySpec(
            strategy="row_column",
            required_claims=["airline_org_id"],
            tables={
                "flight_delay_events": TableIsolationRule(
                    mode="direct",
                    filters=[
                        ColumnFilterRule(
                            column="airline_org_id", op="eq", claim="airline_org_id"
                        )
                    ],
                ),
                "internal_platform_usage_events": TableIsolationRule(mode="blocked"),
            },
        )

    return TenantPolicySpec(
        strategy="row_column",
        required_claims=["airline_org_id"],
        optional_claims=["allowed_regions"],
        tables={
            "tbl_booking": TableIsolationRule(
                mode="direct",
                filters=[
                    ColumnFilterRule(column="airline_org_id", op="eq", claim="airline_org_id")
                ],
            ),
            "tbl_flight": TableIsolationRule(
                mode="direct",
                filters=[
                    ColumnFilterRule(column="airline_org_id", op="eq", claim="airline_org_id")
                ],
            ),
            "tbl_passenger": TableIsolationRule(
                mode="direct",
                filters=[
                    ColumnFilterRule(column="airline_org_id", op="eq", claim="airline_org_id"),
                    ColumnFilterRule(
                        column="region", op="in", claim="allowed_regions", optional=True
                    ),
                ],
            ),
            "tbl_booking_segments": TableIsolationRule(
                mode="inherited",
                parent_table="tbl_booking",
                join_on="tbl_booking_segments.booking_id = tbl_booking.id",
            ),
            "ref_airports": TableIsolationRule(mode="shared_reference"),
            "internal_billing": TableIsolationRule(mode="blocked"),
        },
    )


def _filter_by_audience[T: Mapping[str, Any]](
    items: tuple[T, ...],
    execution_mode: ExecutionMode,
) -> list[T]:
    if execution_mode == "b2b2b":
        return [item for item in items if item["audience"] == "b2b2b_exposed"]
    return list(items)


def get_demo_airline_ontology(
    execution_mode: ExecutionMode,
    end_tenant_id: str | None = None,
) -> DemoOntologyPayload:
    """Return the audience-filtered whiteboard airline ontology payload."""
    return {
        "execution_mode": execution_mode,
        "end_tenant_id": end_tenant_id,
        "tables": _filter_by_audience(DEMO_TABLES, execution_mode),
        "concepts": _filter_by_audience(DEMO_CONCEPTS, execution_mode),
        "business_rules": _filter_by_audience(DEMO_BUSINESS_RULES, execution_mode),
        "sample_question": "What first class bookings have at-risk connections?",
    }


def get_demo_candidates_and_details(
    execution_mode: ExecutionMode,
) -> tuple[
    list[OntologyCandidate],
    list[ConceptDetail],
    list[BusinessRuleDetail],
    list[MetricDetail],
    list[RelationshipDetail],
]:
    concepts = _filter_by_audience(DEMO_CONCEPTS, execution_mode)
    rules = _filter_by_audience(DEMO_BUSINESS_RULES, execution_mode)
    metrics = _filter_by_audience(DEMO_METRICS, execution_mode)
    relationships = _filter_by_audience(DEMO_RELATIONSHIPS, execution_mode)

    candidates: list[OntologyCandidate] = []
    for c in concepts:
        candidates.append(
            OntologyCandidate(
                id=c["id"],
                kind="concept",
                name=c["name"],
                summary=f"{c['description']} (table={c['table']})",
                status=c["status"],
            )
        )
    for r in rules:
        candidates.append(
            OntologyCandidate(
                id=r["id"],
                kind="business_rule",
                name=r["name"],
                summary=f"{r['description']} SQL: {r['sql_predicate']}",
                status=r["status"],
            )
        )
    for m in metrics:
        candidates.append(
            OntologyCandidate(
                id=m["id"],
                kind="sql_attribute",
                name=m["name"],
                summary=f"{m['description']} SQL: {m['sql_expression']}",
                status=m["status"],
            )
        )

    return candidates, concepts, rules, metrics, relationships
