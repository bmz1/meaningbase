"""Backwards-compatible facade re-exporting the unified `LlmProvider` & `LlmClient` registry."""

from __future__ import annotations

from pydantic_ai.models import Model
from pydantic_ai.settings import ModelSettings

from app.llm.providers import (
    LlmClient,
    LlmProvider,
    ModelRole,
    build_llm_provider,
    parse_model_slug,
    resolve_model_slug,
)

__all__ = [
    "LlmClient",
    "LlmProvider",
    "ModelRole",
    "build_llm_provider",
    "build_pydantic_model",
    "resolve_model_slug",
]


def build_pydantic_model(
    role: ModelRole,
    *,
    override_slug: str | None = None,
    api_key_override: str | None = None,
) -> tuple[Model, ModelSettings | None]:
    slug = resolve_model_slug(role, override_slug)
    provider_name, model_name = parse_model_slug(slug)
    provider = build_llm_provider(provider_name, api_key_override=api_key_override)
    return provider.build_model(model_name)
