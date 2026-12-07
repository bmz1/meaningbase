"""End-to-end tests for the Governed Ask Pipeline (Internal + B2B2B + ClickHouse)."""

from fastapi.testclient import TestClient


def test_ask_whiteboard_at_risk_connections_in_b2b2b_mode(client: TestClient) -> None:
    # 1. Mint scoped B2B2B token for skyline_air
    mint = client.post(
        "/v1/embed/tokens",
        json={
            "end_tenant_id": "skyline_air",
            "claims": {"airline_org_id": "skyline_air"},
        },
    )
    assert mint.status_code == 200
    token = mint.json()["token"]

    # 2. Ask the whiteboard signature question under skyline_air B2B2B JWT
    resp = client.post(
        "/v1/ask",
        headers={"X-Embed-Token": token},
        json={
            "question": "What first class bookings have at-risk connections?",
            "execute_query": False,
        },
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["status"] == "sql_preview_only"
    assert "__scoped_tbl_booking AS" in body["guarded_sql"]
    assert "__scoped_tbl_booking_segments AS" in body["guarded_sql"]
    assert body["provenance"]["execution_mode"] == "b2b2b"
    assert body["provenance"]["end_tenant_id"] == "skyline_air"
    assert body["provenance"]["bound_params"]["claim_airline_org_id"] == "skyline_air"
    assert "At-Risk Connection" in body["provenance"]["rules_applied"]


def test_ask_clickhouse_flight_delays_in_b2b2b_mode(client: TestClient) -> None:
    mint = client.post(
        "/v1/embed/tokens",
        json={
            "end_tenant_id": "nordic_wings",
            "claims": {"airline_org_id": "nordic_wings"},
        },
    )
    token = mint.json()["token"]

    resp = client.post(
        "/v1/ask",
        headers={"X-Embed-Token": token},
        json={
            "question": "What are the average flight delay minutes by delay reason?",
            "execute_query": False,
        },
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["provenance"]["target_dialect"] == "clickhouse"
    assert "__scoped_flight_delay_events AS" in body["guarded_sql"]
    assert body["provenance"]["bound_params"]["claim_airline_org_id"] == "nordic_wings"


def test_ask_internal_billing_allowed_for_internal_blocked_for_b2b2b(client: TestClient) -> None:
    # Internal analyst -> ALLOWED
    internal_resp = client.post(
        "/v1/ask",
        json={
            "question": "Show platform gross margin and MRR by airline",
            "execute_query": False,
        },
    )
    assert internal_resp.status_code == 200
    assert internal_resp.json()["status"] == "sql_preview_only"
    assert "internal_billing" in internal_resp.json()["guarded_sql"]

    # B2B2B customer -> BLOCKED by audience filtering & fail-closed SQL guard
    mint = client.post(
        "/v1/embed/tokens",
        json={
            "end_tenant_id": "skyline_air",
            "claims": {"airline_org_id": "skyline_air"},
        },
    )
    token = mint.json()["token"]
    b2b_resp = client.post(
        "/v1/ask",
        headers={"X-Embed-Token": token},
        json={
            "question": "Show platform gross margin and MRR by airline",
            "execute_query": False,
        },
    )
    assert b2b_resp.status_code == 200
    assert b2b_resp.json()["status"] in ("blocked", "unanswerable")
    assert b2b_resp.json()["guarded_sql"] is None


def test_ask_stream_emits_tool_parts_text_deltas_and_complete_event(client: TestClient) -> None:
    mint = client.post(
        "/v1/embed/tokens",
        json={
            "end_tenant_id": "skyline_air",
            "claims": {"airline_org_id": "skyline_air"},
        },
    )
    token = mint.json()["token"]

    with client.stream(
        "POST",
        "/v1/ask/stream",
        headers={"X-Embed-Token": token},
        json={
            "question": "What first class bookings have at-risk connections?",
            "execute_query": False,
        },
    ) as resp:
        assert resp.status_code == 200
        assert resp.headers["content-type"].startswith("text/event-stream")
        body = "".join(resp.iter_text())

    assert "event: part" in body
    assert "event: text_delta" in body
    assert "event: complete" in body
    assert "__scoped_tbl_booking" in body
    assert '"claim_airline_org_id": "skyline_air"' in body
