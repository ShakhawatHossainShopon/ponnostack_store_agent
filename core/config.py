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
LOGS_DIR = BASE_DIR / "logs"
DATA_DIR.mkdir(parents=True, exist_ok=True)
LOGS_DIR.mkdir(parents=True, exist_ok=True)

DB_PATH = DATA_DIR / "store_agent.db"

AGENT_HOST = os.getenv("AGENT_HOST", "127.0.0.1")
AGENT_PORT = int(os.getenv("AGENT_PORT", "5070"))
TIMEZONE = os.getenv("TIMEZONE", "Asia/Dhaka")

SCHEDULE_MORNING = os.getenv("SCHEDULE_MORNING", "10:00")
SCHEDULE_NIGHT = os.getenv("SCHEDULE_NIGHT", "22:00")

GEMINI_API_KEY = os.getenv("GEMINI_API_KEY", "").strip()
GEMINI_MODEL = os.getenv("GEMINI_MODEL", "gemini-2.5-flash-lite").strip()

PONNOSTACK_STORE_PUSH_URL = os.getenv("PONNOSTACK_STORE_PUSH_URL", "").strip()
PONNOSTACK_STORE_API_KEY = os.getenv("PONNOSTACK_STORE_API_KEY", "").strip()

DEFAULT_MARGIN_PERCENT = float(os.getenv("DEFAULT_MARGIN_PERCENT", "25.0"))
