"""Hybrid search indexer: PostgreSQL tsvector + Gemini Embedding 2 (1024-dim MRL) into pgvector."""

from __future__ import annotations

import logging
from uuid import UUID

import httpx
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import BusinessRule, Concept, GoldenQuery, SqlAttribute, Term
from app.llm.embeddings import EmbeddingClient

__all__ = ["EMBEDDING_BATCH_SIZE", "embed_golden_question", "index_ontology_version"]

logger = logging.getLogger(__name__)

# Google Gemini `batchEmbedContents` enforces a 100-item ceiling per HTTP request.
EMBEDDING_BATCH_SIZE = 100


async def index_ontology_version(
    db: AsyncSession,
    version_id: UUID,
    *,
    embedding_client: EmbeddingClient | None = None,
    batch_size: int = EMBEDDING_BATCH_SIZE,
) -> dict[str, int]:
    """Populate PostgreSQL tsvector columns and (when API key is set) 1024d pgvector embeddings."""
    # 1. Populate lexical tsvector columns deterministically inside PostgreSQL
    await db.execute(
        text(
            """
            UPDATE concepts
            SET search_tsv = to_tsvector('english', coalesce(name, '') || ' ' || coalesce(description, ''))
            WHERE version_id = :vid
            """
        ),
        {"vid": version_id},
    )
    await db.execute(
        text(
            """
            UPDATE terms
            SET search_tsv = to_tsvector('english', coalesce(term, '') || ' ' || array_to_string(synonyms, ' '))
            WHERE version_id = :vid
            """
        ),
        {"vid": version_id},
    )
    await db.execute(
        text(
            """
            UPDATE sql_attributes
            SET search_tsv = to_tsvector('english', coalesce(name, '') || ' ' || coalesce(description, ''))
            WHERE version_id = :vid
            """
        ),
        {"vid": version_id},
    )
    await db.execute(
        text(
            """
            UPDATE business_rules
            SET search_tsv = to_tsvector('english', coalesce(name, '') || ' ' || coalesce(description, ''))
            WHERE version_id = :vid
            """
        ),
        {"vid": version_id},
    )

    embedder = embedding_client or EmbeddingClient()
    if not embedder.is_configured:
        return {"tsvector_updated": 1, "vectors_embedded": 0, "embedding_batches_failed": 0}

    # 2. Chunked batch-embedding via pluggable EmbeddingClient (partial-failure tolerant)
    concepts = list((await db.scalars(select(Concept).where(Concept.version_id == version_id))).all())
    terms = list((await db.scalars(select(Term).where(Term.version_id == version_id))).all())
    attrs = list(
        (await db.scalars(select(SqlAttribute).where(SqlAttribute.version_id == version_id))).all()
    )
    rules = list(
        (await db.scalars(select(BusinessRule).where(BusinessRule.version_id == version_id))).all()
    )
    golden = list(
        (await db.scalars(select(GoldenQuery).where(GoldenQuery.version_id == version_id))).all()
    )

    items: list[tuple[Concept | Term | SqlAttribute | BusinessRule | GoldenQuery, str]] = []
    for c in concepts:
        items.append((c, f"Concept {c.name}: {c.description} {c.subtype_filter_sql or ''}"))
    for t in terms:
        items.append((t, f"Term {t.term}: synonyms {', '.join(t.synonyms)}"))
    for a in attrs:
        items.append((a, f"Metric {a.name}: {a.description} SQL: {a.sql_expression}"))
    for r in rules:
        items.append((r, f"Rule {r.name}: {r.description} SQL: {r.sql_predicate}"))
    for g in golden:
        items.append((g, golden_query_embedding_text(g.question)))

    if not items:
        return {"tsvector_updated": 1, "vectors_embedded": 0, "embedding_batches_failed": 0}

    embedded_count = 0
    failed_batches = 0
    step = max(1, batch_size)

    for start in range(0, len(items), step):
        chunk = items[start : start + step]
        try:
            vectors = await embedder.embed_texts([txt for _, txt in chunk])
            for (obj, _), vec in zip(chunk, vectors, strict=True):
                obj.embedding = vec
            embedded_count += len(vectors)
        except (httpx.HTTPError, OSError, TimeoutError, ValueError) as exc:
            failed_batches += 1
            logger.warning(
                "Embedding batch %d..%d failed for ontology version %s (lexical search unaffected): %s",
                start,
                start + len(chunk),
                version_id,
                exc,
            )

    return {
        "tsvector_updated": 1,
        "vectors_embedded": embedded_count,
        "embedding_batches_failed": failed_batches,
    }


def golden_query_embedding_text(question: str) -> str:
    """Embed the question only: retrieval compares it against an incoming question."""
    return f"Question {question}"


async def embed_golden_question(
    question: str, *, embedding_client: EmbeddingClient | None = None
) -> list[float] | None:
    """Best-effort embedding for a new golden query; lexical search still finds it on failure."""
    embedder = embedding_client or EmbeddingClient()
    if not embedder.is_configured:
        return None
    try:
        vectors = await embedder.embed_texts([golden_query_embedding_text(question)])
    except (httpx.HTTPError, OSError, TimeoutError, ValueError) as exc:
        logger.warning("Golden query embedding failed (lexical search unaffected): %s", type(exc).__name__)
        return None
    return vectors[0] if vectors else None
