"""ShopBase BD adapter (HTML category scraper + JSON sample-product API)."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor, as_completed
import html
import re
from urllib.parse import urljoin
import httpx

from adapters.base import BaseSupplierAdapter
from core.category_merger import match_unified_category
from core.cleaner import clean_product_title, compute_retail_price
from core.config import DEFAULT_MARGIN_PERCENT
from core.models import RawProduct, SupplierCategory


class ShopBaseBDAdapter(BaseSupplierAdapter):
    supplier_id = "shopbase_bd"
    supplier_name = "ShopBase BD"
    fetch_mode = "SCRAPER"
    EXCLUDED_UNIFIED_SLUGS = {"nightwear", "home-living"}

    def parse_html_categories(self, raw_html: str, base_url: str) -> list[SupplierCategory]:
        links = re.findall(
            r'<a[^>]+href=["\']([^"\']+)["\'][^>]*>(.*?)</a>',
            raw_html,
            re.IGNORECASE | re.DOTALL,
        )
        seen_urls: set[str] = set()
        out: list[SupplierCategory] = []

        for href, txt in links:
            if "/store/sample/products/" not in href:
                continue
            full_url = urljoin(base_url, href.strip())
            if full_url in seen_urls:
                continue

            clean_name = html.unescape(
                re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", txt)).strip()
            )
            if not clean_name:
                continue

            _, u_slug = match_unified_category(clean_name)
            if u_slug in self.EXCLUDED_UNIFIED_SLUGS:
                continue

            seen_urls.add(full_url)
            slug = full_url.rstrip("/").rsplit("/", 1)[-1]
            out.append(
                SupplierCategory(
                    supplier_id=self.supplier_id,
                    supplier_name=self.supplier_name,
                    name=clean_name,
                    slug=slug,
                    url=full_url,
                )
            )
        return out

    def _fetch_category_products(
        self, client: httpx.Client, cat: SupplierCategory
    ) -> list[tuple[SupplierCategory, dict]]:
        if not cat.slug or not cat.slug.isdigit():
            return []
        url = f"https://shopbasebd.com/store/sample-product/data/{cat.slug}"
        try:
            resp = client.get(url)
            if resp.status_code != 200:
                return []
            data = resp.json()
            if not isinstance(data, list):
                return []
            cat.product_count = len(data)
            return [(cat, item) for item in data if isinstance(item, dict)]
        except Exception:
            return []

    def fetch_products_list(self, categories: list[SupplierCategory]) -> list[RawProduct]:
        seen_pids: set[str] = set()
        products: list[RawProduct] = []

        with httpx.Client(timeout=20.0, follow_redirects=True, headers=self.get_headers()) as client:
            with ThreadPoolExecutor(max_workers=10) as pool:
                futures = [pool.submit(self._fetch_category_products, client, cat) for cat in categories]
                for fut in as_completed(futures):
                    for cat, item in fut.result():
                        pid = str(item.get("pid") or "").strip()
                        if not pid or pid in seen_pids:
                            continue
                        seen_pids.add(pid)

                        raw_name = html.unescape(str(item.get("name") or "")).strip()
                        if not raw_name:
                            continue
                        clean_name = clean_product_title(raw_name)

                        try:
                            wholesale = float(item.get("sprice") or 0)
                        except (TypeError, ValueError):
                            wholesale = 0.0
                        try:
                            suggested_retail = float(item.get("price") or 0)
                        except (TypeError, ValueError):
                            suggested_retail = 0.0

                        retail = compute_retail_price(
                            wholesale_price=wholesale,
                            supplier_retail_price=suggested_retail,
                            margin_percent=DEFAULT_MARGIN_PERCENT,
                        )

                        u_cat, u_slug = match_unified_category(cat.name, clean_name)
                        if u_slug in self.EXCLUDED_UNIFIED_SLUGS:
                            continue

                        img_sm = str(item.get("img_sm") or "").strip()
                        images = (
                            [f"https://shopbasebd.com/public/uploads/shop/products/{img_sm}"]
                            if img_sm
                            else []
                        )

                        products.append(
                            RawProduct(
                                supplier_id=self.supplier_id,
                                supplier_name=self.supplier_name,
                                supplier_product_id=pid,
                                sku=f"SB-{pid}",
                                raw_name=raw_name,
                                clean_name=clean_name,
                                description=f"ShopBase BD — {cat.name}",
                                raw_category=cat.name,
                                unified_category=u_cat,
                                unified_category_slug=u_slug,
                                wholesale_price=round(wholesale, 2),
                                retail_price=round(retail, 2),
                                price_status="AVAILABLE" if wholesale > 0 else "LOGIN_REQUIRED",
                                in_stock=True,
                                images=images,
                                product_url=f"https://shopbasebd.com/store/products/details/{pid}",
                            )
                        )

        return products
