# meaningbase FastMCP Server (`apps/mcp`)

Stateless **Streamable HTTP** MCP server exposing meaningbase's certified ontology, answerability checks, CTE-shadowed Text-to-SQL, and Provenance Ledger to Claude, Cursor, ChatGPT, or custom enterprise agents.

## Run Locally
```bash
just mcp
# Starts FastMCP on http://127.0.0.1:3003/mcp
```

## Connect an MCP Client (Internal or White-Label B2B2B)
```json
{
  "mcpServers": {
    "meaningbase": {
      "url": "http://127.0.0.1:3003/mcp"
    }
  }
}
```
Set `MEANINGBASE_EMBED_TOKEN=<minted_et_jwt>` before launching to lock the MCP server to a specific B2B2B end-tenant (e.g., `skyline_air`), or leave unset in local dev for Internal WorkOS mode.
