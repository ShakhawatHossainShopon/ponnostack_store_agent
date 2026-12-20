"""Canonical product, variant, and unified catalog data models."""

from __future__ import annotations

from typing import Any
from pydantic import BaseModel, Field


class CanonicalVariant(BaseModel):
    """Normalized product variant supporting any category (Color/Size, RAM/Storage, etc.)."""

    sku: str = ""
    options: dict[str, str] = Field(default_factory=dict)
    price: float
    stock: int = 0
    image: str | None = None


class CanonicalProduct(BaseModel):
    """Supplier-normalized product record before cross-supplier deduplication."""

    supplier_id: str
    supplier_name: str
    supplier_product_id: str
    supplier_product_url: str
    title: str
    category: str
    brand: str = ""
    base_price: float
    total_stock: int = 0
    images: list[str] = Field(default_factory=list)
    description: str = ""
    variants: list[CanonicalVariant] = Field(default_factory=list)
    attributes: dict[str, str] = Field(default_factory=dict)


class SupplierOffer(BaseModel):
    """One supplier's offer for a unified product (used for winner + fallback ranking)."""

    supplier_id: str
    supplier_name: str
    supplier_product_id: str
    supplier_product_url: str
    cost_price: float
    total_stock: int
    variants_count: int = 0


class UnifiedProduct(BaseModel):
    """Deduplicated, best-supplier-selected, BD-market-ranked catalog product."""

    unified_id: str
    title: str
    category: str
    brand: str = ""
    winner_supplier_id: str
    winner_supplier_name: str
    winner_supplier_url: str
    cost_price: float
    selling_price: float
    total_stock: int
    images: list[str] = Field(default_factory=list)
    description: str = ""
    variants: list[CanonicalVariant] = Field(default_factory=list)
    attributes: dict[str, str] = Field(default_factory=dict)
    backup_suppliers: list[SupplierOffer] = Field(default_factory=list)
    supplier_count: int = 1
    market_demand_score: float = 0.0
    demand_reason: str = ""
    metadata: dict[str, Any] = Field(default_factory=dict)
