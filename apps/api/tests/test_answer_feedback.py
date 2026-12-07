"""Thumbs up/down feedback on chat answers."""

from __future__ import annotations

from collections.abc import Iterator
from typing import Any
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.dialects import postgresql

from app.api import chat_routes
from app.auth.security import DEV_WORKSPACE_ID
from app.db.models import OntologyVersion
from app.db.session import get_db
from app.main import app


class _FeedbackSession:
    def __init__(self, versions: dict[UUID, OntologyVersion]) -> None:
        self.versions = versions
        self.statements: list[str] = []
        self.params: list[dict[str, Any]] = []
        self.commits = 0

    async def get(self, model: type[Any], key: UUID) -> Any:
        assert model is OntologyVersion
        return self.versions.get(key)

    async def execute(self, stmt: Any) -> None:
        compiled = stmt.compile(dialect=postgresql.dialect())
        self.statements.append(str(compiled))
        self.params.append(dict(compiled.params))

    async def commit(self) -> None:
        self.commits += 1


@pytest.fixture
def feedback_session(monkeypatch: pytest.MonkeyPatch) -> _FeedbackSession:
    own = OntologyVersion(id=uuid4(), workspace_id=DEV_WORKSPACE_ID, data_source_id=uuid4())
    other = OntologyVersion(id=uuid4(), workspace_id=uuid4(), data_source_id=uuid4())
    session = _FeedbackSession({own.id: own, other.id: other})

    def override() -> Iterator[_FeedbackSession]:
        yield session

    async def no_scope(db: object, workspace_id: UUID) -> None:
        assert workspace_id == DEV_WORKSPACE_ID

    async def no_workspace(db: object, workspace_id: UUID) -> None:
        return None

    monkeypatch.setitem(app.dependency_overrides, get_db, override)
    monkeypatch.setattr(chat_routes, "set_workspace_rls_context", no_scope)
    monkeypatch.setattr(chat_routes, "ensure_workspace", no_workspace)
    return session


def _payload(**overrides: object) -> dict[str, object]:
    return {
        "message_id": "msg-1",
        "rating": "down",
        "question": "Survival rate by class?",
        "sql": "SELECT 1",
    } | overrides


def test_feedback_is_upserted_for_the_same_caller_only(
    client: TestClient, feedback_session: _FeedbackSession
) -> None:
    own_version = next(
        v.id for v in feedback_session.versions.values() if v.workspace_id == DEV_WORKSPACE_ID
    )
    resp = client.post("/v1/chat/feedback", json=_payload(version_id=str(own_version)))
    assert resp.status_code == 204
    assert feedback_session.commits == 1
    sql = feedback_session.statements[0]
    assert "ON CONFLICT ON CONSTRAINT uq_answer_feedback_message DO UPDATE" in sql
    assert "IS NOT DISTINCT FROM" in sql
    params = feedback_session.params[0]
    assert params["rating"] == "down"
    assert params["workspace_id"] == DEV_WORKSPACE_ID
    assert params["execution_mode"] == "internal"


def test_feedback_rejects_versions_from_other_workspaces(
    client: TestClient, feedback_session: _FeedbackSession
) -> None:
    foreign = next(
        v.id for v in feedback_session.versions.values() if v.workspace_id != DEV_WORKSPACE_ID
    )
    assert (
        client.post("/v1/chat/feedback", json=_payload(version_id=str(foreign))).status_code == 404
    )
    assert (
        client.post("/v1/chat/feedback", json=_payload(version_id=str(uuid4()))).status_code == 404
    )
    assert feedback_session.statements == []


@pytest.mark.parametrize(
    "overrides",
    [{"rating": "meh"}, {"message_id": ""}, {"question": ""}, {"comment": "x" * 2001}],
)
def test_feedback_validates_input(
    client: TestClient, feedback_session: _FeedbackSession, overrides: dict[str, object]
) -> None:
    assert client.post("/v1/chat/feedback", json=_payload(**overrides)).status_code == 422
    assert feedback_session.statements == []
