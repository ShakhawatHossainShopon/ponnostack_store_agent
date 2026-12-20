"""FastAPI entrypoint for PonnoStack Store Agent (:5070)."""

from __future__ import annotations

from contextlib import asynccontextmanager
from fastapi import FastAPI, Query
import uvicorn

from adapters.registry import get_active_adapters
from core.config import AGENT_HOST, AGENT_PORT, VERSION
from core.database import init_db, list_saved_categories, list_unified_categories, list_unified_products
from services.sync_service import run_full_sync


@asynccontextmanager
async def lifespan(_: FastAPI):
    init_db()
    yield


app = FastAPI(
    title="PonnoStack Store Agent",
    version=VERSION,
    lifespan=lifespan,
)


@app.get("/health")
def health():
    return {
        "service": "ponnostack_store_agent",
        "version": VERSION,
        "status": "ONLINE",
        "suppliers_count": len(get_active_adapters()),
    }


@app.get("/suppliers")
def list_suppliers():
    return {
        "suppliers": [
            {
                "supplier_id": a.supplier_id,
                "supplier_name": a.supplier_name,
                "fetch_mode": a.fetch_mode,
                "configured": bool(a.source_url),
                "source_url": a.source_url,
            }
            for a in get_active_adapters()
        ]
    }


@app.post("/sync")
def trigger_sync(categories_only: bool = Query(default=False)):
    return run_full_sync(include_products=not categories_only)


@app.get("/categories")
def get_unified_categories():
    cats = list_unified_categories()
    return {"count": len(cats), "categories": cats}


@app.get("/categories/raw")
def get_raw_categories(supplier_id: str | None = Query(default=None)):
    cats = list_saved_categories(supplier_id=supplier_id)
    return {"count": len(cats), "categories": cats}


@app.get("/products")
def get_products(
    category: str | None = Query(default=None),
    supplier: str | None = Query(default=None),
    search: str | None = Query(default=None),
    in_stock_only: bool = Query(default=False),
    limit: int = Query(default=50, ge=1, le=500),
):
    items = list_unified_products(
        category_slug=category,
        supplier_id=supplier,
        search=search,
        in_stock_only=in_stock_only,
        limit=limit,
    )
    return {"count": len(items), "products": items}


if __name__ == "__main__":
    uvicorn.run("main:app", host=AGENT_HOST, port=AGENT_PORT, reload=False)
