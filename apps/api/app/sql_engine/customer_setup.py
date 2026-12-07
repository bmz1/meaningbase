"""Customer access setup: pick a customer column, classify every table, keep definitions in step.

Pure functions over the schema profile, so the setup screen, its suggestions and the saved policy
share one implementation. Everything fails closed: a table nobody classified is hidden from
customers, a "filtered through" table needs a filtered parent and a join, and a definition is only
shareable when every table it reads is visible to customers.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from typing import Literal

import sqlglot
from pydantic import BaseModel
from sqlglot import exp
from sqlglot.errors import ParseError

from app.connectors.base import (
    INTERNAL_ONLY_PREFIXES,
    ProfiledTable,
    is_candidate_tenant_column,
)
from app.exceptions import ValidationDomainError
from app.sql_engine.guard import (
    ColumnFilterRule,
    Dialect,
    TableIsolationRule,
    TenantPolicySpec,
)
from app.types import Audience, TableIsolationMode

__all__ = [
    "CustomerSetupError",
    "DefinitionRef",
    "DefinitionVisibilityPlan",
    "TableAccessChoice",
    "TableSuggestion",
    "build_customer_policy",
    "customer_column_candidates",
    "definition_tables",
    "plan_definition_visibility",
    "suggest_table_access",
]

# A table this small with no customer column is treated as a lookup shared by every customer.
LOOKUP_MAX_ROWS = 1000


class CustomerSetupError(ValidationDomainError):
    """Raised when a customer access setup cannot be saved safely."""


class TableSuggestion(BaseModel):
    table: str
    mode: TableIsolationMode
    parent_table: str | None = None
    join_on: str | None = None
    reason: str


class TableAccessChoice(BaseModel):
    table: str
    mode: TableIsolationMode
    parent_table: str | None = None
    join_on: str | None = None


class DefinitionRef(BaseModel):
    """A business definition and the tables it reads, for visibility checks."""

    kind: Literal["concept", "metric", "rule", "relationship", "term"]
    id: str
    name: str
    audience: Audience
    tables: list[str]


def customer_column_candidates(tables: Iterable[ProfiledTable]) -> list[str]:
    """Columns that could identify a customer, best first.

    Named like a tenant key (account_id, org_id, …) first, then columns shared by several tables
    or used as a foreign key, which is how a customer id usually spreads through a schema.
    """
    tables = list(tables)
    seen_in: dict[str, int] = {}
    fk_columns: set[str] = set()
    for table in tables:
        for column in table.columns:
            name = column.column_name.lower()
            seen_in[name] = seen_in.get(name, 0) + 1
        fk_columns.update(fk.from_column.lower() for fk in table.foreign_keys)

    def rank(name: str) -> tuple[int, int, str]:
        hinted = is_candidate_tenant_column(name)
        return (0 if hinted else 1 if seen_in[name] > 1 else 2, -seen_in[name], name)

    candidates = [
        name
        for name in seen_in
        if is_candidate_tenant_column(name) or seen_in[name] > 1 or name in fk_columns
    ]
    return sorted(candidates, key=rank)


def suggest_table_access(
    tables: Iterable[ProfiledTable], customer_column: str
) -> list[TableSuggestion]:
    """A fail-closed suggestion per table for one customer column."""
    tables = list(tables)
    key = customer_column.lower()
    # Tables named as internal (internal_, admin_, audit_…) stay hidden even when they carry the
    # customer column: their contents are about customers, not for them.
    internal: dict[str, TableSuggestion] = {
        table.table_name.lower(): TableSuggestion(
            table=table.table_name.lower(),
            mode="blocked",
            reason="Its name marks it as internal.",
        )
        for table in tables
        if table.table_name.lower().startswith(INTERNAL_ONLY_PREFIXES)
    }
    by_name = {
        table.table_name.lower(): table
        for table in tables
        if table.table_name.lower() not in internal
    }
    filtered: set[str] = {
        name
        for name, table in by_name.items()
        if any(column.column_name.lower() == key for column in table.columns)
    }
    suggestions: dict[str, TableSuggestion] = {
        **internal,
        **{
            name: TableSuggestion(
                table=name, mode="direct", reason=f"Has the {customer_column} column."
            )
            for name in filtered
        },
    }

    # Tables that point at a filtered table inherit its customer, transitively.
    changed = True
    while changed:
        changed = False
        for name, table in by_name.items():
            if name in suggestions:
                continue
            fk = next((f for f in table.foreign_keys if f.to_table.lower() in filtered), None)
            if fk is None:
                continue
            parent = fk.to_table.lower()
            suggestions[name] = TableSuggestion(
                table=name,
                mode="inherited",
                parent_table=parent,
                join_on=f"{name}.{fk.from_column} = {parent}.{fk.to_column}",
                reason=f"Belongs to a {parent} row.",
            )
            filtered.add(name)
            changed = True

    # Lookups: small tables a filtered table points at, by foreign key or by a column named like
    # their primary key (schemas often omit foreign keys).
    filtered_columns = {
        column.column_name.lower() for name in filtered for column in by_name[name].columns
    }
    referenced_by_filtered = {
        fk.to_table.lower()
        for name in filtered
        for fk in by_name[name].foreign_keys
        if fk.to_table.lower() not in filtered
    }
    for name, table in by_name.items():
        if name in suggestions:
            continue
        small = table.row_count_estimate is None or table.row_count_estimate <= LOOKUP_MAX_ROWS
        key_columns = [c.column_name.lower() for c in table.columns if c.is_primary_key] or [
            c.column_name.lower() for c in table.columns[:1]
        ]
        shared_key = next((c for c in key_columns if c in filtered_columns), None)
        if small and (name in referenced_by_filtered or shared_key):
            suggestions[name] = TableSuggestion(
                table=name,
                mode="shared_reference",
                reason=f"Lookup table used by customer data{f' via {shared_key}' if shared_key else ''}.",
            )
        else:
            suggestions[name] = TableSuggestion(
                table=name,
                mode="blocked",
                reason=f"No {customer_column} column and no link to customer data.",
            )
    return [suggestions[name] for name in sorted(suggestions)]


def build_customer_policy(
    customer_column: str,
    choices: Iterable[TableAccessChoice],
    known_tables: Iterable[str],
) -> tuple[TenantPolicySpec, dict[str, Audience]]:
    """Validate the choices and build the tenant policy plus each table's audience.

    Tables without a choice are hidden. A filtered-through table must name a parent that is itself
    filtered (directly or through its own parent) and a join between them.
    """
    column = customer_column.strip()
    if not column:
        raise CustomerSetupError("Choose the column that identifies a customer.")
    claim = column.lower()
    known = {name.lower() for name in known_tables}
    chosen: dict[str, TableAccessChoice] = {}
    for choice in choices:
        name = choice.table.lower()
        if name not in known:
            raise CustomerSetupError(f"Unknown table: {choice.table}.")
        chosen[name] = choice

    rules: dict[str, TableIsolationRule] = {}
    for name in sorted(known):
        choice = chosen.get(name)
        mode: TableIsolationMode = choice.mode if choice else "blocked"
        if mode == "direct":
            rules[name] = TableIsolationRule(
                mode="direct", filters=[ColumnFilterRule(column=column, op="eq", claim=claim)]
            )
        elif mode == "inherited" and choice is not None:
            parent = (choice.parent_table or "").lower()
            if not parent or not (choice.join_on or "").strip():
                raise CustomerSetupError(f"{name}: choose the parent table and how they join.")
            rules[name] = TableIsolationRule(
                mode="inherited", parent_table=parent, join_on=choice.join_on
            )
        else:
            rules[name] = TableIsolationRule(mode=mode)

    for name, rule in rules.items():
        if rule.mode == "inherited" and not _reaches_direct(name, rules):
            raise CustomerSetupError(
                f"{name} is filtered through {rule.parent_table}, which is not filtered by customer."
            )
    if not any(rule.mode == "direct" for rule in rules.values()):
        raise CustomerSetupError(f"Mark at least one table as filtered by {column}.")

    audiences: dict[str, Audience] = {
        name: "internal_only" if rule.mode == "blocked" else "b2b2b_exposed"
        for name, rule in rules.items()
    }
    policy = TenantPolicySpec(strategy="row_column", required_claims=[claim], tables=rules)
    return policy, audiences


def _reaches_direct(name: str, rules: Mapping[str, TableIsolationRule]) -> bool:
    seen: set[str] = set()
    current: str | None = name
    while current is not None and current not in seen:
        seen.add(current)
        rule = rules.get(current)
        if rule is None or rule.mode == "blocked" or rule.mode == "shared_reference":
            return False
        if rule.mode == "direct":
            return True
        current = rule.parent_table
    return False


def definition_tables(sql: str | None, dialect: Dialect) -> list[str] | None:
    """Table names an SQL expression or predicate reads; None when it cannot be parsed."""
    if not sql or not sql.strip():
        return []
    try:
        tree = sqlglot.parse_one(sql, read=dialect)
    except ParseError:
        return None
    names = {table.name.lower() for table in tree.find_all(exp.Table) if table.name}
    names.update(column.table.lower() for column in tree.find_all(exp.Column) if column.table)
    return sorted(names)


class DefinitionVisibilityPlan(BaseModel):
    """Definitions that must be hidden now, and those an operator may choose to share."""

    hide: list[DefinitionRef]
    shareable: list[DefinitionRef]
    shared: int


def plan_definition_visibility(
    definitions: Iterable[DefinitionRef], visible_tables: set[str]
) -> DefinitionVisibilityPlan:
    """Shared definitions on a hidden table are hidden; others on visible tables may be shared.

    Hiding is automatic (fail closed). Sharing is never automatic: a metric on a visible table may
    still be deliberately internal, so the operator reviews and shares it explicitly.
    """
    hide: list[DefinitionRef] = []
    shareable: list[DefinitionRef] = []
    shared = 0
    for definition in definitions:
        readable = bool(definition.tables) and all(t in visible_tables for t in definition.tables)
        if definition.audience == "b2b2b_exposed":
            if readable:
                shared += 1
            else:
                hide.append(definition)
        elif readable:
            shareable.append(definition)
    return DefinitionVisibilityPlan(hide=hide, shareable=shareable, shared=shared)
