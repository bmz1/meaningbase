"""Search backends behind the conversational agent's ontology tools.

Both backends only ever return items present in the caller's audience-filtered context, so
search results can never widen what a customer (b2b2b) caller is allowed to see.
"""

from __future__ import annotations

import logging
import re
from collections.abc import Awaitable, Callable
from contextlib import AbstractAsyncContextManager
from typing import Protocol
from uuid import UUID

from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import OntologyVersion
from app.llm.decisions import OntologyCandidate
from app.llm.embeddings import EmbeddingClient
from app.sql_engine.hybrid_search import rank_golden_queries, rank_ontology_items
from app.sql_engine.retriever import (
    GoldenExample,
    RetrievedOntologyContext,
    embed_question,
    golden_examples_for_audience,
)
from app.types import ExecutionMode

__all__ = [
    "InMemoryOntologySearch",
    "OntologySearch",
    "VersionOntologySearch",
    "lexical_rank",
]

logger = logging.getLogger(__name__)

_TOKEN = re.compile(r"[a-z0-9]+")

SessionFactory = Callable[[], AbstractAsyncContextManager[AsyncSession]]
ScopeSetter = Callable[[AsyncSession, UUID], Awaitable[None]]


class OntologySearch(Protocol):
    async def search(self, query: str, limit: int) -> list[OntologyCandidate]: ...

    async def similar_examples(self, question: str, limit: int) -> list[GoldenExample]: ...


def _tokens(text: str) -> set[str]:
    return {token.removesuffix("s") for token in _TOKEN.findall(text.lower()) if len(token) > 1}


def lexical_rank(query: str, candidates: list[OntologyCandidate], limit: int) -> list[OntologyCandidate]:
    """Rank by query-token overlap; name hits weigh double. Ties keep the original order."""
    wanted = _tokens(query)
    if not wanted:
        return candidates[:limit]
    scored: list[tuple[float, int, OntologyCandidate]] = []
    for index, candidate in enumerate(candidates):
        name_hits = len(wanted & _tokens(candidate.name))
        summary_hits = len(wanted & _tokens(candidate.summary))
        score = 2.0 * name_hits + summary_hits
        if score > 0:
            scored.append((-score, index, candidate))
    return [candidate for _, _, candidate in sorted(scored, key=lambda s: (s[0], s[1]))[:limit]]


class InMemoryOntologySearch:
    """Searches an already-loaded context; used for the bundled sample and as a fallback."""

    def __init__(self, context: RetrievedOntologyContext) -> None:
        self._context = context

    async def search(self, query: str, limit: int) -> list[OntologyCandidate]:
        return lexical_rank(query, self._context.candidates, limit)

    async def similar_examples(self, question: str, limit: int) -> list[GoldenExample]:
        wanted = _tokens(question)
        ranked = sorted(
            self._context.golden_examples,
            key=lambda ex: -len(wanted & _tokens(ex.question)),
        )
        return ranked[:limit]


class VersionOntologySearch:
    """Hybrid (full-text + vector) search over a persisted version, scoped to the caller.

    Opens a short-lived session per call because tools run while the response streams,
    after the request's own session may already be closed.
    """

    def __init__(
        self,
        *,
        context: RetrievedOntologyContext,
        version_id: UUID,
        workspace_id: UUID,
        execution_mode: ExecutionMode,
        session_factory: SessionFactory,
        set_scope: ScopeSetter,
        embedding_client: EmbeddingClient | None,
    ) -> None:
        self._context = context
        self._fallback = InMemoryOntologySearch(context)
        self._version_id = version_id
        self._workspace_id = workspace_id
        self._execution_mode = execution_mode
        self._session_factory = session_factory
        self._set_scope = set_scope
        self._embedding_client = embedding_client
        self._by_id = {candidate.id: candidate for candidate in context.candidates}

    async def _embedding(self, db: AsyncSession, text: str) -> list[float] | None:
        version = await db.get(OntologyVersion, self._version_id)
        if version is None:
            return None
        return await embed_question(text, version, self._embedding_client)

    async def search(self, query: str, limit: int) -> list[OntologyCandidate]:
        try:
            async with self._session_factory() as db:
                await self._set_scope(db, self._workspace_id)
                ranked = await rank_ontology_items(
                    db,
                    self._version_id,
                    query,
                    query_embedding=await self._embedding(db, query),
                    limit=limit,
                )
        except (SQLAlchemyError, OSError) as exc:
            logger.warning(
                "Ontology search failed for version %s; using in-memory search (%s)",
                self._version_id,
                type(exc).__name__,
            )
            return await self._fallback.search(query, limit)
        # Intersect with the audience-filtered context: ranking runs over the whole version.
        hits = [self._by_id[item_id] for item_id in ranked if item_id in self._by_id]
        return hits[:limit] or await self._fallback.search(query, limit)

    async def similar_examples(self, question: str, limit: int) -> list[GoldenExample]:
        modes = ["b2b2b"] if self._execution_mode == "b2b2b" else ["internal", "b2b2b"]
        try:
            async with self._session_factory() as db:
                await self._set_scope(db, self._workspace_id)
                rows = await rank_golden_queries(
                    db,
                    self._version_id,
                    question,
                    execution_modes=modes,
                    query_embedding=await self._embedding(db, question),
                    limit=limit,
                )
        except (SQLAlchemyError, OSError) as exc:
            logger.warning(
                "Golden query search failed for version %s (%s)",
                self._version_id,
                type(exc).__name__,
            )
            return []
        return golden_examples_for_audience(
            rows,
            execution_mode=self._execution_mode,
            source_catalog=self._context.source_catalog,
        )
