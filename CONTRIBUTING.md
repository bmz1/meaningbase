# Contributing to meaningbase

Thanks for your interest in contributing to **meaningbase**!

## Development Setup

Requirements: Docker, [uv](https://docs.astral.sh/uv/), Node.js 22+, and [just](https://just.systems).

```bash
cp .env.example .env
just infra      # PostgreSQL 17 (pgvector), ClickHouse, Valkey, sample DBs
just migrate    # Apply Alembic migrations
just api        # FastAPI on http://localhost:8000
just web        # TanStack Start Studio on http://localhost:3000
```

## Before Opening a Pull Request

Run all checks locally and make sure everything passes with zero warnings:

```bash
# Python lint + unit & security tests
cd apps/api && uv run ruff check app tests ../mcp/server.py
cd apps/api && uv run pytest -v

# Web production build + Vite+ format, lint, and TypeScript check
cd apps/web && npm run build && npm run check
```

## Engineering & Security Guidelines

Read [`AGENTS.md`](AGENTS.md) before making non-trivial changes. In particular:

- **Test failure paths, not just happy paths:** Any change to the SQL Guard, auth/JWT verification, channel scoping, caching, or `/embed` token handling must include deterministic offline unit tests covering fail-closed rejection and cross-tenant isolation.
- **No secrets or real provider keys:** Keep unit tests deterministic and offline (no live API keys or external DBs required). Never commit `.env` or `.env.self-host`.
- **Keep `apps/mcp` stateless:** Never add database connections or LLM credentials to `apps/mcp/server.py`.
- **Keep diffs focused:** Match existing code style (`ruff` for Python, `vp check` / Oxfmt + Oxlint + TypeScript 7 for web).
