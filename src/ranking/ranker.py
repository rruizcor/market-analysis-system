"""Turns matched listings into a buy-order.

Ranking blends three things the buyer actually cares about: how well the item
matches, what it costs all-in, and whether the seller can be trusted. Price is
scored *relative to the cheapest option found* — being cheapest is what
matters, not the absolute number.

The price score is a ratio (``cheapest / cost``), not a min-max normalization.
Min-max is tempting but wrong here: with a handful of candidates it forces the
most expensive one to exactly 0.0, so a $10 gap between two listings swings the
price term across its entire range and drowns out the match score. A ratio
keeps the penalty proportional to the actual price difference, which is what
makes an exact-brand, right-size match beat a cheaper near-miss.

Filtering (match floor, budget cap, condition) happens upstream in the
sourcing service; the ranker ranks whatever it is given.
"""
from __future__ import annotations

from src.models.common import Money
from src.models.results import MatchResult, RankedListing
from src.models.wishlist import CanonicalItem

NEUTRAL_SELLER_SCORE = 0.5


class Ranker:
    """Scores and orders matched listings for a single canonical item."""

    def __init__(
        self,
        *,
        weight_match: float = 0.50,
        weight_price: float = 0.35,
        weight_seller: float = 0.15,
    ) -> None:
        total = weight_match + weight_price + weight_seller
        if total <= 0:
            raise ValueError("ranking weights must sum to a positive value")
        # Normalize so weights are interpretable regardless of how they're set.
        self.weight_match = weight_match / total
        self.weight_price = weight_price / total
        self.weight_seller = weight_seller / total

    def rank(self, item: CanonicalItem, matches: list[MatchResult]) -> list[RankedListing]:
        if not matches:
            return []

        cheapest = min(match.listing.landed_cost.amount_cents for match in matches)

        ranked: list[RankedListing] = []
        for match in matches:
            listing = match.listing
            landed = listing.landed_cost
            price_score = self._price_score(landed.amount_cents, cheapest)
            seller_score = (
                listing.seller.trust_score if listing.seller else NEUTRAL_SELLER_SCORE
            )

            rank_score = (
                self.weight_match * match.score
                + self.weight_price * price_score
                + self.weight_seller * seller_score
            )

            ranked.append(
                RankedListing(
                    listing=listing,
                    match_score=match.score,
                    price_score=round(price_score, 4),
                    seller_score=round(seller_score, 4),
                    rank_score=round(max(0.0, min(1.0, rank_score)), 4),
                    landed_cost=landed,
                    savings_vs_reference=self._savings(item, landed),
                    reasons=list(match.reasons),
                )
            )

        ranked.sort(
            key=lambda entry: (-entry.rank_score, entry.landed_cost.amount_cents, entry.listing.key)
        )

        if ranked:
            best = ranked[0]
            best.reasons.insert(0, f"best overall of {len(ranked)} candidates")
        cheapest_entry = min(ranked, key=lambda entry: entry.landed_cost.amount_cents)
        cheapest_entry.reasons.append(f"lowest landed cost ({cheapest_entry.landed_cost})")

        return ranked

    @staticmethod
    def _price_score(cost: int, cheapest: int) -> float:
        """Ratio score: 1.0 at the cheapest option, 0.5 at twice its price."""
        if cost <= 0:
            return 1.0
        return min(1.0, cheapest / cost)

    @staticmethod
    def _savings(item: CanonicalItem, landed: Money) -> Money | None:
        """Savings against the buyer's reference (source-site) price, if known."""
        reference = item.reference_price
        if reference is None or reference.currency != landed.currency:
            return None
        if landed >= reference:
            return None
        return reference - landed
