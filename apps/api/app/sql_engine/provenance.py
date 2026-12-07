"""Shared ProvenanceLedger persistence for both single-turn Ask and multi-turn Chat."""

from __future__ import annotations

import contextlib
import logging
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.security import Principal
from app.db.models import ProvenanceLedger
from app.db.session import AsyncSessionLocal, set_workspace_rls_context
from app.ontology.service import ensure_workspace

__all__ = [
    "ProvenanceEntry",
    "ProvenanceRecorder",
    "make_session_provenance_recorder",
    "persist_provenance_entry",
]

logger = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class ProvenanceEntry:
    """Typed provenance payload recorded for every governed SQL attempt."""

    channel: str
    question: str
    status: str
    version_id: UUID | None = None
    cache_tier: str = "miss"
    decision_model: str | None = None
    decision_scores: dict[str, float] = field(default_factory=dict)
    generated_sql: str | None = None
    scoped_sql_hash: str | None = None
    rls_claims: dict[str, Any] = field(default_factory=dict)
    execution_ms: int | None = None


ProvenanceRecorder = Callable[[ProvenanceEntry], Awaitable[None]]


async def persist_provenance_entry(
    db: AsyncSession,
    *,
    principal: Principal,
    entry: ProvenanceEntry,
) -> None:
    """Best-effort write to ProvenanceLedger with structured warning logging on DB unavailability."""
    try:
        await set_workspace_rls_context(db, principal.workspace_id)
        await ensure_workspace(db, principal.workspace_id)
        db.add(
            ProvenanceLedger(
                id=uuid4(),
                workspace_id=principal.workspace_id,
                execution_mode=principal.execution_mode,
                workos_user_id=principal.workos_user_id,
                end_tenant_id=principal.end_tenant_id,
                end_user_id=principal.end_user_id,
                channel=entry.channel,
                version_id=entry.version_id,
                question=entry.question[:2000],
                cache_tier=entry.cache_tier,
                decision_model=entry.decision_model,
                decision_scores_json=entry.decision_scores,
                generated_sql=entry.generated_sql,
                scoped_sql_hash=entry.scoped_sql_hash,
                rls_claims_json=entry.rls_claims,
                execution_ms=entry.execution_ms,
                status=entry.status,
            )
        )
        await db.commit()
    except (SQLAlchemyError, OSError) as exc:
        logger.warning(
            "Skipping ProvenanceLedger write (internal Postgres unavailable): %s", exc
        )
        with contextlib.suppress(SQLAlchemyError, OSError):
            await db.rollback()


def make_session_provenance_recorder(principal: Principal) -> ProvenanceRecorder:
    """Create a standalone async recorder that opens its own DB session per write."""

    async def _record(entry: ProvenanceEntry) -> None:
        async with AsyncSessionLocal() as audit_session:
            await persist_provenance_entry(audit_session, principal=principal, entry=entry)

    return _record
