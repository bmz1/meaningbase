# meaningbase — Agent Engineering Guidelines

meaningbase is a multi-tenant semantic ontology and governed Text-to-SQL SaaS supporting **Internal Analytics** (WorkOS AuthKit) and **B2B2B Embedded / MCP** (scoped HS256 JWTs + fail-closed `sqlglot` CTE-Shadowing).

## Repository Map & Verification Commands

- `apps/api` — FastAPI backend, SQL Guard, connectors (PostgreSQL / ClickHouse), LLM/Decision/Embedding providers, 2-Tier Valkey cache
- `apps/mcp` — Stateless FastMCP bridge (holds **zero** DB credentials or LLM keys; forwards caller tokens only)
- `apps/web` — TanStack Start (React 19) + Vite+ + TypeScript 7 + Effect TS v4 studio

Run before concluding changes:
- Python lint: `cd apps/api && uv run ruff check app tests ../mcp/server.py`
- Python tests: `cd apps/api && uv run pytest -v`
- Web & full check: `just check`

---

## Core Security Invariants (Non-Negotiable)

1. **Fail-Closed Everything**:
   - B2B2B SQL must pass `guard_and_rewrite_sql` (`app/sql_engine/guard.py`) with a `TenantPolicySpec` and verified JWT claims. Unclassified tables are denied by default.
   - Row limits apply to all read roots (`SELECT`, `UNION`, `INTERSECT`, `EXCEPT`) and non-integer `LIMIT` expressions are capped fail-closed.
   - Reject reserved `__scoped_*` CTE/table references in user/LLM SQL.
   - Decision safety gates (`is_safe_read_intent`) must default to `False` (`0.0`) when omitted or malformed.
2. **Strict Tenant Isolation in Caches & Audit**:
   - Tier-1 cache stores **unscoped SQL templates only** (zero customer rows) and always re-runs CTE-Shadowing per caller.
   - Tier-2 result cache is always partitioned by `(workspace_id, end_tenant_id, claims_hash, ontology_version, scoped_sql_hash)`.
   - Never fall back silently to demo ontology/policy when an explicit `version_id` fails to load; return `404` or `503`.
3. **Stateless MCP**: `apps/mcp/server.py` must never access databases, DSN encryption keys, or LLM provider keys directly.

---

## Python Engineering Principles (`apps/api` & `apps/mcp`)

### 1. Project Structure & Layering (`python-project-structure`)
- **Downward Dependencies Only**: `api` → `sql_engine` / `ontology` / `evals` → `connectors` / `llm` / `db` / `auth` / `exceptions` / `resilience`. Services, pipelines, and evals must **never** import from `app.api.*`.
- **Focused Modules**: Keep one concept per file; split modules once they grow past ~300–500 lines or accumulate unrelated responsibilities.
- **Explicit Public APIs**: Define `__all__` in modules and package `__init__.py` files; keep `__init__.py` exports cycle-free (export leaf symbols only).
- **Absolute Imports**: Always use absolute imports (`from app.sql_engine.guard import ...`).

### 2. Design Patterns & Clean Boundaries (`python-design-patterns`)
- **Single Source of Truth**: Share one core implementation rather than duplicating flows (e.g., `run_governed_ask` and `stream_governed_ask` share `execute_governed_ask_events`; demo airline fixtures live solely in `app/ontology/demo_airline.py`).
- **Dependency Injection**: Inject external collaborators (`DatabaseConnector`, `LlmClient`, `DecisionEngine`, `TwoTierSemanticCache`, `httpx.AsyncClient`) rather than hardcoding concrete instances inside business logic.
- **Reusable FastAPI Dependencies**: Use `CurrentPrincipal`, `InternalPrincipal` (`app/auth/security.py`), and `DbSession` (`app/db/session.py`) with `Annotated[..., Depends(...)]` instead of repeating auth checks or calling `Depends(...)` in defaults (`B008`).
- **Avoid N+1 Queries**: Batch child/metadata lookups with `IN (...)` / `GROUP BY` and use bulk `UPDATE` statements for batch state transitions.

### 3. Configuration & Secrets (`python-configuration`)
- **Typed Settings Only**: Read environment variables exclusively through `Settings(BaseSettings)` (`app/config.py`) or `McpSettings` (`apps/mcp/server.py`)—never scatter raw `os.getenv()` across modules.
- **Protect Secrets & Fail Fast**: Store secrets and API keys as `SecretStr`. Reject default dev secrets/passwords or missing `DSN_ENCRYPTION_KEY` at startup when `environment != "development"`.
- **Wire & Document All Knobs**: Every setting (timeouts, row limits, URLs, MCP vars) must be consumed by runtime code and documented in `.env.example`. Resolve `.env` paths from `Path(__file__)`, not CWD.

### 4. Error Handling (`python-error-handling`)
- **Typed Domain Exceptions**: Raise subclasses of `MeaningbaseError` (`app/exceptions.py`) from service/domain layers; map them to HTTP responses centrally in `app/main.py`.
- **No Blind Exception Swallowing (`BLE001`)**: Never write bare `except Exception: pass`. Catch specific exception types (e.g., `(SQLAlchemyError, OSError)`, `(psycopg.Error, ClickHouseError)`) and log structured warnings with context.
- **Never Leak Internal Details**: Log full tracebacks server-side, but return sanitized error messages in HTTP responses (never expose raw DSNs, credentials, or driver internals).
- **Batch Partial Failures**: Chunk external batch calls (e.g., 100 items per Google `batchEmbedContents` call) and tolerate transient batch failures without rolling back unrelated user edits.

### 5. Resilience & Resource Lifecycle (`python-resilience`, `python-anti-patterns`)
- **Centralized Transient Retries**: Use `app/resilience.py` (`tenacity` with exponential backoff + jitter, attempt + total-delay caps, and warning logs) for external HTTP/LLM calls. Retry **only** transient errors (`ConnectError`, timeouts, HTTP `{429, 500, 502, 503, 504}`)—never `ValueError`/4xx bugs, and avoid double-retrying across layers.
- **Timeouts & Circuit Breakers**: Set explicit connect/read/statement timeouts on every HTTP and database call. Use cooldown circuit breaking for optional dependencies like Valkey (`TwoTierSemanticCache`).
- **Managed Resource Pools**: Reuse pooled `httpx.AsyncClient`, `aioredis.Redis`, and SQLAlchemy `AsyncEngine` instances initialized and closed in FastAPI `lifespan` (`app/main.py`). Close synchronous clients (`ClickHouseConnector`) in `try/finally`.
- **Async & SQL Safety**: Never perform blocking network/disk I/O directly on the async event loop (cache `PyJWKClient` and offload via `asyncio.to_thread`). Wrap fallible Postgres profiling queries in `SAVEPOINT` (`async with conn.transaction():`). Rewrite SQL placeholders with word-boundary regexes—never plain `str.replace()`.

### 6. Type Safety (`python-type-safety`)
- **Annotate All Public APIs**: Every function, method, fixture, and collection must have full type annotations using Python 3.12+ syntax (`T | None`, PEP 695 generics `def fn[T](...)`, parameterized collections like `list[str]`).
- **Centralize Domain Types**: Share `Literal` / `StrEnum` aliases (`Dialect`, `ExecutionMode`, `Audience`, `CertStatus`, `TableIsolationMode`) rather than redefining them across modules or passing raw `str`.
- **Minimize `Any` & Use Typed DTOs**: Return Pydantic response models (or `TypedDict`s) at API, retriever, and provider boundaries instead of `dict[str, Any]`. Reserve `Any` strictly for dynamic SQL row values or untyped third-party SDKs.
- **No Unnecessary `# type: ignore`**: Narrow types explicitly with `if x is None:` guards, `Protocol` interfaces, or `Model.model_validate(...)` at DB/JSON boundaries instead of suppressing type checks.
- **Enforce Statically**: Run static type checking (`pyright` or `mypy --strict` on `app/`) alongside `ruff check` and `pytest` as it is adopted.

### 7. Testing Patterns (`python-testing-patterns`)
- **Deterministic Offline Unit Tests**: Keep unit tests isolated from live keys and services via `apps/api/tests/conftest.py` (use the `client` fixture so FastAPI `lifespan` runs cleanly; never instantiate module-level `TestClient(app)`).
- **Test Beyond Happy Paths**: Every feature or bug fix must include tests for error paths, fail-closed security boundaries, edge cases, retry vs. non-retry behavior (via `httpx.MockTransport` or injected fakes), and TTL expiry (via injected clocks).
- **Lint Hygiene**: Keep `ruff check` (`E, F, I, UP, B, SIM, BLE`) at 0 warnings before finishing.
