"""Ontology exploration as a reusable pydantic-ai capability.

Bundles the tools an agent uses to explore a governed business model, the instructions for
using them, and a per-session summary of the bound model. Any agent whose deps are
`OntologyDeps` can add it with `Agent(capabilities=[ontology_capability])`.

Every tool reads from the caller's audience-filtered context, so a customer (b2b2b) caller can
only discover customer-visible items.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any
from uuid import UUID

from pydantic_ai import RunContext
from pydantic_ai.capabilities import Capability

from app.auth.security import Principal
from app.config import get_settings
from app.llm.decisions import DecisionEngine
from app.sql_engine.ask_target import AskTarget
from app.sql_engine.cache import TwoTierSemanticCache
from app.sql_engine.ontology_search import OntologySearch
from app.sql_engine.provenance import ProvenanceRecorder
from app.sql_engine.subgraph import build_adjacency, shortest_path
from app.types import ConceptDetail, Dialect, RelationshipDetail

__all__ = [
    "OntologyDeps",
    "describe_concept",
    "find_join_path",
    "inspect_ontology",
    "list_golden_examples",
    "ontology_capability",
    "search_ontology",
]

_MAX_SEARCH_RESULTS = 20
_MAX_JOIN_HOPS = 4


@dataclass
class OntologyDeps:
    """Run dependencies shared by the ontology and governed-SQL capabilities."""

    principal: Principal
    target: AskTarget
    search: OntologySearch
    decision_engine: DecisionEngine
    source_label: str
    fixed_dialect: Dialect | None = None
    execute_query: bool = True
    version_id: UUID | None = None
    cache_client: TwoTierSemanticCache | None = None
    use_cache: bool = True
    provenance_recorder: ProvenanceRecorder | None = None
    channel: str = "studio"
    user_question: str | None = None


EXPLORATION_INSTRUCTIONS = """You can explore the governed business model (the ontology) with tools.
- `search_ontology` finds concepts, terms/synonyms, certified metrics, and business rules. Search
  with the user's business words; try synonyms when nothing fits.
- `describe_concept` gives a concept's exact table, columns, subtypes, metrics, rules, and joins.
- `find_join_path` returns the verified joins between two concepts. Use only those joins.
- `list_golden_examples` returns verified question/SQL pairs; reuse their SQL when one matches.
- `inspect_ontology` checks that a question is a safe read and answerable before you query.
Only use tables, columns, metrics, rules, and joins these tools returned. Never invent names.
Prefer certified metrics and business rules over writing your own formulas.
Questions about the model itself ("what metrics exist?") are answered from these tools alone."""


ontology_capability: Capability[OntologyDeps] = Capability(
    id="ontology",
    instructions=EXPLORATION_INSTRUCTIONS,
    description="Search and explore the governed business ontology bound to this conversation.",
)


@ontology_capability.instructions
def _bound_model_summary(ctx: RunContext[OntologyDeps]) -> str:
    deps = ctx.deps
    context = deps.target.context
    names = ", ".join(c["name"] for c in context.concepts_detail[:25])
    more = len(context.concepts_detail) - 25
    tenant = f" (customer {deps.principal.end_tenant_id})" if deps.principal.end_tenant_id else ""
    return "\n".join(
        [
            f"Data source: {deps.source_label}.",
            f"SQL dialect: {deps.fixed_dialect or 'postgres or clickhouse (pick per concept table)'}.",
            f"Caller scope: {deps.principal.execution_mode}{tenant}. "
            "Tools only return items this caller may use.",
            f"Concepts in this model: {names}" + (f", and {more} more" if more > 0 else "") + ".",
        ]
    )


def _concept_by_name(deps: OntologyDeps, name: str) -> ConceptDetail | None:
    wanted = name.strip().casefold()
    for concept in deps.target.context.concepts_detail:
        if concept["name"].casefold() == wanted:
            return concept
    return None


def _concept_names(deps: OntologyDeps) -> list[str]:
    return [c["name"] for c in deps.target.context.concepts_detail]


@ontology_capability.tool
async def search_ontology(
    ctx: RunContext[OntologyDeps], query: str, limit: int = 8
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


@ontology_capability.tool
async def describe_concept(ctx: RunContext[OntologyDeps], name: str) -> dict[str, Any]:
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


@ontology_capability.tool
async def find_join_path(
    ctx: RunContext[OntologyDeps], from_concept: str, to_concept: str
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


@ontology_capability.tool
async def list_golden_examples(
    ctx: RunContext[OntologyDeps], question: str, limit: int = 3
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


@ontology_capability.tool
async def inspect_ontology(ctx: RunContext[OntologyDeps], question: str) -> dict[str, Any]:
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
