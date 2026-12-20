"""FastAPI boilerplate entrypoint for PonnoStack Store Agent (:5070)."""

from __future__ import annotations

from contextlib import asynccontextmanager
from fastapi import FastAPI, Query
import uvicorn

from adapters.registry import get_active_adapters
from core.config import AGENT_HOST, AGENT_PORT, VERSION
from core.database import init_db, list_saved_categories
from services.category_service import fetch_all_supplier_categories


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
                "configured": bool(a.source_url),
                "source_url": a.source_url,
            }
            for a in get_active_adapters()
        ]
    }


@app.post("/categories/fetch")
def fetch_categories():
    return fetch_all_supplier_categories()


@app.get("/categories")
def get_categories(supplier_id: str | None = Query(default=None)):
    items = list_saved_categories(supplier_id=supplier_id)
    return {"count": len(items), "categories": items}


if __name__ == "__main__":
    uvicorn.run("main:app", host=AGENT_HOST, port=AGENT_PORT, reload=False)
