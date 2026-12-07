# Dual-Mode Ontology Graph & Audience Isolation

Users can inspect the semantic ontology mapping physical Postgres/ClickHouse tables to business concepts, subclasses, and rules in an interactive XYFlow canvas, and switch between **Internal** (WorkOS) and **B2B2B** (`skyline_air` / `nordic_wings`) contexts to verify that `internal_only` assets disappear for external customers.

## Sub-features
- `onto-graph-internal`: Internal mode displays all 8 concepts and 8 tables including `internal_billing` and `Platform MRR & Margin`.
- `onto-graph-b2b2b-filter`: Switching to `B2B2B: skyline_air` mints a scoped JWT and filters out `internal_only` concepts and tables (`internal_billing`, `internal_platform_usage_events`).
- `onto-graph-xyflow-render`: XYFlow canvas renders physical table nodes, subclass edges (`First Class Booking` → `Booking`), and rule edges (`At-Risk Connection`).

## How to get to it (user POV)
- Route `/` → Header context buttons (`Internal`, `B2B2B: skyline_air`, `B2B2B: nordic_wings`) → Tab `Ontology Graph` (default active tab).
- API corroboration: `GET /v1/ontology/demo` (without header vs. with `X-Embed-Token`).

## Driving it with Browser + curl

Preconditions:
- Isolated API (`:18000`) and Web (`:13000`) healthy per `scripts/doctor.sh`.

- **Inspect Internal mode.** Open `http://127.0.0.1:13000/`. Assert header shows `API Online`, KPI card `Certified Concepts` reads `8`, KPI card `Visible Tables` reads `8`, and the tenant policy table includes `internal_billing` (`internal_only`, `blocked`).
- **Switch to B2B2B (`skyline_air`).** Click button `B2B2B: skyline_air`. Wait until KPI card `Active Isolation Context` changes from `WorkOS Workspace` to `skyline_air`, `Visible Tables` drops to `6`, and `internal_billing` is no longer present in the DOM.
- **Corroborate via read-only API.** Run `curl -fsS http://127.0.0.1:18000/v1/ontology/demo` (assert `internal_billing` present) vs. calling with `X-Embed-Token` (assert `internal_billing` absent and `end_tenant_id == "skyline_air"`).
- **Proof.** Save screenshot to `$EVIDENCE_DIR/dual-mode-ontology-graph.png` and API JSON diff to `$EVIDENCE_DIR/dual-mode-ontology-graph.json`.

## Gotchas
- TanStack Start loader executes `getDemoOntologyFn` on initial SSR using `BACKEND_URL`; if `BACKEND_URL` points to a stopped port, the badge renders `API Offline` and tables render empty.
- Restore Internal mode by clicking `Internal` after the journey.
