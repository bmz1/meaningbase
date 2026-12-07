# Governed Ask & Provenance Ledger

Users ask natural-language analytics questions across PostgreSQL and ClickHouse using **Gemini Decisions API (`google/gemini-decision-1`)** for reranking/answerability gating, inspect the deterministically CTE-shadowed SQL, view query rows (when Docker DBs are live), and audit the **"What Was Considered" Provenance Card**.

## Sub-features
- `ask-whiteboard-b2b2b`: Asking *"What first class bookings have at-risk connections?"* under `B2B2B: skyline_air` applies `At-Risk Connection` and wraps `tbl_booking` + `tbl_booking_segments` (inherited) with `__scoped_*` CTEs bound to `skyline_air`.
- `ask-clickhouse-routing`: Asking *"What are the average flight delay minutes by delay reason?"* routes to `clickhouse` and scopes `flight_delay_events`.
- `ask-internal-vs-b2b2b-block`: Asking *"Show platform gross margin and MRR by airline"* succeeds in `Internal` mode (`internal_billing`) and is **blocked** in `B2B2B` mode (`guarded_sql: null`).

## How to get to it (user POV)
- Route `/` → Sidebar `Ask Your Data` (or Tab `Ask & Provenance`) → Preset buttons + Question input + `Ask` button.
- API entry point: `POST /v1/ask` and read-only corroboration `GET /v1/provenance`.

## Driving it with Browser + curl

Preconditions:
- Isolated API (`:18000`) and Web (`:13000`) healthy per `scripts/doctor.sh`.
- Note whether `OPENROUTER_API_KEY` and Docker Postgres/ClickHouse are live or running in stand-in preview mode.

- **Drive B2B2B At-Risk First Class journey.** Click `B2B2B: skyline_air` in the header, open tab `Ask & Provenance`, click preset `At-Risk First Class (PG)`, click `Ask`. Wait for badge `answered` or `sql_preview_only`. Assert output SQL contains `__scoped_tbl_booking` and `__scoped_tbl_booking_segments`, and Provenance card shows `At-Risk Connection` and `"claim_airline_org_id": "skyline_air"`.
- **Drive B2B2B Blocked Internal Query.** Click preset `Platform Gross Margin (Internal Only)`, click `Ask`. Assert status badge shows `blocked` or `unanswerable` and no `internal_billing` SQL is exposed.
- **Corroborate via HTTP API.** POST identical payloads to `http://127.0.0.1:18000/v1/ask` with `X-Embed-Token` and assert response JSON matches UI provenance.
- **Proof.** Save screenshot `$EVIDENCE_DIR/ask-and-provenance.png` and API transcript `$EVIDENCE_DIR/ask-and-provenance.json`.

## Gotchas
- Without Docker running (`just infra`), `execute_query: true` gracefully degrades to `status: "sql_preview_only"` with empty `rows`; live row execution requires Docker Postgres (`5432`) and ClickHouse (`8123`).
- Without `OPENROUTER_API_KEY` / `GEMINI_API_KEY`, `decision_model` reports `google/gemini-decision-1 (local-fallback)`; record this stand-in boundary in `summary.md`.
