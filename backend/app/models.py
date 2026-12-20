from typing import Literal, Self

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

Category = Literal["shoes", "clothing"]
Gender = Literal["men", "women", "unisex"]
Color = Literal[
    "white", "black", "grey", "beige", "brown", "navy",
    "blue", "green", "red", "pink", "yellow",
]
SHOE_SUBCATEGORIES = ("sneakers", "boots", "sandals", "loafers", "running")
CLOTHING_SUBCATEGORIES = (
    "t-shirt", "shirt", "hoodie", "sweater", "jeans",
    "trousers", "shorts", "jacket", "dress", "skirt",
)
Subcategory = Literal[
    "sneakers", "boots", "sandals", "loafers", "running",
    "t-shirt", "shirt", "hoodie", "sweater", "jeans",
    "trousers", "shorts", "jacket", "dress", "skirt",
]
SHOE_SIZES = tuple(str(n) for n in range(36, 47))
CLOTHING_SIZES = ("XS", "S", "M", "L", "XL")


class Variant(BaseModel):
    model_config = ConfigDict(extra="forbid")

    size: str
    stock: int = Field(ge=0, le=10)


class Product(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str = Field(pattern=r"^p\d{3}$")
    name: str
    category: Category
    subcategory: Subcategory
    gender: Gender
    color: Color
    price: float = Field(ge=15, le=180)
    description: str = Field(min_length=1)
    tags: list[str] = Field(min_length=2, max_length=5)
    image: str
    variants: list[Variant] = Field(min_length=1)

    @field_validator("name")
    @classmethod
    def _name_words(cls, v: str) -> str:
        if not 2 <= len(v.split()) <= 5:
            raise ValueError("name must be 2-5 words")
        return v

    @field_validator("price")
    @classmethod
    def _price_cents(cls, v: float) -> float:
        if round(v, 2) != v:
            raise ValueError("price must have at most 2 decimals")
        return v

    @field_validator("tags")
    @classmethod
    def _tags_lower(cls, v: list[str]) -> list[str]:
        if any(t != t.lower() or not t.strip() for t in v):
            raise ValueError("tags must be non-empty lowercase")
        return v

    @model_validator(mode="after")
    def _consistent(self) -> Self:
        if self.image != f"/images/{self.id}.svg":
            raise ValueError(f"image must be /images/{self.id}.svg")
        shoes = self.category == "shoes"
        if self.subcategory not in (SHOE_SUBCATEGORIES if shoes else CLOTHING_SUBCATEGORIES):
            raise ValueError(f"subcategory {self.subcategory!r} not valid for {self.category}")
        valid = SHOE_SIZES if shoes else CLOTHING_SIZES
        sizes = [v.size for v in self.variants]
        if any(s not in valid for s in sizes):
            raise ValueError(f"variant sizes must be in {valid} for {self.category}")
        if len(set(sizes)) != len(sizes):
            raise ValueError("duplicate variant sizes")
        return self


class ProductCard(BaseModel):
    id: str
    name: str
    category: Category
    subcategory: str
    color: str
    price: float
    image: str
    sizes_in_stock: list[str]
    highlight_size: str | None = None


def to_card(p: Product, size: str | None = None) -> ProductCard:
    return ProductCard(
        id=p.id, name=p.name, category=p.category, subcategory=p.subcategory,
        color=p.color, price=p.price, image=p.image,
        sizes_in_stock=[v.size for v in p.variants if v.stock > 0],
        highlight_size=size,
    )
