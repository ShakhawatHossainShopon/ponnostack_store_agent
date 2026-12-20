"""Registry of active dropshipper adapters."""

from adapters.base import BaseSupplierAdapter
from adapters.dropify_bd import DropifyBDAdapter
from adapters.dropshipping_bd import DropshippingBDAdapter
from adapters.shopbase_bd import ShopBaseBDAdapter


def get_active_adapters() -> list[BaseSupplierAdapter]:
    return [
        DropshippingBDAdapter(),
        ShopBaseBDAdapter(),
        DropifyBDAdapter(),
    ]
