"""PydanticAI Auto-Ontology Drafter (NVIDIA Auto-Ontology pattern + B2B2B tenant policy)."""

from __future__ import annotations

import logging
import re
from typing import Literal

from pydantic import BaseModel, Field
from pydantic_ai.exceptions import ModelAuthenticationError, ModelHTTPError

from app.connectors.base import SchemaProfileResult, propose_tenant_policy
from app.exceptions import ExternalServiceError
from app.llm.providers import LlmClient
from app.ontology.draft_repair import link_concept_tables
from app.sql_engine.guard import TenantPolicySpec
from app.types import AggregationType, Audience, Cardinality

logger = logging.getLogger(__name__)


class DraftedConcept(BaseModel):
    name: str
    description: str
    primary_table: str
    parent_concept_name: str | None = None
    subtype_filter_sql: str | None = None
    audience: Audience = "b2b2b_exposed"


class DraftedTerm(BaseModel):
    term: str
    synonyms: list[str] = Field(default_factory=list)
    target_concept_name: str
    audience: Audience = "b2b2b_exposed"


class DraftedSqlAttribute(BaseModel):
    name: str
    description: str
    concept_name: str
    sql_expression: str
    aggregation_type: AggregationType = "measure"
    audience: Audience = "b2b2b_exposed"


class DraftedBusinessRule(BaseModel):
    name: str
    description: str
    sql_predicate: str
    applies_to_concepts: list[str] = Field(default_factory=list)
    audience: Audience = "b2b2b_exposed"


class DraftedRelationship(BaseModel):
    from_concept_name: str
    to_concept_name: str
    relation_name: str
    join_sql: str
    cardinality: Cardinality = "1:N"
    audience: Audience = "b2b2b_exposed"


class LlmOntologyDraft(BaseModel):
    concepts: list[DraftedConcept] = Field(default_factory=list)
    terms: list[DraftedTerm] = Field(default_factory=list)
    sql_attributes: list[DraftedSqlAttribute] = Field(default_factory=list)
    business_rules: list[DraftedBusinessRule] = Field(default_factory=list)
    relationships: list[DraftedRelationship] = Field(default_factory=list)


class AutoDraftResult(BaseModel):
    draft_mode: Literal["llm", "heuristic_fallback"]
    model_used: str
    concepts: list[DraftedConcept]
    terms: list[DraftedTerm]
    sql_attributes: list[DraftedSqlAttribute]
    business_rules: list[DraftedBusinessRule]
    relationships: list[DraftedRelationship]
    proposed_tenant_policy: TenantPolicySpec
    table_audiences: dict[str, str]


SYSTEM_PROMPT = """You are an expert semantic data architect drafting a governed business ontology
from a relational or ClickHouse database schema (following the NVIDIA Auto-Ontology methodology).

Rules:
1. Convert physical tables into clear business Concepts (e.g., `tbl_booking` -> `Booking`).
   Every concept's `primary_table` MUST be exactly one profiled table as `schema.table`
   (e.g., `public.tbl_booking`); never leave it empty or use a display name. Subtypes use
   their parent's table.
2. When a low-cardinality column has meaningful domain enum values in `sample_values`
   (e.g., `cabin_class` = ['FIRST', 'BUSINESS', 'ECONOMY'] or `person_type` = ['passenger', 'employee']),
   draft explicit Subtype Concepts with `parent_concept_name` and `subtype_filter_sql`.
3. Draft Terms with natural business synonyms analysts or customers actually say.
4. Draft reusable `sql_attributes` (metrics/measures like Total Fare, Avg Delay Minutes) using valid SQL
   for the source dialect.
5. Draft `business_rules` for obvious domain constraints (e.g., connection time vs min_connection_minutes).
6. Draft verified `relationships` from foreign keys (or inferred keys in ClickHouse).
7. Mark tables starting with `internal_` or `admin_` as `audience = "internal_only"`;
   customer-facing operational tables as `audience = "b2b2b_exposed"`.
"""


def _humanize_table_name(table_name: str) -> str:
    clean = re.sub(r"^(tbl_|ref_|dim_|fact_)", "", table_name.lower())
    words = [w for w in clean.split("_") if w]
    return " ".join(w.capitalize() for w in words) or table_name


def draft_ontology_heuristic(profile: SchemaProfileResult) -> AutoDraftResult:
    """Deterministic zero-key drafter so profiling & ontology Studio work offline/locally."""
    policy, audiences = propose_tenant_policy(profile)

    concepts: list[DraftedConcept] = []
    terms: list[DraftedTerm] = []
    sql_attributes: list[DraftedSqlAttribute] = []
    business_rules: list[DraftedBusinessRule] = []
    relationships: list[DraftedRelationship] = []

    table_to_concept: dict[str, str] = {}

    for tbl in profile.tables:
        tname = tbl.table_name.lower()
        aud: Audience = (
            "internal_only" if audiences.get(tname) == "internal_only" else "b2b2b_exposed"
        )
        cname = _humanize_table_name(tname)
        table_to_concept[tname] = cname

        col_names = [c.column_name for c in tbl.columns]
        concepts.append(
            DraftedConcept(
                name=cname,
                description=f"Auto-drafted concept backed by {tbl.schema_name}.{tbl.table_name} "
                f"({len(col_names)} columns).",
                primary_table=tname,
                audience=aud,
            )
        )
        terms.append(
            DraftedTerm(
                term=cname.lower(),
                synonyms=[tname, cname.lower() + "s"],
                target_concept_name=cname,
                audience=aud,
            )
        )

        # Discover subtypes from low-cardinality categorical sample values
        for col in tbl.columns:
            col_low = col.column_name.lower()
            if (
                not col.is_candidate_tenant_field
                and col.sample_values
                and 2 <= len(col.sample_values) <= 5
                and any(k in col_low for k in ("class", "type", "tier", "category"))
            ):
                for val in col.sample_values[:3]:
                    val_str = str(val)
                    sub_name = f"{val_str.title()} {cname}"
                    concepts.append(
                        DraftedConcept(
                            name=sub_name,
                            description=f"Auto-drafted subtype of {cname} where {col.column_name} = '{val_str}'.",
                            primary_table=tname,
                            parent_concept_name=cname,
                            subtype_filter_sql=f"{col.column_name} = '{val_str}'",
                            audience=aud,
                        )
                    )

            # Draft aggregate metrics for numeric measure columns
            dtype_low = col.data_type.lower()
            if (
                not col.is_primary_key
                and not col_low.endswith("_id")
                and any(n in dtype_low for n in ("numeric", "decimal", "float", "int32", "uint64"))
                and any(
                    m in col_low
                    for m in ("fare", "amount", "mrr", "cost", "delay", "minutes", "revenue")
                )
            ):
                agg = "AVG" if "delay" in col_low or "minutes" in col_low else "SUM"
                metric_name = (
                    f"{'Average' if agg == 'AVG' else 'Total'} {_humanize_table_name(col_low)}"
                )
                sql_attributes.append(
                    DraftedSqlAttribute(
                        name=metric_name,
                        description=f"{agg} of {tname}.{col.column_name}",
                        concept_name=cname,
                        sql_expression=f"{agg}({tname}.{col.column_name})",
                        aggregation_type="measure",
                        audience=aud,
                    )
                )

    # Draft verified join relationships from Foreign Keys
    for tbl in profile.tables:
        tname = tbl.table_name.lower()
        from_concept = table_to_concept.get(tname)
        if not from_concept:
            continue
        for fk in tbl.foreign_keys:
            to_table = fk.to_table.lower()
            to_concept = table_to_concept.get(to_table)
            if not to_concept:
                continue
            rel_aud: Audience = (
                "internal_only"
                if audiences.get(tname) == "internal_only"
                or audiences.get(to_table) == "internal_only"
                else "b2b2b_exposed"
            )
            relationships.append(
                DraftedRelationship(
                    from_concept_name=from_concept,
                    to_concept_name=to_concept,
                    relation_name=f"has_{to_concept.lower().replace(' ', '_')}",
                    join_sql=f"{tname}.{fk.from_column} = {to_table}.{fk.to_column}",
                    cardinality="N:1",
                    audience=rel_aud,
                )
            )

    # Detect airline connection-time rule pattern if matching columns exist
    all_cols = {c.column_name.lower() for tbl in profile.tables for c in tbl.columns}
    if {"departure_time", "arrival_time", "min_connection_minutes"}.issubset(all_cols):
        business_rules.append(
            DraftedBusinessRule(
                name="At-Risk Connection",
                description=(
                    "Connection gap between consecutive flight segments is shorter than "
                    "the airport's min_connection_minutes threshold."
                ),
                sql_predicate=(
                    "EXTRACT(EPOCH FROM (f_next.departure_time - f_prev.arrival_time)) / 60 "
                    "< ref_airports.min_connection_minutes"
                ),
                applies_to_concepts=[
                    c for c in ("Booking", "Flight") if c in table_to_concept.values()
                ],
                audience="b2b2b_exposed",
            )
        )

    return AutoDraftResult(
        draft_mode="heuristic_fallback",
        model_used="deterministic-profiler-v1",
        concepts=concepts,
        terms=terms,
        sql_attributes=sql_attributes,
        business_rules=business_rules,
        relationships=relationships,
        proposed_tenant_policy=policy,
        table_audiences=audiences,
    )


async def draft_ontology_from_profile(
    profile: SchemaProfileResult,
    *,
    model_override: str | None = None,
    force_heuristic: bool = False,
    llm_client: LlmClient | None = None,
) -> AutoDraftResult:
    """Draft an ontology + B2B2B tenant policy via pluggable `LlmClient` (or heuristic fallback)."""
    if force_heuristic:
        return draft_ontology_heuristic(profile)

    client = llm_client or LlmClient("draft_ontology", override_slug=model_override)
    if not client.is_configured:
        return draft_ontology_heuristic(profile)

    policy, audiences = propose_tenant_policy(profile)

    schema_prompt = (
        f"Source Dialect: {profile.dialect}\n"
        f"Profiled Schema JSON:\n{profile.model_dump_json(indent=2)}\n\n"
        f"Pre-detected B2B2B Table Audiences:\n{audiences}\n\n"
        "Generate a clean, practical draft ontology covering all tables."
    )
    try:
        draft = await client.generate_structured(
            output_type=LlmOntologyDraft,
            system_prompt=SYSTEM_PROMPT,
            user_prompt=schema_prompt,
        )
    except ModelAuthenticationError as exc:
        status_code = exc.status_code if isinstance(exc, ModelHTTPError) else None
        logger.warning(
            "Draft model %s rejected the request (status %s)", client.model_slug, status_code
        )
        metadata = exc.body.get("metadata") if isinstance(exc.body, dict) else None
        reason = metadata.get("raw") if isinstance(metadata, dict) else None
        if (
            client.provider_name == "openrouter"
            and isinstance(reason, str)
            and "not available in your region" in reason.lower()
        ):
            message = f"OpenRouter restricted {client.model_slug.removeprefix('openrouter:')} in your region. Choose another generation model in Settings."
        elif status_code == 401:
            message = f"The provider rejected the API credentials for {client.model_slug}. Check the server API key."
        else:
            message = f"The provider denied access to {client.model_slug}. Check model access or choose another generation model in Settings."
        raise ExternalServiceError(message) from exc

    concepts, unresolved = link_concept_tables(draft.concepts, profile)
    if concepts and len(unresolved) == len(concepts):
        logger.warning(
            "Draft model %s linked no concept to a profiled table; using the heuristic draft",
            client.model_slug,
        )
        return draft_ontology_heuristic(profile)
    if unresolved:
        logger.warning(
            "Draft model %s left %d concept(s) without a table: %s",
            client.model_slug,
            len(unresolved),
            ", ".join(unresolved),
        )

    return AutoDraftResult(
        draft_mode="llm",
        model_used=client.model_slug,
        concepts=concepts,
        terms=draft.terms,
        sql_attributes=draft.sql_attributes,
        business_rules=draft.business_rules,
        relationships=draft.relationships,
        proposed_tenant_policy=policy,
        table_audiences=audiences,
    )
