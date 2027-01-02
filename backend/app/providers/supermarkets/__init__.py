"""The supermarkets whose prices the instance collects (ADR F0072).

Each one is a reader in code: it takes nothing about anyone and answers the
offers its public site shows, or the flyers they are printed on. A new kind of
site is a new module here.
"""
from __future__ import annotations

from app.core.config import get_settings
from app.providers.supermarkets.base import Flyer, Offer, Supermarket, SupermarketError
from app.providers.supermarkets.cerrado import CERRADO
from app.providers.supermarkets.costa import COSTA
from app.providers.supermarkets.dia_a_dia import DIA_A_DIA
from app.providers.supermarkets.tatico import TATICO

SUPERMARKETS: dict[str, Supermarket] = {market.key: market for market in (CERRADO, COSTA, DIA_A_DIA, TATICO)}


def collected() -> list[Supermarket]:
    """The ones this instance can read: those that publish flyers need the OCR.
    The admin turns them off in supermarket_settings_service."""
    has_ocr = bool(get_settings().supermarket_ocr_url)
    return [market for market in SUPERMARKETS.values() if market.read is not None or has_ocr]


__all__ = ["SUPERMARKETS", "Flyer", "Offer", "Supermarket", "SupermarketError", "collected"]
