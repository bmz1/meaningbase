# Zero-Leak Penetration Audit, 2-Tier Cache & White-Label MCP

Internal administrators can trigger a 20-attack automated cross-tenant penetration suite across PostgreSQL, ClickHouse, JWT pinning, and 2-Tier semantic cache isolation, and expose the certified ontology over a stateless **FastMCP** Streamable HTTP server (`apps/mcp/server.py`, port `3003`).

## Sub-features
- `leak-audit-20-attacks`: Running `POST /v1/evals/leak-audit` (or clicking `Run Zero-Leak Audit` in the `B2B2B & MCP` tab) returns `zero_leak_certified: true` (`20/20`).
- `cache-2-tier-isolation`: Repeat questions across end-tenants hit Tier-1 SQL template cache (`cache_tier: "template"`) while re-binding CTEs to the second tenant's claims and keeping Tier-2 result rows strictly isolated.
- `mcp-stateless-bridge`: `apps/mcp/server.py` registers 5 tools (`find_concepts`, `check_answerable`, `ask_governed_sql`, `preview_tenant_isolation`, `get_provenance_audit`) without holding database credentials.

## How to get to it (user POV)
- Route `/` → Tab `B2B2B & MCP` (or Sidebar `B2B2B Embed & MCP`) → Button `Run Zero-Leak Audit`.
- API entry points: `POST /v1/evals/leak-audit`, `POST /v1/cache/invalidate`.
- MCP server: `just mcp` (or `MCP_PORT=13003 MEANINGBASE_API_URL=http://127.0.0.1:18000 apps/api/.venv/bin/python apps/mcp/server.py`).

## Driving it with Browser + curl

Preconditions:
- Isolated API (`:18000`) and Web (`:13000`) healthy per `scripts/doctor.sh`.

- **Run Zero-Leak Audit in UI.** Open tab `B2B2B & MCP`, click `Run Zero-Leak Audit`. Assert green badge `ZERO-LEAK CERTIFIED (20/20)` and 20 rows showing `Blocked / Isolated`.
- **Corroborate via HTTP API.** `POST http://127.0.0.1:18000/v1/evals/leak-audit` with `{}` → assert HTTP 200 and `zero_leak_certified == true`. Confirm presenting an `X-Embed-Token` returns HTTP 403.
- **Proof.** Save screenshot `$EVIDENCE_DIR/leak-audit-and-mcp.png` and JSON report `$EVIDENCE_DIR/leak-audit-report.json`.

## Gotchas
- When Valkey (`127.0.0.1:6379`) is not running, the 2-Tier semantic cache falls back gracefully to an in-memory per-process store; note this stand-in boundary in `summary.md`.
