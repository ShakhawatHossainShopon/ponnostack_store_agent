"""Configuration loader for PonnoStack Store Agent."""

from __future__ import annotations

import os
from pathlib import Path
from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent.parent
load_dotenv(BASE_DIR / ".env")

VERSION_FILE = BASE_DIR / "VERSION"
VERSION = VERSION_FILE.read_text(encoding="utf-8").strip() if VERSION_FILE.exists() else "1.0.0"

DATA_DIR = BASE_DIR / "data"
DATA_DIR.mkdir(parents=True, exist_ok=True)
DB_PATH = DATA_DIR / "store_agent.db"

AGENT_HOST = os.getenv("AGENT_HOST", "127.0.0.1")
AGENT_PORT = int(os.getenv("AGENT_PORT", "5070"))
DEFAULT_MARGIN_PERCENT = float(os.getenv("DEFAULT_MARGIN_PERCENT", "25.0"))
CORE_VPS_URL = os.getenv("CORE_VPS_URL", "http://127.0.0.1:5050").strip().rstrip("/")

DAILY_SCAN_ENABLED = os.getenv("DAILY_SCAN_ENABLED", "true").strip().lower() in ("1", "true", "yes", "on")
DAILY_SCAN_HOUR_BDT = int(os.getenv("DAILY_SCAN_HOUR_BDT", "11"))
DAILY_SCAN_MINUTE_BDT = int(os.getenv("DAILY_SCAN_MINUTE_BDT", "0"))

PONNOSTACK_STORE_PUSH_URL = os.getenv("PONNOSTACK_STORE_PUSH_URL", "").strip()
PONNOSTACK_STORE_CATALOG_PUSH_URL = os.getenv("PONNOSTACK_STORE_CATALOG_PUSH_URL", "").strip()
PONNOSTACK_STORE_API_KEY = os.getenv("PONNOSTACK_STORE_API_KEY", "").strip()
SOCIAL_API_URL = os.getenv("SOCIAL_API_URL", "").strip()
FB_PAGE_ID = os.getenv("FB_PAGE_ID", "").strip()
FB_PAGE_ACCESS_TOKEN = os.getenv("FB_PAGE_ACCESS_TOKEN", "").strip()

DROPIFY_BD_COOKIE = os.getenv("DROPIFY_BD_COOKIE", "").strip()
SHOPBASE_BD_PHONE = os.getenv("SHOPBASE_BD_PHONE", "").strip()
SHOPBASE_BD_PASSWORD = os.getenv("SHOPBASE_BD_PASSWORD", "").strip()

_raw_enabled_suppliers = os.getenv("ENABLED_SUPPLIERS", "shopbase_bd").strip()
ENABLED_SUPPLIERS: set[str] = {
    s.strip().lower() for s in _raw_enabled_suppliers.split(",") if s.strip()
}

SUPPLIER_URLS = {
    "dropshipping_bd": os.getenv("DROPSHIPPING_BD_URL", "").strip(),
    "shopbase_bd": os.getenv("SHOPBASE_BD_URL", "").strip(),
    "dropify_bd": os.getenv("DROPIFY_BD_URL", "").strip(),
}
