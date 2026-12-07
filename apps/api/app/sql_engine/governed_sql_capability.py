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
from app.sql_engine.cache import CachedQueryResult, semantic_cache
from app.sql_engine.guard import Dialect, SqlGuardError, guard_and_rewrite_sql
from app.sql_engine.ontology_capability import OntologyDeps
from app.sql_engine.provenance import ProvenanceEntry

__all__ = ["execute_governed_sql", "governed_sql_capability"]

logger = logging.getLogger(__name__)

GOVERNED_SQL_INSTRUCTIONS = """Run queries only with `execute_governed_sql`: one read-only SELECT
grounded in what the ontology tools returned. List every concept, metric and term the query relies
on in `concepts_used` (exact model names); answers are labelled by how reviewed those are. A guard rewrites it for the caller's tenant scope and
may block it; if blocked, explain why in plain words rather than retrying a workaround.
If the result has a `database_error` (e.g. a misspelled column or a type mismatch), fix the SQL
and call the tool once more; if it fails again, say the query could not run.
Choose `visualization`: "bar" for category comparisons, "stacked_bar" for how a total splits
into parts, "pie" for shares of one total across at most 8 categories (one label, one measure),
"line" for time series, "kpi" for a single number, "table" only for detail rows or many-column
results (aggregated breakdowns are charted). Set `x_key` / `y_key` to exact SELECT aliases.
For a breakdown by two dimensions (e.g. survivors by age group and sex) return one row per pair
and set `series_key` to the splitting column (here sex): the chart draws one coloured series per
value, stacked for "stacked_bar", side by side for "bar", one line each for "line". Order rows by
`x_key` in its natural order."""


governed_sql_capability: Capability[OntologyDeps] = Capability(
    id="governed_sql",
    instructions=GOVERNED_SQL_INSTRUCTIONS,
    description="Execute read-only SQL through the fail-closed tenant guard.",
)


_MAX_DB_ERROR_CHARS = 240


def _database_error_hint(exc: BaseException) -> str | None:
    """A short, credential-free reason the agent can use to correct its SQL.

    Only statement-level PostgreSQL errors qualify (SQLSTATE class 22 data exception, 42 syntax
    error or undefined object): their primary message names the offending identifier or type.
    Connection, timeout and server errors return None so no DSN or host detail reaches the model.
    """
    if not isinstance(exc, psycopg.Error):
        return None
    sqlstate = exc.sqlstate or ""
    if not sqlstate.startswith(("22", "42")):
        return None
    lines = (exc.diag.message_primary or str(exc)).strip().splitlines()
    message = lines[0].strip() if lines else ""
    if not message:
        return None
    return message[:_MAX_DB_ERROR_CHARS]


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
    visualization: Literal["auto", "bar", "stacked_bar", "line", "pie", "kpi", "table"] = "auto",
    x_key: str | None = None,
    y_key: str | None = None,
    series_key: str | None = None,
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
        elapsed_ms = int((time.perf_counter() - t0) * 1000)
        if deps.provenance_recorder is not None:
            await deps.provenance_recorder(
                ProvenanceEntry(
                    channel=deps.channel,
                    question=deps.user_question or title,
                    status="blocked",
                    version_id=deps.version_id,
                    cache_tier="miss",
                    decision_model=deps.decision_engine.model,
                    generated_sql=sql,
                    execution_ms=elapsed_ms,
                )
            )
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
                "cache_tier": "miss",
                "scoped_tables": [],
                "bound_params": {},
                "execution_ms": elapsed_ms,
            },
        }

    columns: list[str] = []
    rows: list[dict[str, Any]] = []
    status_val: Literal["answered", "sql_preview_only"] = "sql_preview_only"
    exec_note: str | None = None
    database_error: str | None = None
    cache_tier: Literal["miss", "result"] = "miss"
    active_cache = deps.cache_client or semantic_cache

    if deps.execute_query:
        cached_res = (
            await active_cache.lookup_result(
                workspace_id=principal.workspace_id,
                end_tenant_id=principal.end_tenant_id,
                claims=principal.claims,
                ontology_version=deps.target.version_key,
                scoped_sql_hash=guarded.scoped_sql_hash,
            )
            if deps.use_cache
            else None
        )
        if cached_res is not None:
            columns = cached_res.columns
            rows = cached_res.rows
            status_val = "answered"
            cache_tier = "result"
        else:
            try:
                columns, raw_rows = await deps.target.connector_for(run_dialect).execute_readonly(
                    guarded.guarded_sql,
                    guarded.bound_params,
                    timeout_seconds=get_settings().query_timeout_seconds,
                )
                rows = [{k: _json_safe(v) for k, v in r.items()} for r in raw_rows]
                status_val = "answered"
                if deps.use_cache:
                    await active_cache.store_result(
                        workspace_id=principal.workspace_id,
                        end_tenant_id=principal.end_tenant_id,
                        claims=principal.claims,
                        ontology_version=deps.target.version_key,
                        scoped_sql_hash=guarded.scoped_sql_hash,
                        result=CachedQueryResult(columns=columns, rows=rows),
                    )
            except (psycopg.Error, ClickHouseError, OSError, TimeoutError) as exc:
                database_error = _database_error_hint(exc)
                logger.warning(
                    "Chat agent %s execution failed: %s (%s)",
                    run_dialect,
                    type(exc).__name__,
                    database_error or "no detail",
                )
                exec_note = (
                    "The database could not run this query; showing the verified SQL. "
                    "You can rephrase the question or try again."
                )

    elapsed_ms = int((time.perf_counter() - t0) * 1000)
    if deps.provenance_recorder is not None:
        await deps.provenance_recorder(
            ProvenanceEntry(
                channel=deps.channel,
                question=deps.user_question or title,
                status=status_val,
                version_id=deps.version_id,
                cache_tier=cache_tier,
                decision_model=deps.decision_engine.model,
                generated_sql=sql,
                scoped_sql_hash=guarded.scoped_sql_hash,
                rls_claims=guarded.bound_params,
                execution_ms=elapsed_ms,
            )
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
        "series_key": series_key,
        "note": exec_note,
        "database_error": database_error,
        "generated_sql": sql,
        "guarded_sql": guarded.guarded_sql,
        "columns": columns,
        "rows": rows,
        "provenance": {
            **provenance,
            "cache_tier": cache_tier,
            "scoped_tables": guarded.scoped_tables,
            "bound_params": guarded.bound_params,
            "scoped_sql_hash": guarded.scoped_sql_hash,
            "execution_ms": elapsed_ms,
        },
    }
