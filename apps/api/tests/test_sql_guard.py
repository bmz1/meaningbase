"""Adversarial & Functional Test Suite for Fail-Closed sqlglot CTE-Shadowing Guard."""

import pytest

from app.api.routes import get_demo_airline_policy
from app.sql_engine.guard import SqlGuardError, guard_and_rewrite_sql


def test_b2b2b_direct_and_inherited_cte_shadowing_postgres() -> None:
    """Whiteboard query: First Class bookings with at-risk connections (direct + inherited + shared)."""
    sql = """
    SELECT b.booking_ref, f1.flight_number AS leg1, f2.flight_number AS leg2, a.min_connection_minutes
    FROM tbl_booking b
    JOIN tbl_booking_segments s1 ON s1.booking_id = b.id AND s1.segment_order = 1
    JOIN tbl_booking_segments s2 ON s2.booking_id = b.id AND s2.segment_order = 2
    JOIN tbl_flight f1 ON f1.id = s1.flight_id
    JOIN tbl_flight f2 ON f2.id = s2.flight_id
    JOIN ref_airports a ON a.airport_code = f1.dest_airport
    WHERE b.cabin_class = 'FIRST'
      AND EXTRACT(EPOCH FROM (f2.departure_time - f1.arrival_time)) / 60 < a.min_connection_minutes
    """
    res = guard_and_rewrite_sql(
        sql,
        dialect="postgres",
        execution_mode="b2b2b",
        policy=get_demo_airline_policy("postgres"),
        claims={"airline_org_id": "skyline_air"},
    )

    assert "tbl_booking" in res.scoped_tables
    assert "tbl_booking_segments" in res.scoped_tables
    assert "tbl_flight" in res.scoped_tables
    assert "ref_airports" not in res.scoped_tables  # shared_reference stays unscoped
    assert "__scoped_tbl_booking AS" in res.guarded_sql
    assert "__scoped_tbl_booking_segments AS" in res.guarded_sql
    assert "INNER JOIN tbl_booking" in res.guarded_sql
    assert "LIMIT 500" in res.guarded_sql
    assert res.bound_params == {"claim_airline_org_id": "skyline_air"}


def test_b2b2b_blocks_internal_only_table_postgres() -> None:
    sql = "SELECT airline_org_id, platform_mrr_usd FROM internal_billing"
    with pytest.raises(SqlGuardError, match="blocked or unclassified"):
        guard_and_rewrite_sql(
            sql,
            dialect="postgres",
            execution_mode="b2b2b",
            policy=get_demo_airline_policy("postgres"),
            claims={"airline_org_id": "skyline_air"},
        )


def test_internal_mode_allows_internal_billing_table() -> None:
    sql = "SELECT airline_org_id, platform_mrr_usd - infra_cost_usd AS margin FROM internal_billing"
    res = guard_and_rewrite_sql(
        sql,
        dialect="postgres",
        execution_mode="internal",
    )
    assert res.referenced_tables == ["internal_billing"]
    assert res.scoped_tables == []
    assert "LIMIT 500" in res.guarded_sql


def test_b2b2b_blocks_or_1_eq_1_escape_via_cte_shadowing() -> None:
    """Even if LLM emits `OR 1=1`, CTE shadowing ensures only scoped rows exist in scope."""
    sql = "SELECT * FROM tbl_booking WHERE airline_org_id = 'nordic_wings' OR 1 = 1"
    res = guard_and_rewrite_sql(
        sql,
        dialect="postgres",
        execution_mode="b2b2b",
        policy=get_demo_airline_policy("postgres"),
        claims={"airline_org_id": "skyline_air"},
    )
    # Main query must read from __scoped_tbl_booking, never raw tbl_booking
    assert "FROM __scoped_tbl_booking" in res.guarded_sql
    assert res.bound_params["claim_airline_org_id"] == "skyline_air"


def test_b2b2b_rewrites_union_and_subquery_references() -> None:
    sql = """
    SELECT booking_ref FROM tbl_booking
    UNION ALL
    SELECT booking_ref FROM (SELECT booking_ref FROM tbl_booking) sub
    """
    res = guard_and_rewrite_sql(
        sql,
        dialect="postgres",
        execution_mode="b2b2b",
        policy=get_demo_airline_policy("postgres"),
        claims={"airline_org_id": "skyline_air"},
    )
    # Two references rewritten to __scoped_tbl_booking (plus 1 inside the CTE definition itself)
    assert res.guarded_sql.count("__scoped_tbl_booking") >= 3


def test_clickhouse_direct_scoping_and_table_function_escape_blocked() -> None:
    ok_sql = """
    SELECT delay_reason, avg(delay_minutes) AS avg_delay
    FROM flight_delay_events
    GROUP BY delay_reason
    """
    res = guard_and_rewrite_sql(
        ok_sql,
        dialect="clickhouse",
        execution_mode="b2b2b",
        policy=get_demo_airline_policy("clickhouse"),
        claims={"airline_org_id": "skyline_air"},
    )
    assert "__scoped_flight_delay_events AS" in res.guarded_sql
    assert res.bound_params == {"claim_airline_org_id": "skyline_air"}

    # Adversarial ClickHouse escapes
    for bad_sql in [
        "SELECT * FROM system.tables",
        "SELECT * FROM url('http://169.254.169.254/latest/meta-data/', 'RawBLOB')",
        "SELECT * FROM remote('other-host', 'db', 'tbl')",
        "SELECT * FROM internal_platform_usage_events",
    ]:
        with pytest.raises(SqlGuardError):
            guard_and_rewrite_sql(
                bad_sql,
                dialect="clickhouse",
                execution_mode="b2b2b",
                policy=get_demo_airline_policy("clickhouse"),
                claims={"airline_org_id": "skyline_air"},
            )


def test_blocks_mutations_and_multi_statements() -> None:
    for bad_sql in [
        "DELETE FROM tbl_booking",
        "DROP TABLE tbl_booking",
        "SELECT 1 FROM tbl_booking; DROP TABLE tbl_booking;",
        "SELECT * FROM pg_catalog.pg_shadow",
        "SELECT pg_read_file('/etc/passwd') FROM tbl_booking",
    ]:
        with pytest.raises(SqlGuardError):
            guard_and_rewrite_sql(
                bad_sql,
                dialect="postgres",
                execution_mode="internal",
            )


def test_missing_required_claim_fails_closed() -> None:
    with pytest.raises(SqlGuardError, match="Missing required B2B2B JWT claim"):
        guard_and_rewrite_sql(
            "SELECT * FROM tbl_booking",
            dialect="postgres",
            execution_mode="b2b2b",
            policy=get_demo_airline_policy("postgres"),
            claims={},
        )
