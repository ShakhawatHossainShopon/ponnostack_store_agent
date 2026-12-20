"""Simple category-fetching service across all 4 dropshipper adapters."""

from __future__ import annotations

from typing import Any
import httpx

from adapters.registry import get_active_adapters
from core.config import PONNOSTACK_STORE_API_KEY, PONNOSTACK_STORE_PUSH_URL
from core.database import save_fetch_results


def fetch_all_supplier_categories() -> dict[str, Any]:
    adapters = get_active_adapters()
    results = [adapter.fetch_categories() for adapter in adapters]
    save_fetch_results(results)

    flat_categories: list[dict[str, Any]] = []
    for res in results:
        for cat in res.categories:
            flat_categories.append(cat.model_dump())

    push_result: dict[str, Any] = {"pushed": False, "reason": "PONNOSTACK_STORE_PUSH_URL not configured"}
    if PONNOSTACK_STORE_PUSH_URL:
        headers = {"Content-Type": "application/json"}
        if PONNOSTACK_STORE_API_KEY:
            headers["X-API-Key"] = PONNOSTACK_STORE_API_KEY
        try:
            with httpx.Client(timeout=20.0) as client:
                resp = client.post(
                    PONNOSTACK_STORE_PUSH_URL,
                    json={
                        "suppliers": [r.model_dump() for r in results],
                        "categories": flat_categories,
                    },
                    headers=headers,
                )
                push_result = {
                    "pushed": resp.is_success,
                    "status_code": resp.status_code,
                    "response": resp.json() if resp.headers.get("content-type", "").startswith("application/json") else resp.text,
                }
        except Exception as exc:
            push_result = {"pushed": False, "error": str(exc)}

    return {
        "ok": True,
        "suppliers_count": len(results),
        "total_categories": len(flat_categories),
        "suppliers": [r.model_dump() for r in results],
        "push_result": push_result,
    }
