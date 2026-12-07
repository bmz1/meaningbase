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
    PhysicalTable,
    Relationship,
    SqlAttribute,
    Term,
)
from app.db.session import DbSession, set_workspace_rls_context
from app.ontology.indexer import index_ontology_version
from app.ontology.service import clone_ontology_version
from app.sql_engine.cache import semantic_cache
from app.types import AggregationType, Audience, CertStatus, Dialect

__all__ = [
    "CreateBusinessRuleRequest",
    "CreateConceptRequest",
    "CreateRelationshipRequest",
    "CreateSqlAttributeRequest",
    "CreateTermRequest",
    "PatchBusinessRuleRequest",
    "PatchConceptRequest",
    "PatchRelationshipRequest",
    "PatchSqlAttributeRequest",
    "PatchTermRequest",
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
    name: str | None = Field(default=None, min_length=1, max_length=160)
    description: str | None = Field(default=None, min_length=1)
    primary_table_id: UUID | None = None
    parent_concept_id: UUID | None = None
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


class PatchTermRequest(BaseModel):
    term: str | None = Field(default=None, min_length=1, max_length=160)
    synonyms: list[str] | None = None
    audience: Audience | None = None
    status: CertStatus | None = None


class CreateSqlAttributeRequest(BaseModel):
    concept_id: UUID | None = None
    name: str = Field(..., min_length=1, max_length=160)
    description: str = Field(..., min_length=1)
    sql_expression: str = Field(..., min_length=1)
    aggregation_type: AggregationType = "measure"
    dialect: Dialect = "postgres"
    audience: Audience = "b2b2b_exposed"
    status: CertStatus = "draft"


class PatchSqlAttributeRequest(BaseModel):
    concept_id: UUID | None = None
    name: str | None = Field(default=None, min_length=1, max_length=160)
    description: str | None = Field(default=None, min_length=1)
    sql_expression: str | None = Field(default=None, min_length=1)
    aggregation_type: AggregationType | None = None
    audience: Audience | None = None
    status: CertStatus | None = None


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


class CreateRelationshipRequest(BaseModel):
    from_concept_id: UUID
    to_concept_id: UUID
    relation_name: str = Field(..., min_length=1, max_length=120)
    join_sql: str = Field(..., min_length=3, max_length=4000)
    cardinality: Literal["1:1", "1:N", "N:1", "N:M"] = "1:N"
    audience: Audience = "b2b2b_exposed"


@ontology_crud_router.post(
    "/v1/ontology/versions/{version_id}/clone", status_code=status.HTTP_201_CREATED
)
async def clone_version_to_draft(
    version_id: UUID,
    principal: InternalPrincipal,
    db: DbSession,
) -> dict[str, Any]:
    """Fork a published (or existing) ontology version into a new editable draft."""
    await set_workspace_rls_context(db, principal.workspace_id)
    source_version = await db.get(OntologyVersion, version_id)
    if not source_version or source_version.workspace_id != principal.workspace_id:
        raise HTTPException(status_code=404, detail="Ontology version not found.")

    new_version, counts = await clone_ontology_version(db, source_version)
    return {
        "version_id": str(new_version.id),
        "version_num": new_version.version_num,
        "status": new_version.status,
        "cloned_from_version_id": str(source_version.id),
        "counts": counts,
    }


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

    version = await _get_draft_version(db, concept.version_id, principal.workspace_id)

    updates = req.model_dump(exclude_unset=True)
    if "primary_table_id" in updates and updates["primary_table_id"] is not None:
        table = await db.get(PhysicalTable, updates["primary_table_id"])
        if (
            not table
            or table.workspace_id != principal.workspace_id
            or table.data_source_id != version.data_source_id
        ):
            raise HTTPException(status_code=404, detail="Physical table not found for this source.")
    if "parent_concept_id" in updates and updates["parent_concept_id"] is not None:
        if updates["parent_concept_id"] == concept.id:
            raise HTTPException(status_code=400, detail="A concept cannot be its own parent.")
        parent = await db.get(Concept, updates["parent_concept_id"])
        if not parent or parent.version_id != version.id:
            raise HTTPException(status_code=404, detail="Parent concept not found in this draft.")

    nullable_fields = {"primary_table_id", "parent_concept_id", "subtype_filter_sql"}
    for field, val in updates.items():
        if val is None and field not in nullable_fields:
            continue
        if field == "subtype_filter_sql" and isinstance(val, str) and not val.strip():
            val = None
        setattr(concept, field, val)
    await _finalize_version_mutation(db, concept.version_id, principal.workspace_id)
    return {
        "id": str(concept.id),
        "name": concept.name,
        "primary_table_id": str(concept.primary_table_id) if concept.primary_table_id else None,
        "subtype_filter_sql": concept.subtype_filter_sql,
        "audience": concept.audience,
        "status": concept.status,
    }


@ontology_crud_router.delete(
    "/v1/ontology/concepts/{concept_id}", status_code=status.HTTP_204_NO_CONTENT
)
async def delete_concept(
    concept_id: UUID,
    principal: InternalPrincipal,
    db: DbSession,
) -> None:
    await set_workspace_rls_context(db, principal.workspace_id)
    concept = await db.get(Concept, concept_id)
    if not concept or concept.workspace_id != principal.workspace_id:
        raise HTTPException(status_code=404, detail="Concept not found.")
    version_id = concept.version_id
    await _get_draft_version(db, version_id, principal.workspace_id)
    await db.delete(concept)
    await _finalize_version_mutation(db, version_id, principal.workspace_id)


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
    return {"id": str(term.id), "term": term.term, "synonyms": term.synonyms, "status": term.status}


@ontology_crud_router.patch("/v1/ontology/terms/{term_id}")
async def patch_term(
    term_id: UUID,
    req: PatchTermRequest,
    principal: InternalPrincipal,
    db: DbSession,
) -> dict[str, Any]:
    await set_workspace_rls_context(db, principal.workspace_id)
    term = await db.get(Term, term_id)
    if not term or term.workspace_id != principal.workspace_id:
        raise HTTPException(status_code=404, detail="Term not found.")
    await _get_draft_version(db, term.version_id, principal.workspace_id)
    for field, val in req.model_dump(exclude_none=True).items():
        setattr(term, field, val)
    await _finalize_version_mutation(db, term.version_id, principal.workspace_id)
    return {
        "id": str(term.id),
        "term": term.term,
        "synonyms": term.synonyms,
        "audience": term.audience,
        "status": term.status,
    }


@ontology_crud_router.delete(
    "/v1/ontology/terms/{term_id}", status_code=status.HTTP_204_NO_CONTENT
)
async def delete_term(
    term_id: UUID,
    principal: InternalPrincipal,
    db: DbSession,
) -> None:
    await set_workspace_rls_context(db, principal.workspace_id)
    term = await db.get(Term, term_id)
    if not term or term.workspace_id != principal.workspace_id:
        raise HTTPException(status_code=404, detail="Term not found.")
    version_id = term.version_id
    await _get_draft_version(db, version_id, principal.workspace_id)
    await db.delete(term)
    await _finalize_version_mutation(db, version_id, principal.workspace_id)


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


@ontology_crud_router.patch("/v1/ontology/sql-attributes/{attr_id}")
async def patch_sql_attribute(
    attr_id: UUID,
    req: PatchSqlAttributeRequest,
    principal: InternalPrincipal,
    db: DbSession,
) -> dict[str, Any]:
    await set_workspace_rls_context(db, principal.workspace_id)
    attr = await db.get(SqlAttribute, attr_id)
    if not attr or attr.workspace_id != principal.workspace_id:
        raise HTTPException(status_code=404, detail="Metric not found.")
    version = await _get_draft_version(db, attr.version_id, principal.workspace_id)
    updates = req.model_dump(exclude_unset=True)
    if "concept_id" in updates and updates["concept_id"] is not None:
        concept = await db.get(Concept, updates["concept_id"])
        if not concept or concept.version_id != version.id:
            raise HTTPException(status_code=404, detail="Concept not found in this draft.")
    for field, val in updates.items():
        if val is None and field != "concept_id":
            continue
        setattr(attr, field, val)
    await _finalize_version_mutation(db, attr.version_id, principal.workspace_id)
    return {
        "id": str(attr.id),
        "name": attr.name,
        "sql_expression": attr.sql_expression,
        "audience": attr.audience,
        "status": attr.status,
    }


@ontology_crud_router.delete(
    "/v1/ontology/sql-attributes/{attr_id}", status_code=status.HTTP_204_NO_CONTENT
)
async def delete_sql_attribute(
    attr_id: UUID,
    principal: InternalPrincipal,
    db: DbSession,
) -> None:
    await set_workspace_rls_context(db, principal.workspace_id)
    attr = await db.get(SqlAttribute, attr_id)
    if not attr or attr.workspace_id != principal.workspace_id:
        raise HTTPException(status_code=404, detail="Metric not found.")
    version_id = attr.version_id
    await _get_draft_version(db, version_id, principal.workspace_id)
    await db.delete(attr)
    await _finalize_version_mutation(db, version_id, principal.workspace_id)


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


@ontology_crud_router.delete(
    "/v1/ontology/business-rules/{rule_id}", status_code=status.HTTP_204_NO_CONTENT
)
async def delete_business_rule(
    rule_id: UUID,
    principal: InternalPrincipal,
    db: DbSession,
) -> None:
    await set_workspace_rls_context(db, principal.workspace_id)
    rule = await db.get(BusinessRule, rule_id)
    if not rule or rule.workspace_id != principal.workspace_id:
        raise HTTPException(status_code=404, detail="Business rule not found.")
    version_id = rule.version_id
    await _get_draft_version(db, version_id, principal.workspace_id)
    await db.delete(rule)
    await _finalize_version_mutation(db, version_id, principal.workspace_id)


class PatchRelationshipRequest(BaseModel):
    join_sql: str | None = Field(default=None, min_length=3, max_length=4000)
    relation_name: str | None = Field(default=None, min_length=1, max_length=120)
    cardinality: Literal["1:1", "1:N", "N:1", "N:M"] | None = None
    audience: Audience | None = None


@ontology_crud_router.post(
    "/v1/ontology/versions/{version_id}/relationships", status_code=status.HTTP_201_CREATED
)
async def create_relationship(
    version_id: UUID,
    req: CreateRelationshipRequest,
    principal: InternalPrincipal,
    db: DbSession,
) -> dict[str, Any]:
    await set_workspace_rls_context(db, principal.workspace_id)
    version = await _get_draft_version(db, version_id, principal.workspace_id)
    left = await db.get(Concept, req.from_concept_id)
    right = await db.get(Concept, req.to_concept_id)
    if not left or left.version_id != version.id or not right or right.version_id != version.id:
        raise HTTPException(status_code=404, detail="Both concepts must belong to this draft.")
    rel = Relationship(
        id=uuid4(),
        workspace_id=principal.workspace_id,
        version_id=version.id,
        from_concept_id=req.from_concept_id,
        to_concept_id=req.to_concept_id,
        relation_name=req.relation_name,
        join_sql=req.join_sql,
        cardinality=req.cardinality,
        audience=req.audience,
        status="draft",
    )
    db.add(rel)
    await _finalize_version_mutation(db, version.id, principal.workspace_id)
    return {"id": str(rel.id), "relation_name": rel.relation_name, "join_sql": rel.join_sql}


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
    for field, val in req.model_dump(exclude_none=True).items():
        setattr(relationship, field, val)
    await _finalize_version_mutation(db, relationship.version_id, principal.workspace_id)
    return {
        "id": str(relationship.id),
        "join_sql": relationship.join_sql,
        "audience": relationship.audience,
    }


@ontology_crud_router.delete(
    "/v1/ontology/relationships/{relationship_id}", status_code=status.HTTP_204_NO_CONTENT
)
async def delete_relationship(
    relationship_id: UUID,
    principal: InternalPrincipal,
    db: DbSession,
) -> None:
    await set_workspace_rls_context(db, principal.workspace_id)
    relationship = await db.get(Relationship, relationship_id)
    if not relationship or relationship.workspace_id != principal.workspace_id:
        raise HTTPException(status_code=404, detail="Relationship not found.")
    version_id = relationship.version_id
    await _get_draft_version(db, version_id, principal.workspace_id)
    await db.delete(relationship)
    await _finalize_version_mutation(db, version_id, principal.workspace_id)
