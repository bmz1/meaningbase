"""Vercel AI SDK v7 Streaming Chat Route backed by PydanticAI `VercelAIAdapter`."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Header, Request, Response
from pydantic_ai.ui.vercel_ai import VercelAIAdapter

from app.auth.security import CurrentPrincipal
from app.llm.registry import build_pydantic_model
from app.sql_engine.chat_agent import ChatAgentDeps, chat_agent

__all__ = ["chat_router"]

chat_router = APIRouter(tags=["vercel-ai-chat"])


@chat_router.post("/v1/chat/vercel")
async def vercel_ai_chat(
    request: Request,
    principal: CurrentPrincipal,
    x_decision_model: Annotated[str | None, Header()] = None,
) -> Response:
    """Native Vercel AI SDK v7 UI Message Stream powered by PydanticAI `VercelAIAdapter`."""
    model, model_settings = build_pydantic_model("sql_gen")
    deps = ChatAgentDeps(
        principal=principal,
        decision_model=x_decision_model,
        execute_query=True,
    )
    return await VercelAIAdapter.dispatch_request(
        request,
        agent=chat_agent,
        sdk_version=7,
        model=model,
        model_settings=model_settings,
        deps=deps,
    )
