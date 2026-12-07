"""Conversational chat route: Vercel AI SDK v7 UI message stream via PydanticAI `VercelAIAdapter`."""

from __future__ import annotations

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Header, HTTPException, Request, Response
from pydantic_ai.ui.vercel_ai import VercelAIAdapter

from app.api.ask_targets import build_ask_plan
from app.auth.security import CurrentPrincipal
from app.db.session import AsyncSessionLocal, DbSession, set_workspace_rls_context
from app.llm.decisions import DecisionEngine
from app.llm.embeddings import EmbeddingClient
from app.llm.registry import build_pydantic_model
from app.sql_engine.chat_agent import ChatAgentDeps, chat_agent
from app.sql_engine.ontology_search import (
    InMemoryOntologySearch,
    OntologySearch,
    VersionOntologySearch,
)

__all__ = ["chat_router"]

chat_router = APIRouter(tags=["vercel-ai-chat"])


@chat_router.post("/v1/chat/vercel")
async def vercel_ai_chat(
    request: Request,
    principal: CurrentPrincipal,
    db: DbSession,
    x_decision_model: Annotated[str | None, Header()] = None,
    x_ontology_version: Annotated[UUID | None, Header()] = None,
) -> Response:
    """Multi-turn chat bound to a published model (`X-Ontology-Version`) or the bundled sample."""
    plan = await build_ask_plan(
        db,
        principal,
        question=None,
        version_id=x_ontology_version,
        sample=False,
        dialect=None,
        decision_override=x_decision_model,
    )
    if not plan.generation.is_configured:
        raise HTTPException(
            status_code=503,
            detail="Chat needs a generation model. Choose one in Settings → Generation model.",
        )

    search: OntologySearch
    if plan.version_id is not None:
        search = VersionOntologySearch(
            context=plan.target.context,
            version_id=plan.version_id,
            workspace_id=principal.workspace_id,
            execution_mode=principal.execution_mode,
            session_factory=AsyncSessionLocal,
            set_scope=set_workspace_rls_context,
            embedding_client=EmbeddingClient(),
        )
    else:
        search = InMemoryOntologySearch(plan.target.context)

    model, model_settings = build_pydantic_model(
        "sql_gen", override_slug=plan.generation.model_slug
    )
    deps = ChatAgentDeps(
        principal=principal,
        target=plan.target,
        search=search,
        decision_engine=plan.decision_engine or DecisionEngine(model=x_decision_model),
        source_label=plan.source_label,
        fixed_dialect=plan.dialect if plan.version_id is not None else None,
        execute_query=True,
    )
    return await VercelAIAdapter.dispatch_request(
        request,
        agent=chat_agent,
        sdk_version=7,
        model=model,
        model_settings=model_settings,
        deps=deps,
    )
