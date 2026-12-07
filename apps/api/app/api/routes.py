from typing import Any
from uuid import UUID

from fastapi import APIRouter, HTTPException, status
from pydantic import BaseModel, Field

from app.api.ask_targets import resolve_version_target
from app.auth.security import (
    CurrentPrincipal,
    EmbedTokenRequest,
    EmbedTokenResponse,
    InternalPrincipal,
    Principal,
    mint_embed_token,
)
from app.config import get_settings
from app.db.session import DbSession
from app.ontology.demo_airline import get_demo_airline_ontology, get_demo_airline_policy
from app.sql_engine.guard import (
    Dialect,
    GuardedSqlResult,
    SqlGuardError,
    TenantPolicySpec,
    guard_and_rewrite_sql,
)
from app.types import DemoOntologyPayload, ExecutionMode

__all__ = ["GuardPreviewRequest", "HealthResponse", "get_demo_airline_policy", "router"]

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


@router.post("/v1/embed/tokens", response_model=EmbedTokenResponse)
async def create_embed_token(
    req: EmbedTokenRequest,
    principal: InternalPrincipal,
) -> EmbedTokenResponse:
    """Server-to-server endpoint for B2B workspaces to mint scoped B2B2B End-Tenant JWTs."""
    return mint_embed_token(workspace_id=principal.workspace_id, req=req)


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
