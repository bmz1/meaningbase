"""Tests for PydanticAI VercelAIAdapter Generative UI chat & Step 2 annotations APIs."""

from __future__ import annotations

from unittest.mock import patch
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from pydantic_ai import RunContext
from pydantic_ai.models.test import TestModel
from pydantic_ai.usage import RunUsage

from app.auth.security import Principal
from app.main import app
from app.sql_engine.chat_agent import (
    ChatAgentDeps,
    execute_governed_sql,
    inspect_ontology,
    list_golden_examples,
)

client = TestClient(app)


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


def _make_run_ctx(deps: ChatAgentDeps) -> RunContext[ChatAgentDeps]:
    return RunContext(deps=deps, model=TestModel(), usage=RunUsage())


@pytest.mark.asyncio
async def test_inspect_ontology_filters_b2b2b_audience() -> None:
    internal_ctx = _make_run_ctx(ChatAgentDeps(principal=_make_principal("internal")))
    b2b_ctx = _make_run_ctx(
        ChatAgentDeps(principal=_make_principal("b2b2b", end_tenant_id="skyline_air"))
    )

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
    assert all(c.get("audience") == "b2b2b_exposed" for c in b2b_out["concepts"])


@pytest.mark.asyncio
async def test_execute_governed_sql_blocks_internal_table_in_b2b2b() -> None:
    b2b_ctx = _make_run_ctx(
        ChatAgentDeps(
            principal=_make_principal("b2b2b", end_tenant_id="skyline_air"),
            execute_query=False,
        )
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
        ChatAgentDeps(
            principal=_make_principal("b2b2b", end_tenant_id="skyline_air"),
            execute_query=False,
        )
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
    internal_ctx = _make_run_ctx(ChatAgentDeps(principal=_make_principal("internal")))
    b2b_ctx = _make_run_ctx(
        ChatAgentDeps(principal=_make_principal("b2b2b", end_tenant_id="nordic_wings"))
    )
    internal_items = await list_golden_examples(internal_ctx)
    b2b_items = await list_golden_examples(b2b_ctx)

    assert any(item["audience"] == "internal_only" for item in internal_items)
    assert all(item["audience"] == "b2b2b_exposed" for item in b2b_items)


def test_vercel_ai_chat_endpoint_streams_sdk_v7_protocol() -> None:
    """Verify POST /v1/chat/vercel streams native Vercel AI SDK v7 UI message events."""
    payload = {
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

    with patch(
        "app.api.chat_routes.build_pydantic_model",
        return_value=(TestModel(call_tools=[]), None),
    ):
        resp = client.post("/v1/chat/vercel", json=payload)

    assert resp.status_code == 200
    assert resp.headers.get("x-vercel-ai-ui-message-stream") == "v1"
    body = resp.text
    assert "data:" in body
    assert '"type":"text-delta"' in body or '"type": "text-delta"' in body
    assert "[DONE]" in body


def test_annotations_routes_forbid_b2b2b_end_tenant_mutations() -> None:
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
