"""Deterministic unit tests for GET /v1/embed/context (fail-closed B2B2B embed bootstrap)."""

from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock
from uuid import uuid4

from fastapi.testclient import TestClient

from app.auth.security import DEV_WORKSPACE_ID, EmbedTokenRequest, mint_embed_token
from app.db.session import get_db
from app.main import app


def _mint_customer_token(
    *,
    workspace_id=DEV_WORKSPACE_ID,
    tenant: str = "skyline_air",
    channels: list[str] | None = None,
) -> str:
    return mint_embed_token(
        workspace_id=workspace_id,
        req=EmbedTokenRequest(
            end_tenant_id=tenant,
            end_user_id=f"user-{tenant}",
            claims={"airline_org_id": tenant},
            allowed_channels=channels or ["embed_ui"],
            ttl_seconds=600,
        ),
    ).token


def _mock_db_for_context(
    *,
    version: SimpleNamespace | None,
    source: SimpleNamespace | None,
    policy: SimpleNamespace | None,
    starter_questions: list[str] | None = None,
    concepts_count: int = 0,
) -> AsyncMock:
    db = AsyncMock()
    db.execute = AsyncMock()

    async def fake_get(model_cls: type, obj_id: object) -> object | None:
        name = model_cls.__name__
        if name == "OntologyVersion":
            return version
        if name == "DataSource":
            return source
        return None

    db.get = AsyncMock(side_effect=fake_get)
    db.scalar = AsyncMock(side_effect=[policy, concepts_count])
    scalars_result = MagicMock()
    scalars_result.all.return_value = starter_questions or []
    db.scalars = AsyncMock(return_value=scalars_result)
    return db


def test_embed_context_rejects_internal_principal(client: TestClient) -> None:
    response = client.get("/v1/embed/context")
    assert response.status_code == 403
    assert "customer embed token" in response.json()["detail"].lower()


def test_embed_context_rejects_token_without_embed_ui_channel(client: TestClient) -> None:
    token = _mint_customer_token(channels=["mcp"])
    response = client.get("/v1/embed/context", headers={"X-Embed-Token": token})
    assert response.status_code == 403


def test_embed_context_demo_returns_b2b2b_safe_context(client: TestClient) -> None:
    token = _mint_customer_token(tenant="skyline_air")
    response = client.get("/v1/embed/context", headers={"X-Embed-Token": token})
    assert response.status_code == 200
    body = response.json()
    assert body["end_tenant_id"] == "skyline_air"
    assert body["version_id"] is None
    assert body["concepts_count"] > 0
    assert len(body["starter_questions"]) >= 2
    assert all("margin" not in q.lower() and "mrr" not in q.lower() for q in body["starter_questions"])


def test_embed_context_rejects_draft_or_missing_version(client: TestClient) -> None:
    version_id = uuid4()
    source_id = uuid4()
    draft_version = SimpleNamespace(
        id=version_id,
        workspace_id=DEV_WORKSPACE_ID,
        data_source_id=source_id,
        version_num=1,
        status="draft",
    )
    fake_db = _mock_db_for_context(version=draft_version, source=None, policy=None)

    async def override_db():
        yield fake_db

    app.dependency_overrides[get_db] = override_db
    try:
        token = _mint_customer_token(tenant="skyline_air")
        response = client.get(
            f"/v1/embed/context?version_id={version_id}",
            headers={"X-Embed-Token": token},
        )
        assert response.status_code == 404
    finally:
        app.dependency_overrides.pop(get_db, None)


def test_embed_context_rejects_when_b2b2b_disabled(client: TestClient) -> None:
    version_id = uuid4()
    source_id = uuid4()
    version = SimpleNamespace(
        id=version_id,
        workspace_id=DEV_WORKSPACE_ID,
        data_source_id=source_id,
        version_num=2,
        status="published",
    )
    source = SimpleNamespace(
        id=source_id,
        workspace_id=DEV_WORKSPACE_ID,
        name="Airline Prod",
        dialect="postgres",
    )
    policy = SimpleNamespace(b2b2b_enabled=False)
    fake_db = _mock_db_for_context(version=version, source=source, policy=policy)

    async def override_db():
        yield fake_db

    app.dependency_overrides[get_db] = override_db
    try:
        token = _mint_customer_token(tenant="skyline_air")
        response = client.get(
            f"/v1/embed/context?version_id={version_id}",
            headers={"X-Embed-Token": token},
        )
        assert response.status_code == 403
    finally:
        app.dependency_overrides.pop(get_db, None)


def test_embed_context_returns_published_b2b2b_metadata(client: TestClient) -> None:
    version_id = uuid4()
    source_id = uuid4()
    version = SimpleNamespace(
        id=version_id,
        workspace_id=DEV_WORKSPACE_ID,
        data_source_id=source_id,
        version_num=3,
        status="published",
    )
    source = SimpleNamespace(
        id=source_id,
        workspace_id=DEV_WORKSPACE_ID,
        name="Flight Operations",
        dialect="clickhouse",
    )
    policy = SimpleNamespace(b2b2b_enabled=True)
    fake_db = _mock_db_for_context(
        version=version,
        source=source,
        policy=policy,
        starter_questions=["Average delay by airport", "Bookings by cabin"],
        concepts_count=5,
    )

    async def override_db():
        yield fake_db

    app.dependency_overrides[get_db] = override_db
    try:
        token = _mint_customer_token(tenant="nordic_cargo")
        response = client.get(
            f"/v1/embed/context?version_id={version_id}",
            headers={"X-Embed-Token": token},
        )
        assert response.status_code == 200
        body = response.json()
        assert body["end_tenant_id"] == "nordic_cargo"
        assert body["version_id"] == str(version_id)
        assert body["version_num"] == 3
        assert body["source_name"] == "Flight Operations"
        assert body["dialect"] == "clickhouse"
        assert body["starter_questions"] == ["Average delay by airport", "Bookings by cabin"]
        assert body["concepts_count"] == 5
    finally:
        app.dependency_overrides.pop(get_db, None)
