"""Recovers a product title from a marketplace listing URL — without fetching it.

Most resale platforms put the product name straight into the URL slug:

    poshmark.com/listing/Lululemon-Align-Leggings-Black-Size-6-<id>
                         ^------------- the title is right here -------^

So a buyer pasting a link they are already looking at gives us everything an
export would, using pure string parsing. No HTTP request is made, nothing is
crawled, and no platform's terms of service are implicated.

The extraction is deliberately **generic** rather than a per-platform regex.
Hardcoding each marketplace's URL scheme means being wrong whenever one of them
changes it; a slug heuristic works across Poshmark, Depop, Vinted, eBay and
anything else shaped the same way. Platform detection below is only used to
label results, never to decide whether parsing succeeds.

When a URL carries no title — Mercari uses opaque ids like /us/item/m12345678 —
this returns ``title=None`` and the caller falls back to whatever text the
buyer typed alongside the link.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from urllib.parse import unquote, urlparse

# Trailing punctuation that commonly rides along when a URL is pasted mid-sentence.
_URL_RE = re.compile(r"https?://[^\s<>\"']+", re.IGNORECASE)
_TRAILING_PUNCT = ".,;:!?)]}'\"“”’"

# Path segments that name a route rather than a product.
_ROUTE_WORDS: frozenset[str] = frozenset(
    {
        "listing",
        "listings",
        "product",
        "products",
        "item",
        "items",
        "itm",
        "dp",
        "gp",
        "shop",
        "p",
        "us",
        "en",
        "gb",
        "uk",
        "ca",
        "au",
        "www",
    }
)

# Host suffix -> platform label. Used for reporting only.
_PLATFORMS: dict[str, str] = {
    "poshmark.com": "poshmark",
    "mercari.com": "mercari",
    "depop.com": "depop",
    "vinted.com": "vinted",
    "vinted.co.uk": "vinted",
    "thredup.com": "thredup",
    "ebay.com": "ebay",
    "grailed.com": "grailed",
    "therealreal.com": "therealreal",
    "vestiairecollective.com": "vestiaire",
}


@dataclass(frozen=True)
class ListingUrl:
    """A pasted marketplace link, and the title recovered from its slug."""

    url: str
    platform: str | None
    title: str | None

    @property
    def has_title(self) -> bool:
        return bool(self.title)


def find_url(text: str) -> str | None:
    """Return the first http(s) URL in ``text``, trimmed of trailing punctuation."""
    match = _URL_RE.search(text)
    if not match:
        return None
    return match.group(0).rstrip(_TRAILING_PUNCT) or None


def strip_urls(text: str) -> str:
    """Remove every URL from ``text``.

    A raw URL is not a product description: its tokens ("https", "com", the
    host) would otherwise pollute the keyword bag and the title similarity.
    """
    return _URL_RE.sub(" ", text)


def detect_platform(url: str) -> str | None:
    """Label the marketplace a URL belongs to, if we recognize it."""
    host = (urlparse(url).hostname or "").lower()
    if not host:
        return None
    for suffix, platform in _PLATFORMS.items():
        if host == suffix or host.endswith(f".{suffix}"):
            return platform
    return None


def _is_id_token(token: str) -> bool:
    """True for tokens that are identifiers rather than words.

    Short numbers are deliberately kept: "Size-6" and "25-Inch" are part of the
    product name, while a 12-digit eBay id or a 24-character hex id is not.
    """
    lowered = token.lower()
    if lowered.isdigit():
        return len(lowered) >= 5
    if re.fullmatch(r"[0-9a-f]{12,}", lowered):
        return True
    # Mercari-style "m12345678".
    return bool(re.fullmatch(r"[a-z]\d{6,}", lowered))


def _title_from_segment(segment: str) -> str | None:
    """Turn one path segment into a product title, or None if it isn't one."""
    tokens = [token for token in re.split(r"[-_+]", unquote(segment)) if token]

    # Identifiers cling to either end: Poshmark appends one, Vinted prepends one.
    while tokens and _is_id_token(tokens[-1]):
        tokens.pop()
    while tokens and _is_id_token(tokens[0]):
        tokens.pop(0)

    if len(tokens) < 2:
        return None

    # Require real words, so "us item" or "123 456" never reads as a title.
    worded = [token for token in tokens if any(char.isalpha() for char in token)]
    if len(worded) < 2:
        return None

    return " ".join(tokens)


def title_from_url(url: str) -> str | None:
    """Recover a product title from a URL's path, searching last segment first."""
    path = urlparse(url).path
    segments = [segment for segment in path.split("/") if segment]

    for segment in reversed(segments):
        if segment.lower() in _ROUTE_WORDS:
            continue
        title = _title_from_segment(segment)
        if title:
            return title
    return None


def parse_listing_url(url: str) -> ListingUrl | None:
    """Parse a pasted marketplace link. Returns None if it isn't an http(s) URL."""
    parsed = urlparse(url)
    if parsed.scheme not in {"http", "https"} or not parsed.hostname:
        return None
    return ListingUrl(
        url=url,
        platform=detect_platform(url),
        title=title_from_url(url),
    )
