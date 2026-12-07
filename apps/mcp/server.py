"""Stateless Dual-Mode & White-Label B2B2B FastMCP Server for meaningbase.

Mirrors the NVIDIA/auto-ontology-mcp security architecture:
- Maintains ZERO direct database credentials or LLM keys.
- Acts as a thin HTTP bridge forwarding caller tokens (WorkOS Bearer for Internal mode,
  or minted X-Embed-Token JWT for White-Label B2B2B customer agents) to the meaningbase API.
- Exposes governed ontology discovery, answerability checks, CTE-shadowed Text-to-SQL,
  and Provenance auditing over Streamable HTTP (default port 3003).
"""

from __future__ import annotations

import asyncio
import logging
import os
import random
from dataclasses import dataclass
from typing import Any
from uuid import UUID

import httpx
from fastmcp import FastMCP

logger = logging.getLogger(__name__)

RETRYABLE_STATUS_CODES = frozenset({429, 502, 503, 504})
TRANSIENT_ERRORS = (
    httpx.ConnectError,
    httpx.ConnectTimeout,
    httpx.ReadTimeout,
    httpx.RemoteProtocolError,
)


@dataclass(frozen=True, slots=True)
class McpSettings:
    api_base_url: str
    default_embed_token: str
    default_auth_token: str
    port: int
    max_retries: int = 3

    @classmethod
    def from_env(cls) -> McpSettings:
        port_raw = os.getenv("MCP_PORT", "3003")
        try:
            port = int(port_raw)
            if not 1 <= port <= 65535:
                raise ValueError(f"MCP_PORT must be 1-65535, got {port}")
        except ValueError as exc:
            raise ValueError(f"Invalid MCP_PORT '{port_raw}': {exc}") from exc

        base_url = os.getenv("MEANINGBASE_API_URL", "http://127.0.0.1:8000").strip().rstrip("/")
        if not base_url.startswith(("http://", "https://")):
            raise ValueError(f"MEANINGBASE_API_URL must start with http:// or https://, got '{base_url}'")

        return cls(
            api_base_url=base_url,
            default_embed_token=os.getenv("MEANINGBASE_EMBED_TOKEN", ""),
            default_auth_token=os.getenv("MEANINGBASE_AUTH_TOKEN", ""),
            port=port,
        )


settings = McpSettings.from_env()

mcp = FastMCP(
    name="meaningbase Governed Ontology MCP",
    instructions=(
        "Use find_concepts to inspect certified business concepts and rules before querying. "
        "Use check_answerable to verify coverage, then call ask_governed_sql to execute "
        "fail-closed read-only SQL with automatic tenant isolation."
    ),
)

_http_client: httpx.AsyncClient | None = None


def _get_http_client() -> httpx.AsyncClient:
    global _http_client
    if _http_client is None or _http_client.is_closed:
        _http_client = httpx.AsyncClient(
            timeout=httpx.Timeout(connect=5.0, read=30.0, write=10.0, pool=5.0),
            limits=httpx.Limits(max_connections=50, max_keepalive_connections=10),
        )
    return _http_client


def _auth_headers(embed_token: str | None = None) -> dict[str, str]:
    headers: dict[str, str] = {"Content-Type": "application/json"}
    tok = embed_token or settings.default_embed_token
    if tok:
        headers["X-Embed-Token"] = tok
    elif settings.default_auth_token:
        headers["Authorization"] = f"Bearer {settings.default_auth_token}"
    return headers


def _extract_error_detail(resp: httpx.Response) -> str:
    try:
        payload = resp.json()
        if isinstance(payload, dict) and "detail" in payload:
            return str(payload["detail"])
    except ValueError:
        pass
    return resp.text or f"HTTP {resp.status_code}"


async def _api_request(
    method: str,
    path: str,
    *,
    embed_token: str | None = None,
    json_body: dict[str, Any] | None = None,
    params: dict[str, Any] | None = None,
    timeout: float = 15.0,
) -> httpx.Response:
    """Send an HTTP request to meaningbase API with pooled connections and transient retry + jitter."""
    client = _get_http_client()
    url = f"{settings.api_base_url}{path}"
    headers = _auth_headers(embed_token)

    last_exc: Exception | None = None
    for attempt in range(settings.max_retries):
        try:
            resp = await client.request(
                method,
                url,
                headers=headers,
                json=json_body,
                params=params,
                timeout=timeout,
            )
            if resp.status_code in RETRYABLE_STATUS_CODES and attempt < settings.max_retries - 1:
                delay = min(5.0, 0.3 * (2**attempt) + random.uniform(0, 0.2))
                logger.warning(
                    "Transient HTTP %d from %s %s; retrying in %.2fs",
                    resp.status_code,
                    method,
                    path,
                    delay,
                )
                await asyncio.sleep(delay)
                continue
            return resp
        except TRANSIENT_ERRORS as exc:
            last_exc = exc
            if attempt < settings.max_retries - 1:
                delay = min(5.0, 0.3 * (2**attempt) + random.uniform(0, 0.2))
                logger.warning(
                    "Transient error calling %s %s (%s); retrying in %.2fs",
                    method,
                    path,
                    exc,
                    delay,
                )
                await asyncio.sleep(delay)
                continue
            raise

    assert last_exc is not None
    raise last_exc


@mcp.tool()
async def find_concepts(query: str = "", embed_token: str | None = None, version_id: UUID | None = None) -> dict[str, Any]:
    """List audience-filtered certified ontology concepts, business rules, and visible tables."""
    path = f"/v1/ontology/versions/{version_id}" if version_id else "/v1/ontology/demo"
    resp = await _api_request("GET", path, embed_token=embed_token, timeout=10.0)
    resp.raise_for_status()
    data = resp.json()

    if query.strip():
        q = query.strip().lower()
        data["concepts"] = [
            c
            for c in data.get("concepts", [])
            if q in c["name"].lower() or q in c["description"].lower() or q in c.get("table", "").lower()
        ]
        data["business_rules"] = [
            r
            for r in data.get("business_rules", [])
            if q in r["name"].lower() or q in r["description"].lower()
        ]
    return data


@mcp.tool()
async def check_answerable(question: str, embed_token: str | None = None, version_id: UUID | None = None) -> dict[str, Any]:
    """Check whether a question is answerable using certified ontology definitions before running SQL."""
    resp = await _api_request(
        "POST",
        "/v1/ask",
        embed_token=embed_token,
        json_body={"question": question, "execute_query": False, "channel": "mcp", "version_id": str(version_id) if version_id else None},
        timeout=15.0,
    )
    resp.raise_for_status()
    body = resp.json()

    prov = body.get("provenance", {})
    return {
        "answerable": body["status"] in ("answered", "sql_preview_only"),
        "status": body["status"],
        "answerability": prov.get("answerability"),
        "target_dialect": prov.get("target_dialect"),
        "concepts_considered": prov.get("concepts_considered", []),
        "rules_applied": prov.get("rules_applied", []),
        "explanation": body.get("explanation"),
    }


@mcp.tool()
async def ask_governed_sql(
    question: str,
    dialect: str | None = None,
    execute_query: bool = True,
    embed_token: str | None = None,
    version_id: UUID | None = None,
) -> dict[str, Any]:
    """Answer a natural-language analytics question via governed ontology + CTE-Shadowing SQL Guard."""
    payload: dict[str, Any] = {
        "question": question,
        "execute_query": execute_query,
        "channel": "mcp",
    }
    if version_id is not None:
        payload["version_id"] = str(version_id)
    if dialect in ("postgres", "clickhouse"):
        payload["dialect"] = dialect

    resp = await _api_request(
        "POST",
        "/v1/ask",
        embed_token=embed_token,
        json_body=payload,
        timeout=30.0,
    )
    resp.raise_for_status()
    return resp.json()


@mcp.tool()
async def preview_tenant_isolation(
    sql: str,
    dialect: str = "postgres",
    embed_token: str | None = None,
) -> dict[str, Any]:
    """Inspect how the fail-closed sqlglot CTE-Shadowing guard rewrites a SQL query."""
    resp = await _api_request(
        "POST",
        "/v1/guard/preview",
        embed_token=embed_token,
        json_body={"sql": sql, "dialect": dialect, "execution_mode": "b2b2b"},
        timeout=10.0,
    )
    if resp.status_code >= 400:
        return {"blocked": True, "detail": _extract_error_detail(resp)}
    return {"blocked": False, **resp.json()}


@mcp.tool()
async def get_provenance_audit(
    limit: int = 10, embed_token: str | None = None
) -> list[dict[str, Any]]:
    """Fetch recent Provenance Ledger entries scoped to the caller's workspace and end-tenant."""
    resp = await _api_request(
        "GET",
        "/v1/provenance",
        embed_token=embed_token,
        params={"limit": min(max(limit, 1), 50)},
        timeout=10.0,
    )
    resp.raise_for_status()
    return resp.json()


if __name__ == "__main__":
    mcp.run(transport="streamable-http", host="127.0.0.1", port=settings.port)
