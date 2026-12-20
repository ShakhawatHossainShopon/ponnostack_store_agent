"""Flexible universal base adapter for REST API and HTML Scraper suppliers."""

from __future__ import annotations

from html.parser import HTMLParser
import re
from typing import Any
from urllib.parse import urljoin
import httpx

from core.category_merger import match_unified_category
from core.config import SUPPLIER_URLS
from core.models import RawProduct, SupplierCategory, SupplierFetchResult


class _CategoryLinkParser(HTMLParser):
    def __init__(self, base_url: str) -> None:
        super().__init__()
        self.base_url = base_url
        self._in_a = False
        self._href = ""
        self._text: list[str] = []
        self.links: list[tuple[str, str]] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag.lower() == "a":
            self._in_a = True
            self._href = dict(attrs).get("href") or ""
            self._text = []

    def handle_data(self, data: str) -> None:
        if self._in_a:
            self._text.append(data)

    def handle_endtag(self, tag: str) -> None:
        if tag.lower() == "a" and self._in_a:
            label = re.sub(r"\s+", " ", "".join(self._text)).strip()
            href = urljoin(self.base_url, self._href) if self._href else ""
            if label and href and any(
                hint in href.lower()
                for hint in ("/category", "/categories", "/product-category", "/collections", "cat=")
            ):
                self.links.append((label, href))
            self._in_a = False
            self._href = ""
            self._text = []


class BaseSupplierAdapter:
    """Plug-and-play supplier contract supporting categories + full products fetch."""

    supplier_id: str = ""
    supplier_name: str = ""
    fetch_mode: str = "SCRAPER"  # REST_API | SCRAPER

    @property
    def source_url(self) -> str:
        return SUPPLIER_URLS.get(self.supplier_id, "")

    def get_headers(self) -> dict[str, str]:
        return {
            "Accept": "application/json, text/html;q=0.9",
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36",
        }

    def fetch_all(self, include_products: bool = True) -> SupplierFetchResult:
        url = self.source_url
        if not url:
            return SupplierFetchResult(
                supplier_id=self.supplier_id,
                supplier_name=self.supplier_name,
                fetch_mode=self.fetch_mode,
                status="NOT_CONFIGURED",
                error="Set supplier URL in .env to fetch live data.",
            )

        try:
            categories = self.fetch_categories_list(url)
            for cat in categories:
                u_name, u_slug = match_unified_category(cat.name)
                cat.unified_category = u_name
                cat.unified_category_slug = u_slug

            products: list[RawProduct] = []
            if include_products:
                products = self.fetch_products_list(categories)

            return SupplierFetchResult(
                supplier_id=self.supplier_id,
                supplier_name=self.supplier_name,
                fetch_mode=self.fetch_mode,
                status="OK",
                source_url=url,
                categories_count=len(categories),
                products_count=len(products),
                categories=categories,
                products=products,
            )
        except Exception as exc:
            return SupplierFetchResult(
                supplier_id=self.supplier_id,
                supplier_name=self.supplier_name,
                fetch_mode=self.fetch_mode,
                status="ERROR",
                source_url=url,
                error=str(exc),
            )

    def fetch_categories_list(self, url: str) -> list[SupplierCategory]:
        with httpx.Client(timeout=25.0, follow_redirects=True) as client:
            resp = client.get(url, headers=self.get_headers())
            resp.raise_for_status()
            content_type = resp.headers.get("content-type", "").lower()
            if "application/json" in content_type or resp.text.lstrip().startswith(("[", "{")):
                return self.parse_json_categories(resp.json(), url)
            return self.parse_html_categories(resp.text, url)

    def fetch_products_list(self, categories: list[SupplierCategory]) -> list[RawProduct]:
        """Override in subclasses to fetch supplier products."""
        return []

    def parse_json_categories(self, payload: Any, base_url: str) -> list[SupplierCategory]:
        items: list[Any] = []
        if isinstance(payload, list):
            items = payload
        elif isinstance(payload, dict):
            for key in ("categories", "data", "items", "results"):
                if isinstance(payload.get(key), list):
                    items = payload[key]
                    break

        seen: set[str] = set()
        out: list[SupplierCategory] = []
        for item in items:
            if isinstance(item, str):
                name, slug, link, count = item.strip(), "", "", None
            elif isinstance(item, dict):
                name = str(item.get("name") or item.get("title") or item.get("category_name") or "").strip()
                slug = str(item.get("slug") or "").strip()
                link = str(item.get("url") or item.get("permalink") or "").strip()
                if link and not link.startswith("http"):
                    link = urljoin(base_url, link)
                raw_count = item.get("count") or item.get("product_count")
                count = int(raw_count) if isinstance(raw_count, int) else None
            else:
                continue

            if name and name.lower() not in seen:
                seen.add(name.lower())
                out.append(
                    SupplierCategory(
                        supplier_id=self.supplier_id,
                        supplier_name=self.supplier_name,
                        name=name,
                        slug=slug,
                        url=link,
                        product_count=count,
                    )
                )
        return out

    def parse_html_categories(self, raw_html: str, base_url: str) -> list[SupplierCategory]:
        parser = _CategoryLinkParser(base_url)
        parser.feed(raw_html)
        seen: set[str] = set()
        out: list[SupplierCategory] = []
        for label, href in parser.links:
            key = label.lower()
            if key not in seen:
                seen.add(key)
                out.append(
                    SupplierCategory(
                        supplier_id=self.supplier_id,
                        supplier_name=self.supplier_name,
                        name=label,
                        url=href,
                    )
                )
        return out
