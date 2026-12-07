"""Operator-only customer preview: list a source's customers and mint a short-lived preview token."""

from __future__ import annotations

import logging
from uuid import UUID

import psycopg
from clickhouse_connect.driver.exceptions import ClickHouseError
from fastapi import APIRouter, HTTPException, status
from pydantic import BaseModel, Field
from sqlalchemy import select

from app.auth.security import EmbedTokenRequest, InternalPrincipal, mint_embed_token
from app.config import get_settings
from app.db.models import DataSource, PhysicalTable, TenantIsolationPolicy
from app.db.session import DbSession, set_workspace_rls_context
from app.ontology.service import build_connector, build_tenant_policy_spec
from app.sql_engine.customer_preview import (
    MAX_CUSTOMER_ID_LENGTH,
    CustomerPreviewUnavailableError,
    customer_key,
    customer_listing_sql,
    preview_claims,
)
from app.sql_engine.guard import Dialect, TenantPolicySpec

__all__ = [
    "CustomerListResponse",
    "CustomerPreviewRequest",
    "CustomerPreviewResponse",
    "customer_preview_router",
]

logger = logging.getLogger(__name__)

customer_preview_router = APIRouter()

PREVIEW_TOKEN_TTL_SECONDS = 900


class CustomerSummary(BaseModel):
    id: str
    rows: int


class CustomerListResponse(BaseModel):
    table: str
    column: str
    customers: list[CustomerSummary]


class CustomerPreviewRequest(BaseModel):
    customer_id: str = Field(..., min_length=1, max_length=MAX_CUSTOMER_ID_LENGTH)


class CustomerPreviewResponse(BaseModel):
    token: str
    customer_id: str
    expires_in_seconds: int


async def _source_and_policy(
    db: DbSession, principal: InternalPrincipal, source_id: UUID
) -> tuple[DataSource, TenantPolicySpec]:
    await set_workspace_rls_context(db, principal.workspace_id)
    source = await db.get(DataSource, source_id)
    if not source or source.workspace_id != principal.workspace_id:
        raise HTTPException(status_code=404, detail="Data source not found.")
    policy_row = await db.scalar(
        select(TenantIsolationPolicy).where(
            TenantIsolationPolicy.data_source_id == source_id,
            TenantIsolationPolicy.workspace_id == principal.workspace_id,
        )
    )
    if policy_row is None or not policy_row.b2b2b_enabled:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Turn on customer access for this source first.",
        )
    return source, build_tenant_policy_spec(policy_row)


def _unavailable(exc: CustomerPreviewUnavailableError) -> HTTPException:
    return HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc))


@customer_preview_router.get(
    "/v1/sources/{source_id}/customers", response_model=CustomerListResponse
)
async def list_customers(
    source_id: UUID, principal: InternalPrincipal, db: DbSession
) -> CustomerListResponse:
    """The customers found in the source's customer column, most rows first."""
    source, policy = await _source_and_policy(db, principal, source_id)
    try:
        key = customer_key(policy)
    except CustomerPreviewUnavailableError as exc:
        raise _unavailable(exc) from exc

    schema = await db.scalar(
        select(PhysicalTable.schema_name).where(
            PhysicalTable.data_source_id == source_id,
            PhysicalTable.table_name == key.table,
        )
    )
    dialect: Dialect = "clickhouse" if source.dialect == "clickhouse" else "postgres"
    sql = customer_listing_sql(key, schema=schema, dialect=dialect)
    try:
        _, rows = await build_connector(source).execute_readonly(
            sql, {}, timeout_seconds=get_settings().query_timeout_seconds
        )
    except (psycopg.Error, ClickHouseError, OSError, TimeoutError) as exc:
        logger.warning("Customer listing failed for source %s: %s", source_id, type(exc).__name__)
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="Could not read customers from this source.",
        ) from exc
    return CustomerListResponse(
        table=key.table,
        column=key.column,
        customers=[
            CustomerSummary(id=str(row["customer_id"]), rows=int(row["row_count"])) for row in rows
        ],
    )


@customer_preview_router.post(
    "/v1/sources/{source_id}/customer-preview", response_model=CustomerPreviewResponse
)
async def start_customer_preview(
    source_id: UUID,
    req: CustomerPreviewRequest,
    principal: InternalPrincipal,
    db: DbSession,
) -> CustomerPreviewResponse:
    """Mint a short-lived customer token so an operator sees exactly what that customer sees."""
    _, policy = await _source_and_policy(db, principal, source_id)
    try:
        claims = preview_claims(policy, req.customer_id)
    except CustomerPreviewUnavailableError as exc:
        raise _unavailable(exc) from exc
    customer_id = req.customer_id.strip()
    minted = mint_embed_token(
        workspace_id=principal.workspace_id,
        req=EmbedTokenRequest(
            end_tenant_id=customer_id,
            end_user_id=f"preview:{principal.workos_user_id or 'operator'}",
            claims=claims,
            ttl_seconds=PREVIEW_TOKEN_TTL_SECONDS,
        ),
    )
    logger.info(
        "Customer preview started for source %s as %s by %s",
        source_id,
        customer_id,
        principal.workos_user_id or "operator",
    )
    return CustomerPreviewResponse(
        token=minted.token,
        customer_id=customer_id,
        expires_in_seconds=PREVIEW_TOKEN_TTL_SECONDS,
    )
