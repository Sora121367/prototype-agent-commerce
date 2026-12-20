from fastapi.testclient import TestClient

from app.main import app

client = TestClient(app)


def test_list_all_includes_sold_out() -> None:
    data = client.get("/api/products").json()
    assert len(data) == 40
    assert {"p007", "p039"} <= {c["id"] for c in data}


def test_filtered_list() -> None:
    r = client.get("/api/products", params={"q": "sneakers", "color": "white", "size": "42", "max_price": 60})
    cards = r.json()
    assert sorted(c["id"] for c in cards) == ["p001", "p002", "p003"]
    assert all(c["highlight_size"] == "42" for c in cards)


def test_detail() -> None:
    assert client.get("/api/products/p001").json()["id"] == "p001"
    assert client.get("/api/products/nope").status_code == 404


def test_stock() -> None:
    body = client.get("/api/products/p001/stock", params={"size": "43"}).json()
    assert body["in_stock"] is False and body["quantity"] == 0
    assert "42" in body["other_sizes_in_stock"]
    assert client.get("/api/products/nope/stock", params={"size": "42"}).status_code == 404


def test_query_size_highlighted() -> None:
    cards = client.get("/api/products", params={"q": "white sneakers 42"}).json()
    assert cards and all(c["highlight_size"] == "42" for c in cards)


def test_bad_params_422() -> None:
    assert client.get("/api/products", params={"color": "purple"}).status_code == 422
    assert client.get("/api/products", params={"max_price": -5}).status_code == 422
