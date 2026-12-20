"""DropifyBD adapter (HTML category + paginated product + JSON-LD detail scraper)."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor, as_completed
import html
import json
import re
from urllib.parse import urljoin
import httpx

from adapters.base import BaseSupplierAdapter
from core.category_merger import match_unified_category
from core.cleaner import clean_description, clean_product_title, compute_retail_price
from core.config import DEFAULT_MARGIN_PERCENT, DROPIFY_BD_COOKIE
from core.models import RawProduct, SupplierCategory


class DropifyBDAdapter(BaseSupplierAdapter):
    supplier_id = "dropify_bd"
    supplier_name = "DropifyBD"
    fetch_mode = "SCRAPER"

    def get_headers(self) -> dict[str, str]:
        headers = super().get_headers()
        if DROPIFY_BD_COOKIE:
            headers["Cookie"] = DROPIFY_BD_COOKIE
        return headers

    def parse_html_categories(self, raw_html: str, base_url: str) -> list[SupplierCategory]:
        links = re.findall(
            r'<a[^>]+href=["\']([^"\']+)["\'][^>]*>(.*?)</a>',
            raw_html,
            re.IGNORECASE | re.DOTALL,
        )
        seen_urls: set[str] = set()
        out: list[SupplierCategory] = []

        for href, txt in links:
            if "/product-category/" not in href:
                continue
            full_url = urljoin(base_url, href.strip())
            clean = html.unescape(
                re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", txt)).strip()
            )
            if not clean or clean in ("সব দেখুন", "View All"):
                continue
            if full_url in seen_urls:
                continue

            count_match = re.search(r"\(?(\d+)\s*টি\s*পণ্য\)?", clean)
            product_count = int(count_match.group(1)) if count_match else None

            name = re.sub(r"\(?\d+\s*টি\s*পণ্য\)?", "", clean)
            name = re.sub(r"^[📦\s]+", "", name).strip()
            if not name:
                continue

            seen_urls.add(full_url)
            slug = full_url.rstrip("/").rsplit("/", 1)[-1]
            out.append(
                SupplierCategory(
                    supplier_id=self.supplier_id,
                    supplier_name=self.supplier_name,
                    name=name,
                    slug=slug,
                    url=full_url,
                    product_count=product_count,
                )
            )
        return out

    def _scrape_product_detail(self, client: httpx.Client, url: str) -> RawProduct | None:
        try:
            resp = client.get(url)
            if resp.status_code != 200:
                return None
            body = resp.text
        except Exception:
            return None

        # Prefer embedded Schema.org Product JSON-LD
        ld_product: dict = {}
        for block in re.findall(
            r'<script[^>]+type=["\']application/ld\+json["\'][^>]*>(.*?)</script>',
            body,
            re.IGNORECASE | re.DOTALL,
        ):
            try:
                parsed = json.loads(block.strip())
                if isinstance(parsed, dict) and parsed.get("@type") == "Product":
                    ld_product = parsed
                    break
            except Exception:
                continue

        raw_name = str(ld_product.get("name") or "").strip()
        if not raw_name:
            h1 = re.search(r"<h1[^>]*>(.*?)</h1>", body, re.IGNORECASE | re.DOTALL)
            raw_name = html.unescape(re.sub(r"<[^>]+>", " ", h1.group(1))).strip() if h1 else url.rsplit("/", 1)[-1]

        clean_name = clean_product_title(raw_name)
        desc = clean_description(str(ld_product.get("description") or ""))
        sku = str(ld_product.get("sku") or "").strip()
        raw_cat = html.unescape(str(ld_product.get("category") or "")).strip()

        images_raw = ld_product.get("image") or []
        if isinstance(images_raw, str):
            images = [images_raw]
        elif isinstance(images_raw, list):
            images = [str(i).strip() for i in images_raw if i]
        else:
            images = []

        offers = ld_product.get("offers") if isinstance(ld_product.get("offers"), dict) else {}
        availability = str(offers.get("availability") or "").lower()
        if "outofstock" in availability or re.search(r"স্টক\s*শেষ|out\s*of\s*stock", body, re.I):
            in_stock = False
        else:
            in_stock = True

        # Wholesale price if JSON-LD offers.price or authenticated HTML exposes it
        wholesale = 0.0
        if offers.get("price"):
            try:
                wholesale = float(offers["price"])
            except (TypeError, ValueError):
                wholesale = 0.0
        elif DROPIFY_BD_COOKIE:
            m = re.search(r"৳\s*([\d,]+(?:\.\d+)?)", body)
            if m:
                wholesale = float(m.group(1).replace(",", ""))

        retail = compute_retail_price(
            wholesale_price=wholesale,
            margin_percent=DEFAULT_MARGIN_PERCENT,
        )
        u_cat, u_slug = match_unified_category(raw_cat, clean_name)

        slug_id = url.rstrip("/").rsplit("/", 1)[-1]
        pid = sku or slug_id[:48]

        return RawProduct(
            supplier_id=self.supplier_id,
            supplier_name=self.supplier_name,
            supplier_product_id=pid,
            sku=sku,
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
            images=images[:6],
            product_url=url,
        )

    def fetch_products_list(self, categories: list[SupplierCategory]) -> list[RawProduct]:
        product_urls: list[str] = []
        seen_urls: set[str] = set()

        with httpx.Client(timeout=20.0, follow_redirects=True, headers=self.get_headers()) as client:
            page = 1
            while page <= 50:
                resp = client.get("https://dropifybd.com/products-page", params={"page": page})
                if resp.status_code != 200:
                    break
                matches = re.findall(
                    r'href=["\']((?:https?://dropifybd\.com)?/view-product/[^"\']+)["\']',
                    resp.text,
                    re.IGNORECASE,
                )
                new_on_page = 0
                for href in matches:
                    full_url = urljoin("https://dropifybd.com", href.strip())
                    if full_url not in seen_urls:
                        seen_urls.add(full_url)
                        product_urls.append(full_url)
                        new_on_page += 1
                if new_on_page == 0:
                    break
                page += 1

            products: list[RawProduct] = []
            with ThreadPoolExecutor(max_workers=10) as pool:
                futures = [pool.submit(self._scrape_product_detail, client, u) for u in product_urls]
                for fut in as_completed(futures):
                    item = fut.result()
                    if item is not None:
                        products.append(item)

        return products
