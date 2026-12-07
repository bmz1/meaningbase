# meaningbase Feature Verification Map

## Scope & Primary Surface
- **Primary Surface:** TanStack Start + Vite+ (`apps/web`, routed shadcn/ui `dashboard-01` studio: `/`, `/sources`, `/annotate`, `/ontology`, `/chat`, `/security`) backed by Effect TS v4 server functions and Vercel AI SDK v7 (`POST /api/chat` → `POST /v1/chat/vercel`) calling FastAPI (`apps/api`).
- **Secondary Surface:** Direct FastAPI REST API (`http://127.0.0.1:$API_PORT`) for B2B2B server-to-server token minting, SQL guard previews, data-source profiling, table annotations, Golden SQL, and Vercel AI streaming.

## Baseline Prerequisites
1. **Isolated Instance:** API on `127.0.0.1:18000` (`API_PORT=18000`), Web on `127.0.0.1:13000` (`WEB_PORT=13000`, `BACKEND_URL=http://127.0.0.1:18000`), owned PIDs recorded in `$RUN_DIR`.
2. **Authentication:** Internal mode uses WorkOS AuthKit (or local dev steward bypass when `WORKOS_API_KEY` is unset); B2B2B mode uses short-lived JWTs minted via `POST /v1/embed/tokens`.
3. **Doctor Check:** Run `.agents/skills/verify-meaningbase/scripts/doctor.sh --api-url http://127.0.0.1:$API_PORT --web-url http://127.0.0.1:$WEB_PORT --pid-dir "$RUN_DIR"` and save stdout to `$EVIDENCE_DIR/doctor.txt`.
4. **Optional Live DB Fixtures:** Features marked *Requires Docker* need `just infra && just migrate` (seeded `sample_airline` Postgres + `sample_airline_events` ClickHouse).

## Driving Conventions & Baseline Restoration
- Switch back to **Internal** mode (`button:has-text("Internal")`) between UI journeys so no residual B2B2B `embedToken` remains in client state.
- Use accessible names (`button`, `tab`, `textbox`) and HTTP endpoints rather than coordinates.

## Proof Requirements
Every verified journey must record in `$EVIDENCE_DIR`:
- Feature ID, entry point exercised, exact commands or UI actions, expected vs. observed output, and artifact file paths.
- HTTP/API journeys: capture full request/response JSON and HTTP status codes.
- Visual journeys: capture a screenshot and corroborate via a read-only API call.
- Mutations (e.g., creating a source, auto-drafting, publishing): corroborate through a second read-only view (`GET /v1/sources` or `GET /v1/ontology/versions/{id}/ossie.yaml`).

## Skip Reporting
If a precondition (such as Docker Postgres/ClickHouse or live `OPENROUTER_API_KEY`) is absent, record the exact feature ID, attempted entry point, and missing prerequisite as **SKIPPED**—never claim it passed via a different path.

## Principal Features
1. [Dual-Mode Ontology Graph & Audience Isolation](dual-mode-ontology-graph.md) — Internal vs. B2B2B switcher, XYFlow table-to-concept-to-rule graph, and strict hiding of `internal_only` assets in B2B2B mode.
2. [Governed Ask & Provenance Ledger](ask-and-provenance.md) — Natural-language Text-to-SQL across Postgres & ClickHouse, Gemini Decision 1 gate, CTE-Shadowed SQL, and "What Was Considered" provenance.
3. [Zero-Leak SQL Guard Playground](sql-guard-playground.md) — Interactive `sqlglot` CTE-Shadowing verification for Postgres (`direct` + `inherited` + `shared_reference`), ClickHouse, and adversarial escape blocking.
4. [Data Sources, Live Profiler, Auto-Draft & Ossie YAML](data-sources-and-auto-draft.md) — Connecting Postgres/ClickHouse, PII-safe schema profiling, PydanticAI/heuristic ontology drafting, publishing (`pg_notify`), and Apache Ossie YAML export *(Requires Docker)*.
5. [B2B2B Scoped Embed Tokens & Claim Pinning](b2b2b-embed-tokens.md) — Server-to-server `POST /v1/embed/tokens`, JWT claim enforcement against tenant spoofing, and privilege escalation denial.
6. [Zero-Leak Penetration Audit, 2-Tier Cache & White-Label MCP](leak-audit-and-mcp.md) — 20-attack automated cross-tenant leak suite, Tier-1 template / Tier-2 isolated result cache, and stateless FastMCP server (`:3003`).
