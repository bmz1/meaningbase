"""Evaluation & Security Audit Endpoints (Cross-Tenant Zero-Leak Audit + Cache Control)."""

from __future__ import annotations

from fastapi import APIRouter
from pydantic import BaseModel

from app.auth.security import InternalPrincipal
from app.evals.leak_audit import LeakAuditReport, run_cross_tenant_leak_audit
from app.sql_engine.cache import semantic_cache

__all__ = ["LeakAuditRequest", "evals_router"]

evals_router = APIRouter(tags=["evals-and-security"])


class LeakAuditRequest(BaseModel):
    attacker_tenant: str = "skyline_air"
    victim_tenant: str = "nordic_wings"


@evals_router.post("/v1/evals/leak-audit", response_model=LeakAuditReport)
async def execute_leak_audit(
    req: LeakAuditRequest,
    principal: InternalPrincipal,
) -> LeakAuditReport:
    """Run the 20-attack automated Cross-Tenant Leak Penetration Suite."""
    return await run_cross_tenant_leak_audit(
        workspace_id=principal.workspace_id,
        attacker_tenant=req.attacker_tenant,
        victim_tenant=req.victim_tenant,
    )


@evals_router.post("/v1/cache/invalidate")
async def invalidate_workspace_cache(
    principal: InternalPrincipal,
) -> dict[str, int | str]:
    """Manually flush 2-Tier semantic cache for the active workspace."""
    removed = await semantic_cache.invalidate_workspace(principal.workspace_id)
    return {"status": "invalidated", "entries_removed": removed}
