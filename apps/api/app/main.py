from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from app.api.annotations_routes import annotations_router
from app.api.ask_routes import ask_router
from app.api.chat_routes import chat_router
from app.api.customer_preview_routes import customer_preview_router
from app.api.customer_setup_routes import customer_setup_router
from app.api.evals_routes import evals_router
from app.api.ontology_crud_routes import ontology_crud_router
from app.api.routes import router
from app.api.settings_routes import settings_router
from app.api.sources_routes import sources_router
from app.config import get_settings
from app.db.session import engine
from app.exceptions import (
    AuthorizationError,
    ExternalServiceError,
    ResourceNotFoundError,
    SqlGuardError,
    ValidationDomainError,
)
from app.resilience import close_shared_http_client, init_shared_http_client
from app.sql_engine.cache import semantic_cache

__all__ = ["app"]

settings = get_settings()


@asynccontextmanager
async def lifespan(_app: FastAPI) -> AsyncGenerator[None]:
    """Validate startup config and manage shared HTTP, cache, and database resources."""
    get_settings()
    init_shared_http_client()
    try:
        yield
    finally:
        await close_shared_http_client()
        await semantic_cache.aclose()
        await engine.dispose()


app = FastAPI(
    title=settings.app_name,
    version="0.1.0",
    description="Ontology-driven Text-to-SQL SaaS API (Internal + B2B2B)",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.exception_handler(ResourceNotFoundError)
async def _handle_not_found(_request: Request, exc: ResourceNotFoundError) -> JSONResponse:
    return JSONResponse(status_code=status.HTTP_404_NOT_FOUND, content={"detail": str(exc)})


@app.exception_handler(AuthorizationError)
async def _handle_forbidden(_request: Request, exc: AuthorizationError) -> JSONResponse:
    return JSONResponse(status_code=status.HTTP_403_FORBIDDEN, content={"detail": str(exc)})


@app.exception_handler(SqlGuardError)
@app.exception_handler(ValidationDomainError)
async def _handle_bad_request(_request: Request, exc: Exception) -> JSONResponse:
    return JSONResponse(status_code=status.HTTP_400_BAD_REQUEST, content={"detail": str(exc)})


@app.exception_handler(ExternalServiceError)
async def _handle_external_service(_request: Request, exc: ExternalServiceError) -> JSONResponse:
    return JSONResponse(status_code=status.HTTP_502_BAD_GATEWAY, content={"detail": str(exc)})


app.include_router(router)
app.include_router(sources_router)
app.include_router(settings_router)
app.include_router(ontology_crud_router)
app.include_router(ask_router)
app.include_router(chat_router)
app.include_router(annotations_router)
app.include_router(evals_router)
app.include_router(customer_preview_router)
app.include_router(customer_setup_router)
