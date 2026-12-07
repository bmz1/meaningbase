"""Domain exception hierarchy for meaningbase API."""

from __future__ import annotations

__all__ = [
    "AuthorizationError",
    "ConfigurationError",
    "ExternalServiceError",
    "OntoSqlError",
    "ResourceNotFoundError",
    "SqlGuardError",
    "ValidationDomainError",
]


class OntoSqlError(Exception):
    """Base exception for all meaningbase domain errors."""


class ConfigurationError(OntoSqlError, RuntimeError):
    """Raised when required application configuration or secrets are missing/invalid."""


class ResourceNotFoundError(OntoSqlError):
    """Raised when a requested workspace-scoped resource does not exist."""


class AuthorizationError(OntoSqlError):
    """Raised when a caller lacks permission for the requested action."""


class ValidationDomainError(OntoSqlError, ValueError):
    """Raised when domain input (e.g., Ossie YAML or policy spec) fails validation."""


class ExternalServiceError(OntoSqlError, RuntimeError):
    """Raised when an upstream database, LLM, or external API fails."""


class SqlGuardError(OntoSqlError, ValueError):
    """Raised whenever SQL violates read-only, audience, or tenant isolation rules."""
