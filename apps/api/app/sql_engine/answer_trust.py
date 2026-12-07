"""How much an answer can be trusted, judged from what it was built on.

- verified: the SQL is the certified SQL of a verified example question.
- certified: every definition the answer names is a reviewed (certified) model item.
- draft: the answer relies on unreviewed or unnamed definitions; check it before relying on it.
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from typing import Literal

import sqlglot
from pydantic import BaseModel
from sqlglot.errors import ParseError, TokenError

from app.sql_engine.retriever import RetrievedOntologyContext
from app.types import Dialect

__all__ = ["AnswerTrust", "TrustLevel", "assess_answer_trust", "normalize_sql"]

type TrustLevel = Literal["verified", "certified", "draft"]

_WHITESPACE = re.compile(r"\s+")


class AnswerTrust(BaseModel):
    level: TrustLevel
    reason: str
    matched_example: str | None = None


def normalize_sql(sql: str, dialect: Dialect) -> str:
    """Canonical form for comparing SQL text, ignoring formatting and identifier case."""
    text = sql.strip().rstrip(";")
    try:
        return sqlglot.parse_one(text, read=dialect).sql(dialect=dialect, normalize=True)
    except (ParseError, TokenError):
        return _WHITESPACE.sub(" ", text).casefold()


def assess_answer_trust(
    *,
    sql: str,
    dialect: Dialect,
    concepts_used: Sequence[str],
    context: RetrievedOntologyContext,
) -> AnswerTrust:
    normalized = normalize_sql(sql, dialect)
    for example in context.golden_examples:
        if (
            example.dialect == dialect
            and normalize_sql(example.certified_sql, dialect) == normalized
        ):
            return AnswerTrust(
                level="verified",
                reason="Same query as a verified example question.",
                matched_example=example.question,
            )

    if not concepts_used:
        return AnswerTrust(
            level="draft",
            reason="The answer is not linked to any reviewed definition.",
        )

    status_by_name = {c.name.casefold(): c.status for c in context.candidates}
    unknown = [name for name in concepts_used if name.casefold() not in status_by_name]
    unreviewed = [
        name
        for name in concepts_used
        if status_by_name.get(name.casefold()) not in (None, "certified")
    ]
    if unknown:
        return AnswerTrust(
            level="draft",
            reason=f"Uses definitions that are not in the model: {', '.join(unknown)}.",
        )
    if unreviewed:
        return AnswerTrust(
            level="draft",
            reason=f"Uses definitions that are not reviewed yet: {', '.join(unreviewed)}.",
        )
    return AnswerTrust(level="certified", reason="Built only on reviewed definitions.")
