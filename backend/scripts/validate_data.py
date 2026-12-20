"""Validate products.json against the models and the SPEC 4.2 fixtures."""
import json
import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from pydantic import ValidationError  # noqa: E402

from app.catalog import DATA_PATH  # noqa: E402
from app.models import Product  # noqa: E402


def stock(p: Product, size: str) -> int:
    return next((v.stock for v in p.variants if v.size == size), 0)


def white_sneakers(ps: list[Product]) -> list[Product]:
    return [p for p in ps if p.subcategory == "sneakers" and p.color == "white"]


def fixtures(ps: list[Product]) -> dict[str, bool]:
    ws = white_sneakers(ps)
    return {
        "happy path: exactly 3 white sneakers <=60 with 42 in stock, all >55": (
            len(h := [p for p in ws if p.price <= 60 and stock(p, "42") > 0]) == 3
            and all(p.price > 55 for p in h)
        ),
        "size trap: white sneaker <=60, 42 stock 0": any(
            p.price <= 60 and any(v.size == "42" and v.stock == 0 for v in p.variants) for p in ws
        ),
        "price trap: white sneaker 79.99 with 42 in stock": any(
            p.price == 79.99 and stock(p, "42") > 0 for p in ws
        ),
        "color trap: black sneaker <60 with 42 in stock": any(
            p.subcategory == "sneakers" and p.color == "black" and p.price < 60 and stock(p, "42") > 0
            for p in ps
        ),
        "near miss: white running 64.99 with 42 in stock": any(
            p.subcategory == "running" and p.color == "white" and p.price == 64.99 and stock(p, "42") > 0
            for p in ps
        ),
        "stock question: navy hoodie M in stock, L 0 (only one with L=0 / none with L>0)": (
            len(nh := [p for p in ps if p.subcategory == "hoodie" and p.color == "navy"]) >= 1
            and any(stock(p, "M") > 0 and stock(p, "L") == 0 for p in nh)
            and not any(stock(p, "L") > 0 for p in nh)
        ),
        "sold out: exactly 2 products with every variant 0": (
            sum(all(v.stock == 0 for v in p.variants) for p in ps) == 2
        ),
        "2 black boots": sum(p.subcategory == "boots" and p.color == "black" for p in ps) == 2,
        "red dress with M in stock": any(
            p.subcategory == "dress" and p.color == "red" and stock(p, "M") > 0 for p in ps
        ),
        "2 jeans under 40": sum(p.subcategory == "jeans" and p.price < 40 for p in ps) == 2,
        "3 running shoes at different prices": (
            len(r := [p.price for p in ps if p.subcategory == "running"]) == 3 and len(set(r)) == 3
        ),
        "white sneakers under 55 in size 42 -> empty": not any(
            p.price <= 55 and stock(p, "42") > 0 for p in ws
        ),
    }


def main() -> int:
    errors = 0
    raw = json.loads(DATA_PATH.read_text(encoding="utf-8"))
    ps: list[Product] = []
    for i, r in enumerate(raw):
        try:
            ps.append(Product.model_validate(r))
        except ValidationError as e:
            errors += 1
            print(f"ERROR product #{i} ({r.get('id')}): {e}")
    for field in ("id", "name"):
        for val, n in Counter(getattr(p, field) for p in ps).items():
            if n > 1:
                errors += 1
                print(f"ERROR duplicate {field}: {val}")
    print("subcategories:", dict(Counter(p.subcategory for p in ps)))
    print("colors:", dict(Counter(p.color for p in ps)))
    vs = [v.stock for p in ps for v in p.variants]
    print(f"zero-stock variants: {vs.count(0)}/{len(vs)}")
    for label, ok in fixtures(ps).items():
        print(f"{'PASS' if ok else 'FAIL'}  {label}")
        errors += not ok
    if len(ps) != 40:
        errors += 1
        print(f"ERROR expected 40 products, got {len(ps)}")
    print(f"products: {len(ps)}  errors: {errors}")
    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main())
