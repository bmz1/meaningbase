"""SQL synthesizers used by the governed ask pipeline.

The pipeline depends only on the `SqlSynthesizer` protocol, so model-backed generation and
fixture-backed demo generation stay interchangeable and the pipeline holds no domain knowledge.
"""

from __future__ import annotations

import re
from typing import Protocol

from pydantic import BaseModel, Field

from app.sql_engine.retriever import GoldenExample, RetrievedOntologyContext
from app.types import Dialect

__all__ = [
    "LlmSqlSynthesizer",
    "SqlSynthesizer",
    "StructuredGenerator",
    "SynthesisResult",
    "SynthesizedSql",
    "build_synthesis_prompt",
    "find_exact_golden_example",
]


class SynthesizedSql(BaseModel):
    """Structured output requested from the generation model."""

    sql: str
    explanation: str
    concepts_used: list[str] = Field(default_factory=list)
    rules_used: list[str] = Field(default_factory=list)


class SynthesisResult(SynthesizedSql):
    """Synthesizer output plus the verified examples that grounded it."""

    golden_examples_used: list[str] = Field(default_factory=list)


class StructuredGenerator(Protocol):
    """The slice of `LlmClient` a synthesizer needs; lets tests inject fakes without casts."""

    @property
    def is_configured(self) -> bool: ...

    @property
    def model_slug(self) -> str: ...

    async def generate_structured[T: BaseModel](
        self, *, output_type: type[T], system_prompt: str, user_prompt: str
    ) -> T: ...


class SqlSynthesizer(Protocol):
    """Turns a question plus a retrieved ontology subgraph into one read-only SELECT."""

    @property
    def model_slug(self) -> str: ...

    def unavailable_reason(self, question: str) -> str | None:
        """Return a user-facing reason when this synthesizer cannot answer, else `None`."""
        ...

    async def synthesize(
        self,
        question: str,
        dialect: Dialect,
        context: RetrievedOntologyContext,
        selected_ids: set[str],
    ) -> SynthesisResult: ...


_WHITESPACE = re.compile(r"\s+")


def _normalize_question(question: str) -> str:
    return _WHITESPACE.sub(" ", question.strip().casefold()).rstrip("?.! ")


def _examples_for_dialect(context: RetrievedOntologyContext, dialect: Dialect) -> list[GoldenExample]:
    return [ex for ex in context.golden_examples if ex.dialect == dialect]


def find_exact_golden_example(
    question: str, dialect: Dialect, context: RetrievedOntologyContext
) -> GoldenExample | None:
    """Return a certified example whose question matches exactly (case/whitespace-insensitive)."""
    wanted = _normalize_question(question)
    for example in _examples_for_dialect(context, dialect):
        if _normalize_question(example.question) == wanted:
            return example
    return None


def build_synthesis_prompt(
    question: str,
    dialect: Dialect,
    context: RetrievedOntologyContext,
    selected_ids: set[str],
) -> tuple[str, str]:
    """Build the (system, user) prompt pair grounded in the selected ontology items and examples."""
    system_prompt = (
        f"You are a precision {dialect.upper()} Text-to-SQL engine.\n"
        "Generate a single read-only SELECT statement strictly grounded in the selected model "
        "concepts, subtype filters, SQL attributes, business rules, joins, and verified examples.\n"
        "Prefer certified metrics and verified example SQL over writing new expressions.\n"
        "Do NOT invent tables or columns outside the ontology."
    )

    focused_concepts = [
        c for c in context.concepts_detail if not selected_ids or c["id"] in selected_ids
    ] or context.concepts_detail
    focused_rules = [
        r for r in context.rules_detail if not selected_ids or r["id"] in selected_ids
    ] or context.rules_detail
    focused_metrics = [
        m for m in context.metrics_detail if not selected_ids or m["id"] in selected_ids
    ] or context.metrics_detail

    sections = [
        f"Question: {question}",
        f"Target Dialect: {dialect}",
        f"Concepts:\n{focused_concepts}",
        f"Physical tables and column types:\n{context.table_columns}",
        f"Business Rules:\n{focused_rules}",
        f"Certified Metrics:\n{focused_metrics}",
        f"Verified Relationships:\n{context.relationships_detail}",
    ]
    examples = _examples_for_dialect(context, dialect)
    if examples:
        rendered = "\n\n".join(
            f"Q: {ex.question}\nSQL: {ex.certified_sql}" for ex in examples
        )
        sections.append(f"Verified examples for similar questions:\n{rendered}")
    return system_prompt, "\n\n".join(sections) + "\n"


class LlmSqlSynthesizer:
    """Model-backed synthesizer; answers exact certified-example matches without a model call."""

    def __init__(self, llm_client: StructuredGenerator) -> None:
        self._llm = llm_client

    @property
    def model_slug(self) -> str:
        return self._llm.model_slug

    def unavailable_reason(self, question: str) -> str | None:
        if self._llm.is_configured:
            return None
        return "SQL generation is unavailable. Check the generation provider in Settings."

    async def synthesize(
        self,
        question: str,
        dialect: Dialect,
        context: RetrievedOntologyContext,
        selected_ids: set[str],
    ) -> SynthesisResult:
        exact = find_exact_golden_example(question, dialect, context)
        if exact is not None:
            return SynthesisResult(
                sql=exact.certified_sql,
                explanation="Answered with a verified example query for this exact question.",
                golden_examples_used=[exact.id],
            )

        system_prompt, user_prompt = build_synthesis_prompt(
            question, dialect, context, selected_ids
        )
        synth = await self._llm.generate_structured(
            output_type=SynthesizedSql,
            system_prompt=system_prompt,
            user_prompt=user_prompt,
        )
        return SynthesisResult(
            **synth.model_dump(),
            golden_examples_used=[ex.id for ex in _examples_for_dialect(context, dialect)],
        )
