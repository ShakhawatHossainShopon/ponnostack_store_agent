"""Code-managed registry of active dropshipper API adapters.

To add a new dropshipper: create an adapter in adapters/ and register it here.
To remove a dropshipper: remove or comment out its entry here.
"""

from __future__ import annotations

from adapters.base import BaseDropshipperAdapter
from adapters.dropshop_bd import DropShopBDAdapter
from adapters.gadget_bazaar_bd import GadgetBazaarBDAdapter
from adapters.reseller_express import ResellerExpressAdapter
from adapters.uddoog_hub import UddoogHubAdapter


def get_active_adapters() -> list[BaseDropshipperAdapter]:
    """Return all enabled dropshipper adapters."""
    return [
        DropShopBDAdapter(),
        UddoogHubAdapter(),
        ResellerExpressAdapter(),
        GadgetBazaarBDAdapter(),
    ]
