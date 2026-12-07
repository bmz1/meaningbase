"""Symmetric Fernet encryption for storing customer database DSNs & credentials at rest."""

from __future__ import annotations

import base64
import hashlib

from cryptography.fernet import Fernet

from app.config import get_settings
from app.exceptions import ConfigurationError

__all__ = ["decrypt_secret", "encrypt_secret"]


def _get_fernet() -> Fernet:
    settings = get_settings()
    raw_key = settings.dsn_encryption_key.get_secret_value()
    if not raw_key:
        if settings.environment != "development":
            raise ConfigurationError(
                f"DSN_ENCRYPTION_KEY must be set in {settings.environment}."
            )
        raw_key = f"dev-fallback-{settings.b2b2b_jwt_secret.get_secret_value()}"

    # Accept either a valid Fernet key directly or derive a 32-byte key via SHA-256
    try:
        return Fernet(raw_key.encode("utf-8"))
    except ValueError:
        derived = base64.urlsafe_b64encode(hashlib.sha256(raw_key.encode("utf-8")).digest())
        return Fernet(derived)


def encrypt_secret(plaintext: str) -> str:
    return _get_fernet().encrypt(plaintext.encode("utf-8")).decode("utf-8")


def decrypt_secret(ciphertext: str) -> str:
    return _get_fernet().decrypt(ciphertext.encode("utf-8")).decode("utf-8")
