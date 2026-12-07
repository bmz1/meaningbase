"""Tests for the unified external AI provider abstractions (LlmProvider, EmbeddingProvider, DecisionProvider)."""

from uuid import uuid4

import pytest
from pydantic import BaseModel
from pydantic_ai.models import Model
from pydantic_ai.settings import ModelSettings

from app.auth.security import Principal
from app.connectors.base import ProfiledColumn, ProfiledTable, SchemaProfileResult
from app.llm.embeddings import (
    EmbeddingClient,
    EmbeddingProvider,
    GeminiEmbeddingProvider,
    OpenAIEmbeddingProvider,
    OpenRouterEmbeddingProvider,
    build_embedding_provider,
)
from app.llm.providers import (
    AnthropicLlmProvider,
    GoogleLlmProvider,
    LlmClient,
    LlmProvider,
    OpenAILlmProvider,
    OpenRouterLlmProvider,
    build_llm_provider,
    parse_model_slug,
)
from app.ontology.auto_drafter import (
    DraftedConcept,
    LlmOntologyDraft,
    draft_ontology_from_profile,
)
from app.sql_engine.ask_pipeline import run_governed_ask
from app.sql_engine.cache import TwoTierSemanticCache
from app.sql_engine.demo_target import build_demo_ask_target
from app.sql_engine.synthesis import LlmSqlSynthesizer, SynthesizedSql


class _FakeLlmProvider(LlmProvider):
    provider_name = "google"

    @property
    def is_configured(self) -> bool:
        return True

    def build_model(self, model_name: str) -> tuple[Model, ModelSettings | None]:
        raise NotImplementedError

    async def generate_structured[T: BaseModel](
        self,
        *,
        model_name: str,
        output_type: type[T],
        system_prompt: str,
        user_prompt: str,
        max_retries: int = 3,
    ) -> T:
        if output_type is SynthesizedSql:
            return output_type.model_validate(
                {
                    "sql": "SELECT booking_ref FROM tbl_booking WHERE cabin_class = 'FIRST'",
                    "explanation": f"Synthesized via fake {model_name}",
                    "concepts_used": ["First Class Booking"],
                    "rules_used": [],
                }
            )
        if output_type is LlmOntologyDraft:
            return output_type.model_validate(
                {
                    "concepts": [
                        DraftedConcept(
                            name="Booking",
                            description="Mock drafted booking concept",
                            primary_table="tbl_booking",
                        )
                    ]
                }
            )
        raise AssertionError(f"Unexpected output_type: {output_type}")


class _FakeEmbeddingProvider(EmbeddingProvider):
    provider_name = "gemini"

    @property
    def is_configured(self) -> bool:
        return True

    async def embed_texts(
        self, texts: list[str], *, model: str, dimensions: int
    ) -> list[list[float]]:
        return [[0.5] * dimensions for _ in texts]


def test_llm_and_embedding_provider_factories() -> None:
    assert parse_model_slug("google-gla:gemini-4-hydrogen") == ("google", "gemini-4-hydrogen")
    assert parse_model_slug("openrouter:anthropic/claude-sonnet-4") == (
        "openrouter",
        "anthropic/claude-sonnet-4",
    )
    assert parse_model_slug("anthropic:claude-sonnet-4") == ("anthropic", "claude-sonnet-4")
    assert parse_model_slug("openai:gpt-4o") == ("openai", "gpt-4o")

    assert isinstance(build_llm_provider("google"), GoogleLlmProvider)
    assert isinstance(build_llm_provider("openrouter"), OpenRouterLlmProvider)
    assert isinstance(build_llm_provider("anthropic"), AnthropicLlmProvider)
    assert isinstance(build_llm_provider("openai"), OpenAILlmProvider)

    assert isinstance(build_embedding_provider("gemini"), GeminiEmbeddingProvider)
    assert isinstance(build_embedding_provider("openrouter"), OpenRouterEmbeddingProvider)
    assert isinstance(build_embedding_provider("openai"), OpenAIEmbeddingProvider)


@pytest.mark.asyncio
async def test_dependency_injection_across_llm_and_embedding_clients() -> None:
    fake_llm = LlmClient("sql_gen", provider_client=_FakeLlmProvider())
    assert fake_llm.model_slug == "google-gla:gemini-4-hydrogen"
    assert fake_llm.is_configured is True

    # Inject fake LLM into Ask pipeline
    principal = Principal(
        execution_mode="b2b2b",
        workspace_id=uuid4(),
        end_tenant_id="skyline_air",
        claims={"airline_org_id": "skyline_air"},
    )
    ask_res = await run_governed_ask(
        question="Show first class bookings",
        principal=principal,
        target=build_demo_ask_target("b2b2b"),
        synthesizer=LlmSqlSynthesizer(fake_llm),
        execute_query=False,
        cache_client=TwoTierSemanticCache(),
    )
    assert ask_res.status == "sql_preview_only"
    assert "__scoped_tbl_booking AS" in (ask_res.guarded_sql or "")
    assert "gemini-4-hydrogen" in ask_res.explanation

    # Inject fake LLM into Auto-Drafter
    profile = SchemaProfileResult(
        dialect="postgres",
        tables=[
            ProfiledTable(
                schema_name="public",
                table_name="tbl_booking",
                columns=[ProfiledColumn(column_name="id", data_type="integer", is_primary_key=True)],
            )
        ],
    )
    draft = await draft_ontology_from_profile(profile, llm_client=fake_llm)
    assert draft.draft_mode == "llm"
    assert [c.name for c in draft.concepts] == ["Booking"]

    # Inject fake EmbeddingProvider into EmbeddingClient
    embed_client = EmbeddingClient(provider_client=_FakeEmbeddingProvider())
    vecs = await embed_client.embed_texts(["Booking", "Flight"])
    assert len(vecs) == 2 and len(vecs[0]) == 1024
