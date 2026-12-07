"""Centralized resilience primitives: managed HTTP client pool and transient retry helpers."""

from __future__ import annotations

import logging
from collections.abc import Awaitable, Callable
from typing import Any

import httpx
from tenacity import (
    AsyncRetrying,
    RetryCallState,
    retry_if_exception,
    stop_after_attempt,
    stop_after_delay,
    wait_exponential_jitter,
)

__all__ = [
    "RETRYABLE_HTTP_STATUS_CODES",
    "TRANSIENT_HTTP_EXCEPTIONS",
    "close_shared_http_client",
    "get_shared_http_client",
    "init_shared_http_client",
    "is_transient_http_error",
    "is_transient_llm_error",
    "post_json_with_retry",
    "run_with_transient_retry",
]

logger = logging.getLogger(__name__)

RETRYABLE_HTTP_STATUS_CODES = frozenset({429, 500, 502, 503, 504})
TRANSIENT_HTTP_EXCEPTIONS = (
    httpx.ConnectError,
    httpx.ConnectTimeout,
    httpx.ReadTimeout,
    httpx.WriteTimeout,
    httpx.PoolTimeout,
    httpx.RemoteProtocolError,
    ConnectionError,
    TimeoutError,
)

_shared_http_client: httpx.AsyncClient | None = None


def init_shared_http_client() -> httpx.AsyncClient:
    """Create the process-wide pooled httpx.AsyncClient (called from FastAPI lifespan)."""
    global _shared_http_client
    if _shared_http_client is None or _shared_http_client.is_closed:
        _shared_http_client = httpx.AsyncClient(
            timeout=httpx.Timeout(connect=5.0, read=20.0, write=10.0, pool=5.0),
            limits=httpx.Limits(max_connections=100, max_keepalive_connections=20),
        )
    return _shared_http_client


def get_shared_http_client() -> httpx.AsyncClient | None:
    """Return the active pooled client if initialized and open."""
    if _shared_http_client is not None and not _shared_http_client.is_closed:
        return _shared_http_client
    return None


async def close_shared_http_client() -> None:
    """Gracefully close the shared httpx.AsyncClient on application shutdown."""
    global _shared_http_client
    if _shared_http_client is not None and not _shared_http_client.is_closed:
        await _shared_http_client.aclose()
    _shared_http_client = None


def is_transient_http_error(exc: BaseException) -> bool:
    """Return True only for retryable network timeouts or transient HTTP status codes."""
    if isinstance(exc, TRANSIENT_HTTP_EXCEPTIONS):
        return True
    if isinstance(exc, httpx.HTTPStatusError):
        return exc.response.status_code in RETRYABLE_HTTP_STATUS_CODES
    return False


def is_transient_llm_error(exc: BaseException) -> bool:
    """Identify transient LLM provider failures (rate limits, 5xx availability, timeouts)."""
    if is_transient_http_error(exc):
        return True
    if isinstance(exc, (ValueError, TypeError, KeyError)):
        return False
    status_code = getattr(exc, "status_code", None)
    if isinstance(status_code, int):
        return status_code in RETRYABLE_HTTP_STATUS_CODES
    msg = str(exc)
    return any(
        token in msg
        for token in ("503", "UNAVAILABLE", "429", "RESOURCE_EXHAUSTED", "502", "504", "overloaded")
    )


def _log_before_sleep(retry_state: RetryCallState) -> None:
    exc = retry_state.outcome.exception() if retry_state.outcome else None
    sleep_s = retry_state.next_action.sleep if retry_state.next_action else 0.0
    logger.warning(
        "Transient external call failure (attempt %d); retrying in %.2fs: %s",
        retry_state.attempt_number,
        sleep_s,
        exc,
    )


async def run_with_transient_retry[T](
    operation: Callable[[], Awaitable[T]],
    *,
    predicate: Callable[[BaseException], bool] = is_transient_llm_error,
    max_attempts: int = 3,
    max_delay_seconds: float = 30.0,
    initial_wait_seconds: float = 0.5,
    max_wait_seconds: float = 8.0,
) -> T:
    """Execute an async operation with bounded exponential backoff + jitter and warning logs."""
    async for attempt in AsyncRetrying(
        retry=retry_if_exception(predicate),
        stop=stop_after_attempt(max(1, max_attempts)) | stop_after_delay(max_delay_seconds),
        wait=wait_exponential_jitter(initial=initial_wait_seconds, max=max_wait_seconds),
        before_sleep=_log_before_sleep,
        reraise=True,
    ):
        with attempt:
            return await operation()
    raise AssertionError("Unreachable: AsyncRetrying with reraise=True must return or raise.")


async def post_json_with_retry(
    url: str,
    *,
    json_body: dict[str, Any],
    headers: dict[str, str],
    timeout_seconds: float = 15.0,
    max_attempts: int = 3,
    http_client: httpx.AsyncClient | None = None,
) -> dict[str, Any]:
    """POST JSON to an external provider with shared pooling and transient retry backoff."""
    client = http_client or get_shared_http_client()

    async def _do_post(active_client: httpx.AsyncClient) -> dict[str, Any]:
        resp = await active_client.post(
            url,
            json=json_body,
            headers=headers,
            timeout=timeout_seconds,
        )
        resp.raise_for_status()
        return resp.json()

    if client is not None:
        return await run_with_transient_retry(
            lambda: _do_post(client),
            predicate=is_transient_http_error,
            max_attempts=max_attempts,
        )

    async with httpx.AsyncClient(timeout=timeout_seconds) as ephemeral:
        return await run_with_transient_retry(
            lambda: _do_post(ephemeral),
            predicate=is_transient_http_error,
            max_attempts=max_attempts,
        )
