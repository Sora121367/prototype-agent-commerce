import pytest
from pydantic import ValidationError

from app.catalog import all_products, get_product


def _base() -> dict:
    return get_product("p001").model_dump()


def test_loads_40_products() -> None:
    assert len(all_products()) == 40


def test_get_product() -> None:
    assert get_product("p001").id == "p001"
    assert get_product("p999") is None


def test_bad_size_for_category() -> None:
    d = _base()
    d["variants"] = [{"size": "M", "stock": 1}]
    with pytest.raises(ValidationError):
        type(get_product("p001")).model_validate(d)


def test_bad_color() -> None:
    d = _base()
    d["color"] = "purple"
    with pytest.raises(ValidationError):
        type(get_product("p001")).model_validate(d)
