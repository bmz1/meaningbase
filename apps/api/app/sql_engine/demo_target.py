"""Bundled sample airline target: fixture ontology, policy, sample connectors, offline SQL.

Everything specific to the sample airline lives here (and in `app.ontology.demo_airline`), so
the generic ask pipeline never sees airline keywords, demo policies, or sample DSNs.
"""

from __future__ import annotations

from collections.abc import Callable

from app.config import get_settings
from app.connectors.base import DatabaseConnector
from app.connectors.clickhouse import ClickHouseConnector
from app.connectors.postgres import PostgresConnector
from app.llm.providers import LlmClient
from app.ontology.demo_airline import get_demo_airline_policy, get_demo_candidates_and_details
from app.sql_engine.ask_target import AskTarget
from app.sql_engine.retriever import GoldenExample, RetrievedOntologyContext
from app.sql_engine.synthesis import LlmSqlSynthesizer, SqlSynthesizer, SynthesisResult
from app.types import Dialect, ExecutionMode

__all__ = [
    "DEMO_VERSION_KEY",
    "SAMPLE_VERSION_KEY",
    "DemoAirlineSqlSynthesizer",
    "build_demo_ask_target",
    "build_demo_retrieval_context",
    "build_demo_synthesizer",
]

DEMO_VERSION_KEY = "demo-v1"
SAMPLE_VERSION_KEY = "sample-airline-v1"

_AT_RISK_SQL = (
    "SELECT b.booking_ref, p.full_name, f1.flight_number AS leg1, f2.flight_number AS leg2, "
    "f1.dest_airport AS hub, "
    "ROUND(EXTRACT(EPOCH FROM (f2.departure_time - f1.arrival_time)) / 60) AS connection_minutes, "
    "a.min_connection_minutes "
    "FROM tbl_booking b "
    "JOIN tbl_passenger p ON p.id = b.passenger_id "
    "JOIN tbl_booking_segments s1 ON s1.booking_id = b.id AND s1.segment_order = 1 "
    "JOIN tbl_booking_segments s2 ON s2.booking_id = b.id AND s2.segment_order = 2 "
    "JOIN tbl_flight f1 ON f1.id = s1.flight_id "
    "JOIN tbl_flight f2 ON f2.id = s2.flight_id "
    "JOIN ref_airports a ON a.airport_code = f1.dest_airport "
    "WHERE b.cabin_class = 'FIRST' "
    "AND EXTRACT(EPOCH FROM (f2.departure_time - f1.arrival_time)) / 60 < a.min_connection_minutes"
)
_DELAY_SQL = (
    "SELECT delay_reason, count() AS event_count, round(avg(delay_minutes), 1) AS avg_delay_min "
    "FROM flight_delay_events "
    "GROUP BY delay_reason "
    "ORDER BY avg_delay_min DESC"
)
_MARGIN_SQL = (
    "SELECT airline_org_id, billing_month, platform_mrr_usd, infra_cost_usd, "
    "(platform_mrr_usd - infra_cost_usd) AS gross_margin_usd "
    "FROM internal_billing ORDER BY gross_margin_usd DESC"
)

_DEMO_GOLDEN_EXAMPLES = (
    GoldenExample(
        id="demo-golden-at-risk",
        question="What first class bookings have at-risk connections?",
        certified_sql=_AT_RISK_SQL,
        dialect="postgres",
        execution_mode="b2b2b",
    ),
    GoldenExample(
        id="demo-golden-delays",
        question="What are the average flight delay minutes by delay reason?",
        certified_sql=_DELAY_SQL,
        dialect="clickhouse",
        execution_mode="b2b2b",
    ),
    GoldenExample(
        id="demo-golden-margin",
        question="Show platform gross margin and MRR by airline",
        certified_sql=_MARGIN_SQL,
        dialect="postgres",
        execution_mode="internal",
    ),
)

_BILLING_TERMS = ("mrr", "margin", "billing", "infra cost")
_DELAY_TERMS = ("delay", "weather", "atc", "deicing")


def build_demo_retrieval_context(execution_mode: ExecutionMode) -> RetrievedOntologyContext:
    """In-memory sample airline ontology context derived from the canonical fixtures."""
    candidates, concepts, rules, metrics, relationships = get_demo_candidates_and_details(
        execution_mode
    )
    return RetrievedOntologyContext(
        candidates=candidates,
        concepts_detail=concepts,
        rules_detail=rules,
        metrics_detail=metrics,
        relationships_detail=relationships,
        golden_examples=[
            ex
            for ex in _DEMO_GOLDEN_EXAMPLES
            if execution_mode == "internal" or ex.execution_mode == "b2b2b"
        ],
    )


def _sample_connector(dialect: Dialect) -> DatabaseConnector:
    settings = get_settings()
    if dialect == "postgres":
        return PostgresConnector(dsn=settings.sample_postgres_dsn)
    return ClickHouseConnector(
        host=settings.sample_clickhouse_host,
        port=settings.sample_clickhouse_port,
        username=settings.sample_clickhouse_user,
        password=settings.sample_clickhouse_password.get_secret_value(),
        database=settings.sample_clickhouse_database,
    )


def build_demo_ask_target(
    execution_mode: ExecutionMode,
    *,
    version_key: str = DEMO_VERSION_KEY,
    connector: DatabaseConnector | None = None,
) -> AskTarget:
    """Target for the bundled sample airline; `connector` overrides the sample databases."""
    connector_for: Callable[[Dialect], DatabaseConnector] = (
        (lambda _dialect: connector) if connector is not None else _sample_connector
    )
    return AskTarget(
        context=build_demo_retrieval_context(execution_mode),
        version_key=version_key,
        policy_for=get_demo_airline_policy,
        connector_for=connector_for,
    )


def _normalized(question: str) -> str:
    return question.lower().replace("-", " ")


class DemoAirlineSqlSynthesizer:
    """Deterministic offline synthesizer for the sample questions when no model is configured."""

    model_slug = "sample-fixtures"

    def unavailable_reason(self, question: str) -> str | None:
        q = _normalized(question)
        supported = any(t in q for t in (*_BILLING_TERMS, *_DELAY_TERMS)) or (
            "first class" in q and "connection" in q
        )
        return None if supported else "Try one of the sample questions or connect your own data source."

    async def synthesize(
        self,
        question: str,
        dialect: Dialect,
        context: RetrievedOntologyContext,
        selected_ids: set[str],
    ) -> SynthesisResult:
        q = _normalized(question)

        if any(k in q for k in _BILLING_TERMS):
            return SynthesisResult(
                sql=_MARGIN_SQL,
                explanation=(
                    "Computed SaaS platform gross margin using the internal_only Platform MRR & Margin concept."
                ),
                concepts_used=["Platform MRR & Margin"],
            )

        if dialect == "clickhouse" or any(k in q for k in _DELAY_TERMS):
            return SynthesisResult(
                sql=_DELAY_SQL,
                explanation=(
                    "Aggregated ClickHouse Flight Delay Events by delay_reason using Average Flight Delay Minutes."
                ),
                concepts_used=["Flight Delay Event"],
            )

        return SynthesisResult(
            sql=_AT_RISK_SQL,
            explanation=(
                "Expanded 'First Class Booking' (cabin_class = 'FIRST') and applied the certified "
                "'At-Risk Connection' rule comparing segment transfer time against airport min_connection_minutes."
            ),
            concepts_used=["First Class Booking", "Booking", "Flight", "Passenger"],
            rules_used=["At-Risk Connection"],
        )


def build_demo_synthesizer(llm_client: LlmClient) -> SqlSynthesizer:
    """Use the configured model for the sample; fall back to fixtures when none is configured."""
    if llm_client.is_configured:
        return LlmSqlSynthesizer(llm_client)
    return DemoAirlineSqlSynthesizer()
