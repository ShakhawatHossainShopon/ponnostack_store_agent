"""FastAPI entrypoint for PonnoStack Store Agent (Core-VPS compatible on :5070)."""

from __future__ import annotations

from contextlib import asynccontextmanager
from fastapi import FastAPI, Query
import uvicorn

from adapters.registry import get_active_adapters
from core.config import AGENT_HOST, AGENT_PORT, SCHEDULE_MORNING, SCHEDULE_NIGHT, VERSION
from core.database import get_categories_summary, get_latest_sync_run, init_db, query_unified_products
from services.pipeline_service import run_sync_pipeline
from services.scheduler_service import start_scheduler, stop_scheduler


@asynccontextmanager
async def lifespan(_: FastAPI):
    init_db()
    start_scheduler()
    try:
        yield
    finally:
        stop_scheduler()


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
        "adapters_count": len(get_active_adapters()),
        "schedule_bdt": [SCHEDULE_MORNING, SCHEDULE_NIGHT],
    }


@app.post("/sync/run")
def trigger_sync():
    return run_sync_pipeline(trigger_type="MANUAL_API")


@app.get("/sync/status")
def sync_status():
    return {"latest_run": get_latest_sync_run()}


@app.get("/categories")
def list_categories():
    return {"categories": get_categories_summary()}


@app.get("/products")
def list_products(
    category: str | None = Query(default=None),
    search: str | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=200),
):
    items = query_unified_products(category=category, search=search, limit=limit)
    return {"count": len(items), "products": items}


if __name__ == "__main__":
    uvicorn.run("main:app", host=AGENT_HOST, port=AGENT_PORT, reload=False)
