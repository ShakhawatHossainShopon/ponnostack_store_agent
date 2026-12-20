"""Base adapter class for code-managed dropshipper integrations."""

from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Any
import httpx

from core.models import CanonicalProduct


class BaseDropshipperAdapter(ABC):
    """Contract every dropshipper API adapter must implement."""

    supplier_id: str = ""
    supplier_name: str = ""
    api_url: str = ""

    def fetch_raw_products(self) -> list[dict[str, Any]]:
        """Fetch raw products from live API if configured, else use sandbox feed."""
        if self.api_url:
            with httpx.Client(timeout=20.0) as client:
                resp = client.get(self.api_url, headers=self.get_headers())
                resp.raise_for_status()
                payload = resp.json()
                return self.extract_items_from_payload(payload)
        return self.get_sandbox_feed()

    def get_headers(self) -> dict[str, str]:
        """Override in subclass if supplier requires Authorization/API-Key headers."""
        return {"Accept": "application/json"}

    def extract_items_from_payload(self, payload: Any) -> list[dict[str, Any]]:
        """Override if supplier wraps products inside {data: [...]} or {products: [...]}."""
        if isinstance(payload, list):
            return payload
        if isinstance(payload, dict):
            for key in ("products", "data", "items", "results"):
                if isinstance(payload.get(key), list):
                    return payload[key]
        return []

    @abstractmethod
    def get_sandbox_feed(self) -> list[dict[str, Any]]:
        """Return realistic supplier JSON feed for local testing."""

    @abstractmethod
    def normalize(self, raw: dict[str, Any]) -> CanonicalProduct:
        """Convert supplier-specific raw JSON into a CanonicalProduct."""
