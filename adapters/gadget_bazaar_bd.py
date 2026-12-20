"""Adapter 4: Gadget Bazaar BD (Electronics & Gadgets JSON with tech specs)."""

from __future__ import annotations

import os
from typing import Any

from adapters.base import BaseDropshipperAdapter
from core.models import CanonicalProduct, CanonicalVariant


class GadgetBazaarBDAdapter(BaseDropshipperAdapter):
    supplier_id = "gadget_bazaar_bd"
    supplier_name = "Gadget Bazaar BD"
    api_url = os.getenv("GADGET_BAZAAR_API_URL", "").strip()

    def get_sandbox_feed(self) -> list[dict[str, Any]]:
        return [
            {
                "pid": "GB-201",
                "product_name": "T900 Ultra Smart Watch Series 8 AMOLED Calling",
                "category_slug": "Smartwatches",
                "brand_name": "T900",
                "supplier_url": "https://gadgetbazaar.example.bd/p/t900-ultra",
                "price_bdt": 1020,
                "stock": 22,
                "photos": ["https://cdn.gb.bd/t900-ultra.jpg"],
                "desc": "Big display smartwatch with 300mAh battery and 6 Months Warranty.",
                "tech_specs": {"Display": "2.09 inch", "Battery": "300mAh", "Waterproof": "IP67"},
                "options": [
                    {"sku": "GB201-BLK", "color": "Black", "edition": "Standard", "price": 1020, "stock": 12},
                    {"sku": "GB201-SLV", "color": "Silver", "edition": "Standard", "price": 1040, "stock": 10},
                ],
            },
            {
                "pid": "GB-202",
                "product_name": "Baseus 20000mAh 22.5W Fast Charging Power Bank",
                "category_slug": "Power Bank",
                "brand_name": "Baseus",
                "supplier_url": "https://gadgetbazaar.example.bd/p/baseus-20000",
                "price_bdt": 1650,
                "stock": 18,
                "photos": ["https://cdn.gb.bd/baseus-20k.jpg"],
                "desc": "PD 22.5W fast charge powerbank with 20000mAh battery and 12 Months Official Warranty.",
                "tech_specs": {"Capacity": "20000mAh", "Output": "22.5W PD", "Ports": "Type-C + 2x USB"},
                "options": [
                    {"sku": "GB202-BLK", "color": "Black", "edition": "22.5W", "price": 1650, "stock": 18},
                ],
            },
            {
                "pid": "GB-203",
                "product_name": "AirPods Pro 2nd Gen ANC TWS Wireless Earbuds",
                "category_slug": "Audio & Earbuds",
                "brand_name": "OEM Pro",
                "supplier_url": "https://gadgetbazaar.example.bd/p/airpods-pro-2",
                "price_bdt": 840,
                "stock": 50,
                "photos": ["https://cdn.gb.bd/airpods-2.jpg"],
                "desc": "Active Noise Cancellation TWS earbuds with MagSafe Type-C case & 6 Months Warranty.",
                "tech_specs": {"Bluetooth": "v5.3", "ANC": "Yes", "Charging": "Type-C + Wireless"},
                "options": [
                    {"sku": "GB203-WHT", "color": "White", "edition": "ANC Type-C", "price": 840, "stock": 50},
                ],
            },
        ]

    def normalize(self, raw: dict[str, Any]) -> CanonicalProduct:
        variants = [
            CanonicalVariant(
                sku=str(v.get("sku", "")),
                options={
                    "Color": str(v.get("color", "")),
                    "Edition": str(v.get("edition", "Standard")),
                },
                price=float(v.get("price", raw.get("price_bdt", 0))),
                stock=int(v.get("stock", 0)),
            )
            for v in raw.get("options", [])
        ]
        return CanonicalProduct(
            supplier_id=self.supplier_id,
            supplier_name=self.supplier_name,
            supplier_product_id=str(raw["pid"]),
            supplier_product_url=str(raw.get("supplier_url", "")),
            title=str(raw["product_name"]),
            category=str(raw.get("category_slug", "Gadgets")),
            brand=str(raw.get("brand_name", "")),
            base_price=float(raw.get("price_bdt", 0)),
            total_stock=int(raw.get("stock", 0)),
            images=[str(u) for u in raw.get("photos", [])],
            description=str(raw.get("desc", "")),
            variants=variants,
            attributes={str(k): str(v) for k, v in raw.get("tech_specs", {}).items()},
        )
