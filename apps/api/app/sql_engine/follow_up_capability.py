"""Suggested next questions, offered to the user as one-click chips after an answer."""

from __future__ import annotations

from typing import TypedDict

from pydantic_ai import RunContext
from pydantic_ai.capabilities import Capability

from app.sql_engine.ontology_capability import OntologyDeps

__all__ = ["FollowUps", "follow_up_capability", "suggest_follow_ups"]

MAX_FOLLOW_UPS = 3
MAX_QUESTION_CHARS = 120

FOLLOW_UP_INSTRUCTIONS = """When a query has answered the user's data question, call `suggest_follow_ups`
once, right after that query and before you write your summary, with 2-3 short questions the user
could ask next. Each must be answerable from this model (a breakdown, a filter, a comparison or
a related metric), phrased as the user would ask it, and not repeat the question just answered. Do not list them in your reply text."""


class FollowUps(TypedDict):
    questions: list[str]


follow_up_capability: Capability[OntologyDeps] = Capability(
    id="follow_ups",
    instructions=FOLLOW_UP_INSTRUCTIONS,
    description="Offer the user suggested next questions.",
)


@follow_up_capability.tool
async def suggest_follow_ups(ctx: RunContext[OntologyDeps], questions: list[str]) -> FollowUps:
    """Show up to three suggested next questions as buttons under the answer.

    Args:
        questions: Two or three short follow-up questions, in the user's language.
    """
    seen: set[str] = set()
    cleaned: list[str] = []
    for question in questions:
        text = " ".join(question.split())[:MAX_QUESTION_CHARS]
        key = text.casefold()
        if text and key not in seen:
            seen.add(key)
            cleaned.append(text)
        if len(cleaned) == MAX_FOLLOW_UPS:
            break
    return {"questions": cleaned}
