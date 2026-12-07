"""Model-drafted concepts are linked to profiled tables before they are saved."""

from __future__ import annotations

from typing import Any, cast

import pytest
from pydantic import BaseModel

from app.connectors.base import ProfiledColumn, ProfiledTable, SchemaProfileResult
from app.llm.providers import LlmClient
from app.ontology.auto_drafter import (
    DraftedConcept,
    LlmOntologyDraft,
    draft_ontology_from_profile,
)
from app.ontology.draft_repair import TableCatalog, link_concept_tables


def _table(schema: str, name: str) -> ProfiledTable:
    return ProfiledTable(
        schema_name=schema,
        table_name=name,
        columns=[ProfiledColumn(column_name="id", data_type="integer", is_primary_key=True)],
    )


def _profile(*tables: ProfiledTable) -> SchemaProfileResult:
    return SchemaProfileResult(dialect="postgres", tables=list(tables))


def _concept(name: str, table: str = "", parent: str | None = None) -> DraftedConcept:
    return DraftedConcept(
        name=name, description=name, primary_table=table, parent_concept_name=parent
    )


TITANIC = _profile(_table("public", "passengers"), _table("public", "passenger_classes"))


def test_resolve_ref_accepts_quotes_case_and_optional_schema() -> None:
    catalog = TableCatalog(TITANIC)
    assert catalog.resolve_ref('"public"."Passengers"') == "public.passengers"
    assert catalog.resolve_ref("passenger_classes") == "public.passenger_classes"
    assert catalog.resolve_ref("") is None
    assert catalog.resolve_ref("missing") is None


def test_bare_name_is_ambiguous_across_schemas() -> None:
    catalog = TableCatalog(_profile(_table("a", "orders"), _table("b", "orders")))
    assert catalog.resolve_ref("orders") is None
    assert catalog.resolve_ref("b.orders") == "b.orders"
    assert catalog.resolve_name("Order") is None


def test_links_empty_tables_by_concept_name_and_inherits_for_subtypes() -> None:
    linked, unresolved = link_concept_tables(
        [
            _concept("Passenger"),
            _concept("Passenger Class"),
            _concept("Survivor", parent="Passenger"),
            _concept("Child Survivor", parent="Survivor"),
            _concept("Ticket Office"),
        ],
        TITANIC,
    )
    tables = {c.name: c.primary_table for c in linked}
    assert tables == {
        "Passenger": "public.passengers",
        "Passenger Class": "public.passenger_classes",
        "Survivor": "public.passengers",
        "Child Survivor": "public.passengers",
        "Ticket Office": "",
    }
    assert unresolved == ["Ticket Office"]


def test_explicit_table_wins_over_name_match() -> None:
    linked, _ = link_concept_tables(
        [_concept("Passenger", table="PUBLIC.PASSENGER_CLASSES")], TITANIC
    )
    assert linked[0].primary_table == "public.passenger_classes"


class _FakeDraftClient:
    provider_name = "fake"
    model_slug = "fake:drafter"
    is_configured = True

    def __init__(self, draft: LlmOntologyDraft) -> None:
        self._draft = draft

    async def generate_structured[T: BaseModel](self, *, output_type: type[T], **_: Any) -> T:
        assert output_type is LlmOntologyDraft
        return cast(T, self._draft)


@pytest.mark.asyncio
async def test_llm_draft_links_concepts_to_tables() -> None:
    client = _FakeDraftClient(LlmOntologyDraft(concepts=[_concept("Passenger", table="")]))
    result = await draft_ontology_from_profile(TITANIC, llm_client=cast(LlmClient, client))
    assert result.draft_mode == "llm"
    assert [c.primary_table for c in result.concepts] == ["public.passengers"]


@pytest.mark.asyncio
async def test_llm_draft_without_any_table_link_falls_back_to_heuristic() -> None:
    client = _FakeDraftClient(LlmOntologyDraft(concepts=[_concept("Weather"), _concept("Moon")]))
    result = await draft_ontology_from_profile(TITANIC, llm_client=cast(LlmClient, client))
    assert result.draft_mode == "heuristic_fallback"
    assert all(c.primary_table for c in result.concepts)
