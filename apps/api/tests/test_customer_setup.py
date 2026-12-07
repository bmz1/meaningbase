"""Customer access setup: suggestions, policy building and definition visibility fail closed."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from app.connectors.base import ForeignKeyInfo, ProfiledColumn, ProfiledTable
from app.sql_engine.customer_setup import (
    CustomerSetupError,
    DefinitionRef,
    TableAccessChoice,
    build_customer_policy,
    customer_column_candidates,
    definition_tables,
    plan_definition_visibility,
    suggest_table_access,
)


def _col(name: str, *, pk: bool = False) -> ProfiledColumn:
    return ProfiledColumn(
        column_name=name,
        data_type="text",
        is_nullable=True,
        is_primary_key=pk,
        is_candidate_tenant_field=False,
        sample_values=[],
    )


def _table(
    name: str,
    columns: list[ProfiledColumn],
    *,
    rows: int | None = 10_000,
    fks: list[ForeignKeyInfo] | None = None,
) -> ProfiledTable:
    return ProfiledTable(
        schema_name="app",
        table_name=name,
        row_count_estimate=rows,
        columns=columns,
        foreign_keys=fks or [],
        engine_metadata={},
    )


SCHEMA = [
    _table("orders", [_col("id", pk=True), _col("account_id"), _col("country_code")]),
    _table(
        "order_items",
        [_col("id", pk=True), _col("order_id")],
        fks=[ForeignKeyInfo(from_column="order_id", to_table="orders", to_column="id")],
    ),
    _table(
        "shipments",
        [_col("id", pk=True), _col("item_id")],
        fks=[ForeignKeyInfo(from_column="item_id", to_table="order_items", to_column="id")],
    ),
    _table("countries", [_col("country_code", pk=True), _col("name")], rows=250),
    _table("audit_log", [_col("id", pk=True), _col("message")]),
]


def test_candidates_rank_tenant_like_names_first() -> None:
    candidates = customer_column_candidates(SCHEMA)
    assert candidates[0] == "account_id"
    assert "order_id" in candidates  # foreign key column
    assert "message" not in candidates


def test_suggestions_cover_every_mode() -> None:
    by_table = {s.table: s for s in suggest_table_access(SCHEMA, "account_id")}
    assert by_table["orders"].mode == "direct"
    assert by_table["order_items"].mode == "inherited"
    assert by_table["order_items"].join_on == "order_items.order_id = orders.id"
    # Inheritance is transitive: shipments -> order_items -> orders.
    assert by_table["shipments"].mode == "inherited"
    assert by_table["shipments"].parent_table == "order_items"
    # A small table whose key a filtered table carries is a shared lookup.
    assert by_table["countries"].mode == "shared_reference"
    # Everything else is hidden.
    assert by_table["audit_log"].mode == "blocked"


def test_large_unlinked_tables_are_never_lookups() -> None:
    big = [*SCHEMA[:1], _table("countries", [_col("country_code", pk=True)], rows=5_000_000)]
    by_table = {s.table: s for s in suggest_table_access(big, "account_id")}
    assert by_table["countries"].mode == "blocked"


def test_internal_named_tables_stay_hidden_even_with_the_customer_column() -> None:
    notes = _table(
        "internal_account_notes",
        [_col("id", pk=True), _col("account_id"), _col("order_id")],
        fks=[ForeignKeyInfo(from_column="order_id", to_table="orders", to_column="id")],
    )
    by_table = {s.table: s for s in suggest_table_access([*SCHEMA, notes], "account_id")}
    assert by_table["internal_account_notes"].mode == "blocked"
    assert "internal" in by_table["internal_account_notes"].reason
    # The internal table never becomes a parent that other tables inherit through.
    assert by_table["orders"].mode == "direct"


def test_policy_defaults_unchosen_tables_to_hidden() -> None:
    policy, audiences = build_customer_policy(
        "account_id",
        [TableAccessChoice(table="orders", mode="direct")],
        ["orders", "audit_log"],
    )
    assert policy.required_claims == ["account_id"]
    assert policy.tables["orders"].filters[0].claim == "account_id"
    assert policy.tables["audit_log"].mode == "blocked"
    assert audiences == {"orders": "b2b2b_exposed", "audit_log": "internal_only"}


@pytest.mark.parametrize(
    ("choices", "message"),
    [
        ([TableAccessChoice(table="orders", mode="shared_reference")], "at least one table"),
        (
            [
                TableAccessChoice(table="orders", mode="direct"),
                TableAccessChoice(table="order_items", mode="inherited"),
            ],
            "parent table",
        ),
        (
            [
                TableAccessChoice(table="orders", mode="shared_reference"),
                TableAccessChoice(table="countries", mode="direct"),
                TableAccessChoice(
                    table="order_items",
                    mode="inherited",
                    parent_table="orders",
                    join_on="order_items.order_id = orders.id",
                ),
            ],
            "not filtered by customer",
        ),
        ([TableAccessChoice(table="nope", mode="direct")], "Unknown table"),
    ],
)
def test_policy_rejects_unsafe_setups(choices: list[TableAccessChoice], message: str) -> None:
    with pytest.raises(CustomerSetupError, match=message):
        build_customer_policy("account_id", choices, ["orders", "order_items", "countries"])


def test_policy_requires_a_customer_column() -> None:
    with pytest.raises(CustomerSetupError, match="identifies a customer"):
        build_customer_policy("  ", [TableAccessChoice(table="orders", mode="direct")], ["orders"])


def test_definition_tables_reads_qualified_columns_and_tables() -> None:
    assert definition_tables("SUM(CASE WHEN app.orders.paid THEN 1 ELSE 0 END)", "postgres") == [
        "orders"
    ]
    assert definition_tables("COUNT(*)", "postgres") == []
    assert definition_tables("SELEC (((", "postgres") is None


def _ref(name: str, audience: str, tables: list[str]) -> DefinitionRef:
    return DefinitionRef.model_validate(
        {"kind": "metric", "id": name, "name": name, "audience": audience, "tables": tables}
    )


def test_visibility_hides_shared_definitions_on_hidden_tables_and_never_auto_shares() -> None:
    plan = plan_definition_visibility(
        [
            _ref("revenue", "b2b2b_exposed", ["orders"]),
            _ref("audit_count", "b2b2b_exposed", ["audit_log"]),
            _ref("margin", "internal_only", ["orders"]),
            _ref("mixed", "internal_only", ["orders", "audit_log"]),
            _ref("unreadable", "b2b2b_exposed", []),
        ],
        {"orders"},
    )
    assert plan.shared == 1
    assert {d.name for d in plan.hide} == {"audit_count", "unreadable"}
    assert [d.name for d in plan.shareable] == ["margin"]


def test_setup_routes_reject_customer_tokens(client: TestClient) -> None:
    token = client.post("/v1/embed/tokens", json={"end_tenant_id": "acme"}).json()["token"]
    base = "/v1/sources/00000000-0000-0000-0000-000000000001/customer-setup"
    headers = {"X-Embed-Token": token}
    assert client.get(base, headers=headers).status_code == 403
    body = {"customer_column": "account_id", "tables": []}
    assert client.put(base, headers=headers, json=body).status_code == 403
    assert client.post(f"{base}/share", headers=headers, json={"ids": ["x"]}).status_code == 403
