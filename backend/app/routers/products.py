from fastapi import APIRouter, HTTPException, Query

from app.catalog import all_products, get_product, stock_info
from app.models import Category, Color, Product, ProductCard, to_card
from app.search import search

router = APIRouter(prefix="/api/products")


@router.get("")
def list_products(
    q: str | None = None, category: Category | None = None, color: Color | None = None,
    size: str | None = None, min_price: float | None = Query(None, ge=0, le=10000),
    max_price: float | None = Query(None, ge=0, le=10000),
) -> list[ProductCard]:
    products = all_products()
    if not any(v is not None for v in (q, category, color, size, min_price, max_price)):
        return [to_card(p) for p in products]  # unfiltered grid keeps sold-out items
    res = search(products, q, category, color, size, min_price, max_price, limit=len(products))
    return [to_card(p, res.size) for p in res.results]


@router.get("/{product_id}")
def product_detail(product_id: str) -> Product:
    p = get_product(product_id)
    if p is None:
        raise HTTPException(404, "unknown product")
    return p


@router.get("/{product_id}/stock")
def product_stock(product_id: str, size: str) -> dict[str, object]:
    p = get_product(product_id)
    if p is None:
        raise HTTPException(404, "unknown product")
    return stock_info(p, size)
