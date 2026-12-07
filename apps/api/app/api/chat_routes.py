"""Conversational chat route: Vercel AI SDK v7 UI message stream via PydanticAI `VercelAIAdapter`."""

from __future__ import annotations

from typing import Annotated, Any, Literal
from uuid import UUID, uuid4

from fastapi import APIRouter, Header, HTTPException, Query, Request, Response, status
from pydantic import BaseModel, Field
from pydantic_ai.ui.vercel_ai import VercelAIAdapter
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert

from app.api.ask_targets import build_ask_plan
from app.auth.security import CurrentPrincipal, InternalPrincipal, require_channel
from app.db.models import AnswerFeedback, OntologyVersion
from app.db.session import AsyncSessionLocal, DbSession, set_workspace_rls_context
from app.llm.decisions import DecisionEngine
from app.llm.embeddings import EmbeddingClient
from app.llm.registry import build_pydantic_model
from app.ontology.service import ensure_workspace
from app.sql_engine.cache import semantic_cache
from app.sql_engine.chat_agent import ChatAgentDeps, chat_agent
from app.sql_engine.ontology_search import (
    InMemoryOntologySearch,
    OntologySearch,
    VersionOntologySearch,
)
from app.sql_engine.provenance import make_session_provenance_recorder

__all__ = ["chat_router"]

chat_router = APIRouter(tags=["vercel-ai-chat"])


def _extract_last_user_question(payload: Any) -> str | None:
    """Pull the latest user message text from a Vercel AI SDK v7 chat request payload."""
    if not isinstance(payload, dict):
        return None
    messages = payload.get("messages")
    if not isinstance(messages, list):
        return None
    for msg in reversed(messages):
        if not isinstance(msg, dict) or msg.get("role") != "user":
            continue
        parts = msg.get("parts")
        if isinstance(parts, list):
            texts = [
                p.get("text", "").strip()
                for p in parts
                if isinstance(p, dict) and p.get("type") == "text" and isinstance(p.get("text"), str)
            ]
            joined = " ".join(t for t in texts if t).strip()
            if joined:
                return joined[:2000]
        content = msg.get("content")
        if isinstance(content, str) and content.strip():
            return content.strip()[:2000]
    return None


@chat_router.post("/v1/chat/vercel")
async def vercel_ai_chat(
    request: Request,
    principal: CurrentPrincipal,
    db: DbSession,
    x_decision_model: Annotated[str | None, Header()] = None,
    x_ontology_version: Annotated[UUID | None, Header()] = None,
) -> Response:
    """Multi-turn chat bound to a published model (`X-Ontology-Version`) or the bundled sample."""
    require_channel(principal, "embed_ui")
    latest_question: str | None = None
    try:
        latest_question = _extract_last_user_question(await request.json())
    except ValueError:
        latest_question = None

    plan = await build_ask_plan(
        db,
        principal,
        question=latest_question,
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
        version_id=plan.version_id,
        cache_client=semantic_cache,
        use_cache=True,
        provenance_recorder=make_session_provenance_recorder(principal),
        channel="embed_ui" if principal.execution_mode == "b2b2b" else "studio",
        user_question=latest_question,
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
        "status": "open",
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


class FeedbackItem(BaseModel):
    id: str
    version_id: str | None
    message_id: str
    execution_mode: str
    end_tenant_id: str | None
    rating: Literal["up", "down"]
    status: Literal["open", "resolved"]
    question: str
    sql: str | None
    comment: str | None
    created_at: str


class PatchFeedbackRequest(BaseModel):
    status: Literal["open", "resolved"]
    comment: str | None = Field(default=None, max_length=2000)


@chat_router.get("/v1/feedback", response_model=list[FeedbackItem])
async def list_answer_feedback(
    principal: InternalPrincipal,
    db: DbSession,
    source_id: UUID | None = None,
    feedback_status: Annotated[Literal["open", "resolved"] | None, Query(alias="status")] = None,
    rating: Literal["up", "down"] | None = None,
    limit: int = Query(default=50, ge=1, le=200),
) -> list[FeedbackItem]:
    """List rated chat answers for steward review and promotion to verified examples."""
    await set_workspace_rls_context(db, principal.workspace_id)
    stmt = select(AnswerFeedback).where(AnswerFeedback.workspace_id == principal.workspace_id)
    if source_id is not None:
        versions = select(OntologyVersion.id).where(
            OntologyVersion.data_source_id == source_id,
            OntologyVersion.workspace_id == principal.workspace_id,
        )
        stmt = stmt.where(AnswerFeedback.version_id.in_(versions))
    if feedback_status is not None:
        stmt = stmt.where(AnswerFeedback.status == feedback_status)
    if rating is not None:
        stmt = stmt.where(AnswerFeedback.rating == rating)
    stmt = stmt.order_by(AnswerFeedback.updated_at.desc()).limit(limit)
    rows = list((await db.scalars(stmt)).all())
    return [
        FeedbackItem(
            id=str(row.id),
            version_id=str(row.version_id) if row.version_id else None,
            message_id=row.message_id,
            execution_mode=row.execution_mode,
            end_tenant_id=row.end_tenant_id,
            rating="down" if row.rating == "down" else "up",
            status="resolved" if row.status == "resolved" else "open",
            question=row.question,
            sql=row.sql,
            comment=row.comment,
            created_at=row.created_at.isoformat(),
        )
        for row in rows
    ]


@chat_router.patch("/v1/feedback/{feedback_id}", response_model=FeedbackItem)
async def update_answer_feedback_status(
    feedback_id: UUID,
    body: PatchFeedbackRequest,
    principal: InternalPrincipal,
    db: DbSession,
) -> FeedbackItem:
    """Resolve or reopen a rated answer in the steward triage inbox."""
    await set_workspace_rls_context(db, principal.workspace_id)
    row = await db.get(AnswerFeedback, feedback_id)
    if not row or row.workspace_id != principal.workspace_id:
        raise HTTPException(status_code=404, detail="Feedback entry not found.")
    row.status = body.status
    if body.comment is not None:
        row.comment = body.comment
    await db.commit()
    await db.refresh(row)
    return FeedbackItem(
        id=str(row.id),
        version_id=str(row.version_id) if row.version_id else None,
        message_id=row.message_id,
        execution_mode=row.execution_mode,
        end_tenant_id=row.end_tenant_id,
        rating="down" if row.rating == "down" else "up",
        status="resolved" if row.status == "resolved" else "open",
        question=row.question,
        sql=row.sql,
        comment=row.comment,
        created_at=row.created_at.isoformat(),
    )
