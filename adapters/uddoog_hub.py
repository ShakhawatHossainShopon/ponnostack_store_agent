"""Adapter 2: Uddoog Hub (Nested catalog JSON with overlapping SKUs)."""

from __future__ import annotations

import os
from typing import Any

from adapters.base import BaseDropshipperAdapter
from core.models import CanonicalProduct, CanonicalVariant


class UddoogHubAdapter(BaseDropshipperAdapter):
    supplier_id = "uddoog_hub"
    supplier_name = "Uddoog Hub"
    api_url = os.getenv("UDDOOG_HUB_API_URL", "").strip()

    def get_sandbox_feed(self) -> list[dict[str, Any]]:
        return [
            {
                "product_code": "UD-550",
                "title": "Oxford Cotton Casual Shirt for Men (Slim Fit)",
                "dept": "Casual Shirt",
                "manufacturer": "Aarong Style",
                "url": "https://uddoog.example.bd/item/UD-550",
                "wholesale_bdt": 610,
                "available_qty": 60,
                "gallery": ["https://cdn.uddoog.bd/oxford-shirt.jpg"],
                "summary": "Breathable 100% Cotton shirt for daily office & casual wear.",
                "specs": {"Fabric": "100% Cotton", "Collar": "Button Down"},
                "sku_list": [
                    {"code": "UD550-BM", "opts": {"colour": "Blk", "size": "Medium"}, "cost": 610, "qty": 20},
                    {"code": "UD550-BL", "opts": {"colour": "Blk", "size": "Large"}, "cost": 610, "qty": 20},
                    {"code": "UD550-NXL", "opts": {"colour": "Navy Blue", "size": "Extra Large"}, "cost": 630, "qty": 20},
                ],
            },
            {
                "product_code": "UD-551",
                "title": "AirPods Pro 2nd Gen ANC TWS Wireless Earbuds",
                "dept": "Earbuds",
                "manufacturer": "OEM Pro",
                "url": "https://uddoog.example.bd/item/UD-551",
                "wholesale_bdt": 890,
                "available_qty": 35,
                "gallery": ["https://cdn.uddoog.bd/anc-earbuds.jpg"],
                "summary": "Active Noise Cancellation TWS earbuds with Type-C charging and 6 Months Warranty.",
                "specs": {"Bluetooth": "v5.3", "ANC": "Yes"},
                "sku_list": [
                    {"code": "UD551-WHT", "opts": {"colour": "White", "edition": "ANC Type-C"}, "cost": 890, "qty": 35},
                ],
            },
            {
                "product_code": "UD-552",
                "title": "Waterproof Anti-Theft Laptop Backpack USB Port",
                "dept": "Backpack",
                "manufacturer": "Arctic Hunter",
                "url": "https://uddoog.example.bd/item/UD-552",
                "wholesale_bdt": 1050,
                "available_qty": 25,
                "gallery": ["https://cdn.uddoog.bd/laptop-bag.jpg"],
                "summary": "15.6 inch waterproof travel & university backpack with external USB port.",
                "specs": {"Capacity": "28L", "Material": "Oxford Waterproof"},
                "sku_list": [
                    {"code": "UD552-BLK", "opts": {"colour": "Black"}, "cost": 1050, "qty": 15},
                    {"code": "UD552-GRY", "opts": {"colour": "Gray"}, "cost": 1050, "qty": 10},
                ],
            },
        ]

    def normalize(self, raw: dict[str, Any]) -> CanonicalProduct:
        variants = [
            CanonicalVariant(
                sku=str(v.get("code", "")),
                options={str(k): str(val) for k, val in v.get("opts", {}).items()},
                price=float(v.get("cost", raw.get("wholesale_bdt", 0))),
                stock=int(v.get("qty", 0)),
            )
            for v in raw.get("sku_list", [])
        ]
        return CanonicalProduct(
            supplier_id=self.supplier_id,
            supplier_name=self.supplier_name,
            supplier_product_id=str(raw["product_code"]),
            supplier_product_url=str(raw.get("url", "")),
            title=str(raw["title"]),
            category=str(raw.get("dept", "General")),
            brand=str(raw.get("manufacturer", "")),
            base_price=float(raw.get("wholesale_bdt", 0)),
            total_stock=int(raw.get("available_qty", 0)),
            images=[str(u) for u in raw.get("gallery", [])],
            description=str(raw.get("summary", "")),
            variants=variants,
            attributes={str(k): str(v) for k, v in raw.get("specs", {}).items()},
        )
