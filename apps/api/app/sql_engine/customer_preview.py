"""Customer preview: find a source's customer key and the claims that impersonate one customer.

Operators preview the published model "as a customer" without minting tokens by hand. The tenant
policy already says which column identifies a customer (a `direct` table filter bound to the one
required claim); this module reads that key, lists the customers it can see, and builds the claims
for a short-lived preview token. Every check fails closed: no single required claim, no direct
filter for it, or an empty customer id means no preview.
"""

from __future__ import annotations

import sqlglot
from pydantic import BaseModel
from sqlglot import exp

from app.exceptions import ValidationDomainError
from app.sql_engine.guard import Dialect, TenantPolicySpec

__all__ = [
    "MAX_CUSTOMER_ID_LENGTH",
    "CustomerKey",
    "CustomerPreviewUnavailableError",
    "customer_key",
    "customer_listing_sql",
    "preview_claims",
]

MAX_CUSTOMER_ID_LENGTH = 160


class CustomerPreviewUnavailableError(ValidationDomainError):
    """Raised when a source's tenant policy cannot identify a single customer."""


class CustomerKey(BaseModel):
    """The column that identifies a customer, and the token claim it is matched against."""

    table: str
    column: str
    claim: str


def customer_key(policy: TenantPolicySpec) -> CustomerKey:
    """The customer key: the one required claim and a direct table filter that uses it."""
    if len(policy.required_claims) != 1:
        raise CustomerPreviewUnavailableError(
            "Choose one customer column before previewing as a customer."
            if not policy.required_claims
            else "Customer preview needs exactly one customer column."
        )
    claim = policy.required_claims[0]
    for table in sorted(policy.tables):
        rule = policy.tables[table]
        if rule.mode != "direct":
            continue
        for column_filter in rule.filters:
            if (
                column_filter.claim == claim
                and column_filter.op == "eq"
                and not column_filter.optional
            ):
                return CustomerKey(table=table, column=column_filter.column, claim=claim)
    raise CustomerPreviewUnavailableError(
        "No table is filtered by the customer column yet. Mark a table as filtered by customer."
    )


def preview_claims(policy: TenantPolicySpec, customer_id: str) -> dict[str, str]:
    """Token claims that scope every query to `customer_id`, exactly as an embedded app would."""
    value = customer_id.strip()
    if not value or len(value) > MAX_CUSTOMER_ID_LENGTH:
        raise CustomerPreviewUnavailableError("Choose a customer to preview.")
    return {customer_key(policy).claim: value}


def customer_listing_sql(
    key: CustomerKey, *, schema: str | None, dialect: Dialect, limit: int = 50
) -> str:
    """Distinct customer ids with row counts, largest first. Identifiers are always quoted."""
    column = exp.column(key.column, quoted=True)
    table = exp.Table(
        this=exp.to_identifier(key.table, quoted=True),
        db=exp.to_identifier(schema, quoted=True) if schema else None,
    )
    query = (
        sqlglot.select(column.as_("customer_id"), exp.Count(this=exp.Star()).as_("row_count"))
        .from_(table)
        .where(exp.Not(this=exp.Is(this=column.copy(), expression=exp.Null())))
        .group_by(column.copy())
        .order_by(exp.Ordered(this=exp.column("row_count"), desc=True))
        .limit(max(1, min(limit, 200)))
    )
    return query.sql(dialect=dialect)
