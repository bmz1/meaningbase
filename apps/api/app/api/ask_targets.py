"""Resolve what an ask or chat request runs against: version target, models, and synthesizer."""

from __future__ import annotations

import logging
from dataclasses import dataclass
from uuid import UUID

from fastapi import HTTPException, status
from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.security import Principal
from app.config import get_settings
from app.db.models import DataSource, OntologyVersion, TenantIsolationPolicy
from app.db.session import set_workspace_rls_context
from app.llm.decisions import DecisionEngine, GeminiDecisionProvider
from app.llm.embeddings import EmbeddingClient
from app.llm.providers import GoogleLlmProvider, LlmClient
from app.llm.reranking import OpenRouterReranker
from app.llm.workspace_models import get_workspace_models
from app.ontology.service import build_connector, build_tenant_policy_spec
from app.sql_engine.ask_target import AskTarget, fixed_ask_target
from app.sql_engine.demo_target import (
    DEMO_VERSION_KEY,
    SAMPLE_VERSION_KEY,
    build_demo_ask_target,
    build_demo_synthesizer,
)
from app.sql_engine.guard import Dialect, TenantPolicySpec
from app.sql_engine.retriever import retrieve_ontology_context_from_db
from app.sql_engine.synthesis import LlmSqlSynthesizer, SqlSynthesizer

__all__ = ["AskPlan", "build_ask_plan", "resolve_version_target"]

logger = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class AskPlan:
    target: AskTarget
    synthesizer: SqlSynthesizer
    generation: LlmClient
    decision_engine: DecisionEngine | None
    reranker: OpenRouterReranker | None
    dialect: Dialect | None
    version_id: UUID | None
    source_label: str


async def resolve_version_target(
    db: AsyncSession,
    principal: Principal,
    version_id: UUID,
    *,
    question: str | None,
    embedding_client: EmbeddingClient | None,
) -> tuple[AskTarget, Dialect, str]:
    """Load the persisted ontology, policy, and connector for an explicit `version_id`.

    Never falls back to the bundled sample: a missing version is 404, a broken store is 503.
    """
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
            db,
            version.id,
            execution_mode=principal.execution_mode,
            source_id=source.id,
            question=question,
            embedding_client=embedding_client,
        )
    except (SQLAlchemyError, OSError, ValueError) as exc:
        logger.warning(
            "Failed to assemble context for ontology version %s (%s)", version_id, type(exc).__name__
        )
        raise HTTPException(
            status_code=503, detail="Failed to load the model and its data source."
        ) from exc

    target = fixed_ask_target(
        context=context, version_key=f"v-{version_id}", policy=policy, connector=connector
    )
    return target, dialect, source.name


async def _workspace_model_clients(
    db: AsyncSession, workspace_id: UUID, decision_override: str | None
) -> tuple[LlmClient, DecisionEngine | None, OpenRouterReranker | None]:
    models = await get_workspace_models(db, workspace_id)
    generation = LlmClient("sql_gen", override_slug=models.generation_model)
    decision = None
    if models.decision_model is not None and decision_override is None:
        decision = DecisionEngine(model=models.decision_model, provider="openrouter")
        if not decision.is_configured:
            raise HTTPException(
                status_code=503, detail="The workspace decision model needs an OpenRouter API key."
            )
    reranker = (
        OpenRouterReranker(models.rerank_model, get_settings().openrouter_api_key.get_secret_value())
        if models.rerank_model
        else None
    )
    return generation, decision, reranker


async def build_ask_plan(
    db: AsyncSession,
    principal: Principal,
    *,
    question: str | None,
    version_id: UUID | None,
    sample: bool,
    dialect: Dialect | None,
    decision_override: str | None,
) -> AskPlan:
    """Bind a request to a published model, or to the bundled sample when no version is given."""
    if version_id is not None:
        target, source_dialect, source_name = await resolve_version_target(
            db, principal, version_id, question=question, embedding_client=EmbeddingClient()
        )
        generation, decision, reranker = await _workspace_model_clients(
            db, principal.workspace_id, decision_override
        )
        return AskPlan(
            target=target,
            synthesizer=LlmSqlSynthesizer(generation),
            generation=generation,
            decision_engine=decision,
            reranker=reranker,
            dialect=source_dialect,
            version_id=version_id,
            source_label=source_name,
        )

    if sample:
        # The sample button always runs offline fixtures so it works without any provider key.
        generation = LlmClient("sql_gen", provider_client=GoogleLlmProvider(""))
        decision: DecisionEngine | None = DecisionEngine(provider_client=GeminiDecisionProvider(""))
        version_key = SAMPLE_VERSION_KEY
    else:
        generation = LlmClient("sql_gen")
        decision = None
        version_key = DEMO_VERSION_KEY
    return AskPlan(
        target=build_demo_ask_target(principal.execution_mode, version_key=version_key),
        synthesizer=build_demo_synthesizer(generation),
        generation=generation,
        decision_engine=decision,
        reranker=None,
        dialect=dialect,
        version_id=None,
        source_label="Sample airline data",
    )
