# Security Policy

Security and strict tenant isolation are core design principles of **meaningbase**.

## Reporting a Vulnerability

Please **do not** report security vulnerabilities through public GitHub issues.

Instead, report them privately using **GitHub Security Advisories** ("Security" → "Report a vulnerability" in this repository). Include:

- A description of the issue and the affected component (e.g., `sql_engine/guard.py`, `auth/security.py`, `sql_engine/cache.py`, `/embed`, `apps/mcp`).
- Steps to reproduce or a minimal proof-of-concept SQL query / request.
- Any potential cross-tenant data exposure or privilege escalation impact.

We will acknowledge reports within 48 hours and work with you on a coordinated fix and disclosure.

## Security Invariants

meaningbase enforces the following fail-closed guarantees:

1. **Fail-Closed SQL Guard (`apps/api/app/sql_engine/guard.py`)**: All customer-facing SQL must pass `guard_and_rewrite_sql` with a `TenantPolicySpec` and verified JWT claims. Unclassified tables are denied by default, reserved `__scoped_*` CTE references are rejected, and row limits apply to every branch of set operations.
2. **Strict Tenant Isolation in Caches & Audit**: Tier-1 cache stores unscoped SQL templates only (never customer rows) and always re-applies CTE-Shadowing per caller. Tier-2 result caches are partitioned by `(workspace_id, end_tenant_id, claims_hash, ontology_version, scoped_sql_hash)`.
3. **Channel & Audience Enforcement**: Scoped customer JWTs (`X-Embed-Token`) are restricted to their `allowed_channels` (`embed_ui`, `ask_api`, `mcp`) and only see `b2b2b_exposed` ontology concepts, rules, and `b2b2b` verified examples.
4. **Stateless MCP Bridge (`apps/mcp`)**: Holds zero database credentials, DSN encryption keys, or LLM provider API keys.
5. **Production Secret Hygiene**: When `ENVIRONMENT != "development"`, startup fails fast if default dev secrets or passwords are set or `DSN_ENCRYPTION_KEY` is missing.

## Verifying Isolation Locally

Run the offline guard and security test suite:

```bash
cd apps/api && uv run pytest -v
```

You can also run the built-in adversarial Zero-Leak Audit from `/security` in the Studio or via `POST /v1/evals/leak-audit`.
