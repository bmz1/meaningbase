"""Tests for Dual-Mode Auth (Internal WorkOS Dev Bypass + B2B2B Scoped JWT Minting)."""

from fastapi.testclient import TestClient


def test_health_endpoint(client: TestClient) -> None:
    resp = client.get("/health")
    assert resp.status_code == 200
    body = resp.json()
    assert body["status"] == "ok"
    assert body["embedding_model"] == "gemini-embedding-2"
    assert body["embedding_dimensions"] == 1024


def test_b2b2b_token_minting_and_audience_filtering(client: TestClient) -> None:
    # 1. Internal principal sees internal_only + b2b2b_exposed tables
    internal_onto = client.get("/v1/ontology/demo").json()
    assert internal_onto["execution_mode"] == "internal"
    internal_table_names = {t["name"] for t in internal_onto["tables"]}
    assert "internal_billing" in internal_table_names
    assert "tbl_booking" in internal_table_names

    # 2. Mint scoped B2B2B JWT for skyline_air
    mint_resp = client.post(
        "/v1/embed/tokens",
        json={
            "end_tenant_id": "skyline_air",
            "end_user_id": "usr_elena",
            "claims": {"airline_org_id": "skyline_air", "allowed_regions": ["US"]},
        },
    )
    assert mint_resp.status_code == 200
    token = mint_resp.json()["token"]

    # 3. B2B2B caller ONLY sees b2b2b_exposed items
    b2b_onto = client.get("/v1/ontology/demo", headers={"X-Embed-Token": token}).json()
    assert b2b_onto["execution_mode"] == "b2b2b"
    assert b2b_onto["end_tenant_id"] == "skyline_air"
    b2b_table_names = {t["name"] for t in b2b_onto["tables"]}
    assert "internal_billing" not in b2b_table_names
    assert "tbl_booking" in b2b_table_names

    # 4. B2B2B caller cannot mint another embed token
    forbidden = client.post(
        "/v1/embed/tokens",
        headers={"X-Embed-Token": token},
        json={"end_tenant_id": "nordic_wings"},
    )
    assert forbidden.status_code == 403

    # 5. B2B2B caller querying preview is locked to their JWT claims (cannot spoof nordic_wings!)
    guard_resp = client.post(
        "/v1/guard/preview",
        headers={"X-Embed-Token": token},
        json={
            "sql": "SELECT booking_ref FROM tbl_booking",
            "dialect": "postgres",
            "execution_mode": "internal",  # Attempted privilege escalation -> ignored!
            "claims": {"airline_org_id": "nordic_wings"},  # Attempted tenant spoof -> ignored!
        },
    )
    assert guard_resp.status_code == 200
    body = guard_resp.json()
    assert body["execution_mode"] == "b2b2b"
    assert body["bound_params"]["claim_airline_org_id"] == "skyline_air"
