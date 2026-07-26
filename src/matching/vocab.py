"""Controlled vocabularies used to normalize messy marketplace text.

These lists are deliberately small and hand-curated. They exist to make
normalization deterministic and testable; growing them is a data problem, not
a code change, so keep the structures flat and additive.
"""
from __future__ import annotations

from src.models.common import Condition

# Words that carry no matching signal in apparel titles.
STOPWORDS: frozenset[str] = frozenset(
    {
        "a",
        "an",
        "and",
        "for",
        "from",
        "in",
        "new",
        "nwt",
        "of",
        "on",
        "or",
        "size",
        "the",
        "to",
        "with",
        "womens",
        "women",
        "mens",
        "men",
        "unisex",
    }
)

# Canonical brand -> alternate spellings seen in listing titles.
BRAND_ALIASES: dict[str, tuple[str, ...]] = {
    "lululemon": ("lulu lemon", "lulu", "llm"),
    "patagonia": ("pata gonia", "patagucci"),
    "nike": ("nike sportswear",),
    "adidas": ("adidas originals",),
    "levis": ("levi's", "levi strauss", "levi"),
    "the north face": ("north face", "tnf"),
    "carhartt": ("carhartt wip",),
    "madewell": (),
    "free people": ("freepeople",),
    "reformation": ("ref",),
    "everlane": (),
    "zara": (),
    "uniqlo": (),
    "j crew": ("j.crew", "jcrew"),
    "aritzia": (),
    "doc martens": ("dr martens", "dr. martens", "doc marten", "docs"),
    "new balance": ("nb",),
    "arcteryx": ("arc'teryx", "arc teryx"),
}

# Alpha size synonyms -> canonical token.
#
# Plus sizes (1X, 2X, 18W) map to themselves rather than onto the straight-size
# scale. 2X is not XXL: plus and straight sizing are cut differently, and since
# a confirmed size mismatch is near-fatal in matching, a miss is far cheaper
# than a false match.
ALPHA_SIZES: dict[str, str] = {
    "1x": "1x",
    "2x": "2x",
    "3x": "3x",
    "4x": "4x",
    "5x": "5x",
    "xxs": "xxs",
    "xx small": "xxs",
    "extra extra small": "xxs",
    "xs": "xs",
    "x small": "xs",
    "extra small": "xs",
    "s": "s",
    "sm": "s",
    "small": "s",
    "m": "m",
    "md": "m",
    "med": "m",
    "medium": "m",
    "l": "l",
    "lg": "l",
    "large": "l",
    "xl": "xl",
    "x large": "xl",
    "extra large": "xl",
    "xxl": "xxl",
    "2xl": "xxl",
    "xx large": "xxl",
    "xxxl": "xxxl",
    "3xl": "xxxl",
}

COLORS: frozenset[str] = frozenset(
    {
        "black",
        "white",
        "grey",
        "gray",
        "navy",
        "blue",
        "red",
        "green",
        "olive",
        "brown",
        "tan",
        "beige",
        "cream",
        "pink",
        "purple",
        "yellow",
        "orange",
        "burgundy",
        "charcoal",
        "khaki",
        "denim",
    }
)

# Colors that buyers and sellers use interchangeably.
COLOR_ALIASES: dict[str, str] = {
    "gray": "grey",
    "charcoal": "grey",
    "beige": "tan",
    "cream": "white",
    "khaki": "tan",
}

# Category keyword -> canonical category.
CATEGORY_KEYWORDS: dict[str, tuple[str, ...]] = {
    "leggings": ("leggings", "tights", "yoga pants"),
    "jacket": ("jacket", "parka", "windbreaker", "anorak"),
    "coat": ("coat", "overcoat", "trench"),
    "hoodie": ("hoodie", "hooded sweatshirt"),
    "sweater": ("sweater", "jumper", "cardigan", "pullover"),
    "shirt": ("shirt", "blouse", "button down", "button-down"),
    "tshirt": ("t-shirt", "tshirt", "tee"),
    "top": ("top", "knit top", "tank top", "crop top", "camisole", "cami"),
    "sleepwear": ("sleepwear", "pajamas", "pyjamas", "nightgown", "loungewear", "robe"),
    "dress": ("dress", "gown", "sundress"),
    "skirt": ("skirt",),
    "jeans": ("jeans", "denim pants"),
    "pants": ("pants", "trousers", "chinos", "slacks"),
    "shorts": ("shorts",),
    "shoes": ("shoes", "sneakers", "trainers", "boots", "loafers", "heels"),
    "bag": ("bag", "purse", "backpack", "tote", "handbag"),
    "vest": ("vest", "gilet"),
}

# Condition phrases as they appear on resale platforms.
CONDITION_KEYWORDS: dict[Condition, tuple[str, ...]] = {
    Condition.NEW_WITH_TAGS: ("nwt", "new with tags", "brand new with tags", "bnwt"),
    Condition.NEW_WITHOUT_TAGS: ("nwot", "new without tags", "brand new"),
    Condition.EXCELLENT: ("like new", "excellent", "excellent used condition", "euc", "mint"),
    Condition.GOOD: ("good", "good used condition", "guc", "gently used", "pre-owned", "preowned"),
    Condition.FAIR: ("fair", "used", "well loved", "well-loved"),
    Condition.POOR: ("poor", "damaged", "for parts", "flawed", "distressed"),
}
