"""Core data models for ILR order automation."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from typing import Optional


@dataclass(slots=True)
class ProductRequest:
    """Product input defined by the local CSV list."""

    name: str
    url: str
    quantity: int = 1
    items_quantity: int = 1
    notes: Optional[str] = None


@dataclass(slots=True)
class ProductQuote:
    """Enriched data fetched from vendors."""

    name: str
    url: str
    price: Optional[Decimal]
    currency: Optional[str]
    quantity: int
    items_quantity: int
    delivery_price: Optional[str]
    delivery_date: Optional[str]
    scraped_at: datetime

    @property
    def total_price(self) -> Optional[Decimal]:
        """Calculate total price using the known quantity."""

        if self.price is None:
            return None
        return self.price * Decimal(self.quantity)