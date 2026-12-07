"""Keep unit tests deterministic, isolated, and offline even when .env has live API keys."""

from __future__ import annotations

from collections.abc import Iterator

import pytest
from fastapi.testclient import TestClient

from app.config import get_settings
from app.main import app
from app.sql_engine.cache import semantic_cache


@pytest.fixture(autouse=True)
def _isolate_unit_tests_from_live_services(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    for var in (
        "GEMINI_API_KEY",
        "OPENROUTER_API_KEY",
        "ANTHROPIC_API_KEY",
        "OPENAI_API_KEY",
        "TYPESAFE_API_KEY",
    ):
        monkeypatch.setenv(var, "")
    get_settings.cache_clear()
    semantic_cache.clear_local()
    prev_redis = semantic_cache._enable_redis
    semantic_cache._enable_redis = False
    yield
    semantic_cache.clear_local()
    semantic_cache._enable_redis = prev_redis
    get_settings.cache_clear()


@pytest.fixture
def client() -> Iterator[TestClient]:
    with TestClient(app) as test_client:
        yield test_client
