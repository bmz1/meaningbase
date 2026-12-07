"""Rerank visible ontology candidates with the OpenRouter Rerank API."""

import asyncio

import httpx
from pydantic import BaseModel, Field

from app.llm.decisions import OntologyCandidate
from app.resilience import post_json_with_retry

__all__ = ["OpenRouterReranker"]

_MAX_RERANKED_CANDIDATES = 32


class _RerankResult(BaseModel):
    index: int = Field(strict=True, ge=0)


class _RerankResponse(BaseModel):
    results: list[_RerankResult] = Field(min_length=1)


class OpenRouterReranker:
    def __init__(
        self, model: str, api_key: str, *, http_client: httpx.AsyncClient | None = None
    ) -> None:
        self.model = model
        self._api_key = api_key
        self._http_client = http_client

    async def rank(
        self, question: str, candidates: list[OntologyCandidate]
    ) -> list[OntologyCandidate]:
        if not self._api_key:
            raise ValueError("An OpenRouter API key is required for reranking.")
        async with asyncio.timeout(8):
            payload = await post_json_with_retry(
                "https://openrouter.ai/api/v1/rerank",
                json_body={
                    "model": self.model,
                    "query": question,
                    "documents": [
                        f"{item.name} ({item.kind}): {item.summary}" for item in candidates
                    ],
                    "top_n": min(len(candidates), _MAX_RERANKED_CANDIDATES),
                },
                headers={"Authorization": f"Bearer {self._api_key}"},
                timeout_seconds=4.0,
                max_attempts=2,
                http_client=self._http_client,
            )
        ranked = _RerankResponse.model_validate(payload)
        indexes = list(dict.fromkeys(item.index for item in ranked.results))
        if max(indexes) >= len(candidates):
            raise ValueError("OpenRouter returned an out-of-range rerank index.")
        return [candidates[index] for index in indexes[:_MAX_RERANKED_CANDIDATES]]
