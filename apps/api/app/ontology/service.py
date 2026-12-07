"""Core persistence & orchestration service for Data Sources, Profiling, Auto-Draft, and Ossie YAML."""

from __future__ import annotations

import json
from collections import Counter, defaultdict
from datetime import UTC, datetime
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import delete, func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.crypto import decrypt_secret, encrypt_secret
from app.config import get_settings
from app.connectors.base import (
    DatabaseConnector,
    ForeignKeyInfo,
    ProfiledColumn,
    ProfiledTable,
    SchemaProfileResult,
    propose_tenant_policy,
)
from app.connectors.clickhouse import ClickHouseConnector
from app.connectors.postgres import PostgresConnector
from app.db.models import (
    BusinessRule,
    Concept,
    DataSource,
    GoldenQuery,
    OntologyVersion,
    PhysicalColumn,
    PhysicalTable,
    Relationship,
    SqlAttribute,
    TenantIsolationPolicy,
    Term,
    Workspace,
)
from app.db.session import set_workspace_rls_context
from app.ontology.auto_drafter import (
    AutoDraftResult,
    DraftedBusinessRule,
    DraftedConcept,
    DraftedRelationship,
    DraftedSqlAttribute,
    DraftedTerm,
    draft_ontology_from_profile,
)
from app.ontology.indexer import index_ontology_version
from app.ontology.ossie_yaml import OssieOntologyDocument, export_ossie_yaml, parse_ossie_yaml
from app.sql_engine.cache import semantic_cache
from app.sql_engine.guard import TenantPolicySpec

__all__ = [
    "build_clickhouse_connector",
    "build_connector",
    "build_ossie_yaml_from_version",
    "build_tenant_policy_spec",
    "clone_ontology_version",
    "create_data_source",
    "ensure_workspace",
    "import_ossie_yaml_for_source",
    "load_cached_profile",
    "persist_ontology_draft",
    "persist_schema_profile",
    "publish_ontology_version",
    "resolve_concept_hierarchy_ids",
    "run_auto_draft_pipeline",
]


def build_tenant_policy_spec(policy_row: TenantIsolationPolicy) -> TenantPolicySpec:
    """Validate and construct a typed TenantPolicySpec from a persisted ORM row."""
    return TenantPolicySpec.model_validate(
        {
            "strategy": policy_row.strategy,
            "required_claims": policy_row.required_claims,
            "optional_claims": policy_row.optional_claims,
            "tables": policy_row.table_rules_json,
        }
    )


async def ensure_workspace(db: AsyncSession, workspace_id: UUID) -> Workspace:
    ws = await db.get(Workspace, workspace_id)
    if ws is None:
        ws = Workspace(
            id=workspace_id,
            name="Default Workspace",
            slug=f"ws-{str(workspace_id)[:8]}",
            plan="growth",
        )
        db.add(ws)
        await db.flush()
    return ws


def build_connector(source: DataSource) -> DatabaseConnector:
    decrypted = decrypt_secret(source.encrypted_dsn)
    if source.dialect == "postgres":
        schemas = tuple(source.connection_opts_json.get("schemas", ()))
        return PostgresConnector(dsn=decrypted, schemas=schemas)
    if source.dialect == "clickhouse":
        return build_clickhouse_connector(json.loads(decrypted))
    raise ValueError(f"Unsupported dialect: {source.dialect}")


def build_clickhouse_connector(config: dict[str, Any]) -> ClickHouseConnector:
    return ClickHouseConnector(
        host=config.get("host", "localhost"),
        port=int(config.get("port", 8123)),
        username=config.get("username", "default"),
        password=config.get("password", ""),
        database=config.get("database", "default"),
    )


async def create_data_source(
    db: AsyncSession,
    *,
    workspace_id: UUID,
    name: str,
    dialect: str,
    dsn_or_config: str | dict[str, Any],
    connection_opts: dict[str, Any] | None = None,
) -> DataSource:
    await ensure_workspace(db, workspace_id)
    raw_secret = (
        dsn_or_config if isinstance(dsn_or_config, str) else json.dumps(dsn_or_config)
    )
    source = DataSource(
        id=uuid4(),
        workspace_id=workspace_id,
        name=name,
        dialect=dialect,
        encrypted_dsn=encrypt_secret(raw_secret),
        connection_opts_json=connection_opts or {},
    )
    db.add(source)
    await db.flush()

    # Create default fail-closed B2B2B tenant policy
    policy = TenantIsolationPolicy(
        id=uuid4(),
        workspace_id=workspace_id,
        data_source_id=source.id,
        b2b2b_enabled=False,
        strategy="row_column",
        required_claims=[],
        optional_claims=[],
        table_rules_json={},
    )
    db.add(policy)
    await db.commit()
    await set_workspace_rls_context(db, workspace_id)
    await db.refresh(source)
    return source


async def persist_schema_profile(
    db: AsyncSession,
    source: DataSource,
    profile: SchemaProfileResult,
) -> tuple[TenantPolicySpec, dict[str, str]]:
    """Save profiled tables/columns and update proposed fail-closed TenantIsolationPolicy."""
    proposed_policy, audiences = propose_tenant_policy(profile)

    # Keep physical table identities stable so existing model definitions keep their lineage.
    existing_tables = {
        (table.schema_name, table.table_name): table
        for table in (
            await db.scalars(
                select(PhysicalTable).where(PhysicalTable.data_source_id == source.id)
            )
        ).all()
    }
    if existing_tables:
        await db.execute(
            delete(PhysicalColumn).where(
                PhysicalColumn.table_id.in_([table.id for table in existing_tables.values()])
            )
        )

    for tbl in profile.tables:
        tname = tbl.table_name.lower()
        pt = existing_tables.pop((tbl.schema_name, tbl.table_name), None)
        if pt is None:
            pt = PhysicalTable(
                id=uuid4(),
                workspace_id=source.workspace_id,
                data_source_id=source.id,
                schema_name=tbl.schema_name,
                table_name=tbl.table_name,
                audience=audiences.get(tname, "internal_only"),
            )
            db.add(pt)
        pt.row_count_estimate = tbl.row_count_estimate
        pt.engine_metadata_json = {
            **tbl.engine_metadata,
            "foreign_keys": [fk.model_dump() for fk in tbl.foreign_keys],
        }
        await db.flush()

        for col in tbl.columns:
            pc = PhysicalColumn(
                id=uuid4(),
                workspace_id=source.workspace_id,
                table_id=pt.id,
                column_name=col.column_name,
                data_type=col.data_type,
                is_nullable=col.is_nullable,
                is_primary_key=col.is_primary_key,
                is_candidate_tenant_field=col.is_candidate_tenant_field,
                sample_values_json=col.sample_values,
            )
            db.add(pc)

    if existing_tables:
        await db.execute(
            delete(PhysicalTable).where(
                PhysicalTable.id.in_([table.id for table in existing_tables.values()])
            )
        )

    source.schema_hash = profile.schema_hash or profile.compute_hash()
    source.last_profiled_at = datetime.now(UTC)

    # Update TenantIsolationPolicy if it has not been manually customized yet
    existing_policy = await db.scalar(
        select(TenantIsolationPolicy).where(TenantIsolationPolicy.data_source_id == source.id)
    )
    policy_tables_dict = {
        k: v.model_dump(mode="json") for k, v in proposed_policy.tables.items()
    }
    if existing_policy is None:
        db.add(
            TenantIsolationPolicy(
                id=uuid4(),
                workspace_id=source.workspace_id,
                data_source_id=source.id,
                b2b2b_enabled=bool(proposed_policy.required_claims),
                strategy=proposed_policy.strategy,
                required_claims=proposed_policy.required_claims,
                optional_claims=proposed_policy.optional_claims,
                table_rules_json=policy_tables_dict,
            )
        )
    elif not existing_policy.table_rules_json:
        existing_policy.b2b2b_enabled = bool(proposed_policy.required_claims)
        existing_policy.required_claims = proposed_policy.required_claims
        existing_policy.table_rules_json = policy_tables_dict

    await db.commit()
    return proposed_policy, audiences


async def load_cached_profile(db: AsyncSession, source: DataSource) -> SchemaProfileResult:
    """Load persisted tables and columns for a DataSource in 2 batched queries (no N+1)."""
    tables_rows = list(
        (
            await db.scalars(
                select(PhysicalTable)
                .where(PhysicalTable.data_source_id == source.id)
                .order_by(PhysicalTable.table_name)
            )
        ).all()
    )
    table_ids = [pt.id for pt in tables_rows]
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

    profiled_tables: list[ProfiledTable] = []
    for pt in tables_rows:
        col_rows = cols_by_table.get(pt.id, [])
        raw_fks = pt.engine_metadata_json.get("foreign_keys", [])
        fks = [ForeignKeyInfo.model_validate(fk) for fk in raw_fks]
        profiled_tables.append(
            ProfiledTable(
                schema_name=pt.schema_name,
                table_name=pt.table_name,
                row_count_estimate=pt.row_count_estimate,
                columns=[
                    ProfiledColumn(
                        column_name=c.column_name,
                        data_type=c.data_type,
                        is_nullable=c.is_nullable,
                        is_primary_key=c.is_primary_key,
                        is_candidate_tenant_field=c.is_candidate_tenant_field,
                        sample_values=list(c.sample_values_json or []),
                    )
                    for c in col_rows
                ],
                foreign_keys=fks,
                engine_metadata={
                    k: v for k, v in pt.engine_metadata_json.items() if k != "foreign_keys"
                },
            )
        )
    res = SchemaProfileResult(dialect=source.dialect, tables=profiled_tables)
    res.schema_hash = source.schema_hash or res.compute_hash()
    return res


def resolve_concept_hierarchy_ids(
    concepts: list[DraftedConcept],
) -> tuple[dict[str, UUID], list[tuple[DraftedConcept, UUID, UUID | None]]]:
    """Assign UUIDs in pass 1 and resolve parent_concept_id in pass 2 for arbitrary hierarchy depth."""
    id_by_name: dict[str, UUID] = {}
    assigned: list[tuple[DraftedConcept, UUID]] = []
    for c in concepts:
        cid = uuid4()
        id_by_name[c.name] = cid
        assigned.append((c, cid))

    resolved = [
        (c, cid, id_by_name.get(c.parent_concept_name) if c.parent_concept_name else None)
        for c, cid in assigned
    ]
    return id_by_name, resolved


async def persist_ontology_draft(
    db: AsyncSession,
    source: DataSource,
    draft: AutoDraftResult,
) -> tuple[OntologyVersion, dict[str, int]]:
    """Save a drafted ontology as a new OntologyVersion, index pgvector/tsvector, and snapshot Ossie YAML."""
    settings = get_settings()
    await db.execute(select(DataSource.id).where(DataSource.id == source.id).with_for_update())
    max_ver = await db.scalar(
        select(func.coalesce(func.max(OntologyVersion.version_num), 0)).where(
            OntologyVersion.data_source_id == source.id
        )
    )
    next_ver = int(max_ver or 0) + 1

    ossie_doc = OssieOntologyDocument(
        name=source.name,
        dialect=source.dialect,
        ontology_version=next_ver,
        embedding_model=settings.embedding_model,
        embedding_dim=settings.embedding_dimensions,
        entities=draft.concepts,
        terms=draft.terms,
        sql_attributes=draft.sql_attributes,
        business_rules=draft.business_rules,
        relationships=draft.relationships,
        tenant_isolation_policy=draft.proposed_tenant_policy,
    )
    ossie_yaml = export_ossie_yaml(ossie_doc)

    version = OntologyVersion(
        id=uuid4(),
        workspace_id=source.workspace_id,
        data_source_id=source.id,
        version_num=next_ver,
        status="draft",
        embedding_model=settings.embedding_model,
        embedding_dim=settings.embedding_dimensions,
        ossie_yaml_snapshot=ossie_yaml,
    )
    db.add(version)
    await db.flush()

    # Map physical table names -> IDs
    phys_tables = list(
        (await db.scalars(select(PhysicalTable).where(PhysicalTable.data_source_id == source.id))).all()
    )
    counts = Counter(pt.table_name.lower() for pt in phys_tables)
    table_id_by_name = {
        f"{pt.schema_name}.{pt.table_name}".lower(): pt.id for pt in phys_tables
    }
    table_id_by_name.update({
        pt.table_name.lower(): pt.id for pt in phys_tables if counts[pt.table_name.lower()] == 1
    })

    # Resolve arbitrary-depth parent_concept_id links before inserting
    concept_id_by_name, resolved_concepts = resolve_concept_hierarchy_ids(draft.concepts)
    # Insert concepts with parent_concept_id=None first, then link parents to satisfy FK constraints regardless of order
    concept_rows: list[tuple[Concept, UUID | None]] = []
    for c, cid, parent_id in resolved_concepts:
        row = Concept(
            id=cid,
            workspace_id=source.workspace_id,
            version_id=version.id,
            name=c.name,
            description=c.description,
            parent_concept_id=None,
            subtype_filter_sql=c.subtype_filter_sql,
            primary_table_id=table_id_by_name.get(c.primary_table.lower()),
            audience=c.audience,
            status="draft",
        )
        db.add(row)
        concept_rows.append((row, parent_id))
    await db.flush()

    for row, parent_id in concept_rows:
        if parent_id is not None:
            row.parent_concept_id = parent_id
    await db.flush()

    for t in draft.terms:
        target_cid = concept_id_by_name.get(t.target_concept_name)
        if not target_cid:
            continue
        db.add(
            Term(
                id=uuid4(),
                workspace_id=source.workspace_id,
                version_id=version.id,
                term=t.term,
                synonyms=t.synonyms,
                target_type="concept",
                target_id=target_cid,
                audience=t.audience,
                status="draft",
            )
        )

    for a in draft.sql_attributes:
        db.add(
            SqlAttribute(
                id=uuid4(),
                workspace_id=source.workspace_id,
                version_id=version.id,
                concept_id=concept_id_by_name.get(a.concept_name),
                name=a.name,
                description=a.description,
                sql_expression=a.sql_expression,
                aggregation_type=a.aggregation_type,
                dialect=source.dialect,
                audience=a.audience,
                status="draft",
            )
        )

    for r in draft.business_rules:
        applied_ids = [
            concept_id_by_name[cname]
            for cname in r.applies_to_concepts
            if cname in concept_id_by_name
        ]
        db.add(
            BusinessRule(
                id=uuid4(),
                workspace_id=source.workspace_id,
                version_id=version.id,
                name=r.name,
                description=r.description,
                sql_predicate=r.sql_predicate,
                applies_to_concept_ids=applied_ids,
                audience=r.audience,
                status="draft",
            )
        )

    for rel in draft.relationships:
        from_id = concept_id_by_name.get(rel.from_concept_name)
        to_id = concept_id_by_name.get(rel.to_concept_name)
        if not from_id or not to_id:
            continue
        db.add(
            Relationship(
                id=uuid4(),
                workspace_id=source.workspace_id,
                version_id=version.id,
                from_concept_id=from_id,
                to_concept_id=to_id,
                relation_name=rel.relation_name,
                join_sql=rel.join_sql,
                cardinality=rel.cardinality,
                audience=rel.audience,
                status="draft",
            )
        )

    await db.flush()
    index_stats = await index_ontology_version(db, version.id)
    await db.commit()
    await set_workspace_rls_context(db, version.workspace_id)
    await db.refresh(version)
    return version, index_stats


async def run_auto_draft_pipeline(
    db: AsyncSession,
    source: DataSource,
    *,
    force_heuristic: bool = False,
    model_override: str | None = None,
) -> tuple[OntologyVersion, AutoDraftResult, dict[str, int]]:
    profile = await load_cached_profile(db, source)
    if not profile.tables:
        connector = build_connector(source)
        profile = await connector.profile_schema()
        await persist_schema_profile(db, source, profile)
        await set_workspace_rls_context(db, source.workspace_id)

    draft = await draft_ontology_from_profile(
        profile,
        model_override=model_override,
        force_heuristic=force_heuristic,
    )
    version, index_stats = await persist_ontology_draft(db, source, draft)
    return version, draft, index_stats


async def import_ossie_yaml_for_source(
    db: AsyncSession,
    source: DataSource,
    raw_yaml: str,
) -> tuple[OntologyVersion, dict[str, int]]:
    doc = parse_ossie_yaml(raw_yaml)
    policy = doc.tenant_isolation_policy or TenantPolicySpec()
    draft = AutoDraftResult(
        draft_mode="heuristic_fallback",
        model_used="ossie-yaml-import",
        concepts=doc.entities,
        terms=doc.terms,
        sql_attributes=doc.sql_attributes,
        business_rules=doc.business_rules,
        relationships=doc.relationships,
        proposed_tenant_policy=policy,
        table_audiences={
            k: ("internal_only" if v.mode == "blocked" else "b2b2b_exposed")
            for k, v in policy.tables.items()
        },
    )
    return await persist_ontology_draft(db, source, draft)


async def clone_ontology_version(
    db: AsyncSession,
    source_version: OntologyVersion,
) -> tuple[OntologyVersion, dict[str, int]]:
    """Fork an existing ontology version into a new editable draft preserving all edits & examples."""
    max_num = await db.scalar(
        select(func.coalesce(func.max(OntologyVersion.version_num), 0)).where(
            OntologyVersion.data_source_id == source_version.data_source_id,
            OntologyVersion.workspace_id == source_version.workspace_id,
        )
    )
    new_version = OntologyVersion(
        id=uuid4(),
        workspace_id=source_version.workspace_id,
        data_source_id=source_version.data_source_id,
        version_num=int(max_num or 0) + 1,
        status="draft",
        embedding_model=source_version.embedding_model,
        embedding_dim=source_version.embedding_dim,
    )
    db.add(new_version)
    await db.flush()

    concepts = list(
        (await db.scalars(select(Concept).where(Concept.version_id == source_version.id))).all()
    )
    terms = list(
        (await db.scalars(select(Term).where(Term.version_id == source_version.id))).all()
    )
    attrs = list(
        (
            await db.scalars(
                select(SqlAttribute).where(SqlAttribute.version_id == source_version.id)
            )
        ).all()
    )
    rules = list(
        (
            await db.scalars(
                select(BusinessRule).where(BusinessRule.version_id == source_version.id)
            )
        ).all()
    )
    rels = list(
        (
            await db.scalars(
                select(Relationship).where(Relationship.version_id == source_version.id)
            )
        ).all()
    )
    golden_queries = list(
        (
            await db.scalars(
                select(GoldenQuery).where(GoldenQuery.version_id == source_version.id)
            )
        ).all()
    )

    concept_map: dict[UUID, UUID] = {}
    cloned_concepts: list[tuple[Concept, UUID | None]] = []
    for c in concepts:
        new_id = uuid4()
        concept_map[c.id] = new_id
        clone = Concept(
            id=new_id,
            workspace_id=c.workspace_id,
            version_id=new_version.id,
            name=c.name,
            description=c.description,
            parent_concept_id=None,
            subtype_filter_sql=c.subtype_filter_sql,
            primary_table_id=c.primary_table_id,
            audience=c.audience,
            status=c.status,
            embedding=c.embedding,
        )
        db.add(clone)
        cloned_concepts.append((clone, c.parent_concept_id))
    await db.flush()

    for clone, old_parent_id in cloned_concepts:
        if old_parent_id is not None:
            clone.parent_concept_id = concept_map.get(old_parent_id)

    attr_map: dict[UUID, UUID] = {}
    for a in attrs:
        new_id = uuid4()
        attr_map[a.id] = new_id
        db.add(
            SqlAttribute(
                id=new_id,
                workspace_id=a.workspace_id,
                version_id=new_version.id,
                concept_id=concept_map.get(a.concept_id) if a.concept_id else None,
                name=a.name,
                description=a.description,
                sql_expression=a.sql_expression,
                aggregation_type=a.aggregation_type,
                dialect=a.dialect,
                audience=a.audience,
                status=a.status,
                embedding=a.embedding,
            )
        )

    rule_map: dict[UUID, UUID] = {}
    for r in rules:
        new_id = uuid4()
        rule_map[r.id] = new_id
        db.add(
            BusinessRule(
                id=new_id,
                workspace_id=r.workspace_id,
                version_id=new_version.id,
                name=r.name,
                description=r.description,
                sql_predicate=r.sql_predicate,
                applies_to_concept_ids=[
                    concept_map[cid] for cid in r.applies_to_concept_ids if cid in concept_map
                ],
                audience=r.audience,
                status=r.status,
                embedding=r.embedding,
            )
        )

    all_target_ids = {**concept_map, **attr_map, **rule_map}
    for t in terms:
        db.add(
            Term(
                id=uuid4(),
                workspace_id=t.workspace_id,
                version_id=new_version.id,
                term=t.term,
                synonyms=list(t.synonyms),
                target_type=t.target_type,
                target_id=all_target_ids.get(t.target_id, t.target_id),
                audience=t.audience,
                status=t.status,
                embedding=t.embedding,
            )
        )

    cloned_rels = 0
    for rel in rels:
        new_from = concept_map.get(rel.from_concept_id)
        new_to = concept_map.get(rel.to_concept_id)
        if new_from is None or new_to is None:
            continue
        cloned_rels += 1
        db.add(
            Relationship(
                id=uuid4(),
                workspace_id=rel.workspace_id,
                version_id=new_version.id,
                from_concept_id=new_from,
                to_concept_id=new_to,
                relation_name=rel.relation_name,
                join_sql=rel.join_sql,
                cardinality=rel.cardinality,
                audience=rel.audience,
                status=rel.status,
            )
        )

    for gq in golden_queries:
        db.add(
            GoldenQuery(
                id=uuid4(),
                workspace_id=gq.workspace_id,
                version_id=new_version.id,
                execution_mode=gq.execution_mode,
                question=gq.question,
                certified_sql=gq.certified_sql,
                dialect=gq.dialect,
                expected_concepts=[
                    concept_map[cid] for cid in gq.expected_concepts if cid in concept_map
                ],
                embedding=gq.embedding,
            )
        )

    await db.flush()
    await index_ontology_version(db, new_version.id)
    await db.commit()
    await set_workspace_rls_context(db, source_version.workspace_id)
    await db.refresh(new_version)
    return new_version, {
        "concepts": len(concepts),
        "terms": len(terms),
        "sql_attributes": len(attrs),
        "business_rules": len(rules),
        "relationships": cloned_rels,
        "golden_queries": len(golden_queries),
    }


async def publish_ontology_version(
    db: AsyncSession,
    version: OntologyVersion,
    *,
    published_by: str,
) -> OntologyVersion:
    """Certify all items in the version via bulk UPDATEs, refresh Ossie snapshot, and invalidate cache."""
    for model_cls in (Concept, Term, SqlAttribute, BusinessRule, Relationship):
        await db.execute(
            update(model_cls)
            .where(model_cls.version_id == version.id)
            .values(status="certified")
        )

    version.status = "published"
    version.published_by = published_by
    version.published_at = datetime.now(UTC)
    version.ossie_yaml_snapshot = None
    await db.flush()
    version.ossie_yaml_snapshot = await build_ossie_yaml_from_version(
        db, version, use_snapshot=False
    )
    await db.commit()
    await set_workspace_rls_context(db, version.workspace_id)
    await db.refresh(version)
    await semantic_cache.invalidate_workspace(version.workspace_id)
    return version


async def build_ossie_yaml_from_version(
    db: AsyncSession,
    version: OntologyVersion,
    *,
    use_snapshot: bool = True,
) -> str:
    if use_snapshot and version.ossie_yaml_snapshot:
        return version.ossie_yaml_snapshot

    source = await db.get(DataSource, version.data_source_id)
    concepts = list((await db.scalars(select(Concept).where(Concept.version_id == version.id))).all())
    id_to_name = {c.id: c.name for c in concepts}
    tables = list(
        (
            await db.scalars(
                select(PhysicalTable).where(PhysicalTable.data_source_id == version.data_source_id)
            )
        ).all()
    )
    table_name_by_id = {t.id: t.table_name for t in tables}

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
    policy_row = await db.scalar(
        select(TenantIsolationPolicy).where(
            TenantIsolationPolicy.data_source_id == version.data_source_id
        )
    )
    policy = build_tenant_policy_spec(policy_row) if policy_row else None

    doc = OssieOntologyDocument(
        name=source.name if source else "ontology",
        dialect=source.dialect if source else "postgres",
        ontology_version=version.version_num,
        embedding_model=version.embedding_model,
        embedding_dim=version.embedding_dim,
        entities=[
            DraftedConcept.model_validate(
                {
                    "name": c.name,
                    "description": c.description,
                    "primary_table": (
                        table_name_by_id.get(c.primary_table_id, "")
                        if c.primary_table_id
                        else ""
                    ),
                    "parent_concept_name": (
                        id_to_name.get(c.parent_concept_id) if c.parent_concept_id else None
                    ),
                    "subtype_filter_sql": c.subtype_filter_sql,
                    "audience": c.audience,
                }
            )
            for c in concepts
        ],
        terms=[
            DraftedTerm.model_validate(
                {
                    "term": t.term,
                    "synonyms": t.synonyms,
                    "target_concept_name": id_to_name.get(t.target_id, ""),
                    "audience": t.audience,
                }
            )
            for t in terms
        ],
        sql_attributes=[
            DraftedSqlAttribute.model_validate(
                {
                    "name": a.name,
                    "description": a.description,
                    "concept_name": id_to_name.get(a.concept_id, "") if a.concept_id else "",
                    "sql_expression": a.sql_expression,
                    "aggregation_type": a.aggregation_type,
                    "audience": a.audience,
                }
            )
            for a in attrs
        ],
        business_rules=[
            DraftedBusinessRule.model_validate(
                {
                    "name": r.name,
                    "description": r.description,
                    "sql_predicate": r.sql_predicate,
                    "applies_to_concepts": [
                        id_to_name[cid] for cid in r.applies_to_concept_ids if cid in id_to_name
                    ],
                    "audience": r.audience,
                }
            )
            for r in rules
        ],
        relationships=[
            DraftedRelationship.model_validate(
                {
                    "from_concept_name": id_to_name.get(rel.from_concept_id, ""),
                    "to_concept_name": id_to_name.get(rel.to_concept_id, ""),
                    "relation_name": rel.relation_name,
                    "join_sql": rel.join_sql,
                    "cardinality": rel.cardinality,
                    "audience": rel.audience,
                }
            )
            for rel in rels
        ],
        tenant_isolation_policy=policy,
    )
    return export_ossie_yaml(doc)
