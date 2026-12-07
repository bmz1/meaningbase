set dotenv-load
set shell := ["zsh", "-cu"]

# Show available recipes
default:
    @just --list

# Start local PostgreSQL 17 (pgvector), ClickHouse 24.8, and Valkey 8
infra:
    docker compose up -d

# Stop local Docker services
infra-down:
    docker compose down

# Run Alembic database migrations on semantic_ontology
migrate:
    cd apps/api && uv run alembic upgrade head

# Start FastAPI backend on :8000
api:
    cd apps/api && uv run uvicorn app.main:app --reload --port 8000

# Start stateless Dual-Mode / White-Label FastMCP server on :3003
mcp:
    cd apps/mcp && uv run python server.py

# Start TanStack Start + Vite+ web studio on :3000
web:
    cd apps/web && npm run dev

# Format, lint, and typecheck web app with Vite+ (Oxfmt + Oxlint + TS 7)
web-check:
    cd apps/web && npm run check

# Build web app with Vite+
web-build:
    cd apps/web && npm run build

# Run FastAPI unit & B2B2B cross-tenant leak guard tests
test-api:
    cd apps/api && uv run pytest -v

# Run all checks (API tests + Vite+ check & build)
check: test-api web-check web-build
