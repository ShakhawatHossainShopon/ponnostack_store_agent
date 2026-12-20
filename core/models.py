"""Minimal data models for supplier category fetching."""

from __future__ import annotations

from pydantic import BaseModel, Field


class SupplierCategory(BaseModel):
    supplier_id: str
    supplier_name: str
    name: str
    slug: str = ""
    url: str = ""
    product_count: int | None = None


class SupplierFetchResult(BaseModel):
    supplier_id: str
    supplier_name: str
    status: str  # OK | NOT_CONFIGURED | ERROR
    source_url: str = ""
    categories_count: int = 0
    categories: list[SupplierCategory] = Field(default_factory=list)
    error: str = ""
