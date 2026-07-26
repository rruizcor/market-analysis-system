"""Scores how well a marketplace listing satisfies a buyer's canonical item.

Scoring model
-------------
Each attribute contributes a 0..1 signal. Only *applicable* signals count
toward the weighted average: if the buyer never specified a color, color is
not scored at all rather than scored as zero. Attributes the buyer asked for
but the listing does not state score a neutral 0.5 — unstated is uncertain,
not wrong.

Two gates then apply multiplicatively. A confirmed size mismatch is close to
fatal (the wrong size is unwearable). A confirmed brand mismatch is only a
haircut, because buyers explicitly asked for "these or similar products" and a
comparable garment from another label is still a useful result.
"""
from __future__ import annotations

from dataclasses import dataclass

from src.matching.normalize import (
    extract_category,
    extract_color,
    extract_condition,
    extract_size,
    normalize_brand,
    normalize_color,
    normalize_size,
)
from src.matching.similarity import title_similarity
from src.models.common import Condition, meets_condition_floor
from src.models.listing import Listing
from src.models.results import MatchResult, MatchSignals
from src.models.wishlist import CanonicalItem

# Relative importance of each attribute when all are known.
WEIGHT_TITLE = 0.45
WEIGHT_BRAND = 0.20
WEIGHT_CATEGORY = 0.15
WEIGHT_SIZE = 0.12
WEIGHT_COLOR = 0.08

# Multiplicative penalties for confirmed contradictions.
SIZE_MISMATCH_PENALTY = 0.25
BRAND_MISMATCH_PENALTY = 0.55

# Score used when the buyer specified an attribute the listing leaves blank.
UNSTATED = 0.5


@dataclass(frozen=True)
class _Signal:
    weight: float
    value: float


class ListingAttributes:
    """Attributes resolved from a listing's structured fields, then its title.

    Marketplace listings are inconsistent about which fields they populate, so
    every attribute falls back to parsing the title.
    """

    def __init__(self, listing: Listing) -> None:
        self.brand = normalize_brand(listing.brand) or normalize_brand(listing.title)
        self.size = normalize_size(listing.size) or extract_size(listing.title)
        self.color = normalize_color(listing.color) or extract_color(listing.title)
        self.category = (
            extract_category(listing.category) if listing.category else None
        ) or extract_category(listing.title)
        self.condition = (
            listing.condition
            if listing.condition != Condition.UNKNOWN
            else extract_condition(listing.title)
        )


class ItemMatcher:
    """Scores listings against a canonical item."""

    def match(self, item: CanonicalItem, listing: Listing) -> MatchResult:
        attrs = ListingAttributes(listing)
        reasons: list[str] = []

        title_score = title_similarity(item.title, listing.title)
        signals: list[_Signal] = [_Signal(WEIGHT_TITLE, title_score)]

        brand_score = self._attribute_score(item.brand, attrs.brand)
        if item.brand:
            signals.append(_Signal(WEIGHT_BRAND, brand_score))
            if attrs.brand == item.brand:
                reasons.append(f"brand matches ({item.brand})")
            elif attrs.brand:
                reasons.append(f"different brand ({attrs.brand}, wanted {item.brand})")

        category_score = self._attribute_score(item.category, attrs.category)
        if item.category:
            signals.append(_Signal(WEIGHT_CATEGORY, category_score))
            if attrs.category and attrs.category != item.category:
                reasons.append(f"different category ({attrs.category})")

        size_score = self._attribute_score(item.size, attrs.size)
        if item.size:
            signals.append(_Signal(WEIGHT_SIZE, size_score))
            if attrs.size == item.size:
                reasons.append(f"size {item.size} available")
            elif attrs.size:
                reasons.append(f"size mismatch ({attrs.size}, wanted {item.size})")
            else:
                reasons.append("size not stated by seller")

        color_score = self._attribute_score(item.color, attrs.color)
        if item.color:
            signals.append(_Signal(WEIGHT_COLOR, color_score))
            if attrs.color and attrs.color != item.color:
                reasons.append(f"different color ({attrs.color})")

        total_weight = sum(signal.weight for signal in signals)
        score = (
            sum(signal.weight * signal.value for signal in signals) / total_weight
            if total_weight
            else 0.0
        )

        # Gates: confirmed contradictions, not merely missing data.
        if item.size and attrs.size and attrs.size != item.size:
            score *= SIZE_MISMATCH_PENALTY
        if item.brand and attrs.brand and attrs.brand != item.brand:
            score *= BRAND_MISMATCH_PENALTY

        condition_ok = meets_condition_floor(attrs.condition, item.condition_floor)
        if not condition_ok:
            reasons.append(
                f"condition {attrs.condition.value} below floor {item.condition_floor.value}"
            )

        return MatchResult(
            item_id=item.id,
            listing=listing,
            score=round(max(0.0, min(1.0, score)), 4),
            signals=MatchSignals(
                title_similarity=title_score,
                brand_match=brand_score,
                size_match=size_score,
                color_match=color_score,
                category_match=category_score,
                condition_ok=condition_ok,
            ),
            reasons=reasons,
        )

    @staticmethod
    def _attribute_score(wanted: str | None, found: str | None) -> float:
        """Score one attribute: 1.0 match, 0.0 contradiction, 0.5 unstated."""
        if not wanted:
            return 1.0
        if not found:
            return UNSTATED
        return 1.0 if wanted == found else 0.0
