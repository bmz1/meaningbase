"""REST API for Governed Natural-Language Ask (Internal + B2B2B) & Provenance Ledger."""

from __future__ import annotations

import contextlib
import logging
from typing import Any
from uuid import UUID, uuid4

from fastapi import APIRouter, HTTPException, Query, status
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.security import CurrentPrincipal, Principal
from app.config import get_settings
from app.connectors.base import DatabaseConnector
from app.db.models import DataSource, OntologyVersion, ProvenanceLedger, TenantIsolationPolicy
from app.db.session import AsyncSessionLocal, DbSession, set_workspace_rls_context
from app.llm.decisions import DecisionEngine, GeminiDecisionProvider
from app.llm.providers import GoogleLlmProvider, LlmClient
from app.llm.reranking import OpenRouterReranker
from app.llm.workspace_models import get_workspace_models
from app.ontology.service import build_connector, build_tenant_policy_spec, ensure_workspace
from app.sql_engine.ask_pipeline import AskResponse, run_governed_ask, stream_governed_ask
from app.sql_engine.guard import Dialect, TenantPolicySpec
from app.sql_engine.retriever import RetrievedOntologyContext, retrieve_ontology_context_from_db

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


async def _resolve_version_context(
    db: AsyncSession,
    principal: Principal,
    version_id: UUID,
) -> tuple[RetrievedOntologyContext, TenantPolicySpec, DatabaseConnector, Dialect]:
    """Load persisted ontology context, policy, and target connector for an explicit version_id."""
    try:
        await set_workspace_rls_context(db, principal.workspace_id)
        version = await db.get(OntologyVersion, version_id)
    except (SQLAlchemyError, OSError) as exc:
        logger.warning("Database error loading ontology version %s: %s", version_id, exc)
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Internal ontology store unavailable; cannot resolve requested version_id.",
        ) from exc

    if version is None or version.workspace_id != principal.workspace_id:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Ontology version '{version_id}' not found.",
        )

    if principal.execution_mode == "b2b2b" and version.status != "published":
        raise HTTPException(status_code=404, detail="Published model not found.")

    try:
        source = await db.get(DataSource, version.data_source_id)
        if source is None or source.workspace_id != principal.workspace_id:
            raise HTTPException(status_code=503, detail="The model's data source is unavailable.")
        dialect: Dialect = "clickhouse" if source.dialect == "clickhouse" else "postgres"
        connector = build_connector(source)
        policy = TenantPolicySpec()
        if principal.execution_mode == "b2b2b":
            policy_row = await db.scalar(
                select(TenantIsolationPolicy).where(
                    TenantIsolationPolicy.data_source_id == version.data_source_id,
                    TenantIsolationPolicy.workspace_id == principal.workspace_id,
                )
            )
            if not policy_row or not policy_row.b2b2b_enabled or not policy_row.table_rules_json:
                raise HTTPException(status_code=403, detail="Customer access is disabled.")
            policy = build_tenant_policy_spec(policy_row)
        context = await retrieve_ontology_context_from_db(
            db, version.id, execution_mode=principal.execution_mode, source_id=source.id
        )
    except (SQLAlchemyError, OSError, ValueError) as exc:
        logger.warning("Failed to assemble context for ontology version %s (%s)", version_id, type(exc).__name__)
        raise HTTPException(status_code=503, detail="Failed to load the model and its data source.") from exc

    return context, policy, connector, dialect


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


async def _get_model_clients(
    db: AsyncSession, workspace_id: UUID, decision_override: str | None
) -> tuple[LlmClient, DecisionEngine | None, OpenRouterReranker | None]:
    models = await get_workspace_models(db, workspace_id)
    generation = LlmClient("sql_gen", override_slug=models.generation_model)
    decision = None
    if models.decision_model is not None and decision_override is None:
        decision = DecisionEngine(model=models.decision_model, provider="openrouter")
        if not decision.is_configured:
            raise HTTPException(status_code=503, detail="The workspace decision model needs an OpenRouter API key.")
    reranker = (
        OpenRouterReranker(models.rerank_model, get_settings().openrouter_api_key.get_secret_value())
        if models.rerank_model else None
    )
    return generation, decision, reranker


@ask_router.post("/v1/ask", response_model=AskResponse)
async def ask_question(
    req: AskRequest,
    principal: CurrentPrincipal,
    db: DbSession,
) -> AskResponse:
    """Answer a natural-language question via Ontology + Decision Gate + sqlglot CTE-Shadow Guard."""
    onto_ctx = None
    policy_override = None
    connector = None
    sample = req.sample and req.version_id is None
    version_key = "sample-airline-v1" if sample else "demo-v1"
    dialect = req.dialect
    llm_client = LlmClient("sql_gen", provider_client=GoogleLlmProvider("")) if sample else None
    decision = DecisionEngine(provider_client=GeminiDecisionProvider("")) if sample else None
    reranker = None

    if req.version_id is not None:
        onto_ctx, policy_override, connector, dialect = await _resolve_version_context(
            db, principal, req.version_id
        )
        llm_client, decision, reranker = await _get_model_clients(db, principal.workspace_id, req.decision_model)
        version_key = f"v-{req.version_id}"

    response = await run_governed_ask(
        question=req.question,
        principal=principal,
        dialect_override=dialect,
        execute_query=req.execute_query,
        context=onto_ctx,
        policy_override=policy_override,
        decision_model_override=req.decision_model,
        ontology_version_key=version_key,
        connector=connector,
        llm_client=llm_client,
        decision_engine=decision,
        reranker=reranker,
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
    onto_ctx = None
    policy_override = None
    connector = None
    sample = req.sample and req.version_id is None
    version_key = "sample-airline-v1" if sample else "demo-v1"
    dialect = req.dialect
    llm_client = LlmClient("sql_gen", provider_client=GoogleLlmProvider("")) if sample else None
    decision = DecisionEngine(provider_client=GeminiDecisionProvider("")) if sample else None
    reranker = None

    if req.version_id is not None:
        onto_ctx, policy_override, connector, dialect = await _resolve_version_context(
            db, principal, req.version_id
        )
        llm_client, decision, reranker = await _get_model_clients(db, principal.workspace_id, req.decision_model)
        version_key = f"v-{req.version_id}"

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
            dialect_override=dialect,
            execute_query=req.execute_query,
            context=onto_ctx,
            policy_override=policy_override,
            decision_model_override=req.decision_model,
            ontology_version_key=version_key,
            connector=connector,
            llm_client=llm_client,
            decision_engine=decision,
            reranker=reranker,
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
