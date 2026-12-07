<div align="center">

# meaningbase

**Ask your database questions in plain English and get answers you can trust, for your team and for your customers.**

meaningbase turns a PostgreSQL or ClickHouse schema into a reviewed business model (an *ontology*),
then answers questions with SQL built only from those definitions. Every query passes a
fail-closed guard that limits each customer to their own rows. Self-hosted and open-source.

[Quick start](#quick-start) · [How it works](#how-it-works) · [Model providers](#model-providers) ·
[Embedding for customers](#answer-questions-for-your-customers) · [MCP](#use-it-from-ai-agents-mcp) ·
[Security](#security-model)

</div>

---

## Why meaningbase

Text-to-SQL demos are easy; text-to-SQL you can put in front of a CFO or a customer is not. Models
guess at joins, invent metrics, and have no idea which rows a given user may see. meaningbase puts a
**governed semantic layer** between the question and the database:

- **Answers come from definitions you reviewed.** Concepts, metrics, business rules and joins are
  drafted for you from the schema, then reviewed and published like code. The model can only use
  what the published model contains, and says so when something is missing.
- **Every answer shows how much to trust it.** *Verified answer* (matches a verified example
  question), *Reviewed definitions* (built only on certified items), or *Unreviewed*.
- **Customer data stays separated.** For embedded and API use, a guard rewrites every query so each
  customer only reads their own rows. Unclassified tables are denied by default.
- **It's yours.** Runs on your own servers with your own model provider: Gemini, OpenAI, Anthropic,
  OpenRouter, or any OpenAI-compatible server such as LiteLLM, vLLM or Ollama.

## Features

| | |
| --- | --- |
| **Auto-drafted business model** | Profiles tables, columns, keys and sample values, then drafts concepts, subtypes, synonyms, metrics, rules and joins. Each concept is checked against the real schema. Works without a model too (schema-only draft). |
| **Review and publish** | Searchable glossary editor for concepts, metrics, terms, rules and joins; non-destructive draft cloning (`v1 → Draft v2`), customer visibility controls, feedback triage inbox, and a health check that blocks publishing broken links or SQL. |
| **Conversational analyst** | Streaming chat that explores the model, asks when a question is ambiguous, runs one governed query, and replies with charts, KPIs, tables, 1-click CSV export, a short summary, and suggested follow-ups. |
| **Hybrid retrieval** | Full-text and vector search over the model, merged and expanded along joins, so large models stay focused. Verified examples are used as few-shot guidance, and an exact match skips the model entirely. |
| **Trust and audit** | Trust badges, a collapsible "How I got this" trace, the exact SQL that ran, thumbs up/down feedback with steward triage, and a provenance log of every question. |
| **Embeddable customer analytics** | Frameless `/embed` surface, `@meaningbase/react` (`MeaningbaseDrawer`, `MeaningbasePopup`, `MeaningbaseInline`), and zero-dependency `embed.js` with white-label theming, `postMessage` JWT handoff, and per-customer result caching. |
| **MCP server** | A stateless MCP bridge so AI agents can query governed data with the same guard. |
| **Portable models** | Import and export the business model as Ossie YAML. |

## How it works

### 1. Build the business model

```mermaid
flowchart LR
    A[Connect database] --> B[Profile schema<br/>tables, keys, samples]
    B --> C[Draft model<br/>concepts, metrics, rules, joins]
    C --> D[Review & test<br/>save verified examples]
    D --> E{Health check}
    E -- problems --> D
    E -- ready --> F[Publish<br/>certified version]
```

1. **Connect** a PostgreSQL or ClickHouse database with a read-only account. The connection string
   is stored encrypted.
2. **Profile** reads tables, columns, primary and foreign keys, a few sample values, and proposes
   which column identifies each customer (the tenant column).
3. **Draft** asks your generation model for a structured model, links every concept to a real
   table, and indexes it for full-text and vector search.
4. **Review and test** in the Studio. Good answers become verified examples.
5. **Publish** certifies every item. Publishing is refused while the health check finds errors.

### 2. Answer a question

```mermaid
flowchart LR
    Q[Question] --> S[Search the model<br/>hybrid retrieval]
    S --> X[Explore<br/>concepts, joins, examples]
    X --> G[Generate SQL<br/>from reviewed definitions]
    G --> R[Guard<br/>tenant scope, row limits]
    R --> DB[(Read-only<br/>query)]
    DB --> A[Answer<br/>chart, summary, trust badge]
```

The agent only sees the parts of the model the caller may see, uses defined joins rather than
guessing, and every statement goes through `guard_and_rewrite_sql` before it reaches the database.

## Quick start

You need Docker and an API key for a model provider (or a local OpenAI-compatible server).

```bash
git clone https://github.com/bmz1/meaningbase.git && cd meaningbase
cp .env.self-host.example .env.self-host
```

Fill in `.env.self-host`. Generate each secret separately:

```bash
openssl rand -hex 32                          # MEANINGBASE_DB_PASSWORD, B2B2B_JWT_SECRET,
                                              # MEANINGBASE_STUDIO_PASSWORD, MEANINGBASE_STUDIO_API_TOKEN
openssl rand -base64 32 | tr '+/' '-_'        # DSN_ENCRYPTION_KEY (keep it for upgrades and restores)
```

Add at least one provider key (for example `GEMINI_API_KEY` or `OPENROUTER_API_KEY`), then start
the stack with the Titanic sample database:

```bash
docker compose --env-file .env.self-host -f compose.self-host.yml --profile titanic up --build -d
```

Open <http://localhost:3000> and sign in with `MEANINGBASE_STUDIO_USER` / `MEANINGBASE_STUDIO_PASSWORD`.

### Try it with the Titanic dataset

1. **Data sources → Add data source → PostgreSQL**, name it `titanic`, and use:
   ```text
   postgresql://titanic_reader:titanic_readonly@titanic:5432/titanic
   ```
2. Select the `titanic` schema, then **Business model → Generate draft**.
3. In **Test questions**, ask and compare with the known answers:

   | Question | Expected |
   | --- | --- |
   | How many passengers survived? | 342 of 891 |
   | What was the survival rate by passenger class? | First 63.0%, second 47.3%, third 24.2% |
   | Which embarkation port had the most passengers? | Southampton, 644 |

4. Save a good answer as a verified example, **Publish**, then use **Ask**.

The passenger data comes from the CC0 [`titanic` R package](https://cran.r-project.org/package=titanic),
pinned to [this revision](https://github.com/paulhendricks/titanic/blob/53be2fd391100044594de004d559858077a10c43/inst/data-raw/train.csv).

### Try customer access with the multi-tenant SaaS dataset

Add `--profile saas` to the start command for a small invoicing app shared by four customer
accounts (`acme`, `globex`, `initech`, `umbrella`), plus two tables customers must never see.

1. Add a PostgreSQL source named `saas`:
   ```text
   postgresql://saas_reader:saas_readonly@saas:5432/saas
   ```
2. Generate the draft, check one answer in **Test questions**, and **Publish**.
3. In **Customer access**, choose `account_id`, click **Use suggestions** and save. Expect four
   tables filtered by customer, `invoice_lines` and `payments` filtered through `invoices`, `plans`
   and `countries` shared, and `internal_account_notes` and `ops_audit_log` hidden.
4. Share the suggested definitions, then **View as customer** and ask for counts of customers,
   invoices, invoice lines, payments and support tickets, plus the paid invoice total:

   | Customer | Customers | Invoices | Lines | Payments | Tickets | Paid total |
   | --- | --- | --- | --- | --- | --- | --- |
   | acme | 40 | 212 | 544 | 148 | 52 | 556,680.89 |
   | globex | 25 | 112 | 266 | 80 | 33 | 270,935.21 |
   | initech | 12 | 58 | 143 | 39 | 13 | 149,374.26 |
   | umbrella | 6 | 33 | 72 | 24 | 5 | 79,868.89 |

In local development the database is also on `127.0.0.1:5434` (`docker compose up -d saas`).

> The Studio listens on `127.0.0.1` only. For remote access, put an HTTPS reverse proxy or an
> authenticated private tunnel in front of it.

## Model providers

Provider keys and server addresses live in the API environment. Pick the generation model in
**Settings**, or set defaults with `LLM_MODEL_SQL_GEN` and `LLM_MODEL_DRAFT_ONTOLOGY` using
`<provider>:<model>`.

| Provider | Setting | Model example |
| --- | --- | --- |
| Google Gemini | `GEMINI_API_KEY` | `google-gla:gemini-4-hydrogen` |
| OpenAI | `OPENAI_API_KEY` | `openai:<model>` |
| Anthropic | `ANTHROPIC_API_KEY` | `anthropic:<model>` |
| OpenRouter | `OPENROUTER_API_KEY` | `openrouter:<vendor>/<model>` (searchable in Settings) |
| OpenAI-compatible | `OPENAI_COMPATIBLE_BASE_URL`, optional `OPENAI_COMPATIBLE_API_KEY` | `litellm:<model>` or `openai-compatible:<model>` |

### LiteLLM, vLLM, Ollama and LM Studio

Point meaningbase at any server that speaks the OpenAI API. The base URL includes the API prefix:

```bash
# LiteLLM proxy
OPENAI_COMPATIBLE_BASE_URL=http://host.docker.internal:4000/v1
OPENAI_COMPATIBLE_API_KEY=sk-your-litellm-key
LLM_MODEL_SQL_GEN=litellm:my-model-alias

# Ollama, fully local (no key needed)
OPENAI_COMPATIBLE_BASE_URL=http://host.docker.internal:11434/v1
LLM_MODEL_SQL_GEN=openai-compatible:qwen2.5-coder:32b
```

Use `host.docker.internal` when the model server runs on the Docker host; use
`http://localhost:...` when running the API directly. The URL is read only from server
configuration, never from requests.

### Embeddings and decision model

- **Embeddings** power vector search: `EMBEDDING_PROVIDER` is `gemini` (default), `openrouter`,
  `openai` or `openai_compatible`, with `EMBEDDING_MODEL`. The index uses 1024 dimensions, so pick
  a model that can return at least that many. Without embeddings, search falls back to full text.
- **Decision model** checks whether a question is answerable and reranks candidates:
  `DECISION_PROVIDER` (`gemini`, `openrouter`, `typesafe`) and `DECISION_MODEL`, or choose one in
  **Settings**.

All settings are documented in [`.env.example`](.env.example).

## Answer questions for your customers

Create a workspace API key (`mb_live_...`) under **Settings → Workspace API keys**, then have your
backend mint a short-lived token for the logged-in customer. Its claims fill the tenant filters you
set under **Customer access** (the sample airline filters on `airline_org_id`):

```bash
curl -X POST http://localhost:8000/v1/embed/tokens \
  -H "Authorization: Bearer $MEANINGBASE_API_KEY" \
  -H "Content-Type: application/json" \
  -d '{
    "end_tenant_id": "acme",
    "claims": {"airline_org_id": "acme"},
    "allowed_channels": ["embed_ui", "ask_api"],
    "ttl_seconds": 900
  }'
```

### Embed as a Slide-over Drawer, Floating Popup, or Inline Panel

Drop the white-labeled chat straight into your SaaS app using `@meaningbase/react` (`packages/react`)
or the zero-dependency script loader served from `/embed.js`. Tokens are passed via `postMessage`
(never in query strings) and refreshed seamlessly via `onTokenExpired`:

```tsx
import { useState } from 'react'
import { MeaningbaseDrawer } from '@meaningbase/react'

export function AskAiButton({ embedToken, refreshEmbedToken }: Props) {
  const [open, setOpen] = useState(false)
  return (
    <>
      <button onClick={() => setOpen(true)}>Ask AI</button>
      <MeaningbaseDrawer
        open={open}
        onOpenChange={setOpen}
        hostUrl="https://analytics.yourapp.com"
        token={embedToken}
        versionId="<published version id>"
        theme="light"
        accent="#059669"
        hideSql
        hideTrace
        onTokenExpired={refreshEmbedToken}
      />
    </>
  )
}
```

Or in any non-React app with one script tag:

```html
<script src="https://analytics.yourapp.com/embed.js"></script>
<script>
  const drawer = Meaningbase.drawer({
    token: embedToken,
    versionId: "<published version id>",
    accent: "#059669",
    shortcut: "mod+k",
    onTokenExpired: () => fetchFreshEmbedToken(),
  });
</script>
```

You can test the live Drawer, Popup, and Inline embeds—and copy customized snippets—directly from
**Customer access → Embed in your app** in the Studio.

### Direct API access

Send the token as `X-Embed-Token` with each request:

```bash
curl -X POST http://localhost:8000/v1/ask \
  -H "X-Embed-Token: $TOKEN" -H "Content-Type: application/json" \
  -d '{"question": "How many bookings did we have last month?", "version_id": "<published version id>"}'
```

The examples use the local development API on `:8000`. The self-host stack keeps the API on the
Compose network, so call it from a service on that network or route it through your authenticated
gateway. With a customer token, only items and tables marked for customers are visible, and every
table is rewritten to that customer's rows. **Customer access** in the Studio lets you preview
exactly what a customer sees.

## Use it from AI agents (MCP)

`apps/mcp` is a stateless [MCP](https://modelcontextprotocol.io) server. It holds no database
credentials or model keys; it forwards the caller's token to the API.

| Tool | What it does |
| --- | --- |
| `find_concepts` | List the certified concepts, rules and tables the caller may see |
| `check_answerable` | Check whether the model covers a question before running SQL |
| `ask_governed_sql` | Answer a question with guarded, read-only SQL |
| `preview_tenant_isolation` | Show how the guard rewrites a SQL statement for a customer |
| `get_provenance_audit` | Recent questions and what each one used |

```bash
MEANINGBASE_API_URL=http://127.0.0.1:8000 MEANINGBASE_EMBED_TOKEN=<token> just mcp   # streamable HTTP on :3003
```

## Security model

- **Fail closed.** Customer SQL must pass `guard_and_rewrite_sql` with the customer's verified
  claims. Each table is shadowed by a filtered CTE, unclassified tables are denied, row limits apply
  to every branch of `UNION`/`INTERSECT`/`EXCEPT`, and references to internal `__scoped_*` names are
  rejected.
- **Read-only execution** with statement timeouts on every query.
- **Caching never mixes customers.** The shared cache holds SQL templates only, re-scoped for every
  caller. Result caches are keyed by workspace, customer, claims, model version and scoped SQL.
- **No silent fallbacks.** A model version that fails to load returns an error instead of falling
  back to sample data.
- **Secrets stay server-side.** Connection strings are encrypted at rest; provider keys never reach
  the browser; the MCP server holds no credentials. Workspace data is isolated with PostgreSQL
  row-level security.

Run the leak audit from the Studio's `/security` page or `POST /v1/evals/leak-audit`; it replays a
suite of cross-tenant attacks against the guard.

## Local development

Requirements: Docker, [uv](https://docs.astral.sh/uv/), Node.js, and [just](https://just.systems).

```bash
cp .env.example .env
just infra      # PostgreSQL 17 + pgvector, ClickHouse, Valkey, sample databases
just migrate    # database migrations
just api        # FastAPI on :8000 (reload on change)
just web        # Studio on :3000
just check      # API tests, web lint/typecheck, web build
```

In development (the default `ENVIRONMENT`) with no WorkOS key, the API signs you in to a local
workspace. Run
`just` to list every recipe.

### Repository layout

```text
apps/api        FastAPI service: connectors, ontology drafting and health, hybrid retrieval,
                chat agent (PydanticAI capabilities), SQL guard, cache, audit, migrations
apps/web        Studio & frameless /embed app: TanStack Start, React 19, Tailwind v4, Effect, AI SDK
apps/mcp        Stateless MCP bridge
packages/react  @meaningbase/react drop-in embed components (Drawer, Popup, Inline)
sample-data     Airline (PostgreSQL + ClickHouse), Titanic and multi-tenant SaaS sample databases
```

### Stack

FastAPI · PydanticAI · sqlglot · PostgreSQL 17 + pgvector · ClickHouse · Valkey · TanStack Start ·
React 19 · Vercel AI SDK · Tailwind CSS v4 · FastMCP

## Contributing

Issues and pull requests are welcome. See [`CONTRIBUTING.md`](CONTRIBUTING.md) for local setup and
verification steps, [`SECURITY.md`](SECURITY.md) for security reporting, and [`AGENTS.md`](AGENTS.md)
for engineering rules and fail-closed security invariants.

## Status and license

meaningbase is early-stage software under active development; expect breaking changes between
versions. It is released under the [MIT License](LICENSE).
