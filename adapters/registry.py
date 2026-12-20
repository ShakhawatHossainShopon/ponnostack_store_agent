"""Registry of dropshipper adapters with per-supplier enable/pause toggle."""

from adapters.base import BaseSupplierAdapter
from adapters.dropify_bd import DropifyBDAdapter
from adapters.dropshipping_bd import DropshippingBDAdapter
from adapters.shopbase_bd import ShopBaseBDAdapter
from core.config import ENABLED_SUPPLIERS


def get_all_adapters() -> list[BaseSupplierAdapter]:
    """Return all registered supplier adapters (including temporarily paused ones)."""
    return [
        DropshippingBDAdapter(),
        ShopBaseBDAdapter(),
        DropifyBDAdapter(),
    ]


def get_active_adapters() -> list[BaseSupplierAdapter]:
    """Return only currently enabled supplier adapters (controlled via ENABLED_SUPPLIERS in .env)."""
    all_adapters = get_all_adapters()
    if not ENABLED_SUPPLIERS:
        return all_adapters
    return [a for a in all_adapters if a.supplier_id.lower() in ENABLED_SUPPLIERS]
