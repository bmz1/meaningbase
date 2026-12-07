from __future__ import annotations

import hashlib
import json
from abc import ABC, abstractmethod
from collections import Counter
from typing import Any

from pydantic import BaseModel, Field

from app.sql_engine.guard import ColumnFilterRule, TableIsolationRule, TenantPolicySpec

TENANT_FIELD_HINTS = (
    "tenant_id",
    "org_id",
    "organization_id",
    "account_id",
    "workspace_id",
    "company_id",
    "customer_id",
    "airline_org_id",
)

PII_COLUMN_HINTS = (
    "email",
    "phone",
    "ssn",
    "password",
    "secret",
    "token",
    "credit_card",
    "card_number",
    "address",
    "dob",
    "birth",
)

SHARED_REFERENCE_PREFIXES = ("ref_", "lookup_", "dim_geo", "dim_currency", "dim_country")
INTERNAL_ONLY_PREFIXES = ("internal_", "admin_", "sys_", "audit_", "billing_internal")


def is_candidate_tenant_column(column_name: str) -> bool:
    low = column_name.lower()
    return low in TENANT_FIELD_HINTS or low.endswith("_org_id") or low.endswith("_tenant_id")


def is_sensitive_pii_column(column_name: str) -> bool:
    low = column_name.lower()
    return any(hint in low for hint in PII_COLUMN_HINTS)


class ForeignKeyInfo(BaseModel):
    from_column: str
    to_table: str
    to_column: str


class ProfiledColumn(BaseModel):
    column_name: str
    data_type: str
    is_nullable: bool = True
    is_primary_key: bool = False
    is_candidate_tenant_field: bool = False
    sample_values: list[Any] = Field(default_factory=list)


class ProfiledTable(BaseModel):
    schema_name: str
    table_name: str
    row_count_estimate: int | None = None
    columns: list[ProfiledColumn] = Field(default_factory=list)
    foreign_keys: list[ForeignKeyInfo] = Field(default_factory=list)
    engine_metadata: dict[str, Any] = Field(default_factory=dict)


class QueryLogSample(BaseModel):
    sql_text: str
    execution_count: int = 1


class SchemaProfileResult(BaseModel):
    dialect: str
    tables: list[ProfiledTable] = Field(default_factory=list)
    query_samples: list[QueryLogSample] = Field(default_factory=list)
    schema_hash: str = ""

    def compute_hash(self) -> str:
        payload = [
            {
                "s": t.schema_name,
                "t": t.table_name,
                "cols": [(c.column_name, c.data_type, c.is_primary_key) for c in t.columns],
                "fks": [(fk.from_column, fk.to_table, fk.to_column) for fk in t.foreign_keys],
            }
            for t in self.tables
        ]
        digest = hashlib.sha256(json.dumps(payload, sort_keys=True).encode("utf-8")).hexdigest()
        return digest[:32]


def propose_tenant_policy(profile: SchemaProfileResult) -> tuple[TenantPolicySpec, dict[str, str]]:
    """Deterministically propose a fail-closed B2B2B TenantIsolationPolicy + table audiences.

    Returns: (TenantPolicySpec, audience_by_table)
    """
    rules: dict[str, TableIsolationRule] = {}
    audiences: dict[str, str] = {}
    detected_claims: list[str] = []
    direct_tables: set[str] = set()

    # One customer column for the whole schema: the tenant-like column most tables carry. A
    # per-table pick would key `customers` by customer_id and `invoices` by account_id, which needs
    # two claims and isolates nothing consistently.
    column_counts: Counter[str] = Counter(
        col.column_name.lower()
        for tbl in profile.tables
        if not tbl.table_name.lower().startswith(INTERNAL_ONLY_PREFIXES)
        for col in tbl.columns
        if col.is_candidate_tenant_field
    )
    customer_column = column_counts.most_common(1)[0][0] if column_counts else None

    # Pass 1: classify internal_only, shared_reference, and direct tenant tables
    for tbl in profile.tables:
        tname = tbl.table_name.lower()
        if tname.startswith(INTERNAL_ONLY_PREFIXES):
            rules[tname] = TableIsolationRule(mode="blocked")
            audiences[tname] = "internal_only"
            continue

        if tname.startswith(SHARED_REFERENCE_PREFIXES):
            rules[tname] = TableIsolationRule(mode="shared_reference")
            audiences[tname] = "b2b2b_exposed"
            continue

        tenant_cols = [
            c.column_name
            for c in tbl.columns
            if c.is_candidate_tenant_field and c.column_name.lower() == customer_column
        ]
        if tenant_cols:
            primary_claim = tenant_cols[0].lower()
            if primary_claim not in detected_claims:
                detected_claims.append(primary_claim)
            rules[tname] = TableIsolationRule(
                mode="direct",
                filters=[
                    ColumnFilterRule(column=tenant_cols[0], op="eq", claim=primary_claim),
                ],
            )
            audiences[tname] = "b2b2b_exposed"
            direct_tables.add(tname)

    # Pass 2: detect inherited child tables via foreign keys pointing to a direct table
    for tbl in profile.tables:
        tname = tbl.table_name.lower()
        if tname in rules:
            continue

        inherited_fk = next(
            (fk for fk in tbl.foreign_keys if fk.to_table.lower() in direct_tables),
            None,
        )
        if inherited_fk is not None:
            parent_name = inherited_fk.to_table.lower()
            rules[tname] = TableIsolationRule(
                mode="inherited",
                parent_table=parent_name,
                join_on=f"{tname}.{inherited_fk.from_column} = {parent_name}.{inherited_fk.to_column}",
            )
            audiences[tname] = "b2b2b_exposed"
        else:
            # Fail-closed default for unclassified tables!
            rules[tname] = TableIsolationRule(mode="blocked")
            audiences[tname] = "internal_only"

    policy = TenantPolicySpec(
        strategy="row_column",
        required_claims=detected_claims,
        tables=rules,
    )
    return policy, audiences


class DatabaseConnector(ABC):
    @abstractmethod
    async def profile_schema(self) -> SchemaProfileResult:
        ...

    @abstractmethod
    async def execute_readonly(
        self, sql: str, params: dict[str, Any], *, timeout_seconds: int = 15
    ) -> tuple[list[str], list[dict[str, Any]]]:
        ...
