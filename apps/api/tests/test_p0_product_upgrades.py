"""Unit tests for P0 product upgrades: chat provenance/cache, channel scopes, API keys, and sampling."""

from __future__ import annotations

from typing import Any
from unittest.mock import AsyncMock, patch
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from pydantic_ai import RunContext
from pydantic_ai.models.test import TestModel
from pydantic_ai.usage import RunUsage

from app.api.chat_routes import _extract_last_user_question
from app.auth.security import (
    DEV_WORKSPACE_ID,
    WORKSPACE_API_KEY_PREFIX,
    EmbedTokenRequest,
    Principal,
    generate_workspace_api_key,
    hash_workspace_api_key,
    mint_embed_token,
    require_channel,
)
from app.connectors.base import DatabaseConnector, SchemaProfileResult
from app.llm.decisions import DecisionEngine, GeminiDecisionProvider
from app.llm.embeddings import EmbeddingClient, EmbeddingProvider
from app.llm.providers import GoogleLlmProvider, LlmClient
from app.sql_engine.ask_pipeline import run_governed_ask
from app.sql_engine.ask_target import fixed_ask_target
from app.sql_engine.cache import TwoTierSemanticCache
from app.sql_engine.chat_agent import ChatAgentDeps
from app.sql_engine.demo_target import build_demo_ask_target, build_demo_synthesizer
from app.sql_engine.governed_sql_capability import execute_governed_sql
from app.sql_engine.ontology_search import InMemoryOntologySearch
from app.sql_engine.provenance import ProvenanceEntry


class _CountingConnector(DatabaseConnector):
    dialect = "postgres"

    def __init__(self, rows: list[dict[str, Any]]) -> None:
        self.rows = rows
        self.calls = 0

    async def profile_schema(self) -> SchemaProfileResult:
        return SchemaProfileResult(dialect="postgres", tables=[])

    async def execute_readonly(
        self, sql: str, params: dict[str, Any], *, timeout_seconds: int = 15
    ) -> tuple[list[str], list[dict[str, Any]]]:
        self.calls += 1
        tenant = next(iter(params.values()), "internal")
        return ["tenant", "cnt"], [{"tenant": tenant, "cnt": len(self.rows)}]


class _FakeEmbeddingProvider(EmbeddingProvider):
    provider_name = "gemini"

    def __init__(self) -> None:
        self.calls: list[list[str]] = []

    @property
    def is_configured(self) -> bool:
        return True

    async def embed_texts(
        self, texts: list[str], *, model: str, dimensions: int
    ) -> list[list[float]]:
        self.calls.append(texts)
        return [[0.5] * 8 for _ in texts]


def _make_b2b_principal(
    workspace_id: Any, tenant: str, *, channels: list[str] | None = None
) -> Principal:
    return Principal(
        workspace_id=workspace_id,
        execution_mode="b2b2b",
        end_tenant_id=tenant,
        end_user_id=f"user-{tenant}",
        claims={"airline_org_id": tenant},
        allowed_channels=channels or ["embed_ui", "ask_api", "mcp"],
    )


@pytest.mark.asyncio
async def test_execute_governed_sql_records_provenance_and_isolates_tier2_cache() -> None:
    workspace_id = uuid4()
    version_id = uuid4()
    cache = TwoTierSemanticCache(enable_redis=False)
    connector = _CountingConnector(rows=[{"id": 1}])
    demo = build_demo_ask_target("b2b2b", version_key=f"v-{version_id}")
    target = fixed_ask_target(
        context=demo.context,
        version_key=f"v-{version_id}",
        policy=demo.policy_for("postgres"),
        connector=connector,
    )
    recorded: list[ProvenanceEntry] = []

    async def recorder(entry: ProvenanceEntry) -> None:
        recorded.append(entry)

    def make_ctx(tenant: str) -> RunContext[ChatAgentDeps]:
        deps = ChatAgentDeps(
            principal=_make_b2b_principal(workspace_id, tenant),
            target=target,
            search=InMemoryOntologySearch(target.context),
            decision_engine=DecisionEngine(provider_client=GeminiDecisionProvider("")),
            source_label="Airline",
            fixed_dialect="postgres",
            version_id=version_id,
            cache_client=cache,
            provenance_recorder=recorder,
            channel="embed_ui",
            user_question="How many bookings do we have?",
        )
        return RunContext(deps=deps, model=TestModel(), usage=RunUsage())

    sql = "SELECT COUNT(*) AS cnt FROM tbl_booking"
    first = await execute_governed_sql(make_ctx("skyline_air"), sql=sql, dialect="postgres", title="Bookings")
    assert first["status"] == "answered"
    assert first["provenance"]["cache_tier"] == "miss"
    assert first["rows"] == [{"tenant": "skyline_air", "cnt": 1}]
    assert connector.calls == 1

    # Second call for the SAME tenant hits Tier-2 isolated cache without hitting DB
    second = await execute_governed_sql(make_ctx("skyline_air"), sql=sql, dialect="postgres", title="Bookings")
    assert second["status"] == "answered"
    assert second["provenance"]["cache_tier"] == "result"
    assert second["rows"] == [{"tenant": "skyline_air", "cnt": 1}]
    assert connector.calls == 1

    # Different tenant MUST NOT hit skyline_air's Tier-2 cache
    other = await execute_governed_sql(make_ctx("nordic_wings"), sql=sql, dialect="postgres", title="Bookings")
    assert other["status"] == "answered"
    assert other["provenance"]["cache_tier"] == "miss"
    assert other["rows"] == [{"tenant": "nordic_wings", "cnt": 1}]
    assert connector.calls == 2

    # Blocked attempt also records provenance
    blocked = await execute_governed_sql(
        make_ctx("skyline_air"),
        sql="SELECT * FROM tbl_platform_mrr",
        dialect="postgres",
        title="Platform MRR",
    )
    assert blocked["status"] == "blocked"
    assert len(recorded) == 4
    assert [r.status for r in recorded] == ["answered", "answered", "answered", "blocked"]
    assert recorded[0].version_id == version_id
    assert recorded[0].question == "How many bookings do we have?"
    assert recorded[1].cache_tier == "result"


@pytest.mark.asyncio
async def test_ask_pipeline_populates_tier1_cache_embedding() -> None:
    cache = TwoTierSemanticCache(enable_redis=False)
    provider = _FakeEmbeddingProvider()
    embedder = EmbeddingClient(provider_client=provider)
    principal = Principal(
        workspace_id=uuid4(),
        execution_mode="internal",
        workos_user_id="steward",
    )
    target = build_demo_ask_target("internal")
    synth = build_demo_synthesizer(LlmClient("sql_gen", provider_client=GoogleLlmProvider("")))

    resp = await run_governed_ask(
        question="What first class bookings have at-risk connections?",
        principal=principal,
        target=target,
        synthesizer=synth,
        execute_query=False,
        cache_client=cache,
        decision_engine=DecisionEngine(provider_client=GeminiDecisionProvider("")),
        embedding_client=embedder,
    )
    assert resp.status == "sql_preview_only"
    assert len(provider.calls) == 1
    stored_buckets = list(cache._mem_templates.values())
    assert stored_buckets and stored_buckets[0][0].embedding == [0.5] * 8


def test_extract_last_user_question_handles_parts_and_content() -> None:
    payload_parts = {
        "messages": [
            {"role": "user", "parts": [{"type": "text", "text": "First question"}]},
            {"role": "assistant", "parts": [{"type": "text", "text": "Answer"}]},
            {"role": "user", "parts": [{"type": "text", "text": "Follow-up by month"}]},
        ]
    }
    assert _extract_last_user_question(payload_parts) == "Follow-up by month"
    assert (
        _extract_last_user_question({"messages": [{"role": "user", "content": "Simple prompt"}]})
        == "Simple prompt"
    )
    assert _extract_last_user_question({"messages": []}) is None
    assert _extract_last_user_question("invalid") is None


def test_require_channel_and_endpoint_enforcement(client: TestClient) -> None:
    internal = Principal(workspace_id=DEV_WORKSPACE_ID, execution_mode="internal")
    require_channel(internal, "embed_ui")
    require_channel(internal, "mcp")

    api_only = mint_embed_token(
        DEV_WORKSPACE_ID,
        EmbedTokenRequest(
            end_tenant_id="skyline_air",
            claims={"airline_org_id": "skyline_air"},
            allowed_channels=["ask_api"],
        ),
    )

    # Disallowed on Vercel chat (embed_ui)
    chat_res = client.post(
        "/v1/chat/vercel",
        headers={"X-Embed-Token": api_only.token},
        json={"messages": [{"role": "user", "parts": [{"type": "text", "text": "hi"}]}]},
    )
    assert chat_res.status_code == 403

    # Disallowed on MCP channel via /v1/ask
    mcp_res = client.post(
        "/v1/ask",
        headers={"X-Embed-Token": api_only.token},
        json={"question": "Show bookings", "channel": "mcp", "execute_query": False},
    )
    assert mcp_res.status_code == 403


def test_workspace_api_key_generation_and_fail_closed_auth(client: TestClient) -> None:
    plaintext, prefix, digest = generate_workspace_api_key()
    assert plaintext.startswith(WORKSPACE_API_KEY_PREFIX)
    assert prefix == plaintext[:16]
    assert digest == hash_workspace_api_key(plaintext)

    # Invalid mb_live_ key must fail closed with 401 and NEVER fall back to dev bypass
    with patch("app.auth.security.AsyncSessionLocal") as mock_session_cls:
        session = AsyncMock()
        session.scalar.return_value = None
        mock_session_cls.return_value.__aenter__.return_value = session
        res = client.get("/v1/me", headers={"Authorization": f"Bearer {plaintext}"})
        assert res.status_code == 401
