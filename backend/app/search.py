"""Deterministic catalog search (SPEC section 5). Pure functions, no I/O."""
import re
from dataclasses import dataclass, field
from typing import Any, get_args

from app.models import CLOTHING_SIZES, SHOE_SIZES, Color, Product

STOPWORDS = frozenset("a an the some for in with under me i want need size".split())
COLORS = frozenset(get_args(Color)) | {"gray"}
SIZES = frozenset(SHOE_SIZES) | {s.lower() for s in CLOTHING_SIZES}
# Applied to the raw lowercase query before tokenizing.
PHRASES = {
    "tennis shoes": "sneakers", "running shoes": "running",
    "hooded sweatshirt": "hoodie", "t shirt": "t-shirt", "t shirts": "t-shirt",
}
SYNONYMS: dict[str, tuple[str, ...]] = {
    **dict.fromkeys(["sneaker", "sneakers", "trainer", "trainers", "kicks"], ("sneakers",)),
    **dict.fromkeys(["tee", "tees", "tshirt", "tshirts", "t-shirts"], ("t-shirt",)),
    **dict.fromkeys(["hoody", "hoodies"], ("hoodie",)),
    **dict.fromkeys(["pants", "pant"], ("trousers", "jeans")),
    "coat": ("jacket",), "coats": ("jacket",), "jackets": ("jacket",),
    **dict.fromkeys(["runner", "runners"], ("running",)),
    "boot": ("boots",), "sandal": ("sandals",), "loafer": ("loafers",),
    "shirts": ("shirt",), "sweaters": ("sweater",), "dresses": ("dress",),
    "skirts": ("skirt",), "trouser": ("trousers",),
}
GENDER_WORDS = {
    **dict.fromkeys(["men", "mens", "man"], "men"),
    **dict.fromkeys(["women", "womens", "woman", "ladies"], "women"),
}
_WORD = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+)*")


@dataclass
class SearchResult:
    results: list[Product] = field(default_factory=list)
    suggestions: list[dict[str, Any]] = field(default_factory=list)
    size: str | None = None  # effective size: explicit or pulled from the query


def tokenize(text: str) -> list[str]:
    return _WORD.findall(text.lower())


def query_tokens(query: str) -> list[str]:
    """Phrases and synonyms expanded, stopwords dropped, duplicates removed."""
    text = re.sub(r"['\u2019]s\b", "", query.lower())  # men's -> men, not men + size S
    for phrase, repl in PHRASES.items():
        text = text.replace(phrase, repl)
    out: list[str] = []
    for tok in tokenize(text):
        if tok not in STOPWORDS:
            out.extend(SYNONYMS.get(tok, (tok,)))
    return list(dict.fromkeys(out))


def split_leaked(
    tokens: list[str], color: str | None, size: str | None
) -> tuple[list[str], str | None, str | None]:
    """Remove color/size words from tokens; use them as filters if those are empty."""
    rest: list[str] = []
    for tok in tokens:
        if tok in COLORS:
            color = color or ("grey" if tok == "gray" else tok)
        elif tok in SIZES:
            size = size or tok.upper()
        else:
            rest.append(tok)
    return rest, color, size


def in_stock_sizes(p: Product) -> list[str]:
    return [v.size for v in p.variants if v.stock > 0]


def score(p: Product, tokens: list[str]) -> float:
    name, tags, desc = (set(tokenize(t)) for t in (p.name, " ".join(p.tags), p.description))
    sub = set(tokenize(p.subcategory))
    return sum(
        3 * (t in sub) + 2 * (t in name) + (t in tags) + 0.5 * (t in desc)
        + (t in GENDER_WORDS and p.gender in (GENDER_WORDS[t], "unisex"))
        for t in tokens
    )


def _run(
    products: list[Product], tokens: list[str], category: str | None, color: str | None,
    size: str | None, min_price: float | None, max_price: float | None,
) -> list[Product]:
    scored: list[tuple[float, Product]] = []
    for p in products:
        if category and p.category != category:
            continue
        if color and p.color != color:
            continue
        if min_price is not None and p.price < min_price:
            continue
        if max_price is not None and p.price > max_price:
            continue
        sizes = in_stock_sizes(p)
        if (size not in sizes) if size else not sizes:
            continue
        s = score(p, tokens)
        content = [t for t in tokens if t not in GENDER_WORDS]
        # gender alone qualifies a product only when the query has no other words
        if tokens and (score(p, content) == 0 if content else s == 0):
            continue
        scored.append((s, p))
    scored.sort(key=lambda sp: (-sp[0], sp[1].price))
    return [p for _, p in scored]


def search(
    products: list[Product], query: str | None = None, category: str | None = None,
    color: str | None = None, size: str | None = None, min_price: float | None = None,
    max_price: float | None = None, limit: int = 6,
) -> SearchResult:
    size = size.strip().upper() if size else None
    tokens, color, size = split_leaked(query_tokens(query or ""), color, size)
    args: dict[str, Any] = dict(
        tokens=tokens, category=category, color=color, size=size,
        min_price=min_price, max_price=max_price,
    )
    found = _run(products, **args)
    if found:
        return SearchResult(found[:limit], size=size)

    relaxed: list[tuple[str, Any, dict[str, Any]]] = []
    if max_price is not None:
        new = round(max_price * 1.25, 2)
        relaxed.append(("max_price", new, {"max_price": new}))
    if color:
        relaxed.append(("color", None, {"color": None}))
    if size:
        relaxed.append(("size", None, {"size": None}))
    if tokens:
        relaxed.append(("query", None, {"tokens": []}))
    suggestions = []
    for name, value, change in relaxed:
        count = len(_run(products, **{**args, **change}))
        if count:
            suggestions.append({"relaxed": name, "value": value, "count": count})
    return SearchResult([], suggestions[:2], size)
