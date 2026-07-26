"""String similarity primitives used by the matcher.

Implemented on the standard library so matching stays dependency-free and
behaves identically in every environment.
"""
from __future__ import annotations

from difflib import SequenceMatcher

from src.matching.normalize import normalize_text, tokenize


def jaccard(left: set[str], right: set[str]) -> float:
    """Overlap of two token sets, 0..1."""
    if not left or not right:
        return 0.0
    intersection = len(left & right)
    union = len(left | right)
    return intersection / union if union else 0.0


def coverage(query: set[str], candidate: set[str]) -> float:
    """Share of the buyer's tokens present in the listing, 0..1.

    Asymmetric on purpose: a verbose listing title that contains everything the
    buyer asked for is a good match, even though Jaccard would penalize it for
    the extra words.
    """
    if not query:
        return 0.0
    return len(query & candidate) / len(query)


def sequence_ratio(left: str, right: str) -> float:
    """Character-level similarity, which catches typos and word-order shifts."""
    if not left or not right:
        return 0.0
    return SequenceMatcher(None, normalize_text(left), normalize_text(right)).ratio()


def title_similarity(query_title: str, listing_title: str) -> float:
    """Blended title score weighted toward covering the buyer's own words."""
    query_tokens = set(tokenize(query_title))
    listing_tokens = set(tokenize(listing_title))

    token_coverage = coverage(query_tokens, listing_tokens)
    token_overlap = jaccard(query_tokens, listing_tokens)
    characters = sequence_ratio(query_title, listing_title)

    return round(0.55 * token_coverage + 0.25 * token_overlap + 0.20 * characters, 4)
