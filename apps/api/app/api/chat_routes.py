"""Conversational chat route: Vercel AI SDK v7 UI message stream via PydanticAI `VercelAIAdapter`."""

from __future__ import annotations

from typing import Annotated, Literal
from uuid import UUID, uuid4

from fastapi import APIRouter, Header, HTTPException, Request, Response, status
from pydantic import BaseModel, Field
from pydantic_ai.ui.vercel_ai import VercelAIAdapter
from sqlalchemy.dialects.postgresql import insert

from app.api.ask_targets import build_ask_plan
from app.auth.security import CurrentPrincipal
from app.db.models import AnswerFeedback, OntologyVersion
from app.db.session import AsyncSessionLocal, DbSession, set_workspace_rls_context
from app.llm.decisions import DecisionEngine
from app.llm.embeddings import EmbeddingClient
from app.llm.registry import build_pydantic_model
from app.ontology.service import ensure_workspace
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


class AnswerFeedbackRequest(BaseModel):
    message_id: str = Field(min_length=1, max_length=128)
    rating: Literal["up", "down"]
    question: str = Field(min_length=1, max_length=4000)
    sql: str | None = Field(default=None, max_length=20000)
    comment: str | None = Field(default=None, max_length=2000)
    version_id: UUID | None = None


@chat_router.post("/v1/chat/feedback", status_code=status.HTTP_204_NO_CONTENT)
async def record_answer_feedback(
    body: AnswerFeedbackRequest,
    principal: CurrentPrincipal,
    db: DbSession,
) -> Response:
    """Record (or change) the caller's rating of one chat answer."""
    await set_workspace_rls_context(db, principal.workspace_id)
    if body.version_id is not None:
        version = await db.get(OntologyVersion, body.version_id)
        if version is None or version.workspace_id != principal.workspace_id:
            raise HTTPException(status_code=404, detail="Ontology version not found.")
    await ensure_workspace(db, principal.workspace_id)

    values = {
        "rating": body.rating,
        "question": body.question,
        "sql": body.sql,
        "comment": body.comment,
        "version_id": body.version_id,
    }
    stmt = insert(AnswerFeedback).values(
        id=uuid4(),
        workspace_id=principal.workspace_id,
        message_id=body.message_id,
        execution_mode=principal.execution_mode,
        workos_user_id=principal.workos_user_id,
        end_tenant_id=principal.end_tenant_id,
        end_user_id=principal.end_user_id,
        **values,
    )
    # A message belongs to one caller; only that same caller may change its rating.
    stmt = stmt.on_conflict_do_update(
        constraint="uq_answer_feedback_message",
        set_=values,
        where=(AnswerFeedback.execution_mode == principal.execution_mode)
        & (AnswerFeedback.end_tenant_id.is_not_distinct_from(principal.end_tenant_id))
        & (AnswerFeedback.end_user_id.is_not_distinct_from(principal.end_user_id))
        & (AnswerFeedback.workos_user_id.is_not_distinct_from(principal.workos_user_id)),
    )
    await db.execute(stmt)
    await db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)
