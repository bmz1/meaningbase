"""Conversational PydanticAI analyst agent, served through `VercelAIAdapter` (AI SDK v7).

The agent itself only defines the conversational persona. What it can do comes from two
capabilities, each bundling its tools with the instructions for using them:

- `ontology_capability`: search and explore the governed business model.
- `governed_sql_capability`: run read-only SQL through the fail-closed tenant guard.
- `follow_up_capability`: offer suggested next questions as one-click chips.
"""

from __future__ import annotations

from pydantic_ai import Agent

from app.sql_engine.follow_up_capability import follow_up_capability
from app.sql_engine.governed_sql_capability import governed_sql_capability
from app.sql_engine.ontology_capability import OntologyDeps, ontology_capability

__all__ = ["ChatAgentDeps", "chat_agent"]

ChatAgentDeps = OntologyDeps

CONVERSATION_INSTRUCTIONS = """You are meaningbase, a friendly, precise data analyst. You hold a conversation
with the user about their governed business data and answer questions with data.
- Talk naturally. Greetings and thanks need no tools.
- For a data question: explore the model, check answerability, then run one governed query.
- Prefer the most natural reading of the question. When one interpretation is clearly what a
  typical analyst would mean (e.g. "by age groups" means sensible age bands, "recently" means
  the latest period in the data), run it and state the assumption in one short sentence so
  the user can redirect.
- Ask one short clarifying question, listing the options you found, only when you genuinely
  cannot infer the intent: the options would give materially different answers and nothing
  in the question, the model or the conversation favours one (e.g. two certified revenue
  definitions, or a missing time range for a metric that requires one).
- Order categorical results in their natural order (age bands youngest first, months
  chronologically), not alphabetically.
- If nothing in the model matches, say what is missing; do not answer from general knowledge.
- Follow-up turns ("now by month", "only last year") build on the previous query: adjust it.
- After results, give a 2-3 sentence plain-language summary in Markdown: bold the key figure,
  round numbers sensibly (percentages to one decimal), and use business names, not column names.
  Do not repeat raw SQL or large tables: the UI renders them."""


chat_agent: Agent[ChatAgentDeps, str] = Agent(
    deps_type=ChatAgentDeps,
    instructions=CONVERSATION_INSTRUCTIONS,
    capabilities=[ontology_capability, governed_sql_capability, follow_up_capability],
)
