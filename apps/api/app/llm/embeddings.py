"""Pluggable Embedding Provider Abstraction (Google Gemini Embedding 2 primary + OpenRouter/OpenAI)."""

from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Literal

import httpx

from app.config import get_settings
from app.resilience import post_json_with_retry

__all__ = [
    "EmbeddingClient",
    "EmbeddingProvider",
    "EmbeddingProviderName",
    "GeminiEmbeddingProvider",
    "OpenAICompatibleEmbeddingProvider",
    "OpenAIEmbeddingProvider",
    "OpenRouterEmbeddingProvider",
    "build_embedding_provider",
]

EmbeddingProviderName = Literal["gemini", "openrouter", "openai", "openai_compatible"]


class EmbeddingProvider(ABC):
    """Abstract interface for vector embedding APIs (standardized at 1024 dims via MRL)."""

    provider_name: EmbeddingProviderName

    @property
    @abstractmethod
    def is_configured(self) -> bool:
        ...

    @abstractmethod
    async def embed_texts(
        self,
        texts: list[str],
        *,
        model: str,
        dimensions: int,
    ) -> list[list[float]]:
        ...


class GeminiEmbeddingProvider(EmbeddingProvider):
    """Primary: Direct Google AI Studio `gemini-embedding-2` via `batchEmbedContents`."""

    provider_name: EmbeddingProviderName = "gemini"

    def __init__(self, api_key: str, *, http_client: httpx.AsyncClient | None = None) -> None:
        self._api_key = api_key
        self._http_client = http_client

    @property
    def is_configured(self) -> bool:
        return bool(self._api_key)

    async def embed_texts(
        self,
        texts: list[str],
        *,
        model: str,
        dimensions: int,
    ) -> list[list[float]]:
        model_id = model.removeprefix("google/")
        url = (
            f"https://generativelanguage.googleapis.com/v1beta/models/"
            f"{model_id}:batchEmbedContents"
        )
        requests_body = [
            {
                "model": f"models/{model_id}",
                "content": {"parts": [{"text": text}]},
                "outputDimensionality": dimensions,
            }
            for text in texts
        ]
        data = await post_json_with_retry(
            url,
            json_body={"requests": requests_body},
            headers={
                "x-goog-api-key": self._api_key,
                "Content-Type": "application/json",
            },
            timeout_seconds=20.0,
            http_client=self._http_client,
        )
        return [item["values"][:dimensions] for item in data["embeddings"]]


class OpenRouterEmbeddingProvider(EmbeddingProvider):
    """OpenRouter `/api/v1/embeddings` supporting Gemini, Voyage 4, Qwen3-Embedding, OpenAI."""

    provider_name: EmbeddingProviderName = "openrouter"

    def __init__(self, api_key: str, *, http_client: httpx.AsyncClient | None = None) -> None:
        self._api_key = api_key
        self._http_client = http_client

    @property
    def is_configured(self) -> bool:
        return bool(self._api_key)

    async def embed_texts(
        self,
        texts: list[str],
        *,
        model: str,
        dimensions: int,
    ) -> list[list[float]]:
        model_slug = model if "/" in model else f"google/{model}"
        data = await post_json_with_retry(
            "https://openrouter.ai/api/v1/embeddings",
            json_body={"model": model_slug, "input": texts, "dimensions": dimensions},
            headers={
                "Authorization": f"Bearer {self._api_key}",
                "Content-Type": "application/json",
            },
            timeout_seconds=20.0,
            http_client=self._http_client,
        )
        return [item["embedding"][:dimensions] for item in data["data"]]


class OpenAIEmbeddingProvider(EmbeddingProvider):
    """Direct OpenAI `/v1/embeddings` (`text-embedding-3-large` / `small`)."""

    provider_name: EmbeddingProviderName = "openai"

    def __init__(self, api_key: str, *, http_client: httpx.AsyncClient | None = None) -> None:
        self._api_key = api_key
        self._http_client = http_client

    @property
    def is_configured(self) -> bool:
        return bool(self._api_key)

    async def embed_texts(
        self,
        texts: list[str],
        *,
        model: str,
        dimensions: int,
    ) -> list[list[float]]:
        model_id = model.removeprefix("openai/")
        data = await post_json_with_retry(
            "https://api.openai.com/v1/embeddings",
            json_body={"model": model_id, "input": texts, "dimensions": dimensions},
            headers={
                "Authorization": f"Bearer {self._api_key}",
                "Content-Type": "application/json",
            },
            timeout_seconds=20.0,
            http_client=self._http_client,
        )
        return [item["embedding"][:dimensions] for item in data["data"]]


class OpenAICompatibleEmbeddingProvider(EmbeddingProvider):
    """`/embeddings` on any OpenAI-compatible server (LiteLLM proxy, vLLM, Ollama, LM Studio)."""

    provider_name: EmbeddingProviderName = "openai_compatible"

    def __init__(
        self, base_url: str, api_key: str = "", *, http_client: httpx.AsyncClient | None = None
    ) -> None:
        self._base_url = base_url
        self._api_key = api_key
        self._http_client = http_client

    @property
    def is_configured(self) -> bool:
        return bool(self._base_url)

    async def embed_texts(
        self,
        texts: list[str],
        *,
        model: str,
        dimensions: int,
    ) -> list[list[float]]:
        headers = {"Content-Type": "application/json"}
        if self._api_key:
            headers["Authorization"] = f"Bearer {self._api_key}"
        data = await post_json_with_retry(
            f"{self._base_url}/embeddings",
            json_body={"model": model, "input": texts, "dimensions": dimensions},
            headers=headers,
            timeout_seconds=20.0,
            http_client=self._http_client,
        )
        vectors = [item["embedding"] for item in data["data"]]
        if any(len(vector) < dimensions for vector in vectors):
            raise ValueError(
                f"Embedding model {model} returned fewer than {dimensions} dimensions; "
                "choose a model that supports EMBEDDING_DIMENSIONS."
            )
        return [vector[:dimensions] for vector in vectors]


def build_embedding_provider(
    provider_name: EmbeddingProviderName,
    *,
    api_key_override: str | None = None,
    http_client: httpx.AsyncClient | None = None,
) -> EmbeddingProvider:
    settings = get_settings()
    if provider_name == "gemini":
        return GeminiEmbeddingProvider(
            api_key=api_key_override or settings.gemini_api_key.get_secret_value(),
            http_client=http_client,
        )
    if provider_name == "openrouter":
        return OpenRouterEmbeddingProvider(
            api_key=api_key_override or settings.openrouter_api_key.get_secret_value(),
            http_client=http_client,
        )
    if provider_name == "openai_compatible":
        return OpenAICompatibleEmbeddingProvider(
            base_url=settings.openai_compatible_base_url,
            api_key=api_key_override or settings.openai_compatible_api_key.get_secret_value(),
            http_client=http_client,
        )
    return OpenAIEmbeddingProvider(
        api_key=api_key_override or settings.openai_api_key.get_secret_value(),
        http_client=http_client,
    )


class EmbeddingClient:
    """High-level embedding client delegating to any configured `EmbeddingProvider`."""

    def __init__(
        self,
        model: str | None = None,
        dimensions: int | None = None,
        provider: EmbeddingProviderName | None = None,
        provider_client: EmbeddingProvider | None = None,
    ) -> None:
        settings = get_settings()
        self.model = model or settings.embedding_model
        self.dimensions = dimensions or settings.embedding_dimensions
        self.provider_name: EmbeddingProviderName = provider or settings.embedding_provider
        self._provider = provider_client or build_embedding_provider(self.provider_name)

    @property
    def is_configured(self) -> bool:
        return self._provider.is_configured

    async def embed_texts(self, texts: list[str]) -> list[list[float]]:
        if not texts:
            return []
        return await self._provider.embed_texts(
            texts,
            model=self.model,
            dimensions=self.dimensions,
        )
