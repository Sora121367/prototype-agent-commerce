"""Clean up small-model tool calls (SPEC section 10). Pure functions except product-id lookup."""
import difflib
import json
import logging
import re
from typing import Any, get_args

from app import catalog
from app.models import CLOTHING_SUBCATEGORIES, SHOE_SUBCATEGORIES, Color
from app.search import COLORS, SIZES, SYNONYMS

log = logging.getLogger("app.agent")

PALETTE = get_args(Color)
ALLOWED: dict[str, tuple[str, ...]] = {
    "search_products": ("query", "category", "color", "size", "min_price", "max_price"),
    "check_stock": ("product_id", "size"),
    "get_product_details": ("product_id",),
}
ALIASES = {
    **dict.fromkeys(["price_max", "max", "budget", "under"], "max_price"),
    **dict.fromkeys(["price_min", "min", "over"], "min_price"),
    "colour": "color", "id": "product_id",
    **dict.fromkeys(["type", "item", "keywords", "q"], "query"),
}
COLOR_MAP = {
    **dict.fromkeys(["cream", "off-white", "off white", "offwhite", "ivory"], "white"),
    "gray": "grey",
    **dict.fromkeys(["tan", "camel"], "beige"),
    **dict.fromkeys(["burgundy", "maroon"], "red"),
    **dict.fromkeys(["olive", "khaki"], "green"),
}
SIZE_WORDS = {
    "extra small": "XS", "x-small": "XS", "small": "S", "medium": "M",
    "large": "L", "extra large": "XL", "x-large": "XL",
}
CATEGORY_WORDS = {
    "shoes": "shoes", "shoe": "shoes", "footwear": "shoes",
    "clothing": "clothing", "clothes": "clothing", "apparel": "clothing",
}
_NUM = re.compile(r"\d+(?:\.\d+)?")
_PRICE_PHRASE = re.compile(
    r"\b(under|below|less than|max|up to|over|above|more than|min)\s*\$?\s*(\d+(?:\.\d+)?)"
    r"(?:\s*(?:dollars|usd|bucks))?",
    re.I,
)
_UPPER = {"under", "below", "less than", "max", "up to"}


class ArgError(Exception):
    def __init__(self, code: str, hint: str) -> None:
        super().__init__(hint)
        self.code, self.hint = code, hint


def strip_think(text: str) -> str:
    text = re.sub(r"<think>.*?(?:</think>|\Z)", "", text, flags=re.S | re.I)
    return text.replace("</think>", "").strip()


MAX_TEXT = 20_000
MAX_CALLS = 3


def parse_text_tool_calls(text: str) -> list[dict[str, Any]]:
    """Tool calls written as text: tagged, bare, fenced, or after prose. Max 3 calls."""
    text = text[:MAX_TEXT]
    dec = json.JSONDecoder()
    starts = {m.end() for m in re.finditer(r"<tool_call>\s*", text)}
    starts |= {m.start() for m in re.finditer(r'\{\s*"name"', text)}
    if text.lstrip().startswith("{"):
        starts.add(len(text) - len(text.lstrip()))
    calls: list[dict[str, Any]] = []
    last_end = 0
    for i in sorted(starts):
        if i < last_end:  # inside a call we already parsed
            continue
        try:
            obj, last_end = dec.raw_decode(text, i)
        except (ValueError, RecursionError):
            continue
        args = obj.get("arguments", obj.get("parameters")) if isinstance(obj, dict) else None
        if isinstance(obj, dict) and isinstance(obj.get("name"), str) and args is not None:
            calls.append({"name": obj["name"], "arguments": args})
            if len(calls) == MAX_CALLS:
                break
    return calls


def _empty(v: Any) -> bool:
    return v is None or (isinstance(v, str) and not v.strip())


def to_price(v: Any, key: str) -> float:
    t = "" if isinstance(v, bool) else str(v).replace(",", "").strip()
    m = None if t.startswith("-") or re.search(r"\d[eE][+-]?\d", t) else _NUM.search(t)
    if not m:
        raise ArgError("bad_arguments", f"{key} must be a number in USD, like 60.")
    return round(float(m.group()), 2)


def to_size(v: Any) -> str:
    s = str(int(v)) if isinstance(v, float) and v.is_integer() else str(v)
    s = re.sub(r"^(eu|size)\s*", "", s.strip().lower()).strip()
    if s.endswith(".0"):
        s = s[:-2]
    return SIZE_WORDS.get(s, s.upper())


def to_color(v: Any) -> str:
    c = str(v).strip().lower()
    c = COLOR_MAP.get(c, c)
    if c not in PALETTE:
        raise ArgError("bad_color", f"Color must be one of: {', '.join(PALETTE)}.")
    return c


def split_category(v: Any) -> tuple[str | None, str | None]:
    """-> (category, extra query word). 'sneakers' -> ('shoes', 'sneakers'); unknown -> query."""
    w = str(v).strip().lower()
    if w in CATEGORY_WORDS:
        return CATEGORY_WORDS[w], None
    sub = SYNONYMS.get(w, (w,))[0]
    if sub in SHOE_SUBCATEGORIES:
        return "shoes", w
    if sub in CLOTHING_SUBCATEGORIES:
        return "clothing", w
    return None, w


def clean_query(
    query: str, category: str | None, color: str | None, size: str | None,
    min_p: float | None, max_p: float | None,
) -> tuple[str, str | None, str | None, str | None, float | None, float | None]:
    """Move leaked price/color/size words out of the query into empty fields."""
    def price(m: re.Match[str]) -> str:
        nonlocal min_p, max_p
        val = float(m.group(2))
        if m.group(1).lower() in _UPPER:
            max_p = val if max_p is None else max_p
        else:
            min_p = val if min_p is None else min_p
        return " "

    query = _PRICE_PHRASE.sub(price, query)
    query = re.sub(r"\bsize\b", " ", query, flags=re.I)
    kept: list[str] = []
    for w in query.split():
        lw = w.lower().strip(",.;!?")
        if lw in CATEGORY_WORDS:  # dropped even if category is set, else it would match nothing
            category = category or CATEGORY_WORDS[lw]
        elif lw in COLORS and color is None:
            color = "grey" if lw == "gray" else lw
        elif lw in SIZES and size is None:
            size = lw.upper()
        else:
            kept.append(w)
    return " ".join(kept), category, color, size, min_p, max_p


def resolve_product_id(v: Any) -> str:
    hint = "Use an id from search results, like 'p001'."
    s = str(v).strip()
    products = catalog.all_products()
    m = re.fullmatch(r"p?(\d{1,4})", s, re.I)
    if m:
        pid = f"p{int(m.group(1)):03d}"
        if any(p.id == pid for p in products):
            return pid
        raise ArgError("unknown_product", hint)
    names = {p.name.lower(): p.id for p in products}
    low = s.lower()
    if low in names:
        return names[low]
    close = difflib.get_close_matches(low, list(names), n=1, cutoff=0.8)
    if close:
        return names[close[0]]
    raise ArgError("unknown_product", hint)


def normalize_args(tool: str, raw: Any) -> dict[str, Any]:
    """Return clean args (unset fields omitted). Raises ArgError."""
    if isinstance(raw, str):
        try:
            raw = json.loads(raw)
        except ValueError:
            raise ArgError("bad_arguments", "Arguments must be a JSON object.") from None
    if raw is None:
        raw = {}
    if not isinstance(raw, dict):
        raise ArgError("bad_arguments", "Arguments must be a JSON object.")

    allowed = ALLOWED[tool]
    out: dict[str, Any] = {}
    for k, v in raw.items():
        key = ALIASES.get(str(k).lower(), str(k).lower())
        if key not in allowed:
            log.info("dropped unknown arg %r for %s", k, tool)
        elif not _empty(v) and key not in out:
            if not isinstance(v, (str, int, float)):
                raise ArgError("bad_arguments", f"{key} must be a string or number.")
            out[key] = v

    if "product_id" in out:
        out["product_id"] = resolve_product_id(out["product_id"])
    for key in ("min_price", "max_price"):
        if key in out:
            out[key] = to_price(out[key], key)
    if "color" in out:
        out["color"] = to_color(out["color"])
    if "category" in out:
        out["category"], extra = split_category(out["category"])
        if out["category"] is None:
            del out["category"]
        if extra:
            out["query"] = f"{out.get('query', '')} {extra}".strip()
    if "size" in out:
        out["size"] = to_size(out["size"])
    if "query" in out:
        q, cat, c, s, lo, hi = clean_query(
            str(out["query"]), out.get("category"), out.get("color"), out.get("size"),
            out.get("min_price"), out.get("max_price"),
        )
        for key, val in (("query", q), ("category", cat), ("color", c), ("size", s), ("min_price", lo), ("max_price", hi)):
            if _empty(val):
                out.pop(key, None)
            else:
                out[key] = val
    if "min_price" in out and "max_price" in out and out["min_price"] > out["max_price"]:
        out["min_price"], out["max_price"] = out["max_price"], out["min_price"]
    return out
