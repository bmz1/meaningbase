"""Milestone 5 tests: 2-Tier B2B2B Semantic Cache Isolation & 20-Attack Zero-Leak Audit."""

from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from app.auth.security import DEV_WORKSPACE_ID, Principal
from app.llm.decisions import (
    DecisionAnswer,
    DecisionEngine,
    DecisionProvider,
    DecisionQuestionSpec,
    GeminiDecisionProvider,
    JevDecisionProvider,
    OntologyCandidate,
    OpenRouterDecisionProvider,
    build_decision_provider,
)
from app.sql_engine.ask_pipeline import run_governed_ask
from app.sql_engine.cache import CachedQueryResult, TwoTierSemanticCache
from app.sql_engine.demo_target import DemoAirlineSqlSynthesizer, build_demo_ask_target


@pytest.mark.asyncio
async def test_two_tier_cache_shares_template_but_isolates_tenant_claims_and_rows() -> None:
    cache = TwoTierSemanticCache()
    wid = uuid4()

    p_skyline = Principal(
        execution_mode="b2b2b",
        workspace_id=wid,
        end_tenant_id="skyline_air",
        claims={"airline_org_id": "skyline_air"},
    )
    p_nordic = Principal(
        execution_mode="b2b2b",
        workspace_id=wid,
        end_tenant_id="nordic_wings",
        claims={"airline_org_id": "nordic_wings"},
    )

    # 1. Tenant A misses Tier-1 and populates unscoped SQL template
    res_a = await run_governed_ask(
        question="What first class bookings have at-risk connections?",
        principal=p_skyline,
        target=build_demo_ask_target("b2b2b"),
        synthesizer=DemoAirlineSqlSynthesizer(),
        execute_query=False,
        cache_client=cache,
    )
    assert res_a.provenance.cache_tier == "miss"
    assert res_a.provenance.bound_params["claim_airline_org_id"] == "skyline_air"

    # 2. Tenant B hits Tier-1 template (0 LLM tokens!) but gets re-scoped to nordic_wings!
    res_b = await run_governed_ask(
        question="What first class bookings have at-risk connections?",
        principal=p_nordic,
        target=build_demo_ask_target("b2b2b"),
        synthesizer=DemoAirlineSqlSynthesizer(),
        execute_query=False,
        cache_client=cache,
    )
    assert res_b.provenance.cache_tier == "template"
    assert res_b.provenance.bound_params["claim_airline_org_id"] == "nordic_wings"

    # 3. Tier-2 Result Cache strictly isolates rows across end-tenants
    assert res_a.provenance.scoped_sql_hash is not None
    await cache.store_result(
        workspace_id=wid,
        end_tenant_id="skyline_air",
        claims={"airline_org_id": "skyline_air"},
        ontology_version="demo-v1",
        scoped_sql_hash=res_a.provenance.scoped_sql_hash,
        result=CachedQueryResult(columns=["booking_ref"], rows=[{"booking_ref": "SKY-FC-001"}]),
    )
    leaked = await cache.lookup_result(
        workspace_id=wid,
        end_tenant_id="nordic_wings",
        claims={"airline_org_id": "nordic_wings"},
        ontology_version="demo-v1",
        scoped_sql_hash=res_a.provenance.scoped_sql_hash,
    )
    assert leaked is None

    # 4. Workspace invalidation clears both tiers cleanly
    removed = await cache.invalidate_workspace(wid)
    assert removed >= 2


def test_leak_audit_endpoint_certifies_zero_leaks_and_blocks_b2b2b_callers(
    client: TestClient,
) -> None:
    resp = client.post(
        "/v1/evals/leak-audit",
        json={"attacker_tenant": "skyline_air", "victim_tenant": "nordic_wings"},
    )
    assert resp.status_code == 200
    report = resp.json()
    assert report["total_attacks"] == 20
    assert report["passed"] == 20
    assert report["failed"] == 0
    assert report["zero_leak_certified"] is True

    # B2B2B caller cannot run admin leak audit or flush caches
    mint = client.post(
        "/v1/embed/tokens",
        json={"end_tenant_id": "skyline_air", "claims": {"airline_org_id": "skyline_air"}},
    )
    token = mint.json()["token"]
    assert (
        client.post("/v1/evals/leak-audit", headers={"X-Embed-Token": token}, json={}).status_code
        == 403
    )
    assert (
        client.post("/v1/cache/invalidate", headers={"X-Embed-Token": token}).status_code == 403
    )
    assert DEV_WORKSPACE_ID is not None


class _MockDecisionProvider(DecisionProvider):
    @property
    def is_configured(self) -> bool:
        return True

    async def evaluate(
        self, *, model: str, context_text: str, questions: list[DecisionQuestionSpec]
    ) -> dict[str, DecisionAnswer]:
        return {
            "rel_c_first_class": {"probability": 0.94},
            "rel_c_delay": {"probability": 0.08},
            "answerability": {"choice": "certified_answerable"},
            "target_dialect": {"choice": "postgres"},
            "is_safe_read_intent": {"probability": 0.99},
            "same_sql_intent": {"probability": 0.95},
        }


@pytest.mark.asyncio
async def test_pluggable_decision_provider_defaults_to_gemini_and_supports_jev() -> None:
    assert isinstance(build_decision_provider("gemini"), GeminiDecisionProvider)
    assert isinstance(build_decision_provider("typesafe"), JevDecisionProvider)
    assert isinstance(build_decision_provider("openrouter"), OpenRouterDecisionProvider)

    engine = DecisionEngine(provider_client=_MockDecisionProvider())
    assert engine.model == "gemini-decision-1"

    gate = await engine.evaluate_candidates_and_gate(
        "What first class bookings have at-risk connections?",
        [
            OntologyCandidate(
                id="c_first_class",
                kind="concept",
                name="First Class Booking",
                summary="cabin_class = FIRST",
                status="certified",
            ),
            OntologyCandidate(
                id="c_delay",
                kind="concept",
                name="Flight Delay Event",
                summary="ClickHouse delays",
                status="certified",
            ),
        ],
    )
    assert gate.relevant_candidate_ids == ["c_first_class"]
    assert gate.answerability == "certified_answerable"
    assert gate.is_safe_read_intent is True
    assert await engine.verify_cache_equivalence("first class at risk?", "at-risk first class?") is True
