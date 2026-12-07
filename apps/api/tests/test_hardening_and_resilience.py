"""Comprehensive tests for security hardening, config fail-fast, resilience, streaming, and edge cases."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import uuid4

import httpx
import jwt
import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient
from pydantic import ValidationError

from app.auth.security import (
    EmbedTokenRequest,
    Principal,
    mint_embed_token,
    verify_embed_token,
)
from app.config import Settings, get_settings
from app.connectors.base import DatabaseConnector, SchemaProfileResult
from app.connectors.clickhouse import rewrite_clickhouse_params
from app.connectors.postgres import rewrite_postgres_params
from app.exceptions import ValidationDomainError
from app.llm.decisions import (
    DecisionAnswer,
    DecisionEngine,
    DecisionProvider,
    DecisionQuestionSpec,
    GeminiDecisionProvider,
    OntologyCandidate,
)
from app.llm.providers import parse_model_slug
from app.ontology.auto_drafter import DraftedConcept
from app.ontology.demo_airline import get_demo_airline_policy
from app.ontology.ossie_yaml import parse_ossie_yaml
from app.ontology.service import resolve_concept_hierarchy_ids
from app.resilience import is_transient_llm_error, post_json_with_retry, run_with_transient_retry
from app.sql_engine.ask_pipeline import run_governed_ask
from app.sql_engine.cache import CachedQueryResult, CachedSqlTemplate, TwoTierSemanticCache
from app.sql_engine.demo_target import DemoAirlineSqlSynthesizer, build_demo_ask_target
from app.sql_engine.guard import (
    SqlGuardError,
    TableIsolationRule,
    TenantPolicySpec,
    guard_and_rewrite_sql,
)

# ---------------------------------------------------------------------------
# 1. Configuration Fail-Fast Validation
# ---------------------------------------------------------------------------


def test_settings_rejects_default_secrets_in_production() -> None:
    with pytest.raises(ValidationError, match="B2B2B_JWT_SECRET"):
        Settings(environment="production")

    with pytest.raises(ValidationError, match="DSN_ENCRYPTION_KEY"):
        Settings(
            environment="production",
            b2b2b_jwt_secret="super_strong_production_secret_key_that_is_over_32_chars!",
        )

    with pytest.raises(ValidationError, match="DATABASE_URL"):
        Settings(
            environment="staging",
            b2b2b_jwt_secret="super_strong_staging_secret_key_that_is_over_32_chars!",
            dsn_encryption_key="a-real-prod-fernet-seed-key",
        )


def test_settings_accepts_hardened_production_config_and_hides_secrets() -> None:
    prod = Settings(
        environment="production",
        b2b2b_jwt_secret="prod_jwt_secret_value_with_plenty_of_entropy_123456",
        dsn_encryption_key="prod_dsn_encryption_key_seed",
        database_url="postgresql+asyncpg://onto:real_vault_pass@db.prod:5432/onto",
    )
    assert prod.environment == "production"
    assert "prod_jwt_secret_value" not in repr(prod)
    assert "prod_dsn_encryption_key_seed" not in repr(prod)


def test_settings_rejects_default_limit_exceeding_max_limit() -> None:
    with pytest.raises(ValidationError, match="default_query_row_limit"):
        Settings(default_query_row_limit=1000, max_query_row_limit=500)


# ---------------------------------------------------------------------------
# 2. Auth Error Paths (Expiry, Signature Tampering, Issuer, Prod Bypass Block)
# ---------------------------------------------------------------------------


def test_verify_embed_token_rejects_expired_tampered_and_wrong_issuer_tokens() -> None:
    settings = get_settings()
    secret = settings.b2b2b_jwt_secret.get_secret_value()
    wid = uuid4()

    # Expired token
    expired_payload = {
        "iss": settings.b2b2b_jwt_issuer,
        "sub": "skyline_air",
        "iat": int((datetime.now(UTC) - timedelta(hours=2)).timestamp()),
        "exp": int((datetime.now(UTC) - timedelta(hours=1)).timestamp()),
        "mode": "b2b2b",
        "workspace_id": str(wid),
        "end_tenant_id": "skyline_air",
        "claims": {"airline_org_id": "skyline_air"},
    }
    expired_token = jwt.encode(expired_payload, secret, algorithm="HS256")
    with pytest.raises(HTTPException) as exc_expired:
        verify_embed_token(expired_token)
    assert exc_expired.value.status_code == 401

    # Tampered signature
    minted = mint_embed_token(wid, EmbedTokenRequest(end_tenant_id="skyline_air"))
    tampered = minted.token[:-4] + "AAAA"
    with pytest.raises(HTTPException) as exc_tampered:
        verify_embed_token(tampered)
    assert exc_tampered.value.status_code == 401

    # Wrong issuer
    wrong_iss_payload = {
        **expired_payload,
        "iss": "evil-issuer",
        "exp": int((datetime.now(UTC) + timedelta(hours=1)).timestamp()),
    }
    wrong_iss_token = jwt.encode(wrong_iss_payload, secret, algorithm="HS256")
    with pytest.raises(HTTPException) as exc_iss:
        verify_embed_token(wrong_iss_token)
    assert exc_iss.value.status_code == 401


def test_production_mode_rejects_unauthenticated_dev_bypass(
    monkeypatch: pytest.MonkeyPatch,
    client: TestClient,
) -> None:
    monkeypatch.setenv("ENVIRONMENT", "production")
    monkeypatch.setenv(
        "B2B2B_JWT_SECRET", "prod_jwt_secret_value_with_plenty_of_entropy_123456"
    )
    monkeypatch.setenv("DSN_ENCRYPTION_KEY", "prod_dsn_encryption_key_seed")
    monkeypatch.setenv(
        "DATABASE_URL", "postgresql+asyncpg://onto:real_vault_pass@db.prod:5432/onto"
    )
    get_settings.cache_clear()

    resp = client.get("/v1/me")
    assert resp.status_code == 401


# ---------------------------------------------------------------------------
# 3. SQL Guard Edge Cases
# ---------------------------------------------------------------------------


def test_sql_guard_enforces_row_limit_on_union_and_non_literal_limits() -> None:
    union_sql = (
        "SELECT booking_ref FROM tbl_booking "
        "UNION ALL "
        "SELECT booking_ref FROM tbl_booking"
    )
    res_union = guard_and_rewrite_sql(
        union_sql,
        dialect="postgres",
        execution_mode="b2b2b",
        policy=get_demo_airline_policy("postgres"),
        claims={"airline_org_id": "skyline_air"},
    )
    assert "LIMIT 500" in res_union.guarded_sql

    # Non-integer expression in LIMIT must be fail-closed capped to max_limit
    res_expr = guard_and_rewrite_sql(
        "SELECT booking_ref FROM tbl_booking LIMIT 100000 + 1",
        dialect="postgres",
        execution_mode="b2b2b",
        policy=get_demo_airline_policy("postgres"),
        claims={"airline_org_id": "skyline_air"},
        max_limit=250,
    )
    assert "LIMIT 250" in res_expr.guarded_sql


def test_sql_guard_blocks_reserved_scoped_cte_collision_and_bad_join_on() -> None:
    with pytest.raises(SqlGuardError, match="reserved prefix"):
        guard_and_rewrite_sql(
            "WITH __scoped_tbl_booking AS (SELECT * FROM tbl_booking) SELECT * FROM __scoped_tbl_booking",
            dialect="postgres",
            execution_mode="b2b2b",
            policy=get_demo_airline_policy("postgres"),
            claims={"airline_org_id": "skyline_air"},
        )

    bad_policy = TenantPolicySpec(
        required_claims=["airline_org_id"],
        tables={
            "tbl_booking": get_demo_airline_policy("postgres").tables["tbl_booking"],
            "tbl_booking_segments": TableIsolationRule(
                mode="inherited",
                parent_table="tbl_booking",
                join_on="NOT VALID ((( SQL",
            ),
        },
    )
    with pytest.raises(SqlGuardError, match="Invalid join_on expression"):
        guard_and_rewrite_sql(
            "SELECT * FROM tbl_booking_segments",
            dialect="postgres",
            execution_mode="b2b2b",
            policy=bad_policy,
            claims={"airline_org_id": "skyline_air"},
        )


def test_sql_guard_optional_in_claim_and_empty_in_claim_rejection() -> None:
    policy = get_demo_airline_policy("postgres")

    res = guard_and_rewrite_sql(
        "SELECT full_name FROM tbl_passenger",
        dialect="postgres",
        execution_mode="b2b2b",
        policy=policy,
        claims={"airline_org_id": "skyline_air", "allowed_regions": ["US", "EU"]},
    )
    assert res.bound_params == {
        "claim_airline_org_id": "skyline_air",
        "claim_allowed_regions_0": "US",
        "claim_allowed_regions_1": "EU",
    }

    with pytest.raises(SqlGuardError, match="cannot be empty"):
        guard_and_rewrite_sql(
            "SELECT full_name FROM tbl_passenger",
            dialect="postgres",
            execution_mode="b2b2b",
            policy=policy,
            claims={"airline_org_id": "skyline_air", "allowed_regions": []},
        )


# ---------------------------------------------------------------------------
# 4. Connector Parameter Rewriting (No Prefix Collisions / Preserves `::type`)
# ---------------------------------------------------------------------------


def test_connector_param_rewriting_handles_overlapping_names_and_pg_casts() -> None:
    params = {
        "claim_allowed_regions_1": "EU",
        "claim_allowed_regions_10": "APAC",
    }
    pg_sql = (
        "SELECT id::text FROM tbl_passenger "
        "WHERE region IN (:claim_allowed_regions_1, :claim_allowed_regions_10)"
    )
    rewritten_pg = rewrite_postgres_params(pg_sql, params)
    assert "id::text" in rewritten_pg
    assert "%(claim_allowed_regions_1)s" in rewritten_pg
    assert "%(claim_allowed_regions_10)s" in rewritten_pg
    assert "%(claim_allowed_regions_1)s0" not in rewritten_pg

    ch_sql = (
        "SELECT * FROM flight_delay_events "
        "WHERE region IN ({claim_allowed_regions_1: }, {claim_allowed_regions_10:String})"
    )
    rewritten_ch = rewrite_clickhouse_params(ch_sql, params)
    assert "%(claim_allowed_regions_1)s" in rewritten_ch
    assert "%(claim_allowed_regions_10)s" in rewritten_ch


# ---------------------------------------------------------------------------
# 5. Decision Safety Gate Fail-Closed & Retry Resilience
# ---------------------------------------------------------------------------


class _OmittedSafetyDecisionProvider(DecisionProvider):
    @property
    def is_configured(self) -> bool:
        return True

    async def evaluate(
        self,
        *,
        model: str,
        context_text: str,
        questions: list[DecisionQuestionSpec],
    ) -> dict[str, DecisionAnswer]:
        return {
            "rel_c_booking": {"probability": 0.9},
            "answerability": {"choice": "certified_answerable"},
            "target_dialect": {"choice": "postgres"},
            # Intentionally omit `is_safe_read_intent`
        }


@pytest.mark.asyncio
async def test_decision_gate_fails_closed_when_safety_field_omitted() -> None:
    engine = DecisionEngine(provider_client=_OmittedSafetyDecisionProvider())
    gate = await engine.evaluate_candidates_and_gate(
        "Show bookings",
        [
            OntologyCandidate(
                id="c_booking",
                kind="concept",
                name="Booking",
                summary="tbl_booking",
                status="certified",
            )
        ],
    )
    assert gate.is_safe_read_intent is False


@pytest.mark.asyncio
async def test_transient_retry_retries_503_and_does_not_retry_value_error() -> None:
    attempts = 0

    async def flaky_op() -> str:
        nonlocal attempts
        attempts += 1
        if attempts < 3:
            raise RuntimeError("503 UNAVAILABLE: backend overloaded")
        return "ok"

    assert (
        await run_with_transient_retry(
            flaky_op,
            predicate=is_transient_llm_error,
            max_attempts=3,
            initial_wait_seconds=0.001,
            max_wait_seconds=0.005,
        )
        == "ok"
    )
    assert attempts == 3

    perm_attempts = 0

    async def permanent_bug() -> str:
        nonlocal perm_attempts
        perm_attempts += 1
        raise ValueError("Invalid request schema")

    with pytest.raises(ValueError, match="Invalid request schema"):
        await run_with_transient_retry(
            permanent_bug,
            predicate=is_transient_llm_error,
            max_attempts=3,
            initial_wait_seconds=0.001,
        )
    assert perm_attempts == 1


@pytest.mark.asyncio
async def test_post_json_with_retry_retries_503_via_mock_transport() -> None:
    calls = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        if calls == 1:
            return httpx.Response(503, json={"error": "overloaded"}, request=request)
        return httpx.Response(
            200,
            json={"answers": {"is_safe_read_intent": {"probability": 0.99}}},
            request=request,
        )

    transport = httpx.MockTransport(handler)
    async with httpx.AsyncClient(transport=transport) as mock_client:
        provider = GeminiDecisionProvider(api_key="test-key", http_client=mock_client)
        answers = await provider.evaluate(
            model="gemini-decision-1",
            context_text="USER QUESTION: test",
            questions=[
                DecisionQuestionSpec(
                    name="is_safe_read_intent",
                    type="noul",
                    instructions="Safe?",
                )
            ],
        )
        assert answers["is_safe_read_intent"]["probability"] == 0.99
        assert calls == 2

    # Permanent 400 is never retried
    bad_calls = 0

    def bad_handler(request: httpx.Request) -> httpx.Response:
        nonlocal bad_calls
        bad_calls += 1
        return httpx.Response(400, json={"error": "bad request"}, request=request)

    async with httpx.AsyncClient(transport=httpx.MockTransport(bad_handler)) as bad_client:
        with pytest.raises(httpx.HTTPStatusError):
            await post_json_with_retry(
                "https://example.test/api",
                json_body={},
                headers={},
                http_client=bad_client,
                max_attempts=3,
            )
        assert bad_calls == 1


# ---------------------------------------------------------------------------
# 6. Cache TTL Expiry, Bounded Memory, and Semantic Equivalence Rejection
# ---------------------------------------------------------------------------


class _RejectEquivalenceProvider(DecisionProvider):
    @property
    def is_configured(self) -> bool:
        return True

    async def evaluate(
        self,
        *,
        model: str,
        context_text: str,
        questions: list[DecisionQuestionSpec],
    ) -> dict[str, DecisionAnswer]:
        return {"same_sql_intent": {"probability": 0.12}}


@pytest.mark.asyncio
async def test_cache_ttl_expiry_bounded_eviction_and_false_hit_rejection() -> None:
    now = 1000.0
    cache = TwoTierSemanticCache(
        result_ttl_seconds=60,
        max_mem_results=2,
        clock=lambda: now,
        enable_redis=False,
    )
    wid = uuid4()

    await cache.store_result(
        workspace_id=wid,
        end_tenant_id="skyline_air",
        claims={"airline_org_id": "skyline_air"},
        ontology_version="v1",
        scoped_sql_hash="hash_1",
        result=CachedQueryResult(columns=["id"], rows=[{"id": 1}]),
    )
    assert (
        await cache.lookup_result(
            workspace_id=wid,
            end_tenant_id="skyline_air",
            claims={"airline_org_id": "skyline_air"},
            ontology_version="v1",
            scoped_sql_hash="hash_1",
        )
        is not None
    )

    # Advance virtual clock past TTL -> expires deterministically
    now += 61.0
    assert (
        await cache.lookup_result(
            workspace_id=wid,
            end_tenant_id="skyline_air",
            claims={"airline_org_id": "skyline_air"},
            ontology_version="v1",
            scoped_sql_hash="hash_1",
        )
        is None
    )

    # Bounded LRU eviction respects max_mem_results=2
    for idx in range(3):
        await cache.store_result(
            workspace_id=wid,
            end_tenant_id="skyline_air",
            claims={"airline_org_id": "skyline_air"},
            ontology_version="v1",
            scoped_sql_hash=f"h_{idx}",
            result=CachedQueryResult(columns=["id"], rows=[{"id": idx}]),
        )
    assert len(cache._mem_results) == 2

    # High cosine similarity (>0.92) still rejected when DecisionEngine says intent differs
    await cache.store_template(
        workspace_id=wid,
        ontology_version="v1",
        execution_mode="b2b2b",
        template=CachedSqlTemplate(
            question="bookings in the last 7 days",
            sql="SELECT * FROM tbl_booking",
            explanation="7d bookings",
            dialect="postgres",
            embedding=[1.0, 0.0, 0.0],
        ),
    )
    rejected = await cache.lookup_template(
        workspace_id=wid,
        ontology_version="v1",
        execution_mode="b2b2b",
        dialect="postgres",
        question="bookings in the last 30 days",
        question_embedding=[0.99, 0.01, 0.0],
        decision_engine=DecisionEngine(provider_client=_RejectEquivalenceProvider()),
    )
    assert rejected is None


# ---------------------------------------------------------------------------
# 7. Unified Ask Pipeline (Connector Injection + SSE Stream + Hierarchy + Ossie Errors)
# ---------------------------------------------------------------------------


class _FakeConnector(DatabaseConnector):
    async def profile_schema(self) -> SchemaProfileResult:
        raise NotImplementedError

    async def execute_readonly(
        self, sql: str, params: dict[str, Any], *, timeout_seconds: int = 15
    ) -> tuple[list[str], list[dict[str, Any]]]:
        return ["booking_ref"], [{"booking_ref": f"BOOK-{params.get('claim_airline_org_id')}"}]


@pytest.mark.asyncio
async def test_ask_pipeline_executes_against_injected_connector() -> None:
    principal = Principal(
        execution_mode="b2b2b",
        workspace_id=uuid4(),
        end_tenant_id="skyline_air",
        claims={"airline_org_id": "skyline_air"},
    )
    res = await run_governed_ask(
        question="What first class bookings have at-risk connections?",
        principal=principal,
        target=build_demo_ask_target("b2b2b", connector=_FakeConnector()),
        synthesizer=DemoAirlineSqlSynthesizer(),
        execute_query=True,
        cache_client=TwoTierSemanticCache(enable_redis=False),
    )
    assert res.status == "answered"
    assert res.rows == [{"booking_ref": "BOOK-skyline_air"}]


def test_ask_stream_endpoint_emits_tool_parts_deltas_and_complete(client: TestClient) -> None:
    mint = client.post(
        "/v1/embed/tokens",
        json={"end_tenant_id": "skyline_air", "claims": {"airline_org_id": "skyline_air"}},
    )
    token = mint.json()["token"]
    resp = client.post(
        "/v1/ask/stream",
        headers={"X-Embed-Token": token},
        json={
            "question": "What first class bookings have at-risk connections?",
            "execute_query": False,
        },
    )
    assert resp.status_code == 200
    assert "event: part" in resp.text
    assert "event: text_delta" in resp.text
    assert "event: complete" in resp.text
    assert "__scoped_tbl_booking" in resp.text


def test_resolve_concept_hierarchy_handles_multi_level_out_of_order_subtypes() -> None:
    concepts = [
        DraftedConcept(
            name="VIP First Class Booking",
            description="Grandchild",
            primary_table="tbl_booking",
            parent_concept_name="First Class Booking",
        ),
        DraftedConcept(
            name="First Class Booking",
            description="Child",
            primary_table="tbl_booking",
            parent_concept_name="Booking",
        ),
        DraftedConcept(
            name="Booking",
            description="Root",
            primary_table="tbl_booking",
        ),
    ]
    id_by_name, resolved = resolve_concept_hierarchy_ids(concepts)
    parent_map = {c.name: parent_id for c, _, parent_id in resolved}
    assert parent_map["Booking"] is None
    assert parent_map["First Class Booking"] == id_by_name["Booking"]
    assert parent_map["VIP First Class Booking"] == id_by_name["First Class Booking"]


def test_parse_ossie_yaml_and_model_slug_validation_errors() -> None:
    with pytest.raises(ValidationDomainError, match="mapping"):
        parse_ossie_yaml("- just\n- a\n- list")

    with pytest.raises(ValidationDomainError, match="syntax"):
        parse_ossie_yaml("name: [unclosed")

    with pytest.raises(ValueError, match="Unsupported LLM provider prefix"):
        parse_model_slug("unknown_vendor:model-x")
