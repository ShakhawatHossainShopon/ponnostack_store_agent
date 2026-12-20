"""Base adapter for simple live category fetching (no sandbox)."""

from __future__ import annotations

from html.parser import HTMLParser
import re
from typing import Any
from urllib.parse import urljoin
import httpx

from core.config import SUPPLIER_URLS
from core.models import SupplierCategory, SupplierFetchResult


class _CategoryLinkParser(HTMLParser):
    """Lightweight HTML link extractor for category pages when endpoint returns HTML."""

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
    """Simple live category fetcher for a dropshipper site or API."""

    supplier_id: str = ""
    supplier_name: str = ""

    @property
    def source_url(self) -> str:
        return SUPPLIER_URLS.get(self.supplier_id, "")

    def get_headers(self) -> dict[str, str]:
        return {
            "Accept": "application/json, text/html;q=0.9",
            "User-Agent": "PonnoStackStoreAgent/1.0",
        }

    def fetch_categories(self) -> SupplierFetchResult:
        url = self.source_url
        if not url:
            return SupplierFetchResult(
                supplier_id=self.supplier_id,
                supplier_name=self.supplier_name,
                status="NOT_CONFIGURED",
                error="Set supplier URL in .env to fetch live categories.",
            )

        try:
            with httpx.Client(timeout=20.0, follow_redirects=True) as client:
                resp = client.get(url, headers=self.get_headers())
                resp.raise_for_status()
                content_type = resp.headers.get("content-type", "").lower()

                if "application/json" in content_type or resp.text.lstrip().startswith(("[", "{")):
                    cats = self.parse_json_categories(resp.json(), url)
                else:
                    cats = self.parse_html_categories(resp.text, url)

            return SupplierFetchResult(
                supplier_id=self.supplier_id,
                supplier_name=self.supplier_name,
                status="OK",
                source_url=url,
                categories_count=len(cats),
                categories=cats,
            )
        except Exception as exc:
            return SupplierFetchResult(
                supplier_id=self.supplier_id,
                supplier_name=self.supplier_name,
                status="ERROR",
                source_url=url,
                error=str(exc),
            )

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
                name = item.strip()
                slug = ""
                link = ""
                count = None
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

    def parse_html_categories(self, html: str, base_url: str) -> list[SupplierCategory]:
        parser = _CategoryLinkParser(base_url)
        parser.feed(html)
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
