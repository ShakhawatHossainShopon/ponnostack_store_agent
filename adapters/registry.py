"""Registry of active dropshipper adapters."""

from adapters.base import BaseSupplierAdapter
from adapters.dropshop_bd import DropShopBDAdapter
from adapters.gadget_bazaar_bd import GadgetBazaarBDAdapter
from adapters.reseller_express import ResellerExpressAdapter
from adapters.uddoog_hub import UddoogHubAdapter


def get_active_adapters() -> list[BaseSupplierAdapter]:
    return [
        DropShopBDAdapter(),
        UddoogHubAdapter(),
        ResellerExpressAdapter(),
        GadgetBazaarBDAdapter(),
    ]
