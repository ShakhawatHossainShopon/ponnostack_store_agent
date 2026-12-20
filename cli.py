"""CLI entrypoint for PonnoStack Store Agent."""

from __future__ import annotations

import argparse
import json
import sys

from core.config import AGENT_HOST, AGENT_PORT, VERSION
from core.database import init_db, list_saved_categories
from services.category_service import fetch_all_supplier_categories


def main() -> int:
    parser = argparse.ArgumentParser(
        prog="ponnostack_store_agent",
        description=f"PonnoStack Store Agent v{VERSION} CLI",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    sub.add_parser("fetch", help="Fetch categories from all 4 suppliers")
    sub.add_parser("list", help="List saved categories from local SQLite")
    sub.add_parser("serve", help=f"Start FastAPI server on {AGENT_HOST}:{AGENT_PORT}")

    args = parser.parse_args()
    init_db()

    if args.command == "fetch":
        result = fetch_all_supplier_categories()
        print(json.dumps(result, indent=2, ensure_ascii=False))
        return 0

    if args.command == "list":
        cats = list_saved_categories()
        print(json.dumps({"count": len(cats), "categories": cats}, indent=2, ensure_ascii=False))
        return 0

    if args.command == "serve":
        import uvicorn
        uvicorn.run("main:app", host=AGENT_HOST, port=AGENT_PORT, reload=False)
        return 0

    return 1


if __name__ == "__main__":
    sys.exit(main())
