"""Write one SVG placeholder per product to frontend/public/images/."""
import html
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.catalog import all_products  # noqa: E402

OUT = Path(__file__).resolve().parents[2] / "frontend" / "public" / "images"
FILL = {
    "white": "#f5f5f5", "black": "#1f1f1f", "grey": "#9ca3af", "beige": "#e8d9bd",
    "brown": "#7c5a3c", "navy": "#1e2a52", "blue": "#3b82f6", "green": "#3f8f5a",
    "red": "#d63a3a", "pink": "#f5a3c0", "yellow": "#f6d33c",
}
LIGHT = {"white", "grey", "beige", "pink", "yellow"}


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    for p in all_products():
        text = "#111111" if p.color in LIGHT else "#ffffff"
        (OUT / f"{p.id}.svg").write_text(
            '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 400 400" '
            f'role="img" aria-label="{html.escape(p.name)}">'
            f'<rect x="10" y="10" width="380" height="380" rx="32" fill="{FILL[p.color]}" '
            'stroke="#d4d4d4" stroke-width="2"/>'
            f'<text x="200" y="210" font-family="sans-serif" font-size="40" '
            f'text-anchor="middle" fill="{text}">{p.subcategory}</text></svg>\n',
            encoding="utf-8",
        )
    print(f"wrote {len(all_products())} SVGs to {OUT}")


if __name__ == "__main__":
    main()
