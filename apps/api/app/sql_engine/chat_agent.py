"""Conversational PydanticAI analyst agent, served through `VercelAIAdapter` (AI SDK v7).

The agent talks with the user across turns and explores the ontology through tools rather
than receiving the whole model up front:

1. `search_ontology`: hybrid search over concepts, terms, metrics, and rules.
2. `describe_concept`: one concept's table, columns, subtypes, metrics, rules, and joins.
3. `find_join_path`: the verified join chain between two concepts.
4. `list_golden_examples`: verified question/SQL pairs similar to a question.
5. `inspect_ontology`: decision gate (safety + answerability) over the best matches.
6. `execute_governed_sql`: fail-closed CTE-shadowing guard, then read-only execution.

Every tool reads from the caller's audience-filtered context, so a customer (b2b2b) caller
can only discover customer-visible items, and all SQL still passes `guard_and_rewrite_sql`.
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
from app.llm.decisions import DecisionEngine
from app.sql_engine.ask_target import AskTarget
from app.sql_engine.guard import Dialect, SqlGuardError, guard_and_rewrite_sql
from app.sql_engine.ontology_search import OntologySearch
from app.sql_engine.subgraph import build_adjacency, shortest_path
from app.types import ConceptDetail, RelationshipDetail

__all__ = ["ChatAgentDeps", "chat_agent"]

logger = logging.getLogger(__name__)

_MAX_SEARCH_RESULTS = 20
_MAX_JOIN_HOPS = 4


@dataclass
class ChatAgentDeps:
    principal: Principal
    target: AskTarget
    search: OntologySearch
    decision_engine: DecisionEngine
    source_label: str
    fixed_dialect: Dialect | None = None
    execute_query: bool = True


SYSTEM_INSTRUCTIONS = """You are OntoSQL, a friendly, precise data analyst. You hold a conversation
with the user about their governed business data model (the ontology) and answer questions with SQL.

How to work:
- Talk naturally. Greetings, thanks, and questions about what data exists need no SQL: use
  `search_ontology` and `describe_concept` to answer questions like "what metrics do we have?".
- For a data question, explore before writing SQL:
  1. `search_ontology` with the user's key business words (try synonyms if nothing fits).
  2. `describe_concept` for the concepts you will use, to get exact table and column names.
  3. `find_join_path` when you need to combine concepts; use only the joins it returns.
  4. `list_golden_examples` and reuse verified SQL when an example matches.
  5. `inspect_ontology` to confirm the request is a safe read and answerable.
  6. `execute_governed_sql` with one read-only SELECT.
- Only use tables, columns, metrics, and joins that tools returned. Never invent names.
- Prefer certified metrics and business rules over writing your own formulas.
- If the question is ambiguous (several matching definitions, unclear time range or grain),
  ask one short clarifying question listing the options you found instead of guessing.
- If nothing in the model matches, say what is missing; do not answer from general knowledge.
- Follow-up turns ("now by month", "only last year") build on the previous query: adjust it.
- Choose `visualization`: "bar" for category comparisons, "line" for time series, "kpi" for a
  single number, "table" for row lists. Set `x_key` / `y_key` to exact SELECT aliases.
- After results, give a 2-3 sentence plain-language summary. Do not repeat raw SQL or large
  tables: the UI renders them.
"""


chat_agent: Agent[ChatAgentDeps, str] = Agent(
    deps_type=ChatAgentDeps,
    instructions=SYSTEM_INSTRUCTIONS,
)


@chat_agent.instructions
def _session_instructions(ctx: RunContext[ChatAgentDeps]) -> str:
    deps = ctx.deps
    context = deps.target.context
    names = ", ".join(c["name"] for c in context.concepts_detail[:25])
    more = len(context.concepts_detail) - 25
    lines = [
        f"Data source: {deps.source_label}.",
        f"SQL dialect: {deps.fixed_dialect or 'postgres or clickhouse (pick per concept table)'}.",
        f"Caller scope: {deps.principal.execution_mode}"
        + (f" (customer {deps.principal.end_tenant_id})" if deps.principal.end_tenant_id else "")
        + ". Tools only return items this caller may use.",
        f"Concepts in this model: {names}" + (f", and {more} more" if more > 0 else "") + ".",
    ]
    return "\n".join(lines)


def _concept_by_name(deps: ChatAgentDeps, name: str) -> ConceptDetail | None:
    wanted = name.strip().casefold()
    for concept in deps.target.context.concepts_detail:
        if concept["name"].casefold() == wanted:
            return concept
    return None


def _concept_names(deps: ChatAgentDeps) -> list[str]:
    return [c["name"] for c in deps.target.context.concepts_detail]


@chat_agent.tool
async def search_ontology(
    ctx: RunContext[ChatAgentDeps], query: str, limit: int = 8
) -> dict[str, Any]:
    """Search the business model for concepts, terms/synonyms, certified metrics, and rules.

    Args:
        query: Business words to look for, e.g. "revenue per customer" or "churned accounts".
        limit: Maximum number of items to return (1-20).
    """
    hits = await ctx.deps.search.search(query, max(1, min(limit, _MAX_SEARCH_RESULTS)))
    return {
        "query": query,
        "items": [
            {"id": h.id, "kind": h.kind, "name": h.name, "summary": h.summary, "status": h.status}
            for h in hits
        ],
    }


@chat_agent.tool
async def describe_concept(ctx: RunContext[ChatAgentDeps], name: str) -> dict[str, Any]:
    """Describe one concept: its table and columns, parent and subtypes, metrics, rules, and joins.

    Args:
        name: Exact concept name as returned by `search_ontology`.
    """
    deps = ctx.deps
    context = deps.target.context
    concept = _concept_by_name(deps, name)
    if concept is None:
        return {"error": f"No concept named '{name}'.", "available_concepts": _concept_names(deps)}

    concept_name = concept["name"]
    return {
        "concept": concept,
        "columns": context.table_columns.get(concept["table"], {}),
        "subtypes": [
            {"name": c["name"], "filter": c["subtype_filter"]}
            for c in context.concepts_detail
            if c["parent"] == concept_name
        ],
        "metrics": [m for m in context.metrics_detail if m.get("concept") == concept_name],
        "business_rules": [
            r for r in context.rules_detail if concept_name in r.get("applies_to", [])
        ],
        "relationships": [
            rel
            for rel in context.relationships_detail
            if concept_name in (rel["from"], rel["to"])
        ],
    }


@chat_agent.tool
async def find_join_path(
    ctx: RunContext[ChatAgentDeps], from_concept: str, to_concept: str
) -> dict[str, Any]:
    """Return the shortest chain of verified joins connecting two concepts.

    Args:
        from_concept: Starting concept name.
        to_concept: Concept to reach.
    """
    deps = ctx.deps
    start, end = _concept_by_name(deps, from_concept), _concept_by_name(deps, to_concept)
    if start is None or end is None:
        return {"error": "Unknown concept name.", "available_concepts": _concept_names(deps)}

    relationships = deps.target.context.relationships_detail
    adjacency = build_adjacency((rel["from"], rel["to"]) for rel in relationships)
    path = shortest_path(adjacency, start["name"], {end["name"]}, max_hops=_MAX_JOIN_HOPS)
    if path is None:
        return {
            "path": [],
            "joins": [],
            "note": f"No verified join path within {_MAX_JOIN_HOPS} hops. Do not guess a join.",
        }

    joins: list[RelationshipDetail] = []
    for left, right in zip(path, path[1:], strict=False):
        edge = next(
            (rel for rel in relationships if {rel["from"], rel["to"]} == {left, right}),
            None,
        )
        if edge is not None:
            joins.append(edge)
    return {"path": path, "joins": joins}


@chat_agent.tool
async def list_golden_examples(
    ctx: RunContext[ChatAgentDeps], question: str, limit: int = 3
) -> list[dict[str, Any]]:
    """Return verified question/SQL pairs most similar to `question`, for reuse.

    Args:
        question: The user's question, in their words.
        limit: Maximum number of examples (1-10).
    """
    examples = await ctx.deps.search.similar_examples(question, max(1, min(limit, 10)))
    return [
        {
            "question": ex.question,
            "dialect": ex.dialect,
            "audience": "b2b2b_exposed" if ex.execution_mode == "b2b2b" else "internal_only",
            "sql": ex.certified_sql,
        }
        for ex in examples
    ]


@chat_agent.tool
async def inspect_ontology(ctx: RunContext[ChatAgentDeps], question: str) -> dict[str, Any]:
    """Check that a question is a safe read and answerable, scoring the best-matching items."""
    deps = ctx.deps
    principal = deps.principal
    context = deps.target.context
    candidates = await deps.search.search(question, get_settings().retrieval_top_k)
    gate = await deps.decision_engine.evaluate_candidates_and_gate(
        question=question,
        candidates=candidates or context.candidates,
    )
    relevant = set(gate.relevant_candidate_ids) or {c.id for c in candidates}
    return {
        "execution_mode": principal.execution_mode,
        "end_tenant_id": principal.end_tenant_id,
        "decision_model": gate.decision_model,
        "answerability": gate.answerability,
        "target_dialect": deps.fixed_dialect or gate.target_dialect,
        "is_safe_read_intent": gate.is_safe_read_intent,
        "relevant_candidate_ids": gate.relevant_candidate_ids,
        "candidate_scores": {k: round(v, 3) for k, v in gate.candidate_scores.items()},
        "concepts": [c for c in context.concepts_detail if c["id"] in relevant],
        "business_rules": [r for r in context.rules_detail if r.get("id") in relevant],
        "metrics": [m for m in context.metrics_detail if m["id"] in relevant],
    }


def _json_safe(value: Any) -> Any:
    if isinstance(value, (str, int, float, bool)) or value is None:
        return value
    if hasattr(value, "__float__"):
        return float(value)
    return str(value)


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

    return {
        "status": status_val,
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
