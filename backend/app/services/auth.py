"""Lightweight JWT authentication and Argon2 password hashing."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

import jwt
from pwdlib import PasswordHash

from backend.app.config import Settings, get_settings
from backend.app.models.enums import UserRole

_password_hasher = PasswordHash.recommended()


class AuthConfigError(RuntimeError):
    """Raised when JWT signing secrets are missing or unsafe."""


class InvalidTokenError(ValueError):
    """Raised when a bearer token is expired, malformed, or fails verification."""


def hash_password(plain_password: str) -> str:
    return _password_hasher.hash(plain_password)


def verify_password(plain_password: str, password_hash: str) -> bool:
    try:
        return _password_hasher.verify(plain_password, password_hash)
    except Exception:
        return False


def _require_jwt_secret(settings: Settings) -> str:
    secret = settings.jwt_secret_key.strip()
    if not secret or secret == "CHANGE_ME_LOCAL_ONLY":
        raise AuthConfigError("JWT_SECRET_KEY must be configured with a non-default secret.")
    return secret


def create_access_token(
    *,
    user_id: uuid.UUID,
    email: str,
    role: UserRole,
    settings: Settings | None = None,
) -> tuple[str, int]:
    """Create a signed JWT access token and return `(token, expires_in_seconds)`."""
    cfg = settings or get_settings()
    secret = _require_jwt_secret(cfg)
    expires_delta = timedelta(minutes=cfg.jwt_expire_minutes)
    now = datetime.now(UTC)
    payload: dict[str, Any] = {
        "sub": str(user_id),
        "email": email,
        "role": role.value,
        "iat": int(now.timestamp()),
        "exp": int((now + expires_delta).timestamp()),
    }
    token = jwt.encode(payload, secret, algorithm=cfg.jwt_algorithm)
    return token, int(expires_delta.total_seconds())


def decode_access_token(token: str, *, settings: Settings | None = None) -> dict[str, Any]:
    cfg = settings or get_settings()
    secret = _require_jwt_secret(cfg)
    try:
        payload = jwt.decode(token, secret, algorithms=[cfg.jwt_algorithm])
    except jwt.PyJWTError as exc:
        raise InvalidTokenError("Invalid or expired access token.") from exc
    if "sub" not in payload or "role" not in payload:
        raise InvalidTokenError("Access token is missing required claims.")
    return payload
