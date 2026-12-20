from app.catalog import all_products
from app.search import search

P = all_products()


def ids(**kw) -> list[str]:
    return [p.id for p in search(P, **kw).results]


def test_happy_path_excludes_traps() -> None:
    got = ids(query="sneakers", color="white", size="42", max_price=60)
    assert sorted(got) == ["p001", "p002", "p003"]


def test_synonyms() -> None:
    base = set(ids(query="sneakers", limit=50))
    for word in ("trainers", "trainer", "kicks", "sneaker", "tennis shoes"):
        assert set(ids(query=word, limit=50)) == base
    assert ids(query="tee", limit=50) == ids(query="t-shirt", limit=50) != []
    assert ids(query="t shirt", limit=50) == ids(query="tshirt", limit=50)
    assert ids(query="running shoes", limit=50) == ids(query="runners", limit=50) != []
    assert ids(query="coat", limit=50) == ids(query="jacket", limit=50) != []


def test_sold_out_never_returned() -> None:
    assert not {"p007", "p039"} & set(ids(limit=100))
    assert not {"p007"} & set(ids(query="sneakers", limit=100))


def test_under_55_empty_with_price_suggestion() -> None:
    res = search(P, query="sneakers", color="white", size="42", max_price=55)
    assert res.results == []
    assert res.suggestions[0] == {"relaxed": "max_price", "value": 68.75, "count": 3}
    assert len(res.suggestions) <= 2


def test_leaked_color_and_size_become_filters() -> None:
    assert sorted(ids(query="white sneakers size 42", max_price=60)) == ["p001", "p002", "p003"]
    assert all(p.color == "black" for p in search(P, query="black sneakers").results)


def test_whole_word_matching() -> None:
    # "pair" in descriptions must not match "air"
    assert search(P, query="nike air max 90").results == []


def test_possessives_stripped() -> None:
    # gender is only a ranking bonus here, so compare as sets
    assert set(ids(query="women's sandals")) == set(ids(query="sandals")) != set()
    assert set(ids(query="men's boots")) == set(ids(query="boots")) != set()


def test_result_size_from_query() -> None:
    assert search(P, query="white sneakers 42").size == "42"
