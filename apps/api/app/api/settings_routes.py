"""Workspace model provider settings. Credentials stay in server configuration."""

from typing import Annotated, Literal

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, StringConstraints

from app.auth.security import InternalPrincipal
from app.config import get_settings
from app.db.session import DbSession, set_workspace_rls_context
from app.llm.decisions import DecisionEngine, DecisionProviderName, build_decision_provider
from app.llm.openrouter_catalog import OpenRouterModel, OpenRouterModelKind, list_openrouter_models
from app.llm.providers import LlmProviderName, build_llm_provider, resolve_model_slug
from app.llm.workspace_models import (
    GENERATION_PROVIDERS,
    get_workspace_models,
)
from app.ontology.service import ensure_workspace
from app.sql_engine.cache import semantic_cache

__all__ = ["settings_router"]

settings_router = APIRouter(tags=["workspace-settings"])


class ProviderOption(BaseModel):
    id: LlmProviderName
    configured: bool


class ProviderSettings(BaseModel):
    generation_model: str | None
    default_sql_model: str
    default_draft_model: str
    providers: list[ProviderOption]
    decision_model: str | None
    rerank_model: str | None
    default_decision_model: str
    default_decision_provider: DecisionProviderName
    default_decision_configured: bool
    openrouter_configured: bool


class ProviderSelection(BaseModel):
    provider: LlmProviderName | None = None
    model: (
        Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=160)]
        | None
    ) = None


@settings_router.get("/v1/settings/providers", response_model=ProviderSettings)
async def read_provider_settings(principal: InternalPrincipal, db: DbSession) -> ProviderSettings:
    await set_workspace_rls_context(db, principal.workspace_id)
    models = await get_workspace_models(db, principal.workspace_id)
    default_decision = DecisionEngine()
    return ProviderSettings(
        generation_model=models.generation_model,
        decision_model=models.decision_model,
        rerank_model=models.rerank_model,
        default_decision_model=default_decision.model,
        default_decision_provider=default_decision.provider_name,
        default_decision_configured=default_decision.is_configured,
        openrouter_configured=build_decision_provider("openrouter").is_configured,
        default_sql_model=resolve_model_slug("sql_gen"),
        default_draft_model=resolve_model_slug("draft_ontology"),
        providers=[
            ProviderOption(id=provider, configured=build_llm_provider(provider).is_configured)
            for provider in GENERATION_PROVIDERS
        ],
    )


@settings_router.get(
    "/v1/settings/providers/openrouter/models", response_model=list[OpenRouterModel]
)
async def read_openrouter_models(
    principal: InternalPrincipal, kind: OpenRouterModelKind = "generation"
) -> list[OpenRouterModel]:
    key = get_settings().openrouter_api_key.get_secret_value()
    if not key:
        raise HTTPException(status_code=422, detail="Set OPENROUTER_API_KEY on the server first.")
    return await list_openrouter_models(key, kind)


@settings_router.put("/v1/settings/providers", response_model=ProviderSettings)
async def update_provider_settings(
    req: ProviderSelection, principal: InternalPrincipal, db: DbSession
) -> ProviderSettings:
    if (req.provider is None) != (req.model is None):
        raise HTTPException(status_code=422, detail="Choose a provider and enter its model ID.")
    if req.provider and not build_llm_provider(req.provider).is_configured:
        raise HTTPException(
            status_code=422,
            detail=(
                "Set OPENAI_COMPATIBLE_BASE_URL on the server first."
                if req.provider == "openai_compatible"
                else "Set the provider's API key on the server first."
            ),
        )

    model = f"{req.provider}:{req.model}" if req.provider and req.model else None
    return await _save_model_preference(principal, db, "generation_model", model)


class OpenRouterModelSelection(BaseModel):
    model: (
        Annotated[
            str,
            StringConstraints(
                strip_whitespace=True,
                max_length=110,
                pattern=r"^[a-zA-Z0-9~][a-zA-Z0-9._~-]*/[a-zA-Z0-9][a-zA-Z0-9._:-]*$",
            ),
        ]
        | None
    )


@settings_router.put("/v1/settings/providers/{kind}", response_model=ProviderSettings)
async def update_openrouter_model(
    kind: Literal["decision", "reranker"],
    req: OpenRouterModelSelection,
    principal: InternalPrincipal,
    db: DbSession,
) -> ProviderSettings:
    if req.model and not build_decision_provider("openrouter").is_configured:
        raise HTTPException(status_code=422, detail="Set OPENROUTER_API_KEY on the server first.")
    key = "decision_model" if kind == "decision" else "rerank_model"
    return await _save_model_preference(principal, db, key, req.model)


async def _save_model_preference(
    principal: InternalPrincipal,
    db: DbSession,
    key: Literal["generation_model", "decision_model", "rerank_model"],
    model: str | None,
) -> ProviderSettings:
    await set_workspace_rls_context(db, principal.workspace_id)
    workspace = await ensure_workspace(db, principal.workspace_id)
    await db.refresh(workspace, with_for_update=True)
    config = dict(workspace.llm_config_json)
    if model is not None:
        config[key] = model
    else:
        config.pop(key, None)
    workspace.llm_config_json = config
    await db.commit()
    await semantic_cache.invalidate_workspace(principal.workspace_id)
    return await read_provider_settings(principal, db)
