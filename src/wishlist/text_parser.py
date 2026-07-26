"""Turns messy human/wishlist text into a structured ``CanonicalItem``.

Buyers write things like "Lululemon Align leggings, size 6, black, under $60".
Everything the parser can pull out becomes a scored attribute; everything it
cannot stays in the keyword bag, so an unrecognized phrase widens the search
rather than breaking it.
"""
from __future__ import annotations

import re

from src.matching.normalize import (
    SIZE_CLAUSE_RE,
    extract_category,
    extract_color,
    extract_condition,
    extract_max_price,
    extract_size,
    looks_like_size,
    normalize_brand,
    strip_noise,
)
from src.models.common import Condition, Money
from src.models.wishlist import CanonicalItem, WishlistItem, WishlistSourceType
from src.wishlist.listing_urls import strip_urls

_BUDGET_CLAUSE_RE = re.compile(
    r"\b(?:under|below|max|up to|less than)\s*\$?\s*\d+(?:\.\d{1,2})?", re.IGNORECASE
)
_PRICE_RE = re.compile(r"\$\s*\d+(?:\.\d{1,2})?")
_PUNCT_GAP_RE = re.compile(r"\s*[,;|]\s*")
_WS_RE = re.compile(r"\s+")
_ALPHANUMERIC_RE = re.compile(r"[a-z0-9]", re.IGNORECASE)


def clean_title(text: str) -> str:
    """Strip URLs, size clauses, and budget clauses from a product description.

    Removing URLs here means a bare pasted link reduces to an empty title, which
    ``parse_item_text`` rejects — so a link whose slug carried no product name is
    reported as skipped instead of imported as a nonsense item.
    """
    without_urls = strip_urls(text)
    without_budget = _BUDGET_CLAUSE_RE.sub(" ", without_urls)
    without_price = _PRICE_RE.sub(" ", without_budget)
    without_size = _strip_size_clause(without_price)
    tidied = _PUNCT_GAP_RE.sub(" ", without_size)
    return _WS_RE.sub(" ", tidied).strip(" ,;|-")


def _strip_size_clause(text: str) -> str:
    """Remove "size X" only when X is really a size.

    "Plus Size Knit top" must keep its words: dropping "Size Knit" would leave
    a mangled title and lose the garment name entirely.
    """

    def replace(match: re.Match[str]) -> str:
        return " " if looks_like_size(match.group(1)) else match.group(0)

    return SIZE_CLAUSE_RE.sub(replace, text)


def parse_item_text(
    text: str,
    *,
    source: WishlistSourceType = WishlistSourceType.MANUAL,
    source_url: str | None = None,
    reference_price: Money | None = None,
    quantity: int = 1,
) -> CanonicalItem | None:
    """Parse one line of buyer text. Returns None when there is nothing usable."""
    if not text or not text.strip():
        return None

    title = clean_title(text)
    # A line of pure punctuation ("$$$", "---") is noise, not a product.
    if not title or not _ALPHANUMERIC_RE.search(title):
        return None

    brand = normalize_brand(text)
    size = extract_size(text)
    color = extract_color(text)
    category = extract_category(text)

    # An explicit condition phrase reads as the buyer's minimum acceptable grade.
    stated_condition = extract_condition(text)
    condition_floor = (
        stated_condition if stated_condition != Condition.UNKNOWN else Condition.FAIR
    )

    budget = extract_max_price(text)
    max_price = Money.from_dollars(budget) if budget is not None else None

    return CanonicalItem(
        title=title,
        keywords=strip_noise(title, brand=brand, size=size, color=color),
        brand=brand,
        category=category,
        size=size,
        color=color,
        condition_floor=condition_floor,
        max_price=max_price,
        reference_price=reference_price,
        quantity=max(1, quantity),
        source=source,
        source_url=source_url,
    )


def canonicalize(item: WishlistItem) -> CanonicalItem | None:
    """Convert a raw captured wishlist item into a canonical search intent.

    The source-site price becomes the reference price we measure savings
    against — that is the whole point of importing a wishlist rather than
    typing a query.
    """
    return parse_item_text(
        item.raw_title,
        source=item.source,
        source_url=item.source_url,
        reference_price=item.listed_price,
        quantity=item.quantity,
    )
