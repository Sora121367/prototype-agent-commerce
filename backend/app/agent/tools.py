"""Tool schemas, argument models and executors (SPEC sections 6, 7.4)."""
import json
import logging
import reprlib
import time
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator

from app import catalog
from app.agent.normalize import ArgError, normalize_args
from app.models import CLOTHING_SIZES, SHOE_SIZES, Color, ProductCard, to_card
from app.search import search

log = logging.getLogger("app.agent")

_COLORS = ["white", "black", "grey", "beige", "brown", "navy", "blue", "green", "red", "pink", "yellow"]
_PID = {"type": "string", "description": "Product id like 'p012'."}


def _tool(name: str, desc: str, props: dict[str, Any], required: list[str]) -> dict[str, Any]:
    return {"type": "function", "function": {"name": name, "description": desc, "parameters": {
        "type": "object", "properties": props, "required": required, "additionalProperties": False}}}


TOOLS: list[dict[str, Any]] = [
    _tool(
        "search_products",
        "Search the shop's clothes and shoes. Use for any request to find or browse products. "
        "Returns only in-stock items.",
        {
            "query": {"type": "string", "description": "Item words only, e.g. 'sneakers', 'rain jacket', 'linen shirt'. No colors, sizes or prices."},
            "category": {"type": "string", "enum": ["shoes", "clothing"]},
            "color": {"type": "string", "enum": _COLORS},
            "size": {"type": "string", "description": "EU shoe size like '42', or clothing size XS, S, M, L, XL."},
            "min_price": {"type": "number", "description": "Minimum price in USD."},
            "max_price": {"type": "number", "description": "Maximum price in USD."},
        },
        [],
    ),
    _tool(
        "check_stock",
        "Check if one product is in stock in one size. Use the product id from earlier results.",
        {"product_id": _PID, "size": {"type": "string", "description": "EU shoe size like '42', or XS, S, M, L, XL."}},
        ["product_id", "size"],
    ),
    _tool(
        "get_product_details",
        "Get full details for one product: description, all sizes and stock, price, color.",
        {"product_id": _PID},
        ["product_id"],
    ),
]


def _check_size(v: str | None) -> str | None:
    if v is not None and v not in SHOE_SIZES + CLOTHING_SIZES:
        raise ValueError("size must be an EU shoe size 36-46 or one of XS, S, M, L, XL")
    return v


class SearchArgs(BaseModel):
    model_config = ConfigDict(extra="forbid")
    query: str | None = Field(default=None, max_length=200)
    category: str | None = Field(default=None, pattern="^(shoes|clothing)$")
    color: Color | None = None
    size: str | None = None
    min_price: float | None = Field(default=None, ge=0, le=100000, allow_inf_nan=False)
    max_price: float | None = Field(default=None, ge=0, le=100000, allow_inf_nan=False)
    _size = field_validator("size")(_check_size)


class StockArgs(BaseModel):
    model_config = ConfigDict(extra="forbid")
    product_id: str
    size: str
    _size = field_validator("size")(_check_size)


class DetailsArgs(BaseModel):
    model_config = ConfigDict(extra="forbid")
    product_id: str


_MODELS: dict[str, type[BaseModel]] = {
    "search_products": SearchArgs, "check_stock": StockArgs, "get_product_details": DetailsArgs,
}
_UNKNOWN_PRODUCT = {"error": "unknown_product", "hint": "Use an id from search results, like 'p001'."}
Cards = list[ProductCard]
# seen_calls maps call key -> (result, cards); the loop owns one dict per user turn.
SeenCalls = dict[str, tuple[dict[str, Any], Cards]]


def _search(a: SearchArgs) -> tuple[dict[str, Any], Cards]:
    if not (a.query or a.category or a.color):
        return {"error": "too_vague", "hint": "Ask the shopper one short question about what kind of item they want."}, []
    r = search(catalog.all_products(), **a.model_dump())
    result = {
        "count": len(r.results),
        "results": [
            {"id": p.id, "name": p.name, "color": p.color, "price": p.price,
             "sizes_in_stock": [v.size for v in p.variants if v.stock > 0]}
            for p in r.results
        ],
        "suggestions": r.suggestions,
    }
    return result, [to_card(p, r.size) for p in r.results]


def _stock(a: StockArgs) -> tuple[dict[str, Any], Cards]:
    p = catalog.get_product(a.product_id)
    if p is None:
        return _UNKNOWN_PRODUCT, []
    info = catalog.stock_info(p, a.size)
    return info, [to_card(p, str(info["size"]))] if info["in_stock"] else []


def _details(a: DetailsArgs) -> tuple[dict[str, Any], Cards]:
    p = catalog.get_product(a.product_id)
    if p is None:
        return _UNKNOWN_PRODUCT, []
    return {
        "id": p.id, "name": p.name, "category": p.category, "subcategory": p.subcategory,
        "color": p.color, "price": p.price, "description": p.description, "tags": p.tags,
        "sizes": [{"size": v.size, "stock": v.stock} for v in p.variants],
    }, [to_card(p)]


_EXEC = {"search_products": _search, "check_stock": _stock, "get_product_details": _details}


def _run(name: str, raw_args: Any, seen_calls: SeenCalls, norm: dict[str, Any]) -> tuple[dict[str, Any], Cards]:
    if name not in _EXEC:
        return {"error": "unknown_tool", "hint": "Use search_products, check_stock or get_product_details."}, []
    try:
        norm.update(normalize_args(name, raw_args))
        args = _MODELS[name](**norm)
    except ArgError as e:
        return {"error": e.code, "hint": e.hint}, []
    except ValidationError as e:
        err = e.errors()[0]
        field = ".".join(str(x) for x in err["loc"])
        return {"error": "bad_arguments", "hint": f"{field}: {err['msg'].removeprefix('Value error, ')}".strip(": ")}, []
    key = name + json.dumps(norm, sort_keys=True)
    if key in seen_calls:
        result, cards = seen_calls[key]
        return {**result, "note": "You already have these results. Answer the shopper now."}, cards
    result, cards = _EXEC[name](args)  # type: ignore[operator]
    if "error" not in result:
        seen_calls[key] = (result, cards)
    return result, cards


def _dump(x: Any) -> str:
    try:
        return json.dumps(x, default=str)[:500]
    except (ValueError, TypeError, RecursionError):
        return reprlib.repr(x)


def execute_tool(name: str, raw_args: Any, seen_calls: SeenCalls) -> tuple[dict[str, Any], Cards]:
    """Run one tool call. Never raises; errors come back as {"error", "hint"}."""
    t0 = time.perf_counter()
    if not isinstance(name, str):
        name = reprlib.repr(name)
    norm: dict[str, Any] = {}
    try:
        result, cards = _run(name, raw_args, seen_calls, norm)
    except Exception:  # last resort: the shopper must never see a traceback
        log.exception("tool %r crashed", name)
        result, cards = {"error": "internal_error", "hint": "Tool failed. Tell the shopper to try again."}, []
    log.info(
        "tool=%r raw=%s normalized=%s result_count=%s error=%s ms=%d",
        name, _dump(raw_args), _dump(norm),
        result.get("count", len(cards)), result.get("error"), (time.perf_counter() - t0) * 1000,
    )
    return result, cards
