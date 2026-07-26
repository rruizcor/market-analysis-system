"""FastAPI dependencies for authentication and role checks.

The current user is always resolved from the token *and then loaded from
storage*. Trusting the token's claims alone would keep a deleted or disabled
account working until its token expired.
"""
from __future__ import annotations

from typing import Annotated

from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from src.api.deps import get_user_repository
from src.auth.tokens import InvalidTokenError, decode_access_token
from src.models.users import User, UserRole

# auto_error=False so a missing header yields our own 401 with a WWW-Authenticate
# header, rather than FastAPI's bare 403.
_bearer = HTTPBearer(auto_error=False, description="JWT from /api/auth/login")

_UNAUTHENTICATED = HTTPException(
    status_code=status.HTTP_401_UNAUTHORIZED,
    detail="not authenticated",
    headers={"WWW-Authenticate": "Bearer"},
)


async def get_current_user(
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(_bearer)],
) -> User:
    """Resolve the caller, or raise 401."""
    if credentials is None or not credentials.credentials:
        raise _UNAUTHENTICATED

    try:
        payload = decode_access_token(credentials.credentials)
    except InvalidTokenError as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail=str(exc),
            headers={"WWW-Authenticate": "Bearer"},
        ) from exc

    user = await get_user_repository().get(payload.sub)
    if user is None or user.disabled:
        # Same message either way: whether an account exists is not public.
        raise _UNAUTHENTICATED
    return user


CurrentUser = Annotated[User, Depends(get_current_user)]


def require_role(role: UserRole) -> object:
    """Build a dependency that requires ``role``."""

    async def dependency(user: CurrentUser) -> User:
        if not user.has_role(role):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"this action requires the {role.value} role",
            )
        return user

    return Depends(dependency)


BuyerUser = Annotated[User, require_role(UserRole.BUYER)]
SellerUser = Annotated[User, require_role(UserRole.SELLER)]
