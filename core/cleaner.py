"""Text and pricing cleaners for raw supplier product data."""

from __future__ import annotations

import html
import math
import re

SPAM_PREFIX_PATTERNS = [
    re.compile(r"^product\s+page\s+ads\s*\|.*?mobile\s+deal\s*", re.IGNORECASE),
    re.compile(r"^\s*[-|•✨🔥📦💥⭐✅]+\s*"),
]


def clean_product_title(raw_title: str) -> str:
    text = html.unescape(raw_title or "")
    text = re.sub(r"<[^>]+>", " ", text)
    for pat in SPAM_PREFIX_PATTERNS:
        text = pat.sub("", text)
    text = re.sub(r"[\r\n\t]+", " ", text)
    text = re.sub(r"\s{2,}", " ", text).strip(" -|•")
    if len(text) > 180:
        text = text[:177].rsplit(" ", 1)[0].strip() + "..."
    return text or raw_title.strip()


def clean_description(raw_desc: str) -> str:
    text = html.unescape(raw_desc or "")
    text = re.sub(r"<br\s*/?>", "\n", text, flags=re.IGNORECASE)
    text = re.sub(r"</(p|div|li|h[1-6])>", "\n", text, flags=re.IGNORECASE)
    text = re.sub(r"<[^>]+>", " ", text)
    lines = [re.sub(r"[ \t]+", " ", ln).strip() for ln in text.splitlines()]
    cleaned = "\n".join(ln for ln in lines if ln)
    return cleaned[:2000]


def compute_retail_price(
    wholesale_price: float,
    supplier_retail_price: float = 0.0,
    margin_percent: float = 25.0,
) -> float:
    if supplier_retail_price > wholesale_price and supplier_retail_price > 0:
        return round(supplier_retail_price, 2)
    if wholesale_price <= 0:
        return 0.0
    raw = wholesale_price * (1.0 + margin_percent / 100.0)
    # Round up to nearest 10 BDT for clean Bangladesh retail pricing
    return float(math.ceil(raw / 10.0) * 10)
