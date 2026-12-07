# OntoSQL — Ontology-Driven Text-to-SQL SaaS (Internal + B2B2B)

A multi-tenant semantic ontology and governed Text-to-SQL platform supporting **both Internal Analytics** (WorkOS AuthKit + RBAC) and **B2B2B Customer-Facing Embedded/MCP** (`POST /v1/embed/tokens` + fail-closed `sqlglot` CTE-Shadowing).

## Architecture Overview
* **Web Studio (`apps/web`):** TanStack Start (React 19) + **Vite+** (`vp`) + **TypeScript 7** + **Effect TS v4** server layer + **Tailwind CSS v4 & shadcn/ui (`dashboard-01`)** + `@workos/authkit-tanstack-react-start`
* **API & Agent Core (`apps/api`):** FastAPI + PydanticAI (Multi-Provider + OpenRouter) + `sqlglot` CTE-Shadow Guard + PostgreSQL & ClickHouse Connectors + Gemini Decisions API (`google/gemini-decision-1`) + Gemini Embedding 2 (1024-dim MRL)
* **Data Plane (`docker-compose.yml`):**
  * **PostgreSQL 17 (`pgvector` + `tsvector` + RLS):** Internal ontology store + seeded multi-tenant `sample_airline` Postgres target DB
  * **ClickHouse 24.8:** Seeded multi-tenant `sample_airline_events` OLAP target DB
  * **Valkey 8:** 2-Tier semantic cache (shared SQL template cache + strictly isolated end-tenant result cache)

## Quick Start

1. **Copy environment variables:**
   ```bash
   cp .env.example .env
   ```
2. **Start local Postgres 17 (`pgvector`), ClickHouse, and Valkey:**
   ```bash
   just infra
   ```
3. **Run database migrations & start the FastAPI backend (`:8000`):**
   ```bash
   just migrate
   just api
   ```
4. **Start the TanStack Start + Vite+ frontend (`:3000`):**
   ```bash
   just web
   ```
5. **Run all verification checks (API leak tests + Vite+ `vp check` & `vp build`):**
   ```bash
   just check
   ```

## Self-host OntoSQL

The self-host Compose stack runs the Studio, FastAPI, PostgreSQL, and Valkey on your server. It provisions the built-in PostgreSQL airline sample, runs migrations before startup, and exposes the Studio on loopback. The standalone Studio uses one operator login and one workspace.

1. Copy `.env.self-host.example` to `.env.self-host`. Use a separate `openssl rand -hex 32` value for each of the database password, JWT secret, Studio password, and Studio API token. Generate the DSN encryption key with `openssl rand -base64 32 | tr '+/' '-_'`. Keep the encryption key when upgrading or restoring backups.
2. Run `docker compose --env-file .env.self-host -f compose.self-host.yml up --build -d`.
3. Open `http://localhost:3000` and sign in with the Studio credentials. For remote use, put an HTTPS reverse proxy or authenticated private tunnel in front of the Studio listener.
4. Open **Settings → Generation model** to select a provider and model for business model drafting and SQL generation. For OpenRouter, search its model catalog by name or enter a model ID manually. Under **Decision model (System One)**, use the same `OPENROUTER_API_KEY` to pick a decision model, such as Jev 1.14 or Gemini Decision 1, for connected-source questions. **Server default** uses `DECISION_PROVIDER` and `DECISION_MODEL`. Under **Reranker**, you can choose an OpenRouter model to shortlist ontology items before the decision check. Provider credentials and embedding settings are managed in the API environment.

The API, PostgreSQL, and Valkey listen on the Compose network. For programmatic access, route the required endpoints through your authenticated gateway. The MCP bridge remains a separately runnable process with a scoped caller token and the API URL. Its tools accept the published `version_id` for connected sources.

## Test with Titanic passenger data

The `titanic` Compose service loads 891 passengers with known survival outcomes, plus passenger-class and embarkation-port tables joined by foreign keys. The passenger data comes from the CC0 [`titanic` R package](https://cran.r-project.org/package=titanic), pinned to [this source revision](https://github.com/paulhendricks/titanic/blob/53be2fd391100044594de004d559858077a10c43/inst/data-raw/train.csv).

| OntoSQL API runs | Start the fixture | Read-only connection string |
| --- | --- | --- |
| On your host | `docker compose up -d --wait titanic` | `postgresql://titanic_reader:titanic_readonly@127.0.0.1:5433/titanic` |
| In the self-hosted Compose stack | `docker compose --env-file .env.self-host -f compose.self-host.yml --profile titanic up -d --wait titanic` | `postgresql://titanic_reader:titanic_readonly@titanic:5432/titanic` |

In **Data sources → Add data source**, choose **PostgreSQL**, name it **Titanic**, paste the connection string, and select the `titanic` schema. Build the model, then try these questions under **Test questions**.

- How many passengers in the dataset survived? **342 of 891**.
- What was the survival rate by passenger class? **First 62.96%, second 47.28%, third 24.24%**.
- Which embarkation port had the most passengers? **Southampton, 644**.
