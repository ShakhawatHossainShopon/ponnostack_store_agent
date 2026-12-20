"""DropshippingBD adapter (WooCommerce Store REST API — categories + all products)."""

from __future__ import annotations

import html
from typing import Any
import httpx

from adapters.base import BaseSupplierAdapter
from core.category_merger import match_unified_category
from core.cleaner import clean_description, clean_product_title, compute_retail_price
from core.config import DEFAULT_MARGIN_PERCENT
from core.models import RawProduct, SupplierCategory


class DropshippingBDAdapter(BaseSupplierAdapter):
    supplier_id = "dropshipping_bd"
    supplier_name = "DropshippingBD"
    fetch_mode = "REST_API"

    def parse_json_categories(self, payload: Any, base_url: str) -> list[SupplierCategory]:
        cats = super().parse_json_categories(payload, base_url)
        for cat in cats:
            cat.name = html.unescape(cat.name)
            if not cat.url and cat.slug:
                cat.url = f"https://dropshippingbd.com/product-category/{cat.slug}/"
        return cats

    def fetch_products_list(self, categories: list[SupplierCategory]) -> list[RawProduct]:
        products: list[RawProduct] = []
        base_api = "https://dropshippingbd.com/wp-json/wc/store/v1/products"
        page = 1

        with httpx.Client(timeout=25.0, follow_redirects=True, headers=self.get_headers()) as client:
            while True:
                resp = client.get(base_api, params={"per_page": 100, "page": page})
                if resp.status_code == 400:
                    break
                resp.raise_for_status()
                batch = resp.json()
                if not isinstance(batch, list) or not batch:
                    break

                for item in batch:
                    raw_name = html.unescape(str(item.get("name") or "")).strip()
                    if not raw_name:
                        continue
                    clean_name = clean_product_title(raw_name)

                    prices = item.get("prices") or {}
                    minor_unit = int(prices.get("currency_minor_unit") or 0)
                    divisor = 10 ** minor_unit if minor_unit > 0 else 1
                    try:
                        wholesale = float(prices.get("price") or 0) / divisor
                    except (TypeError, ValueError):
                        wholesale = 0.0

                    retail = compute_retail_price(
                        wholesale_price=wholesale,
                        supplier_retail_price=0.0,
                        margin_percent=DEFAULT_MARGIN_PERCENT,
                    )

                    # Pick most specific category (WooCommerce often lists [Subcat, Parent])
                    raw_cats = [
                        html.unescape(str(c.get("name") or "")).strip()
                        for c in (item.get("categories") or [])
                        if isinstance(c, dict) and c.get("name")
                    ]
                    raw_cat = raw_cats[0] if raw_cats else ""
                    u_cat, u_slug = match_unified_category(raw_cat, clean_name)
                    if u_slug == "other" and len(raw_cats) > 1:
                        for alt_cat in raw_cats[1:]:
                            alt_u, alt_s = match_unified_category(alt_cat, clean_name)
                            if alt_s != "other":
                                raw_cat, u_cat, u_slug = alt_cat, alt_u, alt_s
                                break

                    images = [
                        str(img.get("src") or "").strip()
                        for img in (item.get("images") or [])
                        if isinstance(img, dict) and img.get("src")
                    ]

                    raw_desc = str(item.get("description") or item.get("short_description") or "")
                    desc = clean_description(raw_desc)

                    in_stock = bool(item.get("is_in_stock", True))
                    low_stock = item.get("low_stock_remaining")
                    stock_qty = int(low_stock) if isinstance(low_stock, int) else None

                    try:
                        rating = float(item.get("average_rating") or 0.0)
                    except (TypeError, ValueError):
                        rating = 0.0

                    variants: list[dict[str, Any]] = []
                    for attr in item.get("attributes") or []:
                        if isinstance(attr, dict) and attr.get("terms"):
                            variants.append(
                                {
                                    "attribute": html.unescape(str(attr.get("name") or "")),
                                    "options": [
                                        html.unescape(str(t.get("name") or ""))
                                        for t in attr.get("terms", [])
                                        if isinstance(t, dict) and t.get("name")
                                    ],
                                }
                            )

                    products.append(
                        RawProduct(
                            supplier_id=self.supplier_id,
                            supplier_name=self.supplier_name,
                            supplier_product_id=str(item.get("id")),
                            sku=str(item.get("sku") or ""),
                            raw_name=raw_name,
                            clean_name=clean_name,
                            description=desc,
                            raw_category=raw_cat,
                            unified_category=u_cat,
                            unified_category_slug=u_slug,
                            wholesale_price=round(wholesale, 2),
                            retail_price=round(retail, 2),
                            price_status="AVAILABLE" if wholesale > 0 else "LOGIN_REQUIRED",
                            in_stock=in_stock,
                            stock_qty=stock_qty,
                            rating=rating,
                            review_count=int(item.get("review_count") or 0),
                            images=images[:6],
                            product_url=str(item.get("permalink") or ""),
                            variants=variants,
                        )
                    )

                total_pages = int(resp.headers.get("X-WP-TotalPages") or 1)
                if page >= total_pages:
                    break
                page += 1

        return products
