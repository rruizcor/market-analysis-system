"""Registration, login, and identity."""
from __future__ import annotations

import asyncio

from fastapi import APIRouter, HTTPException, status

from src.api.deps import get_user_repository
from src.api.schemas import LoginRequest, RegisterRequest, TokenResponse
from src.auth.dependencies import CurrentUser
from src.auth.passwords import hash_password, verify_password
from src.auth.tokens import create_access_token
from src.models.users import User, UserAccount
from src.services.users import EmailAlreadyRegisteredError

router = APIRouter(prefix="/api/auth", tags=["auth"])

_INVALID_CREDENTIALS = HTTPException(
    status_code=status.HTTP_401_UNAUTHORIZED,
    detail="incorrect email or password",
    headers={"WWW-Authenticate": "Bearer"},
)

# A throwaway hash, verified against when no account matches, so a failed login
# takes the same time whether or not the email exists.
_DUMMY_HASH = hash_password("timing-equalizer")


@router.post("/register", response_model=TokenResponse, status_code=status.HTTP_201_CREATED)
async def register(payload: RegisterRequest) -> TokenResponse:
    """Create an account and return a token for it."""
    account = UserAccount(
        user=User(
            email=payload.email,
            display_name=payload.display_name,
            roles=payload.roles,
        ),
        password_hash=hash_password(payload.password),
    )
    try:
        user = await get_user_repository().add(account)
    except EmailAlreadyRegisteredError as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT, detail="email already registered"
        ) from exc

    return TokenResponse(access_token=create_access_token(user), user=user)


@router.post("/login", response_model=TokenResponse)
async def login(payload: LoginRequest) -> TokenResponse:
    """Exchange credentials for an access token."""
    account = await get_user_repository().get_account_by_email(payload.email)

    # Always verify something, so response time does not reveal whether the
    # email is registered.
    stored_hash = account.password_hash if account else _DUMMY_HASH
    correct = await asyncio.to_thread(verify_password, payload.password, stored_hash)

    if account is None or not correct or account.user.disabled:
        raise _INVALID_CREDENTIALS

    return TokenResponse(
        access_token=create_access_token(account.user), user=account.user
    )


@router.get("/me", response_model=User)
async def me(user: CurrentUser) -> User:
    """The authenticated caller."""
    return user
