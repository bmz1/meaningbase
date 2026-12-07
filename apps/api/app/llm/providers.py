"""Uniform LLM Provider Abstraction powered by PydanticAI (Google primary + OpenRouter/Anthropic/OpenAI).

Matches the exact Provider ABC + Factory + Client pattern used by `DecisionProvider` and `EmbeddingProvider`:
- Centralizes BYOK API key resolution, `is_configured` checks, and bounded exponential-jitter retry backoff.
- Makes every LLM call (SQL synthesis, Auto-Ontology drafting) 100% dependency-injectable in tests.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Literal

from google.genai.types import HttpRetryOptions
from openai import AsyncOpenAI
from pydantic import BaseModel
from pydantic_ai import Agent
from pydantic_ai.models import Model
from pydantic_ai.models.anthropic import AnthropicModel
from pydantic_ai.models.google import GoogleModel
from pydantic_ai.models.openai import OpenAIChatModel
from pydantic_ai.models.openrouter import OpenRouterModel, OpenRouterModelSettings
from pydantic_ai.providers.anthropic import AnthropicProvider
from pydantic_ai.providers.google import GoogleProvider
from pydantic_ai.providers.openai import OpenAIProvider
from pydantic_ai.providers.openrouter import OpenRouterProvider
from pydantic_ai.settings import ModelSettings

from app.config import get_settings
from app.resilience import is_transient_llm_error, run_with_transient_retry

__all__ = [
    "AnthropicLlmProvider",
    "GoogleLlmProvider",
    "LlmClient",
    "LlmProvider",
    "LlmProviderName",
    "ModelRole",
    "OpenAICompatibleLlmProvider",
    "OpenAILlmProvider",
    "OpenRouterLlmProvider",
    "build_llm_provider",
    "parse_model_slug",
    "resolve_model_slug",
]

ModelRole = Literal["sql_gen", "draft_ontology", "fast"]
LlmProviderName = Literal["google", "openrouter", "anthropic", "openai", "openai_compatible"]

# Servers such as a local LiteLLM proxy or Ollama often need no key; the OpenAI SDK still wants one.
_NO_API_KEY = "not-needed"


class LlmProvider(ABC):
    """Abstract interface for structured LLM execution backed by PydanticAI models."""

    provider_name: LlmProviderName

    @property
    @abstractmethod
    def is_configured(self) -> bool:
        ...

    @abstractmethod
    def build_model(self, model_name: str) -> tuple[Model, ModelSettings | None]:
        ...

    async def generate_structured[T: BaseModel](
        self,
        *,
        model_name: str,
        output_type: type[T],
        system_prompt: str,
        user_prompt: str,
        max_retries: int = 3,
    ) -> T:
        """Run a PydanticAI structured-output call with centralized transient retry + jitter."""
        model, model_settings = self.build_model(model_name)
        agent = Agent(
            model=model,
            output_type=output_type,
            system_prompt=system_prompt,
        )

        async def _call() -> T:
            result = await agent.run(user_prompt, model_settings=model_settings)
            return result.output

        return await run_with_transient_retry(
            _call,
            predicate=is_transient_llm_error,
            max_attempts=max_retries,
        )


class GoogleLlmProvider(LlmProvider):
    """Primary: Google AI Studio (`gemini-4-hydrogen`, etc.) via PydanticAI GoogleModel."""

    provider_name: LlmProviderName = "google"

    def __init__(self, api_key: str) -> None:
        self._api_key = api_key

    @property
    def is_configured(self) -> bool:
        return bool(self._api_key)

    def build_model(self, model_name: str) -> tuple[Model, ModelSettings | None]:
        retry_options = HttpRetryOptions(
            attempts=5,
            initial_delay=1.0,
            max_delay=10.0,
            http_status_codes=[408, 429, 500, 502, 503, 504],
        )
        return (
            GoogleModel(
                model_name,
                provider=GoogleProvider(api_key=self._api_key, retry_options=retry_options),
            ),
            None,
        )


class OpenRouterLlmProvider(LlmProvider):
    """Multi-provider router via OpenRouter with privacy-preserving defaults."""

    provider_name: LlmProviderName = "openrouter"

    def __init__(self, api_key: str) -> None:
        self._api_key = api_key

    @property
    def is_configured(self) -> bool:
        return bool(self._api_key)

    def build_model(self, model_name: str) -> tuple[Model, ModelSettings | None]:
        provider = OpenRouterProvider(
            api_key=self._api_key,
            app_title="meaningbase Semantic Ontology SaaS",
        )
        settings = OpenRouterModelSettings(
            openrouter_provider={"allow_fallbacks": True, "data_collection": "deny"}
        )
        return OpenRouterModel(model_name, provider=provider), settings


class AnthropicLlmProvider(LlmProvider):
    """Direct Anthropic API via PydanticAI AnthropicModel."""

    provider_name: LlmProviderName = "anthropic"

    def __init__(self, api_key: str) -> None:
        self._api_key = api_key

    @property
    def is_configured(self) -> bool:
        return bool(self._api_key)

    def build_model(self, model_name: str) -> tuple[Model, ModelSettings | None]:
        return AnthropicModel(model_name, provider=AnthropicProvider(api_key=self._api_key)), None


class OpenAILlmProvider(LlmProvider):
    """Direct OpenAI API via PydanticAI OpenAIChatModel."""

    provider_name: LlmProviderName = "openai"

    def __init__(self, api_key: str) -> None:
        self._api_key = api_key

    @property
    def is_configured(self) -> bool:
        return bool(self._api_key)

    def build_model(self, model_name: str) -> tuple[Model, ModelSettings | None]:
        return OpenAIChatModel(model_name, provider=OpenAIProvider(api_key=self._api_key)), None


class OpenAICompatibleLlmProvider(LlmProvider):
    """Any server speaking the OpenAI chat API (LiteLLM proxy, vLLM, Ollama, LM Studio).

    The base URL comes only from server configuration, never from a request.
    """

    provider_name: LlmProviderName = "openai_compatible"

    def __init__(
        self,
        base_url: str,
        api_key: str = "",
        *,
        openai_client: AsyncOpenAI | None = None,
    ) -> None:
        self._base_url = base_url
        self._api_key = api_key
        self._openai_client = openai_client

    @property
    def is_configured(self) -> bool:
        return bool(self._base_url)

    def build_model(self, model_name: str) -> tuple[Model, ModelSettings | None]:
        provider = (
            OpenAIProvider(openai_client=self._openai_client)
            if self._openai_client is not None
            else OpenAIProvider(base_url=self._base_url, api_key=self._api_key or _NO_API_KEY)
        )
        return OpenAIChatModel(model_name, provider=provider), None


def parse_model_slug(slug: str) -> tuple[LlmProviderName, str]:
    """Parse `<provider>:<model>` into normalized provider name and bare model ID."""
    if ":" not in slug:
        return "google", slug
    prefix, model_name = slug.split(":", 1)
    low = prefix.lower()
    if low in ("google", "google-gla", "gemini"):
        return "google", model_name
    if low == "openrouter":
        return "openrouter", model_name
    if low == "anthropic":
        return "anthropic", model_name
    if low == "openai":
        return "openai", model_name
    if low in ("openai-compatible", "openai_compatible", "litellm"):
        return "openai_compatible", model_name
    raise ValueError(f"Unsupported LLM provider prefix in slug '{slug}'.")


def build_llm_provider(
    provider_name: LlmProviderName,
    *,
    api_key_override: str | None = None,
) -> LlmProvider:
    settings = get_settings()
    if provider_name == "google":
        return GoogleLlmProvider(
            api_key=api_key_override or settings.gemini_api_key.get_secret_value()
        )
    if provider_name == "openrouter":
        return OpenRouterLlmProvider(
            api_key=api_key_override or settings.openrouter_api_key.get_secret_value()
        )
    if provider_name == "anthropic":
        return AnthropicLlmProvider(
            api_key=api_key_override or settings.anthropic_api_key.get_secret_value()
        )
    if provider_name == "openai_compatible":
        return OpenAICompatibleLlmProvider(
            base_url=settings.openai_compatible_base_url,
            api_key=api_key_override or settings.openai_compatible_api_key.get_secret_value(),
        )
    return OpenAILlmProvider(
        api_key=api_key_override or settings.openai_api_key.get_secret_value()
    )


def resolve_model_slug(role: ModelRole, override_slug: str | None = None) -> str:
    if override_slug:
        return override_slug
    settings = get_settings()
    mapping = {
        "sql_gen": settings.llm_model_sql_gen,
        "draft_ontology": settings.llm_model_draft_ontology,
        "fast": settings.llm_model_fast,
    }
    return mapping[role]


class LlmClient:
    """High-level structured LLM client delegating to any configured `LlmProvider`."""

    def __init__(
        self,
        role: ModelRole = "sql_gen",
        *,
        override_slug: str | None = None,
        api_key_override: str | None = None,
        provider_client: LlmProvider | None = None,
    ) -> None:
        self.model_slug = resolve_model_slug(role, override_slug)
        provider_name, self.model_name = parse_model_slug(self.model_slug)
        self.provider_name = provider_client.provider_name if provider_client else provider_name
        self._provider = provider_client or build_llm_provider(
            provider_name, api_key_override=api_key_override
        )

    @property
    def is_configured(self) -> bool:
        return self._provider.is_configured

    async def generate_structured[T: BaseModel](
        self,
        *,
        output_type: type[T],
        system_prompt: str,
        user_prompt: str,
    ) -> T:
        return await self._provider.generate_structured(
            model_name=self.model_name,
            output_type=output_type,
            system_prompt=system_prompt,
            user_prompt=user_prompt,
        )
