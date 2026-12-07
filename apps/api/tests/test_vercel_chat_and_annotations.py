"""Tests for PydanticAI VercelAIAdapter Generative UI chat & Step 2 annotations APIs."""

from __future__ import annotations

from unittest.mock import PropertyMock, patch
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from pydantic_ai import RunContext
from pydantic_ai.models.test import TestModel
from pydantic_ai.toolsets import AbstractToolset
from pydantic_ai.usage import RunUsage

from app.auth.security import Principal
from app.llm.decisions import DecisionEngine, GeminiDecisionProvider
from app.llm.providers import LlmClient
from app.sql_engine.chat_agent import ChatAgentDeps
from app.sql_engine.demo_target import build_demo_ask_target
from app.sql_engine.follow_up_capability import suggest_follow_ups
from app.sql_engine.governed_sql_capability import execute_governed_sql, governed_sql_capability
from app.sql_engine.ontology_capability import (
    describe_concept,
    find_join_path,
    inspect_ontology,
    list_golden_examples,
    ontology_capability,
    search_ontology,
)
from app.sql_engine.ontology_search import InMemoryOntologySearch


def _make_principal(
    mode: str = "internal", end_tenant_id: str | None = None
) -> Principal:
    claims = {"airline_org_id": end_tenant_id} if end_tenant_id else {}
    return Principal(
        workspace_id=uuid4(),
        execution_mode="b2b2b" if mode == "b2b2b" else "internal",
        workos_user_id="steward_test" if mode == "internal" else None,
        end_tenant_id=end_tenant_id,
        end_user_id=f"user_{end_tenant_id}" if end_tenant_id else None,
        claims=claims,
    )


def _make_deps(principal: Principal, *, execute_query: bool = True) -> ChatAgentDeps:
    target = build_demo_ask_target(principal.execution_mode)
    return ChatAgentDeps(
        principal=principal,
        target=target,
        search=InMemoryOntologySearch(target.context),
        decision_engine=DecisionEngine(provider_client=GeminiDecisionProvider("")),
        source_label="Sample airline data",
        execute_query=execute_query,
    )


def _make_run_ctx(deps: ChatAgentDeps) -> RunContext[ChatAgentDeps]:
    return RunContext(deps=deps, model=TestModel(), usage=RunUsage())


@pytest.mark.asyncio
async def test_inspect_ontology_filters_b2b2b_audience() -> None:
    internal_ctx = _make_run_ctx(_make_deps(_make_principal("internal")))
    b2b_ctx = _make_run_ctx(_make_deps(_make_principal("b2b2b", end_tenant_id="skyline_air")))

    internal_out = await inspect_ontology(
        internal_ctx, "Show platform gross margin and MRR by airline"
    )
    b2b_out = await inspect_ontology(
        b2b_ctx, "What first class bookings have at-risk connections?"
    )

    assert internal_out["execution_mode"] == "internal"
    assert any(c.get("audience") == "internal_only" for c in internal_out["concepts"])

    assert b2b_out["execution_mode"] == "b2b2b"
    assert b2b_out["end_tenant_id"] == "skyline_air"
    assert b2b_out["concepts"]
    assert all(c.get("audience") == "b2b2b_exposed" for c in b2b_out["concepts"])


@pytest.mark.asyncio
async def test_search_ontology_never_returns_internal_items_to_b2b2b() -> None:
    internal_ctx = _make_run_ctx(_make_deps(_make_principal("internal")))
    b2b_ctx = _make_run_ctx(_make_deps(_make_principal("b2b2b", end_tenant_id="skyline_air")))

    internal_hits = await search_ontology(internal_ctx, "platform MRR margin")
    b2b_hits = await search_ontology(b2b_ctx, "platform MRR margin")

    assert any("MRR" in item["name"] for item in internal_hits["items"])
    assert not any("MRR" in item["name"] for item in b2b_hits["items"])


@pytest.mark.asyncio
async def test_describe_concept_and_join_path_use_verified_relationships() -> None:
    ctx = _make_run_ctx(_make_deps(_make_principal("internal")))
    concepts = ctx.deps.target.context.concepts_detail
    relationships = ctx.deps.target.context.relationships_detail
    assert relationships, "sample ontology should ship verified joins"
    edge = relationships[0]

    described = await describe_concept(ctx, edge["from"].upper())
    assert described["concept"]["name"] == edge["from"]
    assert edge in described["relationships"]

    path = await find_join_path(ctx, edge["from"], edge["to"])
    assert path["path"] == [edge["from"], edge["to"]]
    assert path["joins"] == [edge]

    unknown = await describe_concept(ctx, "Not A Concept")
    assert "error" in unknown
    assert unknown["available_concepts"] == [c["name"] for c in concepts]


@pytest.mark.asyncio
async def test_find_join_path_reports_missing_path_instead_of_guessing() -> None:
    ctx = _make_run_ctx(_make_deps(_make_principal("internal")))
    names = [c["name"] for c in ctx.deps.target.context.concepts_detail]
    linked = {r["from"] for r in ctx.deps.target.context.relationships_detail} | {
        r["to"] for r in ctx.deps.target.context.relationships_detail
    }
    isolated = next((n for n in names if n not in linked), None)
    if isolated is None:
        pytest.skip("every sample concept is joined")
    target = next(n for n in sorted(linked) if n in names)
    result = await find_join_path(ctx, isolated, target)
    assert result["joins"] == []
    assert "Do not guess" in result["note"]


@pytest.mark.asyncio
async def test_execute_governed_sql_blocks_internal_table_in_b2b2b() -> None:
    b2b_ctx = _make_run_ctx(
        _make_deps(_make_principal("b2b2b", end_tenant_id="skyline_air"), execute_query=False)
    )
    result = await execute_governed_sql(
        b2b_ctx,
        sql="SELECT airline_org_id, platform_mrr_usd FROM internal_billing",
        dialect="postgres",
        title="Platform MRR",
        visualization="bar",
    )
    assert result["status"] == "blocked"
    assert "internal_billing" in result["error"]
    assert result["guarded_sql"] is None


@pytest.mark.asyncio
async def test_execute_governed_sql_injects_cte_shadowing_for_b2b2b() -> None:
    b2b_ctx = _make_run_ctx(
        _make_deps(_make_principal("b2b2b", end_tenant_id="skyline_air"), execute_query=False)
    )
    result = await execute_governed_sql(
        b2b_ctx,
        sql="SELECT booking_ref, cabin_class FROM tbl_booking WHERE cabin_class = 'FIRST'",
        dialect="postgres",
        title="First Class Bookings",
        visualization="table",
    )
    assert result["status"] == "sql_preview_only"
    assert result["guarded_sql"] is not None
    assert "__scoped_tbl_booking" in result["guarded_sql"]
    assert result["provenance"]["bound_params"] == {"claim_airline_org_id": "skyline_air"}
    assert "tbl_booking" in result["provenance"]["scoped_tables"]


@pytest.mark.asyncio
async def test_list_golden_examples_respects_b2b2b_audience() -> None:
    internal_ctx = _make_run_ctx(_make_deps(_make_principal("internal")))
    b2b_ctx = _make_run_ctx(_make_deps(_make_principal("b2b2b", end_tenant_id="nordic_wings")))
    question = "Show platform gross margin and MRR by airline"

    internal_items = await list_golden_examples(internal_ctx, question, limit=10)
    b2b_items = await list_golden_examples(b2b_ctx, question, limit=10)

    assert internal_items[0]["question"] == question
    assert any(item["audience"] == "internal_only" for item in internal_items)
    assert b2b_items
    assert all(item["audience"] == "b2b2b_exposed" for item in b2b_items)
    assert all("internal_billing" not in item["sql"] for item in b2b_items)


@pytest.mark.asyncio
async def test_capabilities_bundle_their_tools_and_instructions() -> None:
    ctx = _make_run_ctx(_make_deps(_make_principal("b2b2b", end_tenant_id="skyline_air")))

    ontology_toolset = ontology_capability.get_toolset()
    sql_toolset = governed_sql_capability.get_toolset()
    assert isinstance(ontology_toolset, AbstractToolset)
    assert isinstance(sql_toolset, AbstractToolset)
    ontology_tools = await ontology_toolset.get_tools(ctx)
    sql_tools = await sql_toolset.get_tools(ctx)
    assert set(ontology_tools) == {
        "search_ontology",
        "describe_concept",
        "find_join_path",
        "list_golden_examples",
        "inspect_ontology",
    }
    assert set(sql_tools) == {"execute_governed_sql"}

    instructions = ontology_capability.get_instructions()
    assert instructions is not None
    summary = next(i for i in instructions if callable(i))(ctx)
    assert "Caller scope: b2b2b (customer skyline_air)" in summary
    assert "Platform MRR" not in summary


def _chat_payload() -> dict[str, object]:
    return {
        "id": "test-chat-1",
        "trigger": "submit-message",
        "messages": [
            {
                "id": "msg-1",
                "role": "user",
                "parts": [
                    {
                        "type": "text",
                        "text": "What are the average flight delay minutes by delay reason?",
                    }
                ],
            }
        ],
    }


def test_vercel_ai_chat_endpoint_streams_sdk_v7_protocol(client: TestClient) -> None:
    """Verify POST /v1/chat/vercel streams native Vercel AI SDK v7 UI message events."""
    with (
        patch.object(LlmClient, "is_configured", new_callable=PropertyMock, return_value=True),
        patch(
            "app.api.chat_routes.build_pydantic_model",
            return_value=(TestModel(call_tools=[]), None),
        ),
    ):
        resp = client.post("/v1/chat/vercel", json=_chat_payload())

    assert resp.status_code == 200
    assert resp.headers.get("x-vercel-ai-ui-message-stream") == "v1"
    body = resp.text
    assert "data:" in body
    assert '"type":"text-delta"' in body or '"type": "text-delta"' in body
    assert "[DONE]" in body


def test_vercel_ai_chat_runs_every_ontology_tool(client: TestClient) -> None:
    """TestModel calls each tool once; every tool must succeed against the sample target."""
    with (
        patch.object(LlmClient, "is_configured", new_callable=PropertyMock, return_value=True),
        patch(
            "app.api.chat_routes.build_pydantic_model",
            return_value=(TestModel(), None),
        ),
    ):
        resp = client.post("/v1/chat/vercel", json=_chat_payload())

    assert resp.status_code == 200
    for tool in (
        "search_ontology",
        "describe_concept",
        "find_join_path",
        "list_golden_examples",
        "inspect_ontology",
        "execute_governed_sql",
    ):
        assert tool in resp.text
    assert '"type":"tool-output-error"' not in resp.text


def test_vercel_ai_chat_requires_a_generation_model(client: TestClient) -> None:
    with patch.object(LlmClient, "is_configured", new_callable=PropertyMock, return_value=False):
        resp = client.post("/v1/chat/vercel", json=_chat_payload())
    assert resp.status_code == 503
    assert "generation model" in resp.json()["detail"]


def test_vercel_ai_chat_rejects_unknown_version(client: TestClient) -> None:
    resp = client.post(
        "/v1/chat/vercel",
        json=_chat_payload(),
        headers={"X-Ontology-Version": str(uuid4())},
    )
    assert resp.status_code in (404, 503)


def test_annotations_routes_forbid_b2b2b_end_tenant_mutations(client: TestClient) -> None:
    """B2B2B customer tokens must receive 403 on internal annotation/golden-query writes."""
    token_resp = client.post(
        "/v1/embed/tokens",
        json={
            "end_tenant_id": "skyline_air",
            "end_user_id": "ops_user_1",
            "claims": {"airline_org_id": "skyline_air"},
        },
    )
    assert token_resp.status_code == 200
    token = token_resp.json()["token"]

    fake_source_id = str(uuid4())
    resp = client.post(
        f"/v1/sources/{fake_source_id}/golden-queries",
        headers={"X-Embed-Token": token},
        json={
            "question": "Test question",
            "certified_sql": "SELECT 1 FROM tbl_booking",
            "dialect": "postgres",
            "execution_mode": "b2b2b",
        },
    )
    assert resp.status_code == 403

    rule_resp = client.post(
        f"/v1/sources/{fake_source_id}/business-rules",
        headers={"X-Embed-Token": token},
        json={
            "name": "Unauthorized Rule",
            "description": "Should be rejected for B2B2B caller",
            "sql_predicate": "1 = 1",
            "audience": "b2b2b_exposed",
        },
    )
    assert rule_resp.status_code == 403


@pytest.mark.asyncio
async def test_suggest_follow_ups_dedupes_trims_and_caps() -> None:
    ctx = _make_run_ctx(_make_deps(_make_principal("internal")))
    result = await suggest_follow_ups(
        ctx,
        [
            "  Survival   rate by sex? ",
            "survival rate BY SEX?",
            "",
            "Average fare by class?",
            "x" * 500,
            "One too many?",
        ],
    )
    assert result["questions"] == [
        "Survival rate by sex?",
        "Average fare by class?",
        "x" * 120,
    ]

