"""End-to-end dropshipper aggregation, ML deduplication, and BD market ranking pipeline."""

from __future__ import annotations

import uuid
from typing import Any
import httpx

from adapters.registry import get_active_adapters
from ai.market_ranker import rank_products_for_bd_market
from core.config import PONNOSTACK_STORE_API_KEY, PONNOSTACK_STORE_PUSH_URL
from core.database import (
    init_db,
    replace_unified_catalog,
    save_sync_run_finish,
    save_sync_run_start,
)
from core.extractor import extract_missing_variants_and_attrs
from core.models import CanonicalProduct, UnifiedProduct
from ml.deduplicator import deduplicate_and_select_winners


def _push_to_storefront(products: list[UnifiedProduct]) -> dict[str, Any]:
    """Push unified ranked products to ponnostack.shop PHP/MySQL API if configured."""
    if not PONNOSTACK_STORE_PUSH_URL:
        return {"pushed": False, "reason": "PONNOSTACK_STORE_PUSH_URL not configured"}

    headers = {"Content-Type": "application/json"}
    if PONNOSTACK_STORE_API_KEY:
        headers["X-Store-Key"] = PONNOSTACK_STORE_API_KEY

    payload = {"products": [p.model_dump() for p in products]}
    with httpx.Client(timeout=30.0) as client:
        resp = client.post(PONNOSTACK_STORE_PUSH_URL, json=payload, headers=headers)
        resp.raise_for_status()
        return {"pushed": True, "status_code": resp.status_code, "response": resp.json()}


def run_sync_pipeline(trigger_type: str = "MANUAL") -> dict[str, Any]:
    """Execute full supplier fetch -> normalize -> ML dedupe -> BD rank -> persist."""
    init_db()
    run_id = f"SYNC-{uuid.uuid4().hex[:8].upper()}"
    save_sync_run_start(run_id, trigger_type)

    adapters = get_active_adapters()
    canonical_products: list[CanonicalProduct] = []
    supplier_stats: list[dict[str, Any]] = []

    try:
        for adapter in adapters:
            raw_items = adapter.fetch_raw_products()
            normalized_count = 0
            for raw in raw_items:
                c_prod = adapter.normalize(raw)
                c_prod = extract_missing_variants_and_attrs(c_prod)
                canonical_products.append(c_prod)
                normalized_count += 1
            supplier_stats.append(
                {
                    "supplier_id": adapter.supplier_id,
                    "supplier_name": adapter.supplier_name,
                    "fetched": normalized_count,
                    "mode": "LIVE_API" if adapter.api_url else "SANDBOX_FEED",
                }
            )

        unified, duplicates_merged, oos_skipped = deduplicate_and_select_winners(canonical_products)
        ranked = rank_products_for_bd_market(unified)
        replace_unified_catalog(ranked)

        push_result = _push_to_storefront(ranked)
        summary = {
            "suppliers": supplier_stats,
            "push_result": push_result,
            "categories": sorted({p.category for p in ranked}),
        }
        save_sync_run_finish(
            run_id=run_id,
            status="COMPLETED",
            suppliers_count=len(adapters),
            raw_count=len(canonical_products),
            unified_count=len(ranked),
            duplicates_merged=duplicates_merged,
            out_of_stock_skipped=oos_skipped,
            summary=summary,
        )
        return {
            "ok": True,
            "run_id": run_id,
            "suppliers_count": len(adapters),
            "raw_products_count": len(canonical_products),
            "unified_products_count": len(ranked),
            "duplicates_merged": duplicates_merged,
            "out_of_stock_skipped": oos_skipped,
            "summary": summary,
        }
    except Exception as exc:
        save_sync_run_finish(
            run_id=run_id,
            status="ERROR",
            suppliers_count=len(adapters),
            raw_count=len(canonical_products),
            unified_count=0,
            duplicates_merged=0,
            out_of_stock_skipped=0,
            summary={"error": str(exc)},
        )
        return {"ok": False, "run_id": run_id, "error": str(exc)}
