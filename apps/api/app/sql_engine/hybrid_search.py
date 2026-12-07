"""Hybrid lexical (tsvector) + semantic (pgvector) ranking of ontology items and golden queries."""

from __future__ import annotations

import re
from collections.abc import Sequence
from typing import Any
from uuid import UUID

from sqlalchemy import ColumnElement, Select, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import BusinessRule, Concept, GoldenQuery, SqlAttribute, Term

__all__ = [
    "RRF_K",
    "build_or_tsquery",
    "rank_golden_queries",
    "rank_ontology_items",
    "reciprocal_rank_fusion",
]

# Standard RRF damping constant (Cormack et al.); keeps any single list from dominating.
RRF_K = 60

_TOKEN = re.compile(r"[a-z0-9]+")
_MAX_TOKENS = 32

_SearchableModel = type[Concept] | type[Term] | type[SqlAttribute] | type[BusinessRule]
_SEARCHABLE: tuple[_SearchableModel, ...] = (Concept, Term, SqlAttribute, BusinessRule)


def build_or_tsquery(question: str) -> str | None:
    """OR-join alphanumeric tokens so natural-language questions match partially.

    Tokens are restricted to `[a-z0-9]+`, so the result is always valid `to_tsquery` input;
    it is still passed as a bound parameter, never interpolated.
    """
    tokens = list(dict.fromkeys(_TOKEN.findall(question.lower())))[:_MAX_TOKENS]
    return " | ".join(tokens) or None


def reciprocal_rank_fusion(rankings: Sequence[Sequence[str]], *, k: int = RRF_K) -> list[str]:
    """Fuse ranked id lists into one ordering by summed `1 / (k + rank)`."""
    scores: dict[str, float] = {}
    for ranking in rankings:
        for rank, item_id in enumerate(ranking, start=1):
            scores[item_id] = scores.get(item_id, 0.0) + 1.0 / (k + rank)
    return sorted(scores, key=lambda item_id: (-scores[item_id], item_id))


async def _ids(db: AsyncSession, query: Select[Any]) -> list[str]:
    return [str(item_id) for item_id in (await db.scalars(query)).all()]


def _lexical_query(
    model: _SearchableModel, version_id: UUID, tsquery: ColumnElement[Any], limit: int
) -> Select[Any]:
    return (
        select(model.id)
        .where(model.version_id == version_id, model.search_tsv.op("@@")(tsquery))
        .order_by(func.ts_rank_cd(model.search_tsv, tsquery).desc(), model.id)
        .limit(limit)
    )


def _vector_query(
    model: _SearchableModel, version_id: UUID, embedding: list[float], limit: int
) -> Select[Any]:
    return (
        select(model.id)
        .where(model.version_id == version_id, model.embedding.is_not(None))
        .order_by(model.embedding.cosine_distance(embedding), model.id)
        .limit(limit)
    )


async def rank_ontology_items(
    db: AsyncSession,
    version_id: UUID,
    question: str,
    *,
    query_embedding: list[float] | None,
    limit: int,
) -> list[str]:
    """Rank concepts, terms, metrics, and rules of one version for `question` (RRF-fused ids).

    Returns ids only; callers must intersect them with their audience-filtered rows.
    """
    rankings: list[list[str]] = []
    or_query = build_or_tsquery(question)
    if or_query is not None:
        tsquery = func.to_tsquery("english", or_query)
        for model in _SEARCHABLE:
            rankings.append(await _ids(db, _lexical_query(model, version_id, tsquery, limit)))
    if query_embedding is not None:
        for model in _SEARCHABLE:
            rankings.append(await _ids(db, _vector_query(model, version_id, query_embedding, limit)))
    return reciprocal_rank_fusion(rankings)


async def rank_golden_queries(
    db: AsyncSession,
    version_id: UUID,
    question: str,
    *,
    execution_modes: Sequence[str],
    query_embedding: list[float] | None,
    limit: int,
) -> list[GoldenQuery]:
    """Return the verified examples most similar to `question`, best first."""
    if limit <= 0:
        return []
    scope = (GoldenQuery.version_id == version_id, GoldenQuery.execution_mode.in_(execution_modes))
    rankings: list[list[str]] = []
    or_query = build_or_tsquery(question)
    if or_query is not None:
        tsquery = func.to_tsquery("english", or_query)
        document = func.to_tsvector("english", GoldenQuery.question)
        rankings.append(
            await _ids(
                db,
                select(GoldenQuery.id)
                .where(*scope, document.op("@@")(tsquery))
                .order_by(func.ts_rank_cd(document, tsquery).desc(), GoldenQuery.id)
                .limit(limit),
            )
        )
    if query_embedding is not None:
        rankings.append(
            await _ids(
                db,
                select(GoldenQuery.id)
                .where(*scope, GoldenQuery.embedding.is_not(None))
                .order_by(GoldenQuery.embedding.cosine_distance(query_embedding), GoldenQuery.id)
                .limit(limit),
            )
        )
    ranked_ids = reciprocal_rank_fusion(rankings)[:limit]
    if not ranked_ids:
        return []
    rows = (
        await db.scalars(select(GoldenQuery).where(GoldenQuery.id.in_([UUID(i) for i in ranked_ids])))
    ).all()
    by_id = {str(row.id): row for row in rows}
    return [by_id[i] for i in ranked_ids if i in by_id]
