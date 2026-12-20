from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.catalog import all_products
from app.config import settings
from app.routers import products


@asynccontextmanager
async def lifespan(_: FastAPI) -> AsyncIterator[None]:
    all_products()  # fail on boot if the data file is broken
    yield


app = FastAPI(title="Agent Commerce", lifespan=lifespan)
app.include_router(products.router)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origin_list,
    allow_methods=["GET", "POST"],
    allow_headers=["Content-Type"],
    allow_credentials=False,
)


@app.get("/api/health")
def health() -> dict[str, bool]:
    return {"ok": True}
