"""Background scan runner invoked by PonnoStack_Store/api/run_scan.php."""

from __future__ import annotations

from datetime import datetime, timezone
import json
import sys
from pathlib import Path

from core.config import DATA_DIR
from core.database import init_db
from services.sync_service import run_full_sync

STATUS_FILE = DATA_DIR / "scan_status.json"


def _write_status(payload: dict) -> None:
    STATUS_FILE.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")


def main() -> int:
    scope = sys.argv[1] if len(sys.argv) > 1 else "all"
    started_at = datetime.now(timezone.utc).isoformat()
    _write_status(
        {
            "running": True,
            "scope": scope,
            "started_at": started_at,
            "finished_at": None,
            "ok": None,
            "error": "",
        }
    )

    try:
        init_db()
        result = run_full_sync(include_products=True, supplier_filter=scope)
        _write_status(
            {
                "running": False,
                "scope": scope,
                "started_at": started_at,
                "finished_at": datetime.now(timezone.utc).isoformat(),
                "ok": True,
                "error": "",
                "stats": result.get("stats", {}),
                "push_results": result.get("push_results", {}),
            }
        )
        return 0
    except Exception as exc:
        _write_status(
            {
                "running": False,
                "scope": scope,
                "started_at": started_at,
                "finished_at": datetime.now(timezone.utc).isoformat(),
                "ok": False,
                "error": str(exc),
            }
        )
        return 1


if __name__ == "__main__":
    sys.exit(main())
