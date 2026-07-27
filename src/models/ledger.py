"""A double-entry ledger for every movement of money.

Why double entry rather than a status column and a few amounts: money that
moves needs to be *reconstructable*. Any balance in this system is derived by
replaying entries, never stored and mutated, so a wrong balance is always
traceable to the entry that caused it.

Every transaction posts a balanced set of entries — debits equal credits — and
``LedgerTransaction`` refuses to exist otherwise. That invariant is what makes
"did we lose a cent" a question the tests can answer.

Convention: a **debit** moves value *into* an account, a **credit** moves value
*out of* it. Capturing a payment debits escrow and credits the buyer; releasing
it debits the platform and the seller and credits escrow back to zero.
"""
from __future__ import annotations

import uuid
from datetime import UTC, datetime
from enum import StrEnum

from pydantic import BaseModel, Field, model_validator

from src.models.common import Money


class LedgerAccount(StrEnum):
    """Where value sits at each point in an order's life."""

    BUYER = "buyer"
    ESCROW = "escrow"
    PLATFORM = "platform"
    SELLER = "seller"


class EntryDirection(StrEnum):
    DEBIT = "debit"
    CREDIT = "credit"


class LedgerEntryKind(StrEnum):
    """What the movement was for. Reporting reads this; logic does not."""

    CAPTURE = "capture"
    RELEASE_PAYOUT = "release_payout"
    RELEASE_FEE = "release_fee"
    REFUND = "refund"


class LedgerEntry(BaseModel):
    """One side of one movement. Immutable once written."""

    model_config = {"frozen": True}

    id: str = Field(default_factory=lambda: str(uuid.uuid4()))
    transaction_id: str
    order_id: str
    account: LedgerAccount
    direction: EntryDirection
    amount: Money
    kind: LedgerEntryKind
    occurred_at: datetime = Field(default_factory=lambda: datetime.now(UTC))

    @property
    def signed_cents(self) -> int:
        """Positive into the account, negative out of it."""
        return (
            self.amount.amount_cents
            if self.direction == EntryDirection.DEBIT
            else -self.amount.amount_cents
        )


class LedgerTransaction(BaseModel):
    """A balanced group of entries, posted together or not at all."""

    id: str = Field(default_factory=lambda: str(uuid.uuid4()))
    order_id: str
    kind: LedgerEntryKind
    entries: list[LedgerEntry] = Field(min_length=2)
    occurred_at: datetime = Field(default_factory=lambda: datetime.now(UTC))

    @model_validator(mode="after")
    def _must_balance(self) -> LedgerTransaction:
        """Debits must equal credits. An unbalanced transaction is a bug."""
        debits = sum(
            entry.amount.amount_cents
            for entry in self.entries
            if entry.direction == EntryDirection.DEBIT
        )
        credits = sum(
            entry.amount.amount_cents
            for entry in self.entries
            if entry.direction == EntryDirection.CREDIT
        )
        if debits != credits:
            raise ValueError(
                f"unbalanced ledger transaction: debits {debits} != credits {credits}"
            )

        currencies = {entry.amount.currency for entry in self.entries}
        if len(currencies) > 1:
            raise ValueError(f"mixed currencies in one transaction: {sorted(currencies)}")
        return self


def balance_of(account: LedgerAccount, entries: list[LedgerEntry]) -> int:
    """Net cents held by ``account``, derived by replaying entries."""
    return sum(entry.signed_cents for entry in entries if entry.account == account)
