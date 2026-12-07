"""CRUD & Certification APIs for Concepts, Terms, SQL Attributes, and Business Rules."""

from __future__ import annotations

from typing import Any, Literal
from uuid import UUID, uuid4

from fastapi import APIRouter, HTTPException, status
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.security import InternalPrincipal
from app.db.models import (
    BusinessRule,
    Concept,
    OntologyVersion,
    Relationship,
    SqlAttribute,
    Term,
)
from app.db.session import DbSession, set_workspace_rls_context
from app.ontology.indexer import index_ontology_version
from app.sql_engine.cache import semantic_cache
from app.types import AggregationType, Audience, CertStatus, Dialect

__all__ = [
    "CreateBusinessRuleRequest",
    "CreateConceptRequest",
    "CreateSqlAttributeRequest",
    "CreateTermRequest",
    "PatchBusinessRuleRequest",
    "PatchConceptRequest",
    "PatchRelationshipRequest",
    "ontology_crud_router",
]

ontology_crud_router = APIRouter(tags=["ontology-crud"])


async def _get_draft_version(
    db: AsyncSession, version_id: UUID, workspace_id: UUID
) -> OntologyVersion:
    version = await db.get(OntologyVersion, version_id, with_for_update=True)
    if not version or version.workspace_id != workspace_id:
        raise HTTPException(status_code=404, detail="Ontology version not found.")
    if version.status != "draft":
        raise HTTPException(status_code=409, detail="Open a draft to edit its definitions.")
    return version


async def _finalize_version_mutation(
    db: AsyncSession, version_id: UUID, workspace_id: UUID
) -> None:
    """Clear stale Ossie snapshot, re-index search vectors, commit, and flush workspace cache."""
    version = await db.get(OntologyVersion, version_id)
    if version is not None:
        version.ossie_yaml_snapshot = None
    await db.flush()
    await index_ontology_version(db, version_id)
    await db.commit()
    await semantic_cache.invalidate_workspace(workspace_id)


class CreateConceptRequest(BaseModel):
    name: str = Field(..., min_length=1, max_length=160)
    description: str = Field(..., min_length=1)
    parent_concept_id: UUID | None = None
    subtype_filter_sql: str | None = None
    primary_table_id: UUID | None = None
    audience: Audience = "b2b2b_exposed"
    status: CertStatus = "draft"


class PatchConceptRequest(BaseModel):
    name: str | None = None
    description: str | None = None
    subtype_filter_sql: str | None = None
    audience: Audience | None = None
    status: CertStatus | None = None


class CreateTermRequest(BaseModel):
    term: str = Field(..., min_length=1, max_length=160)
    synonyms: list[str] = Field(default_factory=list)
    target_type: Literal["concept", "column", "metric", "rule"] = "concept"
    target_id: UUID
    audience: Audience = "b2b2b_exposed"
    status: CertStatus = "draft"


class CreateSqlAttributeRequest(BaseModel):
    concept_id: UUID | None = None
    name: str = Field(..., min_length=1, max_length=160)
    description: str = Field(..., min_length=1)
    sql_expression: str = Field(..., min_length=1)
    aggregation_type: AggregationType = "measure"
    dialect: Dialect = "postgres"
    audience: Audience = "b2b2b_exposed"
    status: CertStatus = "draft"


class CreateBusinessRuleRequest(BaseModel):
    name: str = Field(..., min_length=1, max_length=160)
    description: str = Field(..., min_length=1)
    sql_predicate: str = Field(..., min_length=1)
    applies_to_concept_ids: list[UUID] = Field(default_factory=list)
    audience: Audience = "b2b2b_exposed"
    status: CertStatus = "draft"


class PatchBusinessRuleRequest(BaseModel):
    name: str | None = None
    description: str | None = None
    sql_predicate: str | None = None
    audience: Audience | None = None
    status: CertStatus | None = None


@ontology_crud_router.post(
    "/v1/ontology/versions/{version_id}/concepts", status_code=status.HTTP_201_CREATED
)
async def create_concept(
    version_id: UUID,
    req: CreateConceptRequest,
    principal: InternalPrincipal,
    db: DbSession,
) -> dict[str, Any]:
    await set_workspace_rls_context(db, principal.workspace_id)
    version = await _get_draft_version(db, version_id, principal.workspace_id)

    concept = Concept(
        id=uuid4(),
        workspace_id=principal.workspace_id,
        version_id=version.id,
        name=req.name,
        description=req.description,
        parent_concept_id=req.parent_concept_id,
        subtype_filter_sql=req.subtype_filter_sql,
        primary_table_id=req.primary_table_id,
        audience=req.audience,
        status=req.status,
    )
    db.add(concept)
    await _finalize_version_mutation(db, version.id, principal.workspace_id)
    return {
        "id": str(concept.id),
        "name": concept.name,
        "audience": concept.audience,
        "status": concept.status,
    }


@ontology_crud_router.patch("/v1/ontology/concepts/{concept_id}")
async def patch_concept(
    concept_id: UUID,
    req: PatchConceptRequest,
    principal: InternalPrincipal,
    db: DbSession,
) -> dict[str, Any]:
    await set_workspace_rls_context(db, principal.workspace_id)

    concept = await db.get(Concept, concept_id)
    if not concept or concept.workspace_id != principal.workspace_id:
        raise HTTPException(status_code=404, detail="Concept not found.")

    await _get_draft_version(db, concept.version_id, principal.workspace_id)

    for field, val in req.model_dump(exclude_none=True).items():
        setattr(concept, field, val)
    await _finalize_version_mutation(db, concept.version_id, principal.workspace_id)
    return {
        "id": str(concept.id),
        "name": concept.name,
        "audience": concept.audience,
        "status": concept.status,
    }


@ontology_crud_router.post(
    "/v1/ontology/versions/{version_id}/terms", status_code=status.HTTP_201_CREATED
)
async def create_term(
    version_id: UUID,
    req: CreateTermRequest,
    principal: InternalPrincipal,
    db: DbSession,
) -> dict[str, Any]:
    await set_workspace_rls_context(db, principal.workspace_id)
    version = await _get_draft_version(db, version_id, principal.workspace_id)

    term = Term(
        id=uuid4(),
        workspace_id=principal.workspace_id,
        version_id=version.id,
        term=req.term,
        synonyms=req.synonyms,
        target_type=req.target_type,
        target_id=req.target_id,
        audience=req.audience,
        status=req.status,
    )
    db.add(term)
    await _finalize_version_mutation(db, version.id, principal.workspace_id)
    return {"id": str(term.id), "term": term.term, "status": term.status}


@ontology_crud_router.post(
    "/v1/ontology/versions/{version_id}/sql-attributes", status_code=status.HTTP_201_CREATED
)
async def create_sql_attribute(
    version_id: UUID,
    req: CreateSqlAttributeRequest,
    principal: InternalPrincipal,
    db: DbSession,
) -> dict[str, Any]:
    await set_workspace_rls_context(db, principal.workspace_id)
    version = await _get_draft_version(db, version_id, principal.workspace_id)

    attr = SqlAttribute(
        id=uuid4(),
        workspace_id=principal.workspace_id,
        version_id=version.id,
        concept_id=req.concept_id,
        name=req.name,
        description=req.description,
        sql_expression=req.sql_expression,
        aggregation_type=req.aggregation_type,
        dialect=req.dialect,
        audience=req.audience,
        status=req.status,
    )
    db.add(attr)
    await _finalize_version_mutation(db, version.id, principal.workspace_id)
    return {"id": str(attr.id), "name": attr.name, "status": attr.status}


@ontology_crud_router.post(
    "/v1/ontology/versions/{version_id}/business-rules", status_code=status.HTTP_201_CREATED
)
async def create_business_rule(
    version_id: UUID,
    req: CreateBusinessRuleRequest,
    principal: InternalPrincipal,
    db: DbSession,
) -> dict[str, Any]:
    await set_workspace_rls_context(db, principal.workspace_id)
    version = await _get_draft_version(db, version_id, principal.workspace_id)

    rule = BusinessRule(
        id=uuid4(),
        workspace_id=principal.workspace_id,
        version_id=version.id,
        name=req.name,
        description=req.description,
        sql_predicate=req.sql_predicate,
        applies_to_concept_ids=req.applies_to_concept_ids,
        audience=req.audience,
        status=req.status,
    )
    db.add(rule)
    await _finalize_version_mutation(db, version.id, principal.workspace_id)
    return {"id": str(rule.id), "name": rule.name, "status": rule.status}


@ontology_crud_router.patch("/v1/ontology/business-rules/{rule_id}")
async def patch_business_rule(
    rule_id: UUID,
    req: PatchBusinessRuleRequest,
    principal: InternalPrincipal,
    db: DbSession,
) -> dict[str, Any]:
    await set_workspace_rls_context(db, principal.workspace_id)

    rule = await db.get(BusinessRule, rule_id)
    if not rule or rule.workspace_id != principal.workspace_id:
        raise HTTPException(status_code=404, detail="Business rule not found.")

    await _get_draft_version(db, rule.version_id, principal.workspace_id)
    for field, val in req.model_dump(exclude_none=True).items():
        setattr(rule, field, val)
    await _finalize_version_mutation(db, rule.version_id, principal.workspace_id)
    return {"id": str(rule.id), "name": rule.name, "status": rule.status}


class PatchRelationshipRequest(BaseModel):
    join_sql: str = Field(..., min_length=3, max_length=4000)


@ontology_crud_router.patch("/v1/ontology/relationships/{relationship_id}")
async def patch_relationship(
    relationship_id: UUID,
    req: PatchRelationshipRequest,
    principal: InternalPrincipal,
    db: DbSession,
) -> dict[str, str]:
    await set_workspace_rls_context(db, principal.workspace_id)
    relationship = await db.get(Relationship, relationship_id)
    if not relationship or relationship.workspace_id != principal.workspace_id:
        raise HTTPException(status_code=404, detail="Relationship not found.")
    await _get_draft_version(db, relationship.version_id, principal.workspace_id)
    relationship.join_sql = req.join_sql
    await _finalize_version_mutation(db, relationship.version_id, principal.workspace_id)
    return {"id": str(relationship.id), "join_sql": relationship.join_sql}
