"""Shared domain primitives: money, condition grades, and seller references."""
from __future__ import annotations

from decimal import ROUND_HALF_UP, Decimal
from enum import StrEnum

from pydantic import BaseModel, ConfigDict, Field, field_validator

_CENTS = Decimal("0.01")


class Money(BaseModel):
    """An exact monetary amount held in minor units to avoid float drift."""

    model_config = ConfigDict(frozen=True)

    amount_cents: int = Field(ge=0, description="Amount in minor units (cents)")
    currency: str = Field(default="USD", min_length=3, max_length=3)

    @field_validator("currency")
    @classmethod
    def _normalize_currency(cls, value: str) -> str:
        return value.upper()

    @classmethod
    def from_dollars(cls, amount: float | int | str | Decimal, currency: str = "USD") -> Money:
        """Build from a major-unit amount, rounding half-up to the cent."""
        quantized = Decimal(str(amount)).quantize(_CENTS, rounding=ROUND_HALF_UP)
        return cls(amount_cents=int(quantized * 100), currency=currency)

    @classmethod
    def zero(cls, currency: str = "USD") -> Money:
        return cls(amount_cents=0, currency=currency)

    @property
    def dollars(self) -> Decimal:
        """The amount in major units, exact to the cent."""
        return (Decimal(self.amount_cents) / 100).quantize(_CENTS)

    def _assert_same_currency(self, other: Money) -> None:
        if self.currency != other.currency:
            raise ValueError(f"currency mismatch: {self.currency} vs {other.currency}")

    def __add__(self, other: Money) -> Money:
        self._assert_same_currency(other)
        return Money(amount_cents=self.amount_cents + other.amount_cents, currency=self.currency)

    def __sub__(self, other: Money) -> Money:
        """Subtract, clamping at zero — amounts are non-negative by construction."""
        self._assert_same_currency(other)
        return Money(
            amount_cents=max(0, self.amount_cents - other.amount_cents),
            currency=self.currency,
        )

    def __lt__(self, other: Money) -> bool:
        self._assert_same_currency(other)
        return self.amount_cents < other.amount_cents

    def __le__(self, other: Money) -> bool:
        self._assert_same_currency(other)
        return self.amount_cents <= other.amount_cents

    def __gt__(self, other: Money) -> bool:
        return other < self

    def __ge__(self, other: Money) -> bool:
        return other <= self

    def __str__(self) -> str:
        return f"{self.currency} {self.dollars}"


class Condition(StrEnum):
    """Item condition grades, shared across marketplaces."""

    NEW_WITH_TAGS = "new_with_tags"
    NEW_WITHOUT_TAGS = "new_without_tags"
    EXCELLENT = "excellent"
    GOOD = "good"
    FAIR = "fair"
    POOR = "poor"
    UNKNOWN = "unknown"


# Higher is better. UNKNOWN sits mid-scale so unlabeled listings are neither
# promoted nor silently filtered out by a condition floor.
_CONDITION_RANK: dict[Condition, int] = {
    Condition.NEW_WITH_TAGS: 5,
    Condition.NEW_WITHOUT_TAGS: 4,
    Condition.EXCELLENT: 3,
    Condition.GOOD: 2,
    Condition.UNKNOWN: 2,
    Condition.FAIR: 1,
    Condition.POOR: 0,
}


def condition_rank(condition: Condition) -> int:
    """Ordinal quality rank for a condition grade."""
    return _CONDITION_RANK[condition]


def meets_condition_floor(actual: Condition, floor: Condition) -> bool:
    """True when ``actual`` is at least as good as the buyer's ``floor``."""
    return condition_rank(actual) >= condition_rank(floor)


class SellerRef(BaseModel):
    """A seller on some platform, as far as we can observe them."""

    id: str
    display_name: str
    platform: str
    rating: float | None = Field(default=None, ge=0, le=5)
    sales_count: int | None = Field(default=None, ge=0)
    verified: bool = False

    @property
    def trust_score(self) -> float:
        """A 0..1 confidence score used as one ranking input.

        Unrated sellers land at a neutral 0.5 rather than at zero, so a brand
        new seller is not buried beneath a mediocre established one.
        """
        if self.rating is None and self.sales_count is None:
            return 0.6 if self.verified else 0.5

        rating_component = (self.rating / 5.0) if self.rating is not None else 0.6
        volume_component = min(self.sales_count or 0, 200) / 200
        score = 0.75 * rating_component + 0.25 * volume_component
        if self.verified:
            score += 0.05
        return round(max(0.0, min(1.0, score)), 4)
