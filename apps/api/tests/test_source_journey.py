"""Regression coverage for source-bound Ask and self-hosted Studio authentication."""

import json
from collections.abc import Iterator
from typing import Any
from uuid import UUID, uuid4

import httpx
import pytest
from fastapi.testclient import TestClient
from pydantic import BaseModel

from app.api import ask_routes, ask_targets
from app.auth.security import DEV_WORKSPACE_ID
from app.db.models import DataSource, OntologyVersion, Workspace
from app.db.session import get_db
from app.llm import decisions, openrouter_catalog
from app.llm.decisions import DecisionProviderName, OntologyCandidate, OpenRouterDecisionProvider
from app.llm.reranking import OpenRouterReranker
from app.main import app
from app.sql_engine.guard import TableIsolationRule, TenantPolicySpec, guard_and_rewrite_sql
from app.sql_engine.retriever import RetrievedOntologyContext
from app.sql_engine.synthesis import SynthesizedSql


class _SourceConnector:
    def __init__(self, source: DataSource) -> None:
        self.source = source

    async def execute_readonly(
        self, sql: str, params: dict[str, Any], *, timeout_seconds: int
    ) -> tuple[list[str], list[dict[str, Any]]]:
        assert self.source.name in sql
        return ["total"], [{"total": 7 if self.source.dialect == "postgres" else 19}]


class _GenerationProvider:
    is_configured = True

    def __init__(self, role: str, *, override_slug: str | None) -> None:
        assert role == "sql_gen"
        assert override_slug == "openai:workspace-model"
        self.model_slug = override_slug

    async def generate_structured[T: BaseModel](
        self, *, output_type: type[T], system_prompt: str, user_prompt: str
    ) -> T:
        assert output_type is SynthesizedSql
        table = "north_orders" if "north_orders" in user_prompt else "south_orders"
        return output_type.model_validate(
            {"sql": f"SELECT COUNT(*) AS total FROM {table}", "explanation": "Counted orders."}
        )


async def test_ask_resolves_each_source_dialect_connector_and_model(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    records: dict[UUID, DataSource | OntologyVersion | Workspace] = {
        DEV_WORKSPACE_ID: Workspace(
            id=DEV_WORKSPACE_ID,
            llm_config_json={
                "generation_model": "openai:workspace-model",
                "decision_model": "typesafe/jev-1.14",
                "rerank_model": "cohere/rerank-v3.5",
            },
        )
    }
    version_ids: list[UUID] = []
    for name, dialect in [("north_orders", "postgres"), ("south_orders", "clickhouse")]:
        source_id = uuid4()
        version_id = uuid4()
        records[source_id] = DataSource(
            id=source_id, workspace_id=DEV_WORKSPACE_ID, name=name, dialect=dialect
        )
        records[version_id] = OntologyVersion(
            id=version_id,
            data_source_id=source_id,
            workspace_id=DEV_WORKSPACE_ID,
            status="published",
        )
        version_ids.append(version_id)

    class FakeSession:
        async def get(self, model: type[object], record_id: UUID) -> object:
            item = records.get(record_id)
            return item if isinstance(item, model) else None

    def session() -> Iterator[FakeSession]:
        yield FakeSession()

    async def set_scope(db: FakeSession, workspace_id: UUID) -> None:
        assert workspace_id == DEV_WORKSPACE_ID

    async def retrieve(
        db: FakeSession,
        version_id: UUID,
        *,
        execution_mode: str,
        source_id: UUID,
        question: str | None,
        embedding_client: object,
    ) -> RetrievedOntologyContext:
        assert question == "How many orders were placed?"
        version = records[version_id]
        source = records[source_id]
        assert isinstance(version, OntologyVersion) and version.data_source_id == source_id
        assert isinstance(source, DataSource)
        return RetrievedOntologyContext(
            candidates=[
                OntologyCandidate(
                    id="returns",
                    kind="concept",
                    name="Returns",
                    summary="Refunded items",
                    status="certified",
                ),
                OntologyCandidate(
                    id="orders",
                    kind="concept",
                    name="Orders",
                    summary="Orders that customers placed",
                    status="certified",
                ),
            ],
            table_columns={source.name: {"id": "integer"}},
        )

    async def skip_audit(*args: object, **kwargs: object) -> None:
        return None

    def decision_request(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        if request.url.path == "/api/v1/rerank":
            assert body["model"] == "cohere/rerank-v3.5"
            assert body["query"] == "How many orders were placed?"
            assert body["documents"][0].startswith("Returns")
            assert body["documents"][1].startswith("Orders")
            return httpx.Response(200, json={"results": [{"index": 1, "relevance_score": 0.94}]})
        assert request.url.path == "/api/alpha/decisions"
        assert body["model"] == "typesafe/jev-1.14"
        assert "How many orders were placed?" in body["state"]
        questions = body["questions"]
        assert questions["rel_orders"]["type"] == "noul"
        assert "rel_returns" not in questions
        assert "certified_answerable" in questions["answerability"]["criteria"]
        return httpx.Response(
            200,
            json={
                "answers": {
                    "rel_orders": {"type": "noul", "noul": 0.92},
                    "is_safe_read_intent": {"type": "noul", "noul": 0.99},
                    "answerability": {"type": "choice", "choice": "certified_answerable"},
                }
            },
        )

    def decision_provider(provider_name: DecisionProviderName) -> OpenRouterDecisionProvider:
        assert provider_name == "openrouter"
        return OpenRouterDecisionProvider("test-key", http_client=mock_client)

    mock_client = httpx.AsyncClient(transport=httpx.MockTransport(decision_request))
    monkeypatch.setattr(decisions, "build_decision_provider", decision_provider)
    monkeypatch.setitem(app.dependency_overrides, get_db, session)
    monkeypatch.setattr(ask_targets, "set_workspace_rls_context", set_scope)
    monkeypatch.setattr(ask_targets, "retrieve_ontology_context_from_db", retrieve)
    monkeypatch.setattr(ask_targets, "build_connector", _SourceConnector)
    monkeypatch.setattr(ask_targets, "LlmClient", _GenerationProvider)
    monkeypatch.setattr(
        ask_targets,
        "OpenRouterReranker",
        lambda model, key: OpenRouterReranker(model, "test-key", http_client=mock_client),
    )
    monkeypatch.setattr(ask_routes, "_persist_provenance", skip_audit)

    for index, (version_id, total, dialect) in enumerate(
        zip(version_ids, (7, 19), ("postgres", "clickhouse"), strict=True)
    ):
        endpoint = "/v1/ask" if index == 0 else "/v1/ask/stream"
        response = client.post(
            endpoint,
            json={
                "question": "How many orders were placed?",
                "version_id": str(version_id),
                "dialect": "clickhouse" if index == 0 else "postgres",
            },
        )
        assert response.status_code == 200
        if index == 0:
            assert response.json()["rows"] == [{"total": total}]
            assert response.json()["provenance"]["target_dialect"] == dialect
            assert response.json()["provenance"]["decision_model"] == "typesafe/jev-1.14"
            assert response.json()["provenance"]["rerank_model"] == "cohere/rerank-v3.5"
        else:
            assert "event: complete" in response.text
            assert f'"total": {total}' in response.text
            assert f'"target_dialect": "{dialect}"' in response.text
            assert '"decision_model": "typesafe/jev-1.14"' in response.text
    missing = client.post(
        "/v1/ask/stream",
        json={"question": "How many orders were placed?", "version_id": str(uuid4())},
    )
    assert missing.status_code == 404
    await mock_client.aclose()


def test_source_guard_binds_tables_to_catalog() -> None:
    policy = TenantPolicySpec(tables={"calendar": TableIsolationRule(mode="shared_reference")})
    catalog = {"calendar": ("reporting", "calendar")}
    query = guard_and_rewrite_sql(
        "SELECT day FROM calendar",
        dialect="postgres",
        execution_mode="b2b2b",
        policy=policy,
        source_catalog=catalog,
    )
    assert '"reporting"."calendar"' in query.guarded_sql


def test_internal_ask_qualifies_physical_table_and_preserves_cte_name() -> None:
    guarded = guard_and_rewrite_sql(
        "WITH totals AS (SELECT COUNT(*) AS passenger_count FROM passengers) SELECT * FROM totals",
        dialect="postgres",
        execution_mode="internal",
        source_catalog={
            "passengers": ("titanic", "passengers"),
            "titanic.passengers": ("titanic", "passengers"),
        },
    )
    assert 'FROM "titanic"."passengers"' in guarded.guarded_sql
    assert "FROM totals" in guarded.guarded_sql


def test_self_host_operator_stays_authenticated_server_side(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app.config import get_settings

    monkeypatch.setenv("STUDIO_API_TOKEN", "a" * 40)
    monkeypatch.setenv("ENVIRONMENT", "production")
    monkeypatch.setenv(
        "DATABASE_URL", "postgresql+asyncpg://onto:testing@localhost/semantic_ontology"
    )
    monkeypatch.setenv("DSN_ENCRYPTION_KEY", "b" * 44)
    monkeypatch.setenv("B2B2B_JWT_SECRET", "c" * 40)
    get_settings.cache_clear()

    assert client.get("/v1/me").status_code == 401
    assert client.get("/v1/me", headers={"Authorization": "Bearer " + "x" * 40}).status_code == 401
    response = client.get("/v1/me", headers={"Authorization": "Bearer " + "a" * 40})
    assert response.status_code == 200
    assert response.json()["workos_role"] == "owner"


def test_provider_settings_persist_selection_and_support_reset(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app.api import settings_routes
    from app.config import get_settings

    workspace = Workspace(id=DEV_WORKSPACE_ID, llm_config_json={"other_setting": True})

    class FakeSession:
        async def get(self, model: type[object], record_id: UUID) -> Workspace:
            assert model is Workspace and record_id == workspace.id
            return workspace

        async def refresh(self, instance: Workspace, *, with_for_update: bool) -> None:
            assert instance is workspace and with_for_update

        async def commit(self) -> None:
            return None

    def session() -> Iterator[FakeSession]:
        yield FakeSession()

    async def set_scope(db: FakeSession, workspace_id: UUID) -> None:
        assert workspace_id == workspace.id

    monkeypatch.setitem(app.dependency_overrides, get_db, session)
    monkeypatch.setattr(settings_routes, "set_workspace_rls_context", set_scope)
    monkeypatch.setenv("OPENAI_API_KEY", "unit-test-key")
    get_settings.cache_clear()

    endpoint = "/v1/settings/providers"
    initial = client.get(endpoint)
    assert initial.status_code == 200
    assert initial.json()["generation_model"] is None
    assert "unit-test-key" not in initial.text

    missing_key = client.put(endpoint, json={"provider": "anthropic", "model": "a-model"})
    assert missing_key.status_code == 422
    saved = client.put(endpoint, json={"provider": "openai", "model": "a-model"})
    assert saved.status_code == 200
    assert saved.json()["generation_model"] == "openai:a-model"
    assert client.get(endpoint).json()["generation_model"] == "openai:a-model"
    decision_endpoint = endpoint + "/decision"
    missing_key = client.put(decision_endpoint, json={"model": "typesafe/jev-1.14"})
    assert missing_key.status_code == 422
    monkeypatch.setenv("OPENROUTER_API_KEY", "unit-test-openrouter-key")
    get_settings.cache_clear()
    assert client.get(endpoint).json()["openrouter_configured"] is True
    assert client.put(decision_endpoint, json={"model": "ordinary-chat-model"}).status_code == 422
    saved_decision = client.put(decision_endpoint, json={"model": "typesafe/jev-1.14"})
    assert saved_decision.status_code == 200
    assert saved_decision.json()["decision_model"] == "typesafe/jev-1.14"
    assert saved_decision.json()["generation_model"] == "openai:a-model"
    assert "unit-test-openrouter-key" not in saved_decision.text
    reset_generation = client.put(endpoint, json={})
    assert reset_generation.json()["generation_model"] is None
    assert reset_generation.json()["decision_model"] == "typesafe/jev-1.14"
    saved_decision = client.put(decision_endpoint, json={"model": "perplexity/decider-v1.2"})
    assert saved_decision.json()["decision_model"] == "perplexity/decider-v1.2"
    reranker_endpoint = endpoint + "/reranker"
    saved_reranker = client.put(reranker_endpoint, json={"model": "cohere/rerank-v3.5"})
    assert saved_reranker.status_code == 200
    assert saved_reranker.json()["rerank_model"] == "cohere/rerank-v3.5"
    assert client.put(decision_endpoint, json={"model": None}).json()["decision_model"] is None
    assert client.get(endpoint).json()["rerank_model"] == "cohere/rerank-v3.5"
    assert client.put(reranker_endpoint, json={"model": None}).json()["rerank_model"] is None
    assert workspace.llm_config_json == {"other_setting": True}


async def test_openrouter_catalog_requests_use_the_matching_api(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app.config import get_settings

    endpoint = "/v1/settings/providers/openrouter/models"
    assert client.get(endpoint).status_code == 422
    monkeypatch.setenv("OPENROUTER_API_KEY", "catalog-test-key")
    get_settings.cache_clear()

    def catalog_request(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/api/v1/models"
        assert request.headers["Authorization"] == "Bearer catalog-test-key"
        assert request.url.params["input_modalities"] == "text"
        match request.url.params["output_modalities"]:
            case "text":
                assert request.url.params["endpoints"] == "/api/v1/chat/completions"
                assert request.url.params["supported_parameters"] == "tools"
                return httpx.Response(
                    200,
                    json={
                        "data": [
                            {
                                "id": "google/chat",
                                "name": "Chat",
                                "supported_parameters": ["tools"],
                            },
                            {
                                "id": "other/chat",
                                "name": "Chat without tools",
                                "supported_parameters": [],
                            },
                        ]
                    },
                )
            case "decisions":
                assert request.url.params["endpoints"] == "/api/alpha/decisions"
                return httpx.Response(
                    200,
                    json={
                        "data": [
                            {"id": "perplexity/decider-v1.2", "name": "Decider V1.2"},
                        ]
                    },
                )
            case "rerank":
                assert request.url.params["endpoints"] == "/api/v1/rerank"
                return httpx.Response(
                    200,
                    json={
                        "data": [
                            {"id": "cohere/rerank-v3.5", "name": "Rerank v3.5"},
                        ]
                    },
                )
        raise AssertionError("Unexpected catalog type.")

    async with httpx.AsyncClient(transport=httpx.MockTransport(catalog_request)) as mock_client:
        monkeypatch.setattr(openrouter_catalog, "get_shared_http_client", lambda: mock_client)
        for kind, expected in [
            ("generation", "google/chat"),
            ("decision", "perplexity/decider-v1.2"),
            ("reranker", "cohere/rerank-v3.5"),
        ]:
            response = client.get(endpoint, params={"kind": kind})
            assert response.status_code == 200
            assert [item["id"] for item in response.json()] == [expected]
            assert "catalog-test-key" not in response.text


async def test_drafting_explains_a_regional_restriction_without_exposing_provider_body(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from pydantic_ai.exceptions import ModelAuthenticationError, ModelHTTPError

    from app.connectors.base import SchemaProfileResult
    from app.exceptions import ExternalServiceError
    from app.llm.providers import LlmClient
    from app.ontology.auto_drafter import draft_ontology_from_profile

    model = LlmClient(
        "draft_ontology",
        override_slug="openrouter:stealth/tinsel-alpha",
        api_key_override="test-key",
    )

    async def reject(**kwargs: object) -> BaseModel:
        raise ModelHTTPError.for_category(
            ModelAuthenticationError,
            status_code=403,
            model_name="stealth/tinsel-alpha",
            body={
                "metadata": {
                    "raw": "This model is not available in your region. Private diagnostic."
                }
            },
        )

    monkeypatch.setattr(model, "generate_structured", reject)
    profile = SchemaProfileResult(dialect="postgres")
    with pytest.raises(
        ExternalServiceError, match=r"OpenRouter restricted stealth/tinsel-alpha in your region"
    ) as error:
        await draft_ontology_from_profile(profile, llm_client=model)
    assert "Private diagnostic." not in str(error.value)
    draft = await draft_ontology_from_profile(profile, llm_client=model, force_heuristic=True)
    assert draft.draft_mode == "heuristic_fallback"


def test_auto_draft_timeout_cancels_the_request_and_returns_a_clear_error(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    import asyncio
    from types import SimpleNamespace

    from app.api import sources_routes

    source_id = uuid4()
    source = DataSource(id=source_id, workspace_id=DEV_WORKSPACE_ID)
    cancelled = False

    class FakeSession:
        async def get(self, model: type[object], record_id: UUID) -> DataSource | None:
            return source if model is DataSource and record_id == source_id else None

    def session() -> Iterator[FakeSession]:
        yield FakeSession()

    async def set_scope(db: FakeSession, workspace_id: UUID) -> None:
        assert workspace_id == DEV_WORKSPACE_ID

    async def slow_draft(*args: object, **kwargs: object) -> None:
        nonlocal cancelled
        try:
            await asyncio.Future[None]()
        except asyncio.CancelledError:
            cancelled = True
            raise

    monkeypatch.setitem(app.dependency_overrides, get_db, session)
    monkeypatch.setattr(sources_routes, "set_workspace_rls_context", set_scope)
    monkeypatch.setattr(sources_routes, "run_auto_draft_pipeline", slow_draft)
    monkeypatch.setattr(
        sources_routes, "get_settings", lambda: SimpleNamespace(auto_draft_timeout_seconds=0.01)
    )

    response = client.post(f"/v1/sources/{source_id}/auto-draft", json={})
    assert response.status_code == 504
    assert "Draft generation timed out." in response.json()["detail"]
    assert cancelled
