# Zero-Leak SQL Guard Playground

Users paste or select candidate PostgreSQL or ClickHouse SQL queries and inspect how the fail-closed `sqlglot` AST guard rewrites them with `__scoped_*` CTE-Shadowing or rejects unauthorized tables, system catalogs, table functions, and mutations.

## Sub-features
- `guard-pg-inherited`: PostgreSQL query joining `tbl_booking`, `tbl_booking_segments` (inherited), `tbl_flight`, and `ref_airports` (shared) shadows the three tenant tables and leaves `ref_airports` unscoped.
- `guard-clickhouse-direct`: ClickHouse query on `flight_delay_events` injects `__scoped_flight_delay_events`.
- `guard-adversarial-block`: `internal_billing`, `system.tables`, ClickHouse `url()`, `DELETE`, and multi-statement queries are rejected with HTTP 400 (`Blocked by SQL Guard`).

## How to get to it (user POV)
- Route `/` → Tab `SQL Guard` (or Sidebar `SQL Guard Playground`) → Preset SQL buttons → `Run CTE-Shadow Guard`.
- API entry point: `POST /v1/guard/preview`.

## Driving it with Browser + curl

Preconditions:
- Isolated API (`:18000`) and Web (`:13000`) healthy per `scripts/doctor.sh`.

- **Run PostgreSQL B2B2B guard.** Switch header to `B2B2B: skyline_air`, open tab `SQL Guard`, click `At-Risk First Class (PG)`, click `Run CTE-Shadow Guard`. Assert `Mode: b2b2b`, `Shadowed` badge lists `tbl_booking, tbl_booking_segments, tbl_flight`, and output includes `LIMIT 500`.
- **Run Blocked table test.** Click `Blocked: internal_billing`, click `Run CTE-Shadow Guard`. Assert red alert banner displays `Blocked by SQL Guard: B2B2B access denied: table 'internal_billing' is blocked or unclassified.`
- **Proof.** Save screenshot `$EVIDENCE_DIR/sql-guard-playground.png` and curl outputs `$EVIDENCE_DIR/sql-guard-playground.json`.

## Gotchas
- When authenticated with an `X-Embed-Token`, the API ignores any caller-supplied `execution_mode: "internal"` or spoofed `claims` in the request body and pins the verified JWT claims.
