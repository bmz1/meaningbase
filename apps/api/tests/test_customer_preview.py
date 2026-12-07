"""Customer preview: the customer key, preview claims and listing SQL fail closed."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from app.auth.security import verify_embed_token
from app.sql_engine.customer_preview import (
    CustomerKey,
    CustomerPreviewUnavailableError,
    customer_key,
    customer_listing_sql,
    preview_claims,
)
from app.sql_engine.guard import ColumnFilterRule, TableIsolationRule, TenantPolicySpec


def _policy(**overrides: object) -> TenantPolicySpec:
    base: dict[str, object] = {
        "required_claims": ["account_id"],
        "tables": {
            "orders": TableIsolationRule(
                mode="direct", filters=[ColumnFilterRule(column="account_id", claim="account_id")]
            ),
            "order_items": TableIsolationRule(
                mode="inherited", parent_table="orders", join_on="order_items.order_id = orders.id"
            ),
            "countries": TableIsolationRule(mode="shared_reference"),
        },
    }
    base.update(overrides)
    return TenantPolicySpec.model_validate(base)


def test_customer_key_uses_the_direct_filter_for_the_required_claim() -> None:
    assert customer_key(_policy()) == CustomerKey(
        table="orders", column="account_id", claim="account_id"
    )


def test_preview_claims_scope_to_the_customer() -> None:
    assert preview_claims(_policy(), "  acme  ") == {"account_id": "acme"}


@pytest.mark.parametrize(
    ("overrides", "message"),
    [
        ({"required_claims": []}, "Choose one customer column"),
        ({"required_claims": ["account_id", "region"]}, "exactly one customer column"),
        ({"tables": {"countries": TableIsolationRule(mode="shared_reference")}}, "No table"),
        (
            {
                "tables": {
                    "orders": TableIsolationRule(
                        mode="direct",
                        filters=[
                            ColumnFilterRule(column="account_id", claim="account_id", optional=True)
                        ],
                    )
                }
            },
            "No table",
        ),
    ],
)
def test_customer_key_fails_closed(overrides: dict[str, object], message: str) -> None:
    with pytest.raises(CustomerPreviewUnavailableError, match=message):
        customer_key(_policy(**overrides))


@pytest.mark.parametrize("customer_id", ["", "   ", "x" * 161])
def test_preview_claims_reject_blank_or_oversized_ids(customer_id: str) -> None:
    with pytest.raises(CustomerPreviewUnavailableError):
        preview_claims(_policy(), customer_id)


def test_listing_sql_quotes_identifiers_and_caps_the_limit() -> None:
    key = CustomerKey(table='orders"; DROP TABLE x; --', column="account_id", claim="account_id")
    sql = customer_listing_sql(key, schema="sales", dialect="postgres", limit=10_000)
    assert sql.startswith('SELECT "account_id" AS customer_id, COUNT(*) AS row_count')
    assert 'FROM "sales"."orders""; DROP TABLE x; --"' in sql
    assert "LIMIT 200" in sql
    assert 'NOT "account_id" IS NULL' in sql


def test_listing_sql_for_clickhouse_uses_its_quoting() -> None:
    key = CustomerKey(table="events", column="tenant_id", claim="tenant_id")
    sql = customer_listing_sql(key, schema=None, dialect="clickhouse")
    assert 'FROM "events"' in sql
    assert "LIMIT 50" in sql


def test_preview_token_is_a_customer_token(client: TestClient) -> None:
    # The minted preview token must verify as a scoped B2B2B principal for that customer only.
    from uuid import uuid4

    from app.auth.security import EmbedTokenRequest, mint_embed_token

    minted = mint_embed_token(
        workspace_id=uuid4(),
        req=EmbedTokenRequest(
            end_tenant_id="acme", claims=preview_claims(_policy(), "acme"), ttl_seconds=900
        ),
    )
    principal = verify_embed_token(minted.token)
    assert principal.execution_mode == "b2b2b"
    assert principal.end_tenant_id == "acme"
    assert principal.claims["account_id"] == "acme"


def test_customer_preview_routes_reject_customer_tokens(client: TestClient) -> None:
    token = client.post("/v1/embed/tokens", json={"end_tenant_id": "acme"}).json()["token"]
    source_id = "00000000-0000-0000-0000-000000000001"
    headers = {"X-Embed-Token": token}
    assert client.get(f"/v1/sources/{source_id}/customers", headers=headers).status_code == 403
    assert (
        client.post(
            f"/v1/sources/{source_id}/customer-preview",
            headers=headers,
            json={"customer_id": "globex"},
        ).status_code
        == 403
    )
