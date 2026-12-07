"""Operator-only customer access setup: one customer column, every table classified, definitions in step."""

from __future__ import annotations

from collections import defaultdict
from typing import Literal
from uuid import UUID

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.security import InternalPrincipal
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
from app.ontology.service import build_tenant_policy_spec, load_cached_profile
from app.sql_engine.cache import semantic_cache
from app.sql_engine.customer_setup import (
    DefinitionRef,
    TableAccessChoice,
    TableSuggestion,
    build_customer_policy,
    customer_column_candidates,
    definition_tables,
    plan_definition_visibility,
    suggest_table_access,
)
from app.sql_engine.guard import Dialect
from app.types import Audience, TableIsolationMode

type DefinitionModel = (
    type[Concept] | type[SqlAttribute] | type[BusinessRule] | type[Relationship] | type[Term]
)
type DefinitionKind = Literal["concept", "metric", "rule", "relationship", "term"]

__all__ = ["CustomerSetupResponse", "customer_setup_router"]

customer_setup_router = APIRouter()

# Versions whose definitions are in use or about to be: kept in step with table visibility.
_LIVE_VERSION_STATUSES = ("draft", "published")


class SetupTable(BaseModel):
    id: str
    schema_name: str
    name: str
    rows: int | None
    columns: list[str]
    mode: TableIsolationMode
    parent_table: str | None = None
    join_on: str | None = None


class DefinitionSummary(BaseModel):
    id: str
    kind: str
    name: str


class DefinitionStatus(BaseModel):
    shared: int
    shareable: list[DefinitionSummary]


class CustomerSetupResponse(BaseModel):
    enabled: bool
    customer_column: str | None
    candidates: list[str]
    tables: list[SetupTable]
    suggestions: list[TableSuggestion]
    definitions: DefinitionStatus


class SaveCustomerSetupRequest(BaseModel):
    customer_column: str = Field(..., min_length=1, max_length=128)
    tables: list[TableAccessChoice]


class ShareDefinitionsRequest(BaseModel):
    ids: list[str] = Field(..., min_length=1, max_length=500)


async def _load(
    db: AsyncSession, principal: InternalPrincipal, source_id: UUID
) -> tuple[DataSource, TenantIsolationPolicy]:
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
    if policy_row is None:
        raise HTTPException(status_code=404, detail="Profile this source before setting up access.")
    return source, policy_row


def _saved_customer_column(policy_row: TenantIsolationPolicy) -> str | None:
    spec = build_tenant_policy_spec(policy_row)
    if len(spec.required_claims) != 1:
        return None
    claim = spec.required_claims[0]
    for rule in spec.tables.values():
        for column_filter in rule.filters:
            if column_filter.claim == claim:
                return column_filter.column
    return None


async def _definitions(
    db: AsyncSession, source: DataSource
) -> tuple[list[DefinitionRef], dict[str, list[tuple[DefinitionModel, UUID]]]]:
    """Every definition in the source's live versions, with the tables it reads.

    Identical definitions across versions share one entry; `rows` maps it to every DB row.
    """
    version_ids = list(
        (
            await db.scalars(
                select(OntologyVersion.id).where(
                    OntologyVersion.data_source_id == source.id,
                    OntologyVersion.status.in_(_LIVE_VERSION_STATUSES),
                )
            )
        ).all()
    )
    if not version_ids:
        return [], {}
    dialect: Dialect = "clickhouse" if source.dialect == "clickhouse" else "postgres"
    table_names = {
        row.id: row.table_name.lower()
        for row in (
            await db.execute(
                select(PhysicalTable.id, PhysicalTable.table_name).where(
                    PhysicalTable.data_source_id == source.id
                )
            )
        ).all()
    }

    concepts = list(
        (await db.scalars(select(Concept).where(Concept.version_id.in_(version_ids)))).all()
    )
    concept_tables: dict[UUID, list[str]] = {
        c.id: [table_names[c.primary_table_id]] if c.primary_table_id in table_names else []
        for c in concepts
    }
    metrics = list(
        (
            await db.scalars(select(SqlAttribute).where(SqlAttribute.version_id.in_(version_ids)))
        ).all()
    )
    rules = list(
        (
            await db.scalars(select(BusinessRule).where(BusinessRule.version_id.in_(version_ids)))
        ).all()
    )
    relationships = list(
        (
            await db.scalars(select(Relationship).where(Relationship.version_id.in_(version_ids)))
        ).all()
    )
    terms = list((await db.scalars(select(Term).where(Term.version_id.in_(version_ids)))).all())

    def with_concepts(sql: str, concept_ids: list[UUID]) -> list[str]:
        # An expression we cannot read is never shareable: an empty list fails the check.
        parsed = definition_tables(sql, dialect)
        if parsed is None:
            return []
        return parsed + [t for cid in concept_ids for t in concept_tables.get(cid, [])]

    target_tables: dict[UUID, list[str]] = dict(concept_tables)
    refs: dict[str, DefinitionRef] = {}
    rows: dict[str, list[tuple[DefinitionModel, UUID]]] = defaultdict(list)

    def add(
        kind: DefinitionKind,
        model: DefinitionModel,
        row_id: UUID,
        name: str,
        audience: str,
        tables: list[str],
    ) -> None:
        key = f"{kind}:{name.lower()}:{audience}:{','.join(sorted(set(tables)))}"
        if key not in refs:
            refs[key] = DefinitionRef(
                kind=kind,
                id=key,
                name=name,
                audience="b2b2b_exposed" if audience == "b2b2b_exposed" else "internal_only",
                tables=sorted(set(tables)),
            )
        rows[key].append((model, row_id))

    for c in concepts:
        add("concept", Concept, c.id, c.name, c.audience, concept_tables[c.id])
    for m in metrics:
        tables = with_concepts(m.sql_expression, [m.concept_id] if m.concept_id else [])
        target_tables[m.id] = tables
        add("metric", SqlAttribute, m.id, m.name, m.audience, tables)
    for r in rules:
        tables = with_concepts(r.sql_predicate, list(r.applies_to_concept_ids or []))
        target_tables[r.id] = tables
        add("rule", BusinessRule, r.id, r.name, r.audience, tables)
    for rel in relationships:
        tables = concept_tables.get(rel.from_concept_id, []) + concept_tables.get(
            rel.to_concept_id, []
        )
        add("relationship", Relationship, rel.id, rel.relation_name, rel.audience, tables)
    for t in terms:
        add("term", Term, t.id, t.term, t.audience, target_tables.get(t.target_id, []))
    return list(refs.values()), rows


async def _response(
    db: AsyncSession, source: DataSource, policy_row: TenantIsolationPolicy, column: str | None
) -> CustomerSetupResponse:
    profile = await load_cached_profile(db, source)
    spec = build_tenant_policy_spec(policy_row)
    saved_column = _saved_customer_column(policy_row) if policy_row.b2b2b_enabled else None
    candidates = customer_column_candidates(profile.tables)
    if saved_column and saved_column.lower() not in candidates:
        candidates.insert(0, saved_column.lower())
    chosen = column or saved_column or (candidates[0] if candidates else None)
    table_ids = {
        row.table_name.lower(): row.id
        for row in (
            await db.scalars(select(PhysicalTable).where(PhysicalTable.data_source_id == source.id))
        ).all()
    }
    tables = [
        SetupTable(
            id=str(table_ids.get(t.table_name.lower(), "")),
            schema_name=t.schema_name,
            name=t.table_name.lower(),
            rows=t.row_count_estimate,
            columns=[c.column_name for c in t.columns],
            mode=spec.tables[t.table_name.lower()].mode
            if t.table_name.lower() in spec.tables
            else "blocked",
            parent_table=spec.tables[t.table_name.lower()].parent_table
            if t.table_name.lower() in spec.tables
            else None,
            join_on=spec.tables[t.table_name.lower()].join_on
            if t.table_name.lower() in spec.tables
            else None,
        )
        for t in profile.tables
    ]
    visible = {t.name for t in tables if t.mode != "blocked"} if policy_row.b2b2b_enabled else set()
    definitions, _ = await _definitions(db, source)
    plan = plan_definition_visibility(definitions, visible)
    return CustomerSetupResponse(
        enabled=policy_row.b2b2b_enabled,
        customer_column=saved_column,
        candidates=candidates,
        tables=tables,
        suggestions=suggest_table_access(profile.tables, chosen) if chosen else [],
        definitions=DefinitionStatus(
            shared=plan.shared,
            shareable=[
                DefinitionSummary(id=d.id, kind=d.kind, name=d.name) for d in plan.shareable
            ],
        ),
    )


@customer_setup_router.get(
    "/v1/sources/{source_id}/customer-setup", response_model=CustomerSetupResponse
)
async def get_customer_setup(
    source_id: UUID,
    principal: InternalPrincipal,
    db: DbSession,
    column: str | None = None,
) -> CustomerSetupResponse:
    """Current access setup, with suggestions for `column` (or the saved / best candidate)."""
    source, policy_row = await _load(db, principal, source_id)
    return await _response(db, source, policy_row, column)


@customer_setup_router.put(
    "/v1/sources/{source_id}/customer-setup", response_model=CustomerSetupResponse
)
async def save_customer_setup(
    source_id: UUID,
    req: SaveCustomerSetupRequest,
    principal: InternalPrincipal,
    db: DbSession,
) -> CustomerSetupResponse:
    """Save the customer column and every table's access; hide definitions on hidden tables."""
    source, policy_row = await _load(db, principal, source_id)
    profile = await load_cached_profile(db, source)
    policy, audiences = build_customer_policy(
        req.customer_column, req.tables, [t.table_name for t in profile.tables]
    )

    policy_row.strategy = policy.strategy
    policy_row.required_claims = policy.required_claims
    policy_row.optional_claims = []
    policy_row.table_rules_json = {
        name: rule.model_dump(mode="json") for name, rule in policy.tables.items()
    }
    policy_row.b2b2b_enabled = True
    for audience in ("internal_only", "b2b2b_exposed"):
        names = [name for name, value in audiences.items() if value == audience]
        if names:
            await db.execute(
                update(PhysicalTable)
                .where(PhysicalTable.data_source_id == source.id)
                .where(PhysicalTable.table_name.in_(names))
                .values(audience=audience)
            )

    visible = {name for name, value in audiences.items() if value == "b2b2b_exposed"}
    definitions, rows = await _definitions(db, source)
    await _set_audience(
        db,
        [row for d in plan_definition_visibility(definitions, visible).hide for row in rows[d.id]],
        "internal_only",
    )
    await db.commit()
    await semantic_cache.invalidate_workspace(principal.workspace_id)
    return await _response(db, source, policy_row, None)


@customer_setup_router.post(
    "/v1/sources/{source_id}/customer-setup/share", response_model=CustomerSetupResponse
)
async def share_definitions(
    source_id: UUID,
    req: ShareDefinitionsRequest,
    principal: InternalPrincipal,
    db: DbSession,
) -> CustomerSetupResponse:
    """Share chosen definitions with customers; only those on customer-visible tables qualify."""
    source, policy_row = await _load(db, principal, source_id)
    if not policy_row.b2b2b_enabled:
        raise HTTPException(
            status_code=409, detail="Save customer access before sharing definitions."
        )
    spec = build_tenant_policy_spec(policy_row)
    visible = {name for name, rule in spec.tables.items() if rule.mode != "blocked"}
    definitions, rows = await _definitions(db, source)
    shareable = {d.id for d in plan_definition_visibility(definitions, visible).shareable}
    requested = set(req.ids)
    if not requested <= shareable:
        raise HTTPException(
            status_code=409, detail="Some definitions read tables customers cannot see."
        )
    await _set_audience(db, [row for key in requested for row in rows[key]], "b2b2b_exposed")
    await db.commit()
    await semantic_cache.invalidate_workspace(principal.workspace_id)
    return await _response(db, source, policy_row, None)


async def _set_audience(
    db: AsyncSession, rows: list[tuple[DefinitionModel, UUID]], audience: Audience
) -> None:
    by_model: dict[DefinitionModel, list[UUID]] = defaultdict(list)
    for model, row_id in rows:
        by_model[model].append(row_id)
    for model, ids in by_model.items():
        await db.execute(update(model).where(model.id.in_(ids)).values(audience=audience))
