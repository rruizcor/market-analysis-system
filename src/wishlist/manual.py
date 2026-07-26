"""Paste-and-CSV wishlist import.

The path that always works: no host to fetch, no markup to break, no account
to connect. Buyers paste one item per line, or upload the CSV that most stores
already export.

A pasted line may also be a marketplace listing link. Poshmark, Depop, Vinted
and eBay carry the product name in the URL slug, so the title is recovered by
parsing the string — see ``listing_urls``. Buyers can append their own
constraints after the link ("... size 6 under $50") and both are used.
"""
from __future__ import annotations

import csv
import io
from collections.abc import Sequence

from src.models.common import Money
from src.models.wishlist import WishlistItem, WishlistSourceType
from src.wishlist.listing_urls import find_url, parse_listing_url

# Accepted header spellings -> canonical field.
_HEADER_ALIASES: dict[str, str] = {
    "title": "title",
    "name": "title",
    "item": "title",
    "product": "title",
    "product name": "title",
    "description": "title",
    "price": "price",
    "list price": "price",
    "unit price": "price",
    "cost": "price",
    "quantity": "quantity",
    "qty": "quantity",
    "url": "url",
    "link": "url",
    "product url": "url",
}


def parse_line(line: str) -> WishlistItem | None:
    """Turn one pasted line into a raw wishlist item.

    A line may be free text, a marketplace link, or a link followed by the
    buyer's own constraints. When a link's slug yields a title, it is combined
    with any text the buyer typed alongside it.

    A link whose slug carries no title (Mercari's opaque ids) and that has no
    accompanying text is returned verbatim, so canonicalization rejects it and
    the importer reports it as skipped rather than importing a URL as a product.
    """
    stripped = line.strip()
    if not stripped:
        return None

    url = find_url(stripped)
    if url is None:
        return WishlistItem(raw_title=stripped, source=WishlistSourceType.MANUAL)

    parsed = parse_listing_url(url)
    remainder = stripped.replace(url, " ").strip(" \t-|,")
    pieces = [piece for piece in (parsed.title if parsed else None, remainder) if piece]
    raw_title = " ".join(pieces).strip() or stripped

    return WishlistItem(
        raw_title=raw_title,
        source=WishlistSourceType.MANUAL,
        source_url=url,
    )


def parse_pasted_text(text: str, *, max_items: int = 100) -> list[WishlistItem]:
    """One item per line. Blank lines and '#' comments are ignored."""
    items: list[WishlistItem] = []
    for line in text.splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        item = parse_line(stripped)
        if item is not None:
            items.append(item)
        if len(items) >= max_items:
            break
    return items


def _canonical_headers(fieldnames: Sequence[str] | None) -> dict[str, str]:
    """Map this file's headers onto canonical field names."""
    mapping: dict[str, str] = {}
    for name in fieldnames or []:
        key = (name or "").strip().lower()
        if key in _HEADER_ALIASES:
            mapping[name] = _HEADER_ALIASES[key]
    return mapping


def _to_money(raw: str | None) -> Money | None:
    if not raw:
        return None
    cleaned = raw.strip().lstrip("$").replace(",", "")
    try:
        value = float(cleaned)
    except ValueError:
        return None
    return Money.from_dollars(value) if value >= 0 else None


def parse_csv(content: str, *, max_items: int = 100) -> list[WishlistItem]:
    """Parse a CSV export. Requires a title-like column; others are optional."""
    reader = csv.DictReader(io.StringIO(content))
    headers = _canonical_headers(reader.fieldnames)
    if "title" not in headers.values():
        return []

    items: list[WishlistItem] = []
    for row in reader:
        if len(items) >= max_items:
            break
        values = {headers[key]: (row.get(key) or "").strip() for key in headers}
        title = values.get("title", "")
        if not title:
            continue

        quantity_raw = values.get("quantity", "")
        try:
            quantity = max(1, int(quantity_raw)) if quantity_raw else 1
        except ValueError:
            quantity = 1

        items.append(
            WishlistItem(
                raw_title=title,
                source=WishlistSourceType.CSV,
                source_url=values.get("url") or None,
                listed_price=_to_money(values.get("price")),
                quantity=quantity,
            )
        )
    return items
