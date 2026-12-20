import json
from functools import lru_cache
from pathlib import Path

from app.models import Product

DATA_PATH = Path(__file__).parent / "data" / "products.json"


@lru_cache(maxsize=1)
def _load() -> tuple[Product, ...]:
    raw = json.loads(DATA_PATH.read_text(encoding="utf-8"))
    return tuple(Product.model_validate(p) for p in raw)


def all_products() -> list[Product]:
    return list(_load())


def get_product(product_id: str) -> Product | None:
    return next((p for p in _load() if p.id == product_id), None)


def stock_info(p: Product, size: str) -> dict[str, object]:
    """Payload shared by GET /stock and the check_stock tool."""
    size = size.strip().upper()
    qty = next((v.stock for v in p.variants if v.size == size), 0)
    return {
        "product_id": p.id, "name": p.name, "size": size, "in_stock": qty > 0,
        "quantity": qty,
        "other_sizes_in_stock": [v.size for v in p.variants if v.stock > 0 and v.size != size],
    }
