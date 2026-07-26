"""JWT issuing and verification."""
from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta

import jwt
from pydantic import BaseModel, Field

from config.settings import Settings, get_settings
from src.core.errors import RewearError
from src.models.users import User, UserRole

# RFC 7518 §3.2 requires an HMAC key at least as long as the hash output.
MIN_SECRET_BYTES = 32


class InvalidTokenError(RewearError):
    """A token was missing, malformed, expired, or wrongly signed."""


class TokenPayload(BaseModel):
    """The claims we put in, and expect back out."""

    sub: str = Field(description="User id")
    roles: list[UserRole] = Field(default_factory=list)
    exp: datetime
    iat: datetime
    jti: str


def create_access_token(
    user: User,
    settings: Settings | None = None,
    *,
    expires_in: timedelta | None = None,
) -> str:
    """Issue a signed access token for ``user``."""
    resolved = settings or get_settings()
    now = datetime.now(UTC)
    lifetime = expires_in or timedelta(minutes=resolved.access_token_expire_minutes)
    claims = {
        "sub": user.id,
        "roles": [role.value for role in user.roles],
        "iat": now,
        "exp": now + lifetime,
        # A unique id per token, so individual tokens can be revoked later.
        "jti": str(uuid.uuid4()),
    }
    return jwt.encode(claims, resolved.jwt_secret_key, algorithm=resolved.jwt_algorithm)


def decode_access_token(token: str, settings: Settings | None = None) -> TokenPayload:
    """Verify and decode a token, or raise ``InvalidTokenError``.

    The algorithm is pinned to the configured one. Accepting whatever the token
    header claims would allow an attacker to present ``alg: none``.
    """
    resolved = settings or get_settings()
    try:
        claims = jwt.decode(
            token,
            resolved.jwt_secret_key,
            algorithms=[resolved.jwt_algorithm],
            options={"require": ["exp", "iat", "sub"]},
        )
    except jwt.ExpiredSignatureError as exc:
        raise InvalidTokenError("token has expired") from exc
    except jwt.InvalidTokenError as exc:
        raise InvalidTokenError("token is not valid") from exc

    try:
        return TokenPayload.model_validate(claims)
    except ValueError as exc:
        raise InvalidTokenError("token claims are malformed") from exc
