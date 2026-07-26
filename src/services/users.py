"""User storage.

Mirrors the offer repository: one async interface, an in-memory implementation
for tests and local runs, and a SQL implementation for real deployments. The
same contract suite runs against both.
"""
from __future__ import annotations

from abc import ABC, abstractmethod

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from src.database.mappers import account_to_row, row_to_account
from src.database.models import UserRow
from src.database.session import SessionFactory
from src.models.users import User, UserAccount


class EmailAlreadyRegisteredError(Exception):
    """Registration hit an existing account."""

    def __init__(self, email: str) -> None:
        self.email = email
        super().__init__(f"email already registered: {email}")


class UserRepository(ABC):
    """Persistence contract for user accounts."""

    @abstractmethod
    async def add(self, account: UserAccount) -> User:
        """Store a new account. Raises EmailAlreadyRegisteredError on conflict."""

    @abstractmethod
    async def get(self, user_id: str) -> User | None: ...

    @abstractmethod
    async def get_account_by_email(self, email: str) -> UserAccount | None:
        """Fetch an account *with* its hash. Only the login path may use this."""


def _normalize(email: str) -> str:
    return email.strip().lower()


class InMemoryUserRepository(UserRepository):
    """Process-local store. Not durable."""

    def __init__(self) -> None:
        self._by_id: dict[str, UserAccount] = {}
        self._by_email: dict[str, str] = {}

    async def add(self, account: UserAccount) -> User:
        email = _normalize(account.user.email)
        if email in self._by_email:
            raise EmailAlreadyRegisteredError(email)
        self._by_id[account.user.id] = account
        self._by_email[email] = account.user.id
        return account.user

    async def get(self, user_id: str) -> User | None:
        account = self._by_id.get(user_id)
        return account.user if account else None

    async def get_account_by_email(self, email: str) -> UserAccount | None:
        user_id = self._by_email.get(_normalize(email))
        return self._by_id.get(user_id) if user_id else None

    def clear(self) -> None:
        self._by_id.clear()
        self._by_email.clear()


class SqlUserRepository(UserRepository):
    """SQLAlchemy-backed store."""

    def __init__(self, session_factory: SessionFactory) -> None:
        self._session_factory = session_factory

    async def add(self, account: UserAccount) -> User:
        try:
            async with self._session_factory() as session, session.begin():
                session.add(account_to_row(account))
        except IntegrityError as exc:
            # The unique index on email is the authority, not a prior SELECT —
            # checking first would race two concurrent registrations.
            raise EmailAlreadyRegisteredError(account.user.email) from exc
        return account.user

    async def get(self, user_id: str) -> User | None:
        async with self._session_factory() as session:
            row = await session.get(UserRow, user_id)
            return row_to_account(row).user if row is not None else None

    async def get_account_by_email(self, email: str) -> UserAccount | None:
        async with self._session_factory() as session:
            result = await session.execute(
                select(UserRow).where(UserRow.email == _normalize(email))
            )
            row = result.scalar_one_or_none()
            return row_to_account(row) if row is not None else None
