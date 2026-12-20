"""Normal command-line entrypoint for running PonnoStack Store Agent on PC."""

from __future__ import annotations

import argparse
import json
import sys

from core.config import AGENT_HOST, AGENT_PORT, VERSION
from core.database import get_categories_summary, init_db, query_unified_products
from services.pipeline_service import run_sync_pipeline


def main() -> int:
    parser = argparse.ArgumentParser(
        prog="ponnostack_store_agent",
        description=f"PonnoStack Store Agent v{VERSION} CLI",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    sub.add_parser("sync", help="Run supplier fetch, ML deduplication, and BD market ranking now")

    list_p = sub.add_parser("list", help="List unified ranked products from local SQLite")
    list_p.add_argument("--category", default=None, help="Filter by category (e.g. Shirts)")
    list_p.add_argument("--search", default=None, help="Search query")
    list_p.add_argument("--limit", type=int, default=20, help="Max products to display")

    sub.add_parser("categories", help="Show category summary and average demand scores")
    sub.add_parser("serve", help=f"Start FastAPI + 10AM/10PM scheduler on {AGENT_HOST}:{AGENT_PORT}")

    args = parser.parse_args()
    init_db()

    if args.command == "sync":
        result = run_sync_pipeline(trigger_type="MANUAL_CLI")
        print(json.dumps(result, indent=2, ensure_ascii=False))
        return 0 if result.get("ok") else 1

    if args.command == "list":
        items = query_unified_products(category=args.category, search=args.search, limit=args.limit)
        for idx, p in enumerate(items, start=1):
            print(
                f"{idx}. [{p['category']}] {p['title']} | "
                f"Score={p['market_demand_score']} | Cost={p['cost_price']} BDT ({p['winner_supplier_name']}) -> "
                f"Sell={p['selling_price']} BDT | Stock={p['total_stock']} | Variants={len(p['variants'])} | "
                f"Backups={len(p['backup_suppliers'])}"
            )
            print(f"   Order Link: {p['winner_supplier_url']}")
            print(f"   Reason: {p['demand_reason']}")
        return 0

    if args.command == "categories":
        cats = get_categories_summary()
        print(json.dumps(cats, indent=2, ensure_ascii=False))
        return 0

    if args.command == "serve":
        import uvicorn
        uvicorn.run("main:app", host=AGENT_HOST, port=AGENT_PORT, reload=False)
        return 0

    return 1


if __name__ == "__main__":
    sys.exit(main())
