"""What a governed ask runs against: ontology context, tenant policy, and target connector."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

from app.connectors.base import DatabaseConnector
from app.sql_engine.guard import TenantPolicySpec
from app.sql_engine.retriever import RetrievedOntologyContext
from app.types import Dialect

__all__ = ["AskTarget", "fixed_ask_target"]


@dataclass(frozen=True, slots=True)
class AskTarget:
    """Resolved inputs for one ask; the pipeline never falls back to any built-in ontology.

    `policy_for` and `connector_for` are keyed by the dialect the pipeline settles on, which
    lets a multi-dialect target (the bundled sample) and a single-source target share one shape.
    """

    context: RetrievedOntologyContext
    version_key: str
    policy_for: Callable[[Dialect], TenantPolicySpec]
    connector_for: Callable[[Dialect], DatabaseConnector]


def fixed_ask_target(
    *,
    context: RetrievedOntologyContext,
    version_key: str,
    policy: TenantPolicySpec,
    connector: DatabaseConnector,
) -> AskTarget:
    """Target bound to one data source: the same policy and connector for any dialect."""
    return AskTarget(
        context=context,
        version_key=version_key,
        policy_for=lambda _dialect: policy,
        connector_for=lambda _dialect: connector,
    )
