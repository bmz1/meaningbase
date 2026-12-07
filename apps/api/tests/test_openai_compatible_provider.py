"""OpenAI-compatible servers (LiteLLM proxy, vLLM, Ollama) for generation and embeddings."""

from __future__ import annotations

import json

import httpx
import pytest
from openai import AsyncOpenAI
from pydantic import BaseModel, ValidationError
from pydantic_ai.models.openai import OpenAIChatModel

from app.config import Settings, get_settings
from app.llm.embeddings import OpenAICompatibleEmbeddingProvider, build_embedding_provider
from app.llm.providers import (
    LlmClient,
    OpenAICompatibleLlmProvider,
    build_llm_provider,
    parse_model_slug,
)

BASE_URL = "http://litellm.local:4000/v1"


class _Answer(BaseModel):
    total: int


@pytest.mark.parametrize("prefix", ["openai-compatible", "openai_compatible", "litellm", "LiteLLM"])
def test_slug_prefixes_route_to_openai_compatible(prefix: str) -> None:
    assert parse_model_slug(f"{prefix}:ollama/qwen2.5:7b") == (
        "openai_compatible",
        "ollama/qwen2.5:7b",
    )


def test_provider_is_configured_by_base_url_not_key(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("OPENAI_COMPATIBLE_BASE_URL", "")
    get_settings.cache_clear()
    assert not build_llm_provider("openai_compatible").is_configured
    assert not build_embedding_provider("openai_compatible").is_configured

    monkeypatch.setenv("OPENAI_COMPATIBLE_BASE_URL", BASE_URL + "/")
    get_settings.cache_clear()
    assert get_settings().openai_compatible_base_url == BASE_URL
    assert build_llm_provider("openai_compatible").is_configured
    assert build_embedding_provider("openai_compatible").is_configured


def test_base_url_must_be_http() -> None:
    with pytest.raises(ValidationError):
        Settings(openai_compatible_base_url="file:///etc/passwd")


@pytest.mark.asyncio
async def test_structured_generation_calls_the_configured_server() -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        body = json.loads(request.content)
        tool = body["tools"][0]["function"]["name"]
        return httpx.Response(
            200,
            json={
                "id": "chatcmpl-1",
                "object": "chat.completion",
                "created": 0,
                "model": body["model"],
                "choices": [
                    {
                        "index": 0,
                        "finish_reason": "tool_calls",
                        "message": {
                            "role": "assistant",
                            "content": None,
                            "tool_calls": [
                                {
                                    "id": "call_1",
                                    "type": "function",
                                    "function": {"name": tool, "arguments": '{"total": 891}'},
                                }
                            ],
                        },
                    }
                ],
                "usage": {"prompt_tokens": 1, "completion_tokens": 1, "total_tokens": 2},
            },
        )

    openai_client = AsyncOpenAI(
        base_url=BASE_URL,
        api_key="sk-proxy",
        http_client=httpx.AsyncClient(transport=httpx.MockTransport(handler)),
    )
    provider = OpenAICompatibleLlmProvider(BASE_URL, openai_client=openai_client)
    client = LlmClient(override_slug="litellm:my-alias", provider_client=provider)

    result = await client.generate_structured(
        output_type=_Answer, system_prompt="Count.", user_prompt="How many passengers?"
    )

    assert result == _Answer(total=891)
    assert str(seen[0].url) == f"{BASE_URL}/chat/completions"
    assert json.loads(seen[0].content)["model"] == "my-alias"
    assert seen[0].headers["Authorization"] == "Bearer sk-proxy"


def test_keyless_server_gets_placeholder_key() -> None:
    # Local LiteLLM/Ollama often need no key, but the OpenAI SDK refuses an empty one.
    model, _ = OpenAICompatibleLlmProvider(BASE_URL).build_model("qwen")
    assert isinstance(model, OpenAIChatModel)
    assert model.client.api_key == "not-needed"
    assert str(model.client.base_url).rstrip("/") == BASE_URL


@pytest.mark.asyncio
async def test_embeddings_post_to_server_and_send_key_only_when_set() -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, json={"data": [{"embedding": [0.1, 0.2, 0.3, 0.4]}]})

    http_client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    keyless = OpenAICompatibleEmbeddingProvider(BASE_URL, http_client=http_client)
    assert await keyless.embed_texts(["a"], model="nomic-embed", dimensions=3) == [[0.1, 0.2, 0.3]]
    assert str(seen[0].url) == f"{BASE_URL}/embeddings"
    assert "Authorization" not in seen[0].headers
    assert json.loads(seen[0].content) == {"model": "nomic-embed", "input": ["a"], "dimensions": 3}

    keyed = OpenAICompatibleEmbeddingProvider(BASE_URL, "sk-proxy", http_client=http_client)
    await keyed.embed_texts(["a"], model="nomic-embed", dimensions=3)
    assert seen[1].headers["Authorization"] == "Bearer sk-proxy"


@pytest.mark.asyncio
async def test_embeddings_reject_vectors_smaller_than_the_index() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"data": [{"embedding": [0.1, 0.2]}]})

    provider = OpenAICompatibleEmbeddingProvider(
        BASE_URL, http_client=httpx.AsyncClient(transport=httpx.MockTransport(handler))
    )
    with pytest.raises(ValueError, match="fewer than 1024 dimensions"):
        await provider.embed_texts(["a"], model="tiny", dimensions=1024)
