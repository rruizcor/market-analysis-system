"""User accounts and roles.

``User`` carries no secret and is safe to serialize into a response.
``UserAccount`` pairs it with the password hash and must never leave the
service layer — keeping them as separate types makes leaking the hash a type
error rather than a code-review question.
"""
from __future__ import annotations

import uuid
from datetime import UTC, datetime
from enum import StrEnum

from pydantic import BaseModel, EmailStr, Field, field_validator


class UserRole(StrEnum):
    """What a user is allowed to do.

    A person can hold both roles: reselling and buying are the same people in
    secondhand clothing, so roles are a set rather than a single value.
    """

    BUYER = "buyer"
    SELLER = "seller"


class User(BaseModel):
    """A user, without credentials. Safe to return from the API."""

    id: str = Field(default_factory=lambda: str(uuid.uuid4()))
    email: EmailStr
    display_name: str = Field(min_length=1, max_length=128)
    roles: list[UserRole] = Field(default_factory=lambda: [UserRole.BUYER])
    created_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
    disabled: bool = False

    @field_validator("email")
    @classmethod
    def _normalize_email(cls, value: str) -> str:
        """Emails are case-insensitive identifiers; store one canonical form."""
        return value.strip().lower()

    @field_validator("roles")
    @classmethod
    def _require_a_role(cls, value: list[UserRole]) -> list[UserRole]:
        if not value:
            raise ValueError("a user needs at least one role")
        # Deduplicate while keeping a stable order.
        return sorted(set(value))

    def has_role(self, role: UserRole) -> bool:
        return role in self.roles


class UserAccount(BaseModel):
    """A user together with their password hash. Never serialize this."""

    user: User
    password_hash: str
