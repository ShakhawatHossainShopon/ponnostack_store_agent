"""DropShop BD category adapter."""

from __future__ import annotations

from typing import Any

from adapters.base import BaseSupplierAdapter
from core.models import SupplierCategory


class DropShopBDAdapter(BaseSupplierAdapter):
    supplier_id = "dropshop_bd"
    supplier_name = "DropShop BD"

    def parse_json_categories(self, payload: Any, base_url: str) -> list[SupplierCategory]:
        cats = super().parse_json_categories(payload, base_url)
        items = payload.get("data", []) if isinstance(payload, dict) else []
        id_by_name = {
            str(item.get("name", "")).strip().lower(): str(item.get("id", "")).strip()
            for item in items
            if isinstance(item, dict)
        }
        for cat in cats:
            if not cat.url:
                cat_id = id_by_name.get(cat.name.lower(), "")
                if cat_id:
                    cat.url = f"https://dropshop.com.bd/products?category_id={cat_id}"
        return cats
