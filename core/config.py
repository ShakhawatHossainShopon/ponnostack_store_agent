"""Minimal configuration loader for PonnoStack Store Agent."""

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

PONNOSTACK_STORE_PUSH_URL = os.getenv("PONNOSTACK_STORE_PUSH_URL", "").strip()
PONNOSTACK_STORE_API_KEY = os.getenv("PONNOSTACK_STORE_API_KEY", "").strip()

SUPPLIER_URLS = {
    "dropshop_bd": os.getenv("DROPSHOP_BD_URL", "").strip(),
    "uddoog_hub": os.getenv("UDDOOG_HUB_URL", "").strip(),
    "reseller_express": os.getenv("RESELLER_EXPRESS_URL", "").strip(),
    "gadget_bazaar_bd": os.getenv("GADGET_BAZAAR_URL", "").strip(),
}
