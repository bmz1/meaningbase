"""REST APIs for Step 2: Table/Column Catalog Inspection, Annotations, and Golden SQL Q&A."""

from __future__ import annotations

from collections import defaultdict
from typing import Any
from uuid import UUID, uuid4

from fastapi import APIRouter, HTTPException, status
from pydantic import BaseModel, Field
from sqlalchemy import select

from app.auth.security import CurrentPrincipal, InternalPrincipal
from app.db.models import (
    BusinessRule,
    DataSource,
    GoldenQuery,
    OntologyVersion,
    PhysicalColumn,
    PhysicalTable,
    TenantIsolationPolicy,
)
from app.db.session import DbSession, set_workspace_rls_context
from app.ontology.indexer import embed_golden_question, index_ontology_version
from app.ontology.service import ensure_workspace
from app.sql_engine.cache import semantic_cache
from app.types import Audience, Dialect, ExecutionMode, TableIsolationMode

__all__ = [
    "CreateBusinessRuleRequest",
    "CreateGoldenQueryRequest",
    "UpdateTableAnnotationRequest",
    "annotations_router",
]

annotations_router = APIRouter(tags=["annotations-and-golden-sql"])


class CreateGoldenQueryRequest(BaseModel):
    version_id: UUID | None = None
    question: str = Field(..., min_length=3, max_length=2000)
    certified_sql: str = Field(..., min_length=10)
    dialect: Dialect = "postgres"
    execution_mode: ExecutionMode = "b2b2b"


class UpdateTableAnnotationRequest(BaseModel):
    audience: Audience
    isolation_mode: TableIsolationMode
    tenant_column: str | None = None
    parent_table: str | None = None
    join_on: str | None = None


@annotations_router.get("/v1/sources/{source_id}/tables")
async def list_source_tables(
    source_id: UUID,
    principal: InternalPrincipal,
    db: DbSession,
) -> list[dict[str, Any]]:
    """Return profiled physical tables, columns, sample values, and current B2B2B isolation rule."""
    await set_workspace_rls_context(db, principal.workspace_id)

    source = await db.get(DataSource, source_id)
    if not source or source.workspace_id != principal.workspace_id:
        raise HTTPException(status_code=404, detail="Data source not found.")

    policy = await db.scalar(
        select(TenantIsolationPolicy).where(TenantIsolationPolicy.data_source_id == source_id)
    )
    table_rules = (policy.table_rules_json if policy else {}) or {}

    tables = list(
        (
            await db.scalars(
                select(PhysicalTable)
                .where(PhysicalTable.data_source_id == source_id)
                .order_by(PhysicalTable.table_name)
            )
        ).all()
    )

    table_ids = [t.id for t in tables]
    cols_by_table: dict[UUID, list[PhysicalColumn]] = defaultdict(list)
    if table_ids:
        all_cols = list(
            (
                await db.scalars(
                    select(PhysicalColumn).where(PhysicalColumn.table_id.in_(table_ids))
                )
            ).all()
        )
        for col in all_cols:
            cols_by_table[col.table_id].append(col)

    result: list[dict[str, Any]] = []
    for tbl in tables:
        cols = cols_by_table.get(tbl.id, [])
        rule = table_rules.get(tbl.table_name.lower(), {"mode": "blocked"})
        result.append(
            {
                "id": str(tbl.id),
                "schema_name": tbl.schema_name,
                "table_name": tbl.table_name,
                "audience": tbl.audience,
                "row_count_estimate": tbl.row_count_estimate,
                "isolation_rule": rule,
                "columns": [
                    {
                        "id": str(c.id),
                        "column_name": c.column_name,
                        "data_type": c.data_type,
                        "is_primary_key": c.is_primary_key,
                        "is_candidate_tenant_field": c.is_candidate_tenant_field,
                        "sample_values": c.sample_values_json or [],
                    }
                    for c in cols
                ],
            }
        )
    return result


@annotations_router.patch("/v1/sources/{source_id}/tables/{table_id}")
async def update_table_annotation(
    source_id: UUID,
    table_id: UUID,
    req: UpdateTableAnnotationRequest,
    principal: InternalPrincipal,
    db: DbSession,
) -> dict[str, Any]:
    """Update table audience (internal_only / b2b2b_exposed) and fail-closed B2B2B isolation rule."""
    await set_workspace_rls_context(db, principal.workspace_id)

    tbl = await db.get(PhysicalTable, table_id)
    if not tbl or tbl.data_source_id != source_id or tbl.workspace_id != principal.workspace_id:
        raise HTTPException(status_code=404, detail="Table not found.")

    tbl.audience = req.audience
    policy = await db.scalar(
        select(TenantIsolationPolicy).where(TenantIsolationPolicy.data_source_id == source_id)
    )
    if policy is not None:
        rules = dict(policy.table_rules_json or {})
        rule_obj: dict[str, Any] = {"mode": req.isolation_mode}
        if req.isolation_mode == "direct" and req.tenant_column:
            claim_name = req.tenant_column.lower()
            rule_obj["filters"] = [{"column": req.tenant_column, "op": "eq", "claim": claim_name}]
            if claim_name not in (policy.required_claims or []):
                policy.required_claims = [*(policy.required_claims or []), claim_name]
        elif req.isolation_mode == "inherited" and req.parent_table and req.join_on:
            rule_obj["parent_table"] = req.parent_table.lower()
            rule_obj["join_on"] = req.join_on
        rules[tbl.table_name.lower()] = rule_obj
        policy.table_rules_json = rules
        policy.b2b2b_enabled = any(
            r.get("mode") in ("direct", "inherited") for r in rules.values()
        )

    await db.commit()
    return {
        "id": str(tbl.id),
        "table_name": tbl.table_name,
        "audience": tbl.audience,
        "isolation_mode": req.isolation_mode,
    }


@annotations_router.get("/v1/sources/{source_id}/golden-queries")
async def list_golden_queries(
    source_id: UUID,
    principal: CurrentPrincipal,
    db: DbSession,
) -> list[dict[str, Any]]:
    await set_workspace_rls_context(db, principal.workspace_id)
    ver_ids = list(
        (
            await db.scalars(
                select(OntologyVersion.id).where(
                    OntologyVersion.data_source_id == source_id,
                    OntologyVersion.workspace_id == principal.workspace_id,
                )
            )
        ).all()
    )
    if not ver_ids:
        return []
    rows = list(
        (
            await db.scalars(
                select(GoldenQuery).where(
                    GoldenQuery.version_id.in_(ver_ids),
                    GoldenQuery.workspace_id == principal.workspace_id,
                )
            )
        ).all()
    )
    return [
        {
            "id": str(r.id),
            "version_id": str(r.version_id),
            "question": r.question,
            "certified_sql": r.certified_sql,
            "dialect": r.dialect,
            "execution_mode": r.execution_mode,
        }
        for r in rows
    ]


@annotations_router.post(
    "/v1/sources/{source_id}/golden-queries", status_code=status.HTTP_201_CREATED
)
async def create_golden_query(
    source_id: UUID,
    req: CreateGoldenQueryRequest,
    principal: InternalPrincipal,
    db: DbSession,
) -> dict[str, Any]:
    """Save a verified Golden SQL Q&A example linked to the data source's latest ontology version."""
    # Embed before taking the version row lock so a slow provider never holds it.
    question_embedding = await embed_golden_question(req.question)
    await set_workspace_rls_context(db, principal.workspace_id)
    await ensure_workspace(db, principal.workspace_id)

    source = await db.get(DataSource, source_id)
    if not source or source.workspace_id != principal.workspace_id:
        raise HTTPException(status_code=404, detail="Data source not found.")

    if req.version_id is not None:
        latest_ver = await db.scalar(
            select(OntologyVersion).where(
                OntologyVersion.id == req.version_id,
                OntologyVersion.data_source_id == source.id,
                OntologyVersion.workspace_id == principal.workspace_id,
            ).with_for_update()
        )
        if latest_ver is None:
            raise HTTPException(status_code=404, detail="Model version not found.")
    else:
        latest_ver = await db.scalar(
            select(OntologyVersion)
            .where(OntologyVersion.data_source_id == source.id)
            .order_by(OntologyVersion.version_num.desc())
            .limit(1)
        )
    if latest_ver is None:
        latest_ver = OntologyVersion(
            id=uuid4(),
            workspace_id=principal.workspace_id,
            data_source_id=source.id,
            version_num=1,
            status="draft",
        )
        db.add(latest_ver)
        await db.flush()

    if latest_ver.status != "draft":
        raise HTTPException(status_code=409, detail="Create a draft before adding an example.")

    gq = GoldenQuery(
        id=uuid4(),
        workspace_id=principal.workspace_id,
        version_id=latest_ver.id,
        execution_mode=req.execution_mode,
        question=req.question,
        certified_sql=req.certified_sql,
        dialect=req.dialect,
        embedding=question_embedding,
    )
    db.add(gq)
    await db.commit()
    await semantic_cache.invalidate_workspace(principal.workspace_id)
    return {
        "id": str(gq.id),
        "version_id": str(gq.version_id),
        "question": gq.question,
        "certified_sql": gq.certified_sql,
        "dialect": gq.dialect,
        "execution_mode": gq.execution_mode,
    }


@annotations_router.delete("/v1/golden-queries/{query_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_golden_query(
    query_id: UUID,
    principal: InternalPrincipal,
    db: DbSession,
) -> None:
    await set_workspace_rls_context(db, principal.workspace_id)
    gq = await db.get(GoldenQuery, query_id)
    if not gq or gq.workspace_id != principal.workspace_id:
        raise HTTPException(status_code=404, detail="Golden query not found.")
    version = await db.get(OntologyVersion, gq.version_id, with_for_update=True)
    if version is not None and version.status != "draft":
        raise HTTPException(status_code=409, detail="Open a draft to remove verified examples.")
    await db.delete(gq)
    await db.commit()
    await semantic_cache.invalidate_workspace(principal.workspace_id)


class CreateBusinessRuleRequest(BaseModel):
    name: str = Field(..., min_length=2, max_length=160)
    description: str = Field(..., min_length=5, max_length=2000)
    sql_predicate: str = Field(..., min_length=3, max_length=2000)
    audience: Audience = "b2b2b_exposed"


@annotations_router.get("/v1/sources/{source_id}/business-rules")
async def list_source_business_rules(
    source_id: UUID,
    principal: CurrentPrincipal,
    db: DbSession,
) -> list[dict[str, Any]]:
    await set_workspace_rls_context(db, principal.workspace_id)
    ver_ids = list(
        (
            await db.scalars(
                select(OntologyVersion.id).where(
                    OntologyVersion.data_source_id == source_id,
                    OntologyVersion.workspace_id == principal.workspace_id,
                )
            )
        ).all()
    )
    if not ver_ids:
        return []
    rows = list(
        (
            await db.scalars(
                select(BusinessRule).where(
                    BusinessRule.version_id.in_(ver_ids),
                    BusinessRule.workspace_id == principal.workspace_id,
                )
            )
        ).all()
    )
    if principal.execution_mode == "b2b2b":
        rows = [r for r in rows if r.audience == "b2b2b_exposed"]
    return [
        {
            "id": str(r.id),
            "version_id": str(r.version_id),
            "name": r.name,
            "description": r.description,
            "sql_predicate": r.sql_predicate,
            "audience": r.audience,
            "status": r.status,
        }
        for r in rows
    ]


@annotations_router.post(
    "/v1/sources/{source_id}/business-rules", status_code=status.HTTP_201_CREATED
)
async def create_source_business_rule(
    source_id: UUID,
    req: CreateBusinessRuleRequest,
    principal: InternalPrincipal,
    db: DbSession,
) -> dict[str, Any]:
    """Attach a domain business rule annotation to the source's latest ontology version."""
    await set_workspace_rls_context(db, principal.workspace_id)
    await ensure_workspace(db, principal.workspace_id)

    source = await db.get(DataSource, source_id)
    if not source or source.workspace_id != principal.workspace_id:
        raise HTTPException(status_code=404, detail="Data source not found.")

    latest_ver = await db.scalar(
        select(OntologyVersion)
        .where(OntologyVersion.data_source_id == source.id)
        .order_by(OntologyVersion.version_num.desc())
        .limit(1)
    )
    if latest_ver is None:
        latest_ver = OntologyVersion(
            id=uuid4(),
            workspace_id=principal.workspace_id,
            data_source_id=source.id,
            version_num=1,
            status="draft",
        )
        db.add(latest_ver)
        await db.flush()

    if latest_ver.status != "draft":
        raise HTTPException(status_code=409, detail="Create a draft before adding a rule.")

    rule = BusinessRule(
        id=uuid4(),
        workspace_id=principal.workspace_id,
        version_id=latest_ver.id,
        name=req.name,
        description=req.description,
        sql_predicate=req.sql_predicate,
        applies_to_concept_ids=[],
        audience=req.audience,
        status="certified",
    )
    db.add(rule)
    latest_ver.ossie_yaml_snapshot = None
    await db.flush()
    await index_ontology_version(db, latest_ver.id)
    await db.commit()
    await semantic_cache.invalidate_workspace(principal.workspace_id)
    return {
        "id": str(rule.id),
        "version_id": str(rule.version_id),
        "name": rule.name,
        "description": rule.description,
        "sql_predicate": rule.sql_predicate,
        "audience": rule.audience,
        "status": rule.status,
    }


@annotations_router.delete("/v1/business-rules/{rule_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_source_business_rule(
    rule_id: UUID,
    principal: InternalPrincipal,
    db: DbSession,
) -> None:
    await set_workspace_rls_context(db, principal.workspace_id)
    rule = await db.get(BusinessRule, rule_id)
    if not rule or rule.workspace_id != principal.workspace_id:
        raise HTTPException(status_code=404, detail="Business rule not found.")
    version = await db.get(OntologyVersion, rule.version_id, with_for_update=True)
    if version is not None and version.status != "draft":
        raise HTTPException(status_code=409, detail="Open a draft to remove business rules.")
    version_id = rule.version_id
    await db.delete(rule)
    if version is not None:
        version.ossie_yaml_snapshot = None
    await db.flush()
    await index_ontology_version(db, version_id)
    await db.commit()
    await semantic_cache.invalidate_workspace(principal.workspace_id)
