"""REST APIs for Data Sources, Live Profiling, Auto-Ontology Drafting, Publishing, and Ossie YAML."""

from __future__ import annotations

import asyncio
import json
import logging
from typing import Any
from uuid import UUID

import httpx
import psycopg
import yaml
from clickhouse_connect.driver.exceptions import ClickHouseError
from fastapi import APIRouter, HTTPException, Response, status
from pydantic import BaseModel, Field, ValidationError
from pydantic_ai.exceptions import ModelRequestTimeout, ModelTimeoutError
from sqlalchemy import func, select
from sqlalchemy.exc import SQLAlchemyError

from app.auth.crypto import encrypt_secret
from app.auth.security import CurrentPrincipal, InternalPrincipal
from app.config import get_settings
from app.connectors.postgres import PostgresConnector
from app.db.models import (
    BusinessRule,
    Concept,
    DataSource,
    OntologyVersion,
    PhysicalTable,
    Relationship,
    SqlAttribute,
    TenantIsolationPolicy,
    Term,
)
from app.db.session import DbSession, set_workspace_rls_context
from app.exceptions import ExternalServiceError, ValidationDomainError
from app.llm.workspace_models import get_workspace_model
from app.ontology.health import OntologyHealthReport, check_version_health
from app.ontology.service import (
    build_clickhouse_connector,
    build_connector,
    build_ossie_yaml_from_version,
    create_data_source,
    import_ossie_yaml_for_source,
    persist_schema_profile,
    publish_ontology_version,
    run_auto_draft_pipeline,
)
from app.sql_engine.cache import semantic_cache
from app.sql_engine.guard import TenantPolicySpec
from app.types import Dialect

__all__ = [
    "AutoDraftRequest",
    "CreateSourceRequest",
    "ImportOssieRequest",
    "UpdateSourceRequest",
    "UpdateTenantPolicyRequest",
    "sources_router",
]

logger = logging.getLogger(__name__)

sources_router = APIRouter(tags=["sources-and-ontology"])


class CreateSourceRequest(BaseModel):
    name: str = Field(..., min_length=1, max_length=160)
    dialect: Dialect
    dsn: str | None = None
    clickhouse_config: dict[str, Any] | None = None
    use_local_sample: bool = False
    schemas: list[str] = Field(default_factory=list, max_length=200)


class AutoDraftRequest(BaseModel):
    force_heuristic: bool = False
    model_override: str | None = None


class ImportOssieRequest(BaseModel):
    yaml_content: str = Field(..., min_length=10)


class UpdateTenantPolicyRequest(BaseModel):
    b2b2b_enabled: bool = True
    policy: TenantPolicySpec


@sources_router.get("/v1/sources")
async def list_sources(
    principal: InternalPrincipal,
    db: DbSession,
) -> list[dict[str, Any]]:
    await set_workspace_rls_context(db, principal.workspace_id)

    sources = list(
        (
            await db.scalars(
                select(DataSource)
                .where(DataSource.workspace_id == principal.workspace_id)
                .order_by(DataSource.created_at.desc())
            )
        ).all()
    )
    if not sources:
        return []

    source_ids = [s.id for s in sources]

    # Batched metadata lookups (4 constant queries instead of 3*N queries)
    count_rows = (
        await db.execute(
            select(PhysicalTable.data_source_id, func.count(PhysicalTable.id))
            .where(PhysicalTable.data_source_id.in_(source_ids))
            .group_by(PhysicalTable.data_source_id)
        )
    ).all()
    table_counts = {sid: int(cnt) for sid, cnt in count_rows}

    versions = list(
        (
            await db.scalars(
                select(OntologyVersion)
                .where(OntologyVersion.data_source_id.in_(source_ids))
                .order_by(OntologyVersion.data_source_id, OntologyVersion.version_num.desc())
            )
        ).all()
    )
    latest_ver_by_source: dict[UUID, OntologyVersion] = {}
    published_ver_by_source: dict[UUID, OntologyVersion] = {}
    for ver in versions:
        latest_ver_by_source.setdefault(ver.data_source_id, ver)
        if ver.status == "published":
            published_ver_by_source.setdefault(ver.data_source_id, ver)

    policies = list(
        (
            await db.scalars(
                select(TenantIsolationPolicy).where(
                    TenantIsolationPolicy.data_source_id.in_(source_ids)
                )
            )
        ).all()
    )
    policy_by_source = {p.data_source_id: p for p in policies}

    items: list[dict[str, Any]] = []
    for s in sources:
        latest_ver = latest_ver_by_source.get(s.id)
        published_ver = published_ver_by_source.get(s.id)
        policy = policy_by_source.get(s.id)
        items.append(
            {
                "id": str(s.id),
                "name": s.name,
                "dialect": s.dialect,
                "schema_hash": s.schema_hash,
                "last_profiled_at": s.last_profiled_at.isoformat() if s.last_profiled_at else None,
                "table_count": table_counts.get(s.id, 0),
                "b2b2b_enabled": bool(policy.b2b2b_enabled) if policy else False,
                "published_version": _version_summary(published_ver),
                "latest_version": _version_summary(latest_ver),
            }
        )
    return items


def _version_summary(version: OntologyVersion | None) -> dict[str, str | int] | None:
    if version is None:
        return None
    return {"id": str(version.id), "version_num": version.version_num, "status": version.status}


def _source_credentials(req: CreateSourceRequest) -> str | dict[str, Any]:
    settings = get_settings()
    if req.use_local_sample:
        if req.dialect == "postgres":
            secret: str | dict[str, Any] = settings.sample_postgres_dsn
        else:
            secret = {
                "host": settings.sample_clickhouse_host,
                "port": settings.sample_clickhouse_port,
                "username": settings.sample_clickhouse_user,
                "password": settings.sample_clickhouse_password.get_secret_value(),
                "database": settings.sample_clickhouse_database,
            }
    elif req.dialect == "postgres":
        if not req.dsn:
            raise HTTPException(status_code=400, detail="PostgreSQL source requires `dsn`.")
        secret = req.dsn
    else:
        if not req.clickhouse_config:
            raise HTTPException(
                status_code=400, detail="ClickHouse source requires `clickhouse_config`."
            )
        secret = req.clickhouse_config

    return secret


@sources_router.post("/v1/sources/test-connection")
async def test_source_connection(
    req: CreateSourceRequest, principal: InternalPrincipal
) -> list[str]:
    secret = _source_credentials(req)
    connector = (
        PostgresConnector(dsn=secret)
        if isinstance(secret, str)
        else build_clickhouse_connector(secret)
    )
    try:
        return await connector.list_schemas()
    except (psycopg.Error, ClickHouseError, OSError, ValueError) as exc:
        logger.warning("Connection test failed for %s (%s)", req.dialect, type(exc).__name__)
        raise HTTPException(
            status_code=502,
            detail="Could not connect. Check the database address, credentials, and permissions.",
        ) from exc


@sources_router.post("/v1/sources", status_code=status.HTTP_201_CREATED)
async def register_source(
    req: CreateSourceRequest,
    principal: InternalPrincipal,
    db: DbSession,
) -> dict[str, Any]:
    await set_workspace_rls_context(db, principal.workspace_id)
    secret = _source_credentials(req)

    source = await create_data_source(
        db,
        workspace_id=principal.workspace_id,
        name=req.name,
        dialect=req.dialect,
        dsn_or_config=secret,
        connection_opts={"schemas": req.schemas} if req.schemas else None,
    )
    return {
        "id": str(source.id),
        "name": source.name,
        "dialect": source.dialect,
        "created_at": source.created_at.isoformat(),
    }


class UpdateSourceRequest(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=160)
    dsn: str | None = None
    clickhouse_config: dict[str, Any] | None = None
    schemas: list[str] | None = None


@sources_router.patch("/v1/sources/{source_id}")
async def update_source(
    source_id: UUID,
    req: UpdateSourceRequest,
    principal: InternalPrincipal,
    db: DbSession,
) -> dict[str, Any]:
    await set_workspace_rls_context(db, principal.workspace_id)
    source = await db.get(DataSource, source_id)
    if not source or source.workspace_id != principal.workspace_id:
        raise HTTPException(status_code=404, detail="Data source not found.")
    if req.name is not None:
        source.name = req.name
    if req.schemas is not None:
        opts = dict(source.connection_opts_json or {})
        opts["schemas"] = req.schemas
        source.connection_opts_json = opts
    if req.dsn is not None and source.dialect == "postgres":
        source.encrypted_dsn = encrypt_secret(req.dsn)
    elif req.clickhouse_config is not None and source.dialect == "clickhouse":
        source.encrypted_dsn = encrypt_secret(json.dumps(req.clickhouse_config))
    await db.commit()
    await semantic_cache.invalidate_workspace(principal.workspace_id)
    return {
        "id": str(source.id),
        "name": source.name,
        "dialect": source.dialect,
        "created_at": source.created_at.isoformat(),
    }


@sources_router.delete("/v1/sources/{source_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_source(
    source_id: UUID,
    principal: InternalPrincipal,
    db: DbSession,
) -> None:
    await set_workspace_rls_context(db, principal.workspace_id)
    source = await db.get(DataSource, source_id)
    if not source or source.workspace_id != principal.workspace_id:
        raise HTTPException(status_code=404, detail="Data source not found.")
    await db.delete(source)
    await db.commit()
    await semantic_cache.invalidate_workspace(principal.workspace_id)


@sources_router.post("/v1/sources/{source_id}/profile")
async def profile_source(
    source_id: UUID,
    principal: InternalPrincipal,
    db: DbSession,
) -> dict[str, Any]:
    await set_workspace_rls_context(db, principal.workspace_id)

    source = await db.get(DataSource, source_id)
    if not source or source.workspace_id != principal.workspace_id:
        raise HTTPException(status_code=404, detail="Data source not found.")

    try:
        connector = build_connector(source)
        profile = await connector.profile_schema()
        policy, audiences = await persist_schema_profile(db, source, profile)
    except (psycopg.Error, ClickHouseError, SQLAlchemyError, OSError, ValueError) as exc:
        logger.exception("Schema profiling failed for source %s (%s)", source.id, source.dialect)
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=f"Schema profiling failed for {source.dialect} ({type(exc).__name__}).",
        ) from exc

    return {
        "source_id": str(source.id),
        "dialect": source.dialect,
        "schema_hash": profile.schema_hash,
        "tables_profiled": len(profile.tables),
        "query_samples_mined": len(profile.query_samples),
        "proposed_tenant_policy": policy.model_dump(mode="json"),
        "table_audiences": audiences,
        "tables": [t.model_dump(mode="json") for t in profile.tables],
    }


@sources_router.get("/v1/sources/{source_id}/tenant-policy")
async def get_tenant_policy(
    source_id: UUID,
    principal: InternalPrincipal,
    db: DbSession,
) -> dict[str, Any]:
    await set_workspace_rls_context(db, principal.workspace_id)

    policy = await db.scalar(
        select(TenantIsolationPolicy).where(
            TenantIsolationPolicy.data_source_id == source_id,
            TenantIsolationPolicy.workspace_id == principal.workspace_id,
        )
    )
    if not policy:
        raise HTTPException(status_code=404, detail="Tenant isolation policy not found.")
    return {
        "data_source_id": str(source_id),
        "b2b2b_enabled": policy.b2b2b_enabled,
        "strategy": policy.strategy,
        "required_claims": policy.required_claims,
        "optional_claims": policy.optional_claims,
        "tables": policy.table_rules_json,
    }


@sources_router.put("/v1/sources/{source_id}/tenant-policy")
async def update_tenant_policy(
    source_id: UUID,
    req: UpdateTenantPolicyRequest,
    principal: InternalPrincipal,
    db: DbSession,
) -> dict[str, Any]:
    await set_workspace_rls_context(db, principal.workspace_id)

    policy = await db.scalar(
        select(TenantIsolationPolicy).where(
            TenantIsolationPolicy.data_source_id == source_id,
            TenantIsolationPolicy.workspace_id == principal.workspace_id,
        )
    )
    if not policy:
        raise HTTPException(status_code=404, detail="Tenant isolation policy not found.")

    policy.b2b2b_enabled = req.b2b2b_enabled
    policy.strategy = req.policy.strategy
    policy.required_claims = req.policy.required_claims
    policy.optional_claims = req.policy.optional_claims
    policy.table_rules_json = {
        k.lower(): v.model_dump(mode="json") for k, v in req.policy.tables.items()
    }
    await db.commit()
    return {
        "status": "updated",
        "data_source_id": str(source_id),
        "b2b2b_enabled": policy.b2b2b_enabled,
        "tables_configured": len(policy.table_rules_json),
    }


@sources_router.post("/v1/sources/{source_id}/auto-draft")
async def auto_draft_source_ontology(
    source_id: UUID,
    req: AutoDraftRequest,
    principal: InternalPrincipal,
    db: DbSession,
) -> dict[str, Any]:
    await set_workspace_rls_context(db, principal.workspace_id)

    source = await db.get(DataSource, source_id)
    if not source or source.workspace_id != principal.workspace_id:
        raise HTTPException(status_code=404, detail="Data source not found.")

    timeout = get_settings().auto_draft_timeout_seconds
    try:
        async with asyncio.timeout(timeout):
            version, draft, index_stats = await run_auto_draft_pipeline(
                db,
                source,
                force_heuristic=req.force_heuristic,
                model_override=req.model_override
                or await get_workspace_model(db, principal.workspace_id),
            )
    except (TimeoutError, httpx.TimeoutException, ModelRequestTimeout, ModelTimeoutError) as exc:
        logger.warning("Auto-draft timed out for source %s (%s)", source.id, type(exc).__name__)
        raise HTTPException(
            status_code=status.HTTP_504_GATEWAY_TIMEOUT,
            detail="Draft generation timed out. Try again, choose another generation model, or draft from the schema.",
        ) from exc
    except ExternalServiceError:
        raise
    except (
        psycopg.Error,
        ClickHouseError,
        SQLAlchemyError,
        httpx.HTTPError,
        OSError,
        ValueError,
        RuntimeError,
    ) as exc:
        logger.exception("Auto-draft ontology failed for source %s", source.id)
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=f"Auto-draft ontology failed ({type(exc).__name__}).",
        ) from exc

    return {
        "version_id": str(version.id),
        "version_num": version.version_num,
        "status": version.status,
        "draft_mode": draft.draft_mode,
        "model_used": draft.model_used,
        "counts": {
            "concepts": len(draft.concepts),
            "terms": len(draft.terms),
            "sql_attributes": len(draft.sql_attributes),
            "business_rules": len(draft.business_rules),
            "relationships": len(draft.relationships),
        },
        "indexing": index_stats,
        "ossie_yaml_url": f"/v1/ontology/versions/{version.id}/ossie.yaml",
    }


@sources_router.get("/v1/ontology/versions/{version_id}")
async def get_ontology_version(
    version_id: UUID,
    principal: CurrentPrincipal,
    db: DbSession,
) -> dict[str, Any]:
    await set_workspace_rls_context(db, principal.workspace_id)
    version = await db.get(OntologyVersion, version_id)
    if not version or version.workspace_id != principal.workspace_id:
        raise HTTPException(status_code=404, detail="Ontology version not found.")

    is_b2b2b = principal.execution_mode == "b2b2b"

    concepts = list(
        (await db.scalars(select(Concept).where(Concept.version_id == version.id))).all()
    )
    terms = list((await db.scalars(select(Term).where(Term.version_id == version.id))).all())
    attrs = list(
        (await db.scalars(select(SqlAttribute).where(SqlAttribute.version_id == version.id))).all()
    )
    rules = list(
        (await db.scalars(select(BusinessRule).where(BusinessRule.version_id == version.id))).all()
    )
    rels = list(
        (await db.scalars(select(Relationship).where(Relationship.version_id == version.id))).all()
    )

    if is_b2b2b:
        if version.status != "published":
            raise HTTPException(status_code=404, detail="Published model not found.")
        concepts = [c for c in concepts if c.audience == "b2b2b_exposed"]
        terms = [t for t in terms if t.audience == "b2b2b_exposed"]
        attrs = [a for a in attrs if a.audience == "b2b2b_exposed"]
        rules = [r for r in rules if r.audience == "b2b2b_exposed"]
        rels = [rel for rel in rels if rel.audience == "b2b2b_exposed"]

    return {
        "id": str(version.id),
        "data_source_id": str(version.data_source_id),
        "version_num": version.version_num,
        "status": version.status,
        "embedding_model": version.embedding_model,
        "embedding_dim": version.embedding_dim,
        "execution_mode": principal.execution_mode,
        "concepts": [
            {
                "id": str(c.id),
                "name": c.name,
                "description": c.description,
                "primary_table_id": str(c.primary_table_id) if c.primary_table_id else None,
                "parent_concept_id": str(c.parent_concept_id) if c.parent_concept_id else None,
                "subtype_filter_sql": c.subtype_filter_sql,
                "audience": c.audience,
                "status": c.status,
            }
            for c in concepts
        ],
        "terms": [
            {
                "id": str(t.id),
                "term": t.term,
                "synonyms": t.synonyms,
                "target_type": t.target_type,
                "target_id": str(t.target_id),
                "audience": t.audience,
                "status": t.status,
            }
            for t in terms
        ],
        "sql_attributes": [
            {
                "id": str(a.id),
                "concept_id": str(a.concept_id) if a.concept_id else None,
                "name": a.name,
                "description": a.description,
                "sql_expression": a.sql_expression,
                "aggregation_type": a.aggregation_type,
                "dialect": a.dialect,
                "audience": a.audience,
                "status": a.status,
            }
            for a in attrs
        ],
        "business_rules": [
            {
                "id": str(r.id),
                "name": r.name,
                "description": r.description,
                "sql_predicate": r.sql_predicate,
                "applies_to_concept_ids": [str(cid) for cid in r.applies_to_concept_ids],
                "audience": r.audience,
                "status": r.status,
            }
            for r in rules
        ],
        "relationships": [
            {
                "id": str(rel.id),
                "from_concept_id": str(rel.from_concept_id),
                "to_concept_id": str(rel.to_concept_id),
                "relation_name": rel.relation_name,
                "join_sql": rel.join_sql,
                "cardinality": rel.cardinality,
                "audience": rel.audience,
                "status": rel.status,
            }
            for rel in rels
        ],
    }


@sources_router.get("/v1/ontology/versions/{version_id}/health")
async def get_version_health(
    version_id: UUID,
    principal: InternalPrincipal,
    db: DbSession,
) -> OntologyHealthReport:
    await set_workspace_rls_context(db, principal.workspace_id)

    version = await db.get(OntologyVersion, version_id)
    if not version or version.workspace_id != principal.workspace_id:
        raise HTTPException(status_code=404, detail="Ontology version not found.")
    return await check_version_health(db, version)


@sources_router.post("/v1/ontology/versions/{version_id}/publish")
async def certify_and_publish(
    version_id: UUID,
    principal: InternalPrincipal,
    db: DbSession,
) -> dict[str, Any]:
    await set_workspace_rls_context(db, principal.workspace_id)

    version = await db.get(OntologyVersion, version_id, with_for_update=True)
    if not version or version.workspace_id != principal.workspace_id:
        raise HTTPException(status_code=404, detail="Ontology version not found.")
    if version.status not in {"draft", "published"}:
        raise HTTPException(status_code=409, detail="Only a draft model can be published.")

    updated = version
    if version.status == "draft":
        health = await check_version_health(db, version)
        if health.error_count:
            noun = "problem" if health.error_count == 1 else "problems"
            raise HTTPException(
                status_code=409,
                detail=f"Fix {health.error_count} {noun} in the model before publishing.",
            )
        updated = await publish_ontology_version(
            db,
            version,
            published_by=principal.workos_user_id or "internal_steward",
        )
    return {
        "id": str(updated.id),
        "version_num": updated.version_num,
        "status": updated.status,
        "published_by": updated.published_by,
        "published_at": updated.published_at.isoformat() if updated.published_at else None,
    }


@sources_router.get("/v1/ontology/versions/{version_id}/ossie.yaml")
async def export_version_ossie_yaml(
    version_id: UUID,
    principal: InternalPrincipal,
    db: DbSession,
) -> Response:
    await set_workspace_rls_context(db, principal.workspace_id)

    version = await db.get(OntologyVersion, version_id)
    if not version or version.workspace_id != principal.workspace_id:
        raise HTTPException(status_code=404, detail="Ontology version not found.")

    yaml_text = await build_ossie_yaml_from_version(db, version)
    return Response(content=yaml_text, media_type="application/x-yaml")


@sources_router.post("/v1/sources/{source_id}/import-ossie")
async def import_source_ossie_yaml(
    source_id: UUID,
    req: ImportOssieRequest,
    principal: InternalPrincipal,
    db: DbSession,
) -> dict[str, Any]:
    await set_workspace_rls_context(db, principal.workspace_id)

    source = await db.get(DataSource, source_id)
    if not source or source.workspace_id != principal.workspace_id:
        raise HTTPException(status_code=404, detail="Data source not found.")

    try:
        version, index_stats = await import_ossie_yaml_for_source(db, source, req.yaml_content)
    except (ValidationDomainError, ValidationError, yaml.YAMLError, ValueError) as exc:
        raise HTTPException(status_code=400, detail=f"Invalid Ossie YAML: {exc}") from exc
    except (SQLAlchemyError, OSError) as exc:
        logger.exception("Database error importing Ossie YAML for source %s", source.id)
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Failed to persist imported ontology version.",
        ) from exc

    return {
        "version_id": str(version.id),
        "version_num": version.version_num,
        "status": version.status,
        "indexing": index_stats,
    }
