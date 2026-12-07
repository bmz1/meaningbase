"""Workspace preferences for SQL generation, drafting, and decision models."""

from dataclasses import dataclass
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import Workspace
from app.llm.providers import LlmProviderName

__all__ = [
    "GENERATION_PROVIDERS",
    "WorkspaceModels",
    "get_workspace_model",
    "get_workspace_models",
]

GENERATION_PROVIDERS: tuple[LlmProviderName, ...] = (
    "google",
    "openai",
    "anthropic",
    "openrouter",
    "openai_compatible",
)


@dataclass(frozen=True, slots=True)
class WorkspaceModels:
    generation_model: str | None = None
    decision_model: str | None = None
    rerank_model: str | None = None


async def get_workspace_models(db: AsyncSession, workspace_id: UUID) -> WorkspaceModels:
    workspace = await db.get(Workspace, workspace_id)
    if workspace is None:
        return WorkspaceModels()

    generation = workspace.llm_config_json.get("generation_model")
    decision = workspace.llm_config_json.get("decision_model")
    rerank = workspace.llm_config_json.get("rerank_model")
    return WorkspaceModels(
        generation_model=generation if isinstance(generation, str) else None,
        decision_model=decision if isinstance(decision, str) else None,
        rerank_model=rerank if isinstance(rerank, str) else None,
    )


async def get_workspace_model(db: AsyncSession, workspace_id: UUID) -> str | None:
    return (await get_workspace_models(db, workspace_id)).generation_model
