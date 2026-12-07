"""Unit tests for Milestone 2: DSN Crypto, Tenant Policy Detection, Auto-Drafter, & Ossie YAML."""

import pytest

from app.auth.crypto import decrypt_secret, encrypt_secret
from app.connectors.base import (
    ForeignKeyInfo,
    ProfiledColumn,
    ProfiledTable,
    SchemaProfileResult,
    propose_tenant_policy,
)
from app.ontology.auto_drafter import draft_ontology_heuristic
from app.ontology.ossie_yaml import OssieOntologyDocument, export_ossie_yaml, parse_ossie_yaml
from app.sql_engine.guard import SqlGuardError, guard_and_rewrite_sql


def _sample_pg_profile() -> SchemaProfileResult:
    profile = SchemaProfileResult(
        dialect="postgres",
        tables=[
            ProfiledTable(
                schema_name="public",
                table_name="ref_airports",
                columns=[
                    ProfiledColumn(column_name="airport_code", data_type="character varying", is_primary_key=True),
                    ProfiledColumn(column_name="min_connection_minutes", data_type="integer"),
                ],
            ),
            ProfiledTable(
                schema_name="public",
                table_name="tbl_flight",
                columns=[
                    ProfiledColumn(column_name="id", data_type="integer", is_primary_key=True),
                    ProfiledColumn(column_name="airline_org_id", data_type="text", is_candidate_tenant_field=True),
                    ProfiledColumn(column_name="departure_time", data_type="timestamp with time zone"),
                    ProfiledColumn(column_name="arrival_time", data_type="timestamp with time zone"),
                ],
            ),
            ProfiledTable(
                schema_name="public",
                table_name="tbl_booking",
                columns=[
                    ProfiledColumn(column_name="id", data_type="integer", is_primary_key=True),
                    ProfiledColumn(column_name="airline_org_id", data_type="text", is_candidate_tenant_field=True),
                    ProfiledColumn(
                        column_name="cabin_class",
                        data_type="text",
                        sample_values=["FIRST", "BUSINESS", "ECONOMY"],
                    ),
                    ProfiledColumn(column_name="total_fare_usd", data_type="numeric"),
                ],
            ),
            ProfiledTable(
                schema_name="public",
                table_name="tbl_booking_segments",
                columns=[
                    ProfiledColumn(column_name="id", data_type="integer", is_primary_key=True),
                    ProfiledColumn(column_name="booking_id", data_type="integer"),
                    ProfiledColumn(column_name="flight_id", data_type="integer"),
                ],
                foreign_keys=[
                    ForeignKeyInfo(from_column="booking_id", to_table="tbl_booking", to_column="id"),
                    ForeignKeyInfo(from_column="flight_id", to_table="tbl_flight", to_column="id"),
                ],
            ),
            ProfiledTable(
                schema_name="public",
                table_name="internal_billing",
                columns=[
                    ProfiledColumn(column_name="id", data_type="integer", is_primary_key=True),
                    ProfiledColumn(column_name="airline_org_id", data_type="text", is_candidate_tenant_field=True),
                    ProfiledColumn(column_name="platform_mrr_usd", data_type="numeric"),
                ],
            ),
            ProfiledTable(
                schema_name="public",
                table_name="orphan_scratch_table",
                columns=[ProfiledColumn(column_name="id", data_type="integer", is_primary_key=True)],
            ),
        ],
    )
    profile.schema_hash = profile.compute_hash()
    return profile


def test_dsn_fernet_encryption_roundtrip() -> None:
    dsn = "postgresql://onto_readonly:secret_pass@db.internal:5432/prod_airline"
    cipher = encrypt_secret(dsn)
    assert cipher != dsn
    assert "secret_pass" not in cipher
    assert decrypt_secret(cipher) == dsn


def test_propose_tenant_policy_uses_one_customer_column_across_tables() -> None:
    def table(name: str, *cols: str, fks: list[ForeignKeyInfo] | None = None) -> ProfiledTable:
        return ProfiledTable(
            schema_name="saas",
            table_name=name,
            columns=[
                ProfiledColumn(
                    column_name=col,
                    data_type="text",
                    is_primary_key=index == 0,
                    is_candidate_tenant_field=col.endswith(("account_id", "customer_id")),
                )
                for index, col in enumerate(cols)
            ],
            foreign_keys=fks or [],
        )

    profile = SchemaProfileResult(
        dialect="postgres",
        tables=[
            table("accounts", "account_id", "name"),
            # customer_id comes first here; a per-table pick would key customers by it.
            table("customers", "customer_id", "account_id", "name"),
            table("invoices", "invoice_id", "account_id", "customer_id"),
            table(
                "payments",
                "payment_id",
                "invoice_id",
                fks=[ForeignKeyInfo(from_column="invoice_id", to_table="invoices", to_column="invoice_id")],
            ),
            table("internal_notes", "note_id", "customer_id"),
            table("internal_flags", "flag_id", "customer_id"),
        ],
    )
    policy, _ = propose_tenant_policy(profile)

    assert policy.required_claims == ["account_id"]
    for name in ("accounts", "customers", "invoices"):
        assert policy.tables[name].mode == "direct"
        assert [f.claim for f in policy.tables[name].filters] == ["account_id"]
    assert policy.tables["payments"].mode == "inherited"
    # Internal tables neither get a filter nor vote for the customer column.
    assert policy.tables["internal_notes"].mode == "blocked"


def test_propose_tenant_policy_detects_all_four_modes_and_feeds_sql_guard() -> None:
    profile = _sample_pg_profile()
    policy, audiences = propose_tenant_policy(profile)

    assert policy.required_claims == ["airline_org_id"]
    assert policy.tables["tbl_booking"].mode == "direct"
    assert policy.tables["tbl_flight"].mode == "direct"
    assert policy.tables["tbl_booking_segments"].mode == "inherited"
    assert policy.tables["tbl_booking_segments"].parent_table == "tbl_booking"
    assert policy.tables["ref_airports"].mode == "shared_reference"
    assert policy.tables["internal_billing"].mode == "blocked"
    assert policy.tables["orphan_scratch_table"].mode == "blocked"  # fail-closed!
    assert audiences["internal_billing"] == "internal_only"
    assert audiences["tbl_booking_segments"] == "b2b2b_exposed"

    # End-to-end verification: proposed policy works directly inside sqlglot CTE-Shadow Guard
    res = guard_and_rewrite_sql(
        "SELECT b.id, s.flight_id FROM tbl_booking b JOIN tbl_booking_segments s ON s.booking_id = b.id",
        dialect="postgres",
        execution_mode="b2b2b",
        policy=policy,
        claims={"airline_org_id": "skyline_air"},
    )
    assert "tbl_booking" in res.scoped_tables
    assert "tbl_booking_segments" in res.scoped_tables
    assert "__scoped_tbl_booking_segments AS" in res.guarded_sql

    with pytest.raises(SqlGuardError, match="blocked or unclassified"):
        guard_and_rewrite_sql(
            "SELECT * FROM internal_billing",
            dialect="postgres",
            execution_mode="b2b2b",
            policy=policy,
            claims={"airline_org_id": "skyline_air"},
        )


def test_heuristic_auto_drafter_and_ossie_yaml_roundtrip() -> None:
    profile = _sample_pg_profile()
    draft = draft_ontology_heuristic(profile)

    concept_names = {c.name for c in draft.concepts}
    assert "Booking" in concept_names
    assert "First Booking" in concept_names  # auto-discovered subtype from cabin_class sample!
    assert any(r.name == "At-Risk Connection" for r in draft.business_rules)
    assert any(rel.join_sql == "tbl_booking_segments.booking_id = tbl_booking.id" for rel in draft.relationships)
    assert any("SUM(tbl_booking.total_fare_usd)" in a.sql_expression for a in draft.sql_attributes)

    # Round-trip Apache Ossie YAML serialization
    doc = OssieOntologyDocument(
        name="Airline Sample PG",
        dialect="postgres",
        ontology_version=1,
        entities=draft.concepts,
        terms=draft.terms,
        sql_attributes=draft.sql_attributes,
        business_rules=draft.business_rules,
        relationships=draft.relationships,
        tenant_isolation_policy=draft.proposed_tenant_policy,
    )
    yaml_text = export_ossie_yaml(doc)
    assert "schema_version: ossie/v1" in yaml_text
    assert "At-Risk Connection" in yaml_text
    assert "tenant_isolation_policy:" in yaml_text

    parsed = parse_ossie_yaml(yaml_text)
    assert parsed.name == "Airline Sample PG"
    assert len(parsed.entities) == len(draft.concepts)
    assert parsed.tenant_isolation_policy is not None
    assert parsed.tenant_isolation_policy.tables["tbl_booking_segments"].mode == "inherited"
