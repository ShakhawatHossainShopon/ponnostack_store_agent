"""Adapter 3: Reseller Express (Messy flat JSON with attributes buried in title/desc)."""

from __future__ import annotations

import os
from typing import Any

from adapters.base import BaseDropshipperAdapter
from core.models import CanonicalProduct


class ResellerExpressAdapter(BaseDropshipperAdapter):
    supplier_id = "reseller_express"
    supplier_name = "Reseller Express BD"
    api_url = os.getenv("RESELLER_EXPRESS_API_URL", "").strip()

    def get_sandbox_feed(self) -> list[dict[str, Any]]:
        return [
            {
                "item_id": "RE-901",
                "item_title": "Mens Oxford Cotton Casual Shirt - Black & Navy (M, L, XL)",
                "cat_name": "Shirt",
                "link": "https://resellerexpress.example.bd/products/RE-901",
                "reseller_price": 645,
                "qty": 24,
                "img": "https://cdn.re.bd/shirt-oxford.jpg",
                "details": "100% Cotton export quality casual shirt.",
            },
            {
                "item_id": "RE-902",
                "item_title": "Premium Drop Shoulder Oversized Cotton T-Shirt Black White M L XL",
                "cat_name": "T-Shirt",
                "link": "https://resellerexpress.example.bd/products/RE-902",
                "reseller_price": 340,
                "qty": 80,
                "img": "https://cdn.re.bd/drop-shoulder.jpg",
                "details": "220 GSM 100% Cotton trendy BD youth oversized t-shirt.",
            },
            {
                "item_id": "RE-903",
                "item_title": "T900 Ultra Smart Watch Series 8 Bluetooth Calling",
                "cat_name": "Smart Watch",
                "link": "https://resellerexpress.example.bd/products/RE-903",
                "reseller_price": 980,
                "qty": 40,
                "img": "https://cdn.re.bd/t900.jpg",
                "details": "Orange & Black straps, 300mAh battery, 6 Months Warranty.",
            },
        ]

    def normalize(self, raw: dict[str, Any]) -> CanonicalProduct:
        return CanonicalProduct(
            supplier_id=self.supplier_id,
            supplier_name=self.supplier_name,
            supplier_product_id=str(raw["item_id"]),
            supplier_product_url=str(raw.get("link", "")),
            title=str(raw["item_title"]),
            category=str(raw.get("cat_name", "General")),
            brand="",
            base_price=float(raw.get("reseller_price", 0)),
            total_stock=int(raw.get("qty", 0)),
            images=[str(raw["img"])] if raw.get("img") else [],
            description=str(raw.get("details", "")),
            variants=[],
            attributes={},
        )
