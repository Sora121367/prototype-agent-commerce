import logging

import pytest

from app.agent.normalize import ArgError, normalize_args, parse_text_tool_calls, strip_think
from app.agent.tools import TOOLS, execute_tool


def ids(result: dict) -> list[str]:
    return [r["id"] for r in result["results"]]


def norm(args, tool="search_products"):
    return normalize_args(tool, args)


# --- parsing ---
def test_tool_call_tag_and_bare_json():
    t = '<tool_call>{"name":"search_products","arguments":{"query":"hat"}}</tool_call>'
    assert parse_text_tool_calls(t) == [{"name": "search_products", "arguments": {"query": "hat"}}]
    b = '{"name":"check_stock","arguments":{"product_id":"p001","size":"42"}}'
    assert parse_text_tool_calls(b)[0]["name"] == "check_stock"
    assert parse_text_tool_calls("We have sneakers") == []
    assert parse_text_tool_calls('{"foo": 1}') == []


def test_strip_think():
    assert strip_think("<think>hmm\nok</think>Hello") == "Hello"
    assert strip_think("a<think>never closed") == "a"


# --- normalization rows ---
def test_unknown_tool():
    r, cards = execute_tool("buy_now", {}, {})
    assert r["error"] == "unknown_tool" and "search_products" in r["hint"] and cards == []


def test_json_string_args():
    assert norm('{"query": "boots"}') == {"query": "boots"}
    with pytest.raises(ArgError) as e:
        norm("{nope")
    assert e.value.code == "bad_arguments"
    r, _ = execute_tool("search_products", "{nope", {})
    assert r["error"] == "bad_arguments"


def test_alias_keys_and_unknown_dropped(caplog):
    with caplog.at_level(logging.INFO):
        n = norm({"colour": "red", "budget": 50, "over": 20, "q": "boots", "bogus": 1})
    assert n == {"color": "red", "max_price": 50.0, "min_price": 20.0, "query": "boots"}
    assert "bogus" in caplog.text
    assert norm({"id": "p001"}, "get_product_details") == {"product_id": "p001"}


@pytest.mark.parametrize("v", ["$60", "60 dollars", "60.0", 60, "60"])
def test_price_coercion(v):
    assert norm({"query": "boots", "max_price": v})["max_price"] == 60.0


def test_bad_price():
    r, _ = execute_tool("search_products", {"query": "boots", "max_price": "cheap"}, {})
    assert r["error"] == "bad_arguments"


@pytest.mark.parametrize(
    "v,want", [(42, "42"), ("EU 42", "42"), ("medium", "M"), ("small", "S"), ("m", "M"), (42.0, "42")]
)
def test_size_coercion(v, want):
    assert norm({"query": "x", "size": v})["size"] == want


def test_bad_size():
    r, _ = execute_tool("search_products", {"query": "boots", "size": "99"}, {})
    assert r["error"] == "bad_arguments" and "size" in r["hint"]


def test_category_moves():
    assert norm({"category": "sneakers"}) == {"category": "shoes", "query": "sneakers"}
    assert norm({"category": "hoodie", "query": "grey"}) == {
        "category": "clothing", "query": "hoodie", "color": "grey"}
    assert norm({"category": "clothes"}) == {"category": "clothing"}
    assert norm({"category": "Apparel"}) == {"category": "clothing"}


def test_color_and_size_words_leave_query():
    n = norm({"query": "white sneakers size 42"})
    assert n == {"query": "sneakers", "color": "white", "size": "42"}
    n = norm({"query": "red hoodie", "color": "blue"})  # field already set: not overwritten
    assert n["color"] == "blue"


@pytest.mark.parametrize("c,want", [
    ("cream", "white"), ("Off-White", "white"), ("ivory", "white"), ("gray", "grey"),
    ("tan", "beige"), ("camel", "beige"), ("burgundy", "red"), ("maroon", "red"),
    ("olive", "green"), ("khaki", "green"), ("navy", "navy")])
def test_color_mapping(c, want):
    assert norm({"query": "x", "color": c})["color"] == want


def test_bad_color_lists_palette():
    r, _ = execute_tool("search_products", {"color": "purple"}, {})
    assert r["error"] == "bad_color" and "yellow" in r["hint"]


def test_empty_values_unset():
    assert norm({"query": "boots", "color": "", "size": None, "max_price": " "}) == {"query": "boots"}
    r, _ = execute_tool("search_products", {"query": "", "color": None}, {})
    assert r["error"] == "too_vague"


def test_min_max_swap():
    n = norm({"query": "x", "min_price": 80, "max_price": 30})
    assert (n["min_price"], n["max_price"]) == (30.0, 80.0)


@pytest.mark.parametrize("v", ["1", "p1", "P001", 1, "p001", "Classic Canvas Low-Top", "classic canvas lowtop"])
def test_product_id_resolution(v):
    assert norm({"product_id": v}, "get_product_details") == {"product_id": "p001"}


@pytest.mark.parametrize("v", ["p999", "banana phone", "0"])
def test_unknown_product(v):
    r, cards = execute_tool("get_product_details", {"product_id": v}, {})
    assert r["error"] == "unknown_product" and "p001" in r["hint"] and cards == []


@pytest.mark.parametrize("q,key,val", [
    ("sneakers under 60", "max_price", 60.0), ("sneakers under $60", "max_price", 60.0),
    ("sneakers below 60", "max_price", 60.0), ("sneakers less than 60", "max_price", 60.0),
    ("sneakers max 60", "max_price", 60.0), ("sneakers over 30", "min_price", 30.0),
    ("sneakers above 30", "min_price", 30.0)])
def test_price_phrase_in_query(q, key, val):
    n = norm({"query": q})
    assert n == {"query": "sneakers", key: val}


def test_price_phrase_keeps_existing_field():
    n = norm({"query": "sneakers under 60", "max_price": 40})
    assert n == {"query": "sneakers", "max_price": 40.0}


def test_leaked_price_end_to_end():
    r, _ = execute_tool("search_products", {"query": "white sneakers under 60", "size": "42"}, {})
    assert ids(r) == ["p001", "p002", "p003"]


# --- executors ---
def test_search_happy_path_messy_args():
    r, cards = execute_tool(
        "search_products", {"colour": "White", "max": "$60", "size": 42, "category": "sneakers"}, {})
    assert ids(r) == ["p001", "p002", "p003"] and r["count"] == 3
    assert [c.id for c in cards] == ids(r)
    assert all(c.highlight_size == "42" for c in cards)
    assert "image" not in str(r)
    assert set(r["results"][0]) == {"id", "name", "color", "price", "sizes_in_stock"}


def test_too_vague():
    r, cards = execute_tool("search_products", {}, {})
    assert r == {"error": "too_vague",
                 "hint": "Ask the shopper one short question about what kind of item they want."}
    assert cards == []
    assert execute_tool("search_products", {"size": "42"}, {})[0]["error"] == "too_vague"


def test_details_happy_path():
    r, cards = execute_tool("get_product_details", {"product_id": "p001"}, {})
    assert r["id"] == "p001" and r["sizes"] and "image" not in r and "description" in r
    assert [c.id for c in cards] == ["p001"] and cards[0].highlight_size is None


def test_check_stock_in_and_out():
    r, cards = execute_tool("check_stock", {"product_id": "p001", "size": 42}, {})
    assert r["in_stock"] is True and cards[0].highlight_size == "42"
    r, cards = execute_tool("check_stock", {"product_id": "p001", "size": "XL"}, {})
    assert r["in_stock"] is False and cards == []


def test_extra_keys_never_reach_model_as_error():
    r, _ = execute_tool("check_stock", {"product_id": "p001"}, {})
    assert r["error"] == "bad_arguments"


def test_duplicate_call_cached():
    seen: dict = {}
    r1, c1 = execute_tool("search_products", {"query": "sneakers", "color": "white"}, seen)
    r2, c2 = execute_tool("search_products", {"colour": "WHITE", "q": "sneakers"}, seen)
    assert "note" not in r1
    assert r2["note"] == "You already have these results. Answer the shopper now."
    assert {k: v for k, v in r2.items() if k != "note"} == r1 and c2 == c1


def test_log_line(caplog):
    with caplog.at_level(logging.INFO, logger="app.agent"):
        execute_tool("search_products", {"q": "boots"}, {})
    line = caplog.records[-1].getMessage()
    assert line.startswith("tool='search_products' raw=") and "result_count=" in line and "ms=" in line


def test_tools_schema_shape():
    assert [t["function"]["name"] for t in TOOLS] == ["search_products", "check_stock", "get_product_details"]


# --- review fixes ---
@pytest.mark.parametrize("args", [
    {"query": "shoes"}, {"query": "clothes"}, {"query": "black shoes size 42"},
    {"query": "men", "category": "shoes"}, {"category": "men"}])
def test_category_word_in_query_returns_results(args):
    r, cards = execute_tool("search_products", args, {})
    assert r.get("count", 0) > 0 and cards


def test_category_word_moves_to_field():
    assert norm({"query": "black shoes size 42"}) == {"category": "shoes", "color": "black", "size": "42"}
    assert norm({"query": "apparel", "category": "shoes"}) == {"category": "shoes"}  # not overwritten


def test_men_filters_by_gender():
    from app import catalog
    r, _ = execute_tool("search_products", {"query": "men", "category": "shoes"}, {})
    for row in r["results"]:
        assert catalog.get_product(row["id"]).gender in ("men", "unisex")


def test_text_calls_fenced_prose_and_caps():
    t = 'Sure!\n```json\n{"name": "search_products", "parameters": {"query": "hat"}}\n```'
    assert parse_text_tool_calls(t) == [{"name": "search_products", "arguments": {"query": "hat"}}]
    one = '<tool_call>{"name":"check_stock","arguments":{}}</tool_call>'
    assert len(parse_text_tool_calls(one)) == 1  # no double count
    assert len(parse_text_tool_calls(one * 10)) == 3
    assert parse_text_tool_calls("[" * 5000 + '{"name":"x"') == []
    assert parse_text_tool_calls("x" * 30000 + one) == []


def test_validation_hint_plain_words():
    r, _ = execute_tool("search_products", {"query": "x", "size": "99"}, {})
    assert not r["hint"].startswith("Value error") and "Value error" not in r["hint"]


def test_color_typed_and_query_length():
    from app.agent.tools import SearchArgs
    from pydantic import ValidationError
    for bad in ({"color": "purple"}, {"query": "a" * 201}, {"max_price": float("inf")}, {"max_price": 1e9}):
        with pytest.raises(ValidationError):
            SearchArgs(**bad)


def test_deeply_nested_args_never_raise():
    deep: list = []
    for _ in range(5000):
        deep = [deep]
    for args in ({"query": deep}, deep, {"query": "x", "max_price": deep}):
        r, cards = execute_tool("search_products", args, {})
        assert "error" in r
    execute_tool(deep, {}, {})  # type: ignore[arg-type]


@pytest.mark.parametrize("v", ["-5", -5, "1e5", "1e300", float("inf"), float("nan")])
def test_bad_prices_rejected(v):
    r, _ = execute_tool("search_products", {"query": "boots", "max_price": v}, {})
    assert r["error"] == "bad_arguments"


def test_product_id_digits_capped():
    r, _ = execute_tool("get_product_details", {"product_id": "1" * 50}, {})
    assert r["error"] == "unknown_product"


def test_strip_think_case_and_unclosed():
    assert strip_think("<THINK>a</THINK>Hi<think>b") == "Hi"
