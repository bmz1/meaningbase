"""Load OpenRouter models by supported API and modality."""

import asyncio
import logging
from typing import Literal

import httpx
from pydantic import BaseModel, Field

from app.exceptions import ExternalServiceError
from app.resilience import get_shared_http_client, is_transient_http_error, run_with_transient_retry

__all__ = ["OpenRouterModel", "OpenRouterModelKind", "list_openrouter_models"]

OpenRouterModelKind = Literal["generation", "decision", "reranker"]

_CATALOG_FILTERS: dict[OpenRouterModelKind, dict[str, str]] = {
    "generation": {
        "output_modalities": "text",
        "supported_parameters": "tools",
        "endpoints": "/api/v1/chat/completions",
    },
    "decision": {"output_modalities": "decisions", "endpoints": "/api/alpha/decisions"},
    "reranker": {"output_modalities": "rerank", "endpoints": "/api/v1/rerank"},
}

logger = logging.getLogger(__name__)


class OpenRouterModel(BaseModel):
    id: str
    name: str


class _CatalogEntry(OpenRouterModel):
    supported_parameters: list[str] = Field(default_factory=list)


class _CatalogResponse(BaseModel):
    data: list[_CatalogEntry]


async def list_openrouter_models(api_key: str, kind: OpenRouterModelKind) -> list[OpenRouterModel]:
    client = get_shared_http_client()
    if client is None:
        raise ExternalServiceError("OpenRouter model catalog is unavailable.")

    async def fetch() -> list[OpenRouterModel]:
        response = await client.get(
            "https://openrouter.ai/api/v1/models",
            headers={"Authorization": f"Bearer {api_key}"},
            params={"input_modalities": "text", **_CATALOG_FILTERS[kind]},
            timeout=3.0,
        )
        response.raise_for_status()
        catalog = _CatalogResponse.model_validate_json(response.content)
        return sorted(
            (
                OpenRouterModel(id=entry.id, name=entry.name)
                for entry in catalog.data
                if kind != "generation" or "tools" in entry.supported_parameters
            ),
            key=lambda entry: (entry.name.casefold(), entry.id),
        )

    try:
        async with asyncio.timeout(6):
            return await run_with_transient_retry(
                fetch, predicate=is_transient_http_error, max_attempts=2
            )
    except (httpx.HTTPError, TimeoutError, ValueError) as exc:
        logger.warning("Failed to load OpenRouter model catalog (%s)", type(exc).__name__)
        raise ExternalServiceError("OpenRouter model catalog is unavailable. Try again.") from exc
