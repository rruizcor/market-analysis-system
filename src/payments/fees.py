"""Platform fee arithmetic.

One rule governs this whole module: **the split must be exact**. The fee and
the seller's payout have to add back up to the captured amount, to the cent,
for every possible input. Computing them independently — say, fee = 8% and
payout = 92% — loses or invents money whenever the rounding falls badly, and
that discrepancy lands in a ledger that will not balance.

So the fee is rounded once, and the payout is whatever is left.
"""
from __future__ import annotations

from decimal import ROUND_HALF_UP, Decimal

from pydantic import BaseModel

from src.models.common import Money

BASIS_POINTS = Decimal(10_000)


class FeeSplit(BaseModel):
    """How a captured amount divides between the platform and the seller."""

    total: Money
    platform_fee: Money
    seller_payout: Money

    def is_balanced(self) -> bool:
        """The split must reconstruct the total exactly."""
        return (
            self.platform_fee.amount_cents + self.seller_payout.amount_cents
            == self.total.amount_cents
        )


def split_fee(total: Money, fee_basis_points: int) -> FeeSplit:
    """Divide ``total`` into a platform fee and a seller payout.

    ``fee_basis_points`` is hundredths of a percent: 850 means 8.5%.

    The fee is rounded half-up to the cent and then *subtracted* from the
    total, so the two parts always reconstruct it. A fee that would exceed the
    total is clamped, which only matters for amounts small enough that the
    rounding could otherwise overshoot.
    """
    if fee_basis_points < 0:
        raise ValueError("fee basis points must not be negative")
    if fee_basis_points > BASIS_POINTS:
        raise ValueError("fee basis points must not exceed 100%")

    raw = (Decimal(total.amount_cents) * Decimal(fee_basis_points)) / BASIS_POINTS
    fee_cents = int(raw.quantize(Decimal(1), rounding=ROUND_HALF_UP))
    fee_cents = min(fee_cents, total.amount_cents)

    return FeeSplit(
        total=total,
        platform_fee=Money(amount_cents=fee_cents, currency=total.currency),
        seller_payout=Money(
            amount_cents=total.amount_cents - fee_cents, currency=total.currency
        ),
    )
