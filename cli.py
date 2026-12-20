"""CLI entrypoint for PonnoStack Store Agent."""

from __future__ import annotations

import argparse
import json
import sys

from core.config import AGENT_HOST, AGENT_PORT, VERSION
from core.database import init_db, list_unified_categories, list_unified_products
from services.sync_service import remerge_and_push_cached, run_full_sync


def main() -> int:
    parser = argparse.ArgumentParser(
        prog="ponnostack_store_agent",
        description=f"PonnoStack Store Agent v{VERSION} CLI",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    sync_p = sub.add_parser("sync", help="Fetch categories & products, match categories, clean & merge products")
    sync_p.add_argument("--categories-only", action="store_true", help="Only fetch categories")
    sync_p.add_argument("--supplier", default="all", help="all | dropshipping_bd | shopbase_bd | dropify_bd")
    sub.add_parser("remerge", help="Re-run cleansing/merging on cached SQLite raw_products and push to store")

    sub.add_parser("categories", help="Show merged unified categories and mapped source counts")

    prod_p = sub.add_parser("products", help="List cleaned & merged unified products")
    prod_p.add_argument("--category", default=None, help="Filter by unified category slug (e.g. t-shirts-polos)")
    prod_p.add_argument("--supplier", default=None, help="Filter by winner supplier_id")
    prod_p.add_argument("--search", default=None, help="Search query")
    prod_p.add_argument("--limit", type=int, default=20, help="Max items")

    sub.add_parser("serve", help=f"Start FastAPI server on {AGENT_HOST}:{AGENT_PORT}")

    args = parser.parse_args()
    init_db()

    if args.command == "sync":
        result = run_full_sync(
            include_products=not args.categories_only,
            supplier_filter=args.supplier,
        )
        print(json.dumps(result, indent=2, ensure_ascii=False))
        return 0

    if args.command == "remerge":
        result = remerge_and_push_cached()
        print(json.dumps(result, indent=2, ensure_ascii=False))
        return 0

    if args.command == "categories":
        cats = list_unified_categories()
        for idx, c in enumerate(cats, start=1):
            print(
                f"{idx:2d}. {c['name']} ({c['slug']}) | "
                f"Products={c['products_count']} (InStock={c['in_stock_count']}) | "
                f"MergedRawCats={c['raw_categories_count']}"
            )
        return 0

    if args.command == "products":
        items = list_unified_products(
            category_slug=args.category,
            supplier_id=args.supplier,
            search=args.search,
            limit=args.limit,
        )
        for idx, p in enumerate(items, start=1):
            price_str = (
                f"Wholesale={p['wholesale_price']} -> Retail={p['retail_price']} BDT"
                if p["wholesale_price"] > 0
                else "Price=LOGIN_REQUIRED"
            )
            stock_str = "IN_STOCK" if p["in_stock"] else "OUT_OF_STOCK"
            print(
                f"{idx:2d}. [{p['category']}] {p['name']} | {price_str} | "
                f"{stock_str} | Winner={p['winner_supplier_name']} (Suppliers={p['supplier_count']})"
            )
        return 0

    if args.command == "serve":
        import uvicorn
        uvicorn.run("main:app", host=AGENT_HOST, port=AGENT_PORT, reload=False)
        return 0

    return 1


if __name__ == "__main__":
    sys.exit(main())
