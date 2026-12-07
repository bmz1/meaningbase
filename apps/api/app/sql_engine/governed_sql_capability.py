"""Governed SQL execution as a reusable pydantic-ai capability.

The only path from an agent to a database: every statement goes through the fail-closed
`guard_and_rewrite_sql` CTE-shadowing guard with the bound target's tenant policy, then runs
read-only on the target's connector.
"""

from __future__ import annotations

import logging
import time
from typing import Any, Literal

import psycopg
from clickhouse_connect.driver.exceptions import ClickHouseError
from pydantic_ai import RunContext
from pydantic_ai.capabilities import Capability

from app.config import get_settings
from app.sql_engine.answer_trust import assess_answer_trust
from app.sql_engine.guard import Dialect, SqlGuardError, guard_and_rewrite_sql
from app.sql_engine.ontology_capability import OntologyDeps

__all__ = ["execute_governed_sql", "governed_sql_capability"]

logger = logging.getLogger(__name__)

GOVERNED_SQL_INSTRUCTIONS = """Run queries only with `execute_governed_sql`: one read-only SELECT
grounded in what the ontology tools returned. List every concept, metric and term the query relies
on in `concepts_used` (exact model names); answers are labelled by how reviewed those are. A guard rewrites it for the caller's tenant scope and
may block it; if blocked, explain why in plain words rather than retrying a workaround.
Choose `visualization`: "bar" for category comparisons, "line" for time series, "kpi" for a single
number, "table" for row lists. Set `x_key` / `y_key` to exact SELECT aliases."""


governed_sql_capability: Capability[OntologyDeps] = Capability(
    id="governed_sql",
    instructions=GOVERNED_SQL_INSTRUCTIONS,
    description="Execute read-only SQL through the fail-closed tenant guard.",
)


def _json_safe(value: Any) -> Any:
    if isinstance(value, (str, int, float, bool)) or value is None:
        return value
    if hasattr(value, "__float__"):
        return float(value)
    return str(value)


@governed_sql_capability.tool
async def execute_governed_sql(
    ctx: RunContext[OntologyDeps],
    sql: str,
    dialect: Dialect,
    title: str,
    visualization: Literal["auto", "bar", "line", "kpi", "table"] = "auto",
    x_key: str | None = None,
    y_key: str | None = None,
    concepts_used: list[str] | None = None,
    rules_used: list[str] | None = None,
) -> dict[str, Any]:
    """Validate SQL through the fail-closed CTE-shadowing guard, run it read-only, return results."""
    t0 = time.perf_counter()
    deps = ctx.deps
    principal = deps.principal
    # A source-bound chat always runs in its source's dialect, whatever the model asked for.
    run_dialect: Dialect = deps.fixed_dialect or dialect
    provenance: dict[str, Any] = {
        "execution_mode": principal.execution_mode,
        "end_tenant_id": principal.end_tenant_id,
        "concepts_considered": concepts_used or [],
        "rules_applied": rules_used or [],
    }

    try:
        guarded = guard_and_rewrite_sql(
            sql,
            dialect=run_dialect,
            execution_mode=principal.execution_mode,
            policy=deps.target.policy_for(run_dialect),
            claims=principal.claims,
            source_catalog=deps.target.context.source_catalog,
        )
    except SqlGuardError as exc:
        return {
            "status": "blocked",
            "title": title,
            "dialect": run_dialect,
            "visualization": "table",
            "error": str(exc),
            "generated_sql": sql,
            "guarded_sql": None,
            "columns": [],
            "rows": [],
            "provenance": {
                **provenance,
                "scoped_tables": [],
                "bound_params": {},
                "execution_ms": int((time.perf_counter() - t0) * 1000),
            },
        }

    columns: list[str] = []
    rows: list[dict[str, Any]] = []
    status_val: Literal["answered", "sql_preview_only"] = "sql_preview_only"
    exec_note: str | None = None

    if deps.execute_query:
        try:
            columns, raw_rows = await deps.target.connector_for(run_dialect).execute_readonly(
                guarded.guarded_sql,
                guarded.bound_params,
                timeout_seconds=get_settings().query_timeout_seconds,
            )
            rows = [{k: _json_safe(v) for k, v in r.items()} for r in raw_rows]
            status_val = "answered"
        except (psycopg.Error, ClickHouseError, OSError, TimeoutError) as exc:
            logger.warning("Chat agent %s execution failed: %s", run_dialect, type(exc).__name__)
            exec_note = (
                "The database could not run this query; showing the verified SQL. "
                "You can rephrase the question or try again."
            )

    trust = assess_answer_trust(
        sql=sql,
        dialect=run_dialect,
        concepts_used=concepts_used or [],
        context=deps.target.context,
    )
    return {
        "status": status_val,
        "trust": trust.model_dump(),
        "title": title,
        "dialect": run_dialect,
        "visualization": visualization,
        "x_key": x_key,
        "y_key": y_key,
        "note": exec_note,
        "generated_sql": sql,
        "guarded_sql": guarded.guarded_sql,
        "columns": columns,
        "rows": rows,
        "provenance": {
            **provenance,
            "scoped_tables": guarded.scoped_tables,
            "bound_params": guarded.bound_params,
            "scoped_sql_hash": guarded.scoped_sql_hash,
            "execution_ms": int((time.perf_counter() - t0) * 1000),
        },
    }
