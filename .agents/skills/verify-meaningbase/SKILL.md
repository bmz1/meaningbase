---
name: verify-meaningbase
description: Launch meaningbase (FastAPI + TanStack Start/Vite+ + optional Docker Postgres/ClickHouse/Valkey), exercise real Internal and B2B2B ontology/Text-to-SQL journeys, verify cross-tenant isolation, and capture durable evidence. Use when verifying UI flows, API behavior, or B2B2B security boundaries in this repository.
---

# Verify meaningbase

Repository-local verification skill for **meaningbase** (Ontology-Driven Text-to-SQL SaaS supporting both **Internal WorkOS** and **B2B2B Embedded/MCP** modes).

Read [features/README.md](features/README.md) and the relevant feature file **before** driving the app.

## Surfaces
- **Primary UI:** TanStack Start + Vite+ (`apps/web`, `dashboard-01` studio) — default port `3000` (use isolated port `13000` during verification).
- **Backend API:** FastAPI + PydanticAI + `sqlglot` (`apps/api`) — default port `8000` (use isolated port `18000` during verification).
- **Optional Live Data Plane:** Docker Compose (`postgres` pgvector:pg17 on `5432`, `valkey` on `6379`, `clickhouse` on `8123`).

> **Stand-in vs. Live DB Boundary:** The core API (`/health`, `/v1/me`, `/v1/ontology/demo`, `/v1/embed/tokens`, `/v1/guard/preview`, `/v1/ask` with `execute_query: false`) and the full TanStack Start UI work **without** Docker running (using WorkOS dev bypass when `WORKOS_API_KEY` is unset and deterministic fallback SQL/decision engines when `OPENROUTER_API_KEY` is unset). Persistent source CRUD (`/v1/sources`, `/profile`, `/auto-draft`, `/publish`, `/ossie.yaml`) and live SQL execution (`execute_query: true`) require `just infra && just migrate`. Always record which boundary was active in your proof report.

## Launch (Isolated Instance)

Run on dedicated verification ports (`API_PORT=18000`, `WEB_PORT=13000`) with a run-owned scratch directory so you never disturb a developer's running `:8000` / `:3000` servers.

```bash
export RUN_DIR="$(mktemp -d /tmp/verify-meaningbase-run.XXXXXX)"
export EVIDENCE_DIR="${EVIDENCE_DIR:-/tmp/verify-meaningbase-evidence-$(date +%Y%m%d-%H%M%S)}"
mkdir -p "$EVIDENCE_DIR"
export API_PORT=18000
export WEB_PORT=13000
```

### 1. Start Optional Docker Data Plane (Only if testing persistent sources or live query rows)
```bash
just infra
just migrate
```
*(Do not tear down shared Docker volumes if the user already had `onto-postgres` / `onto-clickhouse` running; record whether Docker was started by this run.)*

### 2. Launch Isolated FastAPI Backend
```bash
(
  cd apps/api
  .venv/bin/uvicorn app.main:app --host 127.0.0.1 --port "$API_PORT" \
    >"$RUN_DIR/api.log" 2>&1 &
  echo $! >"$RUN_DIR/api.pid"
)
```

### 3. Launch Isolated TanStack Start Frontend (Pointed at Isolated API)
```bash
(
  cd apps/web
  BACKEND_URL="http://127.0.0.1:$API_PORT" \
    ./node_modules/.bin/vp dev --host 127.0.0.1 --port "$WEB_PORT" \
    >"$RUN_DIR/web.log" 2>&1 &
  echo $! >"$RUN_DIR/web.pid"
)
```

### 4. Readiness Check (Wait for Functional Usability, Not Just Open Ports)
```bash
# Wait for FastAPI /health JSON
for i in $(seq 1 30); do
  if curl -fsS "http://127.0.0.1:$API_PORT/health" | grep -q '"status":"ok"'; then break; fi
  sleep 0.5
done

# Wait for TanStack Start SSR to render the Ontology Studio heading
for i in $(seq 1 40); do
  if curl -fsS "http://127.0.0.1:$WEB_PORT/" | grep -q "Semantic Ontology"; then break; fi
  sleep 0.5
done
```

## Doctor (Read-Only Check)

Run before driving features and whenever behavior looks unexpected:

```bash
.agents/skills/verify-meaningbase/scripts/doctor.sh \
  --api-url "http://127.0.0.1:$API_PORT" \
  --web-url "http://127.0.0.1:$WEB_PORT" \
  --pid-dir "$RUN_DIR"
```

Checks:
1. Owned PIDs (`api.pid`, `web.pid`) are alive.
2. FastAPI `/health` returns `status: "ok"`, expected `decision_model`, `embedding_model`, and `embedding_dimensions: 1024`.
3. `/v1/me` confirms active auth mode (`internal` WorkOS dev bypass or live WorkOS JWT).
4. Web SSR (`GET /`) serves `200 OK` with `API Online` badge (proving TanStack Start Effect v4 `ServerRuntime` reached the isolated FastAPI backend).
5. Optional Docker infra port probe (`5432` Postgres, `8123` ClickHouse, `6379` Valkey) reported as `LIVE` or `SKIPPED`.

## Drive

- **Browser / Visual UI:** Use an available browser automation harness (e.g., Playwright or built-in browser agent) against `http://127.0.0.1:$WEB_PORT/`. Prefer accessible role/text selectors (`button:has-text("B2B2B: skyline_air")`, `tab[name="Ask & Provenance"]`, `button:has-text("Ask")`) over coordinates.
- **HTTP / API & SSR Corroboration:** Use `curl` + Python/JSON assertions against `http://127.0.0.1:$API_PORT` to corroborate UI state, minted JWT claims, and fail-closed SQL guard outputs.
- **Automated Regression Baseline:** `apps/api/.venv/bin/pytest -v apps/api/tests` (16 tests) and `npm --prefix apps/web run check && npm --prefix apps/web run build`.

See the feature map in [features/README.md](features/README.md) for exact recipes per user journey.

## Evidence

Write all proof artifacts to `$EVIDENCE_DIR` (outside `$RUN_DIR` so cleanup preserves them):
- `doctor.txt` — full output of `scripts/doctor.sh`
- `<feature-id>-trace.json` or `<feature-id>-http.txt` — exact requests, status codes, guarded SQL, bound claims, and provenance payloads
- `<feature-id>.png` — browser screenshot showing the rendered UI result after driving a visual feature
- `summary.md` — feature ID, entry point, expected vs. observed result, stand-in boundaries (e.g., Docker/LLM offline), and cleanup confirmation

## Cleanup

Stop **only** the PIDs started by this run (never `pkill uvicorn` or `pkill node`) and remove `$RUN_DIR`, preserving `$EVIDENCE_DIR`:

```bash
for pidfile in "$RUN_DIR/web.pid" "$RUN_DIR/api.pid"; do
  if [ -f "$pidfile" ]; then
    PID="$(cat "$pidfile")"
    kill "$PID" 2>/dev/null || true
    sleep 0.5
    kill -9 "$PID" 2>/dev/null || true
  fi
done
rm -rf "$RUN_DIR"
ls -la "$EVIDENCE_DIR"
```
