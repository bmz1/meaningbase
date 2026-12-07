# Data Sources, Live Profiler, Auto-Draft & Ossie YAML

Internal workspace stewards connect PostgreSQL and ClickHouse databases (or 1-click local samples), run PII-safe schema profiling with candidate `tenant_field` detection, trigger PydanticAI (or heuristic) ontology auto-drafting, certify & publish versions (`pg_notify`), and export portable **Apache Ossie YAML**.

## Sub-features
- `sources-connect-sample`: Register local sample Postgres (`sample_airline`) and ClickHouse (`sample_airline_events`) with Fernet-encrypted credentials.
- `sources-profile`: Live profiler extracts tables, FKs, ClickHouse `MergeTree` metadata, PII-safe samples, and proposes a fail-closed `TenantIsolationPolicy`.
- `sources-auto-draft-publish-ossie`: Auto-draft persists a versioned ontology, updates `search_tsv` (+ 1024d `pgvector` when key is set), certifies/publishes (`pg_notify`), and exports `ossie/v1` YAML.

## How to get to it (user POV)
- Route `/` → Tab `Sources & Auto-Draft` (or Sidebar `Data Sources & Draft`) → `+ Connect Sample Postgres` / `+ Connect Sample ClickHouse` → `Profile` → `Auto-Draft` → `Certify & Publish` → `YAML`.
- API entry points: `GET/POST /v1/sources`, `POST /v1/sources/{id}/profile`, `POST /v1/sources/{id}/auto-draft`, `POST /v1/ontology/versions/{id}/publish`, `GET /v1/ontology/versions/{id}/ossie.yaml`.

## Driving it with Browser + curl

Preconditions:
- **Requires Docker:** `just infra && just migrate` must be running (`Postgres:5432` and `ClickHouse:8123` reported `[LIVE]` by `doctor.sh`). If Docker is not running, mark this feature **SKIPPED** and cite the missing prerequisite.
- Active context must be `Internal` (B2B2B callers receive HTTP 403 on source/ontology mutations).

- **Connect & Profile.** Open tab `Sources & Auto-Draft`, click `+ Connect Sample Postgres`, then click `Profile` on the created row. Assert green status banner reports `Profiled 6 tables` and `table_count` updates to `6`.
- **Auto-Draft & YAML.** Click `Auto-Draft`. Assert status banner reports drafted version `v1`, and the **Apache Ossie YAML Snapshot** card renders `schema_version: ossie/v1` and `tenant_isolation_policy:`.
- **Certify & Corroborate.** Click `Certify & Publish`. Corroborate via read-only `GET /v1/sources` (version status is `published`) and `GET /v1/ontology/versions/{id}/ossie.yaml` (HTTP 200, `application/x-yaml`).
- **Proof.** Save `$EVIDENCE_DIR/data-sources-and-auto-draft.png` and `$EVIDENCE_DIR/ossie-export.yaml`.

## Gotchas
- Clean up test sources created in a shared dev database if you do not want extra rows lingering, or test against a fresh Docker volume.
- Without `OPENROUTER_API_KEY`, Auto-Draft uses `heuristic_fallback` (`deterministic-profiler-v1`) and skips `pgvector` float embedding calls (`vectors_embedded: 0`) while still indexing `tsvector`.
