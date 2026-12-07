"""2-Tier B2B2B Semantic Cache (Valkey with graceful in-memory fallback + cooldown circuit breaker).

Tier 1 (Workspace SQL Template Cache):
  Keyed by (workspace_id, ontology_version, execution_mode, dialect).
  Stores ONLY parameterized, unscoped SQL template + concepts/rules (ZERO customer rows!).
  Shared across end-tenants so End-Tenants #2..#5,000 skip frontier LLM SQL synthesis,
  while always re-running fail-closed CTE-Shadowing bound to their own verified claims.

Tier 2 (Strictly Isolated End-Tenant Result Cache):
  Keyed by (workspace_id, end_tenant_id, claims_hash, ontology_version, scoped_sql_hash).
  Stores actual query rows with a short TTL. NEVER shared across end-tenants or claims.
"""

from __future__ import annotations

import hashlib
import json
import logging
import math
import time
from collections import OrderedDict
from collections.abc import Callable
from typing import Any, Literal
from uuid import UUID

import redis.asyncio as aioredis
from pydantic import BaseModel, Field, ValidationError
from redis.exceptions import RedisError

from app.config import get_settings
from app.llm.decisions import DecisionEngine

__all__ = [
    "CachedQueryResult",
    "CachedSqlTemplate",
    "TwoTierSemanticCache",
    "semantic_cache",
]

logger = logging.getLogger(__name__)


class CachedSqlTemplate(BaseModel):
    question: str
    sql: str
    explanation: str
    concepts_used: list[str] = Field(default_factory=list)
    rules_used: list[str] = Field(default_factory=list)
    dialect: Literal["postgres", "clickhouse"]
    embedding: list[float] | None = None
    created_at: float = Field(default_factory=time.time)


class CachedQueryResult(BaseModel):
    columns: list[str] = Field(default_factory=list)
    rows: list[dict[str, Any]] = Field(default_factory=list)
    created_at: float = Field(default_factory=time.time)


def _normalize_question(q: str) -> str:
    return " ".join(q.strip().lower().split())


def _hash_claims(claims: dict[str, Any]) -> str:
    canonical = json.dumps(claims, sort_keys=True, default=str)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()[:16]


def _cosine_similarity(a: list[float], b: list[float]) -> float:
    if not a or not b or len(a) != len(b):
        return 0.0
    dot = sum(x * y for x, y in zip(a, b, strict=True))
    na = math.sqrt(sum(x * x for x in a))
    nb = math.sqrt(sum(y * y for y in b))
    if na == 0.0 or nb == 0.0:
        return 0.0
    return dot / (na * nb)


class TwoTierSemanticCache:
    """Valkey-backed 2-Tier Semantic Cache with pooled client, circuit breaker, and bounded fallback."""

    def __init__(
        self,
        *,
        template_ttl_seconds: int = 3600,
        result_ttl_seconds: int = 120,
        max_mem_results: int = 1000,
        redis_retry_cooldown_seconds: float = 30.0,
        clock: Callable[[], float] = time.time,
        enable_redis: bool = True,
    ) -> None:
        self.template_ttl = template_ttl_seconds
        self.result_ttl = result_ttl_seconds
        self.max_mem_results = max_mem_results
        self.redis_retry_cooldown_seconds = redis_retry_cooldown_seconds
        self._clock = clock
        self._enable_redis = enable_redis
        self._redis: aioredis.Redis | None = None
        self._redis_down_until: float = 0.0
        self._mem_templates: dict[str, list[CachedSqlTemplate]] = {}
        self._mem_results: OrderedDict[str, tuple[float, CachedQueryResult]] = OrderedDict()

    def clear_local(self) -> None:
        """Clear in-memory fallback caches and reset circuit breaker (handy for tests)."""
        self._mem_templates.clear()
        self._mem_results.clear()
        self._redis_down_until = 0.0

    async def aclose(self) -> None:
        """Close the pooled Valkey/Redis client cleanly on shutdown."""
        if self._redis is not None:
            try:
                await self._redis.aclose()
            except (RedisError, OSError) as exc:
                logger.warning("Error closing Valkey client: %s", exc)
            finally:
                self._redis = None

    def _trip_redis_circuit(self, exc: BaseException) -> None:
        self._redis_down_until = self._clock() + self.redis_retry_cooldown_seconds
        logger.warning(
            "Valkey unavailable (%s); falling back to in-memory cache for %.0fs.",
            exc,
            self.redis_retry_cooldown_seconds,
        )

    async def _get_redis(self) -> aioredis.Redis | None:
        if not self._enable_redis:
            return None

        now = self._clock()
        if now < self._redis_down_until:
            return None

        if self._redis is None:
            settings = get_settings()
            self._redis = aioredis.from_url(
                settings.valkey_url,
                decode_responses=True,
                socket_connect_timeout=0.4,
                socket_timeout=0.4,
            )
            try:
                await self._redis.ping()
            except (RedisError, OSError) as exc:
                await self.aclose()
                self._trip_redis_circuit(exc)
                return None

        return self._redis

    def _tier1_bucket_key(
        self,
        workspace_id: UUID,
        ontology_version: str,
        execution_mode: str,
        dialect: str,
    ) -> str:
        return f"onto:t1:{workspace_id}:{ontology_version}:{execution_mode}:{dialect}"

    def _tier2_result_key(
        self,
        workspace_id: UUID,
        end_tenant_id: str | None,
        claims: dict[str, Any],
        ontology_version: str,
        scoped_sql_hash: str,
    ) -> str:
        tenant_part = end_tenant_id or "__internal__"
        claims_hash = _hash_claims(claims)
        return (
            f"onto:t2:{workspace_id}:{tenant_part}:{claims_hash}:{ontology_version}:{scoped_sql_hash}"
        )

    async def lookup_template(
        self,
        *,
        workspace_id: UUID,
        ontology_version: str,
        execution_mode: str,
        dialect: str,
        question: str,
        question_embedding: list[float] | None = None,
        decision_engine: DecisionEngine | None = None,
        similarity_threshold: float = 0.92,
    ) -> CachedSqlTemplate | None:
        bucket_key = self._tier1_bucket_key(workspace_id, ontology_version, execution_mode, dialect)
        candidates: list[CachedSqlTemplate] = []

        rds = await self._get_redis()
        if rds is not None:
            try:
                raw_items = await rds.lrange(bucket_key, 0, 50)
                for raw_item in raw_items:
                    try:
                        candidates.append(CachedSqlTemplate.model_validate_json(raw_item))
                    except ValidationError as exc:
                        logger.warning("Skipping corrupt Tier-1 template cache entry: %s", exc)
            except (RedisError, OSError) as exc:
                await self.aclose()
                self._trip_redis_circuit(exc)
                candidates = list(self._mem_templates.get(bucket_key, []))
        else:
            candidates = list(self._mem_templates.get(bucket_key, []))

        q_norm = _normalize_question(question)
        for cand in candidates:
            # Fast exact normalized match
            if _normalize_question(cand.question) == q_norm:
                return cand

            # Vector candidate (> 0.92) + Decision Model semantic-equivalence verification
            if question_embedding and cand.embedding:
                sim = _cosine_similarity(question_embedding, cand.embedding)
                if sim >= similarity_threshold:
                    engine = decision_engine or DecisionEngine()
                    is_equiv = await engine.verify_cache_equivalence(question, cand.question)
                    if is_equiv:
                        return cand

        return None

    async def store_template(
        self,
        *,
        workspace_id: UUID,
        ontology_version: str,
        execution_mode: str,
        template: CachedSqlTemplate,
    ) -> None:
        bucket_key = self._tier1_bucket_key(
            workspace_id, ontology_version, execution_mode, template.dialect
        )
        rds = await self._get_redis()
        if rds is not None:
            try:
                await rds.lpush(bucket_key, template.model_dump_json())
                await rds.ltrim(bucket_key, 0, 49)
                await rds.expire(bucket_key, self.template_ttl)
                return
            except (RedisError, OSError) as exc:
                await self.aclose()
                self._trip_redis_circuit(exc)

        bucket = self._mem_templates.setdefault(bucket_key, [])
        bucket.insert(0, template)
        del bucket[50:]

    async def lookup_result(
        self,
        *,
        workspace_id: UUID,
        end_tenant_id: str | None,
        claims: dict[str, Any],
        ontology_version: str,
        scoped_sql_hash: str,
    ) -> CachedQueryResult | None:
        key = self._tier2_result_key(
            workspace_id, end_tenant_id, claims, ontology_version, scoped_sql_hash
        )
        rds = await self._get_redis()
        if rds is not None:
            try:
                raw = await rds.get(key)
                return CachedQueryResult.model_validate_json(raw) if raw else None
            except ValidationError as exc:
                logger.warning("Ignoring corrupt Tier-2 cache entry %s: %s", key, exc)
                return None
            except (RedisError, OSError) as exc:
                await self.aclose()
                self._trip_redis_circuit(exc)

        entry = self._mem_results.get(key)
        if not entry:
            return None
        expires_at, res = entry
        if self._clock() > expires_at:
            self._mem_results.pop(key, None)
            return None
        self._mem_results.move_to_end(key)
        return res

    async def store_result(
        self,
        *,
        workspace_id: UUID,
        end_tenant_id: str | None,
        claims: dict[str, Any],
        ontology_version: str,
        scoped_sql_hash: str,
        result: CachedQueryResult,
    ) -> None:
        key = self._tier2_result_key(
            workspace_id, end_tenant_id, claims, ontology_version, scoped_sql_hash
        )
        rds = await self._get_redis()
        if rds is not None:
            try:
                await rds.setex(key, self.result_ttl, result.model_dump_json())
                return
            except (RedisError, OSError) as exc:
                await self.aclose()
                self._trip_redis_circuit(exc)

        self._mem_results[key] = (self._clock() + self.result_ttl, result)
        self._mem_results.move_to_end(key)
        while len(self._mem_results) > self.max_mem_results:
            self._mem_results.popitem(last=False)

    async def invalidate_workspace(self, workspace_id: UUID) -> int:
        """Invalidate all Tier-1 templates and Tier-2 results for a workspace (on ontology publish)."""
        prefix_t1 = f"onto:t1:{workspace_id}:"
        prefix_t2 = f"onto:t2:{workspace_id}:"
        removed = 0

        rds = await self._get_redis()
        if rds is not None:
            try:
                for pattern in (f"{prefix_t1}*", f"{prefix_t2}*"):
                    keys = [k async for k in rds.scan_iter(match=pattern)]
                    if keys:
                        removed += int(await rds.delete(*keys))
            except (RedisError, OSError) as exc:
                await self.aclose()
                self._trip_redis_circuit(exc)

        for k in [k for k in self._mem_templates if k.startswith(prefix_t1)]:
            self._mem_templates.pop(k, None)
            removed += 1
        for k in [k for k in self._mem_results if k.startswith(prefix_t2)]:
            self._mem_results.pop(k, None)
            removed += 1
        return removed


# Singleton cache instance shared across API workers
semantic_cache = TwoTierSemanticCache()
