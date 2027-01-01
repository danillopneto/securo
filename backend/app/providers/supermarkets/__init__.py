"""The supermarkets whose prices the instance collects (ADR F0072).

Each one is a reader in code: it takes nothing about anyone and answers the
offers its public site shows. A new kind of site is a new module here.
"""
from __future__ import annotations

from app.providers.supermarkets.base import Offer, Supermarket, SupermarketError
from app.providers.supermarkets.cerrado import CERRADO

SUPERMARKETS: dict[str, Supermarket] = {market.key: market for market in (CERRADO,)}

__all__ = ["SUPERMARKETS", "Offer", "Supermarket", "SupermarketError"]
