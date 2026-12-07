"""Fail-closed sqlglot AST Guard & CTE-Shadowing Rewriter (PostgreSQL & ClickHouse).

Enforces defense-in-depth for both Internal and B2B2B Text-to-SQL execution:
1. Single read-only statement (SELECT / UNION / CTE) only.
2. Blocks system schemas (pg_*, information_schema, system.*) and dangerous
   ClickHouse/Postgres external table functions (url, remote, s3, file, etc.).
3. Rejects reserved `__scoped_*` CTE names to prevent shadowing collisions.
4. In B2B2B mode: fail-closed allowlist against TenantIsolationPolicy. Every
   `direct` and `inherited` table referenced anywhere in the AST (main query,
   subqueries, CTEs, UNIONs) is deterministically rewritten to read from an
   injected top-level `__scoped_<table>` CTE bound with parameterized claims.
5. Enforces a hard row LIMIT cap across both SELECT and set-operation roots.
"""

from __future__ import annotations

import hashlib
from typing import Any, Literal

import sqlglot
from pydantic import BaseModel, Field
from sqlglot import exp
from sqlglot.errors import SqlglotError
from sqlglot.optimizer.scope import traverse_scope

from app.config import get_settings
from app.exceptions import SqlGuardError
from app.types import Dialect, ExecutionMode, IsolationStrategy, TableIsolationMode

__all__ = [
    "ColumnFilterRule",
    "Dialect",
    "ExecutionMode",
    "GuardedSqlResult",
    "IsolationStrategy",
    "SqlGuardError",
    "TableIsolationMode",
    "TableIsolationRule",
    "TenantPolicySpec",
    "guard_and_rewrite_sql",
]

RESERVED_CTE_PREFIX = "__scoped_"
FORBIDDEN_SCHEMAS = frozenset({"pg_catalog", "information_schema", "system"})
FORBIDDEN_TABLE_PREFIXES = ("pg_",)
FORBIDDEN_FUNCTIONS = frozenset(
    {
        "url",
        "remote",
        "remotesecure",
        "file",
        "s3",
        "s3cluster",
        "gcs",
        "hdfs",
        "postgresql",
        "mysql",
        "odbc",
        "jdbc",
        "sqlite",
        "mongodb",
        "input",
        "cluster",
        "clusterallreplicas",
        "pg_read_file",
        "pg_read_binary_file",
        "pg_ls_dir",
        "lo_import",
        "lo_export",
        "dblink",
    }
)


class ColumnFilterRule(BaseModel):
    column: str
    op: Literal["eq", "in"] = "eq"
    claim: str
    optional: bool = False


class TableIsolationRule(BaseModel):
    mode: TableIsolationMode = "blocked"
    filters: list[ColumnFilterRule] = Field(default_factory=list)
    parent_table: str | None = None
    join_on: str | None = None  # e.g. "tbl_booking_segments.booking_id = tbl_booking.id"


class TenantPolicySpec(BaseModel):
    strategy: IsolationStrategy = "row_column"
    required_claims: list[str] = Field(default_factory=list)
    optional_claims: list[str] = Field(default_factory=list)
    tables: dict[str, TableIsolationRule] = Field(default_factory=dict)


class GuardedSqlResult(BaseModel):
    original_sql: str
    guarded_sql: str
    dialect: Dialect
    execution_mode: ExecutionMode
    referenced_tables: list[str]
    scoped_tables: list[str]
    bound_params: dict[str, Any]
    scoped_sql_hash: str


def _normalize_table_name(table: exp.Table) -> str:
    return table.name.lower()


def _check_forbidden_nodes(ast: exp.Expr) -> None:
    # Block anything outside read queries (SELECT / UNION / INTERSECT / EXCEPT)
    allowed_roots = (exp.Select, exp.Union, exp.Intersect, exp.Except)
    if not isinstance(ast, allowed_roots):
        raise SqlGuardError(f"Only read-only SELECT queries are allowed (got {type(ast).__name__}).")

    # Block INTO OUTFILE / SELECT INTO / FOR UPDATE locking
    if ast.find(exp.Into) or ast.find(exp.Lock):
        raise SqlGuardError("SELECT INTO / OUTFILE / locking clauses are prohibited.")

    # Block reserved CTE prefix so user/LLM SQL can never collide with or shadow __scoped_* CTEs
    for cte in ast.find_all(exp.CTE):
        cte_name = (cte.alias_or_name or "").lower()
        if cte_name.startswith(RESERVED_CTE_PREFIX):
            raise SqlGuardError(
                f"CTE name '{cte_name}' uses reserved prefix '{RESERVED_CTE_PREFIX}'."
            )

    # Block dangerous functions (ClickHouse url/remote/s3/file, Postgres pg_read_file/dblink)
    for func_node in ast.find_all(exp.Anonymous, exp.Func):
        func_name = (
            func_node.name if isinstance(func_node, exp.Anonymous) else func_node.sql_name()
        ).lower()
        if func_name in FORBIDDEN_FUNCTIONS:
            raise SqlGuardError(f"Forbidden SQL function detected: {func_name}()")

    # Block system catalog & internal schema probing
    for tbl in ast.find_all(exp.Table):
        schema_name = (tbl.db or "").lower()
        table_name = tbl.name.lower()
        if schema_name in FORBIDDEN_SCHEMAS:
            raise SqlGuardError(f"Access to system schema '{schema_name}' is forbidden.")
        if any(table_name.startswith(prefix) for prefix in FORBIDDEN_TABLE_PREFIXES):
            raise SqlGuardError(f"Access to system table '{table_name}' is forbidden.")
        if table_name.startswith(RESERVED_CTE_PREFIX):
            raise SqlGuardError(
                f"Direct reference to reserved table '{table_name}' is prohibited."
            )


def _build_predicate_expr(
    table_alias: str,
    filters: list[ColumnFilterRule],
    claims: dict[str, Any],
    bound_params: dict[str, Any],
) -> exp.Expr:
    predicates: list[exp.Expr] = []

    for rule in filters:
        if rule.claim not in claims or claims[rule.claim] is None:
            if rule.optional:
                continue
            raise SqlGuardError(f"Missing required tenant claim '{rule.claim}'.")

        claim_value = claims[rule.claim]
        param_key = f"claim_{rule.claim}"
        col_expr = exp.column(rule.column, table=table_alias)

        if rule.op == "eq":
            bound_params[param_key] = claim_value
            param_expr = exp.Placeholder(this=param_key)
            predicates.append(exp.EQ(this=col_expr, expression=param_expr))
        elif rule.op == "in":
            values = claim_value if isinstance(claim_value, list) else [claim_value]
            if not values:
                raise SqlGuardError(f"Claim '{rule.claim}' cannot be empty.")
            placeholders: list[exp.Expr] = []
            for idx, val in enumerate(values):
                item_key = f"{param_key}_{idx}"
                bound_params[item_key] = val
                placeholders.append(exp.Placeholder(this=item_key))
            predicates.append(exp.In(this=col_expr, expressions=placeholders))

    if not predicates:
        raise SqlGuardError("Tenant-scoped table resolved to zero active filter predicates.")

    combined = predicates[0]
    for pred in predicates[1:]:
        combined = exp.and_(combined, pred)
    return combined


def _source_relation(name: str, catalog: dict[str, tuple[str, str]] | None) -> exp.Table:
    if catalog is None:
        return exp.to_table(name)
    location = catalog.get(name)
    if location is None:
        raise SqlGuardError(f"Table '{name}' is not in the source catalog.")
    schema, physical_name = location
    return exp.Table(
        this=exp.to_identifier(physical_name, quoted=True),
        db=exp.to_identifier(schema, quoted=True),
    )


def _catalog_references(ast: exp.Expr) -> list[exp.Table]:
    # Scope resolution distinguishes physical relations from CTE references.
    try:
        scopes = traverse_scope(ast)
        return [
            source
            for scope in scopes
            for _, source in scope.selected_sources.values()
            if isinstance(source, exp.Table)
        ]
    except SqlglotError as exc:
        raise SqlGuardError("Could not resolve table references.") from exc


def _build_scoped_cte(
    table_name: str,
    rule: TableIsolationRule,
    policy: TenantPolicySpec,
    claims: dict[str, Any],
    bound_params: dict[str, Any],
    dialect: Dialect,
    catalog: dict[str, tuple[str, str]] | None = None,
) -> exp.CTE:
    cte_name = f"{RESERVED_CTE_PREFIX}{table_name}"

    if rule.mode == "direct":
        where_expr = _build_predicate_expr(
            table_alias=table_name,
            filters=rule.filters,
            claims=claims,
            bound_params=bound_params,
        )
        select_expr = exp.select(exp.Star()).from_(_source_relation(table_name, catalog)).where(where_expr)
        return exp.CTE(this=select_expr, alias=exp.TableAlias(this=exp.to_identifier(cte_name)))

    if rule.mode == "inherited":
        if not rule.parent_table or not rule.join_on:
            raise SqlGuardError(
                f"Inherited table '{table_name}' is missing parent_table or join_on policy."
            )
        parent_name = rule.parent_table.lower()
        parent_rule = policy.tables.get(parent_name)
        if not parent_rule or parent_rule.mode != "direct":
            raise SqlGuardError(
                f"Parent table '{parent_name}' for inherited table '{table_name}' "
                "must have a 'direct' isolation policy."
            )

        try:
            join_cond = sqlglot.parse_one(rule.join_on, read=dialect)
        except SqlglotError as exc:
            raise SqlGuardError(
                f"Invalid join_on expression for inherited table '{table_name}': {exc}"
            ) from exc

        where_expr = _build_predicate_expr(
            table_alias=parent_name,
            filters=parent_rule.filters,
            claims=claims,
            bound_params=bound_params,
        )
        select_expr = (
            exp.select(exp.Column(this=exp.Star(), table=exp.to_identifier(table_name)))
            .from_(_source_relation(table_name, catalog))
            .join(_source_relation(parent_name, catalog), on=join_cond, join_type="INNER")
            .where(where_expr)
        )
        return exp.CTE(this=select_expr, alias=exp.TableAlias(this=exp.to_identifier(cte_name)))

    raise SqlGuardError(f"Unsupported CTE scoping mode: {rule.mode}")


def _enforce_row_limit(ast: exp.Expr, default_limit: int, max_limit: int) -> None:
    """Enforce default and hard max row limits on SELECT and set-operation roots."""
    if not isinstance(ast, (exp.Select, exp.Union, exp.Intersect, exp.Except)):
        return

    existing = ast.args.get("limit")
    if existing is None:
        ast.limit(default_limit, copy=False)
        return

    limit_expr = existing.expression
    if isinstance(limit_expr, exp.Literal) and limit_expr.is_int:
        val = int(limit_expr.this)
        if val <= 0 or val > max_limit:
            ast.limit(max_limit, copy=False)
    else:
        # Cap non-integer expressions (e.g. `LIMIT ALL`, `LIMIT 100000 + 1`) fail-closed
        ast.limit(max_limit, copy=False)


def guard_and_rewrite_sql(
    raw_sql: str,
    *,
    dialect: Dialect,
    execution_mode: ExecutionMode,
    policy: TenantPolicySpec | None = None,
    claims: dict[str, Any] | None = None,
    internal_blocked_tables: set[str] | None = None,
    source_catalog: dict[str, tuple[str, str]] | None = None,
    default_limit: int | None = None,
    max_limit: int | None = None,
) -> GuardedSqlResult:
    """Validate and deterministically rewrite SQL with fail-closed B2B2B CTE-Shadowing."""
    sql_clean = raw_sql.strip()
    if not sql_clean:
        raise SqlGuardError("SQL query cannot be empty.")

    settings = get_settings()
    eff_default_limit = (
        default_limit if default_limit is not None else settings.default_query_row_limit
    )
    eff_max_limit = max_limit if max_limit is not None else settings.max_query_row_limit

    try:
        statements = sqlglot.parse(sql_clean, read=dialect)
    except SqlglotError as exc:
        raise SqlGuardError(f"SQL syntax parse failed for dialect '{dialect}': {exc}") from exc

    statements = [stmt for stmt in statements if stmt is not None]
    if len(statements) != 1:
        raise SqlGuardError(
            f"Exactly one SQL statement is permitted (found {len(statements)})."
        )

    ast = statements[0]
    _check_forbidden_nodes(ast)

    if source_catalog is not None:
        physical_references = _catalog_references(ast)
        for table in physical_references:
            lookup = _normalize_table_name(table)
            if execution_mode == "internal" and table.db:
                lookup = f"{table.db}.{table.name}"
            relation = _source_relation(lookup, source_catalog)
            if table.catalog or (table.db and table.db != relation.db):
                raise SqlGuardError("Table is outside the configured source schema.")
            if table.name != relation.name:
                table.set("alias", table.args.get("alias") or exp.TableAlias(this=table.this.copy()))
            table.set("this", relation.this)
            table.set("db", relation.args["db"])
    else:
        local_cte_names = {
            cte.alias_or_name.lower() for cte in ast.find_all(exp.CTE) if cte.alias_or_name
        }
        physical_references = [
            table for table in ast.find_all(exp.Table)
            if _normalize_table_name(table) not in local_cte_names
        ]
    referenced_physical = list(dict.fromkeys(_normalize_table_name(table) for table in physical_references))

    if not referenced_physical:
        raise SqlGuardError("Query must reference at least one physical table.")

    bound_params: dict[str, Any] = {}
    scoped_tables: list[str] = []

    if execution_mode == "internal":
        blocked = {t.lower() for t in (internal_blocked_tables or set())}
        for tbl_name in referenced_physical:
            if tbl_name in blocked:
                raise SqlGuardError(f"Table '{tbl_name}' is restricted for your internal role.")
    else:
        # Strict Fail-Closed B2B2B Enforcement
        if policy is None:
            raise SqlGuardError("B2B2B execution requires an active TenantIsolationPolicy.")

        active_claims = claims or {}
        for req_claim in policy.required_claims:
            if req_claim not in active_claims or active_claims[req_claim] is None:
                raise SqlGuardError(f"Missing required B2B2B JWT claim '{req_claim}'.")

        normalized_rules = {k.lower(): v for k, v in policy.tables.items()}
        normalized_policy = policy.model_copy(update={"tables": normalized_rules})

        injected_ctes: list[exp.CTE] = []
        tables_to_shadow: set[str] = set()

        for tbl_name in referenced_physical:
            rule = normalized_rules.get(tbl_name)
            if rule is None or rule.mode == "blocked":
                raise SqlGuardError(
                    f"B2B2B access denied: table '{tbl_name}' is blocked or unclassified."
                )
            if rule.mode == "shared_reference":
                continue

            # direct or inherited -> must be CTE-shadowed!
            cte = _build_scoped_cte(
                table_name=tbl_name,
                rule=rule,
                policy=normalized_policy,
                claims=active_claims,
                bound_params=bound_params,
                dialect=dialect,
                catalog=source_catalog,
            )
            injected_ctes.append(cte)
            tables_to_shadow.add(tbl_name)
            scoped_tables.append(tbl_name)

        # Rewrite every reference to shadowed tables across the entire AST
        for tbl in physical_references:
            name = _normalize_table_name(tbl)
            if name in tables_to_shadow:
                # Preserve original table name as alias if the query did not supply one
                # so column qualifiers like `tbl_booking.id` remain valid!
                if not tbl.args.get("alias"):
                    tbl.set("alias", exp.TableAlias(this=exp.to_identifier(tbl.name)))
                tbl.set("this", exp.to_identifier(f"{RESERVED_CTE_PREFIX}{name}"))
                tbl.set("db", None)
                tbl.set("catalog", None)

        # Prepend injected __scoped_* CTEs BEFORE any LLM-written CTEs
        if injected_ctes:
            existing_with = ast.args.get("with_")
            if existing_with is not None:
                existing_ctes = list(existing_with.expressions)
                existing_with.set("expressions", injected_ctes + existing_ctes)
            else:
                ast.set("with_", exp.With(expressions=injected_ctes))

    _enforce_row_limit(ast, default_limit=eff_default_limit, max_limit=eff_max_limit)

    guarded_sql = ast.sql(dialect=dialect, pretty=True)
    sql_hash = hashlib.sha256(guarded_sql.encode("utf-8")).hexdigest()[:16]

    return GuardedSqlResult(
        original_sql=sql_clean,
        guarded_sql=guarded_sql,
        dialect=dialect,
        execution_mode=execution_mode,
        referenced_tables=referenced_physical,
        scoped_tables=scoped_tables,
        bound_params=bound_params,
        scoped_sql_hash=sql_hash,
    )
