"""End-to-End Governed Text-to-SQL Ask Pipeline (Internal + B2B2B) with Provenance.

Both synchronous JSON (`run_governed_ask`) and progressive SSE (`stream_governed_ask`)
share a single event-producing core (`execute_governed_ask_events`) so business logic,
caching, guardrails, and target DB execution can never drift.
"""

from __future__ import annotations

import asyncio
import json
import logging
import time
from collections.abc import AsyncIterator, Awaitable, Callable
from dataclasses import dataclass
from typing import Any, Literal

import httpx
import psycopg
from clickhouse_connect.driver.exceptions import ClickHouseError
from pydantic import BaseModel, Field

from app.auth.security import Principal
from app.config import get_settings
from app.connectors.base import DatabaseConnector
from app.connectors.clickhouse import ClickHouseConnector
from app.connectors.postgres import PostgresConnector
from app.llm.decisions import DecisionEngine, DecisionGateResult
from app.llm.providers import LlmClient
from app.llm.reranking import OpenRouterReranker
from app.ontology.demo_airline import get_demo_airline_policy
from app.sql_engine.cache import (
    CachedQueryResult,
    CachedSqlTemplate,
    TwoTierSemanticCache,
    semantic_cache,
)
from app.sql_engine.guard import (
    Dialect,
    GuardedSqlResult,
    SqlGuardError,
    TenantPolicySpec,
    guard_and_rewrite_sql,
)
from app.sql_engine.retriever import RetrievedOntologyContext, build_demo_retrieval_context

__all__ = [
    "AskProvenance",
    "AskResponse",
    "PipelineEvent",
    "SynthesizedSql",
    "execute_governed_ask_events",
    "run_governed_ask",
    "stream_governed_ask",
]

logger = logging.getLogger(__name__)


class SynthesizedSql(BaseModel):
    sql: str
    explanation: str
    concepts_used: list[str] = Field(default_factory=list)
    rules_used: list[str] = Field(default_factory=list)


class AskProvenance(BaseModel):
    execution_mode: Literal["internal", "b2b2b"]
    end_tenant_id: str | None = None
    decision_model: str
    rerank_model: str | None = None
    answerability: str
    target_dialect: Dialect
    concepts_considered: list[str] = Field(default_factory=list)
    rules_applied: list[str] = Field(default_factory=list)
    candidate_scores: dict[str, float] = Field(default_factory=dict)
    scoped_tables: list[str] = Field(default_factory=list)
    bound_params: dict[str, Any] = Field(default_factory=dict)
    scoped_sql_hash: str | None = None
    execution_ms: int = 0
    cache_tier: Literal["miss", "template", "result"] = "miss"


class AskResponse(BaseModel):
    status: Literal["answered", "blocked", "unanswerable", "sql_preview_only"]
    question: str
    explanation: str
    generated_sql: str | None = None
    guarded_sql: str | None = None
    columns: list[str] = Field(default_factory=list)
    rows: list[dict[str, Any]] = Field(default_factory=list)
    provenance: AskProvenance


@dataclass(frozen=True, slots=True)
class PipelineEvent:
    """Structured progressive event emitted by the shared ask pipeline core."""

    event: Literal["part", "text_delta", "complete"]
    payload: dict[str, Any]
    response: AskResponse | None = None


def _synthesize_demo_sql_offline(
    question: str,
    dialect: Dialect,
) -> SynthesizedSql:
    """Deterministic fallback synthesizer for local zero-key testing of whiteboard queries."""
    q = question.lower()

    if any(k in q for k in ("mrr", "margin", "billing", "infra cost")):
        return SynthesizedSql(
            sql=(
                "SELECT airline_org_id, billing_month, platform_mrr_usd, infra_cost_usd, "
                "(platform_mrr_usd - infra_cost_usd) AS gross_margin_usd "
                "FROM internal_billing ORDER BY gross_margin_usd DESC"
            ),
            explanation=(
                "Computed SaaS platform gross margin using the internal_only Platform MRR & Margin concept."
            ),
            concepts_used=["Platform MRR & Margin"],
            rules_used=[],
        )

    if dialect == "clickhouse" or any(k in q for k in ("delay", "weather", "atc", "deicing")):
        return SynthesizedSql(
            sql=(
                "SELECT delay_reason, count() AS event_count, round(avg(delay_minutes), 1) AS avg_delay_min "
                "FROM flight_delay_events "
                "GROUP BY delay_reason "
                "ORDER BY avg_delay_min DESC"
            ),
            explanation=(
                "Aggregated ClickHouse Flight Delay Events by delay_reason using Average Flight Delay Minutes."
            ),
            concepts_used=["Flight Delay Event"],
            rules_used=[],
        )

    # Default: Whiteboard signature query ("What first class bookings have at-risk connections?")
    return SynthesizedSql(
        sql=(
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
        explanation=(
            "Expanded 'First Class Booking' (cabin_class = 'FIRST') and applied the certified "
            "'At-Risk Connection' rule comparing segment transfer time against airport min_connection_minutes."
        ),
        concepts_used=["First Class Booking", "Booking", "Flight", "Passenger"],
        rules_used=["At-Risk Connection"],
    )


async def _synthesize_sql_with_llm(
    question: str,
    dialect: Dialect,
    context: RetrievedOntologyContext,
    selected_ids: set[str],
    llm_client: LlmClient,
) -> SynthesizedSql:
    system_prompt = (
        f"You are a precision {dialect.upper()} Text-to-SQL engine.\n"
        "Generate a single read-only SELECT statement strictly grounded in the provided "
        "the selected model concepts, subtype filters, SQL attributes, business rules, and joins.\n"
        "Do NOT invent tables or columns outside the ontology."
    )

    focused_concepts = [
        c for c in context.concepts_detail if not selected_ids or c["id"] in selected_ids
    ] or context.concepts_detail
    focused_rules = [
        r for r in context.rules_detail if not selected_ids or r["id"] in selected_ids
    ] or context.rules_detail
    focused_metrics = [
        m for m in context.metrics_detail if not selected_ids or m["id"] in selected_ids
    ] or context.metrics_detail

    prompt = (
        f"Question: {question}\n"
        f"Target Dialect: {dialect}\n\n"
        f"Concepts:\n{focused_concepts}\n\n"
        f"Physical tables and column types:\n{context.table_columns}\n\n"
        f"Business Rules:\n{focused_rules}\n\n"
        f"Certified Metrics:\n{focused_metrics}\n\n"
        f"Verified Relationships:\n{context.relationships_detail}\n"
    )
    return await llm_client.generate_structured(
        output_type=SynthesizedSql,
        system_prompt=system_prompt,
        user_prompt=prompt,
    )


def _build_default_sample_connector(dialect: Dialect) -> DatabaseConnector:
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


def _serialize_rows(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [
        {
            k: (v if isinstance(v, (str, int, float, bool)) or v is None else str(v))
            for k, v in row.items()
        }
        for row in rows
    ]


def _sse_event(event: str, data: dict[str, Any]) -> str:
    return f"event: {event}\ndata: {json.dumps(data, default=str)}\n\n"


async def execute_governed_ask_events(
    *,
    question: str,
    principal: Principal,
    dialect_override: Dialect | None = None,
    execute_query: bool = True,
    context: RetrievedOntologyContext | None = None,
    policy_override: TenantPolicySpec | None = None,
    decision_model_override: str | None = None,
    ontology_version_key: str = "demo-v1",
    use_cache: bool = True,
    cache_client: TwoTierSemanticCache | None = None,
    llm_client: LlmClient | None = None,
    decision_engine: DecisionEngine | None = None,
    reranker: OpenRouterReranker | None = None,
    connector: DatabaseConnector | None = None,
    emit_text_deltas: bool = False,
) -> AsyncIterator[PipelineEvent]:
    """Single source-of-truth governed Text-to-SQL pipeline emitting progressive events."""
    t0 = time.perf_counter()
    active_cache = cache_client or semantic_cache
    active_llm = llm_client or LlmClient("sql_gen")
    active_decision = decision_engine or DecisionEngine(model=decision_model_override)

    # Step 1: Ontology Retrieval
    yield PipelineEvent(
        "part",
        {
            "kind": "tool",
            "id": "retrieve",
            "title": "Retrieve Ontology Subgraph",
            "state": "running",
            "detail": f"Scoping concepts for {principal.execution_mode} mode…",
        },
    )
    onto_ctx = context or build_demo_retrieval_context(principal.execution_mode)
    yield PipelineEvent(
        "part",
        {
            "kind": "tool",
            "id": "retrieve",
            "title": "Retrieve Ontology Subgraph",
            "state": "done",
            "detail": (
                f"{len(onto_ctx.concepts_detail)} concepts, {len(onto_ctx.rules_detail)} rules "
                f"({principal.execution_mode}"
                + (f": {principal.end_tenant_id}" if principal.end_tenant_id else "")
                + ")"
            ),
        },
    )

    candidates = onto_ctx.candidates
    applied_reranker = None
    if reranker is not None and candidates:
        try:
            candidates = await reranker.rank(question, candidates)
            applied_reranker = reranker.model
            detail = f"{len(candidates)} ontology items ranked by {reranker.model}."
        except (httpx.HTTPError, TimeoutError, ValueError) as exc:
            logger.warning("Ontology reranker unavailable (%s)", type(exc).__name__)
            detail = "Reranking unavailable. Continuing with the original ontology candidates."
        yield PipelineEvent(
            "part",
            {
                "kind": "tool",
                "id": "rerank",
                "title": "Rank ontology items",
                "state": "done" if applied_reranker else "error",
                "detail": detail,
            },
        )

    # Step 2: Decision API Gate (Gemini Decision 1 / Jev)
    yield PipelineEvent(
        "part",
        {
            "kind": "tool",
            "id": "decision",
            "title": f"Decision Gate ({active_decision.model})",
            "state": "running",
            "detail": "Scoring ontology candidates, answerability & target dialect…",
        },
    )
    gate: DecisionGateResult = await active_decision.evaluate_candidates_and_gate(
        question=question,
        candidates=candidates,
    )
    target_dialect: Dialect = (
        dialect_override
        if dialect_override is not None
        else ("clickhouse" if gate.target_dialect == "clickhouse" else "postgres")
    )
    yield PipelineEvent(
        "part",
        {
            "kind": "tool",
            "id": "decision",
            "title": f"Decision Gate ({gate.decision_model})",
            "state": "error" if not gate.is_safe_read_intent else "done",
            "detail": (
                f"{gate.answerability} · dialect={target_dialect} · "
                f"{len(gate.relevant_candidate_ids)} relevant items"
            ),
            "scores": {k: round(v, 3) for k, v in gate.candidate_scores.items()},
        },
    )

    no_match = (
        gate.answerability in ("missing_definition", "ambiguous")
        and not gate.relevant_candidate_ids
    )
    demo_question = question.lower().replace("-", " ")
    has_demo_query = any(
        term in demo_question
        for term in ("mrr", "margin", "billing", "infra cost", "delay", "weather", "atc", "deicing")
    ) or ("first class" in demo_question and "connection" in demo_question)
    unsupported_demo = context is None and not active_llm.is_configured and not has_demo_query
    provider_unavailable = context is not None and not active_llm.is_configured
    if not gate.is_safe_read_intent or no_match or provider_unavailable or unsupported_demo:
        status_val: Literal["blocked", "unanswerable"] = "unanswerable"
        if not gate.is_safe_read_intent:
            status_val = "blocked"
            msg = "This request was blocked by the read-only safety check."
        elif provider_unavailable:
            msg = "SQL generation is unavailable. Check the generation provider in Settings."
        elif unsupported_demo:
            msg = "Try one of the sample questions or connect your own data source."
        else:
            msg = "This model could not match the question to a business definition. Try a more specific question."
        if emit_text_deltas:
            for token in msg.split(" "):
                yield PipelineEvent("text_delta", {"delta": token + " "})
                await asyncio.sleep(0.01)
        resp = AskResponse(
            status=status_val,
            question=question,
            explanation=msg,
            provenance=AskProvenance(
                execution_mode=principal.execution_mode,
                end_tenant_id=principal.end_tenant_id,
                decision_model=gate.decision_model,
                rerank_model=applied_reranker,
                answerability=gate.answerability,
                target_dialect=target_dialect,
                candidate_scores=gate.candidate_scores,
                execution_ms=int((time.perf_counter() - t0) * 1000),
            ),
        )
        yield PipelineEvent("complete", resp.model_dump(mode="json"), response=resp)
        return

    # Step 3: Tier-1 Cache + SQL Synthesis + Fail-Closed CTE-Shadowing Guard
    yield PipelineEvent(
        "part",
        {
            "kind": "tool",
            "id": "sql_gen",
            "title": f"Synthesize & Guard {target_dialect.upper()} SQL",
            "state": "running",
            "detail": f"Checking Tier-1 template cache & synthesizing via {active_llm.model_slug}…",
        },
    )
    cache_tier: Literal["miss", "template", "result"] = "miss"
    cached_tpl = (
        await active_cache.lookup_template(
            workspace_id=principal.workspace_id,
            ontology_version=ontology_version_key,
            execution_mode=principal.execution_mode,
            dialect=target_dialect,
            question=question,
            decision_engine=active_decision,
        )
        if use_cache
        else None
    )

    if cached_tpl is not None:
        cache_tier = "template"
        synth = SynthesizedSql(
            sql=cached_tpl.sql,
            explanation=cached_tpl.explanation,
            concepts_used=cached_tpl.concepts_used,
            rules_used=cached_tpl.rules_used,
        )
    elif active_llm.is_configured:
        synth = await _synthesize_sql_with_llm(
            question, target_dialect, onto_ctx, set(gate.relevant_candidate_ids), active_llm
        )
    else:
        synth = _synthesize_demo_sql_offline(question, target_dialect)

    policy = policy_override or get_demo_airline_policy(target_dialect)
    try:
        guarded: GuardedSqlResult = guard_and_rewrite_sql(
            synth.sql,
            dialect=target_dialect,
            execution_mode=principal.execution_mode,
            policy=policy,
            claims=principal.claims,
            source_catalog=onto_ctx.source_catalog,
        )
    except SqlGuardError as exc:
        err_msg = f"Blocked by fail-closed SQL Guard: {exc}"
        yield PipelineEvent(
            "part",
            {
                "kind": "tool",
                "id": "sql_gen",
                "title": f"Synthesize & Guard {target_dialect.upper()} SQL",
                "state": "error",
                "detail": err_msg,
            },
        )
        if emit_text_deltas:
            for token in err_msg.split(" "):
                yield PipelineEvent("text_delta", {"delta": token + " "})
                await asyncio.sleep(0.01)
        resp = AskResponse(
            status="blocked",
            question=question,
            explanation=err_msg,
            generated_sql=synth.sql,
            provenance=AskProvenance(
                execution_mode=principal.execution_mode,
                end_tenant_id=principal.end_tenant_id,
                decision_model=gate.decision_model,
                rerank_model=applied_reranker,
                answerability=gate.answerability,
                target_dialect=target_dialect,
                concepts_considered=synth.concepts_used,
                rules_applied=synth.rules_used,
                candidate_scores=gate.candidate_scores,
                execution_ms=int((time.perf_counter() - t0) * 1000),
                cache_tier=cache_tier,
            ),
        )
        yield PipelineEvent("complete", resp.model_dump(mode="json"), response=resp)
        return

    if use_cache and cached_tpl is None:
        await active_cache.store_template(
            workspace_id=principal.workspace_id,
            ontology_version=ontology_version_key,
            execution_mode=principal.execution_mode,
            template=CachedSqlTemplate(
                question=question,
                sql=synth.sql,
                explanation=synth.explanation,
                concepts_used=synth.concepts_used,
                rules_used=synth.rules_used,
                dialect=target_dialect,
            ),
        )

    yield PipelineEvent(
        "part",
        {
            "kind": "tool",
            "id": "sql_gen",
            "title": f"Synthesize & Guard {target_dialect.upper()} SQL",
            "state": "done",
            "detail": (
                f"cache={cache_tier} · shadowed={', '.join(guarded.scoped_tables) or 'none'} · "
                f"hash={guarded.scoped_sql_hash}"
            ),
            "guarded_sql": guarded.guarded_sql,
        },
    )

    # Step 4: Tier-2 Strictly Isolated End-Tenant Result Cache + Read-Only Target DB Execution
    columns: list[str] = []
    rows: list[dict[str, Any]] = []
    final_status: Literal["answered", "sql_preview_only"] = "sql_preview_only"
    exec_detail = "Execution skipped (preview mode)"

    if execute_query:
        yield PipelineEvent(
            "part",
            {
                "kind": "tool",
                "id": "exec",
                "title": f"Execute Read-Only ({target_dialect.upper()})",
                "state": "running",
                "detail": "Checking Tier-2 end-tenant result cache & running read-only query…",
            },
        )
        cached_res = (
            await active_cache.lookup_result(
                workspace_id=principal.workspace_id,
                end_tenant_id=principal.end_tenant_id,
                claims=principal.claims,
                ontology_version=ontology_version_key,
                scoped_sql_hash=guarded.scoped_sql_hash,
            )
            if use_cache
            else None
        )
        if cached_res is not None:
            columns = cached_res.columns
            rows = cached_res.rows
            final_status = "answered"
            cache_tier = "result"
            exec_detail = f"Tier-2 cache hit ({len(rows)} rows)"
        else:
            settings = get_settings()
            active_connector = connector or _build_default_sample_connector(target_dialect)
            try:
                columns, raw_rows = await active_connector.execute_readonly(
                    guarded.guarded_sql,
                    guarded.bound_params,
                    timeout_seconds=settings.query_timeout_seconds,
                )
                rows = _serialize_rows(raw_rows)
                final_status = "answered"
                exec_detail = f"Returned {len(rows)} isolated rows"
                if use_cache:
                    await active_cache.store_result(
                        workspace_id=principal.workspace_id,
                        end_tenant_id=principal.end_tenant_id,
                        claims=principal.claims,
                        ontology_version=ontology_version_key,
                        scoped_sql_hash=guarded.scoped_sql_hash,
                        result=CachedQueryResult(columns=columns, rows=rows),
                    )
            except (psycopg.Error, ClickHouseError, OSError, TimeoutError) as exc:
                logger.warning(
                    "Target %s read-only execution failed (falling back to SQL preview): %s",
                    target_dialect,
                    exc,
                )
                exec_detail = (
                    f"Target {target_dialect} execution failed. SQL preview available."
                )
                synth.explanation = "The database could not run this query. Try again or check the source connection."

        yield PipelineEvent(
            "part",
            {
                "kind": "tool",
                "id": "exec",
                "title": f"Execute Read-Only ({target_dialect.upper()})",
                "state": "done" if final_status == "answered" else "error",
                "detail": exec_detail,
            },
        )

    if emit_text_deltas:
        words = synth.explanation.split(" ")
        for idx, word in enumerate(words):
            suffix = " " if idx < len(words) - 1 else ""
            yield PipelineEvent("text_delta", {"delta": word + suffix})
            await asyncio.sleep(0.015)

    elapsed = int((time.perf_counter() - t0) * 1000)
    resp = AskResponse(
        status=final_status,
        question=question,
        explanation=synth.explanation,
        generated_sql=synth.sql,
        guarded_sql=guarded.guarded_sql,
        columns=columns,
        rows=rows,
        provenance=AskProvenance(
            execution_mode=principal.execution_mode,
            end_tenant_id=principal.end_tenant_id,
            decision_model=gate.decision_model,
            rerank_model=applied_reranker,
            answerability=gate.answerability,
            target_dialect=target_dialect,
            concepts_considered=synth.concepts_used,
            rules_applied=synth.rules_used,
            candidate_scores=gate.candidate_scores,
            scoped_tables=guarded.scoped_tables,
            bound_params=guarded.bound_params,
            scoped_sql_hash=guarded.scoped_sql_hash,
            execution_ms=elapsed,
            cache_tier=cache_tier,
        ),
    )
    yield PipelineEvent("complete", resp.model_dump(mode="json"), response=resp)


async def run_governed_ask(
    *,
    question: str,
    principal: Principal,
    dialect_override: Dialect | None = None,
    execute_query: bool = True,
    context: RetrievedOntologyContext | None = None,
    policy_override: TenantPolicySpec | None = None,
    decision_model_override: str | None = None,
    ontology_version_key: str = "demo-v1",
    use_cache: bool = True,
    cache_client: TwoTierSemanticCache | None = None,
    llm_client: LlmClient | None = None,
    decision_engine: DecisionEngine | None = None,
    reranker: OpenRouterReranker | None = None,
    connector: DatabaseConnector | None = None,
) -> AskResponse:
    """Execute governed Text-to-SQL pipeline and return the final `AskResponse`."""
    final_response: AskResponse | None = None
    async for evt in execute_governed_ask_events(
        question=question,
        principal=principal,
        dialect_override=dialect_override,
        execute_query=execute_query,
        context=context,
        policy_override=policy_override,
        decision_model_override=decision_model_override,
        ontology_version_key=ontology_version_key,
        use_cache=use_cache,
        cache_client=cache_client,
        llm_client=llm_client,
        decision_engine=decision_engine,
        reranker=reranker,
        connector=connector,
        emit_text_deltas=False,
    ):
        if evt.response is not None:
            final_response = evt.response

    if final_response is None:
        raise RuntimeError("Governed ask pipeline exited without emitting a final AskResponse.")
    return final_response


async def stream_governed_ask(
    *,
    question: str,
    principal: Principal,
    dialect_override: Dialect | None = None,
    execute_query: bool = True,
    context: RetrievedOntologyContext | None = None,
    policy_override: TenantPolicySpec | None = None,
    decision_model_override: str | None = None,
    ontology_version_key: str = "demo-v1",
    use_cache: bool = True,
    cache_client: TwoTierSemanticCache | None = None,
    llm_client: LlmClient | None = None,
    decision_engine: DecisionEngine | None = None,
    reranker: OpenRouterReranker | None = None,
    connector: DatabaseConnector | None = None,
    on_complete: Callable[[AskResponse], Awaitable[None]] | None = None,
) -> AsyncIterator[str]:
    """Stream progressive message parts (tool traces + text deltas + complete) over SSE."""
    async for evt in execute_governed_ask_events(
        question=question,
        principal=principal,
        dialect_override=dialect_override,
        execute_query=execute_query,
        context=context,
        policy_override=policy_override,
        decision_model_override=decision_model_override,
        ontology_version_key=ontology_version_key,
        use_cache=use_cache,
        cache_client=cache_client,
        llm_client=llm_client,
        decision_engine=decision_engine,
        reranker=reranker,
        connector=connector,
        emit_text_deltas=True,
    ):
        if evt.response is not None and on_complete is not None:
            await on_complete(evt.response)
        yield _sse_event(evt.event, evt.payload)
