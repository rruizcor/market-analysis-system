"""Text normalization for apparel titles and attributes.

Every function here is pure and deterministic — matching quality is only
debuggable if normalization is.
"""
from __future__ import annotations

import re
import unicodedata

from src.matching.vocab import (
    ALPHA_SIZES,
    BRAND_ALIASES,
    CATEGORY_KEYWORDS,
    COLOR_ALIASES,
    COLORS,
    CONDITION_KEYWORDS,
    STOPWORDS,
)
from src.models.common import Condition

_PUNCT_RE = re.compile(r"[^\w\s]")
_WS_RE = re.compile(r"\s+")
SIZE_CLAUSE_RE = re.compile(r"\bsize[:\s]+([\w.]+)\b", re.IGNORECASE)

# "Plus size" names a category of clothing, not a size. Without this, the token
# following it ("Plus Size Knit top") is misread as the size.
_PLUS_SIZE_DESCRIPTOR_RE = re.compile(r"\bplus\s+size\b", re.IGNORECASE)

# Size shapes: alpha (in ALPHA_SIZES), numeric with optional half, women's plus
# numeric (18W), and denim waist (W32, 32x32).
_NUMERIC_SIZE_RE = re.compile(r"\d{1,2}(?:\.5)?")
_PLUS_NUMERIC_SIZE_RE = re.compile(r"\d{1,2}w")
_DENIM_SIZE_RE = re.compile(r"w?\d{2}(?:\s*[xl]\s*\d{2})?")

# Forms unambiguous enough to recognize without an explicit "size" prefix.
# Bare numbers are excluded on purpose: "Align Pant 25" is an inseam, not a size.
_STANDALONE_SIZE_RE = re.compile(r"\b(\d{1,2}w|[1-5]x)\b", re.IGNORECASE)
_PRICE_RE = re.compile(r"\$\s*(\d+(?:\.\d{1,2})?)")
_UNDER_PRICE_RE = re.compile(r"\b(?:under|below|max|up to|less than)\s*\$?\s*(\d+(?:\.\d{1,2})?)", re.IGNORECASE)

# Longest-first so "new with tags" wins over "new".
_CONDITION_PHRASES: list[tuple[str, Condition]] = sorted(
    ((phrase, condition) for condition, phrases in CONDITION_KEYWORDS.items() for phrase in phrases),
    key=lambda pair: len(pair[0]),
    reverse=True,
)

# Longest-first so "the north face" wins over a bare token match.
_BRAND_LOOKUP: list[tuple[str, str]] = sorted(
    (
        (variant, canonical)
        for canonical, aliases in BRAND_ALIASES.items()
        for variant in (canonical, *aliases)
    ),
    key=lambda pair: len(pair[0]),
    reverse=True,
)


def normalize_text(value: str) -> str:
    """Casefold, strip accents and punctuation, and collapse whitespace."""
    decomposed = unicodedata.normalize("NFKD", value)
    ascii_only = "".join(ch for ch in decomposed if not unicodedata.combining(ch))
    lowered = ascii_only.lower()
    # Keep apostrophes joined ("levi's" -> "levis") before stripping punctuation.
    lowered = lowered.replace("'", "").replace("’", "")
    stripped = _PUNCT_RE.sub(" ", lowered)
    return _WS_RE.sub(" ", stripped).strip()


def tokenize(value: str, *, drop_stopwords: bool = True) -> list[str]:
    """Split normalized text into meaningful tokens, preserving order."""
    tokens = normalize_text(value).split()
    if drop_stopwords:
        tokens = [token for token in tokens if token not in STOPWORDS]
    return tokens


def normalize_brand(value: str | None) -> str | None:
    """Resolve a brand string or free text to a canonical brand name."""
    if not value:
        return None
    text = normalize_text(value)
    if not text:
        return None
    padded = f" {text} "
    for variant, canonical in _BRAND_LOOKUP:
        if f" {normalize_text(variant)} " in padded:
            return canonical
    return None


def normalize_size(value: str | None) -> str | None:
    """Canonicalize a size to an alpha token ("m") or a numeric string ("8")."""
    if not value:
        return None

    # Half sizes are checked before general normalization, which would strip the
    # decimal point and turn shoe size 8.5 into "8 5".
    numeric = re.fullmatch(r"(\d+(?:\.5)?)", value.strip())
    if numeric:
        return numeric.group(1)

    text = normalize_text(value)
    if not text:
        return None

    if text in ALPHA_SIZES:
        return ALPHA_SIZES[text]

    # Women's plus numeric sizing ("18W") keeps its suffix — 18W is not an 18.
    if _PLUS_NUMERIC_SIZE_RE.fullmatch(text):
        return text

    # "w28 l32" style denim sizing collapses to its waist measure.
    waist = re.fullmatch(r"w?(\d{2})\s*(?:l\d{2})?", text)
    if waist:
        return waist.group(1)

    return text or None


def looks_like_size(value: str) -> bool:
    """Whether a token is plausibly a size rather than an adjacent word.

    Guards the "size X" pattern: in "Plus Size Knit top", the word after "size"
    is part of the garment name. Accepting it would set a wrong size, which the
    matcher treats as near-fatal.
    """
    text = normalize_text(value)
    if not text:
        return False
    if text in ALPHA_SIZES:
        return True
    return bool(
        _NUMERIC_SIZE_RE.fullmatch(text)
        or _PLUS_NUMERIC_SIZE_RE.fullmatch(text)
        or _DENIM_SIZE_RE.fullmatch(text)
    )


def normalize_color(value: str | None) -> str | None:
    """Map a color word onto the canonical palette, or None if unrecognized."""
    if not value:
        return None
    text = normalize_text(value)
    for token in text.split():
        if token in COLORS:
            return COLOR_ALIASES.get(token, token)
    return None


def extract_color(text: str) -> str | None:
    """Find the first recognizable color mentioned anywhere in free text."""
    return normalize_color(text)


def extract_category(text: str) -> str | None:
    """Infer a garment category from free text, preferring longer phrases."""
    normalized = f" {normalize_text(text)} "
    best: tuple[int, str] | None = None
    for category, keywords in CATEGORY_KEYWORDS.items():
        for keyword in keywords:
            phrase = f" {normalize_text(keyword)} "
            if phrase in normalized and (best is None or len(keyword) > best[0]):
                best = (len(keyword), category)
    return best[1] if best else None


def extract_size(text: str) -> str | None:
    """Pull a size out of free text ("... size M", "size 8", "2X", "18W").

    An explicit "size X" wins, but only when X actually looks like a size.
    Otherwise we fall back to scanning for plus-size tokens, which are
    unambiguous on their own — unlike bare numbers, which are usually
    measurements rather than sizes.
    """
    # Strip the category descriptor before looking for a size declaration.
    without_descriptor = _PLUS_SIZE_DESCRIPTOR_RE.sub(" ", text)

    match = SIZE_CLAUSE_RE.search(without_descriptor)
    if match and looks_like_size(match.group(1)):
        return normalize_size(match.group(1))

    standalone = _STANDALONE_SIZE_RE.search(without_descriptor)
    if standalone:
        return normalize_size(standalone.group(1))
    return None


def extract_condition(text: str) -> Condition:
    """Infer a condition grade from listing or wishlist text."""
    normalized = f" {normalize_text(text)} "
    for phrase, condition in _CONDITION_PHRASES:
        if f" {normalize_text(phrase)} " in normalized:
            return condition
    return Condition.UNKNOWN


def extract_max_price(text: str) -> float | None:
    """Pull a budget cap out of free text.

    An explicit "under $60" wins; a bare "$60" is treated as a cap too, since
    that is how buyers write budgets in practice.
    """
    capped = _UNDER_PRICE_RE.search(text)
    if capped:
        return float(capped.group(1))
    bare = _PRICE_RE.search(text)
    if bare:
        return float(bare.group(1))
    return None


def strip_noise(text: str, *, brand: str | None, size: str | None, color: str | None) -> list[str]:
    """Return keyword tokens with already-extracted attributes removed.

    Attributes are matched separately and with their own weights, so leaving
    them in the keyword set would double-count them.
    """
    tokens = tokenize(text)
    removable: set[str] = set()
    if brand:
        removable.update(tokenize(brand, drop_stopwords=False))
    if size:
        removable.add(normalize_text(size))
    if color:
        removable.add(normalize_text(color))
        removable.update(
            alias for alias, canonical in COLOR_ALIASES.items() if canonical == color
        )
    # Budget phrasing is not a product keyword.
    removable.update({"under", "below", "max", "less", "than", "up"})
    return [token for token in tokens if token not in removable and not token.isdigit()]
