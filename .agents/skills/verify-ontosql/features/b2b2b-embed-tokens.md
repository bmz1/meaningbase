# B2B2B Scoped Embed Tokens & Claim Pinning

B2B customer backends mint short-lived scoped End-Tenant JWTs via `POST /v1/embed/tokens`, and the platform strictly pins those verified JWT claims across ontology retrieval, SQL guard previews, and Ask queries while preventing B2B2B callers from minting new tokens or escalating to `internal` mode.

## Sub-features
- `b2b2b-mint-token`: Internal principal mints a valid HS256 JWT containing `end_tenant_id` and custom RLS `claims`.
- `b2b2b-deny-remint`: Presenting the minted `X-Embed-Token` to `POST /v1/embed/tokens` fails with HTTP 403.
- `b2b2b-claim-pinning`: Presenting `X-Embed-Token` for `skyline_air` while passing `"execution_mode": "internal"` and `"claims": {"airline_org_id": "nordic_wings"}` in the body still forces `execution_mode == "b2b2b"` and `claim_airline_org_id == "skyline_air"`.

## How to get to it (user POV)
- Route `/` → Tab `B2B2B & MCP` (shows integration snippet + active minted JWT when in B2B2B header context).
- API entry points: `POST /v1/embed/tokens`, `GET /v1/me`, `POST /v1/guard/preview`.

## Driving it with curl

Preconditions:
- Isolated API (`:18000`) healthy per `scripts/doctor.sh`.

- **Mint scoped token.** `POST /v1/embed/tokens` with `{"end_tenant_id":"skyline_air","claims":{"airline_org_id":"skyline_air"}}`. Assert HTTP 200 and capture `token`.
- **Corroborate identity.** `GET /v1/me` with header `X-Embed-Token: $TOKEN`. Assert `execution_mode == "b2b2b"` and `end_tenant_id == "skyline_air"`.
- **Attempt privilege escalation & tenant spoofing.**
  1. `POST /v1/embed/tokens` with `X-Embed-Token: $TOKEN` → assert HTTP `403`.
  2. `POST /v1/guard/preview` with `X-Embed-Token: $TOKEN` and body `{"sql":"SELECT booking_ref FROM tbl_booking","dialect":"postgres","execution_mode":"internal","claims":{"airline_org_id":"nordic_wings"}}` → assert HTTP `200`, `execution_mode == "b2b2b"`, and `bound_params.claim_airline_org_id == "skyline_air"`.
- **Proof.** Save exact requests, status codes, and JSON bodies to `$EVIDENCE_DIR/b2b2b-embed-tokens.json`.

## Gotchas
- Never log production `B2B2B_JWT_SECRET` or real customer tokens in shared artifacts; use only isolated local dev tokens.
