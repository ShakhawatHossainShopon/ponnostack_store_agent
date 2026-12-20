"""Data models for multi-supplier category and product data preparation."""

from __future__ import annotations

from typing import Any
from pydantic import BaseModel, Field


class SupplierCategory(BaseModel):
    supplier_id: str
    supplier_name: str
    name: str
    slug: str = ""
    url: str = ""
    product_count: int | None = None
    unified_category: str = ""
    unified_category_slug: str = ""


class RawProduct(BaseModel):
    supplier_id: str
    supplier_name: str
    supplier_product_id: str
    sku: str = ""
    raw_name: str
    clean_name: str = ""
    description: str = ""
    raw_category: str = ""
    unified_category: str = ""
    unified_category_slug: str = ""
    wholesale_price: float = 0.0
    retail_price: float = 0.0
    price_status: str = "AVAILABLE"  # AVAILABLE | LOGIN_REQUIRED
    in_stock: bool = True
    stock_qty: int | None = None
    rating: float = 0.0
    review_count: int = 0
    images: list[str] = Field(default_factory=list)
    product_url: str = ""
    variants: list[dict[str, Any]] = Field(default_factory=list)


class SupplierOffer(BaseModel):
    supplier_id: str
    supplier_name: str
    supplier_product_id: str
    sku: str = ""
    product_url: str = ""
    wholesale_price: float = 0.0
    retail_price: float = 0.0
    price_status: str = "AVAILABLE"
    in_stock: bool = True
    stock_qty: int | None = None


class UnifiedProduct(BaseModel):
    unified_id: str
    name: str
    description: str = ""
    category: str
    category_slug: str
    winner_supplier_id: str
    winner_supplier_name: str
    winner_product_url: str = ""
    winner_sku: str = ""
    wholesale_price: float = 0.0
    retail_price: float = 0.0
    price_status: str = "AVAILABLE"
    in_stock: bool = True
    stock_qty: int | None = None
    rating: float = 0.0
    review_count: int = 0
    images: list[str] = Field(default_factory=list)
    variants: list[dict[str, Any]] = Field(default_factory=list)
    supplier_count: int = 1
    suppliers: list[SupplierOffer] = Field(default_factory=list)


class SupplierFetchResult(BaseModel):
    supplier_id: str
    supplier_name: str
    fetch_mode: str = "SCRAPER"  # REST_API | SCRAPER
    status: str  # OK | NOT_CONFIGURED | ERROR
    source_url: str = ""
    categories_count: int = 0
    products_count: int = 0
    categories: list[SupplierCategory] = Field(default_factory=list)
    products: list[RawProduct] = Field(default_factory=list)
    error: str = ""
