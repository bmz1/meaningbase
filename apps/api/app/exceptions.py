"""Domain exception hierarchy for meaningbase API."""

from __future__ import annotations

__all__ = [
    "AuthorizationError",
    "ConfigurationError",
    "ExternalServiceError",
    "MeaningbaseError",
    "ResourceNotFoundError",
    "SqlGuardError",
    "ValidationDomainError",
]


class MeaningbaseError(Exception):
    """Base exception for all meaningbase domain errors."""


class ConfigurationError(MeaningbaseError, RuntimeError):
    """Raised when required application configuration or secrets are missing/invalid."""


class ResourceNotFoundError(MeaningbaseError):
    """Raised when a requested workspace-scoped resource does not exist."""


class AuthorizationError(MeaningbaseError):
    """Raised when a caller lacks permission for the requested action."""


class ValidationDomainError(MeaningbaseError, ValueError):
    """Raised when domain input (e.g., Ossie YAML or policy spec) fails validation."""


class ExternalServiceError(MeaningbaseError, RuntimeError):
    """Raised when an upstream database, LLM, or external API fails."""


class SqlGuardError(MeaningbaseError, ValueError):
    """Raised whenever SQL violates read-only, audience, or tenant isolation rules."""
