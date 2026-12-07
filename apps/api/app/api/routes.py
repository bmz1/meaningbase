from typing import Annotated, Any
from uuid import UUID

from fastapi import APIRouter, HTTPException, Query, status
from pydantic import BaseModel, Field
from sqlalchemy import func, select

from app.api.ask_targets import resolve_version_target
from app.auth.security import (
    CurrentPrincipal,
    EmbedTokenRequest,
    EmbedTokenResponse,
    InternalPrincipal,
    Principal,
    mint_embed_token,
    require_channel,
)
from app.config import get_settings
from app.db.models import (
    Concept,
    DataSource,
    GoldenQuery,
    OntologyVersion,
    TenantIsolationPolicy,
)
from app.db.session import DbSession, set_workspace_rls_context
from app.ontology.demo_airline import get_demo_airline_ontology, get_demo_airline_policy
from app.sql_engine.guard import (
    Dialect,
    GuardedSqlResult,
    SqlGuardError,
    TenantPolicySpec,
    guard_and_rewrite_sql,
)
from app.types import DemoOntologyPayload, ExecutionMode

__all__ = [
    "EmbedContextResponse",
    "GuardPreviewRequest",
    "HealthResponse",
    "get_demo_airline_policy",
    "router",
]

router = APIRouter()


class HealthResponse(BaseModel):
    status: str
    service: str
    decision_model: str
    embedding_model: str
    embedding_dimensions: int
    workos_configured: bool


class GuardPreviewRequest(BaseModel):
    sql: str
    dialect: Dialect = "postgres"
    execution_mode: ExecutionMode = "b2b2b"
    claims: dict[str, Any] = Field(default_factory=lambda: {"airline_org_id": "skyline_air"})
    policy: TenantPolicySpec | None = None
    version_id: UUID | None = None


@router.get("/health", response_model=HealthResponse)
async def health() -> HealthResponse:
    settings = get_settings()
    return HealthResponse(
        status="ok",
        service=settings.app_name,
        decision_model=settings.decision_model,
        embedding_model=settings.embedding_model,
        embedding_dimensions=settings.embedding_dimensions,
        workos_configured=bool(
            settings.workos_api_key.get_secret_value() and settings.workos_client_id
        ),
    )


@router.get("/v1/me", response_model=Principal)
async def whoami(principal: CurrentPrincipal) -> Principal:
    return principal


class EmbedContextResponse(BaseModel):
    """B2B2B-safe bootstrap metadata for the frameless `/embed` surface."""

    end_tenant_id: str
    end_user_id: str | None = None
    version_id: str | None = None
    version_num: int | None = None
    source_name: str
    dialect: Dialect | None = None
    starter_questions: list[str] = Field(default_factory=list)
    concepts_count: int = 0


@router.post("/v1/embed/tokens", response_model=EmbedTokenResponse)
async def create_embed_token(
    req: EmbedTokenRequest,
    principal: InternalPrincipal,
) -> EmbedTokenResponse:
    """Server-to-server endpoint for B2B workspaces to mint scoped B2B2B End-Tenant JWTs."""
    return mint_embed_token(workspace_id=principal.workspace_id, req=req)


@router.get("/v1/embed/context", response_model=EmbedContextResponse)
async def get_embed_context(
    principal: CurrentPrincipal,
    db: DbSession,
    version_id: Annotated[UUID | None, Query()] = None,
) -> EmbedContextResponse:
    """Return strictly tenant-safe metadata & verified B2B2B starter questions for `/embed`."""
    if principal.execution_mode != "b2b2b" or not principal.end_tenant_id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="A scoped customer embed token is required.",
        )
    require_channel(principal, "embed_ui")

    if version_id is None:
        demo = get_demo_airline_ontology(
            execution_mode="b2b2b", end_tenant_id=principal.end_tenant_id
        )
        return EmbedContextResponse(
            end_tenant_id=principal.end_tenant_id,
            end_user_id=principal.end_user_id,
            version_id=None,
            version_num=None,
            source_name="Sample Airline Data",
            dialect="postgres",
            starter_questions=[
                "What are our average flight delay minutes by delay reason?",
                "Compare our total bookings count and average fare by cabin class",
                "Which of our first class bookings have at-risk connections?",
            ],
            concepts_count=len(demo["concepts"]),
        )

    await set_workspace_rls_context(db, principal.workspace_id)
    version = await db.get(OntologyVersion, version_id)
    if (
        version is None
        or version.workspace_id != principal.workspace_id
        or version.status != "published"
    ):
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Published ontology version not found.",
        )

    source = await db.get(DataSource, version.data_source_id)
    if source is None or source.workspace_id != principal.workspace_id:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Data source not found.",
        )

    policy_row = await db.scalar(
        select(TenantIsolationPolicy).where(
            TenantIsolationPolicy.data_source_id == source.id,
            TenantIsolationPolicy.workspace_id == principal.workspace_id,
        )
    )
    if policy_row is None or not policy_row.b2b2b_enabled:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Customer access is not enabled for this data source.",
        )

    starter_rows = (
        await db.scalars(
            select(GoldenQuery.question)
            .where(
                GoldenQuery.version_id == version.id,
                GoldenQuery.workspace_id == principal.workspace_id,
                GoldenQuery.execution_mode == "b2b2b",
            )
            .limit(6)
        )
    ).all()

    concepts_count = (
        await db.scalar(
            select(func.count())
            .select_from(Concept)
            .where(
                Concept.version_id == version.id,
                Concept.workspace_id == principal.workspace_id,
                Concept.audience == "b2b2b_exposed",
            )
        )
        or 0
    )

    dialect: Dialect = "clickhouse" if source.dialect == "clickhouse" else "postgres"
    return EmbedContextResponse(
        end_tenant_id=principal.end_tenant_id,
        end_user_id=principal.end_user_id,
        version_id=str(version.id),
        version_num=version.version_num,
        source_name=source.name,
        dialect=dialect,
        starter_questions=list(starter_rows),
        concepts_count=int(concepts_count),
    )


@router.post("/v1/guard/preview", response_model=GuardedSqlResult)
async def preview_sql_guard(
    req: GuardPreviewRequest,
    principal: CurrentPrincipal,
    db: DbSession,
) -> GuardedSqlResult:
    """Preview how sqlglot CTE-Shadowing guards SQL for Postgres/ClickHouse in Internal or B2B2B mode."""
    # If caller is already authenticated as a B2B2B end-tenant, force their verified claims!
    effective_mode = (
        principal.execution_mode if principal.execution_mode == "b2b2b" else req.execution_mode
    )
    effective_claims = principal.claims if principal.execution_mode == "b2b2b" else req.claims
    dialect = req.dialect
    catalog = None
    if req.version_id is not None:
        if principal.execution_mode != "b2b2b":
            raise HTTPException(status_code=403, detail="A customer embed token is required.")
        target, dialect, _ = await resolve_version_target(
            db, principal, req.version_id, question=None, embedding_client=None
        )
        policy = target.policy_for(dialect)
        catalog = target.context.source_catalog
    else:
        policy = req.policy or get_demo_airline_policy(dialect)

    try:
        return guard_and_rewrite_sql(
            req.sql,
            dialect=dialect,
            execution_mode=effective_mode,
            policy=policy,
            claims=effective_claims,
            source_catalog=catalog,
        )
    except SqlGuardError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc


@router.get("/v1/ontology/demo")
async def get_demo_ontology(principal: CurrentPrincipal) -> DemoOntologyPayload:
    """Return the whiteboard airline ontology (audience-filtered for Internal vs B2B2B)."""
    return get_demo_airline_ontology(
        execution_mode=principal.execution_mode,
        end_tenant_id=principal.end_tenant_id,
    )
