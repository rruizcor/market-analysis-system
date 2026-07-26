"""Paste-and-CSV wishlist import.

The path that always works: no host to fetch, no markup to break, no account
to connect. Buyers paste one item per line, or upload the CSV that most stores
already export.
"""
from __future__ import annotations

import csv
import io
from collections.abc import Sequence

from src.models.common import Money
from src.models.wishlist import WishlistItem, WishlistSourceType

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


def parse_pasted_text(text: str, *, max_items: int = 100) -> list[WishlistItem]:
    """One item per line. Blank lines and '#' comments are ignored."""
    items: list[WishlistItem] = []
    for line in text.splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        items.append(WishlistItem(raw_title=stripped, source=WishlistSourceType.MANUAL))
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
