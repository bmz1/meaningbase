from __future__ import annotations

import asyncio
import hashlib
import hmac
import logging
import secrets
from datetime import UTC, datetime, timedelta
from functools import lru_cache
from typing import Annotated, Any, Literal
from uuid import UUID

import jwt
from fastapi import Depends, Header, HTTPException, status
from jwt import PyJWKClient
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError

from app.config import get_settings
from app.db.models import Workspace, WorkspaceApiKey
from app.db.session import AsyncSessionLocal

__all__ = [
    "CurrentPrincipal",
    "DEV_WORKSPACE_ID",
    "EmbedChannel",
    "EmbedTokenRequest",
    "EmbedTokenResponse",
    "InternalPrincipal",
    "Principal",
    "WORKSPACE_API_KEY_PREFIX",
    "generate_workspace_api_key",
    "get_current_principal",
    "hash_workspace_api_key",
    "mint_embed_token",
    "require_channel",
    "require_internal_principal",
    "verify_embed_token",
]

logger = logging.getLogger(__name__)

DEV_WORKSPACE_ID = UUID("00000000-0000-4000-8000-000000000001")
WORKSPACE_API_KEY_PREFIX = "mb_live_"


def hash_workspace_api_key(raw_key: str) -> str:
    """Return the SHA-256 hex digest stored in `workspace_api_keys.key_hash`."""
    return hashlib.sha256(raw_key.encode("utf-8")).hexdigest()


def generate_workspace_api_key() -> tuple[str, str, str]:
    """Generate `(plaintext_key, key_prefix, key_hash)` for a workspace server API key."""
    plaintext = f"{WORKSPACE_API_KEY_PREFIX}{secrets.token_urlsafe(32)}"
    return plaintext, plaintext[:16], hash_workspace_api_key(plaintext)


def require_channel(principal: Principal, channel: EmbedChannel) -> None:
    """Enforce `allowed_channels` fail-closed for B2B2B customer tokens."""
    if principal.execution_mode != "b2b2b":
        return
    if channel not in principal.allowed_channels:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=f"Customer token is not permitted on channel '{channel}'.",
        )


class Principal(BaseModel):
    """Unified caller identity supporting both Internal (WorkOS) and B2B2B (Scoped JWT)."""

    execution_mode: Literal["internal", "b2b2b"]
    workspace_id: UUID
    workos_user_id: str | None = None
    workos_role: str | None = None
    end_tenant_id: str | None = None
    end_user_id: str | None = None
    claims: dict[str, Any] = Field(default_factory=dict)
    ontology_overlay_id: str | None = None
    allowed_channels: list[str] = Field(default_factory=lambda: ["studio", "ask_api", "mcp"])


EmbedChannel = Literal["embed_ui", "ask_api", "mcp"]


def _default_embed_channels() -> list[EmbedChannel]:
    return ["embed_ui", "ask_api", "mcp"]


class EmbedTokenRequest(BaseModel):
    end_tenant_id: str = Field(..., min_length=1, max_length=160)
    end_user_id: str | None = Field(default=None, max_length=160)
    claims: dict[str, Any] = Field(default_factory=dict)
    ontology_overlay_id: str | None = None
    allowed_channels: list[EmbedChannel] = Field(default_factory=_default_embed_channels)
    ttl_seconds: int = Field(default=3600, ge=60, le=86400)


class EmbedTokenResponse(BaseModel):
    token: str
    expires_at: datetime
    execution_mode: Literal["b2b2b"] = "b2b2b"
    workspace_id: UUID
    end_tenant_id: str


@lru_cache(maxsize=8)
def _get_workos_jwk_client(workos_client_id: str) -> PyJWKClient:
    jwks_url = f"https://api.workos.com/sso/jwks/{workos_client_id}"
    return PyJWKClient(jwks_url, cache_keys=True, lifespan=3600)


def mint_embed_token(workspace_id: UUID, req: EmbedTokenRequest) -> EmbedTokenResponse:
    """Mint a short-lived signed B2B2B End-Tenant JWT for embedded widgets, APIs, or MCP."""
    settings = get_settings()
    now = datetime.now(UTC)
    exp = now + timedelta(seconds=req.ttl_seconds)

    merged_claims = dict(req.claims)
    merged_claims.setdefault("end_tenant_id", req.end_tenant_id)

    payload = {
        "iss": settings.b2b2b_jwt_issuer,
        "sub": req.end_user_id or req.end_tenant_id,
        "iat": int(now.timestamp()),
        "exp": int(exp.timestamp()),
        "mode": "b2b2b",
        "workspace_id": str(workspace_id),
        "end_tenant_id": req.end_tenant_id,
        "end_user_id": req.end_user_id,
        "claims": merged_claims,
        "overlay_id": req.ontology_overlay_id,
        "channels": req.allowed_channels,
    }
    token = jwt.encode(
        payload,
        settings.b2b2b_jwt_secret.get_secret_value(),
        algorithm="HS256",
    )
    return EmbedTokenResponse(
        token=token,
        expires_at=exp,
        workspace_id=workspace_id,
        end_tenant_id=req.end_tenant_id,
    )


def verify_embed_token(token: str) -> Principal:
    """Verify a minted B2B2B scoped JWT and return a strict B2B2B Principal."""
    settings = get_settings()
    try:
        payload = jwt.decode(
            token,
            settings.b2b2b_jwt_secret.get_secret_value(),
            algorithms=["HS256"],
            issuer=settings.b2b2b_jwt_issuer,
        )
    except jwt.PyJWTError as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail=f"Invalid B2B2B embed token: {exc}",
        ) from exc

    if payload.get("mode") != "b2b2b" or not payload.get("end_tenant_id"):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Token is missing required B2B2B tenant claims.",
        )

    try:
        workspace_id = UUID(str(payload["workspace_id"]))
    except (KeyError, ValueError) as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Token is missing a valid workspace_id claim.",
        ) from exc

    return Principal(
        execution_mode="b2b2b",
        workspace_id=workspace_id,
        end_tenant_id=payload["end_tenant_id"],
        end_user_id=payload.get("end_user_id"),
        claims=payload.get("claims", {}),
        ontology_overlay_id=payload.get("overlay_id"),
        allowed_channels=payload.get("channels", ["embed_ui"]),
    )


def _decode_workos_jwt_sync(token: str, workos_client_id: str) -> dict[str, Any]:
    jwk_client = _get_workos_jwk_client(workos_client_id)
    signing_key = jwk_client.get_signing_key_from_jwt(token)
    return jwt.decode(token, signing_key.key, algorithms=["RS256"])


async def _resolve_workos_workspace_id(org_id: str | None) -> UUID:
    settings = get_settings()
    if org_id:
        try:
            async with AsyncSessionLocal() as session:
                ws_id = await session.scalar(
                    select(Workspace.id).where(Workspace.workos_org_id == org_id)
                )
                if ws_id is not None:
                    return ws_id
        except (SQLAlchemyError, OSError) as exc:
            logger.warning("Failed to resolve WorkOS org_id '%s' to workspace: %s", org_id, exc)
            if settings.environment != "development":
                raise HTTPException(
                    status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                    detail="Unable to resolve workspace for organization.",
                ) from exc

    if settings.environment == "development":
        return DEV_WORKSPACE_ID

    raise HTTPException(
        status_code=status.HTTP_403_FORBIDDEN,
        detail="WorkOS organization is not provisioned for any workspace.",
    )


async def _verify_workos_jwt(token: str) -> Principal:
    """Verify an internal WorkOS AuthKit access token via cached WorkOS JWKS off the event loop."""
    settings = get_settings()
    try:
        payload = await asyncio.to_thread(_decode_workos_jwt_sync, token, settings.workos_client_id)
    except (jwt.PyJWTError, OSError) as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail=f"Invalid WorkOS token: {exc}",
        ) from exc

    org_id = payload.get("org_id")
    workspace_id = await _resolve_workos_workspace_id(org_id)
    return Principal(
        execution_mode="internal",
        workspace_id=workspace_id,
        workos_user_id=payload.get("sub"),
        workos_role=payload.get("role", "member"),
        claims={"workos_org_id": org_id, "role": payload.get("role", "member")},
    )


async def _verify_workspace_api_key(raw_key: str) -> Principal:
    """Validate a `mb_live_...` server API key against `workspace_api_keys` (fail-closed)."""
    key_hash = hash_workspace_api_key(raw_key)
    try:
        async with AsyncSessionLocal() as session:
            row = await session.scalar(
                select(WorkspaceApiKey).where(
                    WorkspaceApiKey.key_hash == key_hash,
                    WorkspaceApiKey.is_active.is_(True),
                )
            )
    except (SQLAlchemyError, OSError) as exc:
        logger.warning("Workspace API key lookup failed: %s", type(exc).__name__)
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Unable to verify workspace API key.",
        ) from exc

    if row is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or revoked workspace API key.",
        )
    return Principal(
        execution_mode="internal",
        workspace_id=row.workspace_id,
        workos_user_id=f"api_key:{row.key_prefix}",
        workos_role="api_key",
        claims={"role": "api_key"},
    )


async def get_current_principal(
    authorization: Annotated[str | None, Header()] = None,
    x_embed_token: Annotated[str | None, Header()] = None,
) -> Principal:
    """Resolve a B2B2B scoped JWT, Workspace API key, Studio token, or WorkOS AuthKit session."""
    if x_embed_token:
        return verify_embed_token(x_embed_token)

    settings = get_settings()
    workos_api_key = settings.workos_api_key.get_secret_value()

    if authorization and authorization.lower().startswith("bearer "):
        raw_token = authorization.split(" ", 1)[1].strip()
        studio_token = settings.studio_api_token.get_secret_value()
        if studio_token and hmac.compare_digest(raw_token.encode(), studio_token.encode()):
            return Principal(
                execution_mode="internal",
                workspace_id=DEV_WORKSPACE_ID,
                workos_user_id="self_hosted_operator",
                workos_role="owner",
                claims={"role": "owner"},
            )

        if raw_token.startswith(WORKSPACE_API_KEY_PREFIX):
            return await _verify_workspace_api_key(raw_token)

        # Try B2B2B minted token first if issuer matches
        try:
            unverified = jwt.decode(raw_token, options={"verify_signature": False})
            if unverified.get("iss") == settings.b2b2b_jwt_issuer:
                return verify_embed_token(raw_token)
        except jwt.PyJWTError:
            pass

        if settings.workos_client_id and workos_api_key:
            return await _verify_workos_jwt(raw_token)

    # Local dev bypass when WorkOS is not configured yet
    if settings.environment == "development" and not workos_api_key:
        return Principal(
            execution_mode="internal",
            workspace_id=DEV_WORKSPACE_ID,
            workos_user_id="dev_local_steward",
            workos_role="owner",
            claims={"role": "owner", "department": "engineering"},
        )

    raise HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Authentication required (WorkOS bearer token or B2B2B embed token).",
    )


async def require_internal_principal(
    principal: Annotated[Principal, Depends(get_current_principal)],
) -> Principal:
    """FastAPI dependency enforcing internal workspace stewardship privileges."""
    if principal.execution_mode != "internal":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only internal workspace principals may perform this operation.",
        )
    return principal


CurrentPrincipal = Annotated[Principal, Depends(get_current_principal)]
InternalPrincipal = Annotated[Principal, Depends(require_internal_principal)]
