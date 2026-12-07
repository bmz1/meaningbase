"""Ontology subgraph selection: seed items from search, then expand along the model's links.

Expansion adds what SQL generation needs around each hit: the concept a term, metric, or
rule points at; parent concepts (for subtype filters); and the intermediate concepts on the
shortest join paths that connect the selected concepts (bridge tables included).
"""

from __future__ import annotations

from collections import deque
from collections.abc import Hashable, Iterable, Mapping, Sequence
from uuid import UUID

from app.db.models import BusinessRule, Concept, Relationship, SqlAttribute, Term

__all__ = [
    "DEFAULT_MAX_JOIN_HOPS",
    "build_adjacency",
    "select_subgraph_ids",
    "shortest_path",
]

DEFAULT_MAX_JOIN_HOPS = 3


def build_adjacency[N: Hashable](edges: Iterable[tuple[N, N]]) -> dict[N, set[N]]:
    """Undirected adjacency map; joins can be walked in either direction."""
    adjacency: dict[N, set[N]] = {}
    for left, right in edges:
        if left == right:
            continue
        adjacency.setdefault(left, set()).add(right)
        adjacency.setdefault(right, set()).add(left)
    return adjacency


def shortest_path[N: Hashable](
    adjacency: Mapping[N, set[N]], start: N, targets: set[N], *, max_hops: int
) -> list[N] | None:
    """Breadth-first shortest path from `start` to any node in `targets` (inclusive both ends)."""
    if start in targets:
        return [start]
    previous: dict[N, N | None] = {start: None}
    frontier: deque[tuple[N, int]] = deque([(start, 0)])
    while frontier:
        node, depth = frontier.popleft()
        if depth >= max_hops:
            continue
        for neighbor in sorted(adjacency.get(node, ()), key=str):
            if neighbor in previous:
                continue
            previous[neighbor] = node
            if neighbor in targets:
                path = [neighbor]
                step: N | None = node
                while step is not None:
                    path.append(step)
                    step = previous[step]
                return path[::-1]
            frontier.append((neighbor, depth + 1))
    return None


def _connect(
    concept_ids: set[UUID], adjacency: Mapping[UUID, set[UUID]], max_hops: int
) -> set[UUID]:
    """Greedily attach each selected concept to the growing tree by its shortest join path."""
    ordered = sorted(concept_ids, key=str)
    if len(ordered) < 2:
        return set(ordered)
    tree = {ordered[0]}
    for concept_id in ordered[1:]:
        if concept_id in tree:
            continue
        path = shortest_path(adjacency, concept_id, tree, max_hops=max_hops)
        tree.update(path if path is not None else [concept_id])
    return tree


def select_subgraph_ids(
    ranked_ids: Sequence[str],
    *,
    concepts: Sequence[Concept],
    terms: Sequence[Term],
    attributes: Sequence[SqlAttribute],
    rules: Sequence[BusinessRule],
    relationships: Sequence[Relationship],
    top_k: int,
    max_join_hops: int = DEFAULT_MAX_JOIN_HOPS,
) -> set[UUID]:
    """Return ids of every ontology row to keep for a question.

    Only rows passed in are eligible, so callers keep audience filtering fail-closed by
    filtering before calling; ranked ids that are not among them are ignored.
    """
    concept_by_id = {c.id: c for c in concepts}
    term_by_id = {t.id: t for t in terms}
    attr_by_id = {a.id: a for a in attributes}
    rule_by_id = {r.id: r for r in rules}
    eligible = {str(i) for i in (*concept_by_id, *term_by_id, *attr_by_id, *rule_by_id)}
    seeds = [UUID(i) for i in ranked_ids if i in eligible][: max(0, top_k)]

    keep_concepts: set[UUID] = set()
    keep_terms: set[UUID] = set()
    keep_attrs: set[UUID] = set()
    keep_rules: set[UUID] = set()

    def _keep_attr(attr: SqlAttribute) -> None:
        keep_attrs.add(attr.id)
        if attr.concept_id in concept_by_id:
            keep_concepts.add(attr.concept_id)

    def _keep_rule(rule: BusinessRule) -> None:
        keep_rules.add(rule.id)
        keep_concepts.update(c for c in rule.applies_to_concept_ids if c in concept_by_id)

    for seed in seeds:
        if seed in concept_by_id:
            keep_concepts.add(seed)
        elif seed in attr_by_id:
            _keep_attr(attr_by_id[seed])
        elif seed in rule_by_id:
            _keep_rule(rule_by_id[seed])
        elif seed in term_by_id:
            term = term_by_id[seed]
            keep_terms.add(term.id)
            if term.target_id in concept_by_id:
                keep_concepts.add(term.target_id)
            elif term.target_id in attr_by_id:
                _keep_attr(attr_by_id[term.target_id])
            elif term.target_id in rule_by_id:
                _keep_rule(rule_by_id[term.target_id])

    # Parents carry the table and subtype filters a child concept relies on.
    pending = list(keep_concepts)
    while pending:
        parent_id = concept_by_id[pending.pop()].parent_concept_id
        if parent_id in concept_by_id and parent_id not in keep_concepts:
            keep_concepts.add(parent_id)
            pending.append(parent_id)

    adjacency = build_adjacency(
        (rel.from_concept_id, rel.to_concept_id)
        for rel in relationships
        if rel.from_concept_id in concept_by_id and rel.to_concept_id in concept_by_id
    )
    keep_concepts = _connect(keep_concepts, adjacency, max_join_hops)

    keep_terms.update(t.id for t in terms if t.target_id in keep_concepts)
    keep_attrs.update(a.id for a in attributes if a.concept_id in keep_concepts)
    keep_rules.update(
        r.id for r in rules if any(c in keep_concepts for c in r.applies_to_concept_ids)
    )
    keep_rels = {
        rel.id
        for rel in relationships
        if rel.from_concept_id in keep_concepts and rel.to_concept_id in keep_concepts
    }
    return keep_concepts | keep_terms | keep_attrs | keep_rules | keep_rels
