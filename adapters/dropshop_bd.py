"""Adapter 1: DropShop BD (WooCommerce / REST-style JSON with variations)."""

from __future__ import annotations

import os
from typing import Any

from adapters.base import BaseDropshipperAdapter
from core.models import CanonicalProduct, CanonicalVariant


class DropShopBDAdapter(BaseDropshipperAdapter):
    supplier_id = "dropshop_bd"
    supplier_name = "DropShop BD"
    api_url = os.getenv("DROPSHOP_BD_API_URL", "").strip()

    def get_sandbox_feed(self) -> list[dict[str, Any]]:
        return [
            {
                "id": "DS-101",
                "name": "Premium Men's Oxford Cotton Casual Shirt",
                "category": "Mens Shirt",
                "brand": "Aarong Style",
                "permalink": "https://dropshop.example.bd/p/oxford-cotton-casual-shirt",
                "regular_price": 680,
                "stock_quantity": 45,
                "images": ["https://cdn.example.bd/oxford-shirt-1.jpg"],
                "description": "100% Cotton breathable Oxford casual shirt for Bangladesh weather.",
                "attributes": {"Fabric": "100% Cotton", "Fit": "Slim Fit"},
                "variations": [
                    {"sku": "DS101-BLK-M", "color": "Black", "size": "M", "price": 680, "stock": 15},
                    {"sku": "DS101-BLK-L", "color": "Black", "size": "L", "price": 680, "stock": 15},
                    {"sku": "DS101-NVY-XL", "color": "Navy", "size": "XL", "price": 700, "stock": 15},
                ],
            },
            {
                "id": "DS-102",
                "name": "Men's Kabli & Eid Special Cotton Panjabi",
                "category": "Panjabi",
                "brand": "Deshi Loom",
                "permalink": "https://dropshop.example.bd/p/eid-cotton-panjabi",
                "regular_price": 920,
                "stock_quantity": 30,
                "images": ["https://cdn.example.bd/panjabi-1.jpg"],
                "description": "Soft 100% Cotton Panjabi with contrast collar.",
                "attributes": {"Fabric": "100% Cotton", "Occasion": "Festive & Casual"},
                "variations": [
                    {"sku": "DS102-WHT-40", "color": "White", "size": "40", "price": 920, "stock": 15},
                    {"sku": "DS102-OLI-42", "color": "Olive", "size": "42", "price": 920, "stock": 15},
                ],
            },
            {
                "id": "DS-103",
                "name": "T900 Ultra Smart Watch Series 8 AMOLED",
                "category": "Smartwatch",
                "brand": "Generic Tech",
                "permalink": "https://dropshop.example.bd/p/t900-ultra-smart-watch",
                "regular_price": 1150,
                "stock_quantity": 0,
                "images": ["https://cdn.example.bd/t900-1.jpg"],
                "description": "Bluetooth calling smartwatch with 280mAh battery and 6 Months Warranty.",
                "attributes": {"Display": "2.09 inch IPS", "Calling": "Bluetooth Call"},
                "variations": [],
            },
        ]

    def normalize(self, raw: dict[str, Any]) -> CanonicalProduct:
        variants = [
            CanonicalVariant(
                sku=str(v.get("sku", "")),
                options={"Color": str(v.get("color", "")), "Size": str(v.get("size", ""))},
                price=float(v.get("price", raw.get("regular_price", 0))),
                stock=int(v.get("stock", 0)),
            )
            for v in raw.get("variations", [])
        ]
        return CanonicalProduct(
            supplier_id=self.supplier_id,
            supplier_name=self.supplier_name,
            supplier_product_id=str(raw["id"]),
            supplier_product_url=str(raw.get("permalink", "")),
            title=str(raw["name"]),
            category=str(raw.get("category", "General")),
            brand=str(raw.get("brand", "")),
            base_price=float(raw.get("regular_price", 0)),
            total_stock=int(raw.get("stock_quantity", 0)),
            images=[str(u) for u in raw.get("images", [])],
            description=str(raw.get("description", "")),
            variants=variants,
            attributes={str(k): str(v) for k, v in raw.get("attributes", {}).items()},
        )
