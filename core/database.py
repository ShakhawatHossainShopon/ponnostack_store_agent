"""Minimal SQLite WAL persistence for fetched supplier categories."""

from __future__ import annotations

import sqlite3
from datetime import datetime, timezone
from typing import Any

from core.config import DB_PATH
from core.models import SupplierFetchResult


def get_conn() -> sqlite3.Connection:
    conn = sqlite3.connect(DB_PATH, timeout=30.0)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL;")
    return conn


def init_db() -> None:
    with get_conn() as conn:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS supplier_categories (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                supplier_id TEXT NOT NULL,
                supplier_name TEXT NOT NULL,
                name TEXT NOT NULL,
                slug TEXT DEFAULT '',
                url TEXT DEFAULT '',
                product_count INTEGER,
                fetched_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS fetch_logs (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                supplier_id TEXT NOT NULL,
                status TEXT NOT NULL,
                categories_count INTEGER NOT NULL DEFAULT 0,
                error TEXT DEFAULT '',
                fetched_at TEXT NOT NULL
            );
            """
        )


def save_fetch_results(results: list[SupplierFetchResult]) -> None:
    now = datetime.now(timezone.utc).isoformat()
    with get_conn() as conn:
        conn.execute("DELETE FROM supplier_categories")
        for res in results:
            conn.execute(
                """
                INSERT INTO fetch_logs (supplier_id, status, categories_count, error, fetched_at)
                VALUES (?, ?, ?, ?, ?)
                """,
                (res.supplier_id, res.status, res.categories_count, res.error, now),
            )
            for cat in res.categories:
                conn.execute(
                    """
                    INSERT INTO supplier_categories (
                        supplier_id, supplier_name, name, slug, url, product_count, fetched_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        cat.supplier_id,
                        cat.supplier_name,
                        cat.name,
                        cat.slug,
                        cat.url,
                        cat.product_count,
                        now,
                    ),
                )


def list_saved_categories(supplier_id: str | None = None) -> list[dict[str, Any]]:
    sql = "SELECT supplier_id, supplier_name, name, slug, url, product_count, fetched_at FROM supplier_categories"
    params: list[Any] = []
    if supplier_id:
        sql += " WHERE supplier_id = ?"
        params.append(supplier_id)
    sql += " ORDER BY supplier_name ASC, name ASC"
    with get_conn() as conn:
        return [dict(r) for r in conn.execute(sql, params).fetchall()]
