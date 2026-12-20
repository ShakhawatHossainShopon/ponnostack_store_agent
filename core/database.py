"""SQLite WAL database layer for PonnoStack Store Agent."""

from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timezone
from typing import Any

from core.config import DB_PATH
from core.models import UnifiedProduct


def get_connection() -> sqlite3.Connection:
    """Return a configured SQLite WAL connection."""
    conn = sqlite3.connect(DB_PATH, timeout=15.0)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL;")
    conn.execute("PRAGMA synchronous=NORMAL;")
    return conn


def init_db() -> None:
    """Create required tables if they do not exist."""
    with get_connection() as conn:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS sync_runs (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                run_id TEXT UNIQUE NOT NULL,
                trigger_type TEXT NOT NULL,
                status TEXT NOT NULL,
                suppliers_count INTEGER DEFAULT 0,
                raw_products_count INTEGER DEFAULT 0,
                unified_products_count INTEGER DEFAULT 0,
                duplicates_merged INTEGER DEFAULT 0,
                out_of_stock_skipped INTEGER DEFAULT 0,
                started_at TEXT NOT NULL,
                finished_at TEXT,
                summary_json TEXT DEFAULT '{}'
            );

            CREATE TABLE IF NOT EXISTS unified_products (
                unified_id TEXT PRIMARY KEY,
                title TEXT NOT NULL,
                category TEXT NOT NULL,
                brand TEXT DEFAULT '',
                winner_supplier_id TEXT NOT NULL,
                winner_supplier_name TEXT NOT NULL,
                winner_supplier_url TEXT NOT NULL,
                cost_price REAL NOT NULL,
                selling_price REAL NOT NULL,
                total_stock INTEGER NOT NULL,
                images_json TEXT DEFAULT '[]',
                description TEXT DEFAULT '',
                variants_json TEXT DEFAULT '[]',
                attributes_json TEXT DEFAULT '{}',
                backup_suppliers_json TEXT DEFAULT '[]',
                supplier_count INTEGER DEFAULT 1,
                market_demand_score REAL DEFAULT 0.0,
                demand_reason TEXT DEFAULT '',
                updated_at TEXT NOT NULL
            );

            CREATE INDEX IF NOT EXISTS idx_unified_cat_rank
                ON unified_products(category, market_demand_score DESC);
            """
        )


def save_sync_run_start(run_id: str, trigger_type: str) -> None:
    now = datetime.now(timezone.utc).isoformat()
    with get_connection() as conn:
        conn.execute(
            """
            INSERT INTO sync_runs (run_id, trigger_type, status, started_at)
            VALUES (?, ?, 'RUNNING', ?)
            """,
            (run_id, trigger_type, now),
        )


def save_sync_run_finish(
    run_id: str,
    status: str,
    suppliers_count: int,
    raw_count: int,
    unified_count: int,
    duplicates_merged: int,
    out_of_stock_skipped: int,
    summary: dict[str, Any],
) -> None:
    now = datetime.now(timezone.utc).isoformat()
    with get_connection() as conn:
        conn.execute(
            """
            UPDATE sync_runs
            SET status = ?,
                suppliers_count = ?,
                raw_products_count = ?,
                unified_products_count = ?,
                duplicates_merged = ?,
                out_of_stock_skipped = ?,
                finished_at = ?,
                summary_json = ?
            WHERE run_id = ?
            """,
            (
                status,
                suppliers_count,
                raw_count,
                unified_count,
                duplicates_merged,
                out_of_stock_skipped,
                now,
                json.dumps(summary, ensure_ascii=False),
                run_id,
            ),
        )


def replace_unified_catalog(products: list[UnifiedProduct]) -> None:
    """Replace unified catalog atomically with the latest ranked products."""
    now = datetime.now(timezone.utc).isoformat()
    with get_connection() as conn:
        conn.execute("DELETE FROM unified_products")
        for p in products:
            conn.execute(
                """
                INSERT INTO unified_products (
                    unified_id, title, category, brand,
                    winner_supplier_id, winner_supplier_name, winner_supplier_url,
                    cost_price, selling_price, total_stock,
                    images_json, description, variants_json, attributes_json,
                    backup_suppliers_json, supplier_count,
                    market_demand_score, demand_reason, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    p.unified_id,
                    p.title,
                    p.category,
                    p.brand,
                    p.winner_supplier_id,
                    p.winner_supplier_name,
                    p.winner_supplier_url,
                    p.cost_price,
                    p.selling_price,
                    p.total_stock,
                    json.dumps(p.images, ensure_ascii=False),
                    p.description,
                    json.dumps([v.model_dump() for v in p.variants], ensure_ascii=False),
                    json.dumps(p.attributes, ensure_ascii=False),
                    json.dumps([b.model_dump() for b in p.backup_suppliers], ensure_ascii=False),
                    p.supplier_count,
                    p.market_demand_score,
                    p.demand_reason,
                    now,
                ),
            )


def query_unified_products(
    category: str | None = None,
    search: str | None = None,
    limit: int = 50,
) -> list[dict[str, Any]]:
    """Return ranked products filtered by category and/or search."""
    sql = "SELECT * FROM unified_products WHERE 1=1"
    params: list[Any] = []
    if category:
        sql += " AND LOWER(category) = LOWER(?)"
        params.append(category.strip())
    if search:
        sql += " AND (LOWER(title) LIKE ? OR LOWER(description) LIKE ? OR LOWER(brand) LIKE ?)"
        q = f"%{search.strip().lower()}%"
        params.extend([q, q, q])
    sql += " ORDER BY market_demand_score DESC, supplier_count DESC, selling_price ASC LIMIT ?"
    params.append(limit)

    with get_connection() as conn:
        rows = conn.execute(sql, params).fetchall()

    results: list[dict[str, Any]] = []
    for r in rows:
        item = dict(r)
        item["images"] = json.loads(item.pop("images_json", "[]"))
        item["variants"] = json.loads(item.pop("variants_json", "[]"))
        item["attributes"] = json.loads(item.pop("attributes_json", "{}"))
        item["backup_suppliers"] = json.loads(item.pop("backup_suppliers_json", "[]"))
        results.append(item)
    return results


def get_latest_sync_run() -> dict[str, Any] | None:
    with get_connection() as conn:
        row = conn.execute("SELECT * FROM sync_runs ORDER BY id DESC LIMIT 1").fetchone()
    if not row:
        return None
    data = dict(row)
    data["summary"] = json.loads(data.pop("summary_json", "{}"))
    return data


def get_categories_summary() -> list[dict[str, Any]]:
    with get_connection() as conn:
        rows = conn.execute(
            """
            SELECT category,
                   COUNT(*) AS product_count,
                   ROUND(AVG(market_demand_score), 1) AS avg_demand_score
            FROM unified_products
            GROUP BY category
            ORDER BY avg_demand_score DESC, product_count DESC
            """
        ).fetchall()
    return [dict(r) for r in rows]
