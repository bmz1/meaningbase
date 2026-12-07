"""Hybrid retrieval, subgraph expansion, golden few-shot, and their audience boundaries."""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any
from uuid import UUID, uuid4

import httpx
import pytest
from pydantic import BaseModel
from sqlalchemy.exc import OperationalError

from app.auth.security import Principal
from app.connectors.base import DatabaseConnector, SchemaProfileResult
from app.db.models import (
    BusinessRule,
    Concept,
    GoldenQuery,
    OntologyVersion,
    PhysicalColumn,
    PhysicalTable,
    Relationship,
    SqlAttribute,
    Term,
)
from app.llm.decisions import DecisionEngine, GeminiDecisionProvider, OntologyCandidate
from app.llm.embeddings import EmbeddingClient, EmbeddingProvider
from app.sql_engine import ontology_search, retriever
from app.sql_engine.ask_pipeline import run_governed_ask
from app.sql_engine.ask_target import AskTarget, fixed_ask_target
from app.sql_engine.cache import TwoTierSemanticCache
from app.sql_engine.guard import ColumnFilterRule, TableIsolationRule, TenantPolicySpec
from app.sql_engine.hybrid_search import build_or_tsquery, reciprocal_rank_fusion
from app.sql_engine.ontology_search import VersionOntologySearch, lexical_rank
from app.sql_engine.retriever import (
    GoldenExample,
    RetrievedOntologyContext,
    embed_question,
    golden_examples_for_audience,
    retrieve_ontology_context_from_db,
)
from app.sql_engine.subgraph import select_subgraph_ids, shortest_path
from app.sql_engine.synthesis import (
    LlmSqlSynthesizer,
    SynthesizedSql,
    build_synthesis_prompt,
    find_exact_golden_example,
)

VERSION_ID = uuid4()
WORKSPACE_ID = uuid4()


# ---------------------------------------------------------------------------
# Fixtures: a small commerce ontology with a bridge table and an internal-only concept
# ---------------------------------------------------------------------------


def _concept(name: str, *, audience: str = "b2b2b_exposed", parent: UUID | None = None) -> Concept:
    return Concept(
        id=uuid4(),
        workspace_id=WORKSPACE_ID,
        version_id=VERSION_ID,
        name=name,
        description=f"{name} records",
        parent_concept_id=parent,
        audience=audience,
        status="certified",
    )


def _rel(left: Concept, right: Concept, *, audience: str = "b2b2b_exposed") -> Relationship:
    return Relationship(
        id=uuid4(),
        workspace_id=WORKSPACE_ID,
        version_id=VERSION_ID,
        from_concept_id=left.id,
        to_concept_id=right.id,
        relation_name=f"{left.name}_{right.name}",
        join_sql=f"{left.name.lower()}.id = {right.name.lower()}.ref",
        audience=audience,
        status="certified",
    )


class _Model:
    def __init__(self) -> None:
        self.customer = _concept("Customer")
        self.vip = _concept("VIP Customer", parent=self.customer.id)
        self.order = _concept("Order")
        self.order_item = _concept("Order Item")
        self.product = _concept("Product")
        self.billing = _concept("Platform Billing", audience="internal_only")
        self.concepts = [
            self.customer,
            self.vip,
            self.order,
            self.order_item,
            self.product,
            self.billing,
        ]
        self.relationships = [
            _rel(self.customer, self.order),
            _rel(self.order, self.order_item),
            _rel(self.order_item, self.product),
            _rel(self.customer, self.billing, audience="internal_only"),
        ]
        self.revenue = SqlAttribute(
            id=uuid4(),
            workspace_id=WORKSPACE_ID,
            version_id=VERSION_ID,
            concept_id=self.order.id,
            name="Revenue",
            description="Sum of order totals",
            sql_expression="SUM(orders.total)",
            dialect="postgres",
            audience="b2b2b_exposed",
            status="certified",
        )
        self.mrr = SqlAttribute(
            id=uuid4(),
            workspace_id=WORKSPACE_ID,
            version_id=VERSION_ID,
            concept_id=self.billing.id,
            name="Platform MRR",
            description="Internal recurring revenue",
            sql_expression="SUM(billing.mrr)",
            dialect="postgres",
            audience="internal_only",
            status="certified",
        )
        self.sku_term = Term(
            id=uuid4(),
            workspace_id=WORKSPACE_ID,
            version_id=VERSION_ID,
            term="sku",
            synonyms=["item code"],
            target_type="concept",
            target_id=self.product.id,
            audience="b2b2b_exposed",
            status="certified",
        )
        self.big_order_rule = BusinessRule(
            id=uuid4(),
            workspace_id=WORKSPACE_ID,
            version_id=VERSION_ID,
            name="Large Order",
            description="Orders above 1000",
            sql_predicate="orders.total > 1000",
            applies_to_concept_ids=[self.order.id],
            audience="b2b2b_exposed",
            status="certified",
        )

    def select(self, ranked: list[UUID], *, top_k: int = 10, exposed_only: bool = False) -> set[UUID]:
        def ok(row: Any) -> bool:
            return not exposed_only or row.audience == "b2b2b_exposed"

        return select_subgraph_ids(
            [str(i) for i in ranked],
            concepts=[c for c in self.concepts if ok(c)],
            terms=[t for t in [self.sku_term] if ok(t)],
            attributes=[a for a in [self.revenue, self.mrr] if ok(a)],
            rules=[r for r in [self.big_order_rule] if ok(r)],
            relationships=[r for r in self.relationships if ok(r)],
            top_k=top_k,
        )


# ---------------------------------------------------------------------------
# Pure ranking helpers
# ---------------------------------------------------------------------------


def test_or_tsquery_only_emits_safe_tokens() -> None:
    assert build_or_tsquery("Revenue by customer?! DROP TABLE x; --") == (
        "revenue | by | customer | drop | table | x"
    )
    assert build_or_tsquery("'); <>&|!") is None
    assert build_or_tsquery("a a a") == "a"


def test_reciprocal_rank_fusion_rewards_agreement_and_is_deterministic() -> None:
    fused = reciprocal_rank_fusion([["a", "b", "c"], ["b", "c"], ["c"]])
    assert fused[0] == "c"
    assert fused == reciprocal_rank_fusion([["a", "b", "c"], ["b", "c"], ["c"]])
    assert reciprocal_rank_fusion([]) == []
    assert reciprocal_rank_fusion([["x"], ["y"]]) == ["x", "y"]


def test_shortest_path_respects_hop_limit() -> None:
    adjacency = {"a": {"b"}, "b": {"a", "c"}, "c": {"b", "d"}, "d": {"c"}}
    assert shortest_path(adjacency, "a", {"d"}, max_hops=3) == ["a", "b", "c", "d"]
    assert shortest_path(adjacency, "a", {"d"}, max_hops=2) is None
    assert shortest_path(adjacency, "a", {"a"}, max_hops=0) == ["a"]


# ---------------------------------------------------------------------------
# Subgraph expansion
# ---------------------------------------------------------------------------


def test_subgraph_adds_bridge_concepts_on_join_path() -> None:
    m = _Model()
    keep = m.select([m.customer.id, m.product.id])
    # Customer -> Order -> Order Item -> Product: both intermediates are required to join.
    assert {m.customer.id, m.order.id, m.order_item.id, m.product.id} <= keep
    assert {r.id for r in m.relationships[:3]} <= keep
    assert m.vip.id not in keep


def test_subgraph_follows_terms_metrics_rules_and_parents() -> None:
    m = _Model()
    assert {m.sku_term.id, m.product.id} <= m.select([m.sku_term.id])
    assert {m.revenue.id, m.order.id, m.big_order_rule.id} <= m.select([m.revenue.id])
    assert {m.vip.id, m.customer.id} <= m.select([m.vip.id])


def test_subgraph_never_reintroduces_filtered_audience_rows() -> None:
    m = _Model()
    # Search ranked internal items first; for a customer caller they were filtered out before.
    keep = m.select([m.mrr.id, m.billing.id, m.customer.id], exposed_only=True)
    assert m.customer.id in keep
    assert not keep & {m.mrr.id, m.billing.id, m.relationships[3].id}


def test_subgraph_top_k_limits_seeds() -> None:
    m = _Model()
    keep = m.select([m.product.id, m.customer.id], top_k=1)
    assert m.product.id in keep
    assert m.customer.id not in keep


# ---------------------------------------------------------------------------
# Golden examples: audience filtering and few-shot synthesis
# ---------------------------------------------------------------------------


def _golden(sql: str, *, mode: str = "b2b2b", question: str = "Total revenue?") -> GoldenQuery:
    return GoldenQuery(
        id=uuid4(),
        workspace_id=WORKSPACE_ID,
        version_id=VERSION_ID,
        execution_mode=mode,
        question=question,
        certified_sql=sql,
        dialect="postgres",
    )


def test_golden_examples_fail_closed_for_b2b2b() -> None:
    catalog = {"orders": ("public", "orders"), "customers": ("public", "customers")}
    ok = _golden("SELECT SUM(total) FROM orders o JOIN customers c ON c.id = o.customer_id")
    with_cte = _golden("WITH x AS (SELECT total FROM orders) SELECT SUM(total) FROM x")
    qualified = _golden("SELECT SUM(total) FROM public.orders")
    rows = [
        ok,
        with_cte,
        qualified,
        _golden("SELECT SUM(mrr) FROM billing"),
        _golden("SELECT SUM(total) FROM finance.orders"),
        _golden("SELECT SUM(total) FROM orders", mode="internal"),
        _golden("SELEC broken FROM"),
    ]

    b2b = golden_examples_for_audience(rows, execution_mode="b2b2b", source_catalog=catalog)
    assert [e.id for e in b2b] == [str(ok.id), str(with_cte.id), str(qualified.id)]
    assert all(e.execution_mode == "b2b2b" for e in b2b)
    assert golden_examples_for_audience(rows, execution_mode="b2b2b", source_catalog=None) == []
    assert len(golden_examples_for_audience(rows, execution_mode="internal", source_catalog=None)) == 7


def _context_with_examples() -> RetrievedOntologyContext:
    return RetrievedOntologyContext(
        table_columns={"public.orders": {"total": "numeric"}},
        golden_examples=[
            GoldenExample(
                id="g1",
                question="What is total revenue?",
                certified_sql="SELECT SUM(total) AS revenue FROM orders",
                dialect="postgres",
            ),
            GoldenExample(
                id="g2",
                question="Revenue per day",
                certified_sql="SELECT toDate(ts), sum(total) FROM orders GROUP BY 1",
                dialect="clickhouse",
            ),
        ],
    )


def test_prompt_includes_only_same_dialect_examples() -> None:
    _, user_prompt = build_synthesis_prompt("Revenue by month", "postgres", _context_with_examples(), set())
    assert "SELECT SUM(total) AS revenue FROM orders" in user_prompt
    assert "toDate" not in user_prompt


def test_exact_golden_match_ignores_case_whitespace_and_punctuation() -> None:
    ctx = _context_with_examples()
    assert find_exact_golden_example("  what is TOTAL   revenue ", "postgres", ctx) is not None
    assert find_exact_golden_example("What is total revenue?", "clickhouse", ctx) is None
    assert find_exact_golden_example("What is total revenue by month?", "postgres", ctx) is None


class _RecordingLlm:
    model_slug = "fake:recording"

    def __init__(self, *, configured: bool = True) -> None:
        self.prompts: list[str] = []
        self._configured = configured

    @property
    def is_configured(self) -> bool:
        return self._configured

    async def generate_structured[T: BaseModel](
        self, *, output_type: type[T], system_prompt: str, user_prompt: str
    ) -> T:
        assert output_type is SynthesizedSql
        self.prompts.append(user_prompt)
        return output_type.model_validate(
            {"sql": "SELECT SUM(total) FROM orders", "explanation": "Summed."}
        )


@pytest.mark.asyncio
async def test_llm_synthesizer_short_circuits_exact_match_and_reports_examples() -> None:
    llm = _RecordingLlm()
    synthesizer = LlmSqlSynthesizer(llm)
    ctx = _context_with_examples()

    exact = await synthesizer.synthesize("What is total revenue?", "postgres", ctx, set())
    assert exact.sql == "SELECT SUM(total) AS revenue FROM orders"
    assert exact.golden_examples_used == ["g1"]
    assert llm.prompts == []

    generated = await synthesizer.synthesize("Revenue by month", "postgres", ctx, set())
    assert generated.golden_examples_used == ["g1"]
    assert len(llm.prompts) == 1 and "Verified examples" in llm.prompts[0]


# ---------------------------------------------------------------------------
# Pipeline: generic target, no built-in fallbacks
# ---------------------------------------------------------------------------


class _UnusedConnector(DatabaseConnector):
    async def profile_schema(self) -> SchemaProfileResult:
        raise NotImplementedError

    async def execute_readonly(
        self, sql: str, params: dict[str, Any], *, timeout_seconds: int = 15
    ) -> tuple[list[str], list[dict[str, Any]]]:
        raise AssertionError("must not execute")


def _orders_target(policy: TenantPolicySpec) -> AskTarget:
    context = RetrievedOntologyContext(
        candidates=[
            OntologyCandidate(id="c1", kind="concept", name="Orders", summary="Orders", status="certified")
        ],
        source_catalog={"orders": ("public", "orders")},
    )
    return fixed_ask_target(
        context=context, version_key="v-test", policy=policy, connector=_UnusedConnector()
    )


def _b2b2b_principal() -> Principal:
    return Principal(
        execution_mode="b2b2b",
        workspace_id=WORKSPACE_ID,
        end_tenant_id="acme",
        claims={"org_id": "acme"},
    )


@pytest.mark.asyncio
async def test_pipeline_uses_target_policy_and_denies_unclassified_tables() -> None:
    res = await run_governed_ask(
        question="How many orders",
        principal=_b2b2b_principal(),
        target=_orders_target(TenantPolicySpec()),
        synthesizer=LlmSqlSynthesizer(_RecordingLlm()),
        execute_query=False,
        cache_client=TwoTierSemanticCache(enable_redis=False),
        decision_engine=DecisionEngine(provider_client=GeminiDecisionProvider("")),
    )
    # An empty policy must not fall back to any bundled policy: the table is unclassified.
    assert res.status == "blocked"
    assert "orders" in res.explanation


@pytest.mark.asyncio
async def test_pipeline_scopes_with_target_policy_and_reports_golden_examples() -> None:
    policy = TenantPolicySpec(
        required_claims=["org_id"],
        tables={
            "orders": TableIsolationRule(
                mode="direct", filters=[ColumnFilterRule(column="org_id", claim="org_id")]
            )
        },
    )
    target = _orders_target(policy)
    target.context.golden_examples.append(
        GoldenExample(id="g9", question="How many orders?", certified_sql="SELECT COUNT(*) FROM orders", dialect="postgres")
    )
    res = await run_governed_ask(
        question="How many orders",
        principal=_b2b2b_principal(),
        target=target,
        synthesizer=LlmSqlSynthesizer(_RecordingLlm()),
        dialect_override="postgres",
        execute_query=False,
        cache_client=TwoTierSemanticCache(enable_redis=False),
        decision_engine=DecisionEngine(provider_client=GeminiDecisionProvider("")),
    )
    assert res.status == "sql_preview_only", res.explanation
    assert res.generated_sql == "SELECT COUNT(*) FROM orders"
    assert res.provenance.golden_examples_used == ["g9"]
    assert res.provenance.bound_params == {"claim_org_id": "acme"}


@pytest.mark.asyncio
async def test_pipeline_reports_unconfigured_generation_without_demo_fallback() -> None:
    res = await run_governed_ask(
        question="What first class bookings have at-risk connections?",
        principal=_b2b2b_principal(),
        target=_orders_target(TenantPolicySpec()),
        synthesizer=LlmSqlSynthesizer(_RecordingLlm(configured=False)),
        execute_query=False,
        cache_client=TwoTierSemanticCache(enable_redis=False),
        decision_engine=DecisionEngine(provider_client=GeminiDecisionProvider("")),
    )
    assert res.status in ("unanswerable", "blocked")
    assert res.generated_sql is None
    if res.status == "unanswerable":
        assert "generation" in res.explanation.lower() or "match" in res.explanation.lower()


# ---------------------------------------------------------------------------
# Retriever: pruning and audience with an in-memory session
# ---------------------------------------------------------------------------


class _FakeSession:
    def __init__(self, rows: dict[type, list[Any]], version: OntologyVersion) -> None:
        self._rows = rows
        self._version = version

    async def scalars(self, stmt: Any) -> Any:
        entity = stmt.column_descriptions[0]["entity"]

        class _Result:
            def __init__(self, items: list[Any]) -> None:
                self._items = items

            def all(self) -> list[Any]:
                return self._items

        return _Result(list(self._rows.get(entity, [])))

    async def get(self, model: type, ident: UUID) -> Any:
        return self._version if model is OntologyVersion else None


def _fake_store(m: _Model) -> _FakeSession:
    source_id = uuid4()
    tables = {}
    for concept in m.concepts:
        table = PhysicalTable(
            id=uuid4(),
            workspace_id=WORKSPACE_ID,
            data_source_id=source_id,
            schema_name="public",
            table_name=concept.name.lower().replace(" ", "_"),
            audience=concept.audience,
        )
        concept.primary_table_id = table.id
        tables[concept.id] = table
    columns = [
        PhysicalColumn(id=uuid4(), workspace_id=WORKSPACE_ID, table_id=t.id, column_name="id", data_type="int")
        for t in tables.values()
    ]
    golden = _golden("SELECT COUNT(*) FROM order", question="How many orders?")
    version = OntologyVersion(
        id=VERSION_ID,
        workspace_id=WORKSPACE_ID,
        data_source_id=source_id,
        embedding_model="gemini-embedding-2",
        embedding_dim=1024,
    )
    return _FakeSession(
        {
            Concept: m.concepts,
            Term: [m.sku_term],
            SqlAttribute: [m.revenue, m.mrr],
            BusinessRule: [m.big_order_rule],
            Relationship: m.relationships,
            PhysicalTable: list(tables.values()),
            PhysicalColumn: columns,
            GoldenQuery: [golden],
        },
        version,
    )


@pytest.mark.asyncio
async def test_retriever_prunes_large_models_and_keeps_audience(monkeypatch: pytest.MonkeyPatch) -> None:
    m = _Model()
    db = _fake_store(m)
    golden_row = db._rows[GoldenQuery][0]

    async def fake_search(*args: Any, **kwargs: Any) -> tuple[list[str], list[GoldenQuery]]:
        return [str(m.mrr.id), str(m.product.id)], [golden_row]

    monkeypatch.setattr(retriever, "_search_version", fake_search)
    monkeypatch.setenv("RETRIEVAL_PRUNE_MIN_ITEMS", "3")
    retriever.get_settings.cache_clear()

    internal = await retrieve_ontology_context_from_db(
        db, VERSION_ID, execution_mode="internal", source_id=uuid4(), question="sku sales"
    )
    assert internal.retrieval_mode == "pruned"
    names = {c["name"] for c in internal.concepts_detail}
    assert {"Product", "Platform Billing"} <= names
    assert "VIP Customer" not in names
    assert [e.id for e in internal.golden_examples] == [str(golden_row.id)]
    assert set(internal.table_columns) == {
        f"public.{n.lower().replace(' ', '_')}" for n in names
    }

    b2b = await retrieve_ontology_context_from_db(
        db, VERSION_ID, execution_mode="b2b2b", source_id=uuid4(), question="sku sales"
    )
    b2b_names = {c["name"] for c in b2b.concepts_detail}
    assert "Platform Billing" not in b2b_names
    assert all(m["name"] != "Platform MRR" for m in b2b.metrics_detail)


@pytest.mark.asyncio
async def test_retriever_sends_small_models_whole(monkeypatch: pytest.MonkeyPatch) -> None:
    m = _Model()
    db = _fake_store(m)

    async def fake_search(*args: Any, **kwargs: Any) -> tuple[list[str], list[GoldenQuery]]:
        return [str(m.product.id)], []

    monkeypatch.setattr(retriever, "_search_version", fake_search)
    ctx = await retrieve_ontology_context_from_db(
        db, VERSION_ID, execution_mode="internal", source_id=uuid4(), question="sku"
    )
    assert ctx.retrieval_mode == "full"
    assert len(ctx.concepts_detail) == len(m.concepts)
    revenue = next(x for x in ctx.metrics_detail if x["name"] == "Revenue")
    assert revenue.get("concept") == "Order"
    assert ctx.rules_detail[0].get("applies_to") == ["Order"]


# ---------------------------------------------------------------------------
# Question embedding and agent search
# ---------------------------------------------------------------------------


class _Embedder(EmbeddingProvider):
    provider_name = "gemini"

    def __init__(self, *, fail: bool = False) -> None:
        self.fail = fail
        self.calls = 0

    @property
    def is_configured(self) -> bool:
        return True

    async def embed_texts(self, texts: list[str], *, model: str, dimensions: int) -> list[list[float]]:
        self.calls += 1
        if self.fail:
            raise httpx.ConnectError("down")
        return [[0.1] * dimensions for _ in texts]


@pytest.mark.asyncio
async def test_embed_question_skips_mismatched_space_and_tolerates_failures() -> None:
    version = OntologyVersion(id=VERSION_ID, embedding_model="gemini-embedding-2", embedding_dim=1024)
    good = _Embedder()
    client = EmbeddingClient(model="gemini-embedding-2", dimensions=1024, provider_client=good)
    assert await embed_question("q", version, client) == [0.1] * 1024

    other = EmbeddingClient(model="other-model", dimensions=1024, provider_client=_Embedder())
    assert await embed_question("q", version, other) is None

    failing = EmbeddingClient(model="gemini-embedding-2", dimensions=1024, provider_client=_Embedder(fail=True))
    assert await embed_question("q", version, failing) is None
    assert await embed_question("q", version, None) is None


def test_lexical_rank_prefers_name_hits() -> None:
    items = [
        OntologyCandidate(id="1", kind="concept", name="Order", summary="customer purchases", status="certified"),
        OntologyCandidate(id="2", kind="concept", name="Customer", summary="buyers", status="certified"),
        OntologyCandidate(id="3", kind="concept", name="Flight", summary="legs", status="certified"),
    ]
    assert [c.id for c in lexical_rank("customers", items, 5)] == ["2", "1"]


@pytest.mark.asyncio
async def test_version_search_intersects_with_caller_context_and_falls_back(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    visible = OntologyCandidate(id="visible", kind="concept", name="Orders", summary="", status="certified")
    context = RetrievedOntologyContext(candidates=[visible])

    @asynccontextmanager
    async def sessions() -> AsyncIterator[Any]:
        yield _FakeSession({}, OntologyVersion(id=VERSION_ID, embedding_model="x", embedding_dim=1))

    async def scope(db: Any, workspace_id: UUID) -> None:
        assert workspace_id == WORKSPACE_ID

    async def ranked(*args: Any, **kwargs: Any) -> list[str]:
        return ["hidden-internal", "visible"]

    monkeypatch.setattr(ontology_search, "rank_ontology_items", ranked)
    search = VersionOntologySearch(
        context=context,
        version_id=VERSION_ID,
        workspace_id=WORKSPACE_ID,
        execution_mode="b2b2b",
        session_factory=sessions,
        set_scope=scope,
        embedding_client=None,
    )
    assert [c.id for c in await search.search("orders", 5)] == ["visible"]

    async def broken(*args: Any, **kwargs: Any) -> list[str]:
        raise OperationalError("SELECT", {}, Exception("down"))

    monkeypatch.setattr(ontology_search, "rank_ontology_items", broken)
    assert [c.id for c in await search.search("orders", 5)] == ["visible"]
