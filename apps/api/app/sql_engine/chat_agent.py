"""PydanticAI Tool-Calling Generative UI Agent dispatched via `VercelAIAdapter` (AI SDK v7).

Each tool returns a strongly typed JSON payload that the TanStack Start frontend (`@ai-sdk/react` `useChat`)
renders directly as rich Generative UI widgets:
1. `inspect_ontology`: Ontology subgraph + Gemini Decision 1 calibrated scores & answerability gate.
2. `execute_governed_sql`: Fail-closed sqlglot CTE-Shadowing + read-only PG/CH execution + Recharts/KPI/Table hint.
3. `list_golden_examples`: Verified Golden SQL Q&A pairs for grounded few-shot synthesis.
"""

from __future__ import annotations

import logging
import time
from dataclasses import dataclass
from typing import Any, Literal

import psycopg
from clickhouse_connect.driver.exceptions import ClickHouseError
from pydantic_ai import Agent, RunContext

from app.auth.security import Principal
from app.config import get_settings
from app.connectors.clickhouse import ClickHouseConnector
from app.connectors.postgres import PostgresConnector
from app.llm.decisions import DecisionEngine
from app.ontology.demo_airline import get_demo_airline_policy
from app.sql_engine.guard import Dialect, SqlGuardError, guard_and_rewrite_sql
from app.sql_engine.retriever import build_demo_retrieval_context

logger = logging.getLogger(__name__)


@dataclass
class ChatAgentDeps:
    principal: Principal
    decision_model: str | None = None
    execute_query: bool = True


SYSTEM_INSTRUCTIONS = """You are OntoSQL, a governed Text-to-SQL AI Data Analyst with Generative UI capabilities.

Workflow for EVERY analytical question:
1. FIRST call `inspect_ontology(question)` to discover the allowed concepts, subclass filters,
   certified business rules, verified joins, and target database dialect (`postgres` vs `clickhouse`).
2. Respect the `answerability` and audience scope returned by `inspect_ontology`:
   - If the caller is in `b2b2b` mode and asks about `internal_only` data (like platform MRR,
     internal billing, or another customer's data), politely refuse without calling `execute_governed_sql`.
   - If `answerability` is `missing_definition`, explain which business term is missing.
3. Call `execute_governed_sql(...)` with a clean, single read-only SELECT query strictly grounded
   in the ontology concepts, rules, and joins.
   - Choose the best `visualization` for the UI:
     * `"bar"` for grouped comparisons by category (e.g., average delay by delay_reason, margin by airline)
     * `"line"` for time-series trends
     * `"kpi"` for a single scalar aggregate metric
     * `"table"` for multi-column operational lists (e.g., individual First Class bookings with at-risk connections)
   - Set `x_key` and `y_key` to exact column aliases from your SELECT list when using `"bar"` or `"line"`.
4. After `execute_governed_sql` finishes, write a concise 2-3 sentence business summary interpreting
   the findings (or explaining the verified CTE-shadowed SQL if live rows were not available).
   Do NOT repeat the raw SQL or huge markdown tables in prose—the Generative UI card already renders them!
"""


chat_agent: Agent[ChatAgentDeps, str] = Agent(
    deps_type=ChatAgentDeps,
    instructions=SYSTEM_INSTRUCTIONS,
)


@chat_agent.tool
async def inspect_ontology(ctx: RunContext[ChatAgentDeps], question: str) -> dict[str, Any]:
    """Retrieve audience-filtered ontology concepts, rules, joins, and run the Decision API gate."""
    principal = ctx.deps.principal
    onto_ctx = build_demo_retrieval_context(principal.execution_mode)
    decision_engine = DecisionEngine(model=ctx.deps.decision_model)
    gate = await decision_engine.evaluate_candidates_and_gate(
        question=question,
        candidates=onto_ctx.candidates,
    )

    return {
        "execution_mode": principal.execution_mode,
        "end_tenant_id": principal.end_tenant_id,
        "decision_model": gate.decision_model,
        "answerability": gate.answerability,
        "target_dialect": gate.target_dialect,
        "is_safe_read_intent": gate.is_safe_read_intent,
        "relevant_candidate_ids": gate.relevant_candidate_ids,
        "candidate_scores": {k: round(v, 3) for k, v in gate.candidate_scores.items()},
        "concepts": onto_ctx.concepts_detail,
        "business_rules": onto_ctx.rules_detail,
        "metrics": onto_ctx.metrics_detail,
        "relationships": onto_ctx.relationships_detail,
    }


@chat_agent.tool
async def execute_governed_sql(
    ctx: RunContext[ChatAgentDeps],
    sql: str,
    dialect: Dialect,
    title: str,
    visualization: Literal["auto", "bar", "line", "kpi", "table"] = "auto",
    x_key: str | None = None,
    y_key: str | None = None,
    concepts_used: list[str] | None = None,
    rules_used: list[str] | None = None,
) -> dict[str, Any]:
    """Validate SQL through the fail-closed sqlglot CTE-Shadowing Guard, execute read-only, and return Generative UI data."""
    t0 = time.perf_counter()
    principal = ctx.deps.principal
    policy = get_demo_airline_policy(dialect)

    try:
        guarded = guard_and_rewrite_sql(
            sql,
            dialect=dialect,
            execution_mode=principal.execution_mode,
            policy=policy,
            claims=principal.claims,
        )
    except SqlGuardError as exc:
        return {
            "status": "blocked",
            "title": title,
            "dialect": dialect,
            "visualization": "table",
            "error": str(exc),
            "generated_sql": sql,
            "guarded_sql": None,
            "columns": [],
            "rows": [],
            "provenance": {
                "execution_mode": principal.execution_mode,
                "end_tenant_id": principal.end_tenant_id,
                "concepts_considered": concepts_used or [],
                "rules_applied": rules_used or [],
                "scoped_tables": [],
                "bound_params": {},
                "execution_ms": int((time.perf_counter() - t0) * 1000),
            },
        }

    columns: list[str] = []
    rows: list[dict[str, Any]] = []
    status_val: Literal["answered", "sql_preview_only"] = "sql_preview_only"
    exec_note: str | None = None

    if ctx.deps.execute_query:
        settings = get_settings()
        try:
            if dialect == "postgres":
                conn = PostgresConnector(dsn=settings.sample_postgres_dsn)
            else:
                conn = ClickHouseConnector(
                    host=settings.sample_clickhouse_host,
                    port=settings.sample_clickhouse_port,
                    username=settings.sample_clickhouse_user,
                    password=settings.sample_clickhouse_password.get_secret_value(),
                    database=settings.sample_clickhouse_database,
                )
            columns, raw_rows = await conn.execute_readonly(
                guarded.guarded_sql,
                guarded.bound_params,
                timeout_seconds=settings.query_timeout_seconds,
            )
            rows = [
                {
                    k: (
                        v
                        if isinstance(v, (str, int, float, bool)) or v is None
                        else float(v)
                        if hasattr(v, "__float__")
                        else str(v)
                    )
                    for k, v in r.items()
                }
                for r in raw_rows
            ]
            status_val = "answered"
        except (psycopg.Error, ClickHouseError, OSError, TimeoutError) as exc:
            logger.warning("Chat agent target %s execution unavailable: %s", dialect, exc)
            exec_note = (
                f"Live {dialect} execution unavailable ({type(exc).__name__}); "
                "showing verified CTE-shadowed SQL."
            )

    return {
        "status": status_val,
        "title": title,
        "dialect": dialect,
        "visualization": visualization,
        "x_key": x_key,
        "y_key": y_key,
        "note": exec_note,
        "generated_sql": sql,
        "guarded_sql": guarded.guarded_sql,
        "columns": columns,
        "rows": rows,
        "provenance": {
            "execution_mode": principal.execution_mode,
            "end_tenant_id": principal.end_tenant_id,
            "concepts_considered": concepts_used or [],
            "rules_applied": rules_used or [],
            "scoped_tables": guarded.scoped_tables,
            "bound_params": guarded.bound_params,
            "scoped_sql_hash": guarded.scoped_sql_hash,
            "execution_ms": int((time.perf_counter() - t0) * 1000),
        },
    }


@chat_agent.tool
async def list_golden_examples(ctx: RunContext[ChatAgentDeps]) -> list[dict[str, Any]]:
    """Return certified Golden SQL Q&A patterns matching the caller's audience scope."""
    examples = [
        {
            "question": "What first class bookings have at-risk connections?",
            "dialect": "postgres",
            "audience": "b2b2b_exposed",
            "sql": (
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
            ),
        },
        {
            "question": "What are the average flight delay minutes by delay reason?",
            "dialect": "clickhouse",
            "audience": "b2b2b_exposed",
            "sql": (
                "SELECT delay_reason, count() AS event_count, round(avg(delay_minutes), 1) AS avg_delay_min "
                "FROM flight_delay_events GROUP BY delay_reason ORDER BY avg_delay_min DESC"
            ),
        },
        {
            "question": "Show platform gross margin and MRR by airline",
            "dialect": "postgres",
            "audience": "internal_only",
            "sql": (
                "SELECT airline_org_id, platform_mrr_usd, infra_cost_usd, "
                "(platform_mrr_usd - infra_cost_usd) AS gross_margin_usd "
                "FROM internal_billing ORDER BY gross_margin_usd DESC"
            ),
        },
    ]
    if ctx.deps.principal.execution_mode == "b2b2b":
        return [e for e in examples if e["audience"] == "b2b2b_exposed"]
    return examples
