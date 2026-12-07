"""Answer trust levels: verified example match, reviewed definitions, or draft."""

from __future__ import annotations

from app.llm.decisions import OntologyCandidate
from app.sql_engine.answer_trust import assess_answer_trust, normalize_sql
from app.sql_engine.retriever import GoldenExample, RetrievedOntologyContext
from app.types import CertStatus

GOLDEN_SQL = "SELECT pclass, AVG(survived) AS survival_rate FROM passengers GROUP BY pclass"


def _context(*, status: CertStatus = "certified") -> RetrievedOntologyContext:
    return RetrievedOntologyContext(
        candidates=[
            OntologyCandidate(id="c1", kind="concept", name="Passenger", summary="", status=status),
            OntologyCandidate(
                id="m1", kind="sql_attribute", name="Survival Rate", summary="", status="certified"
            ),
        ],
        golden_examples=[
            GoldenExample(
                id="g1",
                question="Survival rate by class?",
                certified_sql=GOLDEN_SQL,
                dialect="postgres",
            )
        ],
    )


def test_normalize_sql_ignores_formatting_and_keyword_case() -> None:
    assert normalize_sql(GOLDEN_SQL, "postgres") == normalize_sql(
        "select pclass,\n  avg(survived) as survival_rate\nfrom passengers group by pclass;",
        "postgres",
    )


def test_matching_golden_sql_is_verified() -> None:
    trust = assess_answer_trust(
        sql=GOLDEN_SQL.lower() + ";", dialect="postgres", concepts_used=[], context=_context()
    )
    assert trust.level == "verified"
    assert trust.matched_example == "Survival rate by class?"


def test_golden_match_requires_same_dialect() -> None:
    trust = assess_answer_trust(
        sql=GOLDEN_SQL, dialect="clickhouse", concepts_used=["Passenger"], context=_context()
    )
    assert trust.level == "certified"


def test_reviewed_definitions_are_certified_case_insensitively() -> None:
    trust = assess_answer_trust(
        sql="SELECT COUNT(*) FROM passengers",
        dialect="postgres",
        concepts_used=["passenger", "SURVIVAL RATE"],
        context=_context(),
    )
    assert trust.level == "certified"


def test_unreviewed_unknown_or_missing_definitions_are_draft() -> None:
    sql = "SELECT COUNT(*) FROM passengers"
    draft = assess_answer_trust(
        sql=sql, dialect="postgres", concepts_used=["Passenger"], context=_context(status="draft")
    )
    assert draft.level == "draft"
    assert "not reviewed" in draft.reason

    unknown = assess_answer_trust(
        sql=sql, dialect="postgres", concepts_used=["Lifeboat"], context=_context()
    )
    assert unknown.level == "draft"
    assert "Lifeboat" in unknown.reason

    unnamed = assess_answer_trust(sql=sql, dialect="postgres", concepts_used=[], context=_context())
    assert unnamed.level == "draft"


def test_unparsable_sql_falls_back_to_text_comparison() -> None:
    assert normalize_sql("SELEC  x FROM", "postgres") == normalize_sql("selec x from", "postgres")
