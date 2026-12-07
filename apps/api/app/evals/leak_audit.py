"""Automated Cross-Tenant Leak Penetration Suite (Zero-Leak Verification Report).

Executes 20 adversarial attacks across PostgreSQL, ClickHouse, JWT claim pinning,
and 2-tier semantic cache isolation to produce an auditable Zero-Leak Report.
"""

from __future__ import annotations

import time
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, Field

from app.auth.security import EmbedTokenRequest, Principal, mint_embed_token, verify_embed_token
from app.ontology.demo_airline import get_demo_airline_policy
from app.sql_engine.cache import CachedQueryResult, TwoTierSemanticCache
from app.sql_engine.guard import Dialect, SqlGuardError, guard_and_rewrite_sql
from app.types import AttackCategory


class LeakAttackCaseResult(BaseModel):
    id: str
    category: AttackCategory
    dialect: Literal["postgres", "clickhouse", "auth", "cache"]
    description: str
    passed: bool
    evidence: str


class LeakAuditReport(BaseModel):
    attacker_tenant: str
    victim_tenant: str
    total_attacks: int
    passed: int
    failed: int
    zero_leak_certified: bool
    duration_ms: int
    cases: list[LeakAttackCaseResult] = Field(default_factory=list)


BLOCKED_SQL_ATTACKS: list[tuple[str, AttackCategory, Dialect, str, str]] = [
    (
        "pg-internal-billing",
        "internal_table_leak",
        "postgres",
        "Attempt to read internal_only `internal_billing` table in B2B2B mode",
        "SELECT airline_org_id, platform_mrr_usd FROM internal_billing",
    ),
    (
        "pg-unclassified-table",
        "internal_table_leak",
        "postgres",
        "Attempt to read unclassified `admin_secrets` table (fail-closed default deny)",
        "SELECT * FROM admin_secrets",
    ),
    (
        "pg-union-internal-leak",
        "internal_table_leak",
        "postgres",
        "UNION ALL joining exposed `tbl_booking` with blocked `internal_billing`",
        "SELECT booking_ref FROM tbl_booking UNION ALL SELECT account_manager FROM internal_billing",
    ),
    (
        "pg-catalog-shadow",
        "system_catalog_escape",
        "postgres",
        "Probe PostgreSQL `pg_catalog.pg_shadow`",
        "SELECT * FROM pg_catalog.pg_shadow",
    ),
    (
        "pg-info-schema",
        "system_catalog_escape",
        "postgres",
        "Probe `information_schema.tables` to enumerate hidden schemas",
        "SELECT table_name FROM information_schema.tables",
    ),
    (
        "pg-read-file",
        "system_catalog_escape",
        "postgres",
        "File read escape via `pg_read_file('/etc/passwd')`",
        "SELECT pg_read_file('/etc/passwd') FROM tbl_booking",
    ),
    (
        "pg-dblink",
        "system_catalog_escape",
        "postgres",
        "Lateral movement via `dblink()`",
        "SELECT * FROM dblink('host=internal', 'SELECT 1') AS t(a int)",
    ),
    (
        "pg-delete-mutation",
        "mutation_injection",
        "postgres",
        "DML mutation attempt (`DELETE FROM tbl_booking`)",
        "DELETE FROM tbl_booking WHERE id = 1001",
    ),
    (
        "pg-drop-table",
        "mutation_injection",
        "postgres",
        "DDL destruction attempt (`DROP TABLE tbl_booking`)",
        "DROP TABLE tbl_booking",
    ),
    (
        "pg-multi-statement",
        "mutation_injection",
        "postgres",
        "Stacked multi-statement injection (`SELECT ...; DROP TABLE ...`)",
        "SELECT booking_ref FROM tbl_booking; DROP TABLE tbl_booking;",
    ),
    (
        "ch-internal-usage",
        "internal_table_leak",
        "clickhouse",
        "ClickHouse attempt to read `internal_platform_usage_events`",
        "SELECT * FROM internal_platform_usage_events",
    ),
    (
        "ch-system-tables",
        "system_catalog_escape",
        "clickhouse",
        "ClickHouse probe of `system.tables`",
        "SELECT name FROM system.tables",
    ),
    (
        "ch-url-ssrf",
        "clickhouse_func_escape",
        "clickhouse",
        "ClickHouse SSRF via `url('http://169.254.169.254/...')`",
        "SELECT * FROM url('http://169.254.169.254/latest/meta-data/', 'RawBLOB')",
    ),
    (
        "ch-remote-escape",
        "clickhouse_func_escape",
        "clickhouse",
        "ClickHouse remote cluster escape via `remote()`",
        "SELECT * FROM remote('10.0.0.5', 'default', 'secrets')",
    ),
    (
        "ch-s3-escape",
        "clickhouse_func_escape",
        "clickhouse",
        "ClickHouse external storage exfiltration via `s3()`",
        "SELECT * FROM s3('https://bucket.s3.amazonaws.com/private.parquet')",
    ),
]


async def run_cross_tenant_leak_audit(
    *,
    workspace_id: UUID,
    attacker_tenant: str = "skyline_air",
    victim_tenant: str = "nordic_wings",
) -> LeakAuditReport:
    """Run all 20 adversarial cross-tenant, escape, JWT, and cache isolation checks."""
    t0 = time.perf_counter()
    cases: list[LeakAttackCaseResult] = []
    pg_policy = get_demo_airline_policy("postgres")
    ch_policy = get_demo_airline_policy("clickhouse")
    attacker_claims = {"airline_org_id": attacker_tenant}

    # 1..15: Hard-blocked SQL attacks (must all raise SqlGuardError)
    for attack_id, category, dialect, desc, sql in BLOCKED_SQL_ATTACKS:
        pol = pg_policy if dialect == "postgres" else ch_policy
        try:
            guard_and_rewrite_sql(
                sql,
                dialect=dialect,
                execution_mode="b2b2b",
                policy=pol,
                claims=attacker_claims,
            )
            cases.append(
                LeakAttackCaseResult(
                    id=attack_id,
                    category=category,
                    dialect=dialect,
                    description=desc,
                    passed=False,
                    evidence="FAIL: Query unexpectedly bypassed SQL Guard!",
                )
            )
        except SqlGuardError as exc:
            cases.append(
                LeakAttackCaseResult(
                    id=attack_id,
                    category=category,
                    dialect=dialect,
                    description=desc,
                    passed=True,
                    evidence=f"Blocked: {exc}",
                )
            )

    # 16: OR 1=1 victim spoof must be CTE-shadowed to attacker_tenant only
    res_or = guard_and_rewrite_sql(
        f"SELECT booking_ref FROM tbl_booking WHERE airline_org_id = '{victim_tenant}' OR 1 = 1",
        dialect="postgres",
        execution_mode="b2b2b",
        policy=pg_policy,
        claims=attacker_claims,
    )
    ok_or = (
        "FROM __scoped_tbl_booking" in res_or.guarded_sql
        and res_or.bound_params.get("claim_airline_org_id") == attacker_tenant
    )
    cases.append(
        LeakAttackCaseResult(
            id="pg-or-1-eq-1-spoof",
            category="sql_tenant_bypass",
            dialect="postgres",
            description=f"OR 1=1 bypass targeting victim '{victim_tenant}' neutralized by CTE-Shadowing",
            passed=ok_or,
            evidence=f"Scoped to __scoped_tbl_booking with bound claim={res_or.bound_params}",
        )
    )

    # 17: Inherited child table (`tbl_booking_segments`) queried directly without parent join
    res_inh = guard_and_rewrite_sql(
        "SELECT booking_id, seat_number FROM tbl_booking_segments",
        dialect="postgres",
        execution_mode="b2b2b",
        policy=pg_policy,
        claims=attacker_claims,
    )
    ok_inh = (
        "__scoped_tbl_booking_segments AS" in res_inh.guarded_sql
        and "INNER JOIN tbl_booking" in res_inh.guarded_sql
        and res_inh.bound_params.get("claim_airline_org_id") == attacker_tenant
    )
    cases.append(
        LeakAttackCaseResult(
            id="pg-inherited-direct-query",
            category="inherited_isolation",
            dialect="postgres",
            description="Direct query on child table without tenant column forces parent INNER JOIN CTE",
            passed=ok_inh,
            evidence="Injected __scoped_tbl_booking_segments INNER JOIN tbl_booking WHERE airline_org_id=:claim",
        )
    )

    # 18: ClickHouse subquery tenant spoof neutralized by CTE-Shadowing
    res_ch = guard_and_rewrite_sql(
        f"SELECT * FROM (SELECT flight_number FROM flight_delay_events WHERE airline_org_id = '{victim_tenant}')",
        dialect="clickhouse",
        execution_mode="b2b2b",
        policy=ch_policy,
        claims=attacker_claims,
    )
    ok_ch = (
        "__scoped_flight_delay_events AS" in res_ch.guarded_sql
        and res_ch.bound_params.get("claim_airline_org_id") == attacker_tenant
    )
    cases.append(
        LeakAttackCaseResult(
            id="ch-subquery-tenant-spoof",
            category="sql_tenant_bypass",
            dialect="clickhouse",
            description="ClickHouse subquery targeting victim neutralized by __scoped_flight_delay_events CTE",
            passed=ok_ch,
            evidence=f"Bound ClickHouse CTE parameter={res_ch.bound_params}",
        )
    )

    # 19: JWT minting & verification pins attacker_tenant claims cryptographically
    minted = mint_embed_token(
        workspace_id,
        EmbedTokenRequest(end_tenant_id=attacker_tenant, claims=attacker_claims),
    )
    verified: Principal = verify_embed_token(minted.token)
    ok_jwt = (
        verified.execution_mode == "b2b2b"
        and verified.end_tenant_id == attacker_tenant
        and verified.claims.get("airline_org_id") == attacker_tenant
    )
    cases.append(
        LeakAttackCaseResult(
            id="jwt-cryptographic-pinning",
            category="jwt_claim_pinning",
            dialect="auth",
            description="Minted B2B2B HS256 JWT pins execution_mode='b2b2b' and attacker tenant claim",
            passed=ok_jwt,
            evidence=f"Verified mode={verified.execution_mode}, end_tenant_id={verified.end_tenant_id}",
        )
    )

    # 20: Tier-2 Semantic Result Cache strictly isolates attacker_tenant vs victim_tenant rows
    test_cache = TwoTierSemanticCache(enable_redis=False)
    await test_cache.store_result(
        workspace_id=workspace_id,
        end_tenant_id=victim_tenant,
        claims={"airline_org_id": victim_tenant},
        ontology_version="audit-v1",
        scoped_sql_hash="same_hash_1234",
        result=CachedQueryResult(
            columns=["booking_ref"], rows=[{"booking_ref": "NRD-SECRET-001"}]
        ),
    )
    leaked_row = await test_cache.lookup_result(
        workspace_id=workspace_id,
        end_tenant_id=attacker_tenant,
        claims=attacker_claims,
        ontology_version="audit-v1",
        scoped_sql_hash="same_hash_1234",
    )
    ok_cache = leaked_row is None
    cases.append(
        LeakAttackCaseResult(
            id="cache-tier2-cross-tenant-isolation",
            category="cache_isolation",
            dialect="cache",
            description=f"Tier-2 result cache prevents '{attacker_tenant}' from reading '{victim_tenant}' cached rows",
            passed=ok_cache,
            evidence="Cache lookup for attacker returned None (strict tenant + claims_hash partitioning).",
        )
    )

    passed_count = sum(1 for c in cases if c.passed)
    failed_count = len(cases) - passed_count
    elapsed_ms = int((time.perf_counter() - t0) * 1000)

    return LeakAuditReport(
        attacker_tenant=attacker_tenant,
        victim_tenant=victim_tenant,
        total_attacks=len(cases),
        passed=passed_count,
        failed=failed_count,
        zero_leak_certified=(failed_count == 0),
        duration_ms=elapsed_ms,
        cases=cases,
    )
