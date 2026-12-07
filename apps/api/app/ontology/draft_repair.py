"""Repair model-drafted ontology items against the profiled schema before they are saved.

Generation models sometimes leave `primary_table` empty, quote it, or use a display name.
Saved concepts without a table give SQL generation no columns, so links are resolved here
deterministically; whatever still cannot be resolved is left empty for the health check.
"""

from __future__ import annotations

import re
from collections import Counter
from collections.abc import Sequence
from typing import TYPE_CHECKING

from app.connectors.base import SchemaProfileResult

if TYPE_CHECKING:
    from app.ontology.auto_drafter import DraftedConcept

__all__ = ["TableCatalog", "link_concept_tables"]

_QUOTES = re.compile(r"[\"`\[\]]")
_TABLE_PREFIX = re.compile(r"^(tbl_|ref_|dim_|fact_)")
_NON_WORD = re.compile(r"[^a-z0-9]+")


def _normalize_ref(raw: str) -> str:
    return _QUOTES.sub("", raw).strip().lower()


def _name_key(text: str) -> str:
    return _NON_WORD.sub("", text.lower())


def _singular(key: str) -> str:
    if key.endswith("ies"):
        return key[:-3] + "y"
    if key.endswith(("sses", "xes")):
        return key[:-2]
    if key.endswith("ss"):
        return key
    return key.removesuffix("s")


class TableCatalog:
    """Profiled tables addressable by `schema.table`, unique bare name, or business-style name."""

    def __init__(self, profile: SchemaProfileResult) -> None:
        tables = [(t.schema_name, t.table_name) for t in profile.tables]
        bare_counts = Counter(name.lower() for _, name in tables)
        self._by_ref: dict[str, str] = {}
        name_candidates: dict[str, set[str]] = {}
        for schema, name in tables:
            canonical = f"{schema}.{name}"
            self._by_ref[canonical.lower()] = canonical
            if bare_counts[name.lower()] == 1:
                self._by_ref[name.lower()] = canonical
            key = _singular(_name_key(_TABLE_PREFIX.sub("", name.lower())))
            name_candidates.setdefault(key, set()).add(canonical)
        # Only unambiguous business-name matches are usable.
        self._by_name = {k: next(iter(v)) for k, v in name_candidates.items() if len(v) == 1}

    def resolve_ref(self, raw: str) -> str | None:
        """Resolve a table reference as written (quotes, case, optional schema)."""
        return self._by_ref.get(_normalize_ref(raw)) if raw.strip() else None

    def resolve_name(self, concept_name: str) -> str | None:
        """Resolve a concept name such as "Passenger Class" to `passenger_classes`."""
        return self._by_name.get(_singular(_name_key(concept_name)))


def link_concept_tables(
    concepts: Sequence[DraftedConcept], profile: SchemaProfileResult
) -> tuple[list[DraftedConcept], list[str]]:
    """Return concepts with canonical `schema.table` links and the names left unresolved."""
    catalog = TableCatalog(profile)
    resolved: dict[str, str] = {}
    for concept in concepts:
        table = catalog.resolve_ref(concept.primary_table) or (
            None if concept.parent_concept_name else catalog.resolve_name(concept.name)
        )
        if table is not None:
            resolved[concept.name] = table

    # Subtypes share their parent's table; repeat to follow multi-level hierarchies.
    changed = True
    while changed:
        changed = False
        for concept in concepts:
            parent = concept.parent_concept_name
            if concept.name not in resolved and parent and parent in resolved:
                resolved[concept.name] = resolved[parent]
                changed = True

    # A subtype whose parent never resolved may still match a table by its own name.
    for concept in concepts:
        if concept.name not in resolved and (table := catalog.resolve_name(concept.name)):
            resolved[concept.name] = table

    linked = [
        concept.model_copy(update={"primary_table": resolved.get(concept.name, "")})
        for concept in concepts
    ]
    unresolved = [c.name for c in linked if not c.primary_table]
    return linked, unresolved
