"""SQLite WAL persistence for categories, raw products, unified products, and scan diff logs."""

from __future__ import annotations

from datetime import datetime, timezone
import json
import sqlite3
from typing import Any

from core.config import DB_PATH
from core.models import RawProduct, SupplierFetchResult, UnifiedProduct


def get_conn() -> sqlite3.Connection:
    conn = sqlite3.connect(DB_PATH, timeout=30.0)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL;")
    return conn


def get_fixed_profit_bdt(default: float = 150.0) -> float:
    try:
        with get_conn() as conn:
            conn.execute(
                "CREATE TABLE IF NOT EXISTS agent_settings (key TEXT PRIMARY KEY, value TEXT NOT NULL, updated_at TEXT NOT NULL)"
            )
            row = conn.execute("SELECT value FROM agent_settings WHERE key = 'fixed_profit_bdt'").fetchone()
            if row:
                val = float(row["value"])
                if val >= 0:
                    return round(val, 2)
    except Exception:
        pass
    return default


def set_fixed_profit_bdt(amount: float) -> float:
    clean = round(max(0.0, float(amount)), 2)
    now_iso = datetime.now(timezone.utc).isoformat()
    with get_conn() as conn:
        conn.execute(
            "CREATE TABLE IF NOT EXISTS agent_settings (key TEXT PRIMARY KEY, value TEXT NOT NULL, updated_at TEXT NOT NULL)"
        )
        conn.execute(
            "INSERT OR REPLACE INTO agent_settings (key, value, updated_at) VALUES ('fixed_profit_bdt', ?, ?)",
            (str(clean), now_iso),
        )
        # Keep cached raw & unified retail_price in sync for priced products
        conn.execute(
            "UPDATE raw_products SET retail_price = ROUND(wholesale_price + ?, 2) WHERE wholesale_price > 0",
            (clean,),
        )
        conn.execute(
            "UPDATE unified_products SET retail_price = ROUND(wholesale_price + ?, 2) WHERE wholesale_price > 0",
            (clean,),
        )
    return clean


def init_db() -> None:
    with get_conn() as conn:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS agent_settings (
                key TEXT PRIMARY KEY,
                value TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS supplier_categories (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                supplier_id TEXT NOT NULL,
                supplier_name TEXT NOT NULL,
                name TEXT NOT NULL,
                slug TEXT DEFAULT '',
                url TEXT DEFAULT '',
                product_count INTEGER,
                unified_category TEXT DEFAULT '',
                unified_category_slug TEXT DEFAULT '',
                fetched_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS unified_categories (
                slug TEXT PRIMARY KEY,
                name TEXT NOT NULL,
                raw_categories_count INTEGER NOT NULL DEFAULT 0,
                raw_categories_json TEXT NOT NULL DEFAULT '[]',
                products_count INTEGER NOT NULL DEFAULT 0,
                in_stock_count INTEGER NOT NULL DEFAULT 0,
                updated_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS raw_products (
                supplier_id TEXT NOT NULL,
                supplier_product_id TEXT NOT NULL,
                supplier_name TEXT NOT NULL,
                sku TEXT DEFAULT '',
                raw_name TEXT NOT NULL,
                clean_name TEXT NOT NULL,
                description TEXT DEFAULT '',
                raw_category TEXT DEFAULT '',
                unified_category TEXT NOT NULL,
                unified_category_slug TEXT NOT NULL,
                wholesale_price REAL NOT NULL DEFAULT 0,
                retail_price REAL NOT NULL DEFAULT 0,
                price_status TEXT NOT NULL DEFAULT 'AVAILABLE',
                in_stock INTEGER NOT NULL DEFAULT 1,
                stock_qty INTEGER,
                rating REAL NOT NULL DEFAULT 0,
                review_count INTEGER NOT NULL DEFAULT 0,
                images_json TEXT NOT NULL DEFAULT '[]',
                product_url TEXT DEFAULT '',
                variants_json TEXT NOT NULL DEFAULT '[]',
                fetched_at TEXT NOT NULL,
                PRIMARY KEY (supplier_id, supplier_product_id)
            );

            CREATE TABLE IF NOT EXISTS unified_products (
                unified_id TEXT PRIMARY KEY,
                name TEXT NOT NULL,
                description TEXT DEFAULT '',
                category TEXT NOT NULL,
                category_slug TEXT NOT NULL,
                winner_supplier_id TEXT NOT NULL,
                winner_supplier_name TEXT NOT NULL,
                winner_product_url TEXT DEFAULT '',
                winner_sku TEXT DEFAULT '',
                wholesale_price REAL NOT NULL DEFAULT 0,
                retail_price REAL NOT NULL DEFAULT 0,
                price_status TEXT NOT NULL DEFAULT 'AVAILABLE',
                in_stock INTEGER NOT NULL DEFAULT 1,
                stock_qty INTEGER,
                rating REAL NOT NULL DEFAULT 0,
                review_count INTEGER NOT NULL DEFAULT 0,
                images_json TEXT NOT NULL DEFAULT '[]',
                variants_json TEXT NOT NULL DEFAULT '[]',
                supplier_count INTEGER NOT NULL DEFAULT 1,
                suppliers_json TEXT NOT NULL DEFAULT '[]',
                updated_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS sync_runs (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                scope TEXT NOT NULL DEFAULT 'all',
                suppliers_count INTEGER NOT NULL DEFAULT 0,
                raw_categories_count INTEGER NOT NULL DEFAULT 0,
                unified_categories_count INTEGER NOT NULL DEFAULT 0,
                raw_products_count INTEGER NOT NULL DEFAULT 0,
                unified_products_count INTEGER NOT NULL DEFAULT 0,
                duplicates_merged INTEGER NOT NULL DEFAULT 0,
                in_stock_count INTEGER NOT NULL DEFAULT 0,
                out_of_stock_count INTEGER NOT NULL DEFAULT 0,
                new_products_count INTEGER NOT NULL DEFAULT 0,
                stock_out_events_count INTEGER NOT NULL DEFAULT 0,
                back_in_stock_count INTEGER NOT NULL DEFAULT 0,
                price_changes_count INTEGER NOT NULL DEFAULT 0,
                summary_json TEXT NOT NULL DEFAULT '{}',
                synced_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS scan_events (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                run_id INTEGER NOT NULL,
                event_type TEXT NOT NULL,
                unified_id TEXT NOT NULL,
                product_name TEXT NOT NULL,
                category TEXT NOT NULL DEFAULT '',
                supplier_name TEXT NOT NULL DEFAULT '',
                product_url TEXT DEFAULT '',
                old_value TEXT DEFAULT '',
                new_value TEXT DEFAULT '',
                created_at TEXT NOT NULL
            );
            """
        )
        # Migrate older columns safely
        sync_cols = {r["name"] for r in conn.execute("PRAGMA table_info(sync_runs)").fetchall()}
        migrations = [
            ("scope", "TEXT NOT NULL DEFAULT 'all'"),
            ("new_products_count", "INTEGER NOT NULL DEFAULT 0"),
            ("stock_out_events_count", "INTEGER NOT NULL DEFAULT 0"),
            ("back_in_stock_count", "INTEGER NOT NULL DEFAULT 0"),
            ("price_changes_count", "INTEGER NOT NULL DEFAULT 0"),
        ]
        for col, ddl in migrations:
            if col not in sync_cols:
                conn.execute(f"ALTER TABLE sync_runs ADD COLUMN {col} {ddl}")


def get_previous_unified_snapshot() -> dict[str, dict[str, Any]]:
    with get_conn() as conn:
        rows = conn.execute(
            """
            SELECT unified_id, name, category, winner_supplier_id, winner_supplier_name,
                   winner_product_url, wholesale_price, retail_price, in_stock
            FROM unified_products
            """
        ).fetchall()
    return {r["unified_id"]: dict(r) for r in rows}


def compute_scan_diff(
    prev_map: dict[str, dict[str, Any]],
    new_products: list[UnifiedProduct],
) -> tuple[list[dict[str, Any]], dict[str, int]]:
    """Detect NEW_PRODUCT, STOCK_OUT, BACK_IN_STOCK, and PRICE_CHANGE events."""
    events: list[dict[str, Any]] = []
    counts = {
        "new_products_count": 0,
        "stock_out_events_count": 0,
        "back_in_stock_count": 0,
        "price_changes_count": 0,
    }
    if not prev_map:
        return events, counts

    new_ids: set[str] = set()
    for p in new_products:
        new_ids.add(p.unified_id)
        old = prev_map.get(p.unified_id)
        if old is None:
            counts["new_products_count"] += 1
            events.append(
                {
                    "event_type": "NEW_PRODUCT",
                    "unified_id": p.unified_id,
                    "product_name": p.name,
                    "category": p.category,
                    "supplier_name": p.winner_supplier_name,
                    "product_url": p.winner_product_url,
                    "old_value": "—",
                    "new_value": f"৳{int(p.retail_price)}" if p.retail_price > 0 else "Locked",
                }
            )
            continue

        old_stock = bool(old["in_stock"])
        if old_stock and not p.in_stock:
            counts["stock_out_events_count"] += 1
            events.append(
                {
                    "event_type": "STOCK_OUT",
                    "unified_id": p.unified_id,
                    "product_name": p.name,
                    "category": p.category,
                    "supplier_name": p.winner_supplier_name,
                    "product_url": p.winner_product_url,
                    "old_value": "In Stock",
                    "new_value": "Out of Stock",
                }
            )
        elif (not old_stock) and p.in_stock:
            counts["back_in_stock_count"] += 1
            events.append(
                {
                    "event_type": "BACK_IN_STOCK",
                    "unified_id": p.unified_id,
                    "product_name": p.name,
                    "category": p.category,
                    "supplier_name": p.winner_supplier_name,
                    "product_url": p.winner_product_url,
                    "old_value": "Out of Stock",
                    "new_value": "In Stock",
                }
            )

        old_w = round(float(old["wholesale_price"]), 2)
        new_w = round(float(p.wholesale_price), 2)
        if old_w != new_w and (old_w > 0 or new_w > 0):
            counts["price_changes_count"] += 1
            events.append(
                {
                    "event_type": "PRICE_CHANGE",
                    "unified_id": p.unified_id,
                    "product_name": p.name,
                    "category": p.category,
                    "supplier_name": p.winner_supplier_name,
                    "product_url": p.winner_product_url,
                    "old_value": f"৳{int(old_w)}",
                    "new_value": f"৳{int(new_w)}",
                }
            )

    # Products that were previously in stock and completely disappeared from supplier feed = STOCK_OUT
    for old_id, old in prev_map.items():
        if old_id not in new_ids and bool(old["in_stock"]):
            counts["stock_out_events_count"] += 1
            events.append(
                {
                    "event_type": "STOCK_OUT",
                    "unified_id": old_id,
                    "product_name": old["name"],
                    "category": old["category"],
                    "supplier_name": old["winner_supplier_name"],
                    "product_url": old["winner_product_url"] or "",
                    "old_value": "In Stock",
                    "new_value": "Removed / Stock Out",
                }
            )

    return events, counts


def save_full_sync(
    supplier_results: list[SupplierFetchResult],
    raw_products: list[RawProduct],
    unified_products: list[UnifiedProduct],
    duplicates_merged: int,
    scope: str = "all",
    scan_events: list[dict[str, Any]] | None = None,
    diff_counts: dict[str, int] | None = None,
) -> dict[str, Any]:
    now = datetime.now(timezone.utc).isoformat()
    scan_events = scan_events or []
    diff_counts = diff_counts or {
        "new_products_count": 0,
        "stock_out_events_count": 0,
        "back_in_stock_count": 0,
        "price_changes_count": 0,
    }

    cat_map: dict[str, dict[str, Any]] = {}
    for res in supplier_results:
        for cat in res.categories:
            slug = cat.unified_category_slug or "other"
            name = cat.unified_category or "Other"
            entry = cat_map.setdefault(
                slug,
                {
                    "slug": slug,
                    "name": name,
                    "raw_sources": [],
                    "products_count": 0,
                    "in_stock_count": 0,
                },
            )
            entry["raw_sources"].append(
                {
                    "supplier_id": cat.supplier_id,
                    "supplier_name": cat.supplier_name,
                    "raw_name": cat.name,
                }
            )

    for up in unified_products:
        entry = cat_map.setdefault(
            up.category_slug,
            {
                "slug": up.category_slug,
                "name": up.category,
                "raw_sources": [],
                "products_count": 0,
                "in_stock_count": 0,
            },
        )
        entry["products_count"] += 1
        if up.in_stock:
            entry["in_stock_count"] += 1

    in_stock_total = sum(1 for p in unified_products if p.in_stock)
    out_of_stock_total = len(unified_products) - in_stock_total
    raw_cat_total = sum(len(r.categories) for r in supplier_results)

    summary = {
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
        ]
    }

    with get_conn() as conn:
        conn.execute("DELETE FROM supplier_categories")
        for res in supplier_results:
            for cat in res.categories:
                conn.execute(
                    """
                    INSERT INTO supplier_categories (
                        supplier_id, supplier_name, name, slug, url, product_count,
                        unified_category, unified_category_slug, fetched_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        cat.supplier_id,
                        cat.supplier_name,
                        cat.name,
                        cat.slug,
                        cat.url,
                        cat.product_count,
                        cat.unified_category,
                        cat.unified_category_slug,
                        now,
                    ),
                )

        conn.execute("DELETE FROM unified_categories")
        for entry in cat_map.values():
            conn.execute(
                """
                INSERT INTO unified_categories (
                    slug, name, raw_categories_count, raw_categories_json,
                    products_count, in_stock_count, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    entry["slug"],
                    entry["name"],
                    len(entry["raw_sources"]),
                    json.dumps(entry["raw_sources"], ensure_ascii=False),
                    entry["products_count"],
                    entry["in_stock_count"],
                    now,
                ),
            )

        conn.execute("DELETE FROM raw_products")
        for rp in raw_products:
            conn.execute(
                """
                INSERT OR REPLACE INTO raw_products (
                    supplier_id, supplier_product_id, supplier_name, sku,
                    raw_name, clean_name, description, raw_category,
                    unified_category, unified_category_slug,
                    wholesale_price, retail_price, price_status,
                    in_stock, stock_qty, rating, review_count,
                    images_json, product_url, variants_json, fetched_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    rp.supplier_id,
                    rp.supplier_product_id,
                    rp.supplier_name,
                    rp.sku,
                    rp.raw_name,
                    rp.clean_name,
                    rp.description,
                    rp.raw_category,
                    rp.unified_category,
                    rp.unified_category_slug,
                    rp.wholesale_price,
                    rp.retail_price,
                    rp.price_status,
                    1 if rp.in_stock else 0,
                    rp.stock_qty,
                    rp.rating,
                    rp.review_count,
                    json.dumps(rp.images, ensure_ascii=False),
                    rp.product_url,
                    json.dumps(rp.variants, ensure_ascii=False),
                    now,
                ),
            )

        conn.execute("DELETE FROM unified_products")
        for up in unified_products:
            conn.execute(
                """
                INSERT INTO unified_products (
                    unified_id, name, description, category, category_slug,
                    winner_supplier_id, winner_supplier_name, winner_product_url, winner_sku,
                    wholesale_price, retail_price, price_status,
                    in_stock, stock_qty, rating, review_count,
                    images_json, variants_json, supplier_count, suppliers_json, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    up.unified_id,
                    up.name,
                    up.description,
                    up.category,
                    up.category_slug,
                    up.winner_supplier_id,
                    up.winner_supplier_name,
                    up.winner_product_url,
                    up.winner_sku,
                    up.wholesale_price,
                    up.retail_price,
                    up.price_status,
                    1 if up.in_stock else 0,
                    up.stock_qty,
                    up.rating,
                    up.review_count,
                    json.dumps(up.images, ensure_ascii=False),
                    json.dumps(up.variants, ensure_ascii=False),
                    up.supplier_count,
                    json.dumps([s.model_dump() for s in up.suppliers], ensure_ascii=False),
                    now,
                ),
            )

        cur = conn.execute(
            """
            INSERT INTO sync_runs (
                scope, suppliers_count, raw_categories_count, unified_categories_count,
                raw_products_count, unified_products_count, duplicates_merged,
                in_stock_count, out_of_stock_count,
                new_products_count, stock_out_events_count, back_in_stock_count, price_changes_count,
                summary_json, synced_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                scope,
                len(supplier_results),
                raw_cat_total,
                len(cat_map),
                len(raw_products),
                len(unified_products),
                duplicates_merged,
                in_stock_total,
                out_of_stock_total,
                diff_counts["new_products_count"],
                diff_counts["stock_out_events_count"],
                diff_counts["back_in_stock_count"],
                diff_counts["price_changes_count"],
                json.dumps(summary, ensure_ascii=False),
                now,
            ),
        )
        run_id = cur.lastrowid

        for ev in scan_events[:500]:
            conn.execute(
                """
                INSERT INTO scan_events (
                    run_id, event_type, unified_id, product_name, category,
                    supplier_name, product_url, old_value, new_value, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    run_id,
                    ev["event_type"],
                    ev["unified_id"],
                    ev["product_name"],
                    ev["category"],
                    ev["supplier_name"],
                    ev["product_url"],
                    ev["old_value"],
                    ev["new_value"],
                    now,
                ),
            )

    return {
        "run_id": run_id,
        "scope": scope,
        "suppliers_count": len(supplier_results),
        "raw_categories_count": raw_cat_total,
        "unified_categories_count": len(cat_map),
        "raw_products_count": len(raw_products),
        "unified_products_count": len(unified_products),
        "duplicates_merged": duplicates_merged,
        "in_stock_count": in_stock_total,
        "out_of_stock_count": out_of_stock_total,
        "new_products_count": diff_counts["new_products_count"],
        "stock_out_events_count": diff_counts["stock_out_events_count"],
        "back_in_stock_count": diff_counts["back_in_stock_count"],
        "price_changes_count": diff_counts["price_changes_count"],
        "synced_at": now,
    }


def list_unified_categories() -> list[dict[str, Any]]:
    with get_conn() as conn:
        rows = conn.execute(
            """
            SELECT slug, name, raw_categories_count, raw_categories_json,
                   products_count, in_stock_count, updated_at
            FROM unified_categories
            ORDER BY products_count DESC, name ASC
            """
        ).fetchall()
    out: list[dict[str, Any]] = []
    for r in rows:
        item = dict(r)
        item["raw_categories"] = json.loads(item.pop("raw_categories_json") or "[]")
        out.append(item)
    return out


def list_unified_products(
    category_slug: str | None = None,
    supplier_id: str | None = None,
    search: str | None = None,
    in_stock_only: bool = False,
    limit: int = 50,
) -> list[dict[str, Any]]:
    sql = "SELECT * FROM unified_products WHERE 1=1"
    params: list[Any] = []
    if category_slug:
        sql += " AND category_slug = ?"
        params.append(category_slug)
    if supplier_id:
        sql += " AND winner_supplier_id = ?"
        params.append(supplier_id)
    if search:
        sql += " AND (name LIKE ? OR description LIKE ? OR category LIKE ?)"
        like = f"%{search}%"
        params.extend([like, like, like])
    if in_stock_only:
        sql += " AND in_stock = 1"
    sql += " ORDER BY in_stock DESC, (wholesale_price > 0) DESC, supplier_count DESC, name ASC LIMIT ?"
    params.append(limit)

    with get_conn() as conn:
        rows = conn.execute(sql, params).fetchall()

    out: list[dict[str, Any]] = []
    for r in rows:
        item = dict(r)
        item["in_stock"] = bool(item["in_stock"])
        item["images"] = json.loads(item.pop("images_json") or "[]")
        item["variants"] = json.loads(item.pop("variants_json") or "[]")
        item["suppliers"] = json.loads(item.pop("suppliers_json") or "[]")
        out.append(item)
    return out


def list_saved_categories(supplier_id: str | None = None) -> list[dict[str, Any]]:
    sql = """
        SELECT supplier_id, supplier_name, name, slug, url, product_count,
               unified_category, unified_category_slug, fetched_at
        FROM supplier_categories
    """
    params: list[Any] = []
    if supplier_id:
        sql += " WHERE supplier_id = ?"
        params.append(supplier_id)
    sql += " ORDER BY supplier_name ASC, name ASC"
    with get_conn() as conn:
        return [dict(r) for r in conn.execute(sql, params).fetchall()]
