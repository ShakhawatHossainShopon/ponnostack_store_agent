"""Full & single-supplier scan pipeline with diff detection (stock-out, new, price change)."""

from __future__ import annotations

import json
import threading
from typing import Any, Callable
import httpx

from adapters.registry import get_active_adapters
from core.config import (
    PONNOSTACK_STORE_API_KEY,
    PONNOSTACK_STORE_CATALOG_PUSH_URL,
    PONNOSTACK_STORE_PUSH_URL,
)
from core.database import (
    compute_scan_diff,
    get_conn,
    get_previous_unified_snapshot,
    list_saved_categories,
    list_unified_categories,
    save_full_sync,
)
from core.models import RawProduct, SupplierCategory, SupplierFetchResult, UnifiedProduct
from core.product_merger import merge_products
from core.shopbase_hd import enrich_shopbase_hd_details


def _load_cached_by_supplier() -> tuple[dict[str, list[SupplierCategory]], dict[str, list[RawProduct]]]:
    with get_conn() as conn:
        raw_rows = conn.execute("SELECT * FROM raw_products").fetchall()
        cat_rows = list_saved_categories()

    cats_by_sup: dict[str, list[SupplierCategory]] = {}
    for c in cat_rows:
        cats_by_sup.setdefault(c["supplier_id"], []).append(
            SupplierCategory(
                supplier_id=c["supplier_id"],
                supplier_name=c["supplier_name"],
                name=c["name"],
                slug=c["slug"] or "",
                url=c["url"] or "",
                product_count=c["product_count"],
                unified_category=c["unified_category"] or "",
                unified_category_slug=c["unified_category_slug"] or "",
            )
        )

    prods_by_sup: dict[str, list[RawProduct]] = {}
    for r in raw_rows:
        prods_by_sup.setdefault(r["supplier_id"], []).append(
            RawProduct(
                supplier_id=r["supplier_id"],
                supplier_name=r["supplier_name"],
                supplier_product_id=r["supplier_product_id"],
                sku=r["sku"] or "",
                raw_name=r["raw_name"],
                clean_name=r["clean_name"],
                description=r["description"] or "",
                raw_category=r["raw_category"] or "",
                unified_category=r["unified_category"],
                unified_category_slug=r["unified_category_slug"],
                wholesale_price=float(r["wholesale_price"]),
                retail_price=float(r["retail_price"]),
                price_status=r["price_status"],
                in_stock=bool(r["in_stock"]),
                stock_qty=r["stock_qty"],
                rating=float(r["rating"]),
                review_count=int(r["review_count"]),
                images=json.loads(r["images_json"] or "[]"),
                product_url=r["product_url"] or "",
                variants=json.loads(r["variants_json"] or "[]"),
            )
        )
    return cats_by_sup, prods_by_sup


def push_catalog_to_store(
    unified_categories: list[dict[str, Any]],
    unified_products: list[UnifiedProduct],
    scan_run: dict[str, Any] | None = None,
    scan_events: list[dict[str, Any]] | None = None,
    batch_size: int = 500,
) -> dict[str, Any]:
    """Push merged categories, products, and scan diff events to PonnoStack_Store in safe batches."""
    if not PONNOSTACK_STORE_CATALOG_PUSH_URL:
        return {"pushed": False, "reason": "PONNOSTACK_STORE_CATALOG_PUSH_URL not configured"}

    headers = {"Content-Type": "application/json"}
    if PONNOSTACK_STORE_API_KEY:
        headers["X-API-Key"] = PONNOSTACK_STORE_API_KEY

    total = len(unified_products)
    batches_sent = 0

    try:
        with httpx.Client(timeout=45.0) as client:
            if total == 0:
                resp = client.post(
                    PONNOSTACK_STORE_CATALOG_PUSH_URL,
                    json={
                        "mode": "replace",
                        "unified_categories": unified_categories,
                        "products": [],
                        "scan_run": scan_run,
                        "scan_events": (scan_events or [])[:300],
                    },
                    headers=headers,
                )
                return {
                    "pushed": resp.is_success,
                    "status_code": resp.status_code,
                    "batches": 1,
                    "total_products": 0,
                }

            for start in range(0, total, batch_size):
                chunk = unified_products[start : start + batch_size]
                payload: dict[str, Any] = {
                    "mode": "replace" if start == 0 else "append",
                    "products": [p.model_dump() for p in chunk],
                }
                if start == 0:
                    payload["unified_categories"] = unified_categories
                    if scan_run is not None:
                        payload["scan_run"] = scan_run
                    if scan_events is not None:
                        payload["scan_events"] = scan_events[:300]
                resp = client.post(PONNOSTACK_STORE_CATALOG_PUSH_URL, json=payload, headers=headers)
                if not resp.is_success:
                    return {
                        "pushed": False,
                        "status_code": resp.status_code,
                        "error": resp.text[:300],
                        "batches_sent": batches_sent,
                    }
                batches_sent += 1

        return {
            "pushed": True,
            "status_code": 200,
            "batches": batches_sent,
            "total_products": total,
            "categories_count": len(unified_categories),
        }
    except Exception as exc:
        return {"pushed": False, "error": str(exc), "batches_sent": batches_sent}


def remerge_and_push_cached() -> dict[str, Any]:
    """Re-run cleansing/merging on cached SQLite raw_products and push to XAMPP."""
    prev_snapshot = get_previous_unified_snapshot()
    cats_by_sup, prods_by_sup = _load_cached_by_supplier()

    supplier_results: list[SupplierFetchResult] = []
    raw_products: list[RawProduct] = []
    for adapter in get_active_adapters():
        s_cats = cats_by_sup.get(adapter.supplier_id, [])
        s_prods = prods_by_sup.get(adapter.supplier_id, [])
        raw_products.extend(s_prods)
        supplier_results.append(
            SupplierFetchResult(
                supplier_id=adapter.supplier_id,
                supplier_name=adapter.supplier_name,
                fetch_mode=adapter.fetch_mode,
                status="OK",
                source_url=adapter.source_url,
                categories_count=len(s_cats),
                products_count=len(s_prods),
                categories=s_cats,
                products=s_prods,
            )
        )

    unified_products, duplicates_merged = merge_products(raw_products)
    hd_stats = enrich_shopbase_hd_details(unified_products)
    scan_events, diff_counts = compute_scan_diff(prev_snapshot, unified_products)

    stats = save_full_sync(
        supplier_results=supplier_results,
        raw_products=raw_products,
        unified_products=unified_products,
        duplicates_merged=duplicates_merged,
        scope="remerge_cached",
        scan_events=scan_events,
        diff_counts=diff_counts,
    )

    u_cats = list_unified_categories()
    push_res = push_catalog_to_store(
        u_cats,
        unified_products,
        scan_run=stats,
        scan_events=scan_events,
    )

    return {
        "ok": True,
        "stats": stats,
        "hd_enrichment": hd_stats,
        "events_count": len(scan_events),
        "catalog_push": push_res,
    }


class ScanCancelledError(RuntimeError):
    """Raised when a running scan is cancelled by the user."""


def run_full_sync(
    include_products: bool = True,
    supplier_filter: str | None = None,
    progress_cb: Callable[[dict[str, Any]], None] | None = None,
    cancel_event: threading.Event | None = None,
) -> dict[str, Any]:
    """Run live scan for all suppliers (or one specific supplier_id), detect changes, save & push."""
    adapters = get_active_adapters()
    target_id = (supplier_filter or "").strip().lower()
    if target_id in ("", "all"):
        target_id = ""

    steps: list[dict[str, Any]] = []
    for a in adapters:
        is_target = (not target_id) or (a.supplier_id == target_id)
        steps.append(
            {
                "key": a.supplier_id,
                "label": f"{a.supplier_name} ({a.fetch_mode})",
                "status": "pending" if is_target else "cached",
                "detail": "অপেক্ষমান..." if is_target else "ক্যাশ থেকে নেওয়া হবে",
            }
        )
    steps.append({"key": "merge_hd", "label": "ভ্যারিয়েন্ট মার্জ ও HD ছবি", "status": "pending", "detail": "অপেক্ষমান..."})
    steps.append({"key": "mysql_sync", "label": "MySQL স্টোর সিঙ্ক ও ডিফ", "status": "pending", "detail": "অপেক্ষমান..."})

    def _emit(pct: int, label: str, stage: str) -> None:
        if progress_cb is not None:
            progress_cb(
                {
                    "progress_pct": pct,
                    "stage": stage,
                    "stage_label": label,
                    "steps": [dict(s) for s in steps],
                }
            )

    def _set_step(key: str, status: str, detail: str) -> None:
        for s in steps:
            if s["key"] == key:
                s["status"] = status
                s["detail"] = detail
                break

    def _check_cancel() -> None:
        if cancel_event is not None and cancel_event.is_set():
            raise ScanCancelledError("ইউজার স্ক্যানটি বন্ধ করেছেন।")

    _emit(5, "স্ক্যান প্রস্তুত হচ্ছে — পূর্বের স্ন্যাপশট লোড করা হচ্ছে...", "INIT")
    _check_cancel()

    prev_snapshot = get_previous_unified_snapshot()
    cached_cats, cached_prods = _load_cached_by_supplier()

    supplier_results: list[SupplierFetchResult] = []
    total_adapters = max(1, len(adapters))
    for idx, adapter in enumerate(adapters):
        _check_cancel()
        base_pct = 10 + int((idx / total_adapters) * 55)
        done_pct = 10 + int(((idx + 1) / total_adapters) * 55)

        if target_id and adapter.supplier_id != target_id:
            s_cats = cached_cats.get(adapter.supplier_id, [])
            s_prods = cached_prods.get(adapter.supplier_id, [])
            supplier_results.append(
                SupplierFetchResult(
                    supplier_id=adapter.supplier_id,
                    supplier_name=adapter.supplier_name,
                    fetch_mode=adapter.fetch_mode,
                    status="CACHED",
                    source_url=adapter.source_url,
                    categories_count=len(s_cats),
                    products_count=len(s_prods),
                    categories=s_cats,
                    products=s_prods,
                )
            )
            _set_step(adapter.supplier_id, "cached", f"ক্যাশড ({len(s_prods)} টি)")
            _emit(done_pct, f"{adapter.supplier_name} ক্যাশ রাখা হয়েছে ({len(s_prods)} টি)", "FETCH_SUPPLIER")
        else:
            _set_step(adapter.supplier_id, "running", "সাপ্লায়ার ডাটা সংগ্রহ চলছে...")
            _emit(base_pct, f"{adapter.supplier_name} থেকে লাইভ প্রোডাক্ট স্ক্যান চলছে...", "FETCH_SUPPLIER")
            res = adapter.fetch_all(include_products=include_products)
            if res.status == "ERROR" and cached_prods.get(adapter.supplier_id):
                res.categories = cached_cats.get(adapter.supplier_id, [])
                res.products = cached_prods.get(adapter.supplier_id, [])
                res.categories_count = len(res.categories)
                res.products_count = len(res.products)
                _set_step(adapter.supplier_id, "error", f"ত্রুটি (ক্যাশ {len(res.products)} টি রাখা হয়েছে)")
            elif res.status == "ERROR":
                _set_step(adapter.supplier_id, "error", (res.error or "সংযোগ ত্রুটি")[:60])
            else:
                _set_step(adapter.supplier_id, "done", f"{res.products_count} টি প্রোডাক্ট ({res.categories_count} ক্যাটাগরি)")
            supplier_results.append(res)
            _emit(done_pct, f"{adapter.supplier_name} সম্পন্ন — {res.products_count} টি প্রোডাক্ট পাওয়া গেছে", "FETCH_SUPPLIER")

    _check_cancel()
    raw_products: list[RawProduct] = []
    for res in supplier_results:
        raw_products.extend(res.products)

    _set_step("merge_hd", "running", f"{len(raw_products)} টি র-পণ্য মার্জ হচ্ছে...")
    _emit(72, f"মোট {len(raw_products)} টি পণ্য ক্লিনজিং ও ভ্যারিয়েন্ট মার্জ চলছে...", "MERGE")
    unified_products, duplicates_merged = merge_products(raw_products)

    _check_cancel()
    _set_step("merge_hd", "running", f"{len(unified_products)} টি পণ্যের HD ছবি ও বিবরণ যাচাই চলছে...")
    _emit(82, f"{len(unified_products)} টি ইউনিফাইড পণ্যের HD ছবি ও সাইজ আপগ্রেড চলছে...", "HD_ENRICH")
    hd_stats = enrich_shopbase_hd_details(unified_products)
    _set_step("merge_hd", "done", f"{len(unified_products)} টি ইউনিফাইড · {hd_stats.get('images_upgraded', 0)} HD ছবি")

    _check_cancel()
    _set_step("mysql_sync", "running", "পরিবর্তন বিশ্লেষণ ও MySQL সিঙ্ক চলছে...")
    _emit(90, "নতুন পণ্য, স্টক আউট ও দাম পরিবর্তন বিশ্লেষণ করা হচ্ছে...", "DIFF_SAVE")
    scan_events, diff_counts = compute_scan_diff(prev_snapshot, unified_products)

    scope = target_id if target_id else "all"
    stats = save_full_sync(
        supplier_results=supplier_results,
        raw_products=raw_products,
        unified_products=unified_products,
        duplicates_merged=duplicates_merged,
        scope=scope,
        scan_events=scan_events,
        diff_counts=diff_counts,
    )

    _emit(95, "MySQL ডাটাবেসে প্রোডাক্ট ও ক্যাটাগরি পুশ করা হচ্ছে...", "MYSQL_PUSH")
    push_results: dict[str, Any] = {}
    headers = {"Content-Type": "application/json"}
    if PONNOSTACK_STORE_API_KEY:
        headers["X-API-Key"] = PONNOSTACK_STORE_API_KEY

    if PONNOSTACK_STORE_PUSH_URL:
        flat_categories = [c.model_dump() for r in supplier_results for c in r.categories]
        try:
            with httpx.Client(timeout=20.0) as client:
                resp = client.post(
                    PONNOSTACK_STORE_PUSH_URL,
                    json={
                        "suppliers": [
                            {
                                "supplier_id": r.supplier_id,
                                "supplier_name": r.supplier_name,
                                "status": r.status,
                                "source_url": r.source_url,
                                "categories_count": r.categories_count,
                                "error": r.error,
                            }
                            for r in supplier_results
                        ],
                        "categories": flat_categories,
                    },
                    headers=headers,
                )
                push_results["categories_push"] = {"pushed": resp.is_success, "status_code": resp.status_code}
        except Exception as exc:
            push_results["categories_push"] = {"pushed": False, "error": str(exc)}

    if include_products:
        push_results["catalog_push"] = push_catalog_to_store(
            list_unified_categories(),
            unified_products,
            scan_run=stats,
            scan_events=scan_events,
        )

    pushed_ok = bool((push_results.get("catalog_push") or {}).get("pushed", True))
    _set_step(
        "mysql_sync",
        "done" if pushed_ok else "error",
        f"সিঙ্ক সম্পন্ন ({stats.get('unified_products_count', 0)} টি · +{stats.get('new_products_count', 0)} নতুন)"
        if pushed_ok
        else "MySQL পুশ ব্যর্থ",
    )
    _emit(100, "স্ক্যান ও MySQL সিঙ্ক সফলভাবে সম্পন্ন হয়েছে!", "COMPLETED")

    return {
        "ok": True,
        "stats": stats,
        "hd_enrichment": hd_stats,
        "events_count": len(scan_events),
        "steps": steps,
        "suppliers": [
            {
                "supplier_id": r.supplier_id,
                "supplier_name": r.supplier_name,
                "fetch_mode": r.fetch_mode,
                "status": r.status,
                "categories_count": r.categories_count,
                "products_count": r.products_count,
                "error": r.error,
            }
            for r in supplier_results
        ],
        "push_results": push_results,
    }
