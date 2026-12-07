"""REST API for Governed Natural-Language Ask (Internal + B2B2B) & Provenance Ledger."""

from __future__ import annotations

import contextlib
import logging
from typing import Any
from uuid import UUID, uuid4

from fastapi import APIRouter, HTTPException, Query
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.ask_targets import AskPlan, build_ask_plan
from app.auth.security import CurrentPrincipal, Principal
from app.db.models import OntologyVersion, ProvenanceLedger
from app.db.session import AsyncSessionLocal, DbSession, set_workspace_rls_context
from app.ontology.service import ensure_workspace
from app.sql_engine.ask_pipeline import AskResponse, run_governed_ask, stream_governed_ask
from app.sql_engine.guard import Dialect

__all__ = ["AskRequest", "ProvenanceItem", "ask_router"]

logger = logging.getLogger(__name__)

ask_router = APIRouter(tags=["ask-and-provenance"])


class AskRequest(BaseModel):
    question: str = Field(..., min_length=3, max_length=2000)
    dialect: Dialect | None = None
    version_id: UUID | None = None
    execute_query: bool = True
    decision_model: str | None = None
    channel: str = "studio"
    sample: bool = False


class ProvenanceItem(BaseModel):
    id: str
    execution_mode: str
    end_tenant_id: str | None
    channel: str
    question: str
    decision_model: str | None
    scoped_sql_hash: str | None
    rls_claims: dict[str, Any]
    execution_ms: int | None
    status: str
    created_at: str


async def _persist_provenance(
    db: AsyncSession,
    *,
    principal: Principal,
    req: AskRequest,
    response: AskResponse,
) -> None:
    """Best-effort write to ProvenanceLedger with structured warning logging on DB unavailability."""
    try:
        await set_workspace_rls_context(db, principal.workspace_id)
        await ensure_workspace(db, principal.workspace_id)
        db.add(
            ProvenanceLedger(
                id=uuid4(),
                workspace_id=principal.workspace_id,
                execution_mode=principal.execution_mode,
                workos_user_id=principal.workos_user_id,
                end_tenant_id=principal.end_tenant_id,
                end_user_id=principal.end_user_id,
                channel=req.channel,
                version_id=req.version_id,
                question=req.question,
                cache_tier=response.provenance.cache_tier,
                decision_model=response.provenance.decision_model,
                decision_scores_json=response.provenance.candidate_scores,
                generated_sql=response.generated_sql,
                scoped_sql_hash=response.provenance.scoped_sql_hash,
                rls_claims_json=response.provenance.bound_params,
                execution_ms=response.provenance.execution_ms,
                status=response.status,
            )
        )
        await db.commit()
    except (SQLAlchemyError, OSError) as exc:
        logger.warning("Skipping ProvenanceLedger write (internal Postgres unavailable): %s", exc)
        with contextlib.suppress(SQLAlchemyError, OSError):
            await db.rollback()


async def _plan_for(db: AsyncSession, principal: Principal, req: AskRequest) -> AskPlan:
    return await build_ask_plan(
        db,
        principal,
        question=req.question,
        version_id=req.version_id,
        sample=req.sample and req.version_id is None,
        dialect=req.dialect,
        decision_override=req.decision_model,
    )


@ask_router.post("/v1/ask", response_model=AskResponse)
async def ask_question(
    req: AskRequest,
    principal: CurrentPrincipal,
    db: DbSession,
) -> AskResponse:
    """Answer a natural-language question via Ontology + Decision Gate + sqlglot CTE-Shadow Guard."""
    plan = await _plan_for(db, principal, req)
    response = await run_governed_ask(
        question=req.question,
        principal=principal,
        target=plan.target,
        synthesizer=plan.synthesizer,
        dialect_override=plan.dialect,
        execute_query=req.execute_query,
        decision_model_override=req.decision_model,
        decision_engine=plan.decision_engine,
        reranker=plan.reranker,
    )

    await _persist_provenance(db, principal=principal, req=req, response=response)
    return response


@ask_router.post("/v1/ask/stream")
async def ask_question_stream(
    req: AskRequest,
    principal: CurrentPrincipal,
    db: DbSession,
) -> StreamingResponse:
    """SSE stream emitting progressive tool traces, text deltas, and final AskResponse."""
    plan = await _plan_for(db, principal, req)

    async def _on_complete(final_resp: AskResponse) -> None:
        async with AsyncSessionLocal() as audit_session:
            await _persist_provenance(
                audit_session,
                principal=principal,
                req=req,
                response=final_resp,
            )

    return StreamingResponse(
        stream_governed_ask(
            question=req.question,
            principal=principal,
            target=plan.target,
            synthesizer=plan.synthesizer,
            dialect_override=plan.dialect,
            execute_query=req.execute_query,
            decision_model_override=req.decision_model,
            decision_engine=plan.decision_engine,
            reranker=plan.reranker,
            on_complete=_on_complete,
        ),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )


@ask_router.get("/v1/provenance", response_model=list[ProvenanceItem])
async def list_provenance(
    principal: CurrentPrincipal,
    db: DbSession,
    limit: int = Query(default=25, ge=1, le=100),
    source_id: UUID | None = None,
) -> list[ProvenanceItem]:
    """Return recent Provenance Ledger entries (scoped to workspace and B2B2B end-tenant)."""
    try:
        await set_workspace_rls_context(db, principal.workspace_id)
        stmt = select(ProvenanceLedger).where(
            ProvenanceLedger.workspace_id == principal.workspace_id
        )
        if principal.execution_mode == "b2b2b" and principal.end_tenant_id:
            stmt = stmt.where(ProvenanceLedger.end_tenant_id == principal.end_tenant_id)
        if source_id is not None:
            versions = select(OntologyVersion.id).where(
                OntologyVersion.data_source_id == source_id,
                OntologyVersion.workspace_id == principal.workspace_id,
            )
            stmt = stmt.where(
                ProvenanceLedger.version_id.in_(versions),
                ProvenanceLedger.execution_mode == "b2b2b",
            )
        stmt = stmt.order_by(ProvenanceLedger.created_at.desc()).limit(limit)
        rows = list((await db.scalars(stmt)).all())
    except (SQLAlchemyError, OSError) as exc:
        logger.warning("ProvenanceLedger query failed (internal Postgres unavailable): %s", type(exc).__name__)
        if source_id is not None:
            raise HTTPException(status_code=503, detail="Source activity is unavailable.") from exc
        return []

    return [
        ProvenanceItem(
            id=str(r.id),
            execution_mode=r.execution_mode,
            end_tenant_id=r.end_tenant_id,
            channel=r.channel,
            question=r.question,
            decision_model=r.decision_model,
            scoped_sql_hash=r.scoped_sql_hash,
            rls_claims=r.rls_claims_json,
            execution_ms=r.execution_ms,
            status=r.status,
            created_at=r.created_at.isoformat(),
        )
        for r in rows
    ]
